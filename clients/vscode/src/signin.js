// @ts-check
"use strict";
// Entrar en un servidor: el cliente WebDAV de cada uno, el token, el navegador (PKCE) y la cuenta de Windows.
const os = require("os");
const vscode = require("vscode");
const { ConnectError, desktopMethods, exchange, methodPin, parseCallback, redeemDesktop, secureServer, sessionScopes, startRequest } = require("./connect");
const { DavClient } = require("./dav");
const { describeError, reasonText } = require("./messages");
const { hostOf } = require("./connections");
const t = vscode.l10n.t;
const common = require("./common");
const serverCommands = require("./server-commands");

/** @param {import("./connections").Connection} connection @returns {Promise<DavClient | undefined>} */
async function clientFor(connection) {
  const token = await common.store.token(connection);
  if (!token) return undefined;
  const key = `${connection.url}|${connection.username}|${token}`;
  const cached = common.clients.get(connection.id);
  if (cached && cached.key === key) return cached.client;
  const client = new DavClient(connection.url, connection.username, token);
  common.clients.set(connection.id, { key, client });
  return client;
}

/** Comprueba la dirección, el usuario y el token (lista las carpetas de arriba). @returns {Promise<boolean>} */
async function checkAccess(/** @type {DavClient} */ client) {
  try {
    await client.roots();
    return true;
  } catch (err) {
    common.showError(err);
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
    vscode.Uri.parse(`${vscode.env.uriScheme}://${common.ctx.extension.id}/auth`));
  const request = startRequest(url, callback.toString(true), os.hostname());
  /** @type {Promise<{code?: string, error?: string}>} */
  const answer = new Promise((resolve) => {
    common.signIns.set(request.state, { serverUrl: url, verifier: request.verifier, done: resolve });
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
      new Promise((resolve) => { timer = setTimeout(() => resolve({ error: "timeout" }), common.SIGN_IN_MINUTES * 60000); }),
    ]));
    if (result.error === "cancelled") return undefined;
    if (result.error === "timeout") throw new Error(t("The sign-in in the browser was not completed in {0} minutes.", common.SIGN_IN_MINUTES));
    if (result.error) throw new Error(t("Access was not granted in the browser."));
    const got = await exchange(url, result.code || "", request.verifier);
    common.log(t("Signed in from the browser as {0}: token «{1}»", got.username, got.label));
    return { username: got.username, token: got.token };
  } catch (err) {
    common.showError(err instanceof ConnectError && err.code === "unsupported"
      ? new Error(t("This StorageWeb does not support signing in from the browser yet: use a user name and an API token."))
      : err);
    return undefined;
  } finally {
    clearTimeout(timer);
    common.signIns.delete(request.state);
  }
}

