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
 * La lógica está en sync.js, remotefs.js y servers.js (sin VS Code); aquí solo comandos, avisos y vigilancia.
 */

const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");

const {
  ConnectError, desktopMethods, exchange, methodPin, parseCallback, parseSyncLink, redeemDesktop, secureServer,
  sessionScopes, startRequest,
} = require("./connect");
const { DavClient, DavError } = require("./dav");
const { DEFAULT_EXCLUDES, excluder, ignorePatterns } = require("./glob");
const { LocalFs } = require("./localfs");
const { DENIED, codeOf, deniedReason, describe, needsToken, reasonText } = require("./messages");
const { SCHEME, StorageWebFs, remoteUri } = require("./provider");
const { RemoteFs, RemoteFsError, parentOf } = require("./remotefs");
const { ServerStore, hostOf, normalizeUrl, secretKey } = require("./servers");
const { RemoteRootMissing, SyncEngine, SyncLoopError } = require("./sync");
const { ServersTree, SyncTree } = require("./views");

const t = vscode.l10n.t;
const SECTION = "storageweb";
const PENDING = "storageweb.pendingLinks";
const SIGN_IN_MINUTES = 5;
const IGNORE_FILE = ".storagewebignore";
const PAUSED = "storageweb.paused";
/** Carpeta → cuándo se pausó (el aviso al reanudar dice cuánto tiempo llevaba). */
const PAUSED_AT = "storageweb.pausedAt";
/** Carpetas que se acaban de reanudar → desde cuándo estaban en pausa (FolderSync lo recoge al arrancar). */
const resumed = new Map();
/** Dirección del servidor → lo que se pidió a Microsoft la primera vez que se entró con la cuenta de Windows. */
const WINDOWS_PINS = "storageweb.windowsSignIn";
const THROTTLED_RETRY_MINUTES = 5;
const MAX_NAMES = 5;

/** @type {vscode.OutputChannel} */
let output;
/** @type {vscode.StatusBarItem} */
let status;
/** @type {vscode.ExtensionContext} */
let ctx;
/** @type {ServerStore} */
let store;
/** @type {RemoteFs} */
let remote;
/** @type {ServersTree} */
let serversTree;
/** @type {SyncTree} */
let syncTree;
/** @type {StorageWebFs} */
let fsProvider;
/**
 * Avisos ya mostrados de un servidor y usuario («servidor|usuario|motivo»): la cuenta desactivada, el token
 * caducado o la IP bloqueada se avisan una vez aunque haya varias carpetas o vueltas, hasta que algo vuelve
 * a funcionar, se cambia el token o la persona pide sincronizar.
 * @type {Set<string>}
 */
const notified = new Set();
/** @type {Map<string, FolderSync>} carpeta (uri) → su sincronización */
const running = new Map();
/** @type {Map<string, number>} última orden de arranque por carpeta (guardar la configuración la repite) */
const starts = new Map();
/** @type {Map<string, {key: string, client: DavClient}>} servidor (id) → su cliente WebDAV */
const clients = new Map();
/**
 * Inicios de sesión en el navegador esperando la vuelta (state → lo necesario para canjearla).
 * @type {Map<string, {server: string, verifier: string, done: (result: {code?: string, error?: string}) => void}>}
 */
const signIns = new Map();

function log(message) {
  output.appendLine(`[${new Date().toLocaleTimeString()}] ${message}`);
}

/** @param {vscode.WorkspaceFolder} folder */
function binding(folder) {
  if (folder.uri.scheme !== "file") return null;  // una carpeta del servidor añadida al espacio de trabajo
  const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
  const server = (cfg.get("server") || "").toString().replace(/\/+$/, "");
  const username = (cfg.get("username") || "").toString();
  const remoteFolder = (cfg.get("remoteFolder") || "").toString().replace(/^\/+|\/+$/g, "");
  return server && username && remoteFolder ? { server, username, remoteFolder } : null;
}

/** @param {unknown} err */
function showError(err) {
  vscode.window.showErrorMessage(t("StorageWeb: {0}", describe(err)));
}

/** @param {{server: string, username: string}} who */
function noticePrefix(who) {
  return `${normalizeUrl(who.server) || who.server}|${who.username.toLowerCase()}|`;
}

/**
 * Muestra un aviso sobre un servidor y usuario solo si no se ha mostrado ya (ver `notified`).
 * @param {{server: string, username: string}} who @param {string} reason @param {() => void} show
 */
function notifyOnce(who, reason, show) {
  const key = noticePrefix(who) + reason;
  if (notified.has(key)) return;
  notified.add(key);
  show();
}

/** Lo de ese servidor y usuario se vuelve a avisar si vuelve a pasar. @param {{server: string, username: string}} who */
function clearNotices(who) {
  const prefix = noticePrefix(who);
  for (const key of [...notified]) if (key.startsWith(prefix)) notified.delete(key);
}

/** Una lista de nombres para un aviso: los primeros y cuántos más. @param {string[]} paths */
function someNames(paths) {
  const names = paths.slice(0, MAX_NAMES).map((p) => p.split("/").pop() || p).join(", ");
  return paths.length > MAX_NAMES ? t("{0} and {1} more", names, paths.length - MAX_NAMES) : names;
}

/**
 * Muchos borrados de golpe: se pregunta antes de seguir, diciendo dónde se borraron (en este ordenador o en el
 * servidor), dónde se borrarían ahora, algunos nombres y qué hace cada botón. `true` borrar, `false` recuperar,
 * `null` Cancelar (o cerrar el aviso): no se hace nada.
 * @param {string} folder @param {{here: string[], server: string[]}} where @returns {Promise<boolean | null>}
 */
async function askDeletes(folder, where) {
  const here = where.here.length, server = where.server.length;
  let message, remove, keep;
  const details = [];
  if (here) details.push(t("Deleted on this computer: {0}", someNames(where.here)));
  if (server) details.push(t("Deleted on the server: {0}", someNames(where.server)));
  if (here && !server) {
    message = t("StorageWeb: {0} files of «{1}» were deleted on this computer. Delete them on the server too?", here, folder);
    remove = t("Delete them on the server");
    keep = t("Do not delete (download them again)");
    details.push(t("If you do not delete them on the server, they are downloaded to this computer again."));
  } else if (server && !here) {
    message = t("StorageWeb: {0} files of «{1}» were deleted on the server. Delete them on this computer too?", server, folder);
    remove = t("Delete them on this computer");
    keep = t("Do not delete (upload them again)");
    details.push(t("If you do not delete them on this computer, they are uploaded to the server again."));
  } else {
    message = t("StorageWeb: in «{0}», {1} files were deleted on this computer and {2} on the server. Delete each one on the other side too?",
      folder, here, server);
    remove = t("Delete them");
    keep = t("Do not delete (restore them)");
    details.push(t("If you do not delete them, the ones deleted on this computer are downloaded again and the ones deleted on the server are uploaded again."));
  }
  details.push(t("Cancel: nothing is deleted or restored for now."));
  const answer = await vscode.window.showWarningMessage(message, { modal: true, detail: details.join("\n\n") }, remove, keep);
  return answer === remove ? true : answer === keep ? false : null;
}

// --------------------------------------------------------------------------- servidores

/** @param {import("./servers").ServerProfile} profile @returns {Promise<DavClient | undefined>} */
async function clientFor(profile) {
  const token = await store.token(profile);
  if (!token) return undefined;
  const key = `${profile.url}|${profile.username}|${token}`;
  const cached = clients.get(profile.id);
  if (cached && cached.key === key) return cached.client;
  const client = new DavClient(profile.url, profile.username, token);
  clients.set(profile.id, { key, client });
  return client;
}

/** Comprueba la dirección, el usuario y el token (lista las carpetas de arriba). @returns {Promise<boolean>} */
async function checkAccess(/** @type {DavClient} */ client) {
  try {
    await client.roots();
    return true;
  } catch (err) {
    showError(err);
    return false;
  }
}

/** Pide el token (con un enlace para crearlo). @param {string} url @param {string} title */
async function askToken(url, title) {
  const token = await vscode.window.showInputBox({
    title, password: true, ignoreFocusOut: true,
    prompt: t("API token (sw_…). Create it in StorageWeb → My profile → API tokens, with read and write scope."),
    validateInput: (v) => (v.trim().startsWith("sw_") ? null : t("Tokens start with sw_")),
  });
  if (!token) {
    const create = t("Create a token");
    const open = await vscode.window.showInformationMessage(t("You need an API token of StorageWeb."), create);
    if (open === create) vscode.env.openExternal(vscode.Uri.parse(`${url}/profile#tokens`));
    return undefined;
  }
  return token.trim();
}

/**
 * Iniciar sesión en el navegador (la web de StorageWeb, también con Microsoft) y recibir un token para este
 * equipo. @param {string} url @returns {Promise<{username: string, token: string} | undefined>}
 */
async function signInWithBrowser(url) {
  const callback = await vscode.env.asExternalUri(
    vscode.Uri.parse(`${vscode.env.uriScheme}://${ctx.extension.id}/auth`));
  const request = startRequest(url, callback.toString(true), os.hostname());
  /** @type {Promise<{code?: string, error?: string}>} */
  const answer = new Promise((resolve) => {
    signIns.set(request.state, { server: url, verifier: request.verifier, done: resolve });
  });
  let timer;
  try {
    if (!(await vscode.env.openExternal(vscode.Uri.parse(request.url, true)))) return undefined;
    const result = await vscode.window.withProgress({
      location: vscode.ProgressLocation.Notification, cancellable: true,
      title: t("StorageWeb: waiting for the sign-in in the browser…"),
    }, (_progress, cancel) => Promise.race([
      answer,
      new Promise((resolve) => cancel.onCancellationRequested(() => resolve({ error: "cancelled" }))),
      new Promise((resolve) => { timer = setTimeout(() => resolve({ error: "timeout" }), SIGN_IN_MINUTES * 60000); }),
    ]));
    if (result.error === "cancelled") return undefined;
    if (result.error === "timeout") throw new Error(t("The sign-in in the browser was not completed in {0} minutes.", SIGN_IN_MINUTES));
    if (result.error) throw new Error(t("Access was not granted in the browser."));
    const got = await exchange(url, result.code || "", request.verifier);
    log(t("Signed in from the browser as {0}: token «{1}»", got.username, got.name));
    return { username: got.username, token: got.token };
  } catch (err) {
    showError(err instanceof ConnectError && err.code === "unsupported"
      ? new Error(t("This StorageWeb does not support signing in from the browser yet: use a user name and an API token."))
      : err);
    return undefined;
  } finally {
    clearTimeout(timer);
    signIns.delete(request.state);
  }
}

