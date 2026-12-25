// El registro en un archivo (src/log-file.js): sin VS Code
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const { LogFile, expand } = require("../src/log-file");

/** Una carpeta temporal que se borra al acabar, pase lo que pase. @param {(dir: string) => Promise<void>} fn */
async function inTemp(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sw-logfile-"));
  try {
    await fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test("las líneas se juntan y se añaden al archivo (y a su carpeta, si no existe)", () => inTemp(async (dir) => {
  const file = path.join(dir, "sub", "storageweb.log");
  const log = new LogFile(file);
  log.write("uno");
  log.write("dos");
  assert.equal(fs.existsSync(file), false, "aún no: se escribe por tandas");
  await log.flush();
  log.write("tres");
  await log.flush();
  assert.equal(fs.readFileSync(file, "utf8"), "uno\ndos\ntres\n");
}));

test("al pasar del tamaño, el archivo pasa a <nombre>.1 y se empieza otro", () => inTemp(async (dir) => {
  const file = path.join(dir, "storageweb.log");
  const log = new LogFile(file, { maxBytes: 20 });
  log.write("0123456789");
  await log.flush();
  log.write("abcdefghij");                       // 11 + 11 > 20: el primero pasa a .1
  await log.flush();
  assert.equal(fs.readFileSync(`${file}.1`, "utf8"), "0123456789\n");
  assert.equal(fs.readFileSync(file, "utf8"), "abcdefghij\n");
}));

test("si no se puede escribir, se avisa una vez (no en cada tanda)", () => inTemp(async (dir) => {
  const blocker = path.join(dir, "soy-un-archivo");
  fs.writeFileSync(blocker, "x");
  const errors = [];
  const log = new LogFile(path.join(blocker, "storageweb.log"), { onError: (m) => errors.push(m) });
  for (let i = 0; i < 3; i++) {
    log.write(`línea ${i}`);
    await log.flush();
  }
  assert.equal(errors.length, 1);
}));

test("la ruta: ~ es la carpeta personal y vacía es «sin archivo»", () => {
  assert.equal(expand(""), "");
  assert.equal(expand("  "), "");
  assert.equal(expand("~/logs/sw.log"), path.join(os.homedir(), "logs", "sw.log"));
  assert.equal(expand(path.join(os.tmpdir(), "a.log")), path.join(os.tmpdir(), "a.log"));
});
