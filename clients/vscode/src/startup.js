// @ts-check
"use strict";
// Arrancar la sincronización de las carpetas de la ventana y las vinculaciones pendientes.
const path = require("path");
const vscode = require("vscode");
const { hostOf } = require("./connections");
const t = vscode.l10n.t;
const common = require("./common");
const folderSync = require("./folder-sync");
const linking = require("./link");
const serverRoots = require("./server-roots");
const serverSettings = require("./server-settings");
const signin = require("./signin");
const statusView = require("./status");

async function startFolder(/** @type {vscode.WorkspaceFolder} */ folder) {
  if (linking.isWriting(folder)) return;        // su vínculo está a medias: quien lo escribe la arranca después
  const key = folder.uri.toString();
  const generation = (common.starts.get(key) || 0) + 1;
  common.starts.set(key, generation);
  const stopOld = () => {
    const old = common.running.get(key);
    if (old) old.stop();
    common.running.delete(key);
  };
  stopOld();
  const link = common.folderLink(folder);
  if (!link) {
    statusView.updateStatus();
    return;
  }
  if (link.problem) {          // su conexión no está, hay varias de su servidor o ya es de otro servidor
    if (await unresolved(folder, link)) return startFolder(folder);
    statusView.updateStatus();
    return;
  }
  if (common.logs("debug")) {
    // Con qué se vincula y sus ajustes (nunca el token), para buscar un problema
    // (los que valen: con lo que fija la organización)
    common.debug(`${folder.name}: starting: ${folder.uri.fsPath} ⇄ ${link.serverUrl}/f/${serverRoots.textOf(link)} (${link.rootKey}) as ${link.username}` +
      `${statusView.isPaused(folder) ? " (paused)" : ""}; settings ${JSON.stringify(common.effectiveSettings(folder.uri))}`);
  }
  if (!common.policies.serverAllowed(link.serverUrl)) {
    // Una carpeta vinculada (quizá por unos ajustes que venían con el proyecto) a un servidor que la organización no
    // permite: ni se le pregunta
    common.warn(t("{0}: not synchronized: your organization does not allow the server {1}.", folder.name, link.serverUrl));
    statusView.updateStatus();
    return;
  }
  const connection = link.connectionId ? common.store.get(link.connectionId) : undefined;
  const token = connection ? await common.store.token(connection) : undefined;
  if (common.starts.get(key) !== generation) return;  // llegó otra orden de arranque mientras tanto: manda esa
  stopOld();
  if (statusView.isPaused(folder)) {
    statusView.updateStatus();
    return;
  }
  if (!token) {
    common.log(t("{0}: linked to {1} but there is no token on this computer: run «StorageWeb: Synchronize a folder of this window…».",
      folder.name, link.serverUrl));
    statusView.updateStatus();
    return;
  }
  // Lo que dice su servidor (una vez por servidor y cuenta en la sesión; si no contesta, lo de la última vez)
  await serverSettings.ensure(link, token);
  if (common.starts.get(key) !== generation) return;
  stopOld();
  if (connection && !(await checkIdentity(folder, link, connection))) {
    statusView.updateStatus();
    return;
  }
  if (common.starts.get(key) !== generation) return;
  stopOld();
  if (common.serverBlock(link.serverUrl)) {
    // Pide usarse solo y hay otros servidores que no permite (exclusive.js): desactivado hasta que se quede solo
    common.warn(t("{0}: not synchronized: {1}", folder.name, common.blockText(link.serverUrl)));
    statusView.updateStatus();
    return;
  }
  const sync = new folderSync.FolderSync(folder, link, token);
  common.running.set(key, sync);
  sync.start();
  statusView.updateStatus();
}

/**
 * Lo que dijo el servidor de la conexión de una carpeta: se apunta en la conexión (su identificador y el de la cuenta)
 * y en el vínculo de la carpeta (la conexión, si se eligió sola por su servidor, y el identificador del servidor, en
 * cuanto se sabe). `false` si no debe sincronizar: la
 * dirección de la conexión lleva ahora a otro servidor, o su usuario es ahora otra cuenta (con lo de antes en la
 * carpeta, se subiría a otro sitio o como otra persona).
 * @param {vscode.WorkspaceFolder} folder @param {import("./common").FolderLink} link
 * @param {import("./connections").Connection} connection
 */
