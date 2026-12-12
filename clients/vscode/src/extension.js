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
 * La lógica está en sync.js, remotefs.js y servers.js (sin VS Code). Aquí solo la activación: registra los comandos,
 * los paneles y los vigilantes; cada pieza en su archivo: common.js (estado y avisos), signin.js (entrar),
 * server-commands.js y server-files.js (el panel de servidores), excludes.js, folder-sync.js (una carpeta
 * sincronizada), status.js (barra y pausa), startup.js, link.js (vincular) y folder-state.js (su estado guardado).
 */
const vscode = require("vscode");
const { codeOf, describe, needsToken } = require("./messages");
const { SCHEME, StorageWebFs } = require("./provider");
const { RemoteFs, RemoteFsError } = require("./remotefs");
const { ServerStore } = require("./servers");
const { ServersTree, SyncTree } = require("./views");
const t = vscode.l10n.t;
const common = require("./common");
const excludes = require("./excludes");
const folderState = require("./folder-state");
const linking = require("./link");
const serverCommands = require("./server-commands");
const serverFiles = require("./server-files");
const signin = require("./signin");
const startup = require("./startup");
const statusView = require("./status");

/** @param {vscode.ExtensionContext} context */
function activate(context) {
  common.ctx = context;
  common.output = vscode.window.createOutputChannel("StorageWeb");
  common.status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  common.status.command = "storageweb.menu";
  common.store = new ServerStore(context.globalState, context.secrets);
  common.remote = new RemoteFs(async (id) => {
    const profile = common.store.get(id);
    if (!profile) throw new RemoteFsError("FileNotFound", "", `Unknown StorageWeb server: ${id}`);
    const client = await signin.clientFor(profile);
    if (!client) throw new RemoteFsError("NoPermissions", "", "The server rejected the user or the token");
    return client;
  });
  common.fsProvider = new StorageWebFs(common.remote);
  // Los archivos abiertos de un servidor que rechaza las credenciales, la cuenta o la IP dejan de comprobarse: se avisa una vez
  common.fsProvider.onPollError = (id, err) => {
    const profile = common.store.get(id);
    if (!profile) return;
    common.notifyOnce({ server: profile.url, username: profile.username }, `poll:${codeOf(err)}`, () => {
      const [buttons, act] = needsToken(err) ? serverCommands.tokenFixes({ server: profile.url, username: profile.username })
        : [[], () => undefined];
      vscode.window.showWarningMessage(
        t("StorageWeb: the files open from «{0}» are no longer checked for changes: {1}", common.store.title(profile), describe(err)),
        ...buttons).then(act);
    });
  };
  common.serversTree = new ServersTree(common.store, common.remote);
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
    command("storageweb.signOut", linking.signOutCommand),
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
      if (node && node.profile) common.remote.forget(node.profile.id);
      common.serversTree.refresh(node && node.kind !== "message" ? node : undefined);
    }),
    command("storageweb.openRemote", (node) => node && node.profile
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
    vscode.workspace.onDidChangeWorkspaceFolders(() => startup.startAll().then(statusView.updatePausedContext)),
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (!e.affectsConfiguration(common.SECTION)) return;
      if (e.affectsConfiguration(`${common.SECTION}.refreshSeconds`)) common.fsProvider.schedule();
      for (const folder of vscode.workspace.workspaceFolders || []) {
        if (e.affectsConfiguration(common.SECTION, folder.uri)) startup.startFolder(folder);
      }
    }),
    { dispose: () => { for (const s of common.running.values()) s.stop(); common.running.clear(); } },
  );
  startup.startAll().then(statusView.updatePausedContext);
}

function deactivate() {
  for (const s of common.running.values()) s.stop();
  common.running.clear();
}

module.exports = { activate, deactivate };
