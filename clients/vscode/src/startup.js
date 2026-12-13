// @ts-check
"use strict";
// Arrancar la sincronización de las carpetas de la ventana y las vinculaciones pendientes.
const path = require("path");
const vscode = require("vscode");
const { hostOf, legacySecretKey, normalizeUrl } = require("./servers");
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
  if (bind.problem) {          // su conexión no está, hay varias de su servidor o ya es de otro servidor
    if (await unresolved(folder, bind)) return startFolder(folder);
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
  let profile = bind.connection ? common.store.get(bind.connection) : undefined;
  let token = profile ? await common.store.token(profile) : undefined;
  if (!profile && bind.legacy && normalizeUrl(bind.server)) {
    // Vinculada (con la forma de antes) sin una conexión en el panel: con su token, la conexión aparece en Servidores
    const legacy = await common.ctx.secrets.get(legacySecretKey(bind.server, bind.username));
    if (legacy) {
      profile = await common.store.add({ url: bind.server, username: bind.username }, legacy);
      await common.ctx.secrets.delete(legacySecretKey(bind.server, bind.username));
      token = legacy;
      common.serversTree.refresh();
    }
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
  // Lo que dice su servidor (una vez por servidor y cuenta en la sesión; si no contesta, lo de la última vez)
  await serverSettings.ensure(bind, token);
  if (common.starts.get(key) !== generation) return;
  stopOld();
  if (profile && !(await checkIdentity(folder, bind, profile))) {
    statusView.updateStatus();
    return;
  }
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

/**
 * Lo que dijo el servidor de la conexión de una carpeta: se apunta en la conexión (su identificador y el de la cuenta)
 * y en el vínculo de la carpeta, que pasa a la forma nueva (conexión + servidor). `false` si no debe sincronizar: la
 * dirección de la conexión lleva ahora a otro servidor, o su usuario es ahora otra cuenta (con lo de antes en la
 * carpeta, se subiría a otro sitio o como otra persona).
 * @param {vscode.WorkspaceFolder} folder @param {import("./common").Binding} bind
 * @param {import("./servers").ServerProfile} profile
 */
async function checkIdentity(folder, bind, profile) {
  const said = serverSettings.identity(profile.url, profile.username);
  const serverId = said.serverId || profile.serverId;
  if (bind.serverId && serverId && bind.serverId !== serverId) {
    common.warn(t("{0}: not synchronized: the connection «{1}» now leads to another StorageWeb (it was {2}, now {3}).",
      folder.name, common.store.title(profile), bind.serverId, serverId));
    return false;
  }
  if (profile.userUid && said.userUid && profile.userUid !== said.userUid) {
    common.warn(t("{0}: not synchronized: the user «{1}» of the connection «{2}» is now another account. Sign in again in Servers.",
      folder.name, profile.username, common.store.title(profile)));
    return false;
  }
  if (await common.store.identify(profile.id, said)) common.serversTree.refresh();
  const fresh = common.store.get(profile.id) || profile;
  const cfg = vscode.workspace.getConfiguration(common.SECTION, folder.uri);
  if (bind.legacy || cfg.get("connection") !== fresh.id || (fresh.serverId && cfg.get("server") !== fresh.serverId)) {
    try {
      await linking.writeBinding(folder, fresh, bind.remoteFolder);
      common.log(t("{0}: its link now names the connection and the server ({1}), not the address.", folder.name,
        fresh.serverId || hostOf(fresh.url)));
    } catch (err) {
      // No se pudo escribir en sus ajustes (VS Code lo explica): sigue sincronizando con el vínculo que tiene
      common.logError(`${folder.name}: ${err instanceof Error ? err.message : String(err)}`);
      common.notifyOnce({ server: fresh.url, username: fresh.username }, `binding-${folder.uri}`, () =>
        common.warn(t("{0}: its link could not be updated in the folder settings ({1}); it keeps synchronizing as before.",
          folder.name, err instanceof Error ? err.message : String(err))));
    }
  }
  return true;
}

/**
 * Elegir con qué conexión sincroniza una carpeta y guardarlo en su vínculo. `profiles`: las que se ofrecen (todas o
 * las de su servidor). Si la elegida es de otro servidor del que decía la carpeta, se pregunta antes (lo de la carpeta
 * se compararía con otro sitio). `true` si se eligió.
 * @param {vscode.WorkspaceFolder} folder @param {import("./common").Binding} bind
 * @param {import("./servers").ServerProfile[]} profiles @param {string} placeHolder
 */
async function chooseConnection(folder, bind, profiles, placeHolder) {
  if (!profiles.length) return false;
  const picked = await vscode.window.showQuickPick(profiles.map((p) => ({
    label: common.store.title(p), description: p.username,
    detail: p.serverId && bind.serverId && p.serverId !== bind.serverId ? t("another server") : undefined, profile: p })), {
    title: t("StorageWeb: «{0}»", folder.name), ignoreFocusOut: true, placeHolder });
  if (!picked) return false;
  const other = picked.profile.serverId && bind.serverId && picked.profile.serverId !== bind.serverId;
  if (other) {
    const use = t("Use it");
    const answer = await vscode.window.showWarningMessage(
      t("«{0}» was synchronized with another StorageWeb ({1}). Synchronize it with «{2}» from now on?", folder.name,
        bind.serverId, common.store.title(picked.profile)), { modal: true }, use);
    if (answer !== use) return false;
  }
  try {
    await linking.writeBinding(folder, picked.profile, bind.remoteFolder);
  } catch (err) {
    common.logError(`${folder.name}: ${err instanceof Error ? err.message : String(err)}`);                         // el texto entero de VS Code, en Salida
    common.showError(err);
    return false;
  }
  common.log(t("{0}: now synchronized through the connection «{1}».", folder.name, common.store.title(picked.profile)));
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
  const bind = common.binding(folder);
  if (!bind) return;
  if (!common.store.list().length) {
    const add = t("Add a server");
    if (await vscode.window.showWarningMessage(t("StorageWeb: there are no connections on this computer yet."), add) === add) {
      vscode.commands.executeCommand("storageweb.addServer");
    }
    return;
  }
  if (await chooseConnection(folder, bind, common.store.list(), t("Which connection synchronizes «{0}»?", folder.name))) {
    await startFolder(folder);
  }
}

/**
 * Una carpeta cuyo vínculo no lleva a una conexión de este equipo (common.binding): si hay varias de su servidor, se
 * pregunta cuál; si ninguna (le falta el servidor, o el suyo no está añadido) o la suya es ahora de otro servidor, se
 * avisa una vez con cómo repararlo: elegir una de las conexiones de este equipo o añadir el servidor. Lo elegido se
 * guarda en la carpeta. `true` si ya se puede volver a arrancar.
 * @param {vscode.WorkspaceFolder} folder @param {import("./common").Binding} bind
 */
async function unresolved(folder, bind) {
  if (bind.problem === "choose") {
    return chooseConnection(folder, bind, bind.candidates,
      t("Which of your connections to this server synchronizes «{0}»?", folder.name));
  }
  const text = bind.problem === "other_server"
    ? t("StorageWeb: «{0}» is not synchronized: its connection now belongs to another StorageWeb.", folder.name)
    : bind.serverId
      ? t("StorageWeb: «{0}» synchronizes with a server that is not added on this computer ({1}).", folder.name, bind.serverId)
      : t("StorageWeb: «{0}» has a folder of StorageWeb but not which server or connection.", folder.name);
  common.warn(text);
  common.notifyOnce({ server: bind.serverId || folder.uri.toString(), username: "" }, "no-connection", () => {
    const choose = t("Choose a connection…"), add = t("Add a server");
    const buttons = common.store.list().length ? [choose, add] : [add];
    vscode.window.showWarningMessage(text, ...buttons).then(async (answer) => {
      if (answer === add) vscode.commands.executeCommand("storageweb.addServer");
      else if (answer === choose && await chooseConnection(folder, bind, common.store.list(),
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
exports.changeConnectionCommand = changeConnectionCommand;
