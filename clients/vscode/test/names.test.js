// Un nombre por cosa (docs/desarrollo): los que ya se cambiaron no vuelven al código de la extensión.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const SRC = path.join(__dirname, "..", "src");
/** @type {[RegExp, string][]} lo que no se escribe → cómo se llama */
const OLD = [
  [/\bprofiles?\b(?! →)/, "connection"], [/\bServer(Profile|Store)\b/, "Connection, ConnectionStore"],
  [/\bbind(ing)?\b(?!\()/, "link, folderLink"], [/\b(link|who|info)\.server\b/, "serverUrl"],
  [/\bremoteRoot\b/, "remoteFolder"], [/"storageweb\.remoteFolder"|"remote_folder"/, "rootKey, remotePath"], [/\b(maxDeletes|maxConflicts|uploadCopies)\b/, "el nombre de su ajuste"],
  [/\bfunction describe\(/, "describeError, describeProgress…"], [/\bsignOut\b/, "forgetToken"],
  [/\b(layer|said)\.(defaults|locked)\b/, "proposed, required"], [/"storageweb\.(connection|server)"/, "connectionId, serverId"],
];

test("los nombres de antes no vuelven", () => {
  const found = [];
  for (const name of fs.readdirSync(SRC).filter((f) => f.endsWith(".js"))) {
    fs.readFileSync(path.join(SRC, name), "utf8").split("\n").forEach((line, i) => {
      if (/\bt\("|\/profile#/.test(line)) return;                          // textos para la persona y direcciones de la web
      for (const [old, now] of OLD) if (old.test(line)) found.push(`${name}:${i + 1} ${old} → ${now}`);
    });
  }
  assert.deepEqual(found, []);
});