/** La vuelta del navegador: vscode://storageweb.storageweb-sync/auth?code=…&state=… @param {vscode.Uri} uri */
function handleUri(uri) {
  if (uri.path === "/connect") {
    connectFromLink(uri.query);
    return;
  }
  if (uri.path === "/sync") {
    syncFromLink(uri.query);
    return;
  }
  if (uri.path !== "/auth") return;
  const { code, state, error } = parseCallback(uri.query);
  const pending = signIns.get(state);
  if (!pending) {
    vscode.window.showWarningMessage(t("StorageWeb: this sign-in is no longer pending. Start it again from VS Code."));
    return;
  }
  pending.done(error ? { error } : { code });
}

/**
 * El método para entrar con la cuenta de Windows (Microsoft Entra ID) si el servidor lo anuncia y VS Code
 * puede pedir el token (escritorio: en vscode.dev no hay agente de cuentas). @param {string} url
 * @returns {Promise<import("./connect").DesktopMethod | undefined>}
 */
async function windowsMethod(url) {
  if (vscode.env.uiKind === vscode.UIKind.Web || !vscode.authentication || !secureServer(url)) return undefined;
  const methods = await vscode.window.withProgress({
    location: vscode.ProgressLocation.Window, title: t("StorageWeb: connecting to {0}…", hostOf(url)),
  }, () => desktopMethods(url, { timeoutMs: 8000 }));
  const found = methods.find((m) => m.provider === "microsoft");
  if (!found) return undefined;
  const pinned = (ctx.globalState.get(WINDOWS_PINS) || {})[url];
  if (pinned && pinned !== methodPin(found)) {
    // El servidor pide el token de otra aplicación de Microsoft: podría ser para usarlo en otro sitio
    log(t("{0} asks for a different Microsoft application for the Windows account ({1}, before {2})", url,
      methodPin(found), pinned));
    const use = t("Use the new one");
    const answer = await vscode.window.showWarningMessage(
      t("StorageWeb: {0} now asks for a different Microsoft application to sign in with your Windows account. Use it only if the administrator changed the application; otherwise, sign in with the browser.", hostOf(url)),
      { modal: true }, use);
    if (answer !== use) return undefined;
  }
  return found;
}

/** Lo que se pidió a Microsoft para este servidor, para las próximas veces. @param {string} url @param {import("./connect").DesktopMethod} method */
async function pinWindows(url, method) {
  const pins = { ...(ctx.globalState.get(WINDOWS_PINS) || {}) };
  pins[url] = methodPin(method);
  await ctx.globalState.update(WINDOWS_PINS, pins);
}

/** Qué decir si StorageWeb no acepta la cuenta de Windows (lo que explica el servidor, si lo explica). @param {unknown} err */
function windowsErrorText(err) {
  if (!(err instanceof ConnectError)) return describe(err);
  if (err.serverMessage) return err.serverMessage;
  switch (err.code) {
    case "tokens_disabled": return reasonText("tokens_disabled");
    case "not_enabled": return t("This StorageWeb does not have the sign-in with the Windows account enabled: ask an administrator.");
    case "unknown_client": return t("This StorageWeb does not accept this extension for the sign-in with the Windows account: update StorageWeb.");
    case "invalid_token": return t("StorageWeb did not accept the Microsoft sign-in of your Windows account.");
    case "denied": return t("StorageWeb does not let this account in: ask an administrator.");
    default: return err.message;
  }
}

/**
 * Entrar con la cuenta de Windows: VS Code pide un token de Microsoft para StorageWeb (en Windows, con el
 * agente de cuentas del sistema: la primera vez pregunta la cuenta, luego no) y StorageWeb lo canjea por un
 * token de API para este equipo. Si no sale, lo dice; `retry`: se llegó a tener cuenta (puede valer otra).
 * @param {string} url @param {import("./connect").DesktopMethod} method @param {boolean} [another] elegir otra cuenta
 * @returns {Promise<{username: string, token: string} | {failed: true, retry: boolean}>}
 */
async function signInWithWindows(url, method, another = false) {
  /** @type {vscode.AuthenticationSession | undefined} */
  let session;
  try {
    session = await vscode.authentication.getSession(method.provider, sessionScopes(method),
      another ? { createIfNone: true, clearSessionPreference: true } : { createIfNone: true });
  } catch (err) {
    vscode.window.showWarningMessage(t("StorageWeb: the sign-in with the Windows account did not finish ({0}). Choose another way to sign in.",
      err instanceof Error ? err.message : String(err)));
    return { failed: true, retry: false };
  }
  if (!session || !session.accessToken) {
    vscode.window.showWarningMessage(t("StorageWeb: the sign-in with the Windows account did not finish. Choose another way to sign in."));
    return { failed: true, retry: false };
  }
  const token = session.accessToken, account = session.account ? session.account.label : "";
  try {
    const got = await vscode.window.withProgress({
      location: vscode.ProgressLocation.Notification, title: t("StorageWeb: signing in with the Windows account…"),
    }, () => redeemDesktop(url, method, token, os.hostname(), { language: vscode.env.language }));
    log(t("Signed in with the Windows account ({0}) as {1}: token «{2}»", account, got.username, got.name));
    await pinWindows(url, method);
    return { username: got.username, token: got.token };
  } catch (err) {
    const text = windowsErrorText(err);
    showError(new Error(account ? t("{0} (Windows account: {1})", text, account) : text));
    const code = err instanceof ConnectError ? err.code : "";
    return { failed: true, retry: code === "denied" || code === "invalid_token" };
  }
}

/**
 * Lo que se consiguió, si es de la cuenta del servidor ya añadido (`username`; sin él, cualquiera).
 * @param {{username: string, token: string} | undefined} got @param {string} [username]
 */
function sameAccount(got, username) {
  if (got && username && got.username.toLowerCase() !== username.toLowerCase()) {
    showError(new Error(t("You signed in as «{0}», but this server is set up for «{1}». Add it as another server instead.",
      got.username, username)));
    return undefined;
  }
  return got;
}

/**
 * Cómo conseguir las credenciales: con la cuenta de Windows (si el servidor lo admite), iniciando sesión en el
 * navegador o con usuario y token a mano.
 * `username`: el de un servidor ya añadido (no se pregunta y el que se consiga tiene que coincidir).
 * @param {string} url @param {string} title @param {string} [username]
 * @returns {Promise<{username: string, token: string} | undefined>}
 */
async function askCredentials(url, title, username) {
  const windows = await windowsMethod(url);
  return chooseCredentials(url, title, username, windows, Boolean(windows), false);
}

/**
 * La elección de `askCredentials`. Si la cuenta de Windows no sale, se vuelve a preguntar con las otras formas
 * (y «otra cuenta de Windows» si la que se usó no vale).
 * @param {string} url @param {string} title @param {string | undefined} username
 * @param {import("./connect").DesktopMethod | undefined} windows @param {boolean} offerWindows @param {boolean} another
 * @returns {Promise<{username: string, token: string} | undefined>}
 */
async function chooseCredentials(url, title, username, windows, offerWindows, another) {
  for (;;) {
    const items = [];
    if (windows && offerWindows) {
      items.push({ label: `$(account) ${another ? t("Sign in with another Windows account")
        : t("Sign in with your Windows account (Microsoft Entra ID)")}`, method: "windows",
        detail: t("Uses the account you signed in to Windows with, without the browser. Creates a token for this computer.") });
    }
    items.push(
      { label: `$(globe) ${t("Sign in with the browser")}`, method: "browser",
        detail: t("Uses the sign-in of StorageWeb (also Microsoft / Entra ID). Creates a token for this computer.") },
      { label: `$(key) ${t("User name and API token")}`, method: "token",
        detail: t("Paste a token created in StorageWeb → My profile → API tokens.") });
    const choice = await vscode.window.showQuickPick(items,
      { title, placeHolder: t("How do you want to sign in?"), ignoreFocusOut: true });
    if (!choice) return undefined;
    if (choice.method === "windows" && windows) {
      const result = await signInWithWindows(url, windows, another);
      if ("failed" in result) {
        offerWindows = another = result.retry;
        continue;
      }
      return sameAccount(result, username);
    }
    if (choice.method === "browser") return sameAccount(await signInWithBrowser(url), username);
    const user = username || (await vscode.window.showInputBox({ title, prompt: t("User name in StorageWeb"),
      ignoreFocusOut: true }) || "").trim();
    if (!user) return undefined;
    const token = await askToken(url, title);
    return token ? { username: user, token } : undefined;
  }
}

