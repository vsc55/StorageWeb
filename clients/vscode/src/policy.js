// @ts-check
"use strict";
/**
 * Las directivas de la organización: lo que un administrador fija para la extensión en todos los equipos (en
 * Windows, por directiva de grupo o Intune con las plantillas `policies/storageweb.admx`; en macOS y Linux, con un
 * archivo JSON). Mandan sobre los ajustes de la persona, que no puede cambiarlas desde VS Code.
 *
 * - Windows: el registro, `HKLM\Software\Policies\StorageWeb\VSCode` (el equipo) y luego `HKCU\…` (la persona); si
 *   las dos fijan una, la del equipo. Se lee con `reg export` (UTF-16, sin perder acentos ni otros alfabetos: `reg
 *   query` escribe en la página de códigos de la consola). Los nombres son los de `POLICIES` (`LogLevel`…); los
 *   valores, del tipo que toque (REG_DWORD 0/1 para sí/no, REG_SZ, REG_EXPAND_SZ, REG_MULTI_SZ para listas; también
 *   una lista o un objeto en JSON dentro de un REG_SZ, como las directivas de VS Code).
 * - macOS: `/Library/Application Support/StorageWeb/vscode-policy.json`; Linux: `/etc/storageweb/vscode-policy.json`.
 *   Un objeto con los mismos nombres y valores JSON.
 *
 * Un valor que no vale se ignora y se dice (`problems`). Sin VS Code: se prueba con Node.
 */

const fs = require("fs");
const path = require("path");
const { execFile } = require("child_process");
const { normalizeUrl } = require("./servers");

const manifest = require("../package.json");

const SECTION = "storageweb";
const REGISTRY_KEY = "Software\\Policies\\StorageWeb\\VSCode";
const POLICY_FILES = {
  darwin: "/Library/Application Support/StorageWeb/vscode-policy.json",
  linux: "/etc/storageweb/vscode-policy.json",
};
const SIGN_IN = ["windows", "browser", "token"];

/**
 * La forma de un valor, como la de un ajuste en `contributes.configuration` del package.json (`type`, `enum`,
 * `minimum`, `items`); `format: "servers"`: una lista de servidores («dirección  nombre»).
 * @typedef {{type: string, enum?: string[], minimum?: number, maximum?: number, items?: {type: string},
 *            default?: unknown, format?: string, markdownDescription?: string, description?: string,
 *            enumDescriptions?: string[], markdownEnumDescriptions?: string[], enumItemLabels?: string[],
 *            scope?: string}} Schema
 * @typedef {{name: string, schema: Schema, setting?: string, group?: string}} PolicyDef `group`: el título (`%cfg.group.…%`)
 *   de su categoría en el package.json, el tema
 */

/**
 * Los ajustes del package.json, por categorías (`contributes.configuration`, una lista de `{title, properties}`: el
 * tema de cada uno, que VS Code también usa para agruparlos en sus Ajustes), en su orden: ajuste completo → forma y
 * tema. @type {[string, Schema, string][]}
 */
const SETTINGS = [].concat(manifest.contributes.configuration).flatMap(
  (/** @type {{title?: string, properties?: Record<string, Schema>}} */ cat) =>
    Object.entries(cat.properties || {}).map(([full, schema]) => /** @type {[string, Schema, string]} */ ([full, schema, cat.title || ""])));

/**
 * Los ajustes que no son directivas: la vinculación de cada carpeta (es de la carpeta, no de la organización). Está en
 * el package.json (`storageweb.folderBinding`) para que StorageWeb lo lea de ahí también (settings/vscode_client.py).
 * @type {string[]}
 */
const NOT_POLICIES = manifest.storageweb.folderBinding;

/**
 * Las directivas que no son un ajuste de la extensión (lo que decide la organización: qué servidores y cómo se
 * entra). Sus textos, con los de las demás, en `policies/policies.nls*.json`.
 * @type {Record<string, Schema>}
 */
const POLICY_ONLY = {
  Servers: { type: "array", items: { type: "string" }, format: "servers" },
  AllowedServers: { type: "array", items: { type: "string" } },
  AllowInsecureServers: { type: "boolean", default: true },
  SignInWindows: { type: "boolean", default: true },
  SignInBrowser: { type: "boolean", default: true },
  SignInToken: { type: "boolean", default: true },
};

