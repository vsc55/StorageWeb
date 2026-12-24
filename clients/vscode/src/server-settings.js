// @ts-check
"use strict";
// Lo que dice cada servidor a la extensión (*Seguridad → VS Code* de su administración): lo que propone (el
// valor de serie, que la persona puede cambiar) y lo que obliga para las carpetas que sincronizan con él, su
// identificador y si pide usarse solo (exclusive.js). Se pide al arrancar cada carpeta (una vez por servidor en cada
// sesión), al añadir un servidor y al volver a leer las directivas (policy-watch.js: al volver a la ventana y cada 10
// minutos), a todos los servidores añadidos. Se guarda lo último recibido de cada uno (`globalState`): sin red, vale lo
// de la última vez. Solo se acepta lo que un servidor puede fijar (policy.SERVER_SETTINGS, validado con
// policy.serverLayer); common.config lo aplica por debajo de las directivas.
const vscode = require("vscode");
const { DavClient } = require("./dav");
const policy = require("./policy");
const { hostOf, normalizeUrl } = require("./servers");
const t = vscode.l10n.t;
const common = require("./common");
const signin = require("./signin");

/** globalState: dirección del servidor → {defaults, required, revision, serverId, servers} (lo último recibido). */
const KEY = "storageweb.serverSettings";
/** Cuánto se espera al servidor al arrancar una carpeta (luego vale lo guardado). */
const TIMEOUT_MS = 8000;
/** Servidores y cuentas ya preguntados en esta sesión (`dirección|usuario`): al arrancar otra carpeta no se vuelve a preguntar. */
const asked = new Set();
/** Quién es cada cuenta (`dirección|usuario` → {serverId, userUid}, lo último que dijo el servidor): startup.js lo apunta en su conexión. */
const identities = new Map();

/** @param {string} url @param {string} username */
function accountKey(url, username) {
  return `${url}|${String(username || "").toLowerCase()}`;
}

/**
 * Lo que dijo el servidor de una cuenta en esta sesión: su identificador y el de la cuenta (vacíos si aún no contestó).
 * @param {string} url @param {string} username @returns {{serverId: string, userUid: string}}
 */
function identity(url, username) {
  return identities.get(accountKey(normalizeUrl(url) || url, username)) || { serverId: "", userUid: "" };
}

/**
 * Lo que se guarda de un servidor a partir de lo que dijo (`got`, de `DavClient.clientSettings`).
 * @param {import("./dav").ClientSettings | null} got @param {string} [serverId] el de sus respuestas, si no lo dijo
 * @returns {{entry: import("./common").ServerInfo, problems: string[]}}
 */
function infoOf(got, serverId = "") {
  const { layer, problems } = policy.serverLayer(got ? got.defaults : {}, got ? got.required : {});
  return { problems, entry: { layer, revision: got ? got.revision : "", serverId: (got && got.serverId) || serverId,
    servers: got ? got.servers : { exclusive: false, allowed: [] } } };
}

/** Lo guardado de la última vez, para empezar con ello antes de preguntar. */
function load() {
  const saved = common.ctx.globalState.get(KEY) || {};
  common.serverSettings.clear();
  for (const [url, entry] of Object.entries(saved)) {
    if (!entry || typeof entry !== "object") continue;
    const servers = entry.servers && typeof entry.servers === "object" ? entry.servers : {};
    common.serverSettings.set(url, { layer: policy.serverLayer(entry.defaults, entry.required).layer,
      revision: String(entry.revision || ""), serverId: String(entry.serverId || ""),
      servers: { exclusive: servers.exclusive === true, allowed: Array.isArray(servers.allowed) ? servers.allowed.map(String) : [] } });
  }
}

/** Lo que dice un servidor, en una línea para el registro. @param {import("./common").ServerInfo} info */
function describe(info) {
  const parts = [...Object.entries(info.layer.required).map(([k, v]) => `${k}=${JSON.stringify(v)} (required)`),
    ...Object.entries(info.layer.defaults).map(([k, v]) => `${k}=${JSON.stringify(v)}`)];
  if (info.servers.exclusive) parts.push(`only this server${info.servers.allowed.length ? ` (+ ${info.servers.allowed.join(", ")})` : ""}`);
  return parts.join(", ");
}