/** Lo que se tocó de un servidor: se olvida su cliente y su caché y se refrescan los paneles. @param {string} [id] */
function serverChanged(id) {
  if (id) {
    clients.delete(id);
    remote.forget(id);
    if (fsProvider) fsProvider.unblock(id);
  }
  serversTree.refresh();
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
  const existing = store.list().find((p) => p.url === url);
  if (existing) {
    vscode.window.showInformationMessage(t("StorageWeb: {0} is already added.", store.title(existing)));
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
  const profile = store.list().find((p) => p.url === url) || await addServerCommand(url);
  if (profile) await syncWithLocalCommand({ profile, path: link.folder });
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
  const credentials = await askCredentials(cleanUrl, title);
  if (!credentials) return undefined;
  const { username, token } = credentials;
  if (!(await checkAccess(new DavClient(cleanUrl, username, token)))) return undefined;
  const profile = await store.add({ url: cleanUrl, username }, token);
  serverChanged(profile.id);
  log(t("Server added: {0} ({1})", cleanUrl, username));
  return profile;
}

/** El servidor de un nodo del panel o, desde la paleta, el que se elija. */
async function profileArg(/** @type {any} */ node, allowAdd = false) {
  if (node && node.profile) return store.get(node.profile.id) || node.profile;
  return pickProfile(allowAdd);
}

async function pickProfile(allowAdd = false) {
  const all = store.list();
  if (!all.length) {
    if (allowAdd) return addServerCommand();
    vscode.window.showInformationMessage(t("Add a StorageWeb server first."), t("Add server…"))
      .then((c) => c && vscode.commands.executeCommand("storageweb.addServer"));
    return undefined;
  }
  /** @type {(vscode.QuickPickItem & {id?: string})[]} */
  const items = all.map((p) => ({ label: `$(server) ${store.title(p)}`, description: p.username, detail: p.url, id: p.id }));
  if (allowAdd) items.push({ label: `$(add) ${t("Add server…")}` });
  const choice = await vscode.window.showQuickPick(items, { placeHolder: t("StorageWeb server"), ignoreFocusOut: true });
  if (!choice) return undefined;
  return choice.id ? store.get(choice.id) : addServerCommand();
}

/** Las carpetas de esta ventana sincronizadas con ese servidor. @param {import("./servers").ServerProfile} profile */
function foldersOf(profile) {
  return (vscode.workspace.workspaceFolders || []).filter((f) => {
    const bind = binding(f);
    return bind && normalizeUrl(bind.server) === profile.url && bind.username.toLowerCase() === profile.username.toLowerCase();
  });
}

async function setTokenCommand(/** @type {any} */ node) {
  const profile = await profileArg(node);
  if (!profile) return;
  const credentials = await askCredentials(profile.url,
    t("StorageWeb: token for {0} ({1})", store.title(profile), profile.username), profile.username);
  if (credentials) await saveToken(profile, credentials.token);
}

/**
 * Guarda el token nuevo de un servidor (si funciona) y vuelve a arrancar sus carpetas sincronizadas.
 * @param {import("./servers").ServerProfile} profile @param {string} token
 */
async function saveToken(profile, token) {
  if (!(await checkAccess(new DavClient(profile.url, profile.username, token)))) return;
  await store.setToken(profile, token);
  serverChanged(profile.id);
  clearNotices({ server: profile.url, username: profile.username });
  for (const folder of foldersOf(profile)) await startFolder(folder);
  vscode.window.showInformationMessage(t("StorageWeb: token saved for {0}.", store.title(profile)));
}

/**
 * El token ya no vale (caducó, se revocó…): iniciar sesión otra vez con la misma cuenta, con la de Windows si
 * el servidor lo admite (sin preguntar nada si Windows ya sabe la cuenta) o en el navegador. Si la de Windows
 * no sale, se ofrecen las otras formas.
 * @param {import("./servers").ServerProfile} profile
 */
async function signInAgain(profile) {
  const windows = await windowsMethod(profile.url);
  // Directamente con Windows solo si ya se entró así en este servidor (con esta misma aplicación de Microsoft):
  // si no, se elige, como al añadirlo (un servidor que nunca lo usó no consigue el token sin que se pulse nada)
  const pinned = windows && (ctx.globalState.get(WINDOWS_PINS) || {})[profile.url] === methodPin(windows);
  let got;
  if (windows && !pinned) {
    got = await chooseCredentials(profile.url, t("StorageWeb: token for {0} ({1})", store.title(profile), profile.username),
      profile.username, windows, true, false);
  } else if (!windows) {
    got = sameAccount(await signInWithBrowser(profile.url), profile.username);
  } else {
    const result = await signInWithWindows(profile.url, windows);
    got = "failed" in result
      ? await chooseCredentials(profile.url, t("StorageWeb: token for {0} ({1})", store.title(profile), profile.username),
        profile.username, windows, result.retry, result.retry)
      : sameAccount(result, profile.username);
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
  const profile = store.find(who.server, who.username);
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
  ], { placeHolder: store.title(profile) });
  if (!choice) return;
  if (choice.action === "token") return setTokenCommand({ profile });
  if (choice.action === "label") {
    const label = await vscode.window.showInputBox({ prompt: t("Name shown in the panel (empty: the address)"),
      value: profile.label || hostOf(profile.url), ignoreFocusOut: true });
    if (label === undefined) return;
    await store.update(profile.id, { label: label.trim() === hostOf(profile.url) ? "" : label });
    serverChanged(profile.id);
    return;
  }
  const url = await vscode.window.showInputBox({ prompt: t("Address of StorageWeb"), value: profile.url,
    ignoreFocusOut: true, validateInput: (v) => (normalizeUrl(v) ? null : t("For example https://files.company.com")) });
  const cleanUrl = url && normalizeUrl(url);
  if (!cleanUrl || cleanUrl === profile.url) return;
  if (!(await acceptInsecure(cleanUrl))) return;
  const token = await store.token(profile);
  if (token && !(await checkAccess(new DavClient(cleanUrl, profile.username, token)))) return;
  const linked = foldersOf(profile);
  // El estado de antes (que llevaba la dirección en el nombre del archivo) se pasa ya al de la carpeta: con la
  // dirección nueva no se encontraría
  for (const folder of linked) {
    const bind = binding(folder);
    if (bind) await migrateLegacyState(folder, bind);
  }
  try {
    await store.update(profile.id, { url: cleanUrl });
  } catch (err) {
    showError(err);
    return;
  }
  for (const folder of linked) {  // las carpetas sincronizadas siguen con él
    await vscode.workspace.getConfiguration(SECTION, folder.uri).update("server", cleanUrl,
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
      store.title(profile)),
    { modal: true, detail: linked.length
      ? t("These folders stop synchronizing: {0}", linked.map((f) => f.name).join(", ")) : undefined }, remove);
  if (answer !== remove) return;
  await store.remove(profile.id);
  serverChanged(profile.id);
  for (const folder of linked) await startFolder(folder);
}

// --------------------------------------------------------------------------- archivos del servidor

/** @param {any} node */
function nodeUri(node) {
  return remoteUri(node.profile.id, node.kind === "server" ? "" : node.path);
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
          showError(err);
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
  const fatal = [...DENIED, "ip_banned", "account_disabled", "token_expired", "token_invalid", "tokens_disabled",
    "password_not_allowed", "mfa_requires_token", "throttled"].map((c) => reasonText(c, 403));
  fatal.push(t("The server rejected the user or the token."));
  return fatal.some((text) => err.message.includes(text));
}

async function newFolderCommand(/** @type {any} */ node) {
  if (!node || !node.profile) return;
  const name = await vscode.window.showInputBox({ prompt: t("Name of the new folder"), ignoreFocusOut: true,
    validateInput: validName });
  if (!name) return;
  try {
    await vscode.workspace.fs.createDirectory(remoteUri(node.profile.id, `${node.path}/${name.trim()}`));
  } catch (err) {
    showError(err);
  }
}

