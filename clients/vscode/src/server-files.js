// @ts-check
"use strict";
// Los archivos del servidor desde el panel: nueva carpeta, subir, bajar, renombrar, borrar, añadir al espacio de trabajo.
const os = require("os");
const path = require("path");
const vscode = require("vscode");
const { DENIED, reasonText } = require("./messages");
const { remoteUri } = require("./provider");
const { parentOf } = require("./remote-fs");
const t = vscode.l10n.t;
const common = require("./common");

/** @param {any} node */
function nodeUri(node) {
  return remoteUri(node.connection.id, node.kind === "server" ? "" : node.path);
}

/** ¿Existe? (archivo o carpeta, aquí o en el servidor) @param {vscode.Uri} uri */
async function exists(uri) {
  try {
    await vscode.workspace.fs.stat(uri);
    return true;
  } catch {
    return false;
  }
}

/**
 * Copia (subir o bajar) varios archivos o carpetas; pregunta antes de reemplazar lo que ya exista.
 * @param {{from: vscode.Uri, to: vscode.Uri}[]} pairs @param {string} title
 */
async function copyAll(pairs, title) {
  let replaceAll = false;
  let done = 0;
  await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title, cancellable: true },
    async (progress, cancel) => {
      for (const { from, to } of pairs) {
        if (cancel.isCancellationRequested) break;
        const name = path.posix.basename(to.path);
        progress.report({ message: name, increment: 100 / pairs.length });
        let overwrite = false;
        if (await exists(to)) {
          if (!replaceAll) {
            const replace = t("Replace"), all = t("Replace all");
            const answer = await vscode.window.showWarningMessage(t("«{0}» already exists. Replace it?", name),
              { modal: true }, replace, ...(pairs.length > 1 ? [all] : []), t("Skip"));
            if (answer === all) replaceAll = true;
            else if (answer !== replace) continue;
          }
          overwrite = true;
        }
        try {
          await vscode.workspace.fs.copy(from, to, { overwrite });
          done++;
        } catch (err) {
          common.showError(err);
          if (stopsBatch(err)) break;  // el resto fallaría igual: un aviso, no uno por archivo
        }
      }
    });
  return done;
}

/**
 * ¿Un error tras el que no tiene sentido seguir copiando? Sin red, servidor en mantenimiento, credenciales,
 * cuenta o IP rechazadas, o una carpeta en la que no se puede escribir. Los de un archivo (demasiado grande,
 * oculto en el servidor, ya existe…) no paran el resto. Se mira el código y el texto del error de VS Code
 * (lo demás que pone provider.js no llega hasta aquí). @param {unknown} err
 */
function stopsBatch(err) {
  if (!(err instanceof Error)) return false;
  const code = /** @type {any} */ (err).code;
  if (code === "Unavailable") return true;
  if (code !== "NoPermissions") return false;
  const fatal = [...DENIED, "ip_banned", "account_disabled", "token_expired", "token_disabled", "token_invalid", "tokens_disabled",
    "password_not_allowed", "mfa_requires_token", "throttled"].map((c) => reasonText(c, 403));
  fatal.push(t("The server rejected the user or the token."));
  return fatal.some((text) => err.message.includes(text));
}

async function newFolderCommand(/** @type {any} */ node) {
  if (!node || !node.connection) return;
  const name = await vscode.window.showInputBox({ prompt: t("Name of the new folder"), ignoreFocusOut: true,
    validateInput: validName });
  if (!name) return;
  try {
    await vscode.workspace.fs.createDirectory(remoteUri(node.connection.id, `${node.path}/${name.trim()}`));
  } catch (err) {
    common.showError(err);
  }
}

