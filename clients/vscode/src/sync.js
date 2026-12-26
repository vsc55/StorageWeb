// @ts-check
"use strict";
/**
 * Motor de sincronización en dos sentidos entre una carpeta local y una carpeta de StorageWeb.
 *
 * Compara tres cosas para cada archivo: lo que hay en local, lo que hay en el servidor y lo que había
 * la última vez que se sincronizó (el «estado»). Así sabe quién cambió qué:
 *
 * | local          | servidor        | acción                                         |
 * |----------------|-----------------|------------------------------------------------|
 * | cambió         | igual           | subir (solo si el servidor sigue igual: If-Match) |
 * | igual          | cambió          | bajar                                          |
 * | cambió         | cambió          | conflicto: se guardan las dos versiones        |
 * | se borró       | igual           | borrar en el servidor                          |
 * | igual          | se borró        | borrar en local (a la papelera)                |
 * | nuevo          | nuevo           | comparar: si son iguales, nada; si no, conflicto |
 *
 * En un conflicto una versión se queda el nombre y la otra se guarda como «nombre (conflicto AAAA-MM-DD HHMM).ext»:
 * nunca se pierde nada. Cuál se queda el nombre lo dice `conflictWinner`: la del servidor (`server`), la de este
 * equipo (`local`) o la más reciente por fecha (`newest`). La copia se sube también, salvo con `uploadConflictCopies` a
 * false: entonces se queda solo en este equipo (`localOnly` en el estado: ni se sube ni se borra).
 *
 * Lo que está en los dos sitios sin estado (la primera sincronización, o se perdió el estado) se compara antes de
 * tocar nada; si van a salir más conflictos de `confirmConflictsOver`, se pregunta (`confirmConflicts`) qué versión manda.
 *
 * No depende de VS Code: recibe un adaptador del disco local y el cliente WebDAV, para poder probarlo.
 */

const crypto = require("crypto");

const { DavError } = require("./dav");

/**
 * La carpeta local contiene dónde guarda el servidor la carpeta remota (p. ej. un StorageWeb de pruebas
 * que guarda sus archivos dentro del proyecto que se sincroniza): cada subida aparecería otra vez en
 * local, dentro de sí misma, sin fin. `localDir`: dónde aparece en local ("" = es la misma carpeta).
 */
class SyncLoopError extends Error {
  /** @param {string} localDir */
  constructor(localDir) {
    super(localDir ? `The local folder contains the server's copy of the remote folder: ${localDir}`
      : "The local folder is the server's copy of the remote folder");
    this.localDir = localDir;
  }
}

/**
 * La carpeta vinculada del servidor ya no está: se borró o esta persona ya no tiene acceso (el servidor no
 * distingue los dos casos a propósito). Se lanza antes de planificar nada: no se borra nada en local por eso.
 */
class RemoteFolderMissing extends Error {
  /** @param {string} remoteFolder */
  constructor(remoteFolder) {
    super(`The server folder no longer exists or you no longer have access to it: ${remoteFolder}`);
    this.remoteFolder = remoteFolder;
  }
}

/** 403 por permisos al escribir en el servidor: el resto de escrituras de la pasada fallaría igual. */
const DENIED = new Set(["read_only", "token_read_only", "no_permission"]);

/**
 * Errores tras los que no tiene sentido seguir con la pasada: sin red (o descarga cortada), credenciales o cuenta
 * rechazadas (401), IP bloqueada y servidor en mantenimiento o caído (502/503/504).
 * @param {unknown} err
 */
function isFatal(err) {
  if (!(err instanceof DavError)) return false;
  return err.status === 0 || err.status === 401 || (err.status === 403 && err.reason === "ip_banned")
    || err.status === 502 || err.status === 503 || err.status === 504;
}

/** ¿Una escritura rechazada por permisos? Da el código (read_only, token_read_only, no_permission) o "". @param {unknown} err */
function deniedReason(err) {
  return err instanceof DavError && err.status === 403 && !err.hidden && DENIED.has(err.reason) ? err.reason : "";
}

/** ¿Más grande de lo que admite el servidor? @param {unknown} err */
function isTooLarge(err) {
  return err instanceof DavError && err.status === 413;
}

const PROBE_PREFIX = ".storageweb-probe-";
const HIDDEN_RETRY_MS = 24 * 3600 * 1000;
const SAVE_EVERY = 200;          // acciones entre guardados del estado (una pasada larga no empieza de cero)
const SAVE_EVERY_MS = 15000;

