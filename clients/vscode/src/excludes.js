// @ts-check
"use strict";
// Qué no se sincroniza: las exclusiones de serie y el .storagewebignore de cada carpeta.
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");
const { DEFAULT_EXCLUDES, excluder, ignorePatterns } = require("./glob");
const t = vscode.l10n.t;
const common = require("./common");
const linking = require("./link");
const startup = require("./startup");

/**
 * Lo que no se sincroniza en una carpeta: lo de siempre (.git, node_modules, .venv…), `storageweb.exclude` (con lo
 * que añada la organización, policy.js), el `.storagewebignore` de la carpeta y, si `storageweb.useGitignore`, su
 * `.gitignore`.
 * @param {vscode.WorkspaceFolder} folder
 */
function exclusions(folder) {
  const cfg = common.config(folder.uri);
  const patterns = [...DEFAULT_EXCLUDES, ".vscode/settings.json", ...(cfg.get("exclude") || [])];
  const files = [common.IGNORE_FILE, ...(cfg.get("useGitignore") !== false ? [".gitignore"] : [])];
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
      common.log(t("{0}: in {1}, lines with «!» are not supported and are ignored: {2}", folder.name, name,
        parsed.unsupported.join(", ")));
    }
  }
  return excluder(patterns);
}

/** El `.storagewebignore` de la carpeta, creándolo con una explicación si no existe. @param {vscode.WorkspaceFolder} folder */
async function ignoreFile(folder) {
  const uri = vscode.Uri.joinPath(folder.uri, common.IGNORE_FILE);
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
    if (!rel || rel.startsWith("..") || rel === common.IGNORE_FILE) continue;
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
        lines.map((l) => l.replace(/^\//, "")).join(", "), common.IGNORE_FILE));
    if (common.running.has(folder.uri.toString())) await startup.startFolder(folder);
  }
}

/** Abrir el `.storagewebignore` de una carpeta (creándolo si hace falta). */
async function editExcludesCommand(/** @type {any} */ given) {
  const folder = await linking.pickFolder(given);
  if (!folder) return;
  await vscode.window.showTextDocument(await ignoreFile(folder));
}

// Cada nombre en el objeto de exports (sin reasignarlo): así funciona aunque dos piezas se requieran entre sí
exports.addToIgnoreFile = addToIgnoreFile;
exports.editExcludesCommand = editExcludesCommand;
exports.excludeCommand = excludeCommand;
exports.exclusions = exclusions;
