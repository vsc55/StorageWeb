// @ts-check
"use strict";
/**
 * Los paneles de la barra lateral de StorageWeb:
 *
 * - **Servidores**: cada servidor con sus carpetas (la personal y las compartidas) para navegar; las
 *   acciones (subir, bajar, renombrar, sincronizar con una carpeta local…) están en el menú contextual,
 *   que elige por `contextValue` (server, root, folder, file).
 * - **Sincronización**: las carpetas de esta ventana sincronizadas, con su estado.
 */

const vscode = require("vscode");

const { describeError, isRejected, needsToken } = require("./messages");
const { remoteUri } = require("./provider");
const { hostOf } = require("./connections");

const t = vscode.l10n.t;
const progress = require("./progress");

/**
 * Las directivas de la organización que mira el panel (common.policies; aquí sin common, que pide VS Code entero).
 * @typedef {{servers: () => import("./policy").ManagedServer[], managed: (url: string) => unknown,
 *            blockText: (url: string) => string}} PanelPolicies `blockText`: por qué no se usa un servidor (vacío: se usa)
 */

/**
 * @typedef {import("./connections").Connection} Connection
 * @typedef {{kind: "server", connection: Connection}} ServerNode
 * @typedef {{kind: "entry", connection: Connection, path: string, name: string, label: string, isDir: boolean,
 *            size: number, mtime: number}} EntryNode
 * @typedef {{kind: "message", id: string, text: string, icon: string, command?: vscode.Command}} MessageNode
 * @typedef {{kind: "managed", server: import("./policy").ManagedServer}} ManagedNode un servidor que pone la
 *   organización y aún no está añadido: al pulsarlo, se inicia sesión
 * @typedef {ServerNode | EntryNode | MessageNode | ManagedNode} Node
 */

