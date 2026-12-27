// @ts-check
"use strict";
// Una carpeta sincronizada: su motor, los vigilantes de archivos, las vueltas periódicas y sus avisos.
const path = require("path");
const vscode = require("vscode");
const { DavClient, DavError } = require("./dav");
const { LocalFs } = require("./local-fs");
const { deniedText, describeError } = require("./messages");
const progress = require("./progress");
const { hostOf } = require("./connections");
const { RemoteFolderMissing, SyncEngine, SyncLoopError, isFatal } = require("./sync");
const t = vscode.l10n.t;
const common = require("./common");
const excludes = require("./excludes");
const folderState = require("./folder-state");
const linking = require("./link");
const serverCommands = require("./server-commands");
const serverRoots = require("./server-roots");
const startup = require("./startup");
const statusView = require("./status");

/** Cada cuánto, como mucho, se vuelve a pintar el avance (el panel y la barra). */
const PAINT_MS = 250;

class FolderSync {
  /** @param {vscode.WorkspaceFolder} folder @param {import("./common").FolderLink} link @param {string} token */
  constructor(folder, link, token) {
    this.folder = folder;
    this.link = link;
    const cfg = common.config(folder.uri);
    const skip = excludes.exclusions(folder);
    this.skip = skip;
    this.client = new DavClient(link.serverUrl, link.username, token);
    /** Si ya se pidió la dirección de ahora de su carpeta (refreshAddress) */
    this.addressAsked = false;
    // El estado (folder-state.js) dice de qué servidor era, por su identificador: otro servidor no lo usa (checkServer)
    /** @type {{id: string, url: string} | null} el servidor del estado */
    this.stateServer = null;
    this.serverChecked = false;
    /** Al reanudar tras una pausa: antes de la primera pasada, lo que va a hacer (previewOnResume) */
    this.previewPending = common.resumed.has(folder.uri.toString());
    this.pausedSince = common.resumed.get(folder.uri.toString()) || 0;
    common.resumed.delete(folder.uri.toString());
    this.engine = new SyncEngine({
      local: new LocalFs(folder.uri.fsPath, skip,
        (abs) => Promise.resolve(vscode.workspace.fs.delete(vscode.Uri.file(abs), { useTrash: true }))),
      remote: this.client,
      remoteFolder: link.remoteFolder,
      store: { load: () => this.loadState(), save: (s) => this.saveState(s) },
      skip,
      // Lo que no se pudo hacer (empieza por «! »), como aviso; lo demás (lo subido, bajado, borrado), info
      log: (m) => (m.startsWith("! ") ? common.warn(`${folder.name}: ${this.readable(m.slice(2))}`)
        : common.log(`${folder.name}: ${this.readable(m)}`)),
      debug: (m) => common.debug(`${folder.name}: ${m}`),
      conflictLabel: t("conflict"),
      conflictWinner: /** @type {any} */ (["newest", "local", "server"].includes(cfg.get("conflictWinner"))
        ? cfg.get("conflictWinner") : "newest"),
      uploadConflictCopies: cfg.get("uploadConflictCopies") !== false,
      progress: (p) => this.noteProgress(p),
    });
    this.confirmConflictsOver = Number(cfg.get("confirmConflictsOver"));
    this.pollSeconds = Math.max(15, Number(cfg.get("pollSeconds")) || 60);
    this.autoSync = cfg.get("autoSync") !== false;
    this.confirmDeletesOver = Number(cfg.get("confirmDeletesOver"));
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
    /** @type {import("./progress").Progress | null} el avance de la pasada en curso (noteProgress) */
    this.progress = null;
    /** @type {number} cuándo empezó la pasada en curso */
    this.busySince = 0;
    this.paintedAt = 0;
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

  /** Su carpeta del servidor para enseñarla: con su dirección de ahora («compartido/Codigo»). */
  remoteText() {
    return serverRoots.textOf(this.link);
  }

  /** Un texto que nombra rutas del servidor, con la dirección de la carpeta y no su uid. @param {string} text */
  readable(text) {
    if (this.link.rootKey === "home") return text;
    return text.split(this.link.rootKey).join(serverRoots.addressOf(this.link) || t("(shared folder)"));
  }

  /**
   * La dirección de ahora de su carpeta, una vez al arrancar: solo para enseñarla (se sincroniza por su clave). Lo que
   * pararía la pasada igual (sin red, credenciales rechazadas…) se lanza; lo demás no importa.
   */
  async refreshAddress() {
    if (this.addressAsked) return;
    try {
      await serverRoots.refresh(this.link, this.client);
      this.addressAsked = true;
    } catch (err) {
      if (isFatal(err)) throw err;
      common.debug(`${this.folder.name}: cannot read the folders of the server (${err instanceof Error ? err.message : err})`);
    }
  }

  async loadState() {
    const raw = await folderState.readState(this.folder, this.link);
    this.stateServer = raw && raw.server ? raw.server : null;
    return new Map(Object.entries(raw && raw.files ? raw.files : {}));
  }

  async saveState(state) {
    const server = { id: this.client.serverId || (this.stateServer && this.stateServer.id) || "", url: this.link.serverUrl };
    this.stateServer = server;
    await folderState.writeState(this.folder, this.link, { server, files: Object.fromEntries(state) });
  }

  /**
   * ¿Es el mismo servidor de la última vez? Con los identificadores de los dos (el del estado y el que dice ahora),
   * se sabe sin preguntar: el mismo sigue donde lo dejó aunque cambie su dirección; otro, empieza de cero (se
   * compara todo y, si salen varios conflictos, se pregunta qué versión manda). Sin identificador (un servidor
   * antiguo) y otra dirección, se pregunta. `false`: se canceló (la carpeta queda en pausa).
   */
  async checkServer() {
    if (this.serverChecked) return true;
    const raw = await folderState.readState(this.folder, this.link);
    const before = raw && raw.server ? raw.server : { id: "", url: "" };
    const remembered = raw && raw.files ? Object.keys(raw.files).length : 0;
    this.serverChecked = true;
    if (!remembered) return true;                       // nada que confundir: la primera vez pregunta por los conflictos
    const now = await this.client.identify();           // (sin estado no hace falta: llega en las respuestas)
    if (before.id && now) {
      if (before.id === now) {
        if (before.url && before.url !== this.link.serverUrl) {
          common.log(t("{0}: same server at a new address ({1} → {2}): it continues where it left off", this.folder.name,
            before.url, this.link.serverUrl));
        }
        return true;
      }
      return this.askServer(true, before.url);
    }
    if (before.url && before.url !== this.link.serverUrl) return this.askServer(false, before.url);
    return true;
  }

  /** @param {boolean} different otro identificador (seguro que es otro servidor) @param {string} oldUrl */
  async askServer(different, oldUrl) {
    const same = t("Yes, the same server"), fresh = t("Start from scratch");
    const detail = t("Starting from scratch compares everything again: what is equal is left alone and, if several files differ, you are asked which version wins. Nothing is deleted. Cancel pauses the synchronization.");
    const choice = await vscode.window.showWarningMessage(different
      ? t("StorageWeb: «{0}» was synchronized with another server ({1}): the one at {2} is a different server. To continue, the synchronization starts from scratch.",
        this.folder.name, oldUrl || "?", this.link.serverUrl)
      : t("StorageWeb: «{0}» was synchronized with {1} and now the address is {2}. Is it the same server (a new address or port)? If it is, it continues where it left off.",
        this.folder.name, oldUrl, this.link.serverUrl),
    { modal: true, detail }, ...(different ? [fresh] : [same, fresh]));
    if (choice === same) return true;                   // el estado se queda; al guardarlo, con la dirección nueva
    if (choice === fresh) {
      await folderState.forgetState(this.folder);
      this.stateServer = null;
      common.log(t("{0}: synchronization started from scratch", this.folder.name));
      return true;
    }
    this.serverChecked = false;
    await statusView.setPaused([this.folder], true);
    return false;
  }

  /**
   * Al reanudar tras una pausa (previewOnResume): lo que va a hacer, antes de hacerlo. Con «risky» (de serie) solo
   * si hay borrados, conflictos o muchos cambios. `false`: Cancelar (se queda en pausa).
   */
  async confirmResume() {
    const mode = common.config(this.folder.uri).get("previewOnResume") || "risky";
    if (mode === "never") return true;
    const p = await this.engine.preview();
    const total = p.upload.length + p.download.length + p.deleteLocal.length + p.deleteRemote.length
      + p.conflict.length + p.compare.length;
    const risky = p.deleteLocal.length || p.deleteRemote.length || p.conflict.length || p.compare.length || total > 50;
    if (!total || (mode === "risky" && !risky)) return true;
    const go = t("Resume"), list = t("Show the list");
    const away = this.pausedSince ? folderState.pausedFor(Date.now() - this.pausedSince) : "";
    for (;;) {
      const choice = await vscode.window.showWarningMessage(
        t("StorageWeb: «{0}» resumes{1}. It will upload {2} and download {3}; delete {4} here and {5} on the server; {6} files changed on both sides (a conflict copy is kept of each).",
          this.folder.name, away ? t(" after {0} paused", away) : "", p.upload.length, p.download.length,
          p.deleteLocal.length, p.deleteRemote.length, p.conflict.length),
        { modal: true, detail: [folderState.comparedFirst(p.compare.length),
          t("Cancel: it stays paused and nothing is touched.")].filter(Boolean).join("\n\n") }, go, list);
      if (choice === list) { folderState.showPreview(this.folder, p); continue; }
      if (choice === go) return true;
      await statusView.setPaused([this.folder], true);
      return false;
    }
  }

  start() {
    const watcher = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(this.folder, "**/*"));
    const queue = (/** @type {vscode.Uri} */ uri) => this.changed(uri);
    this.disposables.push(watcher, watcher.onDidCreate(queue), watcher.onDidChange(queue), watcher.onDidDelete(queue));
    this.timer = setInterval(() => this.tick(), Math.min(this.pollSeconds, 30) * 1000);
    this.sync("start");
  }

