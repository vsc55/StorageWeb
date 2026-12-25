// @ts-check
"use strict";
// Las directivas de la organización en VS Code (policy.js las lee): cargarlas al arrancar, volver a leerlas (al
// volver a la ventana, como mucho cada minuto, y cada 10 minutos, junto con lo que fija cada servidor:
// server-settings.js), enseñarlas con lo de los servidores y avisar a quien cambia un ajuste que fijan.
const vscode = require("vscode");
const policy = require("./policy");
const t = vscode.l10n.t;
const common = require("./common");

/** Lo que tarda como poco en volver a leerse al volver a la ventana. */
const FOCUS_MS = 60000;
/** Cada cuánto se vuelve a leer aunque no se toque nada (una directiva de grupo se aplica sola cada ~90 min). */
const EVERY_MS = 10 * 60000;

let readAt = 0;
/** @type {Promise<boolean> | null} la lectura en curso */
let reading = null;
/** Ajustes (y carpetas) de los que ya se avisó que los fija la organización o el servidor (una vez por sesión). */
const told = new Set();

/** Lee las directivas y se queda con ellas. `true` si cambiaron (aplicarlas es de quien llama). */
function refresh() {
  if (reading) return reading;
  reading = (async () => {
    readAt = Date.now();
    let fresh;
    try {
      fresh = await exports.source(common.ctx.globalStorageUri.fsPath);
    } catch (err) {
      common.warn(`cannot read the policies of the organization: ${err instanceof Error ? err.message : err}`);
      return false;
    }
    const old = common.policies;
    if (fresh.signature() === old.signature() && JSON.stringify(fresh.problems) === JSON.stringify(old.problems)) return false;
    common.policies = fresh;
    logPolicies(fresh);
    return true;
  })().finally(() => { reading = null; });
  return reading;
}

/** En el registro: qué fija la organización y lo que no vale. @param {import("./policy").Policies} found */
function logPolicies(found) {
  if (found.empty) common.log(t("No policy of your organization applies to StorageWeb."));
  else common.log(t("Policies of your organization: {0}", found.list().map((e) => `${e.name}=${JSON.stringify(e.value)}`).join(", ")));
  for (const p of found.problems) common.warn(t("Policy {0} ignored ({1}): {2}", p.name, p.source, p.problem));
}

/**
 * Empieza a vigilarlas: `tick` (leer otra vez las directivas y lo de los servidores, y aplicar lo que cambie) al
 * volver a la ventana y cada `EVERY_MS`. @param {() => unknown} tick @returns {vscode.Disposable}
 */
function watch(tick) {
  stop();
  const timer = setInterval(tick, EVERY_MS);
  const handle = /** @type {any} */ (timer);
  if (handle.unref) handle.unref();  // no retiene el proceso (los tests de Node)
  const win = vscode.window;
  const focus = win.onDidChangeWindowState
    ? win.onDidChangeWindowState((/** @type {{focused: boolean}} */ s) => { if (s.focused && Date.now() - readAt > FOCUS_MS) tick(); })
    : null;
  stopWatching = () => {
    clearInterval(timer);
    if (focus) focus.dispose();
  };
  return new vscode.Disposable(stop);
}

/** @type {(() => void) | null} */
let stopWatching = null;

/** Deja de vigilarlas (al cerrar la extensión). */
function stop() {
  if (stopWatching) stopWatching();
  stopWatching = null;
}

/**
 * Quien cambia un ajuste que fija la organización o, en una carpeta, su servidor: se le dice (una vez por ajuste y
 * carpeta) que no se usa el suyo. Una lista se suma: el suyo cuenta. @param {vscode.ConfigurationChangeEvent} event
 */
function noticeOverridden(event) {
  for (const def of policy.POLICIES) {
    if (!def.setting || !event.affectsConfiguration(`${common.SECTION}.${def.setting}`)) continue;
    const name = `${common.SECTION}.${def.setting}`;
    const source = common.policies.sourceOf(def.setting);
    if (source) {
      if (!told.has(def.setting) && !Array.isArray(common.policies.setting(def.setting))) {
        told.add(def.setting);
        vscode.window.showInformationMessage(t("StorageWeb: «{0}» is set by your organization ({1}): your value is not used.",
          name, def.name));
      }
      continue;
    }
    for (const folder of vscode.workspace.workspaceFolders || []) {
      // Solo lo que obliga el servidor: lo que propone es un valor de serie, el de la persona manda sobre él
      const layer = common.serverLayerOf(vscode.workspace.getConfiguration(common.SECTION, folder.uri));
      const key = `${def.setting}|${folder.uri}`;
      if (!layer || !(def.setting in layer.required) || Array.isArray(layer.required[def.setting]) || told.has(key)) continue;
      if (!event.affectsConfiguration(name, folder.uri)) continue;
      told.add(key);
      const link = common.folderLink(folder);
      vscode.window.showInformationMessage(t("StorageWeb: in «{0}», «{1}» is required by the server {2}: your value is not used.",
        folder.name, name, link ? link.serverUrl : ""));
    }
  }
}

/**
 * «StorageWeb: Ver las directivas de la organización»: las vuelve a leer (con lo de los servidores, `tick`) y las
 * enseña, con lo que fija cada servidor. @param {() => unknown} tick
 */
async function showCommand(tick) {
  await tick();
  const found = common.policies;
  const servers = [...common.serverSettings.entries()]
    .filter(([, s]) => Object.keys(s.layer.proposed).length || Object.keys(s.layer.required).length);
  if (found.empty && !found.problems.length && !servers.length) {
    vscode.window.showInformationMessage(t("StorageWeb: no policy of your organization applies on this computer."));
    return;
  }
  /** @type {vscode.QuickPickItem[]} */
  const items = found.list().map((e) => {
    const def = policy.POLICIES.find((p) => p.name === e.name);
    return { label: e.name, description: JSON.stringify(e.value),
      detail: def && def.setting ? `${common.SECTION}.${def.setting} · ${e.source}` : e.source };
  });
  for (const p of found.problems) {
    items.push({ label: `$(warning) ${p.name}`, description: t("ignored: {0}", p.problem), detail: p.source });
  }
  for (const [url, s] of servers) {
    for (const [key, value] of Object.entries(s.layer.required)) {
      items.push({ label: `$(lock) ${common.SECTION}.${key}`, description: JSON.stringify(value),
        detail: t("required by the server {0}", url) });
    }
    for (const [key, value] of Object.entries(s.layer.proposed)) {
      items.push({ label: `$(server) ${common.SECTION}.${key}`, description: JSON.stringify(value),
        detail: t("proposed by the server {0}: yours wins if you set it", url) });
    }
  }
  await vscode.window.showQuickPick(items, { title: t("StorageWeb: policies of your organization"), canPickMany: false });
}

/**
 * De dónde se leen: el registro o el archivo de este equipo (los tests ponen otra).
 * @type {(dir: string) => Promise<import("./policy").Policies>}
 */
exports.source = (dir) => policy.read({ dir });

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.noticeOverridden = noticeOverridden;
exports.refresh = refresh;
exports.showCommand = showCommand;
exports.stop = stop;
exports.watch = watch;
