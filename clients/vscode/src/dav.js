// @ts-check
"use strict";
/**
 * Cliente WebDAV mínimo para el servidor de StorageWeb (/dav/).
 *
 * Usa `fetch` de Node (VS Code 1.85+ trae Node 18 o posterior). Autenticación básica con el usuario y
 * un token de API como contraseña. Las rutas son relativas a /dav/ y en formato POSIX
 * ("home/proyecto/src/a.js"); cada parte se codifica al montar la URL.
 */

/** Qué servidor es (core/server_id.py del servidor): el mismo aunque cambie su dirección o su puerto */
const SERVER_HEADER = "X-StorageWeb-Server";
/**
 * Los motivos (X-StorageWeb-Reason de un 401) por los que unas credenciales no valen hasta que se cambien: con ellos el
 * cliente no las vuelve a enviar (`DavClient.refused`). Cada intento cuenta en el servidor como un fallo de la
 * dirección de este equipo y, repetido (el panel, los archivos abiertos, las consultas periódicas), la frena también
 * para las otras conexiones. Un 401 `throttled` no está aquí: pasa solo.
 */
const REFUSED = new Set(["token_invalid", "token_expired", "token_disabled", "account_disabled", "password_not_allowed", "mfa_requires_token"]);

class DavError extends Error {
  /**
   * `hidden`: el servidor oculta esa ruta para todos (`storage.hidden_patterns`): ni existe ni se puede crear.
   * `detail`: el motivo que da el servidor en texto (p. ej. por qué no cabe en la cuota, con el 507).
   * `reason`: el código de la cabecera `X-StorageWeb-Reason` (`account_disabled`, `token_expired`, `read_only`,
   * `ip_banned`, `maintenance`, `too_large`…; ver messages.js) o, con estado 0, `interrupted` (una descarga que
   * se cortó a medias: el servidor cerró la conexión antes de mandarlo todo).
   * @param {number} status @param {string} message @param {boolean} [hidden] @param {string} [detail] @param {string} [reason]
   */
  constructor(status, message, hidden = false, detail = "", reason = "") {
    super(detail ? `${message}: ${detail}` : message);
    this.status = status;
    this.hidden = hidden;
    this.detail = detail;
    this.reason = reason;
    /** @type {string | undefined} la ruta pedida (relativa a /dav/), si el error es la respuesta del servidor */
    this.path = undefined;
  }
}

/**
 * El motivo que StorageWeb da en texto tras la primera línea («507 Insufficient Storage\n<motivo>»): sin cuota o
 * archivo demasiado grande. Solo en esos casos (es lo que la persona tiene que saber), y corto.
 * @param {Response} resp @returns {Promise<string>}
 */
async function detailOf(resp) {
  if (resp.status !== 507 && resp.status !== 413) return "";
  try {
    const text = (await resp.text()).slice(0, 1000);
    return text.split("\n").slice(1).join(" ").trim();
  } catch {
    return "";
  }
}

/** Marca de StorageWeb en las respuestas sobre una ruta oculta para todos (solo de esa ruta, nunca la lista). */
const HIDDEN_HEADER = "X-StorageWeb-Hidden";
/** Por qué StorageWeb deniega algo (un código corto: `account_disabled`, `read_only`, `maintenance`…). */
const REASON_HEADER = "X-StorageWeb-Reason";

/**
 * El cuerpo entero de una respuesta. Si la conexión se corta antes de tiempo (el servidor la cierra a mitad,
 * p. ej. porque se desactivó la cuenta o se perdió el acceso mientras tanto) o llegan menos bytes de los que
 * anunció `Content-Length`, DavError con estado 0 (como sin red) y motivo `interrupted`: nunca datos a medias.
 * @param {Response} resp @param {string} method @param {string} path @returns {Promise<Buffer>}
 */
