// @ts-check
"use strict";
// Los servidores del panel: añadir, editar, quitar, el token y los enlaces vscode:// para conectar y sincronizar.
const vscode = require("vscode");
const { methodPin, parseSyncLink, secureServer } = require("./connect");
const { DavClient } = require("./dav");
const { describeError } = require("./messages");
const { hostOf, normalizeUrl } = require("./connections");
const t = vscode.l10n.t;
const exclusive = require("./exclusive");
const common = require("./common");
const linking = require("./link");
const serverSettings = require("./server-settings");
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
 * Lo que falla de una dirección escrita (para `validateInput`): que no lo sea o que la organización no permita ese
 * servidor (policy.js, `AllowedServers`). `null`: vale. @param {string} value
 */
function addressProblem(value) {
  const url = normalizeUrl(value);
  if (!url) return t("For example https://files.company.com");
  if (!common.policies.serverAllowed(url)) {
    return t("Your organization only allows these servers: {0}", common.policies.allowedText());
  }
  return null;
}

/** Si la organización permite ese servidor; si no, lo dice. @param {string} url */
function allowedOrSay(url) {
  if (common.policies.serverAllowed(url)) return true;
  vscode.window.showErrorMessage(t("StorageWeb: your organization does not allow the server {0}. Allowed: {1}", url,
    common.policies.allowedText()));
  return false;
}

/**
 * Un servidor por http que no es este equipo: el token iría sin cifrar en cada petición y cualquiera en la red
 * (la wifi de una cafetería, un proxy) lo leería y entraría en los archivos. Se pregunta antes de usarlo; si la
 * organización no lo permite (`AllowInsecureServers`), no se usa.
 * @param {string} url @returns {Promise<boolean>}
 */
async function acceptInsecure(url) {
  if (secureServer(url)) return true;
  if (!common.policies.insecureAllowed()) {
    vscode.window.showErrorMessage(t("StorageWeb: {0} does not use HTTPS and your organization only allows servers with HTTPS.", url));
    return false;
  }
  const use = t("Use it anyway");
  const pick = await vscode.window.showWarningMessage(
    t("{0} does not use HTTPS: the API token would travel unencrypted and anyone on the network could read it and use your files. Use HTTPS unless it is a test server.", url),
    { modal: true }, use);
  return pick === use;
}

/**
 * «Abrir en VS Code» desde el Inicio de StorageWeb: ``vscode://storageweb.storageweb-sync/connect?server_url=<dirección>``.
 * Nunca añade el servidor solo: abre el alta con la dirección puesta para confirmarla (un enlace de cualquier web
 * podría traer otro servidor) y sigue como siempre (el navegador, sin copiar tokens). Si ya está, lo dice.
 * @param {string} query
 */
async function connectFromLink(query) {
  const url = normalizeUrl(new URLSearchParams(query || "").get("server_url") || "");
  if (!url || !allowedOrSay(url)) return undefined;
  const existing = common.store.list().find((p) => p.url === url);
  if (existing) {
    vscode.window.showInformationMessage(t("StorageWeb: {0} is already added.", common.store.title(existing)));
    return existing;
  }
  return addServerCommand(url);
}

/**
 * «Sincronizar con VS Code» desde el explorador de la web: vscode://storageweb.storageweb-sync/sync?server_url=…&root_key=…&path=…
 * Si el servidor no está añadido, se añade (con su confirmación); luego, como «Sincronizar con una carpeta local»: se
 * elige la carpeta del equipo. @param {string} query
 */
async function syncFromLink(query) {
  const link = parseSyncLink(query);
  const url = link && normalizeUrl(link.serverUrl);
  if (!link || !url || !allowedOrSay(url)) return;
  const connection = common.store.list().find((p) => p.url === url) || await addServerCommand(url);
  if (connection) await linking.syncWithLocalCommand({ connection, rootKey: link.rootKey, remotePath: link.remotePath });
}

/**
 * Añadir un servidor: se escribe su dirección (`prefill`: ya puesta, desde un enlace de StorageWeb, para
 * confirmarla) o, si es uno de los que pone la organización (un nodo `managed` del panel, policy.js), sin escribir
 * nada: solo iniciar sesión.
 * @param {string | {kind: "managed", server: import("./policy").ManagedServer}} [prefill]
 */
