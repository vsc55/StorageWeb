// @ts-check
"use strict";
// Vincular una carpeta con una del servidor, desvincular, sincronizar ahora, abrir en el navegador y el menú.
const path = require("path");
const vscode = require("vscode");
const { SCHEME } = require("./provider");
const { parentOf } = require("./remote-fs");
const { hostOf } = require("./connections");
const { describeError } = require("./messages");
const t = vscode.l10n.t;
const common = require("./common");
const folderState = require("./folder-state");
const serverCommands = require("./server-commands");
const serverFiles = require("./server-files");
const serverRoots = require("./server-roots");
const signin = require("./signin");
const startup = require("./startup");
const statusView = require("./status");

/** @param {any} given @returns {Promise<vscode.WorkspaceFolder | undefined>} */
async function pickFolder(given, onlyLinked = false) {
  if (given && given.uri) return given;
  if (given && given.info && given.info.folder) return given.info.folder;  // nodo del panel Sincronización
  const folders = (vscode.workspace.workspaceFolders || []).filter((f) => f.uri.scheme === "file"
    && (!onlyLinked || common.folderLink(f)));
  if (!folders.length) {
    vscode.window.showInformationMessage(onlyLinked ? t("No folder is linked to StorageWeb.")
      : t("Open a folder first."));
    return undefined;
  }
  if (folders.length === 1) return folders[0];
  const choice = await vscode.window.showQuickPick(folders.map((f) => ({ label: f.name, description: f.uri.fsPath, folder: f })),
    { placeHolder: t("Folder") });
  return choice && choice.folder;
}

/** Navegar por las carpetas del servidor y elegir una (con la dirección delante). @param {import("./dav").DavClient} client */
async function pickRemoteFolder(client) {
  let current = "";
  for (;;) {
    const entries = (await client.list(current)).filter((e) => e.isDir).sort((a, b) => a.name.localeCompare(b.name));
    /** @type {(vscode.QuickPickItem & {action: string, value?: string})[]} */
    const items = [];
    if (current) {
      items.push({ label: `$(check) ${t("Use this folder")}`, description: current, action: "use" });
      items.push({ label: `$(new-folder) ${t("New folder here…")}`, action: "new" });
      items.push({ label: "$(arrow-up) ..", action: "up" });
    }
    for (const e of entries) items.push({ label: `$(folder) ${e.name}`, action: "open", value: e.path });
    const choice = await vscode.window.showQuickPick(items, {
      title: t("StorageWeb folder to synchronize with"),
      placeHolder: current ? current : t("Your personal folder («home») or a shared folder"),
      ignoreFocusOut: true,
    });
    if (!choice) return undefined;
    if (choice.action === "use") return current;
    if (choice.action === "up") current = current.split("/").slice(0, -1).join("/");
    else if (choice.action === "open") current = /** @type {string} */ (choice.value);
    else if (choice.action === "new") {
      const name = await vscode.window.showInputBox({ prompt: t("Name of the new folder"), ignoreFocusOut: true,
        validateInput: serverFiles.validName });
      if (name) {
        await client.mkdirs(`${current}/${name.trim()}`);
        return `${current}/${name.trim()}`;
      }
    }
  }
}

/** Las carpetas cuyo vínculo se está escribiendo (uri): ninguna arranca con él a medias. @type {Set<string>} */
const writing = new Set();

/** @param {vscode.WorkspaceFolder} folder */
function isWriting(folder) {
  return writing.has(folder.uri.toString());
}

/**
 * Guarda el vínculo de una carpeta (common.folderLink): su conexión (el `id`, de este equipo), el identificador de su
 * servidor (si ya se sabe; si no, startup.js lo pone en cuanto contesta) y la carpeta del servidor, por su clave y la
 * ruta de dentro; ni direcciones ni usuario. Va donde estaba (la carpeta o el espacio de trabajo) o, nuevo, en la
 * carpeta. Si cambia de carpeta o de servidor, la clave se quita primero y se pone lo último: si se corta a medias, la
 * carpeta queda sin vincular, nunca con el servidor nuevo y la carpeta de antes.
 * @param {vscode.WorkspaceFolder} folder @param {import("./connections").Connection} connection
 * @param {import("./server-roots").Target} remote @returns {Promise<boolean>} si cambió de carpeta o de servidor
 */