async function readBody(resp, method, path) {
  let data;
  try {
    data = Buffer.from(await resp.arrayBuffer());
  } catch (err) {
    throw new DavError(0, `${method} ${path}: the transfer was interrupted: ${err && err.message ? err.message : err}`,
      false, "", "interrupted");
  }
  // Comprimida, `Content-Length` es lo que ocupa comprimida (fetch la descomprime): solo se compara sin comprimir
  const encoding = (resp.headers.get("Content-Encoding") || "identity").trim().toLowerCase();
  const announced = resp.headers.get("Content-Length");
  const expected = announced !== null && /^\d+$/.test(announced.trim()) ? Number(announced) : -1;
  if (encoding === "identity" && expected >= 0 && data.length !== expected) {
    throw new DavError(0, `${method} ${path}: the transfer was interrupted (${data.length} of ${expected} bytes)`,
      false, "", "interrupted");
  }
  return data;
}

/**
 * `label`: el nombre que muestra StorageWeb (en las carpetas de arriba, p. ej. el de una compartida).
 * `rootKey`: la clave de una carpeta de /dav/ (`home` o su uid), en las demás entradas "".
 * @typedef {{path: string, name: string, label: string, rootKey: string, isDir: boolean, size: number, etag: string,
 *            mtime: number}} RemoteEntry
 */

/** Lo que se pide de cada archivo de una carpeta entera (DavClient.whole): solo lo que se usa. */
const WHOLE_PROPS = '<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop>'
  + "<d:resourcetype/><d:getcontentlength/><d:getlastmodified/><d:getetag/></d:prop></d:propfind>";

const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" };

/** @param {string} text */
function decodeXml(text) {
  return text.replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos);/gi, (_m, ent) => {
    if (ent[0] === "#") {
      const code = ent[1] === "x" || ent[1] === "X" ? parseInt(ent.slice(2), 16) : parseInt(ent.slice(1), 10);
      return String.fromCodePoint(code);
    }
    return ENTITIES[/** @type {keyof typeof ENTITIES} */ (ent.toLowerCase())];
  });
}

/** Contenido de la primera etiqueta `name` (con cualquier prefijo de espacio de nombres) o null. */
function tag(xml, name) {
  const m = new RegExp(`<(?:[\\w.-]+:)?${name}\\b[^>]*?(?:/>|>([\\s\\S]*?)</(?:[\\w.-]+:)?${name}>)`, "i").exec(xml);
  if (!m) return null;
  return m[1] === undefined ? "" : m[1];
}

/**
 * Respuesta `207 Multi-Status` → entradas. `base` es la ruta de /dav/ en el servidor ("/dav/").
 * @param {string} xml @param {string} base @returns {RemoteEntry[]}
 */