  /**
   * Del temporizador: una sincronización completa si toca. Nunca se acumulan (si hay una en marcha o en
   * cola, no se pide otra) y, si la última tardó mucho, se espera más (el triple de lo que tardó).
   */
  tick() {
    if (this.stopped || this.busy || this.queuedSync) return;
    if (Date.now() - this.lastEnd < Math.max(this.pollSeconds * 1000, this.lastDuration * 3)) return;
    this.sync("periodic");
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
    if (rel === common.IGNORE_FILE || (rel === ".gitignore" && common.config(this.folder.uri).get("useGitignore") !== false)) {
      clearTimeout(this.reload);  // cambiaron las exclusiones: se vuelve a empezar con las nuevas
      this.reload = setTimeout(() => startup.startFolder(this.folder), 1500);
    }
    if (!this.autoSync || this.skip(rel)) {
      common.trace(`${this.folder.name}: change ignored: ${rel}${this.autoSync ? " (excluded)" : " (no automatic sync)"}`);
      return;
    }
    common.debug(`${this.folder.name}: changed here: ${rel}`);
    this.pending.add(rel);
    clearTimeout(this.debounce);
    this.debounce = setTimeout(() => this.push(), 1500);
  }

  /**
   * El avance de la pasada en curso (lo cuenta el motor): se guarda con cuándo empezaron la pasada y su fase (para
   * «desde hace» y «quedan», progress.js) y se pinta como mucho cada {@link PAINT_MS}.
   * @param {{phase: "local" | "remote" | "compare" | "apply", done: number, total: number, path?: string,
   *          kind?: "upload" | "download" | "delete" | "other"}} p
   */
  noteProgress(p) {
    const now = Date.now();
    const phaseStarted = this.progress && this.progress.phase === p.phase ? this.progress.phaseStarted : now;
    this.progress = { ...p, started: this.busySince || now, phaseStarted };
    if (now - (this.paintedAt || 0) >= PAINT_MS) {
      this.paintedAt = now;
      statusView.updateStatus();
    }
  }

