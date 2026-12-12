// @ts-check
"use strict";
// Los servidores del panel: añadir, editar, quitar, el token y los enlaces vscode:// para conectar y sincronizar.
const vscode = require("vscode");
const { methodPin, parseSyncLink, secureServer } = require("./connect");
const { DavClient } = require("./dav");
const { hostOf, normalizeUrl } = require("./servers");
const t = vscode.l10n.t;
const common = require("./common");
const folderState = require("./folder-state");
const linking = require("./link");
const signin = require("./signin");
const startup = require("./startup");

/** Lo que se tocó de un servidor: se olvida su cliente y su caché y se refrescan los paneles. @param {string} [id] */
function serverChanged(id) {
  if (id) {
    common.clients.delete(id);
    common.remote.forget(id);
    if (common.fsProvider) common.fsProvider.unblock(id);
  }
  common.serversTree.refresh();
}

/**
 * Un servidor por http que no es este equipo: el token iría sin cifrar en cada petición y cualquiera en la red
 * (la wifi de una cafetería, un proxy) lo leería y entraría en los archivos. Se pregunta antes de usarlo.
 * @param {string} url @returns {Promise<boolean>}
 */
async function acceptInsecure(url) {
  if (secureServer(url)) return true;
  const use = t("Use it anyway");
  const pick = await vscode.window.showWarningMessage(
    t("{0} does not use HTTPS: the API token would travel unencrypted and anyone on the network could read it and use your files. Use HTTPS unless it is a test server.", url),
    { modal: true }, use);
  return pick === use;
}

/**
 * «Abrir en VS Code» desde el Inicio de StorageWeb: ``vscode://storageweb.storageweb-sync/connect?server=<dirección>``.
 * Nunca añade el servidor solo: abre el alta con la dirección puesta para confirmarla (un enlace de cualquier web
 * podría traer otro servidor) y sigue como siempre (el navegador, sin copiar tokens). Si ya está, lo dice.
 * @param {string} query
 */
async function connectFromLink(query) {
  const url = normalizeUrl(new URLSearchParams(query || "").get("server") || "");
  if (!url) return undefined;
  const existing = common.store.list().find((p) => p.url === url);
  if (existing) {
    vscode.window.showInformationMessage(t("StorageWeb: {0} is already added.", common.store.title(existing)));
    return existing;
  }
  return addServerCommand(url);
}

/**
 * «Sincronizar con VS Code» desde el explorador de la web: vscode://storageweb.storageweb-sync/sync?server=…&folder=…
 * Si el servidor no está añadido, se añade (con su confirmación); luego, como «Sincronizar con una carpeta local»: se
 * elige la carpeta del equipo. @param {string} query
 */
async function syncFromLink(query) {
  const link = parseSyncLink(query);
  const url = link && normalizeUrl(link.server);
  if (!link || !url) return;
  const profile = common.store.list().find((p) => p.url === url) || await addServerCommand(url);
  if (profile) await linking.syncWithLocalCommand({ profile, path: link.folder });
}

/** @param {string} [prefill] la dirección ya puesta (desde un enlace de StorageWeb), para confirmarla */
async function addServerCommand(prefill) {
  const title = t("StorageWeb: add server");
  const url = await vscode.window.showInputBox({
    title, prompt: t("Address of StorageWeb"), value: typeof prefill === "string" ? prefill : "https://",
    ignoreFocusOut: true,
    validateInput: (v) => (normalizeUrl(v) ? null : t("For example https://files.company.com")),
  });
  if (!url) return undefined;
  const cleanUrl = /** @type {string} */ (normalizeUrl(url));
  if (!(await acceptInsecure(cleanUrl))) return undefined;
  const credentials = await signin.askCredentials(cleanUrl, title);
  if (!credentials) return undefined;
  const { username, token } = credentials;
  if (!(await signin.checkAccess(new DavClient(cleanUrl, username, token)))) return undefined;
  const profile = await common.store.add({ url: cleanUrl, username }, token);
  serverChanged(profile.id);
  common.log(t("Server added: {0} ({1})", cleanUrl, username));
  return profile;
}

