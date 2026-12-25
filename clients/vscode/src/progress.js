// @ts-check
"use strict";
/**
 * El avance de una pasada de sincronización (lo que cuenta sync.js con su `progress`) en palabras, para el panel
 * *Sincronización* y la barra de estado: en qué fase va, cuántos lleva de cuántos, desde hace cuánto y cuánto le queda.
 * Sin VS Code: los textos se traducen con la función que se le pasa (vscode.l10n.t); se prueba con Node.
 *
 * @typedef {{phase: "local" | "remote" | "compare" | "apply", done: number, total: number, path?: string,
 *            kind?: "upload" | "download" | "delete" | "other", started: number, phaseStarted: number}} Progress
 * @typedef {(message: string, ...args: (string | number)[]) => string} Translate
 */

/** Lo que queda solo se estima con al menos esto hecho y esto de tiempo en la fase (antes, el ritmo no dice nada). */
const ETA_MIN_DONE = 3;
const ETA_MIN_SECONDS = 3;

/** @param {number} value */
function number(value) {
  return value.toLocaleString();
}

/** Una duración corta en palabras: «40 s», «3 min», «1 h 20 min». @param {number} seconds @param {Translate} t */
function duration(seconds, t) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return t("{0} s", s);
  const minutes = Math.round(s / 60);
  if (minutes < 60) return t("{0} min", minutes);
  return t("{0} h {1} min", Math.floor(minutes / 60), minutes % 60);
}

/**
 * Cuántos segundos le quedan, por el ritmo de la propia fase (lo hecho en lo que va de ella); `null` si aún no se
 * puede saber (al principio, o en las fases en que no se sabe el total: leer la carpeta y el servidor).
 * @param {Progress} p @param {number} now
 */
function remaining(p, now) {
  if ((p.phase !== "apply" && p.phase !== "compare") || !p.total || p.done < ETA_MIN_DONE || p.done >= p.total) {
    return null;
  }
  const spent = (now - p.phaseStarted) / 1000;
  if (spent < ETA_MIN_SECONDS) return null;
  return spent / p.done * (p.total - p.done);
}

/** Lo que está haciendo, en una línea corta. @param {Progress} p @param {Translate} t */
function phaseText(p, t) {
  if (p.phase === "local") return t("reading this folder: {0} files", number(p.done));
  if (p.phase === "remote") return t("reading the server: {0} items", number(p.done));
  if (p.phase === "compare") return t("comparing {0} of {1}", number(p.done), number(p.total));
  if (p.kind === "upload") return t("uploading {0} of {1}", number(p.done), number(p.total));
  if (p.kind === "download") return t("downloading {0} of {1}", number(p.done), number(p.total));
  if (p.kind === "delete") return t("deleting {0} of {1}", number(p.done), number(p.total));
  return t("{0} of {1}", number(p.done), number(p.total));
}

/**
 * El avance en palabras: `line` (corta: el panel y la barra), `details` (las líneas de la ventana flotante: lo que
 * hace, el archivo, desde hace cuánto y cuánto queda) y `counter` («120/2.000», o «» si no se sabe el total).
 * @param {Progress} p @param {number} now @param {Translate} t
 */
function describeProgress(p, now, t) {
  const line = phaseText(p, t);
  const details = [line];
  if (p.path) details.push(p.path);
  const left = remaining(p, now);
  const since = t("for {0}", duration((now - p.started) / 1000, t));
  details.push(left === null ? since : `${since} · ${t("about {0} left", duration(left, t))}`);
  const counter = p.total && (p.phase === "apply" || p.phase === "compare") ? `${number(p.done)}/${number(p.total)}` : "";
  return { line, details, counter };
}

module.exports = { describeProgress, duration, remaining, ETA_MIN_DONE, ETA_MIN_SECONDS };
