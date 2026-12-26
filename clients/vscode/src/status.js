// @ts-check
"use strict";
// El estado de las sincronizaciones (la barra y el panel) y la pausa.
const vscode = require("vscode");
const t = vscode.l10n.t;
const common = require("./common");
const progress = require("./progress");
const serverRoots = require("./server-roots");
const startup = require("./startup");

/** @returns {import("./views").SyncInfo[]} */
function syncInfos() {
  const infos = [];
  for (const folder of vscode.workspace.workspaceFolders || []) {
    const link = common.folderLink(folder);
    if (!link) continue;
    const s = common.running.get(folder.uri.toString());
    /** @type {import("./views").SyncInfo["state"]} */
    const blockText = link.problem ? "" : common.blockText(link.serverUrl);
    const state = link.problem === "no_folder" ? "nofolder" : link.problem ? "noconnection" : blockText ? "blocked" : isPaused(folder) ? "paused" : !s ? "notoken" : s.busy ? "busy" : s.error ? "error"
      : s.lastSync ? "ok" : "waiting";
    infos.push({ folder, ...link, remoteText: link.rootKey ? serverRoots.textOf(link) : "", state, error: blockText || (s && s.error), lastSync: s && s.lastSync,
                 progress: s && s.busy ? s.progress : null });
  }
  return infos;
}

function updateStatus() {
  if (common.syncTree) common.syncTree.refresh();
  const all = [...common.running.values()];
  const paused = (vscode.workspace.workspaceFolders || []).filter((/** @type {vscode.WorkspaceFolder} */ f) => {
    const link = common.folderLink(f);
    return link && isPaused(f) && !common.serverBlock(link.serverUrl);
  });
  // Vinculadas a un servidor que la organización no permite (policy.js): no se sincronizan
  const blocked = (vscode.workspace.workspaceFolders || []).filter((/** @type {vscode.WorkspaceFolder} */ f) => {
    const link = common.folderLink(f);
    return link && common.serverBlock(link.serverUrl);
  });
  if (!all.length && blocked.length) {
    common.status.text = "$(circle-slash) StorageWeb";
    common.status.tooltip = blocked.map((f) => {
      const link = common.folderLink(f);
      return `${f.name} — ${link ? common.blockText(link.serverUrl) : ""}`;
    }).join("\n");
    common.status.show();
    return;
  }
  if (!all.length && paused.length) {
    common.status.text = "$(debug-pause) StorageWeb";
    common.status.tooltip = t("Synchronization paused: {0}", paused.map((f) => f.name).join(", "));
    common.status.show();
    return;
  }
  if (!all.length) {
    common.status.hide();
    return;
  }
  const busy = all.filter((s) => s.busy);
  const failed = all.find((s) => s.error);
  const now = Date.now();
  // Con una sola pasada en marcha que sabe su total, cuántos lleva de cuántos al lado del nombre
  const shown = busy.length === 1 && busy[0].progress ? progress.describeProgress(busy[0].progress, now, t) : null;
  common.status.text = busy.length ? `$(sync~spin) StorageWeb${shown && shown.counter ? ` ${shown.counter}` : ""}`
    : failed ? "$(warning) StorageWeb" : "$(cloud) StorageWeb";
  const lines = all.map((s) => {
    const where = `${s.link.serverUrl}/f/${s.remoteText()}`;
    const when = s.busy ? (s.progress ? progress.describeProgress(s.progress, now, t).details.join(" · ") : t("synchronizing…"))
      : s.lastSync ? t("synchronized at {0}", s.lastSync.toLocaleTimeString()) : t("not synchronized yet");
    return `${s.folder.name} ⇄ ${where} — ${s.error ? t("error: {0}", s.error) : when}`;
  });
  for (const f of paused) lines.push(`${f.name} — ${t("paused")}`);
  for (const f of blocked) {
    const link = common.folderLink(f);
    lines.push(`${f.name} — ${link ? common.blockText(link.serverUrl) : ""}`);
  }
  common.status.tooltip = lines.join("\n");
  common.status.show();
}

/** Carpetas en pausa (en este espacio de trabajo; se mantiene al recargar). @returns {string[]} */
function pausedList() {
  const value = common.ctx.workspaceState.get(common.PAUSED);
  return Array.isArray(value) ? value : [];
}

/** @param {vscode.WorkspaceFolder} folder */
function isPaused(folder) {
  return pausedList().includes(folder.uri.toString());
}

/** @param {vscode.WorkspaceFolder[]} folders @param {boolean} paused */
async function setPaused(folders, paused) {
  const keys = new Set(pausedList());
  const since = { ...(common.ctx.workspaceState.get(common.PAUSED_AT) || {}) };
  for (const folder of folders) {
    const key = folder.uri.toString();
    if (paused) {
      keys.add(key);
      if (!since[key]) since[key] = Date.now();
    } else {
      keys.delete(key);
      common.resumed.set(key, since[key] || 0);       // la primera pasada dirá antes lo que va a hacer (previewOnResume)
      delete since[key];
    }
  }
  await common.ctx.workspaceState.update(common.PAUSED, [...keys]);
  await common.ctx.workspaceState.update(common.PAUSED_AT, since);
  for (const folder of folders) {
    await startup.startFolder(folder);  // en pausa: se para (también la pasada en curso); si no, arranca
    common.log(paused ? t("{0}: paused", folder.name) : t("{0}: resumed", folder.name));
  }
  updatePausedContext();
}

/** Para los botones de «Pausar todo» / «Reanudar todo». */
function updatePausedContext() {
  const linked = (vscode.workspace.workspaceFolders || []).filter((f) => common.folderLink(f));
  vscode.commands.executeCommand("setContext", "storageweb.allPaused",
    linked.length > 0 && linked.every((f) => isPaused(f)));
}

/** Las carpetas de un nodo del panel o, sin él, todas las sincronizadas de esta ventana. */
function targetsOf(/** @type {any} */ node) {
  if (node && node.info) return [node.info.folder];
  if (node && node.uri) return [node];
  return (vscode.workspace.workspaceFolders || []).filter((f) => common.folderLink(f));
}

async function pauseCommand(/** @type {any} */ node) {
  const folders = targetsOf(node).filter((f) => !isPaused(f));
  if (folders.length) await setPaused(folders, true);
}

async function resumeCommand(/** @type {any} */ node) {
  const folders = targetsOf(node).filter((f) => isPaused(f));
  if (folders.length) await setPaused(folders, false);
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.isPaused = isPaused;
exports.pauseCommand = pauseCommand;
exports.resumeCommand = resumeCommand;
exports.setPaused = setPaused;
exports.syncInfos = syncInfos;
exports.updatePausedContext = updatePausedContext;
exports.updateStatus = updateStatus;