async function addServerCommand(prefill) {
  const managed = prefill && typeof prefill === "object" && prefill.kind === "managed" ? prefill.server : undefined;
  const title = managed ? t("StorageWeb: sign in to {0}", managed.label || hostOf(managed.url)) : t("StorageWeb: add server");
  const url = managed ? managed.url : await vscode.window.showInputBox({
    title, prompt: t("Address of StorageWeb"), value: typeof prefill === "string" ? prefill : "https://",
    ignoreFocusOut: true, validateInput: addressProblem,
  });
  if (!url) return undefined;
  const cleanUrl = /** @type {string} */ (normalizeUrl(url));
  if (!allowedOrSay(cleanUrl) || !(await acceptInsecure(cleanUrl))) return undefined;
  const credentials = await signin.askCredentials(cleanUrl, title);
  if (!credentials) return undefined;
  const { username, token } = credentials;
  const client = new DavClient(cleanUrl, username, token);
  if (!(await signin.checkAccess(client))) return undefined;
  return addChecked(cleanUrl, username, token, client);
}

/**
 * Lo que dice un servidor antes de añadirlo (su identificador y si pide estar solo); `null` si no lo sabe dar (uno
 * anterior: entonces su identificador, de sus respuestas). @param {DavClient} client
 * @returns {Promise<import("./dav").ClientSettings | null>}
 */
async function settingsOf(client) {
  try {
    return await serverSettings.request(client);
  } catch {
    await client.identify();
    return null;
  }
}

/**
 * Añade un servidor con el que ya se ha entrado, si no choca con los que hay: uno que pide estar solo no se añade si
 * hay otros que no permite, y no se añade ninguno que no permita alguno de los que ya hay (exclusive.js; si una
 * directiva dice qué servidores se usan, manda ella). Si choca, lo dice y no guarda nada.
 * @param {string} url (normalizada) @param {string} username @param {string} token @param {DavClient} client
 */
async function addChecked(url, username, token, client) {
  const got = await settingsOf(client);
  const candidate = { url, label: hostOf(url), id: (got && got.serverId) || client.serverId || "",
    exclusive: Boolean(got && got.servers.exclusive), allowedIds: got ? got.servers.allowedIds : [] };
  const refusal = exclusive.refusal(common.policies, common.knownServers(), candidate);
  if (refusal) {
    const others = refusal.clashes.map((k) => k.label || k.url).join(", ");
    common.showError(new Error(refusal.by === candidate
      ? t("{0} can only be used alone (or with the servers it allows), and there are others here: {1}. Remove them first.", hostOf(url), others)
      : t("{0} can only be used alone (or with the servers it allows): {1} cannot be added.", refusal.by.label || refusal.by.url, hostOf(url))));
    return undefined;
  }
  // El nombre que le da la organización, si es uno de los suyos (y no tenía ya otro)
  const label = (common.policies.managed(url) || { label: "" }).label;
  const connection = await common.store.add({ url, username, ...(label && !common.store.find(url, username) ? { label } : {}) }, token);
  await serverSettings.remember(url, got, client.serverId);
  // Quién es (su servidor y su cuenta): una carpeta que espera ese servidor ya la encuentra (common.folderLink)
  await common.store.identify(connection.id, { serverId: candidate.id, userUid: (got && got.userUid) || "" });
  serverChanged(connection.id);
  common.log(t("Server added: {0} ({1})", url, username));
  for (const folder of vscode.workspace.workspaceFolders || []) {     // las que lo esperaban, ya con su conexión
    const link = common.folderLink(folder);
    if (link && link.problem && link.serverId === candidate.id) await startup.startFolder(folder);
  }
  return connection;
}

/** Servidores de la organización con los que ya se intentó entrar solo en esta sesión (no se repite cada vez). */
const autoTried = new Set();

/**
 * Los servidores que pone la organización (policy.js `Servers`) y aún no están: se añaden solos si se puede entrar con
 * la cuenta de Windows sin preguntar nada (signin.signInSilently); si no, se quedan en el panel para entrar con un clic.
 * Como al añadirlos a mano, solo si no chocan con los que hay (addChecked).
 */
