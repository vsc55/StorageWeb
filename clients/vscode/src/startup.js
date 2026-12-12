// @ts-check
"use strict";
// Arrancar la sincronización de las carpetas de la ventana y las vinculaciones pendientes.
const path = require("path");
const vscode = require("vscode");
const { normalizeUrl, secretKey } = require("./servers");
const t = vscode.l10n.t;
const common = require("./common");
const folderSync = require("./folder-sync");
const linking = require("./link");
const serverSettings = require("./server-settings");
const statusView = require("./status");

async function startFolder(/** @type {vscode.WorkspaceFolder} */ folder) {
  const key = folder.uri.toString();
  const generation = (common.starts.get(key) || 0) + 1;
  common.starts.set(key, generation);
  const stopOld = () => {
    const old = common.running.get(key);
    if (old) old.stop();
    common.running.delete(key);
  };
  stopOld();
  const bind = common.binding(folder);
  if (!bind) {
    statusView.updateStatus();
    return;
  }
  if (common.logs("debug")) {
    // Con qué se vincula y sus ajustes (nunca el token), para buscar un problema
    // (los que valen: con lo que fija la organización)
    common.debug(`${folder.name}: starting: ${folder.uri.fsPath} ⇄ ${bind.server}/f/${bind.remoteFolder} as ${bind.username}` +
      `${statusView.isPaused(folder) ? " (paused)" : ""}; settings ${JSON.stringify(common.effectiveSettings(folder.uri))}`);
  }
  if (!common.policies.serverAllowed(bind.server)) {
    // Una carpeta vinculada (quizá por unos ajustes que venían con el proyecto) a un servidor que la organización no
    // permite: ni se le pregunta
    common.warn(t("{0}: not synchronized: your organization does not allow the server {1}.", folder.name, bind.server));
    statusView.updateStatus();
    return;
  }
  let token = await common.ctx.secrets.get(secretKey(bind.server, bind.username));
  let profile = common.store.find(bind.server, bind.username);
  if (!token && profile) token = await common.store.token(profile);
  if (token && !profile && normalizeUrl(bind.server)) {  // vinculada antes del panel: aparece en Servidores
    profile = await common.store.add({ url: bind.server, username: bind.username }, token);
    common.serversTree.refresh();
  }
  if (common.starts.get(key) !== generation) return;  // llegó otra orden de arranque mientras tanto: manda esa
  stopOld();
  if (statusView.isPaused(folder)) {
    statusView.updateStatus();
    return;
  }
  if (!token) {
    common.log(t("{0}: linked to {1} but there is no token on this computer: run «StorageWeb: Link folder».",
      folder.name, bind.server));
    statusView.updateStatus();
    return;
  }
  // Lo que dice su servidor (una vez por servidor en la sesión; si no contesta, lo de la última vez)
  await serverSettings.ensure(bind, token);
  if (common.starts.get(key) !== generation) return;
  stopOld();
  if (common.serverBlock(bind.server)) {
    // Pide usarse solo y hay otros servidores que no permite (exclusive.js): desactivado hasta que se quede solo
    common.warn(t("{0}: not synchronized: {1}", folder.name, common.blockText(bind.server)));
    statusView.updateStatus();
    return;
  }
  const sync = new folderSync.FolderSync(folder, bind, token);
  common.running.set(key, sync);
  sync.start();
  statusView.updateStatus();
}

/** @param {vscode.Uri} uri */
function pendingKey(uri) {
  const p = path.resolve(uri.fsPath);
  return process.platform === "win32" ? p.toLowerCase() : p;
}

/** Una vinculación pedida desde el panel para una carpeta que había que abrir antes. @param {vscode.WorkspaceFolder} folder */
async function applyPending(folder) {
  if (folder.uri.scheme !== "file") return false;
  const pending = common.ctx.globalState.get(common.PENDING) || {};
  const key = pendingKey(folder.uri);
  const link = pending[key];
  if (!link) return false;
  delete pending[key];
  for (const [k, v] of Object.entries(pending)) if (Date.now() - (v.at || 0) > 86400000) delete pending[k];
  await common.ctx.globalState.update(common.PENDING, pending);
  const profile = common.store.get(link.profile);
  if (!profile || common.binding(folder)) return false;
  await linking.applyLink(folder, profile, link.remoteFolder);
  return true;
}

async function startAll() {
  for (const folder of vscode.workspace.workspaceFolders || []) {
    if (!(await applyPending(folder))) await startFolder(folder);
  }
  for (const key of [...common.running.keys()]) {  // carpetas que ya no están en el espacio de trabajo
    if (!(vscode.workspace.workspaceFolders || []).some((f) => f.uri.toString() === key)) {
      const s = common.running.get(key);
      if (s) s.stop();
      common.running.delete(key);
    }
  }
  statusView.updateStatus();
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.pendingKey = pendingKey;
exports.startAll = startAll;
exports.startFolder = startFolder;