async function writeLink(folder, connection, remote) {
  const cfg = vscode.workspace.getConfiguration(common.SECTION, folder.uri);
  const where = cfg.inspect("serverId");
  const target = where && where.workspaceFolderValue === undefined && where.workspaceValue !== undefined
    ? vscode.ConfigurationTarget.Workspace : vscode.ConfigurationTarget.WorkspaceFolder;
  const before = common.folderLink(folder);
  const moves = !before || before.rootKey !== remote.rootKey || before.remotePath !== remote.remotePath
    || Boolean(before.serverId && connection.serverId && before.serverId !== connection.serverId);
  writing.add(folder.uri.toString());
  try {
    if (moves && cfg.get("rootKey")) await cfg.update("rootKey", undefined, target);
    await cfg.update("connectionId", connection.id, target);
    await cfg.update("serverId", connection.serverId || undefined, target);
    if (moves) {
      await cfg.update("remotePath", remote.remotePath || undefined, target);
      await cfg.update("rootKey", remote.rootKey, target);
    }
  } finally {
    writing.delete(folder.uri.toString());
  }
  return moves;
}

/**
 * Vincula una carpeta con otra del servidor (o de otro servidor): se para lo que estuviera en marcha, se guarda el
 * vínculo y, si es otra carpeta, se olvida lo que se recordaba (la primera pasada junta las dos y no borra nada).
 * @param {vscode.WorkspaceFolder} folder @param {import("./connections").Connection} connection
 * @param {import("./server-roots").Target} remote
 */
async function relink(folder, connection, remote) {
  const old = common.running.get(folder.uri.toString());
  if (old) {
    old.stop();
    await old.queue;           // el archivo que estuviera tratando: que no guarde su estado después
    common.running.delete(folder.uri.toString());
  }
  if (await writeLink(folder, connection, remote)) await folderState.forgetState(folder);
}

/** Una carpeta del servidor de una conexión, para leerla. @param {import("./connections").Connection} connection @param {import("./server-roots").Target} remote */
function remoteTextOf(connection, remote) {
  return serverRoots.textOf({ serverUrl: connection.url, username: connection.username, ...remote });
}

/** @param {vscode.WorkspaceFolder} folder @param {import("./connections").Connection} connection @param {import("./server-roots").Target} remote */
async function applyLink(folder, connection, remote) {
  await relink(folder, connection, remote);
  const text = remoteTextOf(connection, remote);
  common.log(t("{0}: linked to {1}/f/{2}", folder.name, connection.url, text));
  await startup.startFolder(folder);
  vscode.window.showInformationMessage(t("StorageWeb: «{0}» is synchronized with «{1}».", folder.name, text));
}

/**
 * ¿Seguro? si la carpeta ya estaba vinculada a otra cosa: con cuál está y con cuál quedaría.
 * @param {vscode.WorkspaceFolder} folder @param {import("./connections").Connection} connection
 * @param {import("./server-roots").Target} remote
 */
async function confirmRelink(folder, connection, remote) {
  const link = common.folderLink(folder);
  if (!link || !link.rootKey) return true;
  const change = t("Change");
  const before = [link.serverUrl && hostOf(link.serverUrl), serverRoots.textOf(link)].filter(Boolean).join(" · ");
  return (await vscode.window.showWarningMessage(
    t("«{0}» is synchronized with «{1}». Synchronize it with «{2}» instead?", folder.name, before,
      `${hostOf(connection.url)} · ${remoteTextOf(connection, remote)}`),
    { modal: true, detail: t("The first synchronization joins both folders: nothing is deleted. Files that are different on each side are treated as conflicts.") },
    change)) === change;
}

