// @ts-check
"use strict";
// Lo que comparten las piezas de la extensión: constantes, el estado del proceso (contexto, panel, barra,
// servidores, carpetas en marcha) y los avisos de una vez.
const vscode = require("vscode");
const exclusive = require("./exclusive");
const logfile = require("./log-file");
const policy = require("./policy");
const { describeError } = require("./messages");
const { isRootKey, normalizeUrl } = require("./connections");
const t = vscode.l10n.t;

const SECTION = "storageweb";
const PENDING = "storageweb.pendingLinks";
const SIGN_IN_MINUTES = 5;
const IGNORE_FILE = ".storagewebignore";
const PAUSED = "storageweb.paused";
/** Carpeta → cuándo se pausó (el aviso al reanudar dice cuánto tiempo llevaba). */
const PAUSED_AT = "storageweb.pausedAt";
/** Carpetas que se acaban de reanudar → desde cuándo estaban en pausa (FolderSync lo recoge al arrancar). */
const resumed = new Map();
/** Dirección del servidor → lo que se pidió a Microsoft la primera vez que se entró con la cuenta de Windows. */
const WINDOWS_PINS = "storageweb.windowsSignIn";
const THROTTLED_RETRY_MINUTES = 5;
const MAX_NAMES = 5;

// El estado del proceso: lo asigna activate (extension.js) en este mismo objeto, y todas las piezas lo leen
// de aquí (common.ctx, common.store…)
/** @type {import("./policy").Policies} las directivas de la organización (policy.js; las lee policy-watch.js) */
exports.policies = new policy.Policies();
/**
 * Lo que dice un servidor (server-settings.js): lo que propone y obliga a sus carpetas (ya validado), su huella, su
 * identificador y si pide usarse solo (con los que permite, por su identificador).
 * @typedef {{layer: import("./policy").ServerLayer, revision: string, serverId: string,
 *            servers: {exclusive: boolean, allowedIds: string[]}}} ServerInfo
 */
/** @type {Map<string, ServerInfo>} dirección del servidor → lo que dice */
exports.serverSettings = new Map();
/** @type {vscode.OutputChannel} */
exports.output = /** @type {any} */ (undefined);
/** @type {vscode.StatusBarItem} */
exports.status = /** @type {any} */ (undefined);
/** @type {vscode.ExtensionContext} */
exports.ctx = /** @type {any} */ (undefined);
/** @type {import("./connections").ConnectionStore} */
exports.store = /** @type {any} */ (undefined);
/** @type {import("./remote-fs").RemoteFs} */
exports.remote = /** @type {any} */ (undefined);
/** @type {import("./views").ServersTree} */
exports.serversTree = /** @type {any} */ (undefined);
/** @type {import("./views").SyncTree} */
exports.syncTree = /** @type {any} */ (undefined);
/** @type {import("./provider").StorageWebFs} */
exports.fsProvider = /** @type {any} */ (undefined);
/**
 * Avisos ya mostrados de un servidor y usuario («servidor|usuario|motivo»): la cuenta desactivada, el token
 * caducado o la IP bloqueada se avisan una vez aunque haya varias carpetas o vueltas, hasta que algo vuelve
 * a funcionar, se cambia el token o la persona pide sincronizar.
 * @type {Set<string>}
 */
const notified = new Set();
/** @type {Map<string, import("./folder-sync").FolderSync>} carpeta (uri) → su sincronización */
const running = new Map();
/** @type {Map<string, number>} última orden de arranque por carpeta (guardar la configuración la repite) */
const starts = new Map();
/** @type {Map<string, {key: string, client: import("./dav").DavClient}>} servidor (id) → su cliente WebDAV */
const clients = new Map();
/**
 * Inicios de sesión en el navegador esperando la vuelta (state → lo necesario para canjearla).
 * @type {Map<string, {serverUrl: string, verifier: string, done: (result: {code?: string, error?: string}) => void}>}
 */
const signIns = new Map();

