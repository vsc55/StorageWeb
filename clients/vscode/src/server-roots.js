// @ts-check
"use strict";
// Las carpetas de cada servidor (la personal y las compartidas) con su clave y su dirección. Una carpeta sincronizada
// guarda la clave (`storageweb.rootKey`: `home` o el uid, que no cambia) y con ella va todo lo que se pide al servidor;
// la dirección, que el administrador puede cambiar, solo se enseña, siempre la de ahora: se pide al arrancar cada
// carpeta y al volver a leer lo que fija cada servidor (server-settings.js), y se recuerda para cuando no contesta.
const vscode = require("vscode");
const { accountKey } = require("./connections");
const t = vscode.l10n.t;
const common = require("./common");

/** globalState: `dirección del servidor|usuario` → {clave → dirección de la carpeta} (lo último recibido). */
const KEY = "storageweb.serverRoots";
/** Lo que se guarda de una carpeta del servidor: cuál es y la ruta de dentro. @typedef {{rootKey: string, remotePath: string}} Target */
/** @typedef {{serverUrl: string, username: string}} Account */

/** @param {Account} account @returns {Record<string, string>} */
function known(account) {
  return (common.ctx.globalState.get(KEY) || {})[accountKey(account.serverUrl, account.username)] || {};
}

/**
 * Pide al servidor las carpetas de una cuenta y recuerda sus direcciones.
 * @param {Account} account @param {import("./dav").DavClient} client @returns {Promise<import("./dav").RemoteEntry[]>}
 */
async function refresh(account, client) {
  const roots = await client.roots();
  const before = known(account);
  const now = Object.fromEntries(roots.filter((r) => r.rootKey).map((r) => [r.rootKey, r.path]));
  if (JSON.stringify(before) === JSON.stringify(now)) return roots;
  for (const [key, address] of Object.entries(now)) {
    if (before[key] && before[key] !== address) {
      common.log(t("The shared folder «{0}» is now «{1}» on the server: its folders keep synchronizing.", before[key], address));
    }
  }
  await common.ctx.globalState.update(KEY, { ...(common.ctx.globalState.get(KEY) || {}),
    [accountKey(account.serverUrl, account.username)]: now });
  if (common.syncTree) common.syncTree.refresh();
  return roots;
}

/** La dirección de ahora de la carpeta de un vínculo ("" si no se sabe). @param {Account & {rootKey: string}} link */
function addressOf(link) {
  return link.rootKey === "home" ? "home" : known(link)[link.rootKey] || "";
}

/** Una carpeta del servidor para leerla: «compartido/Codigo» (nunca su uid). @param {Account & Target} link */
function textOf(link) {
  return [addressOf(link) || t("(shared folder)"), link.remotePath].filter(Boolean).join("/");
}

/**
 * Lo que se guarda de una ruta del panel o elegida (`compartido/Codigo`, con la dirección delante).
 * @param {import("./dav").RemoteEntry[]} roots  las de {@link refresh} @param {string} path @returns {Target}
 */
function targetOf(roots, path) {
  const [address, ...inside] = path.split("/").filter(Boolean);
  const root = roots.find((r) => r.path === address);
  if (!root || !root.rootKey) {
    throw new Error(t("the server does not say which folder «{0}» is: it needs a more recent StorageWeb", address || ""));
  }
  return { rootKey: root.rootKey, remotePath: inside.join("/") };
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.addressOf = addressOf;
exports.refresh = refresh;
exports.targetOf = targetOf;
exports.textOf = textOf;