/** @param {string} value */
function validName(value) {
  const v = value.trim();
  return v && v !== "." && v !== ".." && /^[^\\/:*?"<>|\x00-\x1f]+$/.test(v) ? null : t("Invalid name");
}

/** @param {any} node @param {boolean} folders */
async function upload(node, folders) {
  if (!node || !node.profile) return;
  const picked = await vscode.window.showOpenDialog({
    canSelectFiles: !folders, canSelectFolders: folders, canSelectMany: true, openLabel: t("Upload"),
    title: t("Upload to «{0}»", node.path),
  });
  if (!picked || !picked.length) return;
  const pairs = picked.map((from) => ({ from, to: remoteUri(node.profile.id, `${node.path}/${path.basename(from.fsPath)}`) }));
  const done = await copyAll(pairs, t("Uploading to «{0}»…", node.path));
  if (done) log(t("Uploaded {0} item(s) to {1}", done, `${store.title(node.profile)}/${node.path}`));
}

async function downloadCommand(/** @type {any} */ node) {
  if (!node || !node.profile) return;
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
      showError(err);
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
  if (!node || !node.profile || !node.path.includes("/")) return;
  const dot = node.isDir ? -1 : node.name.lastIndexOf(".");
  const name = await vscode.window.showInputBox({ prompt: t("New name"), value: node.name, ignoreFocusOut: true,
    valueSelection: [0, dot > 0 ? dot : node.name.length], validateInput: validName });
  if (!name || name.trim() === node.name) return;
  const to = remoteUri(node.profile.id, `${parentOf(node.path)}/${name.trim()}`);
  try {
    await vscode.workspace.fs.rename(nodeUri(node), to, { overwrite: false });
  } catch (err) {
    showError(err instanceof vscode.FileSystemError && err.code === "FileExists"
      ? new Error(t("«{0}» already exists.", name.trim())) : err);
  }
}

async function deleteCommand(/** @type {any} */ node) {
  if (!node || !node.profile || !node.path.includes("/")) return;
  const remove = t("Delete");
  const answer = await vscode.window.showWarningMessage(
    node.isDir ? t("Delete the folder «{0}» and everything inside from the server?", node.name)
      : t("Delete «{0}» from the server?", node.name),
    { modal: true, detail: t("This cannot be undone.") }, remove);
  if (answer !== remove) return;
  try {
    await vscode.workspace.fs.delete(nodeUri(node), { recursive: true, useTrash: false });
  } catch (err) {
    showError(err);
  }
}

async function addToWorkspaceCommand(/** @type {any} */ node) {
  if (!node || !node.profile) return;
  const uri = nodeUri(node);
  if ((vscode.workspace.workspaceFolders || []).some((f) => f.uri.toString() === uri.toString())) return;
  const name = `${node.label || node.name} — ${store.title(node.profile)}`;
  const at = (vscode.workspace.workspaceFolders || []).length;
  if (!vscode.workspace.updateWorkspaceFolders(at, 0, { uri, name })) showError(new Error(t("Cannot add the folder.")));
}

// --------------------------------------------------------------------------- exclusiones

/**
 * Lo que no se sincroniza en una carpeta: lo de siempre (.git, node_modules, .venv…), `storageweb.exclude`,
 * el `.storagewebignore` de la carpeta y, si `storageweb.useGitignore`, su `.gitignore`.
 * @param {vscode.WorkspaceFolder} folder
 */
function exclusions(folder) {
  const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
  const patterns = [...DEFAULT_EXCLUDES, ".vscode/settings.json", ...(cfg.get("exclude") || [])];
  const files = [IGNORE_FILE, ...(cfg.get("useGitignore") !== false ? [".gitignore"] : [])];
  for (const name of files) {
    let text;
    try {
      text = fs.readFileSync(path.join(folder.uri.fsPath, name), "utf8");
    } catch {
      continue;  // no existe
    }
    const parsed = ignorePatterns(text);
    patterns.push(...parsed.patterns);
    if (parsed.unsupported.length) {
      log(t("{0}: in {1}, lines with «!» are not supported and are ignored: {2}", folder.name, name,
        parsed.unsupported.join(", ")));
    }
  }
  return excluder(patterns);
}

/** El `.storagewebignore` de la carpeta, creándolo con una explicación si no existe. @param {vscode.WorkspaceFolder} folder */
async function ignoreFile(folder) {
  const uri = vscode.Uri.joinPath(folder.uri, IGNORE_FILE);
  try {
    await vscode.workspace.fs.stat(uri);
  } catch {
    const header = [
      `# ${t("StorageWeb: what is not synchronized in this folder (like .gitignore). This file is synchronized too.")}`,
      `# ${t("folder/ = that folder anywhere · /path = from here · *.log = by extension · # = comment")}`,
      `# ${t("Always excluded: .git, node_modules, .venv, venv, __pycache__ and temporary files.")}`,
      "",
    ].join("\n");
    await vscode.workspace.fs.writeFile(uri, Buffer.from(header + "\n", "utf8"));
  }
  return uri;
}

/** Añade líneas al `.storagewebignore` (las que no estén ya). @param {vscode.WorkspaceFolder} folder @param {string[]} lines */
async function addToIgnoreFile(folder, lines) {
  const uri = await ignoreFile(folder);
  const current = Buffer.from(await vscode.workspace.fs.readFile(uri)).toString("utf8");
  const existing = new Set(current.split(/\r?\n/).map((l) => l.trim()));
  const added = lines.filter((l) => !existing.has(l));
  if (!added.length) return [];
  const text = current + (current.endsWith("\n") || !current ? "" : "\n") + added.join("\n") + "\n";
  await vscode.workspace.fs.writeFile(uri, Buffer.from(text, "utf8"));
  return added;
}

/** Explorador → «StorageWeb: No sincronizar»: añade lo elegido al `.storagewebignore`. */
async function excludeCommand(/** @type {vscode.Uri | undefined} */ uri, /** @type {vscode.Uri[] | undefined} */ uris) {
  const editor = vscode.window.activeTextEditor;
  const targets = (uris && uris.length ? uris : [uri || (editor && editor.document.uri)]).filter(Boolean);
  /** @type {Map<vscode.WorkspaceFolder, string[]>} */
  const byFolder = new Map();
  for (const target of /** @type {vscode.Uri[]} */ (targets)) {
    const folder = target.scheme === "file" ? vscode.workspace.getWorkspaceFolder(target) : undefined;
    if (!folder) continue;
    const rel = path.relative(folder.uri.fsPath, target.fsPath).split(path.sep).join("/");
    if (!rel || rel.startsWith("..") || rel === IGNORE_FILE) continue;
    let isDir = false;
    try {
      isDir = ((await vscode.workspace.fs.stat(target)).type & vscode.FileType.Directory) !== 0;
    } catch { /* ya no existe: como archivo */ }
    byFolder.set(folder, [...(byFolder.get(folder) || []), `/${rel}${isDir ? "/" : ""}`]);
  }
  if (!byFolder.size) {
    vscode.window.showInformationMessage(t("Choose files or folders of a folder of this window."));
    return;
  }
  for (const [folder, lines] of byFolder) {
    await addToIgnoreFile(folder, lines);
    vscode.window.showInformationMessage(
      t("StorageWeb: «{0}» will not be synchronized (added to {1}). What is already on the server stays there.",
        lines.map((l) => l.replace(/^\//, "")).join(", "), IGNORE_FILE));
    if (running.has(folder.uri.toString())) await startFolder(folder);
  }
}

/** Abrir el `.storagewebignore` de una carpeta (creándolo si hace falta). */
async function editExcludesCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given);
  if (!folder) return;
  await vscode.window.showTextDocument(await ignoreFile(folder));
}

// --------------------------------------------------------------------------- una carpeta sincronizada

class FolderSync {
  /** @param {vscode.WorkspaceFolder} folder @param {{server: string, username: string, remoteFolder: string}} bind @param {string} token */
  constructor(folder, bind, token) {
    this.folder = folder;
    this.bind = bind;
    const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
    const skip = exclusions(folder);
    this.skip = skip;
    this.client = new DavClient(bind.server, bind.username, token);
    // El estado es de la carpeta (local y remota), no de la dirección del servidor: cambiar el puerto no lo pierde.
    // Dentro va qué servidor era (su identificador y su dirección): otro servidor no lo usa (ver checkServer)
    const uris = stateUris(folder, bind);
    this.stateUri = uris.state;
    this.legacyUri = uris.legacy;
    /** @type {{id: string, url: string} | null} el servidor del estado */
    this.stateServer = null;
    this.serverChecked = false;
    /** Al reanudar tras una pausa: antes de la primera pasada, lo que va a hacer (previewOnResume) */
    this.previewPending = resumed.has(folder.uri.toString());
    this.pausedSince = resumed.get(folder.uri.toString()) || 0;
    resumed.delete(folder.uri.toString());
    this.engine = new SyncEngine({
      local: new LocalFs(folder.uri.fsPath, skip,
        (abs) => Promise.resolve(vscode.workspace.fs.delete(vscode.Uri.file(abs), { useTrash: true }))),
      remote: this.client,
      remoteRoot: bind.remoteFolder,
      store: { load: () => this.loadState(), save: (s) => this.saveState(s) },
      skip,
      log: (m) => log(`${folder.name}: ${m}`),
      conflictLabel: t("conflict"),
      conflictWinner: /** @type {any} */ (["newest", "local", "server"].includes(cfg.get("conflictWinner"))
        ? cfg.get("conflictWinner") : "newest"),
      uploadCopies: cfg.get("uploadConflictCopies") !== false,
    });
    this.maxConflicts = Number(cfg.get("confirmConflictsOver"));
    this.pollSeconds = Math.max(15, Number(cfg.get("pollSeconds")) || 60);
    this.autoSync = cfg.get("autoSync") !== false;
    this.maxDeletes = Number(cfg.get("confirmDeletesOver"));
    /** @type {Promise<unknown>} las operaciones van de una en una */
    this.queue = Promise.resolve();
    /** @type {Set<string>} */
    this.pending = new Set();
    this.timer = undefined;
    this.debounce = undefined;
    /** @type {Date | undefined} */
    this.lastSync = undefined;
    /** @type {string | undefined} */
    this.error = undefined;
    this.busy = false;
    this.stopped = false;
    /** En pausa por un error (bucle, carpeta del servidor que ya no está): «Sincronizar ahora» la vuelve a arrancar. */
    this.halted = false;
    this.retryTimer = undefined;
    /** Lo último avisado de esta carpeta (para no repetirlo en cada vuelta): sin permiso para escribir, demasiado grandes. */
    this.deniedShown = "";
    this.tooLargeShown = "";
    this.loopChecked = false;  // la primera pasada comprueba que no se sincroniza consigo misma
    this.queuedSync = false;
    this.lastDuration = 0;
    this.lastEnd = 0;
    this.reload = undefined;
    this.disposables = [];
  }

  async loadState() {
    const raw = await readJson(this.stateUri) || await migrateLegacyState(this.folder, this.bind);
    this.stateServer = raw && raw.server ? raw.server : null;
    return new Map(Object.entries(raw && raw.files ? raw.files : {}));
  }

  async saveState(state) {
    const server = { id: this.client.serverId || (this.stateServer && this.stateServer.id) || "", url: this.bind.server };
    this.stateServer = server;
    await writeJson(this.stateUri, { version: 2, server, files: Object.fromEntries(state) });
  }

  /**
   * ¿Es el mismo servidor de la última vez? Con los identificadores de los dos (el del estado y el que dice ahora),
   * se sabe sin preguntar: el mismo sigue donde lo dejó aunque cambie su dirección; otro, empieza de cero (se
   * compara todo y, si salen varios conflictos, se pregunta qué versión manda). Sin identificador (un servidor
   * antiguo) y otra dirección, se pregunta. `false`: se canceló (la carpeta queda en pausa).
   */
  async checkServer() {
    if (this.serverChecked) return true;
    const raw = await readJson(this.stateUri) || await migrateLegacyState(this.folder, this.bind);
    const before = raw && raw.server ? raw.server : { id: "", url: "" };
    const remembered = raw && raw.files ? Object.keys(raw.files).length : 0;
    this.serverChecked = true;
    if (!remembered) return true;                       // nada que confundir: la primera vez pregunta por los conflictos
    const now = await this.client.identify();           // (sin estado no hace falta: llega en las respuestas)
    if (before.id && now) {
      if (before.id === now) {
        if (before.url && before.url !== this.bind.server) {
          log(t("{0}: same server at a new address ({1} → {2}): it continues where it left off", this.folder.name,
            before.url, this.bind.server));
        }
        return true;
      }
      return this.askServer(true, before.url);
    }
    if (before.url && before.url !== this.bind.server) return this.askServer(false, before.url);
    return true;
  }

  /** @param {boolean} different otro identificador (seguro que es otro servidor) @param {string} oldUrl */
  async askServer(different, oldUrl) {
    const same = t("Yes, the same server"), fresh = t("Start from scratch");
    const detail = t("Starting from scratch compares everything again: what is equal is left alone and, if several files differ, you are asked which version wins. Nothing is deleted. Cancel pauses the synchronization.");
    const choice = await vscode.window.showWarningMessage(different
      ? t("StorageWeb: «{0}» was synchronized with another server ({1}): the one at {2} is a different server. To continue, the synchronization starts from scratch.",
        this.folder.name, oldUrl || "?", this.bind.server)
      : t("StorageWeb: «{0}» was synchronized with {1} and now the address is {2}. Is it the same server (a new address or port)? If it is, it continues where it left off.",
        this.folder.name, oldUrl, this.bind.server),
    { modal: true, detail }, ...(different ? [fresh] : [same, fresh]));
    if (choice === same) return true;                   // el estado se queda; al guardarlo, con la dirección nueva
    if (choice === fresh) {
      await forgetState(this.folder, this.bind);
      this.stateServer = null;
      log(t("{0}: synchronization started from scratch", this.folder.name));
      return true;
    }
    this.serverChecked = false;
    await setPaused([this.folder], true);
    return false;
  }

  /**
   * Al reanudar tras una pausa (previewOnResume): lo que va a hacer, antes de hacerlo. Con «risky» (de serie) solo
   * si hay borrados, conflictos o muchos cambios. `false`: Cancelar (se queda en pausa).
   */
  async confirmResume() {
    const mode = vscode.workspace.getConfiguration(SECTION, this.folder.uri).get("previewOnResume") || "risky";
    if (mode === "never") return true;
    const p = await this.engine.preview();
    const total = p.upload.length + p.download.length + p.deleteLocal.length + p.deleteRemote.length
      + p.conflict.length + p.compare.length;
    const risky = p.deleteLocal.length || p.deleteRemote.length || p.conflict.length || p.compare.length || total > 50;
    if (!total || (mode === "risky" && !risky)) return true;
    const go = t("Resume"), list = t("Show the list");
    const away = this.pausedSince ? pausedFor(Date.now() - this.pausedSince) : "";
    for (;;) {
      const choice = await vscode.window.showWarningMessage(
        t("StorageWeb: «{0}» resumes{1}. It will upload {2} and download {3}; delete {4} here and {5} on the server; {6} files changed on both sides (a conflict copy is kept of each).",
          this.folder.name, away ? t(" after {0} paused", away) : "", p.upload.length, p.download.length,
          p.deleteLocal.length, p.deleteRemote.length, p.conflict.length + p.compare.length),
        { modal: true, detail: t("Cancel: it stays paused and nothing is touched.") }, go, list);
      if (choice === list) { showPreview(this.folder, p); continue; }
      if (choice === go) return true;
      await setPaused([this.folder], true);
      return false;
    }
  }

  start() {
    const watcher = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(this.folder, "**/*"));
    const queue = (/** @type {vscode.Uri} */ uri) => this.changed(uri);
    this.disposables.push(watcher, watcher.onDidCreate(queue), watcher.onDidChange(queue), watcher.onDidDelete(queue));
    this.timer = setInterval(() => this.tick(), Math.min(this.pollSeconds, 30) * 1000);
    this.sync();
  }

  /**
   * Del temporizador: una sincronización completa si toca. Nunca se acumulan (si hay una en marcha o en
   * cola, no se pide otra) y, si la última tardó mucho, se espera más (el triple de lo que tardó).
   */
  tick() {
    if (this.stopped || this.busy || this.queuedSync) return;
    if (Date.now() - this.lastEnd < Math.max(this.pollSeconds * 1000, this.lastDuration * 3)) return;
    this.sync();
  }

  /** Deja de vigilar y de sincronizar sola (lo que esté en marcha sigue; ver stop). */
  pause() {
    clearInterval(this.timer);
    clearTimeout(this.debounce);
    clearTimeout(this.reload);
    clearTimeout(this.retryTimer);
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
  }

  /** En pausa hasta que la persona pida sincronizar (un error que no se arregla solo). */
  halt() {
    this.pause();
    this.halted = true;
  }

  /** Para del todo, también la pasada en curso (en cuanto termine el archivo que está tratando). */
  stop() {
    this.pause();
    this.stopped = true;
    this.engine.cancel();
  }

  /** @param {vscode.Uri} uri */
  changed(uri) {
    const rel = path.relative(this.folder.uri.fsPath, uri.fsPath).split(path.sep).join("/");
    if (!rel || rel.startsWith("..")) return;
    if (rel === IGNORE_FILE || (rel === ".gitignore" && vscode.workspace.getConfiguration(SECTION, this.folder.uri)
      .get("useGitignore") !== false)) {
      clearTimeout(this.reload);  // cambiaron las exclusiones: se vuelve a empezar con las nuevas
      this.reload = setTimeout(() => startFolder(this.folder), 1500);
    }
    if (!this.autoSync || this.skip(rel)) return;
    this.pending.add(rel);
    clearTimeout(this.debounce);
    this.debounce = setTimeout(() => this.push(), 1500);
  }

  /** Una operación detrás de otra, con el estado «sincronizando» mientras dura. @param {() => Promise<void>} job */
  serial(job) {
    const run = async () => {
      if (this.stopped) return;
      this.busy = true;
      updateStatus();
      try {
        await job();
      } catch (err) {
        this.fail(err);
      }
      this.busy = false;
      updateStatus();
    };
    const next = this.queue.then(run, run);
    this.queue = next.catch(() => undefined);
    return next;
  }

  push() {
    const paths = [...this.pending];
    this.pending.clear();
    if (!paths.length) return Promise.resolve();
    return this.serial(async () => {
      /** @type {{denied?: string, notUploaded?: number, tooLarge?: string[], restored?: string[]}} */
      const report = {};
      const clean = await this.engine.push(paths, report);
      this.error = undefined;
      this.lastSync = new Date();
      this.refusals({ denied: report.denied || "", tooLarge: report.tooLarge || [], restored: report.restored || [] }, false);
      if (!clean) await this.fullSync();  // cambió en el servidor entre medias
    });
  }

  /**
   * Lo que el servidor no aceptó sin que sea un fallo: escrituras sin permiso y archivos demasiado grandes. Se
   * avisa una vez (otra vez solo si cambia o tras reanudar); lo demás queda en el estado de la carpeta.
   * `full`: de una sincronización completa (si ya no pasa, se olvida lo avisado).
   * @param {{denied: string, tooLarge: string[], restored?: string[]}} r @param {boolean} full
   */
  refusals(r, full) {
    const restored = r.restored || [];
    if (r.denied) {
      if (!this.error) this.error = t("cannot upload changes: {0}", deniedReason(r.denied));
      if (r.denied !== this.deniedShown) {
        this.deniedShown = r.denied;
        const [buttons, act] = r.denied === "token_read_only" ? tokenFixes(this.bind, this.folder) : [[], () => undefined];
        vscode.window.showWarningMessage(restored.length
          ? t("StorageWeb: the changes in «{0}» cannot be uploaded to «{1}»: {2}. They stay on this computer; changes on the server still arrive. The files deleted here were downloaded again: {3}",
            this.folder.name, this.bind.remoteFolder, deniedReason(r.denied), someNames(restored))
          : t("StorageWeb: the changes in «{0}» cannot be uploaded to «{1}»: {2}. They stay on this computer; changes on the server still arrive.",
            this.folder.name, this.bind.remoteFolder, deniedReason(r.denied)), ...buttons).then(act);
      } else if (restored.length) {
        // Ya se avisó de que no se puede escribir, pero esto lo acaba de borrar la persona: que sepa por qué vuelve
        vscode.window.showWarningMessage(
          t("StorageWeb: what you deleted in «{0}» cannot be deleted on the server ({1}), so it was downloaded again: {2}",
            this.folder.name, deniedReason(r.denied), someNames(restored)));
      }
    } else if (full) {
      this.deniedShown = "";
    }
    const key = [...r.tooLarge].sort().join("\n");
    if (key && key !== this.tooLargeShown) {
      this.tooLargeShown = key;
      vscode.window.showWarningMessage(
        t("StorageWeb: these files of «{0}» are larger than the server allows and were not uploaded (they stay on this computer): {1}",
          this.folder.name, someNames(r.tooLarge)));
    } else if (!key && full) {
      this.tooLargeShown = "";
    }
  }

  /** Sincronización completa (también desde el comando y el temporizador). Si ya hay una en cola, esa. */
  sync() {
    if (this.queuedSync) return this.queue;
    this.queuedSync = true;
    return this.serial(async () => {
      this.queuedSync = false;
      const started = Date.now();
      try {
        await this.fullSync();
      } finally {
        this.lastDuration = Date.now() - started;
        this.lastEnd = Date.now();
      }
    });
  }

  async fullSync() {
    if (!(await this.checkServer())) return;
    if (this.previewPending) {
      this.previewPending = false;
      if (!(await this.confirmResume())) return;
    }
    const ask = this.askAgain;
    const summary = await this.engine.run({
      checkLoop: !this.loopChecked,
      maxConflicts: Number.isFinite(this.maxConflicts) ? this.maxConflicts : 3,
      confirmConflicts: async (count, paths) => {
        // Los mismos que se dejaron en espera: sin preguntar otra vez hasta que se pida («Sincronizar ahora»)
        const key = [...paths].sort().join("\n");
        if (key === this.heldConflicts && !ask) return null;
        const answer = await askConflicts(this.folder.name, count, paths);
        this.heldConflicts = answer === null ? key : "";
        return answer;
      },
      maxDeletes: Number.isFinite(this.maxDeletes) ? this.maxDeletes : 10,
      confirmDeletes: async (count, where) => {
        // Los mismos borrados que se cancelaron: sin preguntar otra vez hasta que se pida («Sincronizar ahora»)
        const key = [...where.here.map((p) => `+${p}`), ...where.server.map((p) => `-${p}`)].sort().join("\n");
        if (key === this.heldDeletes && !ask) return null;
        this.askAgain = false;
        const answer = await askDeletes(this.folder.name, where);
        this.heldDeletes = answer === null ? key : "";
        return answer;
      },
    });
    this.askAgain = false;
    if (summary.held && this.heldDeletes && this.heldShown !== this.heldDeletes) {
      this.heldShown = this.heldDeletes;
      const again = t("Synchronize now");
      vscode.window.showInformationMessage(
        t("StorageWeb: {0} deletions in «{1}» are on hold: nothing was deleted or restored. «Synchronize now» asks again.",
          summary.held, this.folder.name), again).then((c) => { if (c === again) syncAgain(this, true); });
    }
    if (summary.loopChecked !== false) this.loopChecked = true;  // sin permiso de escritura no se pudo: la próxima
    this.lastSync = new Date();
    this.error = summary.errors.length ? summary.errors[0].error : undefined;
    this.refusals(summary, true);
    if (!summary.fatal) clearNotices(this.bind);  // el servidor contesta: lo que pase de nuevo se vuelve a avisar
    if (summary.noSpace) {
      vscode.window.showWarningMessage(t("StorageWeb: «{0}» could not upload everything because there is no space on the server. {1}",
        this.folder.name, summary.noSpace));
    }
    if (summary.heldConflicts && this.heldShown !== this.heldConflicts) {
      this.heldShown = this.heldConflicts;
      const again = t("Synchronize now");
      vscode.window.showInformationMessage(
        t("StorageWeb: {0} files of «{1}» differ here and on the server and were left as they are. «Synchronize now» asks again which version wins.",
          summary.heldConflicts, this.folder.name), again).then((c) => { if (c === again) syncAgain(this, true); });
    }
    if (summary.conflicts.length > 3) {
      // Muchos de golpe: un solo aviso (no uno por archivo)
      const resolve = t("Resolve conflicts");
      vscode.window.showWarningMessage(
        t("StorageWeb: {0} files of «{1}» changed here and on the server; a conflict copy was kept of each: {2}",
          summary.conflicts.length, this.folder.name, someNames(summary.conflicts.map((c) => c.path))), resolve)
        .then((c) => { if (c === resolve) resolveConflictsCommand(this.folder); });
    } else {
      for (const { path: rel, copy, kept } of summary.conflicts) {
        const compare = t("Compare");
        vscode.window.showWarningMessage(kept === "local"
          ? t("StorageWeb: «{0}» changed here and on the server. Your version keeps the name; the server's is in «{1}».", rel, copy)
          : t("StorageWeb: «{0}» changed here and on the server. The server version keeps the name; yours is in «{1}».",
            rel, copy), compare).then((choice) => {
          if (choice !== compare) return;
          const left = vscode.Uri.joinPath(this.folder.uri, ...copy.split("/"));
          const right = vscode.Uri.joinPath(this.folder.uri, ...rel.split("/"));
          vscode.commands.executeCommand("vscode.diff", left, right, t("{0}: conflict copy ↔ current", path.basename(rel)));
        });
      }
    }
    if (summary.hidden) {
      log(t("{0}: {1} files are hidden on the server (storage.hidden): they stay only on this computer.",
        this.folder.name, summary.hidden));
    }
    if (summary.uploaded || summary.downloaded || summary.deletedLocal || summary.deletedRemote) {
      log(t("{0}: ↑ {1} · ↓ {2} · deleted {3}", this.folder.name, summary.uploaded, summary.downloaded,
        summary.deletedLocal + summary.deletedRemote));
    }
    if (summary.notUploaded) {
      log(t("{0}: {1} changes were not uploaded: {2}", this.folder.name, summary.notUploaded, deniedReason(summary.denied)));
    }
    if (summary.fatal) throw summary.fatal;  // lo que paró la pasada (401, IP bloqueada, mantenimiento…): ver fail
  }

  fail(err) {
    const message = err instanceof Error ? err.message : String(err);
    this.error = message;
    log(`${this.folder.name}: ${message}`);
    if (err instanceof RemoteRootMissing) {
      // Se borró o ya no hay acceso: en pausa (nada se borra aquí) hasta que la persona pida sincronizar
      this.halt();
      this.error = t("no access to «{0}» on the server, or it no longer exists: paused", this.bind.remoteFolder);
      const again = t("Synchronize now"), unlink = t("Unlink");
      vscode.window.showWarningMessage(
        t("StorageWeb: you no longer have access to «{0}» on the server, or it no longer exists. The synchronization of «{1}» is paused; nothing has been deleted.",
          this.bind.remoteFolder, this.folder.name), again, unlink).then((choice) => {
        if (choice === again) return startFolder(this.folder);
        if (choice === unlink) return unlinkCommand(this.folder);
        return undefined;
      });
      return;
    }
    if (err instanceof DavError) {
      if (this.failedOnServer(err)) return;
    }
    if (err instanceof SyncLoopError) {
      this.halt();  // no se sincroniza sola; «Sincronizar ahora» lo vuelve a comprobar
      this.error = err.localDir ? t("it contains the server copy of «{0}» ({1})", this.bind.remoteFolder, err.localDir)
        : t("it is the server copy of «{0}»", this.bind.remoteFolder);
      const exclude = t("Exclude «{0}»", err.localDir), unlink = t("Unlink");
      const buttons = err.localDir ? [exclude, unlink] : [unlink];
      vscode.window.showErrorMessage(err.localDir
        ? t("StorageWeb: «{0}» was not synchronized: «{1}» inside it is where the server keeps «{2}». Each upload would appear again inside the folder, endlessly.",
          this.folder.name, err.localDir, this.bind.remoteFolder)
        : t("StorageWeb: «{0}» is the very folder where the server keeps «{1}»: it cannot be synchronized with itself.",
          this.folder.name, this.bind.remoteFolder), { modal: true }, ...buttons).then(async (choice) => {
        if (choice === exclude) {
          await addToIgnoreFile(this.folder, [`/${err.localDir}/`]);
          await startFolder(this.folder);
        } else if (choice === unlink) {
          await unlinkCommand(this.folder);
        }
      });
      return;
    }
  }

  /**
   * Lo que dice el servidor al denegar algo (ver messages.js): se para o se espera, y se avisa una vez.
   * @param {DavError} err @returns {boolean} si era uno de esos casos
   */
  failedOnServer(err) {
    const who = this.bind, code = err.code;
    const title = (() => {
      const profile = store.find(who.server, who.username);
      return profile ? store.title(profile) : hostOf(who.server);
    })();
    if (err.status === 401) {
      if (code === "throttled") {
        // Demasiados intentos fallidos: se espera (seguir probando los alargaría) y se vuelve a probar sola
        this.halt();
        this.error = describe(err);
        const key = this.folder.uri.toString();
        this.retryTimer = setTimeout(() => { if (running.get(key) === this) startFolder(this.folder); },
          THROTTLED_RETRY_MINUTES * 60000);
        notifyOnce(who, "401:throttled", () => vscode.window.showWarningMessage(
          t("StorageWeb: {0} ({1}). «{2}» will try again in {3} minutes.", describe(err), title, this.folder.name,
            THROTTLED_RETRY_MINUTES)));
        return true;
      }
      this.stop();  // con estas credenciales no va a funcionar: no se insiste (cada intento cuenta como fallido)
      this.error = describe(err);
      notifyOnce(who, `401:${code}`, () => {
        if (code === "account_disabled" || code === "tokens_disabled") {
          vscode.window.showErrorMessage(describe(err));
          return;
        }
        const [buttons, act] = tokenFixes(who, this.folder);
        const text = code === "token_expired"
          ? t("StorageWeb: the API token for «{0}» has expired. Sign in again or set a new token.", title)
          : code === "token_invalid"
            ? t("StorageWeb: the server no longer recognizes the API token for «{0}» (revoked or deleted). Sign in again or set a new token.", title)
            : code === "password_not_allowed" || code === "mfa_requires_token"
              ? t("StorageWeb: {0} ({1})", describe(err), title)
              : t("StorageWeb: the server rejected the user or the token of «{0}» (revoked or expired?).", this.folder.name);
        vscode.window.showErrorMessage(text, ...(code ? buttons : [buttons[1]])).then(act);
      });
      return true;
    }
    if (err.status === 403 && code === "ip_banned") {
      this.stop();
      this.error = describe(err);
      notifyOnce(who, "403:ip_banned", () => vscode.window.showErrorMessage(t("StorageWeb: {0} ({1})", describe(err), title)));
      return true;
    }
    if (err.status === 503 || err.status === 502 || err.status === 504) {
      // Pasajero (restaurando una copia, o el servidor reiniciándose): sin avisos; se reintenta en la próxima vuelta
      this.error = code === "maintenance"
        ? t("the server is in maintenance (restoring a backup): it will try again shortly")
        : code === "location_maintenance"
          ? t("the storage of this folder is under maintenance: it will try again later")
          : t("the server is not responding (HTTP {0}): it will try again shortly", err.status);
      return true;
    }
    if (err.status === 0 && code === "interrupted") {
      this.error = t("a download was interrupted (nothing was saved): it will try again shortly");
      return true;
    }
    return false;
  }
}

// --------------------------------------------------------------------------- estado (barra y panel)

/** @returns {import("./views").SyncInfo[]} */
function syncInfos() {
  const infos = [];
  for (const folder of vscode.workspace.workspaceFolders || []) {
    const bind = binding(folder);
    if (!bind) continue;
    const s = running.get(folder.uri.toString());
    /** @type {import("./views").SyncInfo["state"]} */
    const state = isPaused(folder) ? "paused" : !s ? "notoken" : s.busy ? "busy" : s.error ? "error"
      : s.lastSync ? "ok" : "waiting";
    infos.push({ folder, ...bind, state, error: s && s.error, lastSync: s && s.lastSync });
  }
  return infos;
}

function updateStatus() {
  if (syncTree) syncTree.refresh();
  const all = [...running.values()];
  const paused = (vscode.workspace.workspaceFolders || []).filter((f) => binding(f) && isPaused(f));
  if (!all.length && paused.length) {
    status.text = "$(debug-pause) StorageWeb";
    status.tooltip = t("Synchronization paused: {0}", paused.map((f) => f.name).join(", "));
    status.show();
    return;
  }
  if (!all.length) {
    status.hide();
    return;
  }
  const busy = all.some((s) => s.busy);
  const failed = all.find((s) => s.error);
  status.text = busy ? "$(sync~spin) StorageWeb" : failed ? "$(warning) StorageWeb" : "$(cloud) StorageWeb";
  const lines = all.map((s) => {
    const where = `${s.bind.server}/f/${s.bind.remoteFolder}`;
    const when = s.lastSync ? t("synchronized at {0}", s.lastSync.toLocaleTimeString()) : t("not synchronized yet");
    return `${s.folder.name} ⇄ ${where} — ${s.error ? t("error: {0}", s.error) : when}`;
  });
  for (const f of paused) lines.push(`${f.name} — ${t("paused")}`);
  status.tooltip = lines.join("\n");
  status.show();
}

// --------------------------------------------------------------------------- pausa

/** Carpetas en pausa (en este espacio de trabajo; se mantiene al recargar). @returns {string[]} */
function pausedList() {
  const value = ctx.workspaceState.get(PAUSED);
  return Array.isArray(value) ? value : [];
}

/** @param {vscode.WorkspaceFolder} folder */
function isPaused(folder) {
  return pausedList().includes(folder.uri.toString());
}

/** @param {vscode.WorkspaceFolder[]} folders @param {boolean} paused */
async function setPaused(folders, paused) {
  const keys = new Set(pausedList());
  const since = { ...(ctx.workspaceState.get(PAUSED_AT) || {}) };
  for (const folder of folders) {
    const key = folder.uri.toString();
    if (paused) {
      keys.add(key);
      if (!since[key]) since[key] = Date.now();
    } else {
      keys.delete(key);
      resumed.set(key, since[key] || 0);       // la primera pasada dirá antes lo que va a hacer (previewOnResume)
      delete since[key];
    }
  }
  await ctx.workspaceState.update(PAUSED, [...keys]);
  await ctx.workspaceState.update(PAUSED_AT, since);
  for (const folder of folders) {
    await startFolder(folder);  // en pausa: se para (también la pasada en curso); si no, arranca
    log(paused ? t("{0}: paused", folder.name) : t("{0}: resumed", folder.name));
  }
  updatePausedContext();
}

/** Para los botones de «Pausar todo» / «Reanudar todo». */
function updatePausedContext() {
  const linked = (vscode.workspace.workspaceFolders || []).filter((f) => binding(f));
  vscode.commands.executeCommand("setContext", "storageweb.allPaused",
    linked.length > 0 && linked.every((f) => isPaused(f)));
}

/** Las carpetas de un nodo del panel o, sin él, todas las sincronizadas de esta ventana. */
function targetsOf(/** @type {any} */ node) {
  if (node && node.info) return [node.info.folder];
  if (node && node.uri) return [node];
  return (vscode.workspace.workspaceFolders || []).filter((f) => binding(f));
}

async function pauseCommand(/** @type {any} */ node) {
  const folders = targetsOf(node).filter((f) => !isPaused(f));
  if (folders.length) await setPaused(folders, true);
}

async function resumeCommand(/** @type {any} */ node) {
  const folders = targetsOf(node).filter((f) => isPaused(f));
  if (folders.length) await setPaused(folders, false);
}

// --------------------------------------------------------------------------- arranque

async function startFolder(/** @type {vscode.WorkspaceFolder} */ folder) {
  const key = folder.uri.toString();
  const generation = (starts.get(key) || 0) + 1;
  starts.set(key, generation);
  const stopOld = () => {
    const old = running.get(key);
    if (old) old.stop();
    running.delete(key);
  };
  stopOld();
  const bind = binding(folder);
  if (!bind) {
    updateStatus();
    return;
  }
  let token = await ctx.secrets.get(secretKey(bind.server, bind.username));
  let profile = store.find(bind.server, bind.username);
  if (!token && profile) token = await store.token(profile);
  if (token && !profile && normalizeUrl(bind.server)) {  // vinculada antes del panel: aparece en Servidores
    profile = await store.add({ url: bind.server, username: bind.username }, token);
    serversTree.refresh();
  }
  if (starts.get(key) !== generation) return;  // llegó otra orden de arranque mientras tanto: manda esa
  stopOld();
  if (isPaused(folder)) {
    updateStatus();
    return;
  }
  if (!token) {
    log(t("{0}: linked to {1} but there is no token on this computer: run «StorageWeb: Link folder».",
      folder.name, bind.server));
    updateStatus();
    return;
  }
  const sync = new FolderSync(folder, bind, token);
  running.set(key, sync);
  sync.start();
  updateStatus();
}

/** @param {vscode.Uri} uri */
function pendingKey(uri) {
  const p = path.resolve(uri.fsPath);
  return process.platform === "win32" ? p.toLowerCase() : p;
}

/** Una vinculación pedida desde el panel para una carpeta que había que abrir antes. @param {vscode.WorkspaceFolder} folder */
async function applyPending(folder) {
  if (folder.uri.scheme !== "file") return false;
  const pending = ctx.globalState.get(PENDING) || {};
  const key = pendingKey(folder.uri);
  const link = pending[key];
  if (!link) return false;
  delete pending[key];
  for (const [k, v] of Object.entries(pending)) if (Date.now() - (v.at || 0) > 86400000) delete pending[k];
  await ctx.globalState.update(PENDING, pending);
  const profile = store.get(link.profile);
  if (!profile || binding(folder)) return false;
  await applyLink(folder, profile, link.remoteFolder);
  return true;
}

async function startAll() {
  for (const folder of vscode.workspace.workspaceFolders || []) {
    if (!(await applyPending(folder))) await startFolder(folder);
  }
  for (const key of [...running.keys()]) {  // carpetas que ya no están en el espacio de trabajo
    if (!(vscode.workspace.workspaceFolders || []).some((f) => f.uri.toString() === key)) {
      const s = running.get(key);
      if (s) s.stop();
      running.delete(key);
    }
  }
  updateStatus();
}

// --------------------------------------------------------------------------- vincular

/** @param {any} given @returns {Promise<vscode.WorkspaceFolder | undefined>} */
async function pickFolder(given, onlyLinked = false) {
  if (given && given.uri) return given;
  if (given && given.info && given.info.folder) return given.info.folder;  // nodo del panel Sincronización
  const folders = (vscode.workspace.workspaceFolders || []).filter((f) => f.uri.scheme === "file"
    && (!onlyLinked || binding(f)));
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

/** Navegar por las carpetas del servidor y elegir una. @param {DavClient} client */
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
        validateInput: validName });
      if (name) {
        await client.mkdirs(`${current}/${name.trim()}`);
        return `${current}/${name.trim()}`;
      }
    }
  }
}

