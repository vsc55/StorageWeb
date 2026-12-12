// @ts-check
"use strict";
// Lo que comparten las piezas de la extensión: constantes, el estado del proceso (contexto, panel, barra,
// servidores, carpetas en marcha) y los avisos de una vez.
const vscode = require("vscode");
const { describe } = require("./messages");
const { normalizeUrl } = require("./servers");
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
/** @type {vscode.OutputChannel} */
exports.output = /** @type {any} */ (undefined);
/** @type {vscode.StatusBarItem} */
exports.status = /** @type {any} */ (undefined);
/** @type {vscode.ExtensionContext} */
exports.ctx = /** @type {any} */ (undefined);
/** @type {import("./servers").ServerStore} */
exports.store = /** @type {any} */ (undefined);
/** @type {import("./remotefs").RemoteFs} */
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
 * @type {Map<string, {server: string, verifier: string, done: (result: {code?: string, error?: string}) => void}>}
 */
const signIns = new Map();

function log(message) {
  exports.output.appendLine(`[${new Date().toLocaleTimeString()}] ${message}`);
}

/** @param {vscode.WorkspaceFolder} folder */
function binding(folder) {
  if (folder.uri.scheme !== "file") return null;  // una carpeta del servidor añadida al espacio de trabajo
  const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
  const server = (cfg.get("server") || "").toString().replace(/\/+$/, "");
  const username = (cfg.get("username") || "").toString();
  const remoteFolder = (cfg.get("remoteFolder") || "").toString().replace(/^\/+|\/+$/g, "");
  return server && username && remoteFolder ? { server, username, remoteFolder } : null;
}

/** @param {unknown} err */
function showError(err) {
  vscode.window.showErrorMessage(t("StorageWeb: {0}", describe(err)));
}

/** @param {{server: string, username: string}} who */
function noticePrefix(who) {
  return `${normalizeUrl(who.server) || who.server}|${who.username.toLowerCase()}|`;
}

/**
 * Muestra un aviso sobre un servidor y usuario solo si no se ha mostrado ya (ver `notified`).
 * @param {{server: string, username: string}} who @param {string} reason @param {() => void} show
 */
function notifyOnce(who, reason, show) {
  const key = noticePrefix(who) + reason;
  if (notified.has(key)) return;
  notified.add(key);
  show();
}

/** Lo de ese servidor y usuario se vuelve a avisar si vuelve a pasar. @param {{server: string, username: string}} who */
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
 * @param {string} folder @param {{here: string[], server: string[]}} where @returns {Promise<boolean | null>}
 */
async function askDeletes(folder, where) {
  const here = where.here.length, server = where.server.length;
  let message, remove, keep;
  const details = [];
  if (here) details.push(t("Deleted on this computer: {0}", someNames(where.here)));
  if (server) details.push(t("Deleted on the server: {0}", someNames(where.server)));
  if (here && !server) {
    message = t("StorageWeb: {0} files of «{1}» were deleted on this computer. Delete them on the server too?", here, folder);
    remove = t("Delete them on the server");
    keep = t("Do not delete (download them again)");
    details.push(t("If you do not delete them on the server, they are downloaded to this computer again."));
  } else if (server && !here) {
    message = t("StorageWeb: {0} files of «{1}» were deleted on the server. Delete them on this computer too?", server, folder);
    remove = t("Delete them on this computer");
    keep = t("Do not delete (upload them again)");
    details.push(t("If you do not delete them on this computer, they are uploaded to the server again."));
  } else {
    message = t("StorageWeb: in «{0}», {1} files were deleted on this computer and {2} on the server. Delete each one on the other side too?",
      folder, here, server);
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
exports.binding = binding;
exports.clearNotices = clearNotices;
exports.clients = clients;
exports.log = log;
exports.notifyOnce = notifyOnce;
exports.resumed = resumed;
exports.running = running;
exports.showError = showError;
exports.signIns = signIns;
exports.someNames = someNames;
exports.starts = starts;
