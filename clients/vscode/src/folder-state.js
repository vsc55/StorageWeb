// @ts-check
"use strict";
// El estado guardado de cada carpeta (sync-<hash>.json), la vista previa, los conflictos y empezar de cero.
const crypto = require("crypto");
const path = require("path");
const vscode = require("vscode");
const t = vscode.l10n.t;
const common = require("./common");
const folderSync = require("./folder-sync");
const linking = require("./link");
const startup = require("./startup");

/** @typedef {{rootKey: string, remotePath: string, username: string}} StateOf */

/**
 * Dónde se guarda lo que se recuerda de la última sincronización de una carpeta: uno por carpeta local. Dentro va de
 * qué carpeta del servidor es ({@link targetKey}) y de qué servidor: el de otra no se usa nunca (se borraría aquí o
 * allí lo que falta en ella), y cambiar una dirección o un puerto no lo pierde.
 * @param {vscode.WorkspaceFolder} folder @returns {vscode.Uri}
 */
function stateUri(folder) {
  const sha = crypto.createHash("sha1").update(`${folder.uri}`).digest("hex");
  return vscode.Uri.joinPath(common.ctx.globalStorageUri, `sync-${sha}.json`);
}

/** Con qué carpeta del servidor sincroniza (en la personal, también de quién: `home` es otra en cada cuenta). @param {StateOf} link */
function targetKey(link) {
  return `${link.rootKey}${link.rootKey === "home" ? `:${link.username.toLowerCase()}` : ""}/${link.remotePath}`;
}

/** @param {vscode.Uri} uri @returns {Promise<any>} */
async function readJson(uri) {
  try {
    return JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(uri)).toString("utf8"));
  } catch {
    return null;
  }
}

/** La versión del estado de cada carpeta: uno de otra no se entiende y no se lee (se compara todo otra vez). */
const STATE_VERSION = 4;

/**
 * El estado guardado de una carpeta, o `null` si no hay, es de otra versión o de otra carpeta del servidor.
 * @param {vscode.WorkspaceFolder} folder @param {StateOf} link
 */
async function readState(folder, link) {
  const raw = await readJson(stateUri(folder));
  return raw && raw.version === STATE_VERSION && raw.target === targetKey(link) ? raw : null;
}

/** @param {vscode.WorkspaceFolder} folder @param {StateOf} link @param {{server: any, files: any}} state */
async function writeState(folder, link, state) {
  await writeJson(stateUri(folder), { version: STATE_VERSION, target: targetKey(link), ...state });
}

/** @param {vscode.Uri} uri @param {any} value */
async function writeJson(uri, value) {
  await vscode.workspace.fs.createDirectory(common.ctx.globalStorageUri);
  await vscode.workspace.fs.writeFile(uri, Buffer.from(JSON.stringify(value), "utf8"));
}

/** Olvidar lo que se recuerda de una carpeta. @param {vscode.WorkspaceFolder} folder */
async function forgetState(folder) {
  try { await vscode.workspace.fs.delete(stateUri(folder)); } catch { /* no estaba */ }
}

/** «3 días», «5 horas», «20 minutos». @param {number} ms */
function pausedFor(ms) {
  const minutes = Math.round(ms / 60000);
  if (minutes < 120) return t("{0} minutes", Math.max(1, minutes));
  const hours = Math.round(minutes / 60);
  return hours < 48 ? t("{0} hours", hours) : t("{0} days", Math.round(hours / 24));
}

/**
 * Varios archivos distintos aquí y en el servidor de una vez (lo típico de una primera sincronización o de un estado
 * perdido): qué versión se queda el nombre (la otra se guarda como copia de conflicto). null: Cancelar (nada).
 * @param {string} folder @param {number} count @param {string[]} paths
 * @returns {Promise<"local" | "server" | "newest" | null>}
 */