  /** Una operación detrás de otra, con el estado «sincronizando» mientras dura. @param {() => Promise<void>} job */
  serial(job) {
    const run = async () => {
      if (this.stopped) return;
      this.busy = true;
      this.busySince = Date.now();
      this.progress = null;
      statusView.updateStatus();
      try {
        await job();
      } catch (err) {
        this.fail(err);
      }
      const took = (Date.now() - this.busySince) / 1000;
      if (took >= 10) common.log(`${this.folder.name}: ${t("pass finished in {0}", progress.duration(took, t))}`);
      this.busy = false;
      this.progress = null;
      statusView.updateStatus();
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
      if (!this.error) this.error = t("cannot upload changes: {0}", deniedText(r.denied));
      if (r.denied !== this.deniedShown) {
        this.deniedShown = r.denied;
        const [buttons, act] = r.denied === "token_read_only" ? serverCommands.tokenFixes(this.link, this.folder) : [[], () => undefined];
        vscode.window.showWarningMessage(restored.length
          ? t("StorageWeb: the changes in «{0}» cannot be uploaded to «{1}»: {2}. They stay on this computer; changes on the server still arrive. The files deleted here were downloaded again: {3}",
            this.folder.name, this.remoteText(), deniedText(r.denied), common.someNames(restored))
          : t("StorageWeb: the changes in «{0}» cannot be uploaded to «{1}»: {2}. They stay on this computer; changes on the server still arrive.",
            this.folder.name, this.remoteText(), deniedText(r.denied)), ...buttons).then(act);
      } else if (restored.length) {
        // Ya se avisó de que no se puede escribir, pero esto lo acaba de borrar la persona: que sepa por qué vuelve
        vscode.window.showWarningMessage(
          t("StorageWeb: what you deleted in «{0}» cannot be deleted on the server ({1}), so it was downloaded again: {2}",
            this.folder.name, deniedText(r.denied), common.someNames(restored)));
      }
    } else if (full) {
      this.deniedShown = "";
    }
    const key = [...r.tooLarge].sort().join("\n");
    if (key && key !== this.tooLargeShown) {
      this.tooLargeShown = key;
      vscode.window.showWarningMessage(
        t("StorageWeb: these files of «{0}» are larger than the server allows and were not uploaded (they stay on this computer): {1}",
          this.folder.name, common.someNames(r.tooLarge)));
    } else if (!key && full) {
      this.tooLargeShown = "";
    }
  }