/**
 * El registro «StorageWeb» del panel Salida, por niveles, según el ajuste ``storageweb.logLevel`` (de serie ``info``;
 * cambiarlo se aplica al momento, ``applyLogSettings``; con ``storageweb.logFile``, también en ese archivo, log-file.js): ``logError`` y ``warn`` lo que falló o no se pudo hacer, ``log``
 * lo de siempre (lo subido, bajado, borrado, los conflictos), ``debug`` cómo va cada pasada (por qué empieza, sus fases
 * con lo que tardaron, el plan, el resumen, los cambios vistos) y ``trace`` cada petición al servidor. Cada línea, con
 * su hora y su nivel.
 */
/** @type {Record<string, number>} */
const LOG_LEVELS = { error: 0, warn: 1, info: 2, debug: 3, trace: 4 };
let logLevel = LOG_LEVELS.info;

/** @type {import("./log-file").LogFile | null} el archivo de ``storageweb.logFile``, si hay */
let logFile = null;

/**
 * Los ajustes del registro: el nivel (``storageweb.logLevel``; uno que no existe, ``info``) y el archivo
 * (``storageweb.logFile``, opcional: vacío, solo el panel). Cambiar de archivo escribe antes lo pendiente en el otro.
 */
function applyLogSettings() {
  const cfg = config();
  const wanted = String(cfg.get("logLevel") || "info");
  logLevel = Object.prototype.hasOwnProperty.call(LOG_LEVELS, wanted) ? LOG_LEVELS[wanted] : LOG_LEVELS.info;
  const target = logfile.expand(String(cfg.get("logFile") || ""));
  if ((logFile && logFile.file) === (target || undefined)) return;
  if (logFile) logFile.flush();
  logFile = target ? new logfile.LogFile(target, {
    onError: (message) => exports.output && exports.output.appendLine(
      `[${new Date().toLocaleTimeString()}] [error] cannot write the log file ${target}: ${message}`),
  }) : null;
}

/** Escribe ya lo pendiente del archivo de registro (al cerrar la extensión). */
function flushLog() {
  return logFile ? logFile.flush() : Promise.resolve();
}

/** Si se apunta lo de ese nivel (para no componer lo que no se va a ver). @param {string} level */
function logs(level) {
  return LOG_LEVELS[level] <= logLevel;
}

/** @param {string} level @param {string} message */
function write(level, message) {
  if (!logs(level) || !exports.output) return;
  exports.output.appendLine(`[${new Date().toLocaleTimeString()}] [${level}] ${message}`);
  // En el archivo, con la fecha entera (puede abarcar días y equipos): «2026-12-12T13:05:41.120Z [debug] …»
  if (logFile) logFile.write(`${new Date().toISOString()} [${level}] ${message}`);
}

/** @param {string} message */
function log(message) {
  write("info", message);
}

/** @param {string} message */
function warn(message) {
  write("warn", message);
}

/** @param {string} message */
function logError(message) {
  write("error", message);
}

/** @param {string} message */
function debug(message) {
  write("debug", message);
}

/** @param {string} message */
function trace(message) {
  write("trace", message);
}

/**
 * Lo que propone y obliga el servidor de una carpeta (el de su `storageweb.serverId`), o `undefined`.
 * @param {vscode.WorkspaceConfiguration} cfg @returns {import("./policy").ServerLayer | undefined}
 */
function serverLayerOf(cfg) {
  const url = resolve(cfg).serverUrl;
  const found = url ? exports.serverSettings.get(url) : undefined;
  return found ? found.layer : undefined;
}

/**
 * Los servidores que se usan en esta extensión: los añadidos y los de las carpetas vinculadas, con lo que se sabe de
 * cada uno (su identificador y si pide estar solo; sin preguntarle aún, nada). @returns {import("./exclusive").KnownServer[]}
 */