async function askConflicts(folder, count, paths) {
  const mine = t("This computer's versions"), theirs = t("The server's versions"), newest = t("The newest of each");
  const answer = await vscode.window.showWarningMessage(
    t("StorageWeb: {0} files of «{1}» are different here and on the server. Which version keeps the name?", count, folder),
    { modal: true, detail: [
      t("Files: {0}", common.someNames(paths)),
      t("The other version is kept as a conflict copy («name (conflict date).ext»): nothing is lost."),
      t("This usually happens the first time a folder is synchronized, or when what was remembered of the last synchronization was lost."),
      t("Cancel: nothing is touched for now."),
    ].join("\n\n") }, mine, theirs, newest);
  return answer === mine ? "local" : answer === theirs ? "server" : answer === newest ? "newest" : null;
}

/** Lo que está en los dos sitios sin registro no son cambios: se compara antes (vacío: no hay). @param {number} count */
function comparedFirst(count) {
  return count ? t("{0} files are on both sides without a record of the last synchronization: they are compared first, and the equal ones are left alone.", count) : "";
}

/** La vista previa en el registro: una línea por archivo, por tipo. @param {vscode.WorkspaceFolder} folder @param {any} p */
function showPreview(folder, p) {
  const sections = [
    ["upload", t("Upload to the server")], ["download", t("Download from the server")],
    ["deleteLocal", t("Delete on this computer (to the trash)")], ["deleteRemote", t("Delete on the server (to its trash)")],
    ["conflict", t("Changed on both sides (conflict)")], ["compare", t("On both sides without a record (compared first)")],
  ];
  common.log(t("{0}: what the next synchronization would do{1}", folder.name, p.stateless ? t(" (nothing is remembered of the last one)") : ""));
  for (const [key, title] of sections) {
    if (!p[key].length) continue;
    common.log(`  ${title} (${p[key].length}):`);
    for (const rel of p[key]) common.log(`    ${rel}`);
  }
  common.output.show(true);
}

/** Una carpeta vinculada con su motor (la que está sincronizando o, en pausa, una que no arranca). */
async function syncOf(/** @type {vscode.WorkspaceFolder} */ folder) {
  const running_ = common.running.get(folder.uri.toString());
  if (running_) return running_;
  const link = common.folderLink(folder);
  if (!link || link.problem) return null;
  const connection = common.store.get(link.connectionId);
  const token = connection ? await common.store.token(connection) : undefined;
  return token ? new folderSync.FolderSync(folder, link, token) : null;
}

/** «¿Qué haría ahora?»: la vista previa de una carpeta, sin hacer nada. */
async function previewCommand(/** @type {any} */ given) {
  const folder = await linking.pickFolder(given, true);
  if (!folder) return;
  const sync = await syncOf(folder);
  if (!sync) {
    vscode.window.showWarningMessage(t("StorageWeb: «{0}» has no token on this computer.", folder.name));
    return;
  }
  const p = await sync.engine.preview();
  const total = ["upload", "download", "deleteLocal", "deleteRemote", "conflict", "compare"].reduce((n, k) => n + p[k].length, 0);
  if (!total) {
    vscode.window.showInformationMessage(t("StorageWeb: «{0}» is up to date: nothing to do.", folder.name));
    return;
  }
  showPreview(folder, p);
  vscode.window.showInformationMessage([
    t("StorageWeb: «{0}»: upload {1}, download {2}, delete {3} here and {4} on the server, {5} changed on both sides. The list is in the log.",
      folder.name, p.upload.length, p.download.length, p.deleteLocal.length, p.deleteRemote.length,
      p.conflict.length), comparedFirst(p.compare.length)].filter(Boolean).join(" "));
}

/** Las copias de conflicto de una carpeta («nombre (conflicto AAAA-MM-DD HHMM).ext») y su original. */
const CONFLICT_COPY = /^(.*) \((?:conflict|conflicto|[^()]+) \d{4}-\d{2}-\d{2} \d{4}\)(\.[^./]*)?$/;