  /**
   * Sincronización completa (también desde el comando y el temporizador). Si ya hay una en cola, esa.
   * @param {string} [reason]  por qué empieza (el registro, nivel debug): start, periodic, requested…
   */
  sync(reason = "requested") {
    if (this.queuedSync) {
      common.debug(`${this.folder.name}: pass requested (${reason}): one is already queued`);
      return this.queue;
    }
    common.debug(`${this.folder.name}: pass queued (${reason})${this.busy ? ", after the one running" : ""}`);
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
    await this.refreshAddress();
    if (!(await this.checkServer())) return;
    if (this.previewPending) {
      this.previewPending = false;
      if (!(await this.confirmResume())) return;
    }
    const ask = this.askAgain;
    const summary = await this.engine.run({
      checkLoop: !this.loopChecked,
      confirmConflictsOver: Number.isFinite(this.confirmConflictsOver) ? this.confirmConflictsOver : 3,
      confirmConflicts: async (count, paths) => {
        // Los mismos que se dejaron en espera: sin preguntar otra vez hasta que se pida («Sincronizar ahora»)
        const key = [...paths].sort().join("\n");
        if (key === this.heldConflictsKey && !ask) return null;
        const answer = await folderState.askConflicts(this.folder.name, count, paths);
        this.heldConflictsKey = answer === null ? key : "";
        return answer;
      },
      confirmDeletesOver: Number.isFinite(this.confirmDeletesOver) ? this.confirmDeletesOver : 10,
      confirmDeletes: async (count, where) => {
        // Los mismos borrados que se cancelaron: sin preguntar otra vez hasta que se pida («Sincronizar ahora»)
        const key = [...where.local.map((p) => `+${p}`), ...where.remote.map((p) => `-${p}`)].sort().join("\n");
        if (key === this.heldDeletesKey && !ask) return null;
        this.askAgain = false;
        const answer = await common.askDeletes(this.folder.name, where);
        this.heldDeletesKey = answer === null ? key : "";
        return answer;
      },
    });
    this.askAgain = false;
    if (summary.held && this.heldDeletesKey && this.heldShown !== this.heldDeletesKey) {
      this.heldShown = this.heldDeletesKey;
      const again = t("Synchronize now");
      vscode.window.showInformationMessage(
        t("StorageWeb: {0} deletions in «{1}» are on hold: nothing was deleted or restored. «Synchronize now» asks again.",
          summary.held, this.folder.name), again).then((c) => { if (c === again) linking.syncAgain(this, true); });
    }
    if (summary.loopChecked !== false) this.loopChecked = true;  // sin permiso de escritura no se pudo: la próxima
    this.lastSync = new Date();
    this.error = summary.errors.length ? this.readable(summary.errors[0].error) : undefined;
    this.refusals(summary, true);
    if (!summary.fatal) common.clearNotices(this.link);  // el servidor contesta: lo que pase de nuevo se vuelve a avisar
    if (summary.noSpace) {
      vscode.window.showWarningMessage(t("StorageWeb: «{0}» could not upload everything because there is no space on the server. {1}",
        this.folder.name, summary.noSpace));
    }
    if (summary.heldConflicts && this.heldShown !== this.heldConflictsKey) {
      this.heldShown = this.heldConflictsKey;
      const again = t("Synchronize now");
      vscode.window.showInformationMessage(
        t("StorageWeb: {0} files of «{1}» differ here and on the server and were left as they are. «Synchronize now» asks again which version wins.",
          summary.heldConflicts, this.folder.name), again).then((c) => { if (c === again) linking.syncAgain(this, true); });
    }
    if (summary.conflicts.length > 3) {
      // Muchos de golpe: un solo aviso (no uno por archivo)
      const resolve = t("Resolve conflicts");
      vscode.window.showWarningMessage(
        t("StorageWeb: {0} files of «{1}» changed here and on the server; a conflict copy was kept of each: {2}",
          summary.conflicts.length, this.folder.name, common.someNames(summary.conflicts.map((c) => c.path))), resolve)
        .then((c) => { if (c === resolve) folderState.resolveConflictsCommand(this.folder); });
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
      common.log(t("{0}: {1} files are hidden on the server (storage.hidden_patterns): they stay only on this computer.",
        this.folder.name, summary.hidden));
    }
    if (summary.uploaded || summary.downloaded || summary.deletedLocal || summary.deletedRemote) {
      common.log(t("{0}: ↑ {1} · ↓ {2} · deleted {3}", this.folder.name, summary.uploaded, summary.downloaded,
        summary.deletedLocal + summary.deletedRemote));
    }
    if (summary.notUploaded) {
      common.log(t("{0}: {1} changes were not uploaded: {2}", this.folder.name, summary.notUploaded, deniedText(summary.denied)));
    }
    if (summary.fatal) throw summary.fatal;  // lo que paró la pasada (401, IP bloqueada, mantenimiento…): ver fail
  }