/** @param {vscode.WorkspaceFolder} folder @param {import("./servers").ServerProfile} profile @param {string} remoteFolder */
async function applyLink(folder, profile, remoteFolder) {
  const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
  const target = vscode.ConfigurationTarget.WorkspaceFolder;
  await cfg.update("server", profile.url, target);
  await cfg.update("username", profile.username, target);
  await cfg.update("remoteFolder", remoteFolder, target);
  log(t("{0}: linked to {1}/f/{2}", folder.name, profile.url, remoteFolder));
  await startFolder(folder);
  vscode.window.showInformationMessage(t("StorageWeb: «{0}» is synchronized with «{1}».", folder.name, remoteFolder));
}

/** ¿Seguro? si la carpeta ya estaba vinculada a otra cosa. @param {vscode.WorkspaceFolder} folder */
async function confirmRelink(folder) {
  const bind = binding(folder);
  if (!bind) return true;
  const change = t("Change");
  return (await vscode.window.showWarningMessage(
    t("«{0}» is already synchronized with «{1}». Synchronize it with the new folder instead?", folder.name,
      `${hostOf(bind.server)} · ${bind.remoteFolder}`), { modal: true }, change)) === change;
}

async function linkCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given);
  if (!folder) return;
  const profile = await pickProfile(true);
  if (!profile) return;
  let client = await clientFor(profile);
  if (!client) {
    const credentials = await askCredentials(profile.url, t("StorageWeb: link «{0}»", folder.name), profile.username);
    if (!credentials) return;
    await store.setToken(profile, credentials.token);
    serverChanged(profile.id);
    client = /** @type {DavClient} */ (await clientFor(profile));
  }
  let remoteFolder;
  try {
    await client.roots();
    remoteFolder = await pickRemoteFolder(client);
  } catch (err) {
    showError(err);
    return;
  }
  if (!remoteFolder || !(await confirmRelink(folder))) return;
  await applyLink(folder, profile, remoteFolder);
}

