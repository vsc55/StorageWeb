// Las directivas de la organización (src/policy.js): leer el registro y el archivo, validar con la forma del
// package.json (la única fuente) y las plantillas de Windows generadas al día.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const policy = require("../src/policy");
const templates = require("../tools/policy-templates");

const root = path.join(__dirname, "..");
const manifest = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"));
/** Los ajustes del package.json, de todas sus categorías: ajuste completo → su forma. */
const PROPERTIES = Object.assign({}, ...[].concat(manifest.contributes.configuration).map((c) => c.properties || {}));

/** Lo que escribe `reg export` (UTF-16 con BOM), tal cual salió en Windows 10 con una clave de prueba. */
const EXPORT = [
  "\uFEFFWindows Registry Editor Version 5.00",
  "",
  "[HKEY_LOCAL_MACHINE\\Software\\Policies\\StorageWeb\\VSCode]",
  "\"LogLevel\"=\"debug\"",
  "\"Texto\"=\"Almacén ñ € 日本\"",
  "\"AutoSync\"=dword:00000000",
  "\"PollSeconds\"=hex(b):2c,01,00,00,00,00,00,00",
  "\"Exclude\"=hex(7):2a,00,2e,00,6c,00,6f,00,67,00,00,00,64,00,69,00,73,00,74,00,2f,00,\\",
  "  00,00,00,00",
  "\"LogFile\"=hex(2):25,00,55,00,53,00,45,00,52,00,50,00,52,00,4f,00,46,00,49,00,4c,\\",
  "  00,45,00,25,00,5c,00,73,00,77,00,2e,00,6c,00,6f,00,67,00,00,00",
  "\"Raro \\\"x\\\"\\\\y\"=\"a \\\"b\\\" \\\\c\"",
  "\"Binario\"=hex:01,02",
  "",
  "[HKEY_LOCAL_MACHINE\\Software\\Policies\\StorageWeb\\VSCode\\Sub]",
  "\"LogLevel\"=\"trace\"",
  "",
].join("\r\n");

test("reg export: cada tipo de valor, las líneas partidas, las comillas y sin las subclaves", () => {
  assert.deepEqual(policy.parseRegExport(EXPORT), {
    LogLevel: "debug",
    Texto: "Almacén ñ € 日本",
    AutoSync: 0,
    PollSeconds: 300,
    Exclude: ["*.log", "dist/"],
    LogFile: "%USERPROFILE%\\sw.log",
    'Raro "x"\\y': 'a "b" \\c',
  });
});

test("cada ajuste del package.json es una directiva con su forma (salvo la vinculación de la carpeta)", () => {
  const settings = Object.keys(PROPERTIES).map((k) => k.slice("storageweb.".length));
  for (const key of settings) {
    const def = policy.POLICIES.find((p) => p.setting === key);
    if (policy.NOT_POLICIES.includes(key)) {
      assert.equal(def, undefined, key);
      continue;
    }
    assert.ok(def, `${key} sin directiva`);
    assert.deepEqual(def.schema, PROPERTIES[`storageweb.${key}`], key);
  }
  const names = policy.POLICIES.map((p) => p.name.toLowerCase());
  assert.equal(new Set(names).size, names.length, "nombres repetidos");
});

test("valores: se comprueban con la forma del package.json; manda el equipo; lo que no vale se ignora y se dice", () => {
  const p = policy.Policies.from([
    { source: "HKLM", values: { loglevel: "DEBUG", PollSeconds: 5, Exclude: ["a/", "b/"], ConflictWinner: "otro", Raro: 1 } },
    { source: "HKCU", values: { LogLevel: "trace", PollSeconds: 120, AutoSync: 0, ConflictWinner: "server", LogFile: "%NO_EXISTE_SW%\\x.log" } },
  ]);
  assert.equal(p.setting("logLevel"), "debug");                 // el del equipo, aunque la persona fije otro
  assert.equal(p.sourceOf("logLevel"), "HKLM");
  assert.equal(p.setting("pollSeconds"), 120);                  // el del equipo no valía (mínimo 15): el de la persona
  assert.equal(p.setting("conflictWinner"), "server");
  assert.equal(p.setting("autoSync"), false);
  assert.equal(p.setting("logFile"), "%NO_EXISTE_SW%\\x.log");  // una variable que no existe se queda
  assert.deepEqual(p.effective("exclude", ["c/"]), ["a/", "b/", "c/"]);  // las listas se suman
  assert.equal(p.effective("useGitignore", false), false);      // sin directiva, el de la persona
  assert.deepEqual(p.problems.map((x) => x.name).sort(), ["ConflictWinner", "PollSeconds", "Raro"]);
  assert.match(p.problems.find((x) => x.name === "PollSeconds").problem, /minimum is 15/);
  assert.equal(policy.expandEnv("%HOME_SW%\\a", { home_sw: "C:\\Users\\ana" }), "C:\\Users\\ana\\a");
});