/**
 * Guarda lo que dijo un servidor. `true` si cambió. @param {string} url (normalizada)
 * @param {import("./dav").ClientSettings | null} got @param {string} [serverId]
 */
async function remember(url, got, serverId = "") {
  const { entry, problems } = infoOf(got, serverId);
  for (const problem of problems) common.warn(t("{0} sends a setting the extension does not accept: {1}", hostOf(url), problem));
  const old = common.serverSettings.get(url);
  const changed = JSON.stringify(old ? [old.layer, old.servers, old.serverId] : [{ defaults: {}, required: {} }, { exclusive: false, allowed: [] }, ""])
    !== JSON.stringify([entry.layer, entry.servers, entry.serverId]);
  common.serverSettings.set(url, entry);
  const saved = { ...(common.ctx.globalState.get(KEY) || {}) };
  saved[url] = { ...entry.layer, revision: entry.revision, serverId: entry.serverId, servers: entry.servers };
  await common.ctx.globalState.update(KEY, saved);
  if (changed) {
    const said = describe(entry);
    common.log(said ? t("{0} sets: {1}", hostOf(url), said) : t("{0} sets nothing: your settings apply", hostOf(url)));
  }
  return changed;
}

/**
 * Pide al servidor lo que dice (con el cliente de una cuenta suya) y lo guarda. `true` si cambió. Si no contesta, se
 * queda lo de antes. @param {string} server @param {DavClient} client
 */
async function fetchFrom(server, client) {
  const url = normalizeUrl(server);
  if (!url) return false;
  let got;
  try {
    got = await exports.request(client);
  } catch (err) {
    common.debug(`${hostOf(url)}: cannot read the settings it sets (${err instanceof Error ? err.message : err}); using the last ones`);
    return false;
  }
  asked.add(accountKey(url, client.username));
  identities.set(accountKey(url, client.username), { serverId: (got && got.serverId) || client.serverId,
    userUid: (got && got.userUid) || "" });
  return remember(url, got, client.serverId);
}

/**
 * Antes de arrancar una carpeta: lo que dice su servidor, si aún no se preguntó en esta sesión.
 * @param {{server: string, username: string}} bind @param {string} token
 */
async function ensure(bind, token) {
  const url = normalizeUrl(bind.server);
  if (!url || asked.has(accountKey(url, bind.username))) return false;
  return fetchFrom(url, new DavClient(url, bind.username, token, { timeoutMs: TIMEOUT_MS }));
}

/**
 * Vuelve a preguntar a todos los servidores añadidos y a los de las carpetas en marcha (una vez cada uno): de todos
 * hace falta saber si piden estar solos. `true` si algo cambió.
 */
async function refresh() {
  /** Una vez por cuenta (`dirección|usuario`): cada una dice quién es. @type {Map<string, {url: string, client: DavClient}>} */
  const clients = new Map();
  for (const sync of common.running.values()) {
    const url = normalizeUrl(sync.bind.server);
    if (url && !clients.has(accountKey(url, sync.bind.username))) {
      clients.set(accountKey(url, sync.bind.username), { url, client: sync.client });
    }
  }
  for (const profile of common.store.list()) {
    if (clients.has(accountKey(profile.url, profile.username))) continue;
    const client = await signin.clientFor(profile);
    if (client && !client.refused) {    // ni una cuyo token ya rechazó el servidor (DavClient.refused)
      clients.set(accountKey(profile.url, profile.username), { url: profile.url, client });
    }
  }
  let changed = false;
  for (const { url, client } of clients.values()) if (await fetchFrom(url, client)) changed = true;
  // Quién es cada conexión (su servidor y su cuenta), también las que no tienen carpetas abiertas: lo enseña
  // «Información de la conexión» y una carpeta de otro equipo encuentra la suya por su servidor (common.binding)
  let identified = false;
  for (const profile of common.store.list()) {
    if (await common.store.identify(profile.id, identity(profile.url, profile.username))) identified = true;
  }
  if (identified) common.serversTree.refresh();
  return changed;
}

/**
 * Cómo se pide (los tests ponen otra). @type {(client: DavClient) => Promise<import("./dav").ClientSettings | null>}
 */
exports.request = (client) => client.clientSettings("vscode");

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.ensure = ensure;
exports.identity = identity;
exports.load = load;
exports.refresh = refresh;
exports.remember = remember;