/** Desde el panel: sincronizar una carpeta del servidor con una de este equipo. */
async function syncWithLocalCommand(/** @type {any} */ node) {
  if (!node || !node.profile || !node.path) return;
  const picked = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false,
    openLabel: t("Synchronize with this folder"), title: t("Local folder to synchronize with «{0}»", node.path) });
  if (!picked || !picked.length) return;
  const local = picked[0];
  const folder = (vscode.workspace.workspaceFolders || []).find((f) => pendingKey(f.uri) === pendingKey(local));
  if (folder) {
    if (await confirmRelink(folder)) await applyLink(folder, node.profile, node.path);
    return;
  }
  // Hay que abrirla en VS Code primero: se apunta y se vincula al abrirse (puede ser en otra ventana)
  const pending = ctx.globalState.get(PENDING) || {};
  pending[pendingKey(local)] = { profile: node.profile.id, remoteFolder: node.path, at: Date.now() };
  await ctx.globalState.update(PENDING, pending);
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
    delete pending[pendingKey(local)];
    await ctx.globalState.update(PENDING, pending);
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
  const sync = running.get(folder.uri.toString());
  if (sync) sync.stop();
  const bind = binding(folder);
  if (bind) await forgetState(folder, bind);
  running.delete(folder.uri.toString());
  const cfg = vscode.workspace.getConfiguration(SECTION, folder.uri);
  for (const key of ["server", "username", "remoteFolder"]) {
    await cfg.update(key, undefined, vscode.ConfigurationTarget.WorkspaceFolder);
  }
  updateStatus();
}