function knownServers() {
  /** @type {Map<string, import("./exclusive").KnownServer>} */
  const found = new Map();
  const add = (/** @type {string} */ raw, /** @type {string} */ label) => {
    const url = normalizeUrl(raw);
    if (!url || found.has(url)) return;
    const info = exports.serverSettings.get(url);
    found.set(url, { url, label, id: info ? info.serverId : "", exclusive: Boolean(info && info.servers.exclusive),
      allowedIds: info ? info.servers.allowedIds : [] });
  };
  if (exports.store) for (const p of exports.store.list()) add(p.url, exports.store.title(p));
  for (const folder of vscode.workspace.workspaceFolders || []) {
    const link = folderLink(folder);
    if (link) add(link.serverUrl, link.serverUrl);
  }
  return [...found.values()];
}

/**
 * Por qué no se usa un servidor, o `null` si se usa: la organización no lo permite (`policy`) o pide estar solo y hay
 * otros que no permite (`exclusive`, con quién choca). @param {string} url
 * @returns {{reason: "policy"} | {reason: "exclusive", with: string[]} | null}
 */
function serverBlock(url) {
  if (!exports.policies.serverAllowed(url)) return { reason: "policy" };
  const clean = normalizeUrl(url);
  const clash = clean ? exclusive.disabled(exports.policies, knownServers()).get(clean) : undefined;
  return clash ? { reason: "exclusive", with: clash.map((k) => k.label || k.url) } : null;
}

/** Por qué no se usa un servidor, en una frase (vacía si se usa). @param {string} url */
function blockText(url) {
  const block = serverBlock(url);
  if (!block) return "";
  if (block.reason === "policy") return t("your organization does not allow this server");
  return t("disabled: this server asks to be used alone, and there are others ({0})", block.with.join(", "));
}

/**
 * Si la persona puso ese ajuste (en sus ajustes, los del espacio de trabajo o los de la carpeta), no el de serie: lo
 * que propone el servidor solo vale si no lo puso. @param {vscode.WorkspaceConfiguration} cfg @param {string} key
 */
function ownSet(cfg, key) {
  if (typeof cfg.inspect !== "function") return cfg.get(key) !== undefined;
  const seen = /** @type {any} */ (cfg.inspect(key));
  return Boolean(seen) && [seen.globalValue, seen.workspaceValue, seen.workspaceFolderValue,
    seen.globalLanguageValue, seen.workspaceLanguageValue, seen.workspaceFolderLanguageValue].some((v) => v !== undefined);
}

/**
 * Los ajustes de la extensión (de una carpeta, si se da) como valen, de más a menos: lo que fija la organización
 * (policy.js), lo que obliga el servidor de la carpeta (server-settings.js), lo que puso la persona, lo que propone el
 * servidor y lo de serie. Las exclusiones se suman. Toda lectura de un ajuste pasa por aquí (las escrituras, por
 * `vscode.workspace.getConfiguration`). @param {vscode.Uri} [uri]
 */
function config(uri) {
  const cfg = vscode.workspace.getConfiguration(SECTION, uri);
  const server = uri ? serverLayerOf(cfg) : undefined;
  return {
    /** @param {string} key @returns {any} */
    get: (key) => exports.policies.effective(key, cfg.get(key), server, ownSet(cfg, key)),
  };
}

/**
 * Todos los ajustes de una carpeta como valen (para saber si cambió algo y para el registro).
 * @param {vscode.Uri} [uri] @returns {Record<string, unknown>}
 */
function effectiveSettings(uri) {
  const cfg = vscode.workspace.getConfiguration(SECTION, uri);
  const own = JSON.parse(JSON.stringify(cfg) || "{}");
  const server = uri ? serverLayerOf(cfg) : undefined;
  for (const def of policy.POLICIES) {
    if (def.setting) own[def.setting] = exports.policies.effective(def.setting, own[def.setting], server, ownSet(cfg, def.setting));
  }
  return own;
}