/** El servidor de un nodo del panel o, desde la paleta, el que se elija. */
async function profileArg(/** @type {any} */ node, allowAdd = false) {
  if (node && node.profile) return common.store.get(node.profile.id) || node.profile;
  return pickProfile(allowAdd);
}

async function pickProfile(allowAdd = false) {
  const all = common.store.list();
  if (!all.length) {
    if (allowAdd) return addServerCommand();
    vscode.window.showInformationMessage(t("Add a StorageWeb server first."), t("Add server…"))
      .then((c) => c && vscode.commands.executeCommand("storageweb.addServer"));
    return undefined;
  }
  /** @type {(vscode.QuickPickItem & {id?: string})[]} */
  const items = all.map((p) => ({ label: `$(server) ${common.store.title(p)}`, description: p.username, detail: p.url, id: p.id }));
  if (allowAdd) items.push({ label: `$(add) ${t("Add server…")}` });
  const choice = await vscode.window.showQuickPick(items, { placeHolder: t("StorageWeb server"), ignoreFocusOut: true });
  if (!choice) return undefined;
  return choice.id ? common.store.get(choice.id) : addServerCommand();
}

/** Las carpetas de esta ventana sincronizadas con ese servidor. @param {import("./servers").ServerProfile} profile */
function foldersOf(profile) {
  return (vscode.workspace.workspaceFolders || []).filter((f) => {
    const bind = common.binding(f);
    return bind && normalizeUrl(bind.server) === profile.url && bind.username.toLowerCase() === profile.username.toLowerCase();
  });
}

async function setTokenCommand(/** @type {any} */ node) {
  const profile = await profileArg(node);
  if (!profile) return;
  const credentials = await signin.askCredentials(profile.url,
    t("StorageWeb: token for {0} ({1})", common.store.title(profile), profile.username), profile.username);
  if (credentials) await saveToken(profile, credentials.token);
}

/**
 * Guarda el token nuevo de un servidor (si funciona) y vuelve a arrancar sus carpetas sincronizadas.
 * @param {import("./servers").ServerProfile} profile @param {string} token
 */
async function saveToken(profile, token) {
  if (!(await signin.checkAccess(new DavClient(profile.url, profile.username, token)))) return;
  await common.store.setToken(profile, token);
  serverChanged(profile.id);
  common.clearNotices({ server: profile.url, username: profile.username });
  for (const folder of foldersOf(profile)) await startup.startFolder(folder);
  vscode.window.showInformationMessage(t("StorageWeb: token saved for {0}.", common.store.title(profile)));
}

/**
 * El token ya no vale (caducó, se revocó…): iniciar sesión otra vez con la misma cuenta, con la de Windows si
 * el servidor lo admite (sin preguntar nada si Windows ya sabe la cuenta) o en el navegador. Si la de Windows
 * no sale, se ofrecen las otras formas.
 * @param {import("./servers").ServerProfile} profile
 */
async function signInAgain(profile) {
  const windows = await signin.windowsMethod(profile.url);
  // Directamente con Windows solo si ya se entró así en este servidor (con esta misma aplicación de Microsoft):
  // si no, se elige, como al añadirlo (un servidor que nunca lo usó no consigue el token sin que se pulse nada)
  const pinned = windows && (common.ctx.globalState.get(common.WINDOWS_PINS) || {})[profile.url] === methodPin(windows);
  let got;
  if (windows && !pinned) {
    got = await signin.chooseCredentials(profile.url, t("StorageWeb: token for {0} ({1})", common.store.title(profile), profile.username),
      profile.username, windows, true, false);
  } else if (!windows) {
    got = signin.sameAccount(await signin.signInWithBrowser(profile.url), profile.username);
  } else {
    const result = await signin.signInWithWindows(profile.url, windows);
    got = "failed" in result
      ? await signin.chooseCredentials(profile.url, t("StorageWeb: token for {0} ({1})", common.store.title(profile), profile.username),
        profile.username, windows, result.retry, result.retry)
      : signin.sameAccount(result, profile.username);
  }
  if (got) await saveToken(profile, got.token);
}