async function signOutCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given, true);
  if (!folder) return;
  const bind = binding(folder);
  if (!bind) return;
  await ctx.secrets.delete(secretKey(bind.server, bind.username));
  const profile = store.find(bind.server, bind.username);
  if (profile) {
    await store.forgetToken(profile);
    serverChanged(profile.id);
  }
  for (const f of vscode.workspace.workspaceFolders || []) {
    const b = binding(f);
    if (b && b.server === bind.server && b.username === bind.username) await startFolder(f);
  }
  vscode.window.showInformationMessage(t("StorageWeb: the token was removed from this computer."));
}

async function syncNowCommand(/** @type {any} */ node) {
  if (node && node.info && node.info.state === "paused") {
    await setPaused([node.info.folder], false);
    return;
  }
  if (node && node.info) {
    const s = running.get(node.info.folder.uri.toString());
    if (s) await syncAgain(s);
    else if (node.info.state === "notoken") await linkCommand(node.info.folder);
    return;
  }
  if (!running.size) {
    vscode.window.showInformationMessage(t("No folder is linked to StorageWeb."), t("Link folder"))
      .then((c) => c && vscode.commands.executeCommand("storageweb.link"));
    return;
  }
  await Promise.all([...running.values()].map(syncAgain));
}

/**
 * La persona pide sincronizar: una pasada completa o, si se paró por un error (token, cuenta, IP, carpeta que
 * ya no está, bucle), volver a arrancarla; lo que vuelva a fallar se vuelve a avisar. @param {FolderSync} s
 */
async function syncAgain(s, ask = true) {
  s.askAgain = ask;                           // los borrados en espera (se canceló la pregunta): se vuelve a preguntar
  if (!s.stopped && !s.halted) return s.sync();
  clearNotices(s.bind);
  return startFolder(s.folder);
}

/** @param {string} url @param {string} folderPath */
function webUrl(url, folderPath) {
  const parts = folderPath.split("/").filter((p) => p && p !== ".");
  return vscode.Uri.parse(`${url}/f/${parts.map(encodeURIComponent).join("/")}`);
}