/**
 * El cliente de una conexión para vincular una carpeta: con su token o, si no hay en este equipo, entrando ahora.
 * @param {vscode.WorkspaceFolder} folder @param {import("./connections").Connection} connection
 */
async function clientToLink(folder, connection) {
  const client = await signin.clientFor(connection);
  if (client) return client;
  const credentials = await signin.askCredentials(connection.url, t("StorageWeb: link «{0}»", folder.name), connection.username);
  if (!credentials) return undefined;
  await common.store.setToken(connection, credentials.token);
  serverCommands.serverChanged(connection.id);
  return signin.clientFor(connection);
}

/**
 * Elegir la carpeta del servidor con la que sincroniza una carpeta: la clave y la ruta de dentro (`undefined`: se
 * canceló o el servidor no contesta, y se dice).
 * @param {vscode.WorkspaceFolder} folder @param {import("./connections").Connection} connection
 * @returns {Promise<import("./server-roots").Target | undefined>}
 */
async function pickTarget(folder, connection) {
  const client = await clientToLink(folder, connection);
  if (!client) return undefined;
  try {
    const roots = await serverRoots.refresh({ serverUrl: connection.url, username: connection.username }, client);
    const picked = await pickRemoteFolder(client);
    return picked ? serverRoots.targetOf(roots, picked) : undefined;
  } catch (err) {
    common.showError(err);
    return undefined;
  }
}

/**
 * «Cambiar la carpeta del servidor…»: con cuál de las carpetas de su servidor sincroniza (otra compartida, otra ruta).
 * @param {any} given un nodo de la vista de sincronización o una carpeta
 */
async function changeFolderCommand(given) {
  const folder = await pickFolder(given, true);
  const link = folder && common.folderLink(folder);
  if (!folder || !link) return;
  const connection = common.store.get(link.connectionId);
  if (!connection || (link.problem && link.problem !== "no_folder")) return startup.changeConnectionCommand(folder);
  const remote = await pickTarget(folder, connection);
  if (!remote) return;
  if (!link.problem && remote.rootKey === link.rootKey && remote.remotePath === link.remotePath) {
    vscode.window.showInformationMessage(t("StorageWeb: «{0}» is synchronized with «{1}».", folder.name, serverRoots.textOf(link)));
    return startup.startFolder(folder);
  }
  if (await confirmRelink(folder, connection, remote)) await applyLink(folder, connection, remote);
}

async function linkCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given);
  if (!folder) return;
  const connection = await serverCommands.pickConnection(true);
  if (!connection) return;
  const remote = await pickTarget(folder, connection);
  if (!remote || !(await confirmRelink(folder, connection, remote))) return;
  await applyLink(folder, connection, remote);
}

/**
 * Sincronizar una carpeta del servidor con una de este equipo: desde el panel (`path`, con la dirección delante) o desde
 * el enlace de la web (`rootKey` y `remotePath`).
 */