/**
 * Con qué sincroniza una carpeta. En su `.vscode/settings.json` va su vínculo: `storageweb.connectionId` (el `id` de
 * una conexión de este equipo: connections.js), `storageweb.serverId` (el identificador del servidor de StorageWeb, el de
 * X-StorageWeb-Server: el mismo aunque cambie su dirección), `storageweb.rootKey` (la carpeta: `home` o el uid de una
 * compartida, el mismo aunque el administrador cambie su dirección) y `storageweb.remotePath` (la ruta de dentro; vacía,
 * la carpeta entera). `remoteFolder` junta las dos (`<rootKey>/<remotePath>`): con ella se piden las cosas al servidor;
 * para enseñarla, serverRoots.textOf. La dirección del servidor, el usuario y el token son de la conexión. Si la conexión no está (la carpeta viene de otro equipo, o se quitó y se volvió a
 * añadir), vale la de ese servidor si hay una sola (`problem` `choose` si hay varias: se pregunta cuál; `unknown`
 * si ninguna, o si le falta el servidor: se ofrece elegir una de las conexiones o añadir el servidor). Una conexión que ahora es de otro servidor no se usa (`other_server`).
 * Con conexión pero sin una carpeta que valga, `no_folder`: se ofrece elegirla.
 * @typedef {{serverUrl: string, username: string, rootKey: string, remotePath: string, remoteFolder: string,
 *   connectionId: string, serverId: string, problem: "" | "unknown" | "choose" | "other_server" | "no_folder",
 *   candidates: import("./connections").Connection[]}} FolderLink
 * @param {vscode.WorkspaceConfiguration} cfg @returns {FolderLink}
 */
function resolve(cfg) {
  const raw = String(cfg.get("serverId") || "").trim();
  const rootKey = String(cfg.get("rootKey") || "").trim().toLowerCase();
  const inside = String(cfg.get("remotePath") || "").split(/[\\/]/).filter(Boolean);
  const remotePath = inside.join("/");
  const all = exports.store ? exports.store.list() : [];
  /** @type {FolderLink} */
  const out = { serverUrl: "", username: "", rootKey, remotePath,
    remoteFolder: [rootKey, remotePath].filter(Boolean).join("/"), connectionId: String(cfg.get("connectionId") || ""),
    serverId: raw, problem: "", candidates: [] };
  let connection = all.find((p) => p.id === out.connectionId);
  if (connection && raw && connection.serverId && connection.serverId !== raw) return { ...out, problem: "other_server" };
  if (!connection) {
    out.candidates = raw ? all.filter((p) => p.serverId === raw) : [];
    if (out.candidates.length !== 1) return { ...out, problem: out.candidates.length ? "choose" : "unknown" };
    connection = out.candidates[0];
  }
  const valid = isRootKey(rootKey) && !inside.some((p) => p === "." || p === "..");
  return { ...out, serverUrl: connection.url, username: connection.username, connectionId: connection.id,
    problem: valid ? "" : "no_folder" };
}

/** El vínculo de una carpeta (:func:`resolve`), o `null` si no está vinculada. @param {vscode.WorkspaceFolder} folder */
function folderLink(folder) {
  if (folder.uri.scheme !== "file") return null;  // una carpeta del servidor añadida al espacio de trabajo
  const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
  const found = resolve(cfg);
  if (!found.rootKey && !found.connectionId && !found.serverId) return null;
  return found;          // sin servidor ni conexión, o con unos que no están aquí: `problem`, se puede reparar (startup.js)
}

/** @param {unknown} err */
function showError(err) {
  vscode.window.showErrorMessage(t("StorageWeb: {0}", describeError(err)));
}

/** @param {{serverUrl: string, username: string}} who */
function noticePrefix(who) {
  return `${normalizeUrl(who.serverUrl) || who.serverUrl}|${who.username.toLowerCase()}|`;
}

/**
 * Muestra un aviso sobre un servidor y usuario solo si no se ha mostrado ya (ver `notified`).
 * @param {{serverUrl: string, username: string}} who @param {string} reason @param {() => void} show
 */
function notifyOnce(who, reason, show) {
  const key = noticePrefix(who) + reason;
  if (notified.has(key)) return;
  notified.add(key);
  show();
}