/** @typedef {{size: number, mtime: number}} LocalEntry */
/**
 * `hiddenAt`: cuándo dijo el servidor que la ruta está oculta para todos (storage.hidden_patterns): el archivo se queda
 * solo aquí, sin subirlo ni borrarlo, y se vuelve a probar pasado HIDDEN_RETRY_MS (por si dejó de estarlo).
 * `localOnly`: una copia de conflicto que se queda solo en este equipo (`uploadConflictCopies` a false).
 * @typedef {{size: number, mtime: number, etag: string, hiddenAt?: number, localOnly?: boolean}} StateEntry
 */
/**
 * @typedef {object} LocalFs
 * @property {(found?: (n: number) => void) => Promise<Map<string, LocalEntry>>} scan  `found`: cuántos lleva (el avance)
 * @property {(path: string) => Promise<LocalEntry | null>} stat
 * @property {(path: string) => Promise<Buffer>} read
 * @property {(path: string, data: Buffer) => Promise<LocalEntry>} write
 * @property {(path: string) => Promise<void>} remove
 * @property {(path: string, to: string) => Promise<void>} rename
 */
/** @typedef {{type: string, path: string}} Action */

/**
 * Qué hacer con cada archivo. Funciones puras: la misma entrada da siempre el mismo plan.
 * @param {Map<string, LocalEntry>} local @param {Map<string, {etag: string}>} remote
 * @param {Map<string, StateEntry>} state @returns {Action[]}
 */
function plan(local, remote, state) {
  const paths = new Set([...local.keys(), ...remote.keys(), ...state.keys()]);
  /** @type {Action[]} */
  const actions = [];
  for (const path of [...paths].sort()) {
    const l = local.get(path), r = remote.get(path), s = state.get(path);
    if (s && s.hiddenAt) continue;  // oculto en el servidor: se queda solo aquí
    if (s && s.localOnly) {        // copia de conflicto solo de este equipo: si se borra, se olvida
      if (!l) actions.push({ type: "forget", path });
      continue;
    }
    const localChanged = !!l && (!s || l.size !== s.size || l.mtime !== s.mtime);
    const remoteChanged = !!r && (!s || r.etag !== s.etag);
    let type = "";
    if (l && r) {
      if (!s) type = "compare";
      else if (localChanged && remoteChanged) type = "conflict";
      else if (localChanged) type = "upload";
      else if (remoteChanged) type = "download";
    } else if (l) {
      type = s && !localChanged ? "deleteLocal" : "upload";      // borrado en el servidor / nuevo o cambiado aquí
    } else if (r) {
      type = s && !remoteChanged ? "deleteRemote" : "download";  // borrado aquí / nuevo o cambiado allí
    } else if (s) {
      type = "forget";                                            // borrado en los dos sitios
    }
    if (type) actions.push({ type, path });
  }
  return actions;
}

/**
 * «informe.docx» → «informe (conflicto 2026-11-14 1830).docx»
 * @param {string} path @param {string} [label] @param {Date} [date]
 */
