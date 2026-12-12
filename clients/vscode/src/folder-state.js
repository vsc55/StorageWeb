// @ts-check
"use strict";
// El estado guardado de cada carpeta (sync-<hash>.json), la vista previa, los conflictos y empezar de cero.
const crypto = require("crypto");
const path = require("path");
const vscode = require("vscode");
const { secretKey } = require("./servers");
const t = vscode.l10n.t;
const common = require("./common");
const folderSync = require("./folder-sync");
const linking = require("./link");
const startup = require("./startup");

/**
 * Dónde se guarda lo que se recuerda de la última sincronización de una carpeta: `state`, el de la carpeta (local y
 * remota; dentro, de qué servidor es) y `legacy`, el de antes (llevaba la dirección del servidor en el nombre: al
 * cambiar el puerto se perdía y todo salía como conflicto).
 * @param {vscode.WorkspaceFolder} folder @param {{server: string, remoteFolder: string}} bind
 */
function stateUris(folder, bind) {
  const sha = (/** @type {string} */ text) => crypto.createHash("sha1").update(text).digest("hex");
  return {
    state: vscode.Uri.joinPath(common.ctx.globalStorageUri, `sync-${sha(`${folder.uri}|${bind.remoteFolder}`)}.json`),
    legacy: vscode.Uri.joinPath(common.ctx.globalStorageUri, `state-${sha(`${folder.uri}|${bind.server}|${bind.remoteFolder}`)}.json`),
  };
}

/** @param {vscode.Uri} uri @returns {Promise<any>} */
async function readJson(uri) {
  try {
    return JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(uri)).toString("utf8"));
  } catch {
    return null;
  }
}

/** @param {vscode.Uri} uri @param {any} value */
async function writeJson(uri, value) {
  await vscode.workspace.fs.createDirectory(common.ctx.globalStorageUri);
  await vscode.workspace.fs.writeFile(uri, Buffer.from(JSON.stringify(value), "utf8"));
}

/**
 * El estado de antes (con la dirección en el nombre), al de la carpeta; lo devuelve, o null si no había ninguno o
 * ya hay uno nuevo. @param {vscode.WorkspaceFolder} folder @param {{server: string, remoteFolder: string}} bind
 */
async function migrateLegacyState(folder, bind) {
  const uris = stateUris(folder, bind);
  if (await readJson(uris.state)) return null;
  const old = await readJson(uris.legacy);
  if (!old) return null;
  const moved = { version: 2, server: { id: "", url: bind.server }, files: old.files || {} };
  await writeJson(uris.state, moved);
  try { await vscode.workspace.fs.delete(uris.legacy); } catch { /* ya no estaba */ }
  return moved;
}

/** Olvidar lo que se recuerda de una carpeta (los dos estados). */
async function forgetState(folder, bind) {
  const uris = stateUris(folder, bind);
  for (const uri of [uris.state, uris.legacy]) {
    try { await vscode.workspace.fs.delete(uri); } catch { /* no estaba */ }
  }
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
  const bind = common.binding(folder);
  if (!bind) return null;
  let token = await common.ctx.secrets.get(secretKey(bind.server, bind.username));
  const profile = common.store.find(bind.server, bind.username);
  if (!token && profile) token = await common.store.token(profile);
  return token ? new folderSync.FolderSync(folder, bind, token) : null;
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
  vscode.window.showInformationMessage(
    t("StorageWeb: «{0}»: upload {1}, download {2}, delete {3} here and {4} on the server, {5} changed on both sides. The list is in the log.",
      folder.name, p.upload.length, p.download.length, p.deleteLocal.length, p.deleteRemote.length,
      p.conflict.length + p.compare.length));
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
  const bind = common.binding(folder);
  if (!bind) return;
  const go = t("Start from scratch");
  const answer = await vscode.window.showWarningMessage(
    t("Start the synchronization of «{0}» from scratch?", folder.name),
    { modal: true, detail: t("What is remembered of the last synchronization is forgotten and everything is compared again: what is equal is left alone and, if several files differ, you are asked which version wins. Nothing is deleted.") },
    go);
  if (answer !== go) return;
  const sync = common.running.get(folder.uri.toString());
  if (sync) sync.stop();
  common.running.delete(folder.uri.toString());
  await forgetState(folder, bind);
  common.log(t("{0}: synchronization started from scratch", folder.name));
  await startup.startFolder(folder);
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.askConflicts = askConflicts;
exports.forgetState = forgetState;
exports.migrateLegacyState = migrateLegacyState;
exports.pausedFor = pausedFor;
exports.previewCommand = previewCommand;
exports.readJson = readJson;
exports.resetSyncCommand = resetSyncCommand;
exports.resolveConflictsCommand = resolveConflictsCommand;
exports.showPreview = showPreview;
exports.stateUris = stateUris;
exports.writeJson = writeJson;