async function syncWithLocalCommand(/** @type {any} */ node) {
  if (!node || !node.connection || !(node.path || node.rootKey)) return;
  const { connection } = node;
  /** @type {import("./server-roots").Target} */
  let remote;
  try {
    const client = await signin.clientFor(connection);
    const roots = client ? await serverRoots.refresh({ serverUrl: connection.url, username: connection.username }, client) : [];
    remote = node.rootKey ? { rootKey: node.rootKey, remotePath: node.remotePath } : serverRoots.targetOf(roots, node.path);
  } catch (err) {
    common.showError(err);
    return;
  }
  const text = remoteTextOf(connection, remote);
  const picked = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false,
    openLabel: t("Synchronize with this folder"), title: t("Local folder to synchronize with «{0}»", text) });
  if (!picked || !picked.length) return;
  const local = picked[0];
  const folder = (vscode.workspace.workspaceFolders || []).find((f) => startup.pendingKey(f.uri) === startup.pendingKey(local));
  if (folder) {
    if (await confirmRelink(folder, connection, remote)) await applyLink(folder, connection, remote);
    return;
  }
  // Hay que abrirla en VS Code primero: se apunta y se vincula al abrirse (puede ser en otra ventana)
  const pending = common.ctx.globalState.get(common.PENDING) || {};
  pending[startup.pendingKey(local)] = { connectionId: connection.id, ...remote, at: Date.now() };
  await common.ctx.globalState.update(common.PENDING, pending);
  const here = t("Open here"), other = t("Open in a new window"), add = t("Add to this workspace");
  const options = (vscode.workspace.workspaceFolders || []).length ? [add, here, other] : [here, other];
  const choice = await vscode.window.showInformationMessage(
    t("To synchronize «{0}» it has to be open in VS Code.", path.basename(local.fsPath)),
    { modal: true, detail: t("The first synchronization joins both folders: nothing is deleted.") }, ...options);
  if (choice === add) {
    vscode.workspace.updateWorkspaceFolders((vscode.workspace.workspaceFolders || []).length, 0, { uri: local });
  } else if (choice === here || choice === other) {
    vscode.commands.executeCommand("vscode.openFolder", local, { forceNewWindow: choice === other });
  } else {
    delete pending[startup.pendingKey(local)];
    await common.ctx.globalState.update(common.PENDING, pending);
  }
}

async function unlinkCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given, true);
  if (!folder) return;
  const unlink = t("Unlink");
  const answer = await vscode.window.showWarningMessage(
    t("Stop synchronizing «{0}»? Nothing is deleted, neither here nor on the server.", folder.name),
    { modal: true }, unlink);
  if (answer !== unlink) return;
  const sync = common.running.get(folder.uri.toString());
  if (sync) {
    sync.stop();
    await sync.queue;          // el archivo que estuviera tratando: que no guarde su estado después
  }
  await folderState.forgetState(folder);
  common.running.delete(folder.uri.toString());
  const cfg = vscode.workspace.getConfiguration(common.SECTION, folder.uri);
  for (const key of ["rootKey", "remotePath", "connectionId", "serverId"]) {
    await cfg.update(key, undefined, vscode.ConfigurationTarget.WorkspaceFolder);
  }
  statusView.updateStatus();
}

async function forgetTokenCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given, true);
  if (!folder) return;
  const link = common.folderLink(folder);
  if (!link) return;
  const connection = common.store.get(link.connectionId);
  if (connection) {
    await common.store.forgetToken(connection);
    serverCommands.serverChanged(connection.id);
  }
  for (const f of vscode.workspace.workspaceFolders || []) {
    const b = common.folderLink(f);
    if (b && b.connectionId === link.connectionId) await startup.startFolder(f);
  }
  vscode.window.showInformationMessage(t("StorageWeb: the token was removed from this computer."));
}

async function syncNowCommand(/** @type {any} */ node) {
  if (node && node.info && node.info.state === "paused") {
    await statusView.setPaused([node.info.folder], false);
    return;
  }
  if (node && node.info) {
    const s = common.running.get(node.info.folder.uri.toString());
    if (s) await syncAgain(s);
    else if (node.info.state === "notoken") await linkCommand(node.info.folder);
    return;
  }
  if (!common.running.size) {
    vscode.window.showInformationMessage(t("No folder is linked to StorageWeb."), t("Synchronize a folder of this window…"))
      .then((c) => c && vscode.commands.executeCommand("storageweb.link"));
    return;
  }
  await Promise.all([...common.running.values()].map(syncAgain));
}

/**
 * La persona pide sincronizar: una pasada completa o, si se paró por un error (token, cuenta, IP, carpeta que
 * ya no está, bucle), volver a arrancarla; lo que vuelva a fallar se vuelve a avisar. @param {import("./folder-sync").FolderSync} s
 */
async function syncAgain(s, ask = true) {
  s.askAgain = ask;                           // los borrados en espera (se canceló la pregunta): se vuelve a preguntar
  if (!s.stopped && !s.halted) return s.sync();
  common.clearNotices(s.link);
  return startup.startFolder(s.folder);
}