/** La vuelta del navegador: vscode://storageweb.storageweb-sync/auth?code=…&state=… @param {vscode.Uri} uri */
function handleUri(uri) {
  if (uri.path === "/connect") {
    serverCommands.connectFromLink(uri.query);
    return;
  }
  if (uri.path === "/sync") {
    serverCommands.syncFromLink(uri.query);
    return;
  }
  if (uri.path !== "/auth") return;
  const { code, state, error } = parseCallback(uri.query);
  const pending = common.signIns.get(state);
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
  if (!common.policies.signIn("windows")) return undefined;  // la organización no la permite (policy.js)
  if (vscode.env.uiKind === vscode.UIKind.Web || !vscode.authentication || !secureServer(url)) return undefined;
  const methods = await vscode.window.withProgress({
    location: vscode.ProgressLocation.Window, title: t("StorageWeb: connecting to {0}…", hostOf(url)),
  }, () => desktopMethods(url, { timeoutMs: 8000 }));
  const found = methods.find((m) => m.provider === "microsoft");
  if (!found) return undefined;
  const pinned = (common.ctx.globalState.get(common.WINDOWS_PINS) || {})[url];
  if (pinned && pinned !== methodPin(found)) {
    // El servidor pide el token de otra aplicación de Microsoft: podría ser para usarlo en otro sitio
    common.log(t("{0} asks for a different Microsoft application for the Windows account ({1}, before {2})", url,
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
  const pins = { ...(common.ctx.globalState.get(common.WINDOWS_PINS) || {}) };
  pins[url] = methodPin(method);
  await common.ctx.globalState.update(common.WINDOWS_PINS, pins);
}

/** Qué decir si StorageWeb no acepta la cuenta de Windows (lo que explica el servidor, si lo explica). @param {unknown} err */
function windowsErrorText(err) {
  if (!(err instanceof ConnectError)) return describeError(err);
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
    common.log(t("Signed in with the Windows account ({0}) as {1}: token «{2}»", account, got.username, got.label));
    await pinWindows(url, method);
    return { username: got.username, token: got.token };
  } catch (err) {
    const text = windowsErrorText(err);
    common.showError(new Error(account ? t("{0} (Windows account: {1})", text, account) : text));
    const code = err instanceof ConnectError ? err.code : "";
    return { failed: true, retry: code === "denied" || code === "invalid_token" };
  }
}

/**
 * Entrar con la cuenta de Windows sin preguntar nada (un servidor que pone la organización, policy.js `Servers`): solo
 * si VS Code ya puede dar la sesión de Microsoft sin enseñar nada (`silent`). Si no, `undefined` (se entra con un clic,
 * como siempre). @param {string} url @param {import("./connect").DesktopMethod} method
 * @returns {Promise<{username: string, token: string} | undefined>}
 */
async function signInSilently(url, method) {
  /** @type {vscode.AuthenticationSession | undefined} */
  let session;
  try {
    session = await vscode.authentication.getSession(method.provider, sessionScopes(method), { silent: true });
  } catch {
    return undefined;
  }
  if (!session || !session.accessToken) return undefined;
  try {
    const got = await redeemDesktop(url, method, session.accessToken, os.hostname(), { language: vscode.env.language });
    common.log(t("Signed in with the Windows account ({0}) as {1}: token «{2}»", session.account ? session.account.label : "",
      got.username, got.label));
    await pinWindows(url, method);
    return { username: got.username, token: got.token };
  } catch (err) {
    common.warn(t("{0}: the automatic sign-in with the Windows account failed: {1}", hostOf(url), windowsErrorText(err)));
    return undefined;
  }
}

/**
 * Lo que se consiguió, si es de la cuenta del servidor ya añadido (`username`; sin él, cualquiera).
 * @param {{username: string, token: string} | undefined} got @param {string} [username]
 */
function sameAccount(got, username) {
  if (got && username && got.username.toLowerCase() !== username.toLowerCase()) {
    common.showError(new Error(t("You signed in as «{0}», but this server is set up for «{1}». Add it as another server instead.",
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
 * La elección de `askCredentials`, entre las formas que permite la organización (policy.js). Si la cuenta de
 * Windows no sale, se vuelve a preguntar con las otras formas (y «otra cuenta de Windows» si la que se usó no vale).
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
    if (common.policies.signIn("browser")) {
      items.push({ label: `$(globe) ${t("Sign in with the browser")}`, method: "browser",
        detail: t("Uses the sign-in of StorageWeb (also Microsoft / Entra ID). Creates a token for this computer.") });
    }
    if (common.policies.signIn("token")) {
      items.push({ label: `$(key) ${t("User name and API token")}`, method: "token",
        detail: t("Paste a token created in StorageWeb → My profile → API tokens.") });
    }
    if (!items.length) {
      // Solo queda la cuenta de Windows, que este servidor no ofrece (o ya no sale)
      common.showError(new Error(t("Your organization only allows signing in with the Windows account, and it is not available for this server.")));
      return undefined;
    }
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

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.askCredentials = askCredentials;
exports.checkAccess = checkAccess;
exports.chooseCredentials = chooseCredentials;
exports.clientFor = clientFor;
exports.handleUri = handleUri;
exports.sameAccount = sameAccount;
exports.signInWithBrowser = signInWithBrowser;
exports.signInSilently = signInSilently;
exports.signInWithWindows = signInWithWindows;
exports.windowsMethod = windowsMethod;