/** @param {number} bytes */
function formatSize(bytes) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes, i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${i ? value.toFixed(value < 10 ? 1 : 0) : value} ${units[i]}`;
}

class ServersTree {
  /**
   * @param {import("./connections").ConnectionStore} store
   * @param {import("./remote-fs").RemoteFs} remote
   * @param {() => PanelPolicies} [policies] las directivas de la organización (de serie, ninguna)
   */
  constructor(store, remote, policies) {
    this.store = store;
    this.remote = remote;
    this.policies = policies || (() => ({ servers: () => [], managed: () => undefined, blockText: () => "" }));
    /** @type {vscode.EventEmitter<Node | undefined>} */
    this.emitter = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.emitter.event;
    /** @type {Map<string, Node>} las carpetas mostradas, para refrescar solo la que cambió */
    this.nodes = new Map();
  }

  /** Todo (sin caché) o solo un nodo. @param {Node} [node] */
  refresh(node) {
    if (!node) {
      this.remote.forget();
      this.nodes.clear();
    }
    this.emitter.fire(node);
  }

  /**
   * Cambiaron estos archivos o carpetas (desde esta ventana): se refresca cada carpeta afectada que se esté
   * mostrando, una vez: la carpeta que cambió o, si se creó o se borró algo, la que lo contiene.
   * @param {readonly vscode.FileChangeEvent[]} events
   */
  changed(events) {
    const nodes = new Set();
    for (const { type, uri } of events) {
      const parts = uri.path.split("/").filter(Boolean);
      const key = (/** @type {string[]} */ p) => (p.length ? `${uri.authority}:${p.join("/")}` : `server:${uri.authority}`);
      const node = (type === vscode.FileChangeType.Changed && this.nodes.get(key(parts)))
        || this.nodes.get(key(parts.slice(0, -1)));
      if (node) nodes.add(node);
    }
    for (const node of nodes) this.emitter.fire(node);
  }

  /** @param {Node} node @returns {vscode.TreeItem} */
  getTreeItem(node) {
    if (node.kind === "server") {
      const policies = this.policies();
      const blockText = policies.blockText(node.connection.url);
      const allowed = !blockText;
      const item = new vscode.TreeItem(this.store.title(node.connection), allowed ? vscode.TreeItemCollapsibleState.Collapsed
        : vscode.TreeItemCollapsibleState.None);
      item.id = `server:${node.connection.id}`;
      item.description = node.connection.label ? `${node.connection.username} · ${hostOf(node.connection.url)}`
        : node.connection.username;
      item.tooltip = `${node.connection.url}\n${t("User: {0}", node.connection.username)}`;
      if (policies.managed(node.connection.url)) item.tooltip += `\n${t("Added by your organization")}`;
      item.iconPath = new vscode.ThemeIcon("server");
      if (!allowed) {
        item.description = `${t("blocked")} · ${item.description}`;
        item.tooltip += `\n${blockText}`;
        item.iconPath = new vscode.ThemeIcon("circle-slash");
      }
      item.contextValue = "server";
      return item;
    }
    if (node.kind === "managed") {
      const item = new vscode.TreeItem(node.server.label || hostOf(node.server.url), vscode.TreeItemCollapsibleState.None);
      item.id = `managed:${node.server.url}`;
      item.description = t("sign in");
      item.tooltip = `${node.server.url}\n${t("Added by your organization")}`;
      item.iconPath = new vscode.ThemeIcon("sign-in");
      item.contextValue = "managed";
      item.command = { command: "storageweb.addServer", title: t("Sign in"), arguments: [node] };
      return item;
    }
    if (node.kind === "message") {
      const item = new vscode.TreeItem(node.text, vscode.TreeItemCollapsibleState.None);
      item.id = node.id;
      item.iconPath = new vscode.ThemeIcon(node.icon);
      item.command = node.command;
      item.tooltip = node.text;
      item.contextValue = "message";
      return item;
    }
    const top = !node.path.includes("/");
    const uri = remoteUri(node.connection.id, node.path);
    const item = new vscode.TreeItem(top ? node.label || node.name : node.name,
      node.isDir ? vscode.TreeItemCollapsibleState.Collapsed : vscode.TreeItemCollapsibleState.None);
    item.id = `${node.connection.id}:${node.path}`;
    item.resourceUri = uri;
    const when = node.mtime ? new Date(node.mtime).toLocaleString() : "";
    if (top) {
      item.iconPath = new vscode.ThemeIcon(node.name === "home" ? "home" : "folder-library");
      item.description = node.name === "home" ? t("your personal folder") : t("shared");
      item.tooltip = `${node.label || node.name}\n${node.path}`;
      item.contextValue = "root";
    } else if (node.isDir) {
      item.iconPath = vscode.ThemeIcon.Folder;
      item.tooltip = node.path;
      item.contextValue = "folder";
    } else {
      item.iconPath = vscode.ThemeIcon.File;
      item.description = formatSize(node.size);
      item.tooltip = `${node.path}\n${formatSize(node.size)}${when ? ` · ${when}` : ""}`;
      item.contextValue = "file";
      item.command = { command: "vscode.open", title: t("Open"), arguments: [uri] };
    }
    return item;
  }

  /** @param {Node} [node] @returns {Promise<Node[]>} */
  async getChildren(node) {
    if (!node) {
      const connections = this.store.list();
      /** @type {Node[]} */
      const nodes = connections.map((connection) => ({ kind: "server", connection }));
      // Los que pone la organización y aún no se añadieron, para iniciar sesión
      for (const server of this.policies().servers()) {
        if (!connections.some((p) => p.url === server.url)) nodes.push({ kind: "managed", server });
      }
      return nodes;
    }
    if (node.kind === "message" || node.kind === "managed") return [];
    const connection = node.connection;
    const path = node.kind === "server" ? "" : node.path;
    this.nodes.set(node.kind === "server" ? `server:${connection.id}` : `${connection.id}:${path}`, node);
    if (!(await this.store.token(connection))) {
      return [{ kind: "message", id: `${connection.id}:!token`, icon: "key",
        text: t("No token on this computer: set it"),
        command: { command: "storageweb.setToken", title: t("Set token…"), arguments: [{ kind: "server", connection }] } }];
    }
    let entries;
    try {
      entries = await this.remote.list(connection.id, path);
    } catch (err) {
      // Lo que se arregla con otro token lleva a ponerlo; lo demás (cuenta desactivada, IP bloqueada,
      // mantenimiento, sin red, sin acceso…), a reintentar
      const fix = needsToken(err);
      return [{ kind: "message", id: `${connection.id}:${path}:!error`, icon: fix ? "key" : "warning",
        text: describeError(err),
        command: fix
          ? { command: "storageweb.setToken", title: t("Set token…"), arguments: [{ kind: "server", connection }] }
          : { command: "storageweb.refreshNode", title: t("Retry"), arguments: [node] } }];
    }
    if (!entries.length && path) {
      return [{ kind: "message", id: `${connection.id}:${path}:!empty`, icon: "blank", text: t("(empty)") }];
    }
    return entries
      .sort((a, b) => (a.isDir === b.isDir ? a.name.localeCompare(b.name) : a.isDir ? -1 : 1))
      .map((e) => ({ kind: "entry", connection, path: e.path, name: e.name, label: e.label, isDir: e.isDir,
        size: e.size, mtime: e.mtime }));
  }
}

/**
 * @typedef {{folder: vscode.WorkspaceFolder, serverUrl: string, username: string, remoteText: string,
 *            state: "busy" | "error" | "ok" | "waiting" | "notoken" | "paused" | "blocked" | "noconnection" | "nofolder", error?: string, lastSync?: Date,
 *            progress?: import("./progress").Progress | null}} SyncInfo
 * @typedef {{kind: "sync", info: SyncInfo}} SyncNode
 */

class SyncTree {
  /** @param {() => SyncInfo[]} items */
  constructor(items) {
    this.items = items;
    /** @type {vscode.EventEmitter<SyncNode | undefined>} */
    this.emitter = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.emitter.event;
  }

  refresh() {
    this.emitter.fire(undefined);
  }

  /** @param {SyncNode} node */
  getTreeItem(node) {
    const { info } = node;
    const item = new vscode.TreeItem(info.folder.name, vscode.TreeItemCollapsibleState.None);
    item.id = `sync:${info.folder.uri}`;
    item.description = `${hostOf(info.serverUrl)} · ${info.remoteText}`;
    const state = {
      busy: t("synchronizing…"),
      error: t("error: {0}", info.error || ""),
      ok: info.lastSync ? t("synchronized at {0}", info.lastSync.toLocaleTimeString()) : t("not synchronized yet"),
      waiting: t("not synchronized yet"),
      notoken: t("there is no token on this computer"),
      paused: t("paused"),
      blocked: info.error || t("your organization does not allow this server"),
      noconnection: t("no connection on this computer: click to choose one"),
      nofolder: t("no folder of the server: click to choose one"),
    }[info.state];
    // Sincronizando: lo que hace y cuántos lleva de cuántos en la línea; en la ventana flotante, también el archivo,
    // desde hace cuánto y cuánto queda (progress.js)
    const shown = info.state === "busy" && info.progress ? progress.describeProgress(info.progress, Date.now(), t) : null;
    const now = shown ? shown.details.join("\n") : state;
    item.tooltip = `${info.folder.uri.fsPath}\n⇄ ${info.serverUrl}/f/${info.remoteText}\n${t("User: {0}", info.username)}\n${now}`;
    item.iconPath = {
      busy: new vscode.ThemeIcon("sync~spin"),
      error: new vscode.ThemeIcon("warning", new vscode.ThemeColor("problemsWarningIcon.foreground")),
      ok: new vscode.ThemeIcon("pass", new vscode.ThemeColor("testing.iconPassed")),
      waiting: new vscode.ThemeIcon("clock"),
      notoken: new vscode.ThemeIcon("key"),
      paused: new vscode.ThemeIcon("debug-pause"),
      blocked: new vscode.ThemeIcon("circle-slash", new vscode.ThemeColor("problemsWarningIcon.foreground")),
      noconnection: new vscode.ThemeIcon("debug-disconnect", new vscode.ThemeColor("problemsWarningIcon.foreground")),
      nofolder: new vscode.ThemeIcon("debug-disconnect", new vscode.ThemeColor("problemsWarningIcon.foreground")),
    }[info.state];
    if (info.state === "noconnection") {        // su vínculo no lleva a una conexión de este equipo: al pulsar, se elige
      item.description = `${t("no connection")} · ${info.remoteText}`;
      item.command = { command: "storageweb.changeConnection", title: t("Change the connection…"), arguments: [node] };
    }
    if (info.state === "nofolder") {            // con servidor y sin su carpeta: al pulsar, se elige
      item.description = `${hostOf(info.serverUrl)} · ${t("no folder chosen")}`;
      item.command = { command: "storageweb.changeFolder", title: t("Change the server folder…"), arguments: [node] };
    }
    if (info.state === "paused") item.description = `${t("paused")} · ${item.description}`;
    if (info.state === "blocked") item.description = `${t("blocked")} · ${item.description}`;
    if (shown) item.description = `${shown.line} · ${item.description}`;
    item.contextValue = info.state === "notoken" ? "sync-notoken" : info.state === "paused" ? "sync-paused"
      : info.state === "blocked" ? "sync-blocked" : info.state === "noconnection" ? "sync-noconnection"
        : info.state === "nofolder" ? "sync-nofolder" : "sync";
    return item;
  }

  /** @param {SyncNode} [node] @returns {SyncNode[]} */
  getChildren(node) {
    return node ? [] : this.items().map((info) => ({ kind: "sync", info }));
  }
}

module.exports = { ServersTree, SyncTree, describeError, formatSize, isRejected };
