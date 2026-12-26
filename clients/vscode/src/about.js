// @ts-check
"use strict";
// «Acerca de…»: qué versión de la extensión y de VS Code hay, para saberlo de un vistazo y para contar un problema.
const os = require("os");
const vscode = require("vscode");
const t = vscode.l10n.t;
const common = require("./common");

/** La versión de la extensión (la de su `package.json`); vacía si VS Code no la dice. @returns {string} */
function version() {
  const extension = common.ctx && common.ctx.extension;
  return (extension && extension.packageJSON && extension.packageJSON.version) || "";
}

/** Las versiones y el sistema, en una línea (también la primera del registro). */
function versions() {
  return `StorageWeb ${version() || "?"} · VS Code ${vscode.version} · ${process.platform} ${os.release()} · Node ${process.version}`;
}

/** «Acerca de…»: una ventana con las versiones, que se pueden copiar. */
async function aboutCommand() {
  const copy = t("Copy");
  const answer = await vscode.window.showInformationMessage(t("StorageWeb for VS Code, version {0}", version() || "?"), { modal: true, detail: [
    `VS Code ${vscode.version}`, `${t("System")}: ${process.platform} ${os.release()}`].join("\n") }, copy);
  if (answer === copy) await vscode.env.clipboard.writeText(versions());
}

exports.aboutCommand = aboutCommand;
exports.version = version;
exports.versions = versions;