async function openInBrowserCommand(/** @type {any} */ node) {
  if (node && node.kind === "server") return vscode.env.openExternal(vscode.Uri.parse(node.profile.url));
  if (node && node.kind === "entry") {
    return vscode.env.openExternal(webUrl(node.profile.url, node.isDir ? node.path : parentOf(node.path)));
  }
  const editor = vscode.window.activeTextEditor;
  if (!node && editor && editor.document.uri.scheme === SCHEME) {
    const profile = store.get(editor.document.uri.authority);
    if (profile) return vscode.env.openExternal(webUrl(profile.url, parentOf(editor.document.uri.path)));
  }
  const folder = node && node.info ? node.info.folder
    : (editor && vscode.workspace.getWorkspaceFolder(editor.document.uri)) || await pickFolder(undefined, true);
  if (!folder) return;
  const bind = binding(folder);
  if (!bind) return;
  let rel = "";
  if (!node && editor && vscode.workspace.getWorkspaceFolder(editor.document.uri) === folder) {
    rel = path.dirname(path.relative(folder.uri.fsPath, editor.document.uri.fsPath)).split(path.sep).join("/");
  }
  return vscode.env.openExternal(webUrl(bind.server, `${bind.remoteFolder}/${rel}`));
}

async function menuCommand() {
  const items = [
    { label: `$(sync) ${t("Synchronize now")}`, command: "storageweb.syncNow" },
    { label: `$(link-external) ${t("Open in the browser")}`, command: "storageweb.openInBrowser" },
    { label: `$(output) ${t("Show log")}`, command: "storageweb.showLog" },
    { label: `$(list-unordered) ${t("What would it do now?")}`, command: "storageweb.preview" },
    { label: `$(git-merge) ${t("Resolve conflicts…")}`, command: "storageweb.resolveConflicts" },
    running.size
      ? { label: `$(debug-pause) ${t("Pause synchronization")}`, command: "storageweb.pause" }
      : { label: `$(debug-start) ${t("Resume synchronization")}`, command: "storageweb.resume" },
    { label: `$(debug-disconnect) ${t("Unlink folder…")}`, command: "storageweb.unlink" },
  ];
  const choice = await vscode.window.showQuickPick(items, { placeHolder: "StorageWeb" });
  if (choice) vscode.commands.executeCommand(choice.command);
}

// --------------------------------------------------------------------------- el estado de cada carpeta

/**
 * Dónde se guarda lo que se recuerda de la última sincronización de una carpeta: `state`, el de la carpeta (local y
 * remota; dentro, de qué servidor es) y `legacy`, el de antes (llevaba la dirección del servidor en el nombre: al
 * cambiar el puerto se perdía y todo salía como conflicto).
 * @param {vscode.WorkspaceFolder} folder @param {{server: string, remoteFolder: string}} bind
 */
function stateUris(folder, bind) {
  const sha = (/** @type {string} */ text) => crypto.createHash("sha1").update(text).digest("hex");
  return {
    state: vscode.Uri.joinPath(ctx.globalStorageUri, `sync-${sha(`${folder.uri}|${bind.remoteFolder}`)}.json`),
    legacy: vscode.Uri.joinPath(ctx.globalStorageUri, `state-${sha(`${folder.uri}|${bind.server}|${bind.remoteFolder}`)}.json`),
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
  await vscode.workspace.fs.createDirectory(ctx.globalStorageUri);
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
      t("Files: {0}", someNames(paths)),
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
  log(t("{0}: what the next synchronization would do{1}", folder.name, p.stateless ? t(" (nothing is remembered of the last one)") : ""));
  for (const [key, title] of sections) {
    if (!p[key].length) continue;
    log(`  ${title} (${p[key].length}):`);
    for (const rel of p[key]) log(`    ${rel}`);
  }
  output.show(true);
}

/** Una carpeta vinculada con su motor (la que está sincronizando o, en pausa, una que no arranca). */
async function syncOf(/** @type {vscode.WorkspaceFolder} */ folder) {
  const running_ = running.get(folder.uri.toString());
  if (running_) return running_;
  const bind = binding(folder);
  if (!bind) return null;
  let token = await ctx.secrets.get(secretKey(bind.server, bind.username));
  const profile = store.find(bind.server, bind.username);
  if (!token && profile) token = await store.token(profile);
  return token ? new FolderSync(folder, bind, token) : null;
}

/** «¿Qué haría ahora?»: la vista previa de una carpeta, sin hacer nada. */
async function previewCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given, true);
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
  const folder = await pickFolder(given, true);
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
  log(t("{0}: conflict copy resolved: {1}", folder.name, c.rel));
  vscode.window.showInformationMessage(t("StorageWeb: done. The change is synchronized like any other."));
}

/** «Empezar de cero»: olvidar lo que se recuerda de la última sincronización y volver a comparar todo. */
async function resetSyncCommand(/** @type {any} */ given) {
  const folder = await pickFolder(given, true);
  if (!folder) return;
  const bind = binding(folder);
  if (!bind) return;
  const go = t("Start from scratch");
  const answer = await vscode.window.showWarningMessage(
    t("Start the synchronization of «{0}» from scratch?", folder.name),
    { modal: true, detail: t("What is remembered of the last synchronization is forgotten and everything is compared again: what is equal is left alone and, if several files differ, you are asked which version wins. Nothing is deleted.") },
    go);
  if (answer !== go) return;
  const sync = running.get(folder.uri.toString());
  if (sync) sync.stop();
  running.delete(folder.uri.toString());
  await forgetState(folder, bind);
  log(t("{0}: synchronization started from scratch", folder.name));
  await startFolder(folder);
}

// --------------------------------------------------------------------------- activación

/** @param {vscode.ExtensionContext} context */
function activate(context) {
  ctx = context;
  output = vscode.window.createOutputChannel("StorageWeb");
  status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  status.command = "storageweb.menu";
  store = new ServerStore(context.globalState, context.secrets);
  remote = new RemoteFs(async (id) => {
    const profile = store.get(id);
    if (!profile) throw new RemoteFsError("FileNotFound", "", `Unknown StorageWeb server: ${id}`);
    const client = await clientFor(profile);
    if (!client) throw new RemoteFsError("NoPermissions", "", "The server rejected the user or the token");
    return client;
  });
  fsProvider = new StorageWebFs(remote);
  // Los archivos abiertos de un servidor que rechaza las credenciales, la cuenta o la IP dejan de comprobarse: se avisa una vez
  fsProvider.onPollError = (id, err) => {
    const profile = store.get(id);
    if (!profile) return;
    notifyOnce({ server: profile.url, username: profile.username }, `poll:${codeOf(err)}`, () => {
      const [buttons, act] = needsToken(err) ? tokenFixes({ server: profile.url, username: profile.username })
        : [[], () => undefined];
      vscode.window.showWarningMessage(
        t("StorageWeb: the files open from «{0}» are no longer checked for changes: {1}", store.title(profile), describe(err)),
        ...buttons).then(act);
    });
  };
  serversTree = new ServersTree(store, remote);
  syncTree = new SyncTree(syncInfos);
  const serversView = vscode.window.createTreeView("storageweb.servers", { treeDataProvider: serversTree, showCollapseAll: true });
  const syncView = vscode.window.createTreeView("storageweb.syncs", { treeDataProvider: syncTree });
  const command = (/** @type {string} */ id, /** @type {(...args: any[]) => any} */ fn) =>
    vscode.commands.registerCommand(id, async (...args) => {
      try {
        return await fn(...args);
      } catch (err) {
        showError(err);
      }
    });
  context.subscriptions.push(
    output, status, serversView, syncView,
    vscode.workspace.registerFileSystemProvider(SCHEME, fsProvider, { isCaseSensitive: true }),
    fsProvider,
    vscode.window.registerUriHandler({ handleUri }),
    fsProvider.onDidChangeFile((events) => serversTree.changed(events)),
    command("storageweb.link", linkCommand),
    command("storageweb.unlink", unlinkCommand),
    command("storageweb.signOut", signOutCommand),
    command("storageweb.syncNow", syncNowCommand),
    command("storageweb.openInBrowser", openInBrowserCommand),
    command("storageweb.showLog", () => output.show()),
    command("storageweb.menu", menuCommand),
    command("storageweb.addServer", addServerCommand),
    command("storageweb.editServer", editServerCommand),
    command("storageweb.setToken", setTokenCommand),
    command("storageweb.removeServer", removeServerCommand),
    command("storageweb.refresh", () => serversTree.refresh()),
    command("storageweb.refreshNode", (node) => {
      if (node && node.profile) remote.forget(node.profile.id);
      serversTree.refresh(node && node.kind !== "message" ? node : undefined);
    }),
    command("storageweb.openRemote", (node) => node && node.profile
      && vscode.commands.executeCommand("vscode.open", nodeUri(node))),
    command("storageweb.newFolder", newFolderCommand),
    command("storageweb.uploadFiles", (node) => upload(node, false)),
    command("storageweb.uploadFolder", (node) => upload(node, true)),
    command("storageweb.download", downloadCommand),
    command("storageweb.rename", renameCommand),
    command("storageweb.delete", deleteCommand),
    command("storageweb.addToWorkspace", addToWorkspaceCommand),
    command("storageweb.syncWithLocal", syncWithLocalCommand),
    command("storageweb.exclude", excludeCommand),
    command("storageweb.pause", pauseCommand),
    command("storageweb.resume", resumeCommand),
    command("storageweb.editExcludes", editExcludesCommand),
    command("storageweb.preview", previewCommand),
    command("storageweb.resolveConflicts", resolveConflictsCommand),
    command("storageweb.resetSync", resetSyncCommand),
    vscode.workspace.onDidChangeWorkspaceFolders(() => startAll().then(updatePausedContext)),
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (!e.affectsConfiguration(SECTION)) return;
      if (e.affectsConfiguration(`${SECTION}.refreshSeconds`)) fsProvider.schedule();
      for (const folder of vscode.workspace.workspaceFolders || []) {
        if (e.affectsConfiguration(SECTION, folder.uri)) startFolder(folder);
      }
    }),
    { dispose: () => { for (const s of running.values()) s.stop(); running.clear(); } },
  );
  startAll().then(updatePausedContext);
}

function deactivate() {
  for (const s of running.values()) s.stop();
  running.clear();
}

module.exports = { activate, deactivate };