/** Lo de ese servidor y usuario se vuelve a avisar si vuelve a pasar. @param {{serverUrl: string, username: string}} who */
function clearNotices(who) {
  const prefix = noticePrefix(who);
  for (const key of [...notified]) if (key.startsWith(prefix)) notified.delete(key);
}

/** Una lista de nombres para un aviso: los primeros y cuántos más. @param {string[]} paths */
function someNames(paths) {
  const names = paths.slice(0, MAX_NAMES).map((p) => p.split("/").pop() || p).join(", ");
  return paths.length > MAX_NAMES ? t("{0} and {1} more", names, paths.length - MAX_NAMES) : names;
}

/**
 * Muchos borrados de golpe: se pregunta antes de seguir, diciendo dónde se borraron (en este ordenador o en el
 * servidor), dónde se borrarían ahora, algunos nombres y qué hace cada botón. `true` borrar, `false` recuperar,
 * `null` Cancelar (o cerrar el aviso): no se hace nada.
 * @param {string} folder @param {{local: string[], remote: string[]}} where @returns {Promise<boolean | null>}
 */
async function askDeletes(folder, where) {
  const local = where.local.length, remote = where.remote.length;
  let message, remove, keep;
  const details = [];
  if (local) details.push(t("Deleted on this computer: {0}", someNames(where.local)));
  if (remote) details.push(t("Deleted on the server: {0}", someNames(where.remote)));
  if (local && !remote) {
    message = t("StorageWeb: {0} files of «{1}» were deleted on this computer. Delete them on the server too?", local, folder);
    remove = t("Delete them on the server");
    keep = t("Do not delete (download them again)");
    details.push(t("If you do not delete them on the server, they are downloaded to this computer again."));
  } else if (remote && !local) {
    message = t("StorageWeb: {0} files of «{1}» were deleted on the server. Delete them on this computer too?", remote, folder);
    remove = t("Delete them on this computer");
    keep = t("Do not delete (upload them again)");
    details.push(t("If you do not delete them on this computer, they are uploaded to the server again."));
  } else {
    message = t("StorageWeb: in «{0}», {1} files were deleted on this computer and {2} on the server. Delete each one on the other side too?",
      folder, local, remote);
    remove = t("Delete them");
    keep = t("Do not delete (restore them)");
    details.push(t("If you do not delete them, the ones deleted on this computer are downloaded again and the ones deleted on the server are uploaded again."));
  }
  details.push(t("Cancel: nothing is deleted or restored for now."));
  const answer = await vscode.window.showWarningMessage(message, { modal: true, detail: details.join("\n\n") }, remove, keep);
  return answer === remove ? true : answer === keep ? false : null;
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.IGNORE_FILE = IGNORE_FILE;
exports.PAUSED = PAUSED;
exports.PAUSED_AT = PAUSED_AT;
exports.PENDING = PENDING;
exports.SECTION = SECTION;
exports.SIGN_IN_MINUTES = SIGN_IN_MINUTES;
exports.THROTTLED_RETRY_MINUTES = THROTTLED_RETRY_MINUTES;
exports.WINDOWS_PINS = WINDOWS_PINS;
exports.askDeletes = askDeletes;
exports.folderLink = folderLink;
exports.clearNotices = clearNotices;
exports.clients = clients;
exports.config = config;
exports.effectiveSettings = effectiveSettings;
exports.knownServers = knownServers;
exports.serverBlock = serverBlock;
exports.blockText = blockText;
exports.serverLayerOf = serverLayerOf;
exports.log = log;
exports.warn = warn;
exports.logError = logError;
exports.debug = debug;
exports.trace = trace;
exports.logs = logs;
exports.applyLogSettings = applyLogSettings;
exports.flushLog = flushLog;
exports.notifyOnce = notifyOnce;
exports.resumed = resumed;
exports.running = running;
exports.showError = showError;
exports.signIns = signIns;
exports.someNames = someNames;
exports.starts = starts;