/** «logLevel» → «LogLevel» (el nombre de la directiva de un ajuste). @param {string} key */
function policyName(key) {
  return key.charAt(0).toUpperCase() + key.slice(1);
}

/**
 * Todas las directivas: las de `POLICY_ONLY` y una por cada ajuste del package.json (salvo `NOT_POLICIES`), con su
 * forma de allí: la única fuente (un ajuste nuevo es una directiva nueva; `tools/policy-templates.js` rehace las
 * plantillas de Windows).
 * @type {PolicyDef[]}
 */
const POLICIES = [
  ...Object.entries(POLICY_ONLY).map(([name, schema]) => ({ name, schema })),
  ...SETTINGS
    .map(([full, schema, group]) => ({ setting: full.slice(SECTION.length + 1), schema, group }))
    .filter((p) => !NOT_POLICIES.includes(p.setting))
    .map((p) => ({ name: policyName(p.setting), setting: p.setting, schema: p.schema, group: p.group })),
];
const BY_NAME = new Map(POLICIES.map((p) => [p.name.toLowerCase(), p]));
const BY_SETTING = new Map(POLICIES.filter((p) => p.setting).map((p) => [/** @type {string} */ (p.setting), p]));

/**
 * Lo que puede fijar un servidor de StorageWeb (página *Seguridad → VS Code* de su administración) para las carpetas
 * que sincronizan con él: los ajustes de ámbito `resource` del package.json (los de cada carpeta). Nunca los de todo
 * VS Code (el registro, su archivo) ni lo que decide la organización sobre los servidores: un servidor no manda en
 * otro. Se deriva, como `POLICIES`; StorageWeb aplica la misma regla leyendo este package.json
 * (settings/vscode_client.py): ninguna lista de ajustes se escribe dos veces.
 * @type {PolicyDef[]}
 */
const SERVER_SETTINGS = POLICIES.filter((p) => p.setting && /** @type {any} */ (p.schema).scope === "resource");

/** @typedef {{url: string, label: string}} ManagedServer */
/** @typedef {{name: string, value: unknown, source: string}} PolicyEntry */
/** @typedef {{name: string, source: string, problem: string}} PolicyProblem */

/** `%USERPROFILE%\x` → la carpeta de verdad (las variables que no existen se quedan como están). @param {string} text */
function expandEnv(text, env = process.env) {
  return text.replace(/%([^%]+)%/g, (whole, name) => {
    const key = Object.keys(env).find((k) => k.toLowerCase() === name.toLowerCase());
    return key ? String(env[key]) : whole;
  });
}