/** «Resolver conflictos»: cada copia de conflicto con su original: compararlas y quedarse una (o las dos). */
async function resolveConflictsCommand(/** @type {any} */ given) {
  const folder = await linking.pickFolder(given, true);
  if (!folder) return;
  const files = await vscode.workspace.findFiles(new vscode.RelativePattern(folder, "**/*"), "**/{.git,node_modules}/**");
  const copies = [];
  for (const uri of files) {
    const rel = path.relative(folder.uri.fsPath, uri.fsPath).split(path.sep).join("/");
    const m = CONFLICT_COPY.exec(rel);
    if (m) copies.push({ rel, uri, original: `${m[1]}${m[2] || ""}` });
  }
  if (!copies.length) {
    vscode.window.showInformationMessage(t("StorageWeb: there are no conflict copies in «{0}».", folder.name));
    return;
  }
  copies.sort((a, b) => a.rel.localeCompare(b.rel));
  const picked = await vscode.window.showQuickPick(copies.map((c) => ({ label: path.basename(c.rel), description: c.original, copy: c })),
    { placeHolder: t("{0} conflict copies: choose one", copies.length) });
  if (!picked) return;
  const c = picked.copy;
  const originalUri = vscode.Uri.joinPath(folder.uri, ...c.original.split("/"));
  let originalExists = true;
  try { await vscode.workspace.fs.stat(originalUri); } catch { originalExists = false; }
  const items = originalExists ? [
    { label: `$(diff) ${t("Compare with the current file")}`, action: "diff" },
    { label: `$(check) ${t("Keep this copy (it replaces the current file)")}`, action: "copy" },
    { label: `$(trash) ${t("Keep the current file (delete this copy)")}`, action: "original" },
    { label: `$(files) ${t("Keep both")}`, action: "both" },
  ] : [
    { label: `$(check) ${t("Restore it with its name (the current file no longer exists)")}`, action: "rename" },
    { label: `$(trash) ${t("Delete this copy")}`, action: "original" },
  ];
  const what = await vscode.window.showQuickPick(items, { placeHolder: c.rel });
  if (!what || what.action === "both") return;
  if (what.action === "diff") {
    await vscode.commands.executeCommand("vscode.diff", c.uri, originalUri,
      t("{0}: conflict copy ↔ current", path.basename(c.original)));
    return;
  }
  if (what.action === "copy") {
    await vscode.workspace.fs.writeFile(originalUri, await vscode.workspace.fs.readFile(c.uri));
    await vscode.workspace.fs.delete(c.uri, { useTrash: true });
  } else if (what.action === "rename") {
    await vscode.workspace.fs.rename(c.uri, originalUri);
  } else {
    await vscode.workspace.fs.delete(c.uri, { useTrash: true });
  }
  common.log(t("{0}: conflict copy resolved: {1}", folder.name, c.rel));
  vscode.window.showInformationMessage(t("StorageWeb: done. The change is synchronized like any other."));
}

/** «Empezar de cero»: olvidar lo que se recuerda de la última sincronización y volver a comparar todo. */
async function resetSyncCommand(/** @type {any} */ given) {
  const folder = await linking.pickFolder(given, true);
  if (!folder) return;
  const link = common.folderLink(folder);
  if (!link) return;
  const go = t("Start from scratch");
  const answer = await vscode.window.showWarningMessage(
    t("Start the synchronization of «{0}» from scratch?", folder.name),
    { modal: true, detail: t("What is remembered of the last synchronization is forgotten and everything is compared again: what is equal is left alone and, if several files differ, you are asked which version wins. Nothing is deleted.") },
    go);
  if (answer !== go) return;
  const sync = common.running.get(folder.uri.toString());
  if (sync) sync.stop();
  common.running.delete(folder.uri.toString());
  await forgetState(folder);
  common.log(t("{0}: synchronization started from scratch", folder.name));
  await startup.startFolder(folder);
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.askConflicts = askConflicts;
exports.comparedFirst = comparedFirst;
exports.forgetState = forgetState;
exports.pausedFor = pausedFor;
exports.previewCommand = previewCommand;
exports.readState = readState;
exports.resetSyncCommand = resetSyncCommand;
exports.resolveConflictsCommand = resolveConflictsCommand;
exports.showPreview = showPreview;
exports.writeState = writeState;
