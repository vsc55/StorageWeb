// @ts-check
"use strict";
/**
 * Los servidores de StorageWeb que conoce la extensión (varios, cada uno con su usuario).
 *
 * La lista va en el almacén global de la extensión (`globalState`, en este equipo): cada conexión con su `id` (de
 * este equipo, no cambia aunque cambie la dirección), su dirección, su usuario y, en cuanto el servidor contesta, el
 * identificador del servidor (`serverId`) y el de la cuenta (`userUid`). Las carpetas sincronizadas guardan el `id`
 * de su conexión y el del servidor (common.folderLink). El token de cada una, en el almacén de secretos (el del sistema
 * operativo), con la clave de su `id`. Sin VS Code: recibe un `memento` ({get, update}) y unos `secrets` ({get,
 * store, delete}).
 */

const crypto = require("crypto");

const KEY = "storageweb.connections";

/** @typedef {{id: string, url: string, username: string, label: string, serverId: string, userUid: string}} Connection */

/** "https://files.empresa.es/" → "https://files.empresa.es" (null si no es una dirección http/https). */
function normalizeUrl(value) {
  let url;
  try {
    url = new URL(String(value || "").trim());
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  if (url.username || url.password || url.search || url.hash) return null;
  return `${url.protocol}//${url.host}${url.pathname.replace(/\/+$/, "")}`;
}

/** La clave del token de una conexión en el almacén de secretos. @param {string} id */
function secretKey(id) {
  return `storageweb.token:${id}`;
}

/** @param {string} url */
function hostOf(url) {
  try {
    const u = new URL(url);
    return u.host + u.pathname.replace(/\/+$/, "");
  } catch {
    return url;
  }
}

class ConnectionStore {
  /**
   * @param {{get: (key: string) => any, update: (key: string, value: any) => Thenable<void> | Promise<void>}} memento
   * @param {{get: (key: string) => Thenable<string | undefined> | Promise<string | undefined>,
   *          store: (key: string, value: string) => Thenable<void> | Promise<void>,
   *          delete: (key: string) => Thenable<void> | Promise<void>}} secrets
   */
  constructor(memento, secrets) {
    this.memento = memento;
    this.secrets = secrets;
  }

  /** @returns {Connection[]} por nombre */
  list() {
    const raw = this.memento.get(KEY);
    const all = Array.isArray(raw) ? raw.filter((p) => p && p.id && p.url && p.username) : [];
    return all.map((p) => ({ id: String(p.id), url: String(p.url), username: String(p.username),
      label: String(p.label || ""), serverId: String(p.serverId || ""), userUid: String(p.userUid || "") }))
      .sort((a, b) => this.title(a).localeCompare(this.title(b)));
  }

  /** @param {string} id */
  get(id) {
    return this.list().find((p) => p.id === id);
  }

  /** @param {string} url @param {string} username */
  find(url, username) {
    const clean = normalizeUrl(url);
    return this.list().find((p) => p.url === clean && p.username.toLowerCase() === username.toLowerCase());
  }

  /** Las conexiones de un servidor (por su identificador). @param {string} serverId @returns {Connection[]} */
  ofServer(serverId) {
    return serverId ? this.list().filter((p) => p.serverId === serverId) : [];
  }

  /**
   * Apunta lo que dijo el servidor de una conexión: su identificador y el de la cuenta. `true` si cambió algo.
   * @param {string} id @param {{serverId?: string, userUid?: string}} ids
   */
  async identify(id, ids) {
    const all = this.list();
    const connection = all.find((p) => p.id === id);
    if (!connection) return false;
    const serverId = String(ids.serverId || connection.serverId);
    const userUid = String(ids.userUid || connection.userUid);
    if (serverId === connection.serverId && userUid === connection.userUid) return false;
    connection.serverId = serverId;
    connection.userUid = userUid;
    await this.memento.update(KEY, all);
    return true;
  }

  /** El nombre que se muestra: el puesto a mano o la dirección sin «https://». @param {Connection} p */
  title(p) {
    return p.label || hostOf(p.url);
  }

  /**
   * Añade un servidor (o actualiza el que tenga la misma dirección y usuario). `token`, si se da, se guarda.
   * @param {{url: string, username: string, label?: string}} data @param {string} [token]
   * @returns {Promise<Connection>}
   */
  async add(data, token) {
    const url = normalizeUrl(data.url);
    const username = String(data.username || "").trim();
    if (!url) throw new Error(`Invalid address: ${data.url}`);
    if (!username) throw new Error("Missing user name");
    const all = this.list();
    let connection = all.find((p) => p.url === url && p.username.toLowerCase() === username.toLowerCase());
    if (connection) {
      if (data.label !== undefined) connection.label = data.label.trim();
    } else {
      connection = { id: crypto.randomBytes(6).toString("hex"), url, username, label: (data.label || "").trim(),
        serverId: "", userUid: "" };
      all.push(connection);
    }
    await this.memento.update(KEY, all);
    if (token) await this.setToken(connection, token);
    return connection;
  }

  /**
   * Cambia el nombre o la dirección (el usuario no: otra cuenta es otra conexión). El token va con la conexión (su
   * `id`), no con la dirección: sigue valiendo. @param {string} id @param {{label?: string, url?: string}} changes
   * @returns {Promise<Connection>} la conexión actualizada
   */
  async update(id, changes) {
    const all = this.list();
    const connection = all.find((p) => p.id === id);
    if (!connection) throw new Error(`Unknown server: ${id}`);
    if (changes.label !== undefined) connection.label = changes.label.trim();
    if (changes.url !== undefined) {
      const url = normalizeUrl(changes.url);
      if (!url) throw new Error(`Invalid address: ${changes.url}`);
      if (url !== connection.url) {
        if (all.some((p) => p.id !== id && p.url === url && p.username.toLowerCase() === connection.username.toLowerCase())) {
          throw new Error("There is already a server with that address and user");
        }
        connection.url = url;
      }
    }
    await this.memento.update(KEY, all);
    return connection;
  }

  /** Lo quita de la lista y borra su token de este equipo. @param {string} id */
  async remove(id) {
    const all = this.list();
    const connection = all.find((p) => p.id === id);
    if (!connection) return;
    await this.memento.update(KEY, all.filter((p) => p.id !== id));
    await this.forgetToken(connection);
  }

  /** El token de una conexión. @param {Connection} connection @returns {Promise<string | undefined>} */
  async token(connection) {
    return (await this.secrets.get(secretKey(connection.id))) || undefined;
  }

  /** @param {Connection} connection @param {string} token */
  async setToken(connection, token) {
    await this.secrets.store(secretKey(connection.id), token.trim());
  }

  /** @param {Connection} connection */
  async forgetToken(connection) {
    await this.secrets.delete(secretKey(connection.id));
  }
}

/** Una cuenta de un servidor, como clave. @param {string} url @param {string} username */
function accountKey(url, username) {
  return `${normalizeUrl(url) || url}|${String(username || "").toLowerCase()}`;
}

/** Si es la clave de una carpeta del servidor: `home` o un uid (nunca una dirección, que puede cambiar). @param {string} value */
function isRootKey(value) {
  return value === "home" || /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(value);
}

module.exports = { ConnectionStore, accountKey, isRootKey, normalizeUrl, secretKey, hostOf };