function parseMultistatus(xml, base) {
  if (/<!DOCTYPE|<!ENTITY/i.test(xml)) throw new DavError(502, "WebDAV response with a DOCTYPE");
  const entries = [];
  const responses = xml.match(/<(?:[\w.-]+:)?response\b[\s\S]*?<\/(?:[\w.-]+:)?response>/gi) || [];
  for (const block of responses) {
    const href = decodeXml((tag(block, "href") || "").trim());
    let path = decodeURIComponent(href.replace(/^[a-z]+:\/\/[^/]+/i, ""));
    if (!path.startsWith(base)) continue;
    path = path.slice(base.length).replace(/\/+$/, "");
    // Solo las propiedades con estado 200 (las que no existen vienen en otro propstat con 404)
    const ok = (block.match(/<(?:[\w.-]+:)?propstat\b[\s\S]*?<\/(?:[\w.-]+:)?propstat>/gi) || [])
      .filter((p) => /\s200\s/.test(tag(p, "status") || " 200 "))
      .join("");
    const type = tag(ok, "resourcetype");
    const isDir = type !== null && /<(?:[\w.-]+:)?collection\b/i.test(type);
    const modified = tag(ok, "getlastmodified");
    entries.push({
      path,
      name: path.split("/").pop() || "",
      label: decodeXml(tag(ok, "displayname") || "").trim(),
      rootKey: decodeXml(tag(ok, "root-key") || "").trim().toLowerCase(),   // solo las carpetas de /dav/
      isDir,
      size: isDir ? 0 : parseInt(tag(ok, "getcontentlength") || "0", 10) || 0,
      etag: decodeXml(tag(ok, "getetag") || "").replace(/^W\//, "").replace(/"/g, ""),
      mtime: modified ? Date.parse(decodeXml(modified)) || 0 : 0,
    });
  }
  return entries;
}

/**
 * A quién se cuenta cada petición (método, dirección, respuesta, lo que tardó y cuántos bytes), para el nivel *Trace*
 * del registro de la extensión: lo fija ``setTrace`` al activarla. Nunca lleva la cabecera Authorization.
 * @type {((line: string) => void) | null}
 */
let traceTo = null;

/** @param {((line: string) => void) | null} fn */
function setTrace(fn) {
  traceTo = fn;
}

/**
 * Cómo se presenta la extensión al servidor (en cada petición): «StorageWeb-Sync/<versión> (<editor>; <equipo>)».
 * Así el servidor sabe qué tokens usa la extensión aunque se hicieran a mano (*Equipos conectados* de
 * Seguridad → VS Code) y marca en su auditoría lo que hace. Va en el User-Agent y en una cabecera propia,
 * ``AGENT_HEADER``: otras extensiones del mismo VS Code (comparten proceso) envuelven el fetch de todas y cambian el
 * User-Agent. Lo fija ``setAgent`` al activarla; sin él, solo el nombre.
 */
const AGENT_HEADER = "X-StorageWeb-Agent";
let agent = "StorageWeb-Sync";

/** @param {string} text */
function setAgent(text) {
  agent = String(text || "").replace(/[\r\n]/g, " ").slice(0, 200) || "StorageWeb-Sync";
}

/** Las cabeceras con que se presenta la extensión. @returns {Record<string, string>} */
function agentHeaders() {
  return { "User-Agent": agent, [AGENT_HEADER]: agent };
}

/** Las cabeceras de la petición que explican su respuesta (nunca Authorization). */
const TRACED_REQUEST = ["if-match", "if-none-match", "depth", "destination", "overwrite", "content-type"];

/**
 * Una petición en una línea, para la traza: método, dirección, respuesta, lo que tardó, lo enviado y recibido, sus
 * condiciones y, de la respuesta, el ETag, el motivo de un rechazo (X-StorageWeb-Reason) y si estaba oculto.
 * @param {string} method @param {string} url @param {{headers?: Record<string, string>, body?: any}} opts
 * @param {Response} resp @param {number} ms
 */
function traceLine(method, url, opts, resp, ms) {
  const parts = [`${ms} ms`];
  const size = resp.headers.get("content-length");
  if (size) parts.push(`${size} B received`);
  if (opts.body && opts.body.length !== undefined) parts.push(`${opts.body.length} B sent`);
  for (const [name, value] of Object.entries(opts.headers || {})) {
    if (TRACED_REQUEST.includes(name.toLowerCase())) parts.push(`${name}: ${value}`);
  }
  const etag = resp.headers.get("etag");
  if (etag) parts.push(`ETag: ${etag}`);
  const reason = resp.headers.get(REASON_HEADER);
  if (reason) parts.push(`reason: ${reason}`);
  if (resp.headers.get(HIDDEN_HEADER) === "1") parts.push("hidden on the server");
  return `${method} ${url} → ${resp.status} (${parts.join(", ")})`;
}

/**
 * Lo que un servidor dice a la extensión (`clientSettings`).
 * @typedef {{serverId: string, userUid: string, proposed: unknown, required: unknown, revision: string,
 *            servers: {exclusive: boolean, allowedIds: string[]}}} ClientSettings
 */

class DavClient {
  /**
   * @param {string} serverUrl  dirección de StorageWeb ("https://files.empresa.es")
   * @param {string} username
   * @param {string} token   token de API (sw_…)
   * @param {{fetch?: typeof fetch, timeoutMs?: number}} [options]
   */
  constructor(serverUrl, username, token, options = {}) {
    const url = new URL(serverUrl.replace(/\/+$/, "") + "/dav/");
    this.base = url.pathname;  // "/dav/" (o "/archivos/dav/" con subruta)
    this.root = url.toString();
    this.username = username;
    this.auth = "Basic " + Buffer.from(`${username}:${token}`, "utf8").toString("base64");
    this.bearer = `Bearer ${token}`;  // la API (/api/v1) solo acepta el token así
    this.fetch = options.fetch || fetch;
    this.timeoutMs = options.timeoutMs || 60000;
    /** El identificador del servidor (X-StorageWeb-Server), en cuanto contesta: el mismo aunque cambie su dirección */
    this.serverId = "";
    /** Lo último de cada carpeta entera (whole). @type {Map<string, {etag: string, folders: Map<string, RemoteEntry[]>}>} */
    this.wholes = new Map();
    /** Las que no da enteras (una ubicación remota, demasiados archivos): carpeta a carpeta. @type {Set<string>} */
    this.byFolder = new Set();
    /** El motivo con que el servidor rechazó estas credenciales (REFUSED): ya no se envían. Vacío: valen. */
    this.refused = "";
  }

  /**
   * El identificador del servidor: el mismo aunque cambien su dirección o su puerto, distinto en cada instalación.
   * "" si no lo dice (un servidor de antes de que existiera) o no contesta.
   */
  async identify() {
    if (this.serverId) return this.serverId;
    try {
      await this.request("OPTIONS", "", { ok: [200, 204] });
    } catch {
      /* sin red o sin servidor: lo dirá la sincronización */
    }
    return this.serverId;
  }

  /** @param {string} path */
  url(path) {
    const parts = path.split("/").filter(Boolean).map(encodeURIComponent);
    return this.root + parts.join("/");
  }

  /**
   * @param {string} method @param {string} path
   * @param {{headers?: Record<string, string>, body?: any, ok?: number[]}} [opts]
   */
  /** Con unas credenciales ya rechazadas (`refused`), el mismo error sin preguntar al servidor. */
  notRefused() {
    if (this.refused) {
      throw new DavError(401, `The server refused these credentials (${this.refused}): not sent again`, false, "", this.refused);
    }
  }

  async request(method, path, opts = {}) {
    this.notRefused();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    const started = Date.now();
    let resp;
    try {
      resp = await this.fetch(this.url(path), {
        method,
        headers: { ...agentHeaders(), Authorization: this.auth, ...(opts.headers || {}) },
        body: opts.body,
        signal: controller.signal,
        redirect: "manual",
      });
    } catch (err) {
      if (traceTo) traceTo(`${method} ${this.url(path)} → ${err instanceof Error ? err.message : String(err)} (${Date.now() - started} ms)`);
      throw new DavError(0, `Cannot connect to the server: ${err && err.message ? err.message : err}`);
    } finally {
      clearTimeout(timer);
    }
    if (traceTo) traceTo(traceLine(method, this.url(path), opts, resp, Date.now() - started));
    const serverId = resp.headers.get(SERVER_HEADER);
    if (serverId) this.serverId = serverId.trim().slice(0, 64);
    const ok = opts.ok || [200, 201, 204, 207];
    if (!ok.includes(resp.status)) {
      const hidden = resp.headers.get(HIDDEN_HEADER) === "1";
      const reason = (resp.headers.get(REASON_HEADER) || "").trim().toLowerCase().replace(/[^a-z0-9_]/g, "").slice(0, 64);
      if (resp.status === 401 && REFUSED.has(reason)) this.refused = reason;
      const err = new DavError(resp.status,
        `${method} ${path}: HTTP ${resp.status}${reason ? ` (${reason})` : ""}${hidden ? " (hidden on the server)" : ""}`,
        hidden, await detailOf(resp), reason);
      err.path = path.split("/").filter(Boolean).join("/");
      throw err;
    }
    return resp;
  }

  /**
   * Lo que el servidor fija a esta aplicación (*Seguridad → VS Code*): `GET /api/v1/clients/<client>/settings`
   * con el token. `{serverId, defaults, required, servers, revision}` (su identificador, lo que propone y lo que obliga, y
   * si pide usarse solo), o `null` si el servidor no lo sabe dar (uno anterior: 404). Sin validar: lo valida quien lo
   * usa (policy.serverLayer, exclusive.js).
   * @param {string} [client] @returns {Promise<ClientSettings | null>}
   */
  async clientSettings(client = "vscode") {
    this.notRefused();
    const url = new URL(`../api/v1/clients/${encodeURIComponent(client)}/settings`, this.root).toString();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    const started = Date.now();
    /** @type {{headers: Record<string, string>}} */
    const opts = { headers: { ...agentHeaders(), Authorization: this.bearer, Accept: "application/json" } };
    let resp;
    try {
      resp = await this.fetch(url, { method: "GET", ...opts, signal: controller.signal, redirect: "manual" });
    } catch (err) {
      if (traceTo) traceTo(`GET ${url} → ${err instanceof Error ? err.message : String(err)} (${Date.now() - started} ms)`);
      throw new DavError(0, `Cannot connect to the server: ${err instanceof Error ? err.message : err}`);
    } finally {
      clearTimeout(timer);
    }
    if (traceTo) traceTo(traceLine("GET", url, opts, resp, Date.now() - started));
    if (resp.status === 404) return null;
    if (resp.status !== 200) {
      const reason = (resp.headers.get(REASON_HEADER) || "").trim().toLowerCase().replace(/[^a-z0-9_]/g, "").slice(0, 64);
      if (resp.status === 401 && REFUSED.has(reason)) this.refused = reason;
      throw new DavError(resp.status, `GET ${url}: HTTP ${resp.status}${reason ? ` (${reason})` : ""}`, false, "", reason);
    }
    const body = /** @type {any} */ (await resp.json().catch(() => null));
    if (!body || typeof body !== "object") throw new DavError(resp.status, `GET ${url}: not JSON`);
    const servers = body.servers && typeof body.servers === "object" ? body.servers : {};
    const id = String(body.server_id || resp.headers.get(SERVER_HEADER) || "").trim().slice(0, 64);
    if (id) this.serverId = id;
    const user = body.user && typeof body.user === "object" ? body.user : {};
    return { serverId: id, userUid: String(user.uid || "").trim().slice(0, 64), proposed: body.proposed, required: body.required,
      revision: String(body.revision || ""),
      servers: { exclusive: servers.exclusive === true,
        allowedIds: Array.isArray(servers.allowed_ids) ? servers.allowed_ids.map(String).filter(Boolean).slice(0, 200) : [] } };
  }

  /** Comprueba usuario y token. @returns {Promise<RemoteEntry[]>} las carpetas de /dav/ */
  async roots() {
    return (await this.list("")).filter((e) => e.isDir);
  }

  /** Contenido de una carpeta (sin ella misma). @param {string} path @returns {Promise<RemoteEntry[]>} */
  async list(path) {
    return (await this.listing(path)).children;
  }

  /**
   * La entrada pedida (`self`, null si el servidor no la devuelve) y lo que tiene dentro.
   * @param {string} path @returns {Promise<{self: RemoteEntry | null, children: RemoteEntry[]}>}
   */
  async listing(path) {
    const resp = await this.request("PROPFIND", path, { headers: { Depth: "1" }, ok: [207] });
    const own = path.split("/").filter(Boolean).join("/");
    const entries = parseMultistatus((await readBody(resp, "PROPFIND", path)).toString("utf8"), this.base);
    return { self: entries.find((e) => e.path === own) || null, children: entries.filter((e) => e.path !== own) };
  }

  /** La entrada o null si no existe. @param {string} path @returns {Promise<RemoteEntry | null>} */
  async stat(path) {
    try {
      const resp = await this.request("PROPFIND", path, { headers: { Depth: "0" }, ok: [207] });
      return parseMultistatus((await readBody(resp, "PROPFIND", path)).toString("utf8"), this.base)[0] || null;
    } catch (err) {
      if (err instanceof DavError && err.status === 404) return null;
      throw err;
    }
  }

  /** ¿Oculta para todos en el servidor? (no aparece en los listados, pero no se ha borrado) @param {string} path */
  async isHidden(path) {
    try {
      await this.request("PROPFIND", path, { headers: { Depth: "0" }, ok: [207] });
      return false;
    } catch (err) {
      if (err instanceof DavError && err.hidden) return true;
      if (err instanceof DavError && err.status === 404) return false;
      throw err;
    }
  }

  /**
   * Una carpeta con todo lo de dentro, en una sola petición: lo que hay en cada una de sus carpetas (por su ruta). Si
   * nada ha cambiado desde la última vez, el servidor lo dice sin mandarlo otra vez (412) y vale lo de entonces.
   * `null` si no la da entera (`finite_depth`): hay que pedirla carpeta a carpeta.
   * @param {string} path  sin barras alrededor @returns {Promise<Map<string, RemoteEntry[]> | null>}
   */
  async whole(path) {
    if (this.byFolder.has(path)) return null;
    const last = this.wholes.get(path);
    /** @type {Record<string, string>} */
    const headers = { Depth: "infinity", "Content-Type": "application/xml" };
    if (last) headers["If-None-Match"] = `"${last.etag}"`;
    let resp;
    try {
      resp = await this.request("PROPFIND", path, { headers, body: WHOLE_PROPS, ok: last ? [207, 412] : [207] });
    } catch (err) {
      if (!(err instanceof DavError) || err.reason !== "finite_depth") throw err;
      this.byFolder.add(path);
      return null;
    }
    if (resp.status === 412 && last) return last.folders;
    /** @type {Map<string, RemoteEntry[]>} */
    const folders = new Map();
    for (const entry of parseMultistatus((await readBody(resp, "PROPFIND", path)).toString("utf8"), this.base)) {
      if (entry.path === path) continue;
      const parent = entry.path.slice(0, Math.max(entry.path.lastIndexOf("/"), 0));
      const siblings = folders.get(parent);
      if (siblings) siblings.push(entry); else folders.set(parent, [entry]);
    }
    const etag = (resp.headers.get("ETag") || "").replace(/^W\//, "").replace(/"/g, "");
    if (etag) this.wholes.set(path, { etag, folders });
    return folders;
  }

  /**
   * Todos los archivos bajo `path` (rutas relativas a `path`): de una vez (`whole`) o, si el servidor no la da entera,
   * recorriendo las carpetas.
   * @param {string} path @param {(rel: string, isDir: boolean) => boolean} [skip]
   * @param {(listed: number) => void} [seen]  cuántos elementos lleva listados (tras cada carpeta)
   * @returns {Promise<Map<string, RemoteEntry>>}
   */
  async walk(path, skip, seen) {
    const prefix = path.split("/").filter(Boolean).join("/");
    const files = new Map();
    const folders = await this.whole(prefix);
    const pending = [prefix];
    let count = 0;
    while (pending.length) {
      const dir = /** @type {string} */ (pending.shift());
      const entries = folders ? folders.get(dir) || [] : await this.list(dir);
      count += entries.length;
      if (seen) seen(count);           // cuántos lleva listados (el avance de una pasada larga)
      for (const entry of entries) {
        // Solo lo que está dentro de la carpeta pedida, con una ruta limpia: un servidor que devuelva otra cosa
        // (otra carpeta, «..») no la mete en la carpeta local (LocalFs.abs ya impide salir de ella)
        if (prefix && !entry.path.startsWith(`${prefix}/`)) continue;
        const rel = entry.path.slice(prefix.length).replace(/^\/+/, "");
        if (!rel || rel.split("/").some((p) => p === "" || p === "." || p === ".." || p.includes("\\"))) continue;
        if (skip && skip(rel, entry.isDir)) continue;
        if (entry.isDir) pending.push(entry.path);
        else files.set(rel, { ...entry, path: rel });
      }
    }
    return files;
  }

  /** @param {string} path @returns {Promise<Buffer>} */
  async get(path) {
    return (await this.download(path)).data;
  }

  /**
   * El contenido y su versión (ETag). Una descarga cortada a medias es un DavError (estado 0, `interrupted`),
   * nunca un contenido incompleto. @param {string} path @returns {Promise<{data: Buffer, etag: string}>}
   */
  async download(path) {
    const resp = await this.request("GET", path, { ok: [200] });
    const data = await readBody(resp, "GET", path);
    let etag = (resp.headers.get("ETag") || "").replace(/^W\//, "").replace(/"/g, "");
    if (!etag) {
      const entry = await this.stat(path);
      etag = entry ? entry.etag : "";
    }
    return { data, etag };
  }

  /**
   * Sube un archivo. `ifMatch`: solo si el servidor sigue teniendo esa versión; `ifNoneMatch`: solo si no
   * existe. 412 = alguien lo cambió (conflicto). @returns {Promise<string>} la versión nueva (ETag)
   * @param {string} path @param {Buffer} data @param {{ifMatch?: string, ifNoneMatch?: boolean}} [cond]
   */
  async put(path, data, cond = {}) {
    const headers = { "Content-Type": "application/octet-stream" };
    if (cond.ifMatch) headers["If-Match"] = `"${cond.ifMatch}"`;
    if (cond.ifNoneMatch) headers["If-None-Match"] = "*";
    const resp = await this.request("PUT", path, { headers, body: data, ok: [200, 201, 204] });
    const etag = (resp.headers.get("ETag") || "").replace(/^W\//, "").replace(/"/g, "");
    if (etag) return etag;
    const entry = await this.stat(path);
    return entry ? entry.etag : "";
  }

  /**
   * Crea la carpeta y las de encima que falten (la primera parte es una carpeta de StorageWeb, «home»
   * o una compartida, que ya existe). `from`: cuántas partes hay como poco (las de encima no se crean nunca:
   * la sincronización no vuelve a crear la carpeta vinculada si desaparece). @param {string} path @param {number} [from]
   */
  async mkdirs(path, from = 1) {
    const parts = path.split("/").filter(Boolean);
    for (let i = Math.max(2, from + 1); i <= parts.length; i++) {
      await this.request("MKCOL", parts.slice(0, i).join("/"), { ok: [201, 405] });  // 405 = ya existe
    }
  }

  /** Crea una carpeta (la de encima tiene que existir: 409 si no; 405 si ya existe). @param {string} path */
  async mkdir(path) {
    await this.request("MKCOL", path, { ok: [201] });
  }

  /** @param {string} path @param {{ifMatch?: string}} [cond] */
  async remove(path, cond = {}) {
    const headers = {};
    if (cond.ifMatch) headers["If-Match"] = `"${cond.ifMatch}"`;
    await this.request("DELETE", path, { headers, ok: [200, 204, 404] });
  }

  /**
   * Mueve o renombra (archivo o carpeta). Sin `overwrite`, 412 si el destino ya existe.
   * @param {string} from @param {string} to @param {{overwrite?: boolean}} [opts]
   */
  async move(from, to, opts = {}) {
    await this.transfer("MOVE", from, to, opts);
  }

  /** Copia (archivo o carpeta entera). @param {string} from @param {string} to @param {{overwrite?: boolean}} [opts] */
  async copy(from, to, opts = {}) {
    await this.transfer("COPY", from, to, opts);
  }

  /** @param {string} method @param {string} from @param {string} to @param {{overwrite?: boolean}} opts */
  async transfer(method, from, to, opts) {
    const headers = { Destination: this.url(to), Overwrite: opts.overwrite ? "T" : "F" };
    await this.request(method, from, { headers, ok: [201, 204] });
  }
}

module.exports = { AGENT_HEADER, DavClient, DavError, REASON_HEADER, SERVER_HEADER, agentHeaders, parseMultistatus, readBody, setAgent, setTrace };