test("servidores: los de la organización, los permitidos y el HTTPS", () => {
  const p = policy.Policies.from([{ source: "HKLM", values: {
    Servers: ["https://archivos.empresa.es/  Archivos de la empresa", "http://pruebas.local:8080"],
    AllowedServers: "[\"*.empresa.es\", \"https://otra.es/sw\", \"nas:8443\"]",
    AllowInsecureServers: 0,
  } }]);
  assert.deepEqual(p.servers(), [{ url: "https://archivos.empresa.es", label: "Archivos de la empresa" },
    { url: "http://pruebas.local:8080", label: "" }]);
  for (const [url, ok] of [
    ["https://a.empresa.es", true], ["https://empresa.es", false], ["https://otra.es/sw", true],
    ["https://otra.es/sw/x", true], ["https://otra.es/swx", false], ["https://otra.es", false],
    ["https://nas:8443", true], ["https://nas", false], ["http://pruebas.local:8080", true], ["https://x.es", false],
  ]) assert.equal(p.serverAllowed(url), ok, url);
  assert.equal(p.insecureAllowed(), false);
  assert.ok(new policy.Policies().serverAllowed("https://cualquiera.es"));
  assert.match(policy.Policies.from([{ source: "f", values: { Servers: ["ftp://x"] } }]).problems[0].problem, /not an http/);
});

test("formas de entrar: las que no se permiten; las tres prohibidas no se aplican", () => {
  const some = policy.Policies.from([{ source: "HKLM", values: { SignInToken: 0, SignInBrowser: "false" } }]);
  assert.deepEqual(["windows", "browser", "token"].map((m) => some.signIn(m)), [true, false, false]);
  const none = policy.Policies.from([{ source: "HKLM", values: { SignInToken: 0, SignInBrowser: 0, SignInWindows: 0 } }]);
  assert.deepEqual(["windows", "browser", "token"].map((m) => none.signIn(m)), [true, true, true]);
  assert.equal(none.problems.length, 3);
});

