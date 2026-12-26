// @ts-check
"use strict";
/**
 * StorageWeb para VS Code.
 *
 * - **Sincronizar** una carpeta del espacio de trabajo con una de StorageWeb (por WebDAV, con el usuario y
 *   un token de API): al guardar, crear, renombrar o borrar, sube o borra solo lo cambiado (con If-Match:
 *   si cambió en el servidor entre medias, no se pisa y se hace una sincronización completa); cada
 *   `storageweb.pollSeconds`, una sincronización completa; los conflictos guardan las dos versiones.
 * - **Panel lateral** con varios servidores para navegar por sus carpetas, abrir y guardar archivos
 *   directamente en el servidor (`storageweb://`, provider.js), subir, bajar, renombrar, borrar y elegir
 *   qué sincronizar.
 *
 * La lógica está en sync.js, remote-fs.js y connections.js (sin VS Code). Aquí solo la activación: registra los comandos,
 * los paneles y los vigilantes; cada pieza en su archivo: common.js (estado y avisos), signin.js (entrar),
 * server-commands.js y server-files.js (el panel de servidores), excludes.js, folder-sync.js (una carpeta
 * sincronizada), status.js (barra y pausa), startup.js, link.js (vincular), folder-state.js (su estado guardado) y
 * policy-watch.js (las directivas de la organización, policy.js), server-settings.js (lo que fija cada servidor) y
 * server-roots.js (sus carpetas: la clave con la que se vincula cada una y su dirección de ahora).
 */
const vscode = require("vscode");
const { setAgent, setTrace } = require("./dav");
const { reasonOf, describeError, needsToken } = require("./messages");
const { SCHEME, StorageWebFs } = require("./provider");
const { RemoteFs, RemoteFsError } = require("./remote-fs");
const { ConnectionStore } = require("./connections");
const { ServersTree, SyncTree } = require("./views");
const t = vscode.l10n.t;
const common = require("./common");
const excludes = require("./excludes");
const folderState = require("./folder-state");
const linking = require("./link");
const policyWatch = require("./policy-watch");
const serverSettings = require("./server-settings");
const serverCommands = require("./server-commands");
const serverFiles = require("./server-files");
const signin = require("./signin");
const startup = require("./startup");
const statusView = require("./status");

/**
 * Lo que pesa en la sincronización de una carpeta, para saber si cambió: sus ajustes como valen (con lo que fijan la
 * organización y su servidor, sin los del registro) y si la organización permite su servidor.
 * @param {vscode.WorkspaceFolder} folder
 */
function settingsKey(folder) {
  const link = common.folderLink(folder);
  return JSON.stringify({ ...common.effectiveSettings(folder.uri), logLevel: undefined, logFile: undefined,
    block: link ? common.serverBlock(link.serverUrl) : null });
}

/** Vuelve a arrancar las carpetas cuyos ajustes cambiaron (`settingsKey`). @param {vscode.ConfigurationChangeEvent} [event] */
function restartChanged(event) {
  for (const folder of vscode.workspace.workspaceFolders || []) {
    const key = settingsKey(folder);
    // Solo si cambió algo de su sincronización: el nivel del registro no la reinicia
    if ((!event || event.affectsConfiguration(common.SECTION, folder.uri)) && key !== folderKeys.get(folder.uri.toString())) {
      startup.startFolder(folder);
    }
    folderKeys.set(folder.uri.toString(), key);
  }
}

/** Cambiaron las directivas de la organización o lo que fija un servidor: se aplica lo que toquen. */
function policiesChanged() {
  serverCommands.autoAddManaged();              // los servidores que pone la organización, si se puede entrar solo
  common.applyLogSettings();
  common.fsProvider.schedule();
  common.serversTree.refresh();
  restartChanged();
  statusView.updateStatus();
}
/** Vuelve a leer las directivas (policy-watch.js) y lo que fija cada servidor (server-settings.js); si algo cambió, lo aplica. */
async function refreshAll() {
  const policies = await policyWatch.refresh();
  const servers = await serverSettings.refresh();
  if (policies || servers) policiesChanged();
}
/** @type {Map<string, string>} carpeta → sus ajustes la última vez */
const folderKeys = new Map();