/** Una lista: tal cual, un JSON con una lista, o un texto (una línea, una entrada). @param {unknown} raw @returns {unknown[] | null} */
function asList(raw) {
  if (Array.isArray(raw)) return raw;
  if (typeof raw !== "string") return null;
  const text = raw.trim();
  if (text.startsWith("[")) {
    try {
      const parsed = JSON.parse(text);
      return Array.isArray(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
  return text.split(/\r?\n/);
}

/**
 * El valor de una directiva, comprobado con su forma: `{value}` o `{problem}` (por qué no vale). Los textos admiten
 * variables de entorno (`%USERPROFILE%`).
 * @param {PolicyDef} def @param {unknown} raw @returns {{value: unknown} | {problem: string}}
 */
function coerce(def, raw) {
  const schema = def.schema;
  if (schema.format === "servers") return servers(raw);
  switch (schema.type) {
    case "boolean": {
      if (typeof raw === "boolean") return { value: raw };
      if (typeof raw === "number" && (raw === 0 || raw === 1)) return { value: raw === 1 };
      const text = String(raw).trim().toLowerCase();
      if (["1", "true"].includes(text)) return { value: true };
      if (["0", "false"].includes(text)) return { value: false };
      return { problem: "expected true/false (1/0)" };
    }
    case "number":
    case "integer": {
      const value = typeof raw === "number" ? raw : String(raw).trim() === "" ? NaN : Number(String(raw).trim());
      if (!Number.isFinite(value) || (schema.type === "integer" && !Number.isInteger(value))) return { problem: "expected a number" };
      if (schema.minimum !== undefined && value < schema.minimum) return { problem: `the minimum is ${schema.minimum}` };
      if (schema.maximum !== undefined && value > schema.maximum) return { problem: `the maximum is ${schema.maximum}` };
      return { value };
    }
    case "string": {
      if (typeof raw !== "string") return { problem: "expected a text" };
      if (schema.enum) {
        const text = raw.trim().toLowerCase();
        return schema.enum.includes(text) ? { value: text } : { problem: `expected one of ${schema.enum.join(", ")}` };
      }
      return { value: expandEnv(raw.trim()) };
    }
    case "array": {
      const list = asList(raw);
      if (!list || list.some((/** @type {unknown} */ x) => typeof x !== "string")) return { problem: "expected a list of texts" };
      return { value: list.map((/** @type {unknown} */ x) => String(x).trim()).filter(Boolean) };
    }
    default:
      return { problem: `unknown type ${schema.type}` };
  }
}

/**
 * Los servidores de `Servers`: «https://files.empresa.es  Archivos de la empresa» (la dirección no lleva espacios;
 * el nombre, opcional) o `{url, label}`. @param {unknown} raw @returns {{value: ManagedServer[]} | {problem: string}}
 */
function servers(raw) {
  const list = asList(raw);
  if (!list) return { problem: "expected a list of addresses" };
  /** @type {ManagedServer[]} */
  const found = [];
  for (const item of list) {
    const [given, label] = typeof item === "string"
      ? [item.trim().split(/\s+/)[0] || "", item.trim().replace(/^\S+\s*/, "")]
      : item && typeof item === "object" ? [String(/** @type {any} */ (item).url || ""), String(/** @type {any} */ (item).label || "")]
        : ["", ""];
    if (!given) continue;
    const url = normalizeUrl(given);
    if (!url) return { problem: `not an http(s) address: ${given}` };
    if (!found.some((s) => s.url === url)) found.push({ url, label: label.trim() });
  }
  return { value: found };
}

/**
 * ¿Una dirección entra en una entrada de `AllowedServers`? Con esquema, esa dirección o lo que cuelga de ella
 * (`https://files.empresa.es`); sin él, por el nombre del equipo (`files.empresa.es`, `files.empresa.es:8443`,
 * `*.empresa.es` = cualquier subdominio).
 * @param {string} url normalizada @param {string} pattern
 */
function matchesServer(url, pattern) {
  const wanted = pattern.trim().toLowerCase();
  if (!wanted) return false;
  if (/^[a-z][a-z0-9+.-]*:\/\//.test(wanted)) {
    const clean = normalizeUrl(wanted);
    return Boolean(clean) && (url.toLowerCase() === clean || url.toLowerCase().startsWith(`${clean}/`));
  }
  let host, hostname;
  try {
    const u = new URL(url);
    host = u.host.toLowerCase();
    hostname = u.hostname.toLowerCase();
  } catch {
    return false;
  }
  const target = wanted.includes(":") ? host : hostname;
  if (wanted.startsWith("*.")) return target.endsWith(wanted.slice(1));
  return target === wanted;
}

class Policies {
  /**
   * @param {Map<string, PolicyEntry>} [entries] nombre de la directiva → su valor y de dónde vino
   * @param {PolicyProblem[]} [problems] lo que se ignoró
   */
  constructor(entries = new Map(), problems = []) {
    this.entries = entries;
    this.problems = problems;
  }

  /** Lo leído de las fuentes, por orden: la primera que fija una directiva manda.
   * @param {{source: string, values: Record<string, unknown>}[]} sources */
  static from(sources) {
    /** @type {Map<string, PolicyEntry>} */
    const entries = new Map();
    /** @type {PolicyProblem[]} */
    const problems = [];
    for (const { source, values } of sources) {
      for (const [given, raw] of Object.entries(values)) {
        const def = BY_NAME.get(given.toLowerCase());
        if (!def) {
          problems.push({ name: given, source, problem: "unknown policy" });
          continue;
        }
        if (entries.has(def.name)) continue;
        const checked = coerce(def, raw);
        if ("problem" in checked) problems.push({ name: def.name, source, problem: checked.problem });
        else entries.set(def.name, { name: def.name, value: checked.value, source });
      }
    }
    // Ninguna forma de entrar permitida dejaría a todos fuera: se ignoran las tres
    if (SIGN_IN.every((m) => { const e = entries.get(signInName(m)); return e && e.value === false; })) {
      for (const m of SIGN_IN) {
        const e = /** @type {PolicyEntry} */ (entries.get(signInName(m)));
        entries.delete(e.name);
        problems.push({ name: e.name, source: e.source, problem: "no way to sign in would be left: ignored" });
      }
    }
    return new Policies(entries, problems);
  }

  /** Si no hay ninguna. */
  get empty() {
    return this.entries.size === 0;
  }

  /** @param {string} name */
  get(name) {
    const entry = this.entries.get(name);
    return entry ? entry.value : undefined;
  }

  /** Lo que fija la organización para un ajuste de la extensión (`undefined`: nada). @param {string} key */
  setting(key) {
    const def = BY_SETTING.get(key);
    return def ? this.get(def.name) : undefined;
  }

  /** De dónde viene la directiva de un ajuste (`undefined`: de ninguna). @param {string} key */
  sourceOf(key) {
    const def = BY_SETTING.get(key);
    const entry = def && this.entries.get(def.name);
    return entry ? entry.source : undefined;
  }

  /**
   * El valor que vale de un ajuste, de más a menos: lo que fija la organización; lo que obliga el servidor de la carpeta
   * (`server.required`); lo que puso la persona (`ownSet`: lo tiene en sus ajustes, no es el de serie); lo que propone el
   * servidor (`server.defaults`); lo de serie de la extensión (`own` sin poner). Las listas (`exclude`) se suman: las
   * de la organización, las que obliga el servidor y, luego, las de la persona o, si no tiene, las que propone.
   * @param {string} key @param {unknown} own @param {ServerLayer} [server] (ya validado: `serverLayer`)
   * @param {boolean} [ownSet] si la persona lo puso (de serie, si `own` no es `undefined`)
   */
  effective(key, own, server, ownSet = own !== undefined) {
    const fixed = this.setting(key);
    const required = server ? server.required[key] : undefined;
    const proposed = server ? server.defaults[key] : undefined;
    if ([fixed, required, proposed, own].some(Array.isArray)) {
      const list = (/** @type {unknown} */ x) => (Array.isArray(x) ? x : []);
      return [...list(fixed), ...list(required), ...(ownSet ? list(own) : list(proposed !== undefined ? proposed : own))];
    }
    if (fixed !== undefined) return fixed;
    if (required !== undefined) return required;
    if (ownSet) return own;
    return proposed !== undefined ? proposed : own;
  }

  /** Los servidores que pone la organización. @returns {ManagedServer[]} */
  servers() {
    return /** @type {ManagedServer[]} */ (this.get("Servers") || []);
  }

  /** El servidor que pone la organización con esa dirección. @param {string} url */
  managed(url) {
    const clean = normalizeUrl(url);
    return this.servers().find((s) => s.url === clean);
  }

  /**
   * ¿Se puede usar ese servidor? Sin `AllowedServers`, cualquiera; con ella, los que encajan y los de `Servers`.
   * @param {string} url
   */
  serverAllowed(url) {
    const allowed = /** @type {string[] | undefined} */ (this.get("AllowedServers"));
    if (!allowed || !allowed.length) return true;
    const clean = normalizeUrl(url);
    if (!clean) return false;
    return Boolean(this.managed(clean)) || allowed.some((p) => matchesServer(clean, p));
  }

  /** Lo permitido, para decirlo cuando se rechaza un servidor. */
  allowedText() {
    return [...this.servers().map((s) => s.url), .../** @type {string[]} */ (this.get("AllowedServers") || [])].join(", ");
  }

  /** ¿Se puede usar un servidor sin HTTPS (preguntando antes, como siempre)? */
  insecureAllowed() {
    return this.get("AllowInsecureServers") !== false;
  }

  /** ¿Se puede entrar así? `windows` | `browser` | `token`. @param {string} method */
  signIn(method) {
    return this.get(signInName(method)) !== false;
  }

  /** Para comparar dos lecturas (si cambió algo). */
  signature() {
    return JSON.stringify([...this.entries.values()].map((e) => [e.name, e.value, e.source]));
  }

  /** Las fijadas, en el orden de `POLICIES`. @returns {PolicyEntry[]} */
  list() {
    return POLICIES.map((p) => this.entries.get(p.name))
      .filter(/** @returns {e is PolicyEntry} */ (e) => e !== undefined);
  }
}

/** @param {string} method */
function signInName(method) {
  return `SignIn${method.charAt(0).toUpperCase()}${method.slice(1)}`;
}

/**
 * Lo que manda un servidor para sus carpetas: lo que propone (`defaults`: el valor de serie, que cada persona puede
 * cambiar) y lo que obliga (`required`).
 * @typedef {{defaults: Record<string, unknown>, required: Record<string, unknown>}} ServerLayer
 */

/**
 * Lo que manda un servidor, comprobado: solo los ajustes de `SERVER_SETTINGS`, cada uno con su forma, y cada uno
 * propuesto u obligado (si viene en los dos, obligado); lo demás se ignora y se dice (`problems`).
 * @param {unknown} defaults @param {unknown} required @returns {{layer: ServerLayer, problems: string[]}}
 */
function serverLayer(defaults, required) {
  /** @type {string[]} */
  const problems = [];
  /** @param {unknown} raw @returns {Record<string, unknown>} */
  const check = (raw) => {
    /** @type {Record<string, unknown>} */
    const values = {};
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return values;
    for (const [key, value] of Object.entries(raw)) {
      const def = SERVER_SETTINGS.find((p) => p.setting === key);
      if (!def) {
        problems.push(`${key}: not something a server can set`);
        continue;
      }
      const checked = coerce(def, value);
      if ("problem" in checked) problems.push(`${key}: ${checked.problem}`);
      else values[key] = checked.value;
    }
    return values;
  };
  const layer = { defaults: check(defaults), required: check(required) };
  for (const key of Object.keys(layer.required)) delete layer.defaults[key];
  return { layer, problems };
}

// ---------- El registro de Windows ----------

/** Un texto entre comillas de un .reg (`\\` y `\"`): el texto y dónde acaba. @param {string} line @param {number} start */
function regString(line, start) {
  let out = "";
  for (let i = start + 1; i < line.length; i++) {
    const c = line[i];
    if (c === "\\" && i + 1 < line.length) {
      out += line[++i];
    } else if (c === '"') {
      return { text: out, end: i + 1 };
    } else {
      out += c;
    }
  }
  return null;
}

/** «68,00,74,00» → sus bytes. @param {string} hex */
function hexBytes(hex) {
  const parts = hex.split(",").map((h) => h.trim()).filter(Boolean);
  return Buffer.from(parts.map((h) => parseInt(h, 16)));
}

/** UTF-16 de un REG_SZ/REG_EXPAND_SZ/REG_MULTI_SZ guardado en hex, sin los ceros del final. @param {Buffer} bytes */
function utf16(bytes) {
  return bytes.toString("utf16le").replace(/\0+$/, "");
}

/**
 * Los valores de una clave en un archivo de `reg export` (sin sus subclaves): REG_SZ → texto, REG_DWORD y REG_QWORD
 * → número, REG_EXPAND_SZ → texto (las variables se expanden donde toca), REG_MULTI_SZ → lista. Lo demás (binario)
 * se salta. @param {string} text @returns {Record<string, unknown>}
 */
function parseRegExport(text) {
  /** @type {Record<string, unknown>} */
  const values = {};
  const lines = text.replace(/^﻿/, "").replace(/\\\r?\n\s*/g, "").split(/\r?\n/);
  let first = null, inKey = false;
  for (const line of lines) {
    if (line.startsWith("[")) {
      const name = line.slice(1, line.lastIndexOf("]"));
      if (first === null) first = name;
      inKey = name === first;  // solo la clave pedida, no sus subclaves
      continue;
    }
    if (!inKey || !line.startsWith('"')) continue;
    const name = regString(line, 0);
    if (!name || line[name.end] !== "=") continue;
    const rest = line.slice(name.end + 1);
    if (rest.startsWith('"')) {
      const value = regString(rest, 0);
      if (value) values[name.text] = value.text;
    } else if (rest.startsWith("dword:")) {
      values[name.text] = parseInt(rest.slice(6), 16);
    } else if (rest.startsWith("hex(b):")) {
      values[name.text] = Number(hexBytes(rest.slice(7)).readBigUInt64LE(0));
    } else if (rest.startsWith("hex(2):")) {
      values[name.text] = utf16(hexBytes(rest.slice(7)));
    } else if (rest.startsWith("hex(7):")) {
      values[name.text] = utf16(hexBytes(rest.slice(7))).split("\0").filter((/** @type {string} */ x) => x !== "");
    }
  }
  return values;
}

/**
 * Exporta una clave del registro con `reg.exe` a un archivo y lo lee (`{}` si la clave no existe).
 * @param {string} key «HKLM\…» @param {string} file dónde dejar la exportación (se borra al acabar)
 * @param {(cmd: string, args: string[]) => Promise<void>} [run]
 * @returns {Promise<Record<string, unknown>>}
 */
async function readRegistry(key, file, run = runReg) {
  try {
    await run("reg.exe", ["export", key, file, "/y"]);
  } catch {
    return {};  // la clave no existe (lo normal: no hay directivas)
  }
  try {
    return parseRegExport(fs.readFileSync(file).toString("utf16le"));
  } finally {
    fs.rmSync(file, { force: true });
  }
}

/** @param {string} cmd @param {string[]} args @returns {Promise<void>} */
function runReg(cmd, args) {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { windowsHide: true, timeout: 10000 }, (/** @type {Error | null} */ err) => (err ? reject(err) : resolve()));
  });
}