async function autoAddManaged() {
  if (!common.policies.signIn("windows")) return;
  for (const server of common.policies.servers()) {
    if (autoTried.has(server.url) || common.store.list().some((p) => p.url === server.url)) continue;
    autoTried.add(server.url);
    if (!secureServer(server.url) || !common.policies.serverAllowed(server.url)) continue;
    let method;
    try {
      method = await signin.windowsMethod(server.url);
    } catch (err) {
      common.debug(`${server.url}: cannot ask how to sign in (${err instanceof Error ? err.message : err})`);
      continue;
    }
    if (!method) continue;
    const got = await signin.signInSilently(server.url, method);
    if (!got) {
      common.debug(`${server.url}: no automatic sign-in with the Windows account: it is in the Servers panel, one click away`);
      continue;
    }
    const client = new DavClient(server.url, got.username, got.token);
    try {
      await client.roots();
    } catch (err) {
      common.warn(t("{0}: signed in, but it does not answer: {1}", hostOf(server.url), describeError(err)));
      continue;
    }
    await addChecked(server.url, got.username, got.token, client);
  }
}

/** El servidor de un nodo del panel o, desde la paleta, el que se elija. */
async function connectionArg(/** @type {any} */ node, allowAdd = false) {
  if (node && node.connection) return common.store.get(node.connection.id) || node.connection;
  return pickConnection(allowAdd);
}

async function pickConnection(allowAdd = false) {
  // Los que la organización no permite no se ofrecen; los que pone y aún no están, para iniciar sesión
  const all = common.store.list().filter((p) => !common.serverBlock(p.url));
  const pending = common.policies.servers().filter((m) => !all.some((p) => p.url === m.url));
  if (!all.length && !pending.length) {
    if (allowAdd) return addServerCommand();
    vscode.window.showInformationMessage(t("Add a StorageWeb server first."), t("Add server…"))
      .then((c) => c && vscode.commands.executeCommand("storageweb.addServer"));
    return undefined;
  }
  /** @type {(vscode.QuickPickItem & {id?: string, managed?: import("./policy").ManagedServer})[]} */
  const items = all.map((p) => ({ label: `$(server) ${common.store.title(p)}`, description: p.username, detail: p.url, id: p.id }));
  for (const m of pending) {
    items.push({ label: `$(sign-in) ${m.label || hostOf(m.url)}`, description: t("sign in"), detail: m.url, managed: m });
  }
  if (allowAdd) items.push({ label: `$(add) ${t("Add server…")}` });
  const choice = await vscode.window.showQuickPick(items, { placeHolder: t("StorageWeb server"), ignoreFocusOut: true });
  if (!choice) return undefined;
  if (choice.managed) return addServerCommand({ kind: "managed", server: choice.managed });
  return choice.id ? common.store.get(choice.id) : addServerCommand();
}

/** Las carpetas de esta ventana sincronizadas con ese servidor. @param {import("./connections").Connection} connection */
function foldersOf(connection) {
  return (vscode.workspace.workspaceFolders || []).filter((f) => {
    const link = common.folderLink(f);
    return link && link.connectionId === connection.id;
  });
}

async function setTokenCommand(/** @type {any} */ node) {
  const connection = await connectionArg(node);
  if (!connection) return;
  const credentials = await signin.askCredentials(connection.url,
    t("StorageWeb: token for {0} ({1})", common.store.title(connection), connection.username), connection.username);
  if (credentials) await saveToken(connection, credentials.token);
}

/**
 * Guarda el token nuevo de un servidor (si funciona) y vuelve a arrancar sus carpetas sincronizadas.
 * @param {import("./connections").Connection} connection @param {string} token
 */
async function saveToken(connection, token) {
  if (!(await signin.checkAccess(new DavClient(connection.url, connection.username, token)))) return;
  await common.store.setToken(connection, token);
  serverChanged(connection.id);
  common.clearNotices({ serverUrl: connection.url, username: connection.username });
  for (const folder of foldersOf(connection)) await startup.startFolder(folder);
  vscode.window.showInformationMessage(t("StorageWeb: token saved for {0}.", common.store.title(connection)));
}