/** @param {string} url @param {string} folderPath */
function webUrl(url, folderPath) {
  const parts = folderPath.split("/").filter((p) => p && p !== ".");
  return vscode.Uri.parse(`${url}/f/${parts.map(encodeURIComponent).join("/")}`);
}

async function openInBrowserCommand(/** @type {any} */ node) {
  if (node && node.kind === "server") return vscode.env.openExternal(vscode.Uri.parse(node.connection.url));
  if (node && node.kind === "entry") {
    return vscode.env.openExternal(webUrl(node.connection.url, node.isDir ? node.path : parentOf(node.path)));
  }
  const editor = vscode.window.activeTextEditor;
  if (!node && editor && editor.document.uri.scheme === SCHEME) {
    const connection = common.store.get(editor.document.uri.authority);
    if (connection) return vscode.env.openExternal(webUrl(connection.url, parentOf(editor.document.uri.path)));
  }
  const folder = node && node.info ? node.info.folder
    : (editor && vscode.workspace.getWorkspaceFolder(editor.document.uri)) || await pickFolder(undefined, true);
  if (!folder) return;
  const link = common.folderLink(folder);
  if (!link) return;
  let rel = "";
  if (!node && editor && vscode.workspace.getWorkspaceFolder(editor.document.uri) === folder) {
    rel = path.dirname(path.relative(folder.uri.fsPath, editor.document.uri.fsPath)).split(path.sep).join("/");
  }
  // La web va por la dirección de la carpeta: la de ahora (si el servidor no contesta, la última que dijo)
  const connection = common.store.get(link.connectionId);
  const client = connection && await signin.clientFor(connection);
  if (client) await serverRoots.refresh(link, client).catch((err) => common.debug(`${folder.name}: ${describeError(err)}`));
  const address = serverRoots.addressOf(link);
  if (!address) {
    vscode.window.showWarningMessage(t("StorageWeb: the server folder of «{0}» does not exist or you have no access to it.", folder.name));
    return;
  }
  return vscode.env.openExternal(webUrl(link.serverUrl, `${address}/${link.remotePath}/${rel}`));
}

async function menuCommand() {
  const items = [
    { label: `$(sync) ${t("Synchronize now")}`, command: "storageweb.syncNow" },
    { label: `$(link-external) ${t("Open in the browser")}`, command: "storageweb.openInBrowser" },
    { label: `$(output) ${t("Show log")}`, command: "storageweb.showLog" },
    { label: `$(list-unordered) ${t("What would it do now?")}`, command: "storageweb.preview" },
    { label: `$(git-merge) ${t("Resolve conflicts…")}`, command: "storageweb.resolveConflicts" },
    common.running.size
      ? { label: `$(debug-pause) ${t("Pause synchronization")}`, command: "storageweb.pause" }
      : { label: `$(debug-start) ${t("Resume synchronization")}`, command: "storageweb.resume" },
    { label: `$(folder-library) ${t("Change the server folder…")}`, command: "storageweb.changeFolder" },
    { label: `$(debug-disconnect) ${t("Unlink folder…")}`, command: "storageweb.unlink" },
    { label: `$(info) ${t("About StorageWeb…")}`, command: "storageweb.about" },
  ];
  const choice = await vscode.window.showQuickPick(items, { placeHolder: "StorageWeb" });
  if (choice) vscode.commands.executeCommand(choice.command);
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.applyLink = applyLink;
exports.changeFolderCommand = changeFolderCommand;
exports.isWriting = isWriting;
exports.pickTarget = pickTarget;
exports.relink = relink;
exports.writeLink = writeLink;
exports.linkCommand = linkCommand;
exports.menuCommand = menuCommand;
exports.openInBrowserCommand = openInBrowserCommand;
exports.pickFolder = pickFolder;
exports.forgetTokenCommand = forgetTokenCommand;
exports.syncAgain = syncAgain;
exports.syncNowCommand = syncNowCommand;
exports.syncWithLocalCommand = syncWithLocalCommand;
exports.unlinkCommand = unlinkCommand;