async function checkIdentity(folder, link, connection) {
  const said = serverSettings.identity(connection.url, connection.username);
  const serverId = said.serverId || connection.serverId;
  if (link.serverId && serverId && link.serverId !== serverId) {
    common.warn(t("{0}: not synchronized: the connection «{1}» now leads to another StorageWeb (it was {2}, now {3}).",
      folder.name, common.store.title(connection), link.serverId, serverId));
    return false;
  }
  if (connection.userUid && said.userUid && connection.userUid !== said.userUid) {
    common.warn(t("{0}: not synchronized: the user «{1}» of the connection «{2}» is now another account. Sign in again in Servers.",
      folder.name, connection.username, common.store.title(connection)));
    return false;
  }
  if (await common.store.identify(connection.id, said)) common.serversTree.refresh();
  const fresh = common.store.get(connection.id) || connection;
  const cfg = vscode.workspace.getConfiguration(common.SECTION, folder.uri);
  if (cfg.get("connectionId") !== fresh.id || (fresh.serverId && cfg.get("serverId") !== fresh.serverId)) {
    try {
      await linking.writeLink(folder, fresh, link);
      common.log(t("{0}: its link now names the connection «{1}» and the server ({2}).", folder.name,
        common.store.title(fresh), fresh.serverId || hostOf(fresh.url)));
    } catch (err) {
      // No se pudo escribir en sus ajustes (VS Code lo explica): sigue sincronizando con el vínculo que tiene
      common.logError(`${folder.name}: ${err instanceof Error ? err.message : String(err)}`);
      common.notifyOnce({ serverUrl: fresh.url, username: fresh.username }, `link-${folder.uri}`, () =>
        common.warn(t("{0}: its link could not be updated in the folder settings ({1}); it keeps synchronizing as before.",
          folder.name, err instanceof Error ? err.message : String(err))));
    }
  }
  return true;
}

/**
 * Si la carpeta del servidor de un vínculo es la misma con otra conexión: del mismo servidor, con acceso a ella y, si es
 * la personal, de la misma cuenta (`home` es otra en cada una). Si no contesta, se da por buena: lo dirá la pasada.
 * @param {import("./common").FolderLink} link @param {import("./connections").Connection} connection
 */
async function sameFolderWith(link, connection) {
  if (link.rootKey === "home" && link.username && link.username.toLowerCase() !== connection.username.toLowerCase()) return false;
  const client = await signin.clientFor(connection);
  if (!client) return true;
  let roots;
  try {
    roots = await serverRoots.refresh({ serverUrl: connection.url, username: connection.username }, client);
  } catch (err) {
    common.debug(`${common.store.title(connection)}: cannot read its folders (${err instanceof Error ? err.message : err})`);
    return true;
  }
  if (link.serverId && client.serverId && link.serverId !== client.serverId) return false;
  return roots.some((r) => r.rootKey === link.rootKey);
}

/**
 * Elegir con qué conexión sincroniza una carpeta y guardarlo en su vínculo. `connections`: las que se ofrecen (todas o
 * las de su servidor). Si la elegida es de otro servidor del que decía la carpeta, se pregunta antes (lo de la carpeta
 * se compararía con otro sitio). Si con ella no se llega a la misma carpeta (otro servidor, otra cuenta sin acceso, la
 * personal de otra persona), se elige también la carpeta. El vínculo se guarda al final, entero. `true` si se eligió.
 * @param {vscode.WorkspaceFolder} folder @param {import("./common").FolderLink} link
 * @param {import("./connections").Connection[]} connections @param {string} placeHolder
 */
async function chooseConnection(folder, link, connections, placeHolder) {
  if (!connections.length) return false;
  const picked = await vscode.window.showQuickPick(connections.map((p) => ({
    label: common.store.title(p), description: p.username,
    detail: p.serverId && link.serverId && p.serverId !== link.serverId ? t("another server") : undefined, connection: p })), {
    title: t("StorageWeb: «{0}»", folder.name), ignoreFocusOut: true, placeHolder });
  if (!picked) return false;
  const other = picked.connection.serverId && link.serverId && picked.connection.serverId !== link.serverId;
  if (other) {
    const use = t("Use it");
    const answer = await vscode.window.showWarningMessage(
      t("«{0}» was synchronized with another StorageWeb ({1}). Synchronize it with «{2}» from now on?", folder.name,
        link.serverId, common.store.title(picked.connection)),
      { modal: true, detail: t("Next you choose its folder there. The first synchronization joins both folders: nothing is deleted.") }, use);
    if (answer !== use) return false;
  }
  /** @type {import("./server-roots").Target | undefined} */
  let remote = link;
  if (other || link.problem === "no_folder" || !(await sameFolderWith(link, picked.connection))) {
    remote = await linking.pickTarget(folder, picked.connection);
    if (!remote) return false;
  }
  try {
    await linking.relink(folder, picked.connection, remote);
  } catch (err) {
    common.logError(`${folder.name}: ${err instanceof Error ? err.message : String(err)}`);                         // el texto entero de VS Code, en Salida
    common.showError(err);
    return false;
  }
  common.log(t("{0}: now synchronized through the connection «{1}».", folder.name, common.store.title(picked.connection)));
  return true;
}