/**
 * El token ya no vale (caducó, se revocó…): iniciar sesión otra vez con la misma cuenta, con la de Windows si
 * el servidor lo admite (sin preguntar nada si Windows ya sabe la cuenta) o en el navegador. Si la de Windows
 * no sale, se ofrecen las otras formas.
 * @param {import("./connections").Connection} connection
 */
async function signInAgain(connection) {
  const windows = await signin.windowsMethod(connection.url);
  // Directamente con Windows solo si ya se entró así en este servidor (con esta misma aplicación de Microsoft):
  // si no, se elige, como al añadirlo (un servidor que nunca lo usó no consigue el token sin que se pulse nada)
  const pinned = windows && (common.ctx.globalState.get(common.WINDOWS_PINS) || {})[connection.url] === methodPin(windows);
  let got;
  if (windows && !pinned) {
    got = await signin.chooseCredentials(connection.url, t("StorageWeb: token for {0} ({1})", common.store.title(connection), connection.username),
      connection.username, windows, true, false);
  } else if (!windows && common.policies.signIn("browser")) {
    got = signin.sameAccount(await signin.signInWithBrowser(connection.url), connection.username);
  } else if (!windows) {  // la organización no permite el navegador: las formas que queden
    got = await signin.chooseCredentials(connection.url, t("StorageWeb: token for {0} ({1})", common.store.title(connection), connection.username),
      connection.username, undefined, false, false);
  } else {
    const result = await signin.signInWithWindows(connection.url, windows);
    got = "failed" in result
      ? await signin.chooseCredentials(connection.url, t("StorageWeb: token for {0} ({1})", common.store.title(connection), connection.username),
        connection.username, windows, result.retry, result.retry)
      : signin.sameAccount(result, connection.username);
  }
  if (got) await saveToken(connection, got.token);
}

/**
 * Los botones para arreglar un token que ya no vale: iniciar sesión otra vez o cambiarlo (sin conexión, vincular).
 * @param {{serverUrl: string, username: string}} who @param {vscode.WorkspaceFolder} [folder]
 * @returns {[string[], (choice: string | undefined) => unknown]}
 */
function tokenFixes(who, folder) {
  const again = t("Sign in again"), change = t("Change token…");
  const connection = common.store.find(who.serverUrl, who.username);
  return [[again, change], (choice) => {
    if (!choice) return undefined;
    if (!connection) return vscode.commands.executeCommand("storageweb.link", folder);
    return choice === again ? signInAgain(connection) : setTokenCommand({ connection });
  }];
}

async function editServerCommand(/** @type {any} */ node) {
  const connection = await connectionArg(node);
  if (!connection) return;
  const choice = await vscode.window.showQuickPick([
    { label: `$(edit) ${t("Rename…")}`, action: "label" },
    { label: `$(globe) ${t("Change address…")}`, description: connection.url, action: "url" },
    { label: `$(key) ${t("Change token…")}`, action: "token" },
  ], { placeHolder: common.store.title(connection) });
  if (!choice) return;
  if (choice.action === "token") return setTokenCommand({ connection });
  if (choice.action === "label") {
    const label = await vscode.window.showInputBox({ prompt: t("Name shown in the panel (empty: the address)"),
      value: connection.label || hostOf(connection.url), ignoreFocusOut: true });
    if (label === undefined) return;
    await common.store.update(connection.id, { label: label.trim() === hostOf(connection.url) ? "" : label });
    serverChanged(connection.id);
    return;
  }
  const url = await vscode.window.showInputBox({ prompt: t("Address of StorageWeb"), value: connection.url,
    ignoreFocusOut: true, validateInput: addressProblem });
  const cleanUrl = url && normalizeUrl(url);
  if (!cleanUrl || cleanUrl === connection.url) return;
  if (!(await acceptInsecure(cleanUrl))) return;
  const token = await common.store.token(connection);
  if (token && !(await signin.checkAccess(new DavClient(cleanUrl, connection.username, token)))) return;
  const linked = foldersOf(connection);
  try {
    await common.store.update(connection.id, { url: cleanUrl });
  } catch (err) {
    common.showError(err);
    return;
  }
  // Las carpetas sincronizadas siguen con él: su vínculo nombra la conexión, no la dirección (common.folderLink)
  for (const folder of linked) await startup.startFolder(folder);
  serverChanged(connection.id);
}