/**
 * Los botones para arreglar un token que ya no vale: iniciar sesión otra vez o cambiarlo (sin perfil, vincular).
 * @param {{server: string, username: string}} who @param {vscode.WorkspaceFolder} [folder]
 * @returns {[string[], (choice: string | undefined) => unknown]}
 */
function tokenFixes(who, folder) {
  const again = t("Sign in again"), change = t("Change token…");
  const profile = common.store.find(who.server, who.username);
  return [[again, change], (choice) => {
    if (!choice) return undefined;
    if (!profile) return vscode.commands.executeCommand("storageweb.link", folder);
    return choice === again ? signInAgain(profile) : setTokenCommand({ profile });
  }];
}

async function editServerCommand(/** @type {any} */ node) {
  const profile = await profileArg(node);
  if (!profile) return;
  const choice = await vscode.window.showQuickPick([
    { label: `$(edit) ${t("Rename…")}`, action: "label" },
    { label: `$(globe) ${t("Change address…")}`, description: profile.url, action: "url" },
    { label: `$(key) ${t("Change token…")}`, action: "token" },
  ], { placeHolder: common.store.title(profile) });
  if (!choice) return;
  if (choice.action === "token") return setTokenCommand({ profile });
  if (choice.action === "label") {
    const label = await vscode.window.showInputBox({ prompt: t("Name shown in the panel (empty: the address)"),
      value: profile.label || hostOf(profile.url), ignoreFocusOut: true });
    if (label === undefined) return;
    await common.store.update(profile.id, { label: label.trim() === hostOf(profile.url) ? "" : label });
    serverChanged(profile.id);
    return;
  }
  const url = await vscode.window.showInputBox({ prompt: t("Address of StorageWeb"), value: profile.url,
    ignoreFocusOut: true, validateInput: (v) => (normalizeUrl(v) ? null : t("For example https://files.company.com")) });
  const cleanUrl = url && normalizeUrl(url);
  if (!cleanUrl || cleanUrl === profile.url) return;
  if (!(await acceptInsecure(cleanUrl))) return;
  const token = await common.store.token(profile);
  if (token && !(await signin.checkAccess(new DavClient(cleanUrl, profile.username, token)))) return;
  const linked = foldersOf(profile);
  // El estado de antes (que llevaba la dirección en el nombre del archivo) se pasa ya al de la carpeta: con la
  // dirección nueva no se encontraría
  for (const folder of linked) {
    const bind = common.binding(folder);
    if (bind) await folderState.migrateLegacyState(folder, bind);
  }
  try {
    await common.store.update(profile.id, { url: cleanUrl });
  } catch (err) {
    common.showError(err);
    return;
  }
  for (const folder of linked) {  // las carpetas sincronizadas siguen con él
    await vscode.workspace.getConfiguration(common.SECTION, folder.uri).update("server", cleanUrl,
      vscode.ConfigurationTarget.WorkspaceFolder);
  }
  serverChanged(profile.id);
}

async function removeServerCommand(/** @type {any} */ node) {
  const profile = await profileArg(node);
  if (!profile) return;
  const linked = foldersOf(profile);
  const remove = t("Remove");
  const answer = await vscode.window.showWarningMessage(
    t("Remove «{0}» from the list? Its token is deleted from this computer; nothing is deleted on the server.",
      common.store.title(profile)),
    { modal: true, detail: linked.length
      ? t("These folders stop synchronizing: {0}", linked.map((f) => f.name).join(", ")) : undefined }, remove);
  if (answer !== remove) return;
  await common.store.remove(profile.id);
  serverChanged(profile.id);
  for (const folder of linked) await startup.startFolder(folder);
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.addServerCommand = addServerCommand;
exports.connectFromLink = connectFromLink;
exports.editServerCommand = editServerCommand;
exports.pickProfile = pickProfile;
exports.removeServerCommand = removeServerCommand;
exports.serverChanged = serverChanged;
exports.setTokenCommand = setTokenCommand;
exports.syncFromLink = syncFromLink;
exports.tokenFixes = tokenFixes;