/**
 * «Cambiar la conexión de una carpeta…»: elegir con cuál de las conexiones de este equipo sincroniza (también para
 * reparar un vínculo que no lleva a ninguna: la vista de sincronización la ofrece al pulsar la carpeta).
 * @param {any} [given] un nodo de la vista de sincronización o una carpeta
 */
async function changeConnectionCommand(given) {
  const folder = await linking.pickFolder(given && given.info ? given.info.folder : given, true);
  if (!folder) return;
  const link = common.folderLink(folder);
  if (!link) return;
  if (!common.store.list().length) {
    const add = t("Add a server");
    if (await vscode.window.showWarningMessage(t("StorageWeb: there are no connections on this computer yet."), add) === add) {
      vscode.commands.executeCommand("storageweb.addServer");
    }
    return;
  }
  if (await chooseConnection(folder, link, common.store.list(), t("Which connection synchronizes «{0}»?", folder.name))) {
    await startFolder(folder);
  }
}

/**
 * Una carpeta cuyo vínculo no lleva a una conexión de este equipo (common.folderLink): si hay varias de su servidor, se
 * pregunta cuál; si ninguna (le falta el servidor, o el suyo no está añadido) o la suya es ahora de otro servidor, se
 * avisa una vez con cómo repararlo: elegir una de las conexiones de este equipo o añadir el servidor. Lo elegido se
 * guarda en la carpeta. `true` si ya se puede volver a arrancar.
 * @param {vscode.WorkspaceFolder} folder @param {import("./common").FolderLink} link
 */
async function unresolved(folder, link) {
  if (link.problem === "choose") {
    return chooseConnection(folder, link, link.candidates,
      t("Which of your connections to this server synchronizes «{0}»?", folder.name));
  }
  if (link.problem === "no_folder") {
    const missing = t("StorageWeb: «{0}» is linked to a server but not to one of its folders: it is not synchronized.", folder.name);
    common.warn(missing);
    common.notifyOnce({ serverUrl: folder.uri.toString(), username: "" }, "no-folder", () => {
      const pick = t("Choose a folder…");
      vscode.window.showWarningMessage(missing, pick).then((answer) => (answer === pick
        ? vscode.commands.executeCommand("storageweb.changeFolder", folder) : undefined));
    });
    return false;
  }
  const text = link.problem === "other_server"
    ? t("StorageWeb: «{0}» is not synchronized: its connection now belongs to another StorageWeb.", folder.name)
    : link.serverId
      ? t("StorageWeb: «{0}» synchronizes with a server that is not added on this computer ({1}).", folder.name, link.serverId)
      : t("StorageWeb: «{0}» has a folder of StorageWeb but not which server or connection.", folder.name);
  common.warn(text);
  common.notifyOnce({ serverUrl: link.serverId || folder.uri.toString(), username: "" }, "no-connection", () => {
    const choose = t("Choose a connection…"), add = t("Add a server");
    const buttons = common.store.list().length ? [choose, add] : [add];
    vscode.window.showWarningMessage(text, ...buttons).then(async (answer) => {
      if (answer === add) vscode.commands.executeCommand("storageweb.addServer");
      else if (answer === choose && await chooseConnection(folder, link, common.store.list(),
        t("Which connection synchronizes «{0}»?", folder.name))) {
        await startFolder(folder);
      }
    });
  });
  return false;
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
  const connection = common.store.get(link.connectionId);
  if (!connection || common.folderLink(folder)) return false;
  await linking.applyLink(folder, connection, { rootKey: link.rootKey, remotePath: link.remotePath });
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
exports.changeConnectionCommand = changeConnectionCommand;