function conflictName(path, label = "conflict", date = new Date()) {
  const pad = (/** @type {number} */ n) => String(n).padStart(2, "0");
  const stamp = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}${pad(date.getMinutes())}`;
  const slash = path.lastIndexOf("/");
  const dir = path.slice(0, slash + 1), name = path.slice(slash + 1);
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name, ext = dot > 0 ? name.slice(dot) : "";
  return `${dir}${stem} (${label} ${stamp})${ext}`;
}

/** El plan en una línea: cuántas acciones de cada tipo («3 upload, 1 download»). @param {{type: string}[]} actions */
function planText(actions) {
  /** @type {Record<string, number>} */
  const counts = {};
  for (const a of actions) counts[a.type] = (counts[a.type] || 0) + 1;
  return Object.entries(counts).map(([type, n]) => `${n} ${type}`).join(", ");
}

/** Qué se le hace a un archivo, para el avance: subir, bajar, borrar u otra cosa (un conflicto, una copia).
 * @param {string} type @returns {"upload" | "download" | "delete" | "other"} */
function kindOf(type) {
  if (type === "upload") return "upload";
  if (type === "download" || type === "restore") return "download";
  if (type === "deleteLocal" || type === "deleteRemote") return "delete";
  return "other";
}

class SyncEngine {
  /**
   * @param {object} opts
   * @param {LocalFs} opts.local
   * @param {import("./dav").DavClient} opts.remote
   * @param {string} opts.remoteFolder  carpeta en StorageWeb, por su clave ("home/proyecto", "<uid>/Codigo")
   * @param {{load: () => Promise<Map<string, StateEntry>>, save: (s: Map<string, StateEntry>) => Promise<void>}} opts.store
   * @param {(rel: string, isDir?: boolean) => boolean} [opts.skip]
   * @param {(msg: string) => void} [opts.log]
   * @param {string} [opts.conflictLabel]  palabra para las copias en conflicto («conflicto»)
   * @param {"server" | "local" | "newest"} [opts.conflictWinner]  qué versión se queda el nombre en un conflicto
   * @param {boolean} [opts.uploadConflictCopies]  subir las copias de conflicto (false: solo en este equipo)
   * @param {(p: {phase: "local" | "remote" | "compare" | "apply", done: number, total: number, path?: string,
   *              kind?: "upload" | "download" | "delete" | "other"}) => void} [opts.progress]
   *   el avance de la pasada (progress.js lo pone en palabras): leyendo esta carpeta o el servidor (`done`: cuántos
   *   van, sin total), comparando o aplicando (`done` de `total`, con el archivo de ahora y qué se le hace)
   * @param {(msg: string) => void} [opts.debug]  cómo va la pasada, para buscar un problema (el nivel debug del
   *   registro): lo que tardó cada fase y con cuántos, el plan, el resumen
   */
  constructor(opts) {
    this.local = opts.local;
    this.remote = opts.remote;
    this.remoteFolder = opts.remoteFolder.split("/").filter(Boolean).join("/");
    this.store = opts.store;
    this.skip = opts.skip || (() => false);
    this.log = opts.log || (() => {});
    this.conflictLabel = opts.conflictLabel || "conflict";
    this.conflictWinner = opts.conflictWinner || "server";
    this.uploadConflictCopies = opts.uploadConflictCopies !== false;
    this.report = opts.progress || (() => {});
    this.debug = opts.debug || (() => {});
    /** @type {Set<string>} carpetas remotas que ya existen */
    this.remoteDirs = new Set();
    this.cancelled = false;
    /** @type {Map<string, string>} lo que el servidor no admitió por tamaño (ruta → «tamaño:fecha»): no se reintenta hasta que cambie */
    this.tooLarge = new Map();
  }

  /** Para la pasada en curso en cuanto termine el archivo que está tratando (se guarda lo hecho). */
  cancel() {
    this.cancelled = true;
  }

  /**
   * Comprueba que la carpeta local no contiene la copia del servidor de la carpeta remota: deja un archivo
   * de prueba en el servidor y mira si aparece aquí. Lanza SyncLoopError si aparece.
   * @param {Map<string, LocalEntry>} [scanned]  un recorrido local hecho después de dejar la prueba
   */
  async checkLoop(scanned) {
    const name = PROBE_PREFIX + crypto.randomBytes(8).toString("hex");
    try {
      await this.remote.put(this.rpath(name), Buffer.from("StorageWeb: loop check\n"), { ifNoneMatch: true });
    } catch (err) {
      // Sin permiso para escribir (no se podría subir nada, así que tampoco hay bucle) u oculto en el servidor
      // (storage.hidden_patterns): no se puede comprobar ahora; se devuelve el error para que la pasada lo tenga en cuenta
      if (deniedReason(err) || (err instanceof DavError && err.hidden)) return /** @type {DavError} */ (err);
      throw err;
    }
    let found;
    try {
      const local = scanned || await this.local.scan();
      found = [...local.keys()].find((k) => k === name || k.endsWith(`/${name}`));
    } finally {
      await this.remote.remove(this.rpath(name)).catch(() => undefined);
    }
    if (found !== undefined) throw new SyncLoopError(found.slice(0, -name.length).replace(/\/$/, ""));
    return null;
  }

  /**
   * Comprueba que la carpeta vinculada sigue en el servidor (y es una carpeta): si no, RemoteFolderMissing.
   * Los errores que no son un 404 (sin red, 401…) se lanzan tal cual.
   */
  async checkRemoteFolder() {
    if (!this.remote.stat) return;
    let entry;
    try {
      entry = await this.remote.stat(this.remoteFolder);
    } catch (err) {
      if (err instanceof DavError && err.status === 404) throw new RemoteFolderMissing(this.remoteFolder);
      throw err;
    }
    if (!entry || !entry.isDir) throw new RemoteFolderMissing(this.remoteFolder);
  }

  /**
   * Un 404/409 al escribir o recorrer puede ser que desapareció la carpeta vinculada: entonces RemoteFolderMissing;
   * si no, no hace nada (el que llama lanza el error original). @param {unknown} err
   */
  async rootGone(err) {
    if (!(err instanceof DavError && (err.status === 404 || err.status === 409))) return;
    try {
      await this.checkRemoteFolder();
    } catch (missing) {
      if (missing instanceof RemoteFolderMissing) throw missing;
    }
  }

  /** @param {string} path */
  rpath(path) {
    return `${this.remoteFolder}/${path}`;
  }

  async ensureRemoteDir(path) {
    const dir = path.split("/").slice(0, -1).join("/");
    if (!dir || this.remoteDirs.has(dir)) return;
    // Solo lo de dentro de la carpeta vinculada: si ella desapareció, no se vuelve a crear (sería otra, vacía)
    await this.remote.mkdirs(this.rpath(dir), this.remoteFolder.split("/").length);
    const parts = dir.split("/");
    for (let i = 1; i <= parts.length; i++) this.remoteDirs.add(parts.slice(0, i).join("/"));
  }

  /**
   * Sincronización completa. `confirmDeletes(n, {local, remote})` decide si se borran `n` archivos de golpe
   * (`local`: los borrados en este ordenador, que se borrarían en el servidor; `remote`: los borrados en el servidor,
   * que se borrarían aquí): `true`, se borran; `false`, en vez de borrar se recuperan (se vuelve a bajar o a subir lo
   * que falta); cualquier otra cosa (Cancelar), ni lo uno ni lo otro: esta pasada no los toca y siguen pendientes
   * (`held` en el resumen).
   * `checkLoop`: antes, comprobar que la carpeta local no contiene la copia del servidor (ver SyncLoopError).
   *
   * Si la carpeta del servidor ya no está (o ya no hay acceso), RemoteFolderMissing antes de planificar nada. En el
   * resumen, además: `denied`, el código si el servidor no deja escribir (read_only, token_read_only,
   * no_permission; las demás escrituras de la pasada no se intentan, las descargas sí, y lo local que no se pudo
   * subir se queda), con `notUploaded` cambios sin subir y `restored`, lo borrado aquí que se ha vuelto a bajar
   * (no se puede borrar allí y no se deja como borrado pendiente); `tooLarge`, lo que no admite por tamaño; `loopChecked`,
   * false si se pidió comprobar el bucle y no se pudo (sin permiso de escritura u oculto en el servidor); `fatal`,
   * el error que paró la pasada (sin red, 401, IP bloqueada, mantenimiento), que también está en `errors`.
   * `confirmConflicts(n, paths)`: si van a salir más de `confirmConflictsOver` conflictos (3 de serie), qué versión se queda
   * el nombre en todos («local», «server», «newest»); null (Cancelar), no se toca ninguno: siguen pendientes
   * (`heldConflicts` en el resumen). Lo que está en los dos sitios sin estado se compara antes de preguntar (solo
   * lee): lo que es igual no cuenta.
   * @param {{confirmDeletes?: (count: number, where: {local: string[], remote: string[]}) => Promise<boolean | null>,
   *   confirmDeletesOver?: number, checkLoop?: boolean, confirmConflictsOver?: number,
   *   confirmConflicts?: (count: number, paths: string[]) => Promise<"local" | "server" | "newest" | null>}} [options]
   */
  async run(options = {}) {
    const began = Date.now();
    const state = await this.store.load();
    this.debug(`pass of ${this.remoteFolder}: ${state.size} files known from the last one`);
    await this.checkRemoteFolder();
    const probe = options.checkLoop ? await this.checkLoop() : null;
    this.report({ phase: "local", done: 0, total: 0 });
    let t0 = Date.now();
    const local = await this.local.scan((n) => this.report({ phase: "local", done: n, total: 0 }));
    this.debug(`this folder: ${local.size} files in ${Date.now() - t0} ms`);
    for (const key of [...local.keys()]) if (key.split("/").pop().startsWith(PROBE_PREFIX)) local.delete(key);
    let remote;
    this.report({ phase: "remote", done: 0, total: 0 });
    t0 = Date.now();
    try {
      remote = await this.remote.walk(this.remoteFolder, (rel, isDir) => this.skip(rel, isDir),
        (n) => this.report({ phase: "remote", done: n, total: 0 }));
    } catch (err) {
      await this.rootGone(err);  // desapareció justo ahora
      throw err;
    }
    this.debug(`server: ${remote.size} files in ${Date.now() - t0} ms`);
    this.remoteDirs = new Set();
    for (const path of remote.keys()) {  // las carpetas de los archivos remotos ya existen: no hace falta crearlas
      const parts = path.split("/").slice(0, -1);
      for (let i = 1; i <= parts.length; i++) this.remoteDirs.add(parts.slice(0, i).join("/"));
    }
    const now = Date.now();
    for (const [path, s] of [...state]) if (s.hiddenAt && now - s.hiddenAt > HIDDEN_RETRY_MS) state.delete(path);
    let actions = plan(local, remote, state);
    // Lo que «desapareció» del servidor puede estar oculto para todos: entonces no se borra aquí
    for (const action of actions) {
      if (action.type === "deleteLocal" && this.remote.isHidden && await this.remote.isHidden(this.rpath(action.path))) {
        action.type = "hidden";
      }
    }
    const deletions = actions.filter((a) => a.type === "deleteLocal" || a.type === "deleteRemote");
    const confirmDeletesOver = options.confirmDeletesOver === undefined ? 10 : options.confirmDeletesOver;
    const where = { local: deletions.filter((a) => a.type === "deleteRemote").map((a) => a.path),
                    remote: deletions.filter((a) => a.type === "deleteLocal").map((a) => a.path) };
    const answer = deletions.length > confirmDeletesOver && options.confirmDeletes
      ? await options.confirmDeletes(deletions.length, where) : true;
    let held = 0;
    if (answer === false) {                   // no borrar: recuperar del sitio que todavía los tiene
      actions = actions.map((a) => a.type === "deleteLocal" ? { ...a, type: "upload" }
        : a.type === "deleteRemote" ? { ...a, type: "download" } : a);
    } else if (answer !== true) {             // Cancelar: ni borrar ni recuperar; siguen pendientes
      actions = actions.filter((a) => a.type !== "deleteLocal" && a.type !== "deleteRemote");
      held = deletions.length;
    }
    // `noSpace`: el servidor no tiene cuota (o disco) para lo que falta por subir: se para y se avisa
    const summary = { uploaded: 0, downloaded: 0, deletedLocal: 0, deletedRemote: 0, hidden: 0, noSpace: "", held,
      heldConflicts: 0,
      denied: "", notUploaded: 0, /** @type {string[]} */ tooLarge: [], /** @type {string[]} */ restored: [],
      /** @type {boolean | undefined} */ loopChecked: options.checkLoop ? !probe : undefined,
      /** @type {DavError | undefined} el error que paró la pasada (sin red, 401, IP bloqueada, mantenimiento) */
      fatal: undefined,
      /** @type {{path: string, copy: string}[]} */ conflicts: [], /** @type {{path: string, error: string}[]} */ errors: [] };
    if (probe) {
      summary.denied = deniedReason(probe);
      this.log(`! loop check skipped: ${probe.message}`);
    }
    actions = await this.settleConflicts(actions, remote, state, summary, options);
    this.debug(`plan: ${planText(actions) || "nothing to do"}${held ? ` (${held} deletions on hold)` : ""}`);
    let done = 0, saved = Date.now();
    for (const action of actions) {
      if (this.cancelled) break;
      this.report({ phase: "apply", done: done + 1, total: actions.length, path: action.path, kind: kindOf(action.type) });
      if (++done % SAVE_EVERY === 0 || Date.now() - saved > SAVE_EVERY_MS) {
        await this.store.save(state);
        saved = Date.now();
      }
      // Sin permiso para escribir, lo borrado aquí no queda como borrado pendiente (si más adelante dieran permiso,
      // se borraría en el servidor sin que nadie se acuerde de por qué): se vuelve a bajar
      const act = summary.denied && action.type === "deleteRemote" ? { ...action, type: "restore" } : action;
      if (this.skipWrite(act, local, summary)) continue;
      try {
        try {
          await this.apply(act, local, remote, state, summary);
        } catch (err) {
          if (act.type !== "deleteRemote" || !deniedReason(err)) throw err;
          summary.denied = deniedReason(err);
          this.log(`! ${act.path}: the server does not allow deleting (${summary.denied}): downloaded again`);
          await this.apply({ type: "restore", path: act.path }, local, remote, state, summary);
        }
      } catch (err) {
        if (this.refused(err, action.path, local, summary)) continue;
        const message = err instanceof Error ? err.message : String(err);
        summary.errors.push({ path: action.path, error: message });
        this.log(`! ${action.type} ${action.path}: ${message}`);
        if (isFatal(err)) {  // sin red, sin acceso, IP bloqueada o servidor en mantenimiento
          summary.fatal = /** @type {DavError} */ (err);
          break;
        }
        if (err instanceof DavError && err.status === 507) {   // sin cuota: el resto de subidas fallaría igual
          summary.noSpace = err.detail || message;
          break;
        }
      }
    }
    await this.store.save(state);
    this.debug(`pass done in ${Date.now() - began} ms: ${summary.uploaded} up, ${summary.downloaded} down, ` +
      `${summary.deletedLocal} deleted here, ${summary.deletedRemote} deleted on the server, ` +
      `${summary.conflicts.length} conflicts, ${summary.errors.length} errors` +
      `${summary.fatal ? `; stopped: ${summary.fatal.message}` : ""}${summary.noSpace ? `; no space: ${summary.noSpace}` : ""}` +
      `${this.cancelled ? "; cancelled" : ""}`);
    return summary;
  }

  /**
   * Los conflictos de la pasada, antes de tocar nada: lo que está en los dos sitios sin estado se compara (solo
   * lee: lo igual queda apuntado y no cuenta) y, si van a salir más de `confirmConflictsOver`, se pregunta qué versión
   * manda (`confirmConflicts`). Devuelve las acciones con los conflictos al final y la versión que manda en cada uno
   * (`winner`); si se cancela, sin ellos (`heldConflicts`: siguen pendientes).
   * @param {Action[]} actions @param {Map<string, any>} remote @param {Map<string, StateEntry>} state
   * @param {any} summary @param {any} options @returns {Promise<Action[]>}
   */
  async settleConflicts(actions, remote, state, summary, options) {
    const rest = [], conflicts = [];
    const comparing = actions.filter((a) => a.type === "compare").length;
    let compared = 0;
    for (const action of actions) {
      if (action.type === "conflict") { conflicts.push(action.path); continue; }
      if (action.type !== "compare") { rest.push(action); continue; }
      if (this.cancelled) break;
      this.report({ phase: "compare", done: ++compared, total: comparing, path: action.path });
      try {
        const theirs = await this.remote.get(this.rpath(action.path));
        const mine = await this.local.read(action.path);
        if (Buffer.compare(theirs, mine) === 0) {
          const l = /** @type {LocalEntry} */ (await this.local.stat(action.path));
          state.set(action.path, { size: l.size, mtime: l.mtime, etag: remote.get(action.path).etag });
        } else {
          conflicts.push(action.path);
        }
      } catch (err) {
        summary.errors.push({ path: action.path, error: err instanceof Error ? err.message : String(err) });
        if (isFatal(err)) { summary.fatal = err; return []; }
      }
    }
    let winner = this.conflictWinner;
    const most = options.confirmConflictsOver === undefined ? 3 : options.confirmConflictsOver;
    if (conflicts.length > most && options.confirmConflicts) {
      const answer = await options.confirmConflicts(conflicts.length, conflicts);
      if (!answer) {
        summary.heldConflicts = conflicts.length;
        this.log(`! ${conflicts.length} conflicts on hold: nothing was touched`);
        return rest;
      }
      winner = answer;
    }
    return [...rest, ...conflicts.map((path) => ({ type: "conflict", path, winner }))];
  }

  /**
   * ¿Se salta esta acción sin intentarla? Las subidas cuando ya se sabe que el servidor no deja escribir (los
   * borrados no llegan aquí: se vuelven a bajar, ver `restore`) y las de lo que no admitió por tamaño y no ha
   * cambiado desde entonces. Nada se borra ni se pisa en local por eso: queda pendiente para cuando se pueda.
   * @param {Action} action @param {Map<string, LocalEntry>} local
   * @param {{denied: string, notUploaded: number, tooLarge: string[]}} summary
   */
  skipWrite(action, local, summary) {
    if (action.type !== "upload" && action.type !== "deleteRemote") return false;
    if (summary.denied) {
      summary.notUploaded++;
      return true;
    }
    const l = local.get(action.path), big = this.tooLarge.get(action.path);
    if (action.type === "upload" && big && l && big === `${l.size}:${l.mtime}`) {
      summary.tooLarge.push(action.path);
      return true;
    }
    return false;
  }

  /**
   * Un rechazo que no es un fallo de la pasada: sin permiso para escribir (se apunta y no se intentan las demás
   * escrituras) o demasiado grande (se apunta la ruta y no se reintenta hasta que cambie).
   * @param {unknown} err @param {string} path @param {Map<string, LocalEntry>} local
   * @param {{denied: string, notUploaded: number, tooLarge: string[]}} summary @returns {boolean} si era uno de esos
   */
  refused(err, path, local, summary) {
    const reason = deniedReason(err);
    if (reason) {
      summary.denied = reason;
      summary.notUploaded++;
      this.log(`! ${path}: the server does not allow writing (${reason}): kept only here`);
      return true;
    }
    if (isTooLarge(err)) {
      const l = local.get(path);
      if (l) this.tooLarge.set(path, `${l.size}:${l.mtime}`);
      if (!summary.tooLarge.includes(path)) summary.tooLarge.push(path);
      this.log(`! ${path}: larger than the server allows: kept only here`);
      return true;
    }
    return false;
  }

  /** @param {Action} action */
  async apply(action, local, remote, state, summary) {
    const { type, path } = action;
    const r = remote.get(path), s = state.get(path);
    if (type === "upload") {
      try {
        state.set(path, await this.upload(path, s ? s.etag : undefined, !!r));
        summary.uploaded++;
      } catch (err) {
        if (err instanceof DavError && err.hidden) {
          this.markHidden(path, local, state, summary);
          return;
        }
        // 412: el servidor tiene otra versión (cambió entre medias, o ya estaba aunque no saliera en el
        // listado): se compara con la de verdad en vez de dar error
        if (!(err instanceof DavError && err.status === 412)) throw err;
        const current = await this.remote.stat(this.rpath(path));
        if (!current || current.isDir) throw err;
        remote.set(path, current);
        await this.apply({ type: r ? "conflict" : "compare", path }, local, remote, state, summary);
      }
    } else if (type === "download") {
      state.set(path, await this.download(path, r.etag));
      summary.downloaded++;
    } else if (type === "restore") {
      await this.restore(path, r.etag, state, summary);
    } else if (type === "deleteLocal") {
      await this.local.remove(path);
      state.delete(path);
      summary.deletedLocal++;
      this.log(`✕ ${path} (local)`);
    } else if (type === "deleteRemote") {
      await this.remote.remove(this.rpath(path), { ifMatch: s.etag });
      state.delete(path);
      summary.deletedRemote++;
      this.log(`✕ ${path} (server)`);
    } else if (type === "forget") {
      state.delete(path);
    } else if (type === "hidden") {
      this.markHidden(path, local, state, summary);
    } else if (type === "compare") {
      const theirs = await this.remote.get(this.rpath(path));
      const mine = await this.local.read(path);
      if (Buffer.compare(theirs, mine) === 0) {
        const l = /** @type {LocalEntry} */ (await this.local.stat(path));
        state.set(path, { size: l.size, mtime: l.mtime, etag: r.etag });
      } else {
        await this.conflict(path, r, state, summary, theirs);
      }
    } else if (type === "conflict") {
      await this.conflict(path, r, state, summary, undefined, /** @type {any} */ (action).winner);
    }
  }

  /**
   * Lo borrado aquí que no se puede borrar en el servidor (sin permiso para escribir) se vuelve a bajar. Si ya
   * tampoco está allí, borrado en los dos sitios: se olvida.
   * @param {string} path @param {string} etag @param {Map<string, StateEntry>} state @param {{restored: string[]}} summary
   */
  async restore(path, etag, state, summary) {
    try {
      state.set(path, await this.download(path, etag));
    } catch (err) {
      if (!(err instanceof DavError && err.status === 404)) throw err;
      state.delete(path);
      return;
    }
    summary.restored.push(path);
    this.log(`↓ ${path} (deleted here, but the server does not allow deleting it: downloaded again)`);
  }

  /** El servidor oculta esta ruta para todos: se queda solo aquí (ni se sube ni se borra). */
  markHidden(path, local, state, summary) {
    const l = local.get(path) || { size: 0, mtime: 0 };
    state.set(path, { size: l.size, mtime: l.mtime, etag: "", hiddenAt: Date.now() });
    if (summary) summary.hidden++;
    this.log(`‒ ${path} (hidden on the server: kept only here)`);
  }

  /** Sube el archivo; con `etag`, solo si el servidor sigue teniendo esa versión. */
  async upload(path, etag, exists) {
    const data = await this.local.read(path);
    const before = await this.local.stat(path);
    await this.ensureRemoteDir(path);
    const newEtag = await this.remote.put(this.rpath(path), data,
      etag && exists ? { ifMatch: etag } : exists ? {} : { ifNoneMatch: true });
    this.log(`↑ ${path}`);
    const l = before || { size: data.length, mtime: 0 };
    return { size: l.size, mtime: l.mtime, etag: newEtag };
  }

  async download(path, etag) {
    const data = await this.remote.get(this.rpath(path));
    const l = await this.local.write(path, data);
    this.log(`↓ ${path}`);
    return { size: l.size, mtime: l.mtime, etag };
  }

  /**
   * Conflicto: una versión se queda el nombre y la otra pasa a «(conflicto …)». `winner` (o `conflictWinner`):
   * `server`, la del servidor (la local pasa a la copia); `local`, la de aquí (la del servidor se baja a la copia y la
   * local se sube con su nombre); `newest`, la más reciente por fecha (a igualdad, la del servidor). La copia se
   * sube si `uploadConflictCopies` (y se puede); si no, se queda solo aquí.
   * @param {string} path @param {{etag: string, mtime?: number}} r @param {Map<string, StateEntry>} state
   * @param {any} summary @param {Buffer} [remoteData] @param {string} [winner]
   */
  async conflict(path, r, state, summary, remoteData, winner) {
    const copy = conflictName(path, this.conflictLabel);
    const data = remoteData || await this.remote.get(this.rpath(path));  // antes de tocar nada aquí
    let kept = winner || this.conflictWinner;
    if (kept === "newest") {
      const l = await this.local.stat(path);
      kept = l && r.mtime && l.mtime > r.mtime + 1000 ? "local" : "server";   // el servidor da la fecha en segundos
    }
    if (kept === "local") {
      await this.local.write(copy, data);                                   // la del servidor, a la copia
      state.set(path, await this.upload(path, r.etag, true));               // y la de aquí, con su nombre
    } else {
      kept = "server";
      await this.local.rename(path, copy);
      const l = await this.local.write(path, data);
      state.set(path, { size: l.size, mtime: l.mtime, etag: r.etag });
    }
    summary.conflicts.push({ path, copy, kept });
    // La copia se sube si se puede (y se quiere); si no, se queda solo aquí
    if (!this.uploadConflictCopies) {
      const c = /** @type {LocalEntry} */ (await this.local.stat(copy));
      state.set(copy, { size: c.size, mtime: c.mtime, etag: "", localOnly: true });
    } else if (summary.denied) {
      summary.notUploaded++;
    } else {
      try {
        state.set(copy, await this.upload(copy, undefined, false));
      } catch (err) {
        const entry = await this.local.stat(copy);
        if (!this.refused(err, copy, new Map(entry ? [[copy, entry]] : []), summary)) throw err;
      }
    }
    this.log(`⚠ ${path} → ${copy} (${kept === "local" ? "this computer's version kept the name" : "the server's version kept the name"})`);
  }

  /**
   * Lo que haría ahora una sincronización completa, sin hacerlo: las rutas de cada tipo de acción (`upload`,
   * `download`, `deleteLocal`, `deleteRemote`, `conflict` y `compare` —en los dos sitios sin estado: igual o
   * conflicto, no se sabe sin compararlo—). `stateless`: no hay estado (la primera vez, o se perdió).
   */
  async preview() {
    const state = await this.store.load();
    await this.checkRemoteFolder();
    const local = await this.local.scan();
    for (const key of [...local.keys()]) if (key.split("/").pop().startsWith(PROBE_PREFIX)) local.delete(key);
    const remote = await this.remote.walk(this.remoteFolder, (rel, isDir) => this.skip(rel, isDir));
    /** @type {Record<string, string[]>} */
    const out = { upload: [], download: [], deleteLocal: [], deleteRemote: [], conflict: [], compare: [] };
    for (const action of plan(local, remote, state)) if (out[action.type]) out[action.type].push(action.path);
    return { ...out, stateless: state.size === 0 };
  }

  /**
   * Sube o borra en el servidor los archivos que acaban de cambiar aquí (al guardar), sin recorrer todo.
   * Devuelve false si hace falta una sincronización completa (el servidor cambió entre medias).
   * En `report` deja, como el resumen de `run`, `denied` (el servidor no deja escribir: no se intenta el resto),
   * `notUploaded`, `restored` (lo borrado aquí que se ha vuelto a bajar porque no se puede borrar allí) y `tooLarge`.
   * RemoteFolderMissing si la carpeta del servidor ya no está.
   * @param {string[]} paths
   * @param {{denied?: string, notUploaded?: number, tooLarge?: string[], restored?: string[]}} [report]
   */
  async push(paths, report = {}) {
    this.debug(`push of ${paths.length} changed here: ${paths.slice(0, 10).join(", ")}${paths.length > 10 ? ", …" : ""}`);
    const state = await this.store.load();
    const summary = { denied: "", notUploaded: 0, /** @type {string[]} */ tooLarge: [], /** @type {string[]} */ restored: [] };
    let clean = true;
    try {
      let done = 0;
      for (const path of paths) {
        if (this.cancelled) break;
        if (this.skip(path)) continue;
        const l = await this.local.stat(path), s = state.get(path);
        this.report({ phase: "apply", done: ++done, total: paths.length, path, kind: l ? "upload" : "delete" });
        if (s && s.hiddenAt) continue;  // oculto en el servidor
        if (l && s && l.size === s.size && l.mtime === s.mtime) continue;  // sin cambios (p. ej. lo bajamos nosotros)
        if (!l && !s) continue;
        const local = new Map(l ? [[path, l]] : []);
        if (!l && s && summary.denied) {  // borrado aquí sin permiso para borrar allí: se vuelve a bajar
          await this.restore(path, s.etag, state, summary);
          continue;
        }
        if (this.skipWrite({ type: l ? "upload" : "deleteRemote", path }, local, summary)) continue;
        try {
          if (l) {
            state.set(path, await this.upload(path, s && s.etag, !!s));
          } else if (s) {
            await this.remote.remove(this.rpath(path), { ifMatch: s.etag });
            state.delete(path);
            this.log(`✕ ${path} (server)`);
          }
        } catch (err) {
          if (err instanceof DavError && err.hidden && l) this.markHidden(path, local, state);
          else if (err instanceof DavError && err.status === 412) clean = false;  // cambió en el servidor: conflicto
          else if (!l && s && deniedReason(err)) {
            summary.denied = deniedReason(err);
            await this.restore(path, s.etag, state, summary);
          } else if (!this.refused(err, path, local, summary)) {
            await this.rootGone(err);
            throw err;
          }
        }
      }
    } finally {
      await this.store.save(state);
      Object.assign(report, summary);
    }
    return clean;
  }
}

module.exports = { SyncEngine, SyncLoopError, RemoteFolderMissing, conflictName, deniedReason, isFatal, plan };