  fail(err) {
    const message = this.readable(err instanceof Error ? err.message : String(err));
    this.error = message;
    // Para buscar el problema: el código HTTP y el motivo del servidor y, en debug, dónde saltó
    const http = err instanceof DavError ? ` [HTTP ${err.status}${err.reason ? ` ${err.reason}` : ""}${err.path ? ` ${this.readable(err.path)}` : ""}]` : "";
    common.logError(`${this.folder.name}: ${message}${http}`);
    if (err instanceof Error && err.stack) common.debug(`${this.folder.name}: ${err.stack}`);
    if (err instanceof RemoteFolderMissing) {
      // Se borró o ya no hay acceso: en pausa (nada se borra aquí) hasta que la persona pida sincronizar
      this.halt();
      this.error = t("no access to «{0}» on the server, or it no longer exists: paused", this.remoteText());
      const again = t("Synchronize now"), choose = t("Choose another folder…"), unlink = t("Unlink");
      vscode.window.showWarningMessage(
        t("StorageWeb: you no longer have access to «{0}» on the server, or it no longer exists. The synchronization of «{1}» is paused; nothing has been deleted.",
          this.remoteText(), this.folder.name), again, choose, unlink).then((choice) => {
        if (choice === again) return startup.startFolder(this.folder);
        if (choice === choose) return vscode.commands.executeCommand("storageweb.changeFolder", this.folder);
        if (choice === unlink) return linking.unlinkCommand(this.folder);
        return undefined;
      });
      return;
    }
    if (err instanceof DavError) {
      if (this.failedOnServer(err)) return;
    }
    if (err instanceof SyncLoopError) {
      this.halt();  // no se sincroniza sola; «Sincronizar ahora» lo vuelve a comprobar
      this.error = err.localDir ? t("it contains the server copy of «{0}» ({1})", this.remoteText(), err.localDir)
        : t("it is the server copy of «{0}»", this.remoteText());
      const exclude = t("Exclude «{0}»", err.localDir), unlink = t("Unlink");
      const buttons = err.localDir ? [exclude, unlink] : [unlink];
      vscode.window.showErrorMessage(err.localDir
        ? t("StorageWeb: «{0}» was not synchronized: «{1}» inside it is where the server keeps «{2}». Each upload would appear again inside the folder, endlessly.",
          this.folder.name, err.localDir, this.remoteText())
        : t("StorageWeb: «{0}» is the very folder where the server keeps «{1}»: it cannot be synchronized with itself.",
          this.folder.name, this.remoteText()), { modal: true }, ...buttons).then(async (choice) => {
        if (choice === exclude) {
          await excludes.addToIgnoreFile(this.folder, [`/${err.localDir}/`]);
          await startup.startFolder(this.folder);
        } else if (choice === unlink) {
          await linking.unlinkCommand(this.folder);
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
    const who = this.link, reason = err.reason;
    const title = (() => {
      const connection = common.store.find(who.serverUrl, who.username);
      return connection ? common.store.title(connection) : hostOf(who.serverUrl);
    })();
    if (err.status === 401) {
      if (reason === "throttled") {
        // Demasiados intentos fallidos: se espera (seguir probando los alargaría) y se vuelve a probar sola
        this.halt();
        this.error = describeError(err);
        const key = this.folder.uri.toString();
        this.retryTimer = setTimeout(() => { if (common.running.get(key) === this) startup.startFolder(this.folder); },
          common.THROTTLED_RETRY_MINUTES * 60000);
        common.notifyOnce(who, "401:throttled", () => vscode.window.showWarningMessage(
          t("StorageWeb: {0} ({1}). «{2}» will try again in {3} minutes.", describeError(err), title, this.folder.name,
            common.THROTTLED_RETRY_MINUTES)));
        return true;
      }
      this.stop();  // con estas credenciales no va a funcionar: no se insiste (cada intento cuenta como fallido)
      this.error = describeError(err);
      common.notifyOnce(who, `401:${reason}`, () => {
        if (reason === "account_disabled" || reason === "tokens_disabled" || reason === "token_disabled") {
          vscode.window.showErrorMessage(describeError(err));
          return;
        }
        const [buttons, act] = serverCommands.tokenFixes(who, this.folder);
        const text = reason === "token_expired"
          ? t("StorageWeb: the API token for «{0}» has expired. Sign in again or set a new token.", title)
          : reason === "token_invalid"
            ? t("StorageWeb: the server no longer recognizes the API token for «{0}» (revoked or deleted). Sign in again or set a new token.", title)
            : reason === "password_not_allowed" || reason === "mfa_requires_token"
              ? t("StorageWeb: {0} ({1})", describeError(err), title)
              : t("StorageWeb: the server rejected the user or the token of «{0}» (revoked or expired?).", this.folder.name);
        vscode.window.showErrorMessage(text, ...(reason ? buttons : [buttons[1]])).then(act);
      });
      return true;
    }
    if (err.status === 403 && reason === "ip_banned") {
      this.stop();
      this.error = describeError(err);
      common.notifyOnce(who, "403:ip_banned", () => vscode.window.showErrorMessage(t("StorageWeb: {0} ({1})", describeError(err), title)));
      return true;
    }
    if (err.status === 503 || err.status === 502 || err.status === 504) {
      // Pasajero (restaurando una copia, o el servidor reiniciándose): sin avisos; se reintenta en la próxima vuelta
      this.error = reason === "maintenance"
        ? t("the server is in maintenance (restoring a backup): it will try again shortly")
        : reason === "location_maintenance"
          ? t("the storage of this folder is under maintenance: it will try again later")
          : reason === "service_closed"
            ? t("the server has closed the network drive for now: it will try again later")
            : t("the server is not responding (HTTP {0}): it will try again shortly", err.status);
      return true;
    }
    if (err.status === 0 && reason === "interrupted") {
      this.error = t("a download was interrupted (nothing was saved): it will try again shortly");
      return true;
    }
    return false;
  }
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.FolderSync = FolderSync;