/**
 * «Información de la conexión»: lo que se sabe de una conexión, en una lista (al elegir una línea, su valor se
 * copia): su nombre, dirección y usuario, sus identificadores (el de la conexión en este equipo, el del servidor y el
 * de la cuenta: los que guardan las carpetas, common.folderLink), si hay token en este equipo (nunca su valor), si entra
 * con la cuenta de Windows, las carpetas de esta ventana que la usan y lo que dice su servidor.
 */
async function connectionInfoCommand(/** @type {any} */ node) {
  const connection = await connectionArg(node);
  if (!connection) return;
  const unknown = t("not known yet (when the server answers)");
  const token = await common.store.token(connection);
  const pinned = Boolean((common.ctx.globalState.get(common.WINDOWS_PINS) || {})[connection.url]);
  const folders = foldersOf(connection).map((f) => f.name);
  const said = common.serverSettings.get(connection.url);
  /** @type {{label: string, description: string, copy?: string}[]} */
  const rows = [
    { label: t("Name"), description: common.store.title(connection), copy: common.store.title(connection) },
    { label: t("Address"), description: connection.url, copy: connection.url },
    { label: t("User"), description: connection.username, copy: connection.username },
    { label: t("Connection id (this computer)"), description: connection.id, copy: connection.id },
    { label: t("Server id"), description: connection.serverId || unknown, copy: connection.serverId || undefined },
    { label: t("Account id"), description: connection.userUid || unknown, copy: connection.userUid || undefined },
    { label: t("Token"), description: token ? t("kept on this computer (secret storage)") : t("none on this computer") },
    { label: t("Windows account"), description: pinned ? t("signs in with it") : t("no") },
    { label: t("Folders in this window"), description: folders.length ? folders.join(", ") : t("none"),
      copy: folders.length ? folders.join(", ") : undefined },
  ];
  if (said) {
    rows.push({ label: t("What the server sets"), description: t("{0} proposed · {1} required{2}",
      Object.keys(said.layer.proposed).length, Object.keys(said.layer.required).length,
      said.servers.exclusive ? ` · ${t("only this server")}` : "") });
  }
  const picked = await vscode.window.showQuickPick(rows.map((r) => ({ ...r, detail: undefined })), {
    title: t("StorageWeb: connection «{0}»", common.store.title(connection)),
    placeHolder: t("Choose a line to copy its value"), matchOnDescription: true });
  if (picked && picked.copy) {
    await vscode.env.clipboard.writeText(picked.copy);
    vscode.window.showInformationMessage(t("Copied: {0}", picked.label));
  }
}

async function removeServerCommand(/** @type {any} */ node) {
  const connection = await connectionArg(node);
  if (!connection) return;
  const linked = foldersOf(connection);
  const remove = t("Remove");
  const answer = await vscode.window.showWarningMessage(
    t("Remove «{0}» from the list? Its token is deleted from this computer; nothing is deleted on the server.",
      common.store.title(connection)),
    { modal: true, detail: linked.length
      ? t("These folders stop synchronizing: {0}", linked.map((f) => f.name).join(", ")) : undefined }, remove);
  if (answer !== remove) return;
  await common.store.remove(connection.id);
  serverChanged(connection.id);
  for (const folder of linked) await startup.startFolder(folder);
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.addChecked = addChecked;
exports.autoAddManaged = autoAddManaged;
exports.addServerCommand = addServerCommand;
exports.allowedOrSay = allowedOrSay;
exports.connectFromLink = connectFromLink;
exports.editServerCommand = editServerCommand;
exports.connectionInfoCommand = connectionInfoCommand;
exports.pickConnection = pickConnection;
exports.removeServerCommand = removeServerCommand;
exports.serverChanged = serverChanged;
exports.setTokenCommand = setTokenCommand;
exports.syncFromLink = syncFromLink;
exports.tokenFixes = tokenFixes;
