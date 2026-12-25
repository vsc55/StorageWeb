// @ts-check
"use strict";
/**
 * El registro de la extensión también en un archivo (ajuste `storageweb.logFile`, opcional): las mismas líneas que el
 * panel Salida, con el mismo nivel. Para no frenar la sincronización con `trace`, se juntan y se añaden al archivo cada
 * `FLUSH_MS`, sin esperar a cada una; al pasar de `maxBytes`, el archivo pasa a `<nombre>.1` (sustituye al anterior) y
 * se empieza otro: nunca ocupa más del doble. Sin VS Code: se prueba con Node.
 */
const fs = require("fs");
const os = require("os");
const path = require("path");

const FLUSH_MS = 500;
const MAX_BYTES = 10 * 1024 * 1024;

/** La ruta del ajuste, con `~` como la carpeta personal; "" si no hay. @param {string} raw */
function expand(raw) {
  const value = String(raw || "").trim();
  if (!value) return "";
  if (value === "~" || value.startsWith("~/") || value.startsWith("~\\")) return path.join(os.homedir(), value.slice(1));
  return path.resolve(value);
}

class LogFile {
  /**
   * @param {string} file  la ruta (ya expandida)
   * @param {{maxBytes?: number, onError?: (message: string) => void}} [opts]  `onError`: una vez, si no se puede escribir
   */
  constructor(file, opts = {}) {
    this.file = file;
    this.maxBytes = opts.maxBytes || MAX_BYTES;
    this.onError = opts.onError || (() => {});
    /** @type {string[]} */
    this.pending = [];
    /** @type {ReturnType<typeof setTimeout> | null} */
    this.timer = null;
    this.writing = Promise.resolve();
    this.failed = false;
  }

  /** Una línea más (se escribe en la próxima tanda). @param {string} line */
  write(line) {
    this.pending.push(line);
    if (!this.timer) this.timer = setTimeout(() => { this.timer = null; this.flush(); }, FLUSH_MS);
  }

  /** Escribe lo pendiente ya (al cerrar la extensión o cambiar de archivo). @returns {Promise<void>} */
  flush() {
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    if (!this.pending.length) return this.writing;
    const text = this.pending.join("\n") + "\n";
    this.pending = [];
    this.writing = this.writing.then(() => this.append(text));
    return this.writing;
  }

  /** @param {string} text */
  async append(text) {
    try {
      await fs.promises.mkdir(path.dirname(this.file), { recursive: true });
      const size = await fs.promises.stat(this.file).then((/** @type {{size: number}} */ s) => s.size, () => 0);
      if (size + Buffer.byteLength(text) > this.maxBytes && size > 0) {
        await fs.promises.rename(this.file, `${this.file}.1`);
      }
      await fs.promises.appendFile(this.file, text, "utf8");
      this.failed = false;
    } catch (err) {
      if (!this.failed) this.onError(err instanceof Error ? err.message : String(err));
      this.failed = true;           // se avisa una vez; se sigue intentando con las siguientes tandas
    }
  }
}

module.exports = { LogFile, expand, FLUSH_MS, MAX_BYTES };