/** @param {string} value */
function validName(value) {
  const v = value.trim();
  return v && v !== "." && v !== ".." && /^[^\\/:*?"<>|\x00-\x1f]+$/.test(v) ? null : t("Invalid name");
}

/** @param {any} node @param {boolean} folders */
async function upload(node, folders) {
  if (!node || !node.connection) return;
  const picked = await vscode.window.showOpenDialog({
    canSelectFiles: !folders, canSelectFolders: folders, canSelectMany: true, openLabel: t("Upload"),
    title: t("Upload to «{0}»", node.path),
  });
  if (!picked || !picked.length) return;
  const pairs = picked.map((from) => ({ from, to: remoteUri(node.connection.id, `${node.path}/${path.basename(from.fsPath)}`) }));
  const done = await copyAll(pairs, t("Uploading to «{0}»…", node.path));
  if (done) common.log(t("Uploaded {0} item(s) to {1}", done, `${common.store.title(node.connection)}/${node.path}`));
}

async function downloadCommand(/** @type {any} */ node) {
  if (!node || !node.connection) return;
  const base = (vscode.workspace.workspaceFolders || []).find((f) => f.uri.scheme === "file");
  const defaultDir = base ? base.uri : vscode.Uri.file(os.homedir());
  const from = nodeUri(node);
  if (!node.isDir) {
    const to = await vscode.window.showSaveDialog({ defaultUri: vscode.Uri.joinPath(defaultDir, node.name),
      title: t("Download «{0}»", node.name) });
    if (!to) return;
    try {
      await vscode.workspace.fs.copy(from, to, { overwrite: true });  // el diálogo ya preguntó si reemplazar
    } catch (err) {
      common.showError(err);
    }
    return;
  }
  const dest = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false, defaultUri: defaultDir,
    openLabel: t("Download here"), title: t("Download «{0}» into…", node.name) });
  if (!dest || !dest.length) return;
  const to = vscode.Uri.joinPath(dest[0], node.name);
  if (await copyAll([{ from, to }], t("Downloading «{0}»…", node.name))) {
    const reveal = t("Show");
    vscode.window.showInformationMessage(t("StorageWeb: «{0}» downloaded.", node.name), reveal)
      .then((c) => c && vscode.commands.executeCommand("revealFileInOS", to));
  }
}

async function renameCommand(/** @type {any} */ node) {
  if (!node || !node.connection || !node.path.includes("/")) return;
  const dot = node.isDir ? -1 : node.name.lastIndexOf(".");
  const name = await vscode.window.showInputBox({ prompt: t("New name"), value: node.name, ignoreFocusOut: true,
    valueSelection: [0, dot > 0 ? dot : node.name.length], validateInput: validName });
  if (!name || name.trim() === node.name) return;
  const to = remoteUri(node.connection.id, `${parentOf(node.path)}/${name.trim()}`);
  try {
    await vscode.workspace.fs.rename(nodeUri(node), to, { overwrite: false });
  } catch (err) {
    common.showError(err instanceof vscode.FileSystemError && err.code === "FileExists"
      ? new Error(t("«{0}» already exists.", name.trim())) : err);
  }
}

async function deleteCommand(/** @type {any} */ node) {
  if (!node || !node.connection || !node.path.includes("/")) return;
  const remove = t("Delete");
  const answer = await vscode.window.showWarningMessage(
    node.isDir ? t("Delete the folder «{0}» and everything inside from the server?", node.name)
      : t("Delete «{0}» from the server?", node.name),
    { modal: true, detail: t("This cannot be undone.") }, remove);
  if (answer !== remove) return;
  try {
    await vscode.workspace.fs.delete(nodeUri(node), { recursive: true, useTrash: false });
  } catch (err) {
    common.showError(err);
  }
}

async function addToWorkspaceCommand(/** @type {any} */ node) {
  if (!node || !node.connection) return;
  const uri = nodeUri(node);
  if ((vscode.workspace.workspaceFolders || []).some((f) => f.uri.toString() === uri.toString())) return;
  const name = `${node.label || node.name} — ${common.store.title(node.connection)}`;
  const at = (vscode.workspace.workspaceFolders || []).length;
  if (!vscode.workspace.updateWorkspaceFolders(at, 0, { uri, name })) common.showError(new Error(t("Cannot add the folder.")));
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.addToWorkspaceCommand = addToWorkspaceCommand;
exports.deleteCommand = deleteCommand;
exports.downloadCommand = downloadCommand;
exports.newFolderCommand = newFolderCommand;
exports.nodeUri = nodeUri;
exports.renameCommand = renameCommand;
exports.upload = upload;
exports.validName = validName;