/**
 * Lee las directivas de este equipo. `dir`: una carpeta donde dejar un momento las exportaciones del registro (la
 * de la extensión). `platform`, `run` y `file`, para las pruebas.
 * @param {{dir: string, platform?: string, run?: (cmd: string, args: string[]) => Promise<void>, file?: string}} options
 * @returns {Promise<Policies>}
 */
async function read(options) {
  const platform = options.platform || process.platform;
  if (platform === "win32") {
    fs.mkdirSync(options.dir, { recursive: true });
    const stamp = `${process.pid}-${Date.now()}`;
    const [machine, user] = await Promise.all([
      readRegistry(`HKLM\\${REGISTRY_KEY}`, path.join(options.dir, `policy-hklm-${stamp}.reg`), options.run),
      readRegistry(`HKCU\\${REGISTRY_KEY}`, path.join(options.dir, `policy-hkcu-${stamp}.reg`), options.run),
    ]);
    return Policies.from([{ source: `HKLM\\${REGISTRY_KEY}`, values: machine },
      { source: `HKCU\\${REGISTRY_KEY}`, values: user }]);
  }
  const file = options.file || /** @type {Record<string, string>} */ (POLICY_FILES)[platform];
  if (!file) return new Policies();
  let text;
  try {
    text = fs.readFileSync(file, "utf8");
  } catch {
    return new Policies();  // no hay archivo: no hay directivas
  }
  try {
    const values = JSON.parse(text.replace(/^﻿/, ""));
    if (!values || typeof values !== "object" || Array.isArray(values)) throw new Error("not an object");
    return Policies.from([{ source: file, values }]);
  } catch (err) {
    return new Policies(new Map(), [{ name: "*", source: file, problem: `not valid JSON: ${err instanceof Error ? err.message : err}` }]);
  }
}

module.exports = {
  NOT_POLICIES, POLICIES, POLICY_FILES, REGISTRY_KEY, SECTION, SERVER_SETTINGS, Policies, coerce, expandEnv, matchesServer,
  parseRegExport, read, readRegistry, serverLayer,
};