/** @param {vscode.ExtensionContext} context */
function activate(context) {
  common.ctx = context;
  common.output = vscode.window.createOutputChannel("StorageWeb");
  common.applyLogSettings();                    // storageweb.logLevel (de serie, info) y storageweb.logFile (opcional): con las directivas, otra vez
  setTrace((line) => common.trace(line));       // cada petición al servidor, en el nivel trace del registro
  // Cómo se presenta al servidor: su versión, el editor y el equipo (el servidor reconoce así sus tokens)
  setAgent(`StorageWeb-Sync/${(context.extension && context.extension.packageJSON && context.extension.packageJSON.version) || "0"} ` +
    `(${vscode.env.appName || "VS Code"} ${vscode.version}; ${require("os").hostname()})`);
  // Para buscar un problema: qué versiones hay
  common.debug(`StorageWeb ${(context.extension && context.extension.packageJSON && context.extension.packageJSON.version) || "?"} · VS Code ${vscode.version} · ` +
    `${process.platform} ${require("os").release()} · Node ${process.version}`);
  common.status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  common.status.command = "storageweb.menu";
  common.store = new ConnectionStore(context.globalState, context.secrets);
  common.remote = new RemoteFs(async (id) => {
    const connection = common.store.get(id);
    if (!connection) throw new RemoteFsError("FileNotFound", "", `Unknown StorageWeb server: ${id}`);
    const reason = common.blockText(connection.url);
    if (reason) throw new RemoteFsError("NoPermissions", "", reason);
    const client = await signin.clientFor(connection);
    if (!client) throw new RemoteFsError("NoPermissions", "", "The server rejected the user or the token");
    return client;
  });
  common.fsProvider = new StorageWebFs(common.remote, (key) => common.config().get(key));
  // Los archivos abiertos de un servidor que rechaza las credenciales, la cuenta o la IP dejan de comprobarse: se avisa una vez
  common.fsProvider.onPollError = (id, err) => {
    const connection = common.store.get(id);
    if (!connection) return;
    common.notifyOnce({ serverUrl: connection.url, username: connection.username }, `poll:${reasonOf(err)}`, () => {
      const [buttons, act] = needsToken(err) ? serverCommands.tokenFixes({ serverUrl: connection.url, username: connection.username })
        : [[], () => undefined];
      vscode.window.showWarningMessage(
        t("StorageWeb: the files open from «{0}» are no longer checked for changes: {1}", common.store.title(connection), describeError(err)),
        ...buttons).then(act);
    });
  };
  common.serversTree = new ServersTree(common.store, common.remote, () => ({
    servers: () => common.policies.servers(), managed: (url) => common.policies.managed(url), blockText: common.blockText }));
  common.syncTree = new SyncTree(statusView.syncInfos);
  const serversView = vscode.window.createTreeView("storageweb.servers", { treeDataProvider: common.serversTree, showCollapseAll: true });
  const syncView = vscode.window.createTreeView("storageweb.syncs", { treeDataProvider: common.syncTree });
  const command = (/** @type {string} */ id, /** @type {(...args: any[]) => any} */ fn) =>
    vscode.commands.registerCommand(id, async (...args) => {
      try {
        return await fn(...args);
      } catch (err) {
        common.showError(err);
      }
    });
  context.subscriptions.push(
    common.output, common.status, serversView, syncView,
    vscode.workspace.registerFileSystemProvider(SCHEME, common.fsProvider, { isCaseSensitive: true }),
    common.fsProvider,
    vscode.window.registerUriHandler({ handleUri: signin.handleUri }),
    common.fsProvider.onDidChangeFile((events) => common.serversTree.changed(events)),
    command("storageweb.link", linking.linkCommand),
    command("storageweb.unlink", linking.unlinkCommand),
    command("storageweb.forgetToken", linking.forgetTokenCommand),
    command("storageweb.changeConnection", startup.changeConnectionCommand),
    command("storageweb.changeFolder", linking.changeFolderCommand),
    command("storageweb.connectionInfo", serverCommands.connectionInfoCommand),
    command("storageweb.syncNow", linking.syncNowCommand),
    command("storageweb.openInBrowser", linking.openInBrowserCommand),
    command("storageweb.showLog", () => common.output.show()),
    command("storageweb.menu", linking.menuCommand),
    command("storageweb.addServer", serverCommands.addServerCommand),
    command("storageweb.editServer", serverCommands.editServerCommand),
    command("storageweb.setToken", serverCommands.setTokenCommand),
    command("storageweb.removeServer", serverCommands.removeServerCommand),
    command("storageweb.refresh", () => common.serversTree.refresh()),
    command("storageweb.refreshNode", (node) => {
      if (node && node.connection) common.remote.forget(node.connection.id);
      common.serversTree.refresh(node && node.kind !== "message" ? node : undefined);
    }),
    command("storageweb.openRemote", (node) => node && node.connection
      && vscode.commands.executeCommand("vscode.open", serverFiles.nodeUri(node))),
    command("storageweb.newFolder", serverFiles.newFolderCommand),
    command("storageweb.uploadFiles", (node) => serverFiles.upload(node, false)),
    command("storageweb.uploadFolder", (node) => serverFiles.upload(node, true)),
    command("storageweb.download", serverFiles.downloadCommand),
    command("storageweb.rename", serverFiles.renameCommand),
    command("storageweb.delete", serverFiles.deleteCommand),
    command("storageweb.addToWorkspace", serverFiles.addToWorkspaceCommand),
    command("storageweb.syncWithLocal", linking.syncWithLocalCommand),
    command("storageweb.exclude", excludes.excludeCommand),
    command("storageweb.pause", statusView.pauseCommand),
    command("storageweb.resume", statusView.resumeCommand),
    command("storageweb.editExcludes", excludes.editExcludesCommand),
    command("storageweb.preview", folderState.previewCommand),
    command("storageweb.resolveConflicts", folderState.resolveConflictsCommand),
    command("storageweb.resetSync", folderState.resetSyncCommand),
    command("storageweb.showPolicies", () => policyWatch.showCommand(refreshAll)),
    policyWatch.watch(refreshAll),
    vscode.workspace.onDidChangeWorkspaceFolders(() => startup.startAll().then(statusView.updatePausedContext)),
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (!e.affectsConfiguration(common.SECTION)) return;
      policyWatch.noticeOverridden(e);          // cambiar lo que fija la organización no sirve: se dice
      if (e.affectsConfiguration(`${common.SECTION}.logLevel`) || e.affectsConfiguration(`${common.SECTION}.logFile`)) {
        common.applyLogSettings();
      }
      if (e.affectsConfiguration(`${common.SECTION}.refreshSeconds`)) common.fsProvider.schedule();
      restartChanged(e);
    }),
    { dispose: () => { for (const s of common.running.values()) s.stop(); common.running.clear(); } },
  );
  // Primero las directivas de la organización (mandan sobre los ajustes y pueden bloquear servidores); luego, las carpetas
  serverSettings.load();                        // lo que fijó cada servidor la última vez (sin red, vale eso)
  policyWatch.refresh().then(() => {
    common.applyLogSettings();
    common.serversTree.refresh();
    for (const folder of vscode.workspace.workspaceFolders || []) folderKeys.set(folder.uri.toString(), settingsKey(folder));
    return startup.startAll();
  }).then(statusView.updatePausedContext).then(() => serverCommands.autoAddManaged());
}

function deactivate() {
  policyWatch.stop();
  for (const s of common.running.values()) s.stop();
  common.running.clear();
  return common.flushLog();                     // lo que quedaba por escribir en el archivo de registro
}

module.exports = { activate, deactivate };