test("read: el registro (HKLM manda) sin dejar archivos, y el archivo JSON de macOS y Linux", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sw-policy-"));
  try {
    const run = async (_cmd, args) => {
      const [, key, file] = args;
      if (key.startsWith("HKCU")) throw new Error("not found");  // la clave no existe
      fs.writeFileSync(file, Buffer.from(EXPORT, "utf16le"));
    };
    const win = await policy.read({ dir, platform: "win32", run });
    assert.equal(win.setting("logLevel"), "debug");
    assert.equal(win.sourceOf("logLevel"), `HKLM\\${policy.REGISTRY_KEY}`);
    assert.deepEqual(fs.readdirSync(dir), [], "las exportaciones se borran");

    const file = path.join(dir, "vscode-policy.json");
    assert.ok((await policy.read({ dir, platform: "linux", file })).empty, "sin archivo, ninguna");
    fs.writeFileSync(file, JSON.stringify({ LogLevel: "warn", AllowedServers: ["*.empresa.es"] }));
    const linux = await policy.read({ dir, platform: "linux", file });
    assert.equal(linux.setting("logLevel"), "warn");
    assert.equal(linux.serverAllowed("https://otro.es"), false);
    fs.writeFileSync(file, "{ roto");
    assert.match((await policy.read({ dir, platform: "darwin", file })).problems[0].problem, /not valid JSON/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("los textos de las directivas: un título para cada una, en inglés y en español, y ninguno de más", () => {
  const files = ["policies.nls.json", "policies.nls.es.json"]
    .map((f) => JSON.parse(fs.readFileSync(path.join(root, "policies", f), "utf8")));
  const general = ["templates.description", "category.storageweb", "category.vscode", "category.servers", "supported", "setting", "settingList", "values"];
  const wanted = new Set([...general, ...policy.POLICIES.map((p) => p.name),
    ...policy.POLICIES.filter((p) => !p.setting).map((p) => `${p.name}.description`)]);
  for (const nls of files) {
    assert.deepEqual([...wanted].filter((k) => !(k in nls)), [], "faltan");
    assert.deepEqual(Object.keys(nls).filter((k) => !wanted.has(k)), [], "sobran");
  }
});

test("las plantillas de Windows están al día (node tools/policy-templates.js) y se refieren solo a lo que existe", () => {
  assert.deepEqual(templates.stale(), []);
  const files = templates.render();
  const admx = files["policies/storageweb.admx"];
  const strings = new Set([...admx.matchAll(/\$\(string\.(\w+)\)/g)].map((m) => m[1]));
  const presentations = new Set([...admx.matchAll(/\$\(presentation\.(\w+)\)/g)].map((m) => m[1]));
  for (const lang of Object.keys(templates.LANGUAGES)) {
    const adml = files[`policies/${lang}/storageweb.adml`];
    const ids = new Set([...adml.matchAll(/<string id="(\w+)">/g)].map((m) => m[1]));
    assert.deepEqual([...strings].filter((s) => !ids.has(s)), [], `${lang}: textos que faltan`);
    const shown = new Set([...adml.matchAll(/<presentation id="(\w+)">/g)].map((m) => m[1]));
    assert.deepEqual([...presentations].sort(), [...shown].sort(), lang);
  }
  for (const def of policy.POLICIES) assert.match(admx, new RegExp(`policy name="${def.name}"`), def.name);
});

test("lo que propone u obliga un servidor: solo los ajustes de cada carpeta (ámbito resource), comprobados; quién manda", () => {
  const scoped = Object.entries(PROPERTIES)
    .filter(([key, s]) => s.scope === "resource" && !policy.NOT_POLICIES.includes(key.slice("storageweb.".length)))
    .map(([key]) => key.slice("storageweb.".length));
  assert.deepEqual(policy.SERVER_SETTINGS.map((p) => p.setting), scoped);
  assert.ok(!scoped.includes("logFile") && !scoped.includes("logLevel"));
  const { layer, problems } = policy.serverLayer(
    { pollSeconds: 120, exclude: ["*.tmp"], logFile: "C:\\x.log", conflictWinner: "nadie", autoSync: true },
    { autoSync: false, confirmDeletesOver: 5, AllowedServers: ["*"] });
  assert.deepEqual(layer, { proposed: { pollSeconds: 120, exclude: ["*.tmp"] },          // obligado gana a propuesto
    required: { autoSync: false, confirmDeletesOver: 5 } });
  assert.equal(problems.length, 3);
  assert.deepEqual(policy.serverLayer("no", null).layer, { proposed: {}, required: {} });
  const none = new policy.Policies();
  // Lo que propone: el valor de serie (sin poner nada, vale el suyo); lo que pone la persona, sobre él
  assert.equal(none.effective("pollSeconds", 60, layer, false), 120);
  assert.equal(none.effective("pollSeconds", 45, layer, true), 45);
  // Lo que obliga: sobre lo de la persona
  assert.equal(none.effective("confirmDeletesOver", 50, layer, true), 5);
  assert.equal(none.effective("autoSync", true, layer, true), false);
  // Las listas: las obligadas se suman; las propuestas, solo si la persona no tiene las suyas
  assert.deepEqual(none.effective("exclude", [], layer, false), ["*.tmp"]);
  assert.deepEqual(none.effective("exclude", ["mio/"], layer, true), ["mio/"]);
  const both = policy.serverLayer({}, { exclude: ["dist/"] }).layer;
  assert.deepEqual(none.effective("exclude", ["mio/"], both, true), ["dist/", "mio/"]);
  // La organización, sobre todo
  const org = policy.Policies.from([{ source: "HKLM", values: { ConfirmDeletesOver: 300, Exclude: ["empresa/"] } }]);
  assert.equal(org.effective("confirmDeletesOver", 30, layer, true), 300);
  assert.deepEqual(org.effective("exclude", ["mio/"], both, true), ["empresa/", "dist/", "mio/"]);
});
