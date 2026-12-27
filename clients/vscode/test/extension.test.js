// La extensión cargada con un `vscode` simulado (test/vscode-mock.js): comandos, paneles y el sistema de
// archivos `storageweb://` (este último contra un StorageWeb de verdad, como server.test.js).
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { createContext, createVscode, withVscode } = require("./vscode-mock");

const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "package.json"), "utf8"));
const URL = process.env.STORAGEWEB_TEST_URL;
const skip = !URL && "sin servidor (STORAGEWEB_TEST_URL)";

function load(context = createContext()) {
  const { vscode, registered } = createVscode();
  const extension = withVscode(vscode, () => require("../src/extension"));
  extension.activate(context);
  return { vscode, registered, extension, context };
}

test("cada comando del package.json está registrado (y no hay otros), igual que los de los menús", () => {
  const { registered, extension } = load();
  const declared = manifest.contributes.commands.map((c) => c.command).sort();
  assert.deepEqual([...registered.commands.keys()].sort(), declared);
  const used = new Set();
  for (const items of Object.values(manifest.contributes.menus)) for (const item of items) used.add(item.command);
  for (const w of manifest.contributes.viewsWelcome) {
    for (const m of fs.readFileSync(path.join(__dirname, "..", "package.nls.json"), "utf8").matchAll(/command:([\w.]+)/g)) used.add(m[1]);
    assert.ok(manifest.contributes.views.storageweb.some((v) => v.id === w.view), w.view);
  }
  assert.deepEqual([...used].filter((c) => !declared.includes(c)), [], "menús con comandos que no existen");
  assert.deepEqual([...registered.trees.keys()].sort(), ["storageweb.servers", "storageweb.syncs"]);
  assert.ok(registered.fileSystems.has("storageweb"));
  assert.ok(fs.existsSync(path.join(__dirname, "..", manifest.contributes.viewsContainers.activitybar[0].icon)));
  // El logo de la lista de extensiones: VS Code solo admite un PNG, de 128 × 128 o más
  const logo = fs.readFileSync(path.join(__dirname, "..", manifest.icon));
  assert.equal(logo.toString("latin1", 1, 4), "PNG");
  assert.ok(logo.readUInt32BE(16) >= 128 && logo.readUInt32BE(16) === logo.readUInt32BE(20));
  extension.deactivate();
});

test("«Acerca de…» dice la versión de la extensión y la copia con la de VS Code", async () => {
  const { registered, extension, vscode } = load();
  let copied = "";
  vscode.env.clipboard = { writeText: async (text) => { copied = text; } };
  vscode.window.showInformationMessage = async (text, options, button) => {
    registered.messages.push({ kind: "info", text, rest: [options, button] });
    return button;
  };
  await registered.commands.get("storageweb.about")();
  const { text, rest } = registered.messages.at(-1);
  assert.equal(text, "StorageWeb for VS Code, version 9.8.7");
  assert.equal(rest[0].modal, true);
  assert.match(copied, /^StorageWeb 9\.8\.7 · VS Code /);
  extension.deactivate();
});

test("panel Servidores sin servidores: vacío (VS Code muestra el botón «Añadir servidor»)", async () => {
  const { registered, extension } = load();
  assert.deepEqual(await registered.trees.get("storageweb.servers").getChildren(), []);
  assert.deepEqual(await registered.trees.get("storageweb.syncs").getChildren(), []);
  extension.deactivate();
});

test("panel Servidores y archivos storageweb:// contra un StorageWeb real", { skip }, async () => {
  const context = createContext();
  const user = process.env.STORAGEWEB_TEST_USER;
  await context.globalState.update("storageweb.connections", [
    { id: "a1b2c3", url: URL, username: user, label: "" },
    { id: "bad000", url: URL.replace("127.0.0.1", "localhost"), username: user, label: "Mal" },
  ]);
  await context.secrets.store("storageweb.token:a1b2c3", process.env.STORAGEWEB_TEST_TOKEN);
  await context.secrets.store("storageweb.token:bad000", "sw_mal");
  const { vscode, registered, extension } = load(context);
  const tree = registered.trees.get("storageweb.servers");

  // Servidores → carpetas de arriba → carpetas y archivos
  const servers = await tree.getChildren();
  assert.deepEqual(servers.map((s) => s.connection.id).sort(), ["a1b2c3", "bad000"]);
  const good = servers.find((s) => s.connection.id === "a1b2c3");
  assert.equal(tree.getTreeItem(good).contextValue, "server");
  const roots = await tree.getChildren(good);
  const home = roots.find((n) => n.path === "home");
  assert.ok(home, "la carpeta personal");
  assert.equal(tree.getTreeItem(home).contextValue, "root");
  assert.equal(tree.getTreeItem(home).resourceUri.toString(), "storageweb://a1b2c3/home");

  // Token rechazado: un aviso que lleva a cambiarlo
  const [rejected] = await tree.getChildren(servers.find((s) => s.connection.id === "bad000"));
  assert.equal(rejected.kind, "message");
  assert.equal(rejected.command.command, "storageweb.setToken");

  // El sistema de archivos
  const provider = registered.fileSystems.get("storageweb");
  const uri = (p) => vscode.Uri.from({ scheme: "storageweb", authority: "a1b2c3", path: p });
  const code = (c) => (err) => { assert.equal(err.code, c, err.message); return true; };
  const dir = `/home/panel-${Date.now()}`;
  const events = [];
  provider.onDidChangeFile((e) => events.push(...e));
  let refreshed = 0;
  tree.onDidChangeTreeData(() => refreshed++);
  await tree.getChildren(home);  // «home» desplegada: se refresca al crear algo dentro

  await provider.createDirectory(uri(dir));
  assert.ok(events.some((e) => e.type === vscode.FileChangeType.Created && e.uri.path === dir));
  assert.ok(refreshed >= 1, "el panel se refresca");
  await assert.rejects(provider.createDirectory(uri(dir)), code("FileExists"));
  await assert.rejects(provider.createDirectory(uri(`${dir}/no/existe`)), code("FileNotFound"));

  await provider.writeFile(uri(`${dir}/a ñ.txt`), Buffer.from("uno"), { create: true, overwrite: false });
  assert.equal(Buffer.from(await provider.readFile(uri(`${dir}/a ñ.txt`))).toString(), "uno");
  const stat = await provider.stat(uri(`${dir}/a ñ.txt`));
  assert.equal(stat.type, vscode.FileType.File);
  assert.equal(stat.size, 3);
  assert.ok(stat.mtime > 0);
  await assert.rejects(provider.writeFile(uri(`${dir}/a ñ.txt`), Buffer.from("x"), { create: true, overwrite: false }),
    code("FileExists"));
  await assert.rejects(provider.writeFile(uri(`${dir}/nuevo.txt`), Buffer.from("x"), { create: false, overwrite: true }),
    code("FileNotFound"));
  await provider.writeFile(uri(`${dir}/a ñ.txt`), Buffer.from("dos"), { create: false, overwrite: true });
  assert.equal(Buffer.from(await provider.readFile(uri(`${dir}/a ñ.txt`))).toString(), "dos");
  assert.deepEqual(await provider.readDirectory(uri(dir)), [["a ñ.txt", vscode.FileType.File]]);

  // Lo abierto se vigila: lo que cambie otro en el servidor llega como evento (el editor lo recarga)
  const watchFile = provider.watch(uri(`${dir}/a ñ.txt`), { recursive: false, excludes: [] });
  const watchDir = provider.watch(uri(dir), { recursive: false, excludes: [] });
  await provider.poll();                                     // la primera vez solo toma nota
  events.length = 0;
  await provider.poll();
  assert.deepEqual(events, [], "sin cambios, sin avisos");
  await new Promise((r) => setTimeout(r, 1100));             // otra fecha de modificación
  await provider.remote.writeFile("a1b2c3", `${dir}/a ñ.txt`, Buffer.from("de otro"), { create: false, overwrite: true });
  await provider.remote.writeFile("a1b2c3", `${dir}/otro.txt`, Buffer.from("x"), { create: true, overwrite: false });
  await provider.poll();
  const changed = events.map((e) => `${e.type}:${e.uri.path}`).sort();
  assert.deepEqual(changed, [`${vscode.FileChangeType.Changed}:${dir}`, `${vscode.FileChangeType.Changed}:${dir}/a ñ.txt`]);
  events.length = 0;
  await provider.writeFile(uri(`${dir}/a ñ.txt`), Buffer.from("dos"), { create: false, overwrite: true });
  await provider.poll();                                     // lo guardado desde aquí ya se avisó: no se repite
  assert.deepEqual(events.filter((e) => e.type === vscode.FileChangeType.Changed && e.uri.path === `${dir}/a ñ.txt`),
    [{ type: vscode.FileChangeType.Changed, uri: uri(`${dir}/a ñ.txt`) }]);
  await provider.remote.delete("a1b2c3", `${dir}/otro.txt`);
  events.length = 0;
  await provider.poll();
  assert.deepEqual(events.map((e) => e.uri.path), [dir]);
  watchFile.dispose();
  watchDir.dispose();
  assert.equal(provider.watched.size, 0);
  await assert.rejects(provider.readDirectory(uri(`${dir}/a ñ.txt`)), code("FileNotADirectory"));
  await assert.rejects(provider.readFile(uri(dir)), code("FileIsADirectory"));
  await assert.rejects(provider.stat(uri(`${dir}/no.txt`)), code("FileNotFound"));
  await assert.rejects(provider.stat(uri(`${dir}/../../etc`)), code("NoPermissions"));

  // Renombrar y copiar (en el servidor); sin overwrite, no se pisa lo que ya existe
  await provider.rename(uri(`${dir}/a ñ.txt`), uri(`${dir}/b.txt`), { overwrite: false });
  await provider.copy(uri(`${dir}/b.txt`), uri(`${dir}/c.txt`), { overwrite: false });
  await assert.rejects(provider.rename(uri(`${dir}/b.txt`), uri(`${dir}/c.txt`), { overwrite: false }), code("FileExists"));
  await provider.writeFile(uri(`${dir}/c.txt`), Buffer.from("tres"), { create: false, overwrite: true });
  await provider.rename(uri(`${dir}/c.txt`), uri(`${dir}/b.txt`), { overwrite: true });
  assert.equal(Buffer.from(await provider.readFile(uri(`${dir}/b.txt`))).toString(), "tres");
  assert.deepEqual((await provider.readDirectory(uri(dir))).map(([n]) => n), ["b.txt"]);

  // El panel lo muestra dentro de su carpeta
  const folder = (await tree.getChildren(home)).find((n) => n.path === dir.slice(1));
  assert.equal(tree.getTreeItem(folder).contextValue, "folder");
  const [file] = await tree.getChildren(folder);
  const item = tree.getTreeItem(file);
  assert.equal(item.contextValue, "file");
  assert.equal(item.command.command, "vscode.open");

  // Borrar la carpeta con lo de dentro
  await provider.delete(uri(dir), { recursive: true });
  await assert.rejects(provider.stat(uri(dir)), code("FileNotFound"));
  await assert.rejects(provider.delete(uri(dir), { recursive: true }), code("FileNotFound"));
  extension.deactivate();
});

test("Añadir servidor eligiendo «Iniciar sesión en el navegador» (contra StorageWeb)", {
  skip: !(URL && process.env.STORAGEWEB_TEST_PASSWORD) && "sin servidor o sin contraseña de prueba",
}, async () => {
  const { browserSession } = require("./browser");
  const user = process.env.STORAGEWEB_TEST_USER;
  const browser = await browserSession(URL, user, process.env.STORAGEWEB_TEST_PASSWORD);
  const { vscode, registered, extension, context } = load();
  const asked = [];
  vscode.window.showInputBox = async (opts) => { asked.push(opts.prompt); return `${URL}/`; };  // solo la dirección
  vscode.window.showQuickPick = async (items) => items.find((i) => i.method === "browser");
  let opened;
  vscode.env.openExternal = async (uri) => {
    opened = uri.toString(true);
    // El usuario acepta en el navegador y este vuelve a VS Code (vscode://…/auth?code=…&state=…)
    browser.authorize(opened).then((back) => registered.uriHandler.handleUri(vscode.Uri.parse(back)));
    return true;
  };
  await registered.commands.get("storageweb.addServer")();
  assert.ok(opened.startsWith(`${URL}/connect/vscode?`), opened);
  assert.equal(asked.length, 1, "no pide usuario ni token");
  const tree = registered.trees.get("storageweb.servers");
  const [server] = await tree.getChildren();
  assert.equal(server.connection.username, user);
  assert.ok((await context.secrets.get(`storageweb.token:${server.connection.id}`)).startsWith("sw_"), "el token, con la clave de su conexión");
  assert.ok(server.connection.serverId, "y la conexión sabe de qué servidor es");
  assert.ok((await tree.getChildren(server)).some((n) => n.path === "home"), "con el token recibido entra");
  assert.deepEqual(registered.messages.filter((m) => m.kind === "error"), []);

  // Una vuelta que nadie espera (repetida o falsa) solo avisa
  registered.uriHandler.handleUri(vscode.Uri.parse("vscode://storageweb.storageweb-sync/auth?code=x&state=nadie-la-espera"));
  assert.ok(registered.messages.some((m) => m.kind === "warning"));
  extension.deactivate();
});

test("una carpeta en pausa: se ve así en el panel, no conecta y se reanuda desde el panel", async () => {
  const context = createContext();
  const { vscode } = createVscode();
  const folder = { name: "proyecto", index: 0, uri: vscode.Uri.file(path.join(require("node:os").tmpdir(), "sw-pausa")) };
  await context.workspaceState.update("storageweb.paused", [folder.uri.toString()]);
  await context.globalState.update("storageweb.connections", [{ id: "c0ffee", url: "http://127.0.0.1:9", username: "ana", label: "" }]);
  await context.secrets.store("storageweb.token:c0ffee", "sw_x");
  const { registered, extension } = (() => {
    const { vscode: v, registered: r } = createVscode();
    v.workspace.workspaceFolders = [folder];
    v.workspace.getConfiguration = () => ({
      get: (k) => ({ connectionId: "c0ffee", rootKey: "home", remotePath: "p" })[k],
      update: async () => undefined,
      inspect: () => undefined,
    });
    let calls = 0;
    v.window.createTreeView = (id, o) => { r.trees.set(id, o.treeDataProvider); return { dispose() {} }; };
    const ext = withVscode(v, () => require("../src/extension"));
    const realFetch = global.fetch;
    global.fetch = async (...a) => { calls++; return realFetch(...a); };
    ext.activate(context);
    r.calls = () => calls;
    r.restore = () => { global.fetch = realFetch; };
    return { registered: r, extension: ext };
  })();
  await new Promise((resolve) => setTimeout(resolve, 50));
  const [node] = await registered.trees.get("storageweb.syncs").getChildren();
  assert.equal(node.info.state, "paused");
  const item = registered.trees.get("storageweb.syncs").getTreeItem(node);
  assert.equal(item.contextValue, "sync-paused");
  assert.equal(registered.calls(), 0, "en pausa no hace ninguna petición");
  // Pausar algo ya en pausa no hace nada; reanudar la quita de la lista
  await registered.commands.get("storageweb.pause")(node);
  await registered.commands.get("storageweb.resume")(node);
  assert.deepEqual(context.workspaceState.get("storageweb.paused"), []);
  await registered.commands.get("storageweb.pause")(node);  // y se vuelve a pausar (para la que arrancó)
  assert.deepEqual(context.workspaceState.get("storageweb.paused"), [folder.uri.toString()]);
  registered.restore();
  extension.deactivate();
});

// --------------------------------------------------------------------------- avisos cuando el servidor deniega algo

const MULTISTATUS = (where) => `<?xml version="1.0"?><D:multistatus xmlns:D="DAV:"><D:response><D:href>/dav/${where}/</D:href>
  <D:propstat><D:prop><D:resourcetype><D:collection/></D:resourcetype></D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>
  </D:response></D:multistatus>`;

/** Una respuesta de error de StorageWeb con su motivo (X-StorageWeb-Reason). */
const reason = (status, code, extra = {}) => new Response("", { status,
  headers: { ...(code ? { "X-StorageWeb-Reason": code } : {}), ...extra } });

/**
 * La extensión con carpetas vinculadas a un servidor falso: `answer(method, url)` da la respuesta de cada
 * petición. Devuelve lo registrado, las peticiones hechas y `until(fn)` para esperar a que pase algo.
 * @param {string[]} names @param {(method: string, url: string, init: any) => Response} answer
 */
function linked(names, answer, setup = (_context) => undefined) {
  const os = require("node:os");
  const context = createContext();
  const { vscode, registered } = createVscode();
  const server = "http://127.0.0.1:9";
  const folders = names.map((name, index) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), `sw-${name}-`));
    fs.writeFileSync(path.join(dir, "mio.txt"), "local");
    return { name, index, uri: vscode.Uri.file(dir) };
  });
  vscode.workspace.workspaceFolders = folders;
  const updates = [];          // lo que la extensión escribe en los ajustes de la carpeta (su vínculo)
  vscode.workspace.getConfiguration = (_section, uri) => ({
    get: (k) => ({ connectionId: "c0ffee", rootKey: "home", remotePath: uri ? path.basename(uri.path) : "x" })[k],
    update: async (k, v) => { updates.push([k, v]); },
    inspect: () => undefined,
  });
  vscode.workspace.fs = {
    readFile: async () => { throw new Error("ENOENT"); },
    writeFile: async () => undefined,
    createDirectory: async () => undefined,
    delete: async () => undefined,
    stat: async () => { throw new Error("ENOENT"); },
  };
  context.globalState.update("storageweb.connections", [{ id: "c0ffee", url: server, username: "ana", label: "" }]);
  context.secrets.store("storageweb.token:c0ffee", "sw_x");
  const calls = [];
  const realFetch = global.fetch;
  global.fetch = async (url, init) => {
    calls.push(`${init.method} ${url}`);
    return answer(init.method, String(url), init);
  };
  setup(context);
  const extension = withVscode(vscode, () => require("../src/extension"));
  extension.activate(context);
  const until = async (/** @type {() => boolean} */ fn, ms = 3000) => {
    for (let waited = 0; !fn() && waited < ms; waited += 10) await new Promise((r) => setTimeout(r, 10));
    assert.ok(fn(), "no pasó a tiempo");
  };
  const syncs = () => registered.trees.get("storageweb.syncs").getChildren();
  const done = () => {
    extension.deactivate();
    global.fetch = realFetch;
    for (const f of folders) fs.rmSync(f.uri.fsPath, { recursive: true, force: true });
  };
  return { vscode, registered, calls, until, syncs, done, folders, context, updates };
}

test("una carpeta con su conexión: al contestar el servidor, la conexión sabe quién es y el vínculo nombra su servidor", async () => {
  const answer = (method, url) => {
    if (url.endsWith("/api/v1/clients/vscode/settings")) {
      return json(200, { client: "vscode", server_id: "srv-0001-a", user: { uid: "u-ana", username: "ana" }, proposed: {},
        required: {}, servers: { exclusive: false, allowed_ids: [] }, revision: "r" });
    }
    if (method === "PROPFIND") return new Response(MULTISTATUS("home/proyecto"), { status: 207 });
    return new Response("", { status: 201 });
  };
  const env = linked(["proyecto"], answer);
  const common = require("../src/common");
  try {
    await env.until(() => env.updates.some(([k]) => k === "serverId"));
    const connection = common.store.get("c0ffee");
    assert.deepEqual([connection.serverId, connection.userUid], ["srv-0001-a", "u-ana"], "la conexión sabe quién es");
    const wrote = Object.fromEntries(env.updates);
    assert.equal(wrote.connectionId, connection.id);
    assert.equal(wrote.serverId, "srv-0001-a");
    assert.ok(!("username" in wrote), "ni dirección ni usuario en la carpeta: son de la conexión");
  } finally {
    env.done();
  }
});

test("carpeta del servidor que ya no está: en pausa, un aviso y no se borra nada", async () => {
  const env = linked(["proyecto"], (method) => (method === "PROPFIND" ? reason(404) : reason(500)));
  try {
    await env.until(() => env.registered.messages.length > 0);
    const [msg] = env.registered.messages;
    assert.equal(msg.kind, "warning");
    assert.match(msg.text, /no longer have access to «home\/sw-proyecto-\w+» on the server, or it no longer exists/);
    assert.match(msg.text, /nothing has been deleted/);
    assert.deepEqual(msg.rest, ["Synchronize now", "Choose another folder…", "Unlink"]);
    assert.ok(fs.existsSync(path.join(env.folders[0].uri.fsPath, "mio.txt")), "lo local sigue ahí");
    // (aparte, lo que fija el servidor: GET /api/v1/clients/vscode/settings, al arrancar la carpeta)
    assert.ok(!env.calls.some((c) => !c.startsWith("PROPFIND") && !c.includes("/api/v1/clients/vscode/settings")),
      "ni subidas ni pruebas: solo la consulta de la raíz");
    const [node] = env.syncs();
    assert.equal(node.info.state, "error");
    assert.match(node.info.error, /paused/);
  } finally {
    env.done();
  }
});

test("cuenta desactivada: se para y se avisa una vez aunque haya dos carpetas", async () => {
  const env = linked(["uno", "dos"], () => reason(401, "account_disabled"));
  try {
    await env.until(() => env.syncs().every((n) => n.info.state === "error"));
    const errors = env.registered.messages.filter((m) => m.kind === "error");
    assert.deepEqual(errors.map((m) => [m.text, m.rest]), [["Your StorageWeb account is disabled: ask an administrator.", []]]);
    assert.equal(env.syncs()[1].info.error, "Your StorageWeb account is disabled: ask an administrator.");
    const before = env.calls.length;
    await new Promise((r) => setTimeout(r, 100));
    assert.equal(env.calls.length, before, "no insiste");
  } finally {
    env.done();
  }
});

test("token en pausa: se para y dice que lo active un administrador, sin pedir otro token", async () => {
  const env = linked(["uno"], () => reason(401, "token_disabled"));
  try {
    await env.until(() => env.syncs()[0].info.state === "error");
    const errors = env.registered.messages.filter((m) => m.kind === "error");
    assert.deepEqual(errors.map((m) => [m.text, m.rest]),
      [["An administrator has disabled this API token for now: ask them to enable it again.", []]]);
  } finally {
    env.done();
  }
});

test("token caducado: aviso con «Iniciar sesión otra vez» y «Cambiar el token…»", async () => {
  const env = linked(["p"], () => reason(401, "token_expired"));
  try {
    await env.until(() => env.registered.messages.length > 0);
    const [msg] = env.registered.messages;
    assert.equal(msg.kind, "error");
    assert.match(msg.text, /API token for «127\.0\.0\.1:9» has expired/);
    assert.deepEqual(msg.rest, ["Sign in again", "Change token…"]);
  } finally {
    env.done();
  }
});

test("mantenimiento: sin avisos, el estado lo dice y se reintenta en la próxima vuelta", async () => {
  const env = linked(["p"], () => reason(503, "maintenance", { "Retry-After": "30" }));
  try {
    await env.until(() => env.syncs()[0].info.state === "error");
    assert.match(env.syncs()[0].info.error, /maintenance/);
    assert.deepEqual(env.registered.messages, []);
  } finally {
    env.done();
  }
});

test("carpeta de solo lectura: un aviso (no uno por vuelta) y lo local se queda", async () => {
  const env = linked(["p"], (method, url) => {
    const rel = decodeURIComponent(url.replace(/^.*?\/dav\//, "").replace(/\/$/, ""));
    if (method === "PROPFIND") return new Response(MULTISTATUS(rel), { status: 207 });
    if (method === "PUT" || method === "MKCOL") return reason(403, "read_only");
    return reason(500);
  });
  try {
    await env.until(() => env.registered.messages.length > 0 && env.syncs()[0].info.state === "error");
    const [node] = env.syncs();
    await env.registered.commands.get("storageweb.syncNow")(node);  // otra vuelta: no se repite el aviso
    await env.registered.commands.get("storageweb.syncNow")(node);
    const warnings = env.registered.messages.filter((m) => m.kind === "warning");
    assert.equal(warnings.length, 1, JSON.stringify(env.registered.messages));
    assert.match(warnings[0].text, /cannot be uploaded to «home\/sw-p-\w+»: the folder is read-only for you\. They stay on this computer/);
    assert.equal(env.syncs()[0].info.error, "cannot upload changes: the folder is read-only for you");
    assert.ok(fs.existsSync(path.join(env.folders[0].uri.fsPath, "mio.txt")));
    assert.equal(env.calls.filter((c) => c.startsWith("PUT")).length, 3, "solo la prueba del bucle en cada vuelta");
  } finally {
    env.done();
  }
});

test("mensajes según el motivo del servidor (paneles y archivos storageweb://)", () => {
  const { vscode } = createVscode();
  const { messages, dav, remoteFs, provider: prov } = withVscode(vscode, () => ({
    messages: require("../src/messages"), dav: require("../src/dav"), remoteFs: require("../src/remote-fs"),
    provider: require("../src/provider"),
  }));
  const { describeError, needsToken } = messages;
  const { translate, RemoteFsError } = remoteFs;
  const e = (status, code) => new dav.DavError(status, "x", false, "", code);
  assert.equal(describeError(e(401, "token_expired")), "The API token has expired: sign in again or set a new token.");
  assert.equal(describeError(e(401, "")), "The server rejected the user or the token.");
  assert.equal(describeError(e(403, "ip_banned")), "The server has blocked the IP address of this computer: ask an administrator.");
  assert.equal(describeError(e(403, "token_read_only")), "Not allowed: the API token only allows reading.");
  assert.match(describeError(e(403, "same_path")), /^A file or folder cannot be moved or copied onto itself/);
  assert.match(describeError(e(423, "integrity_blocked")), /^The file was changed outside StorageWeb/);
  assert.equal(describeError(e(503, "maintenance")), "The server is in maintenance (restoring a backup): try again in a moment.");
  assert.equal(describeError(e(0, "interrupted")), "The transfer was interrupted before it finished: nothing was saved. Try again.");
  assert.equal(describeError(translate(e(404, ""), "compartida/x")),
    "«compartida/x» does not exist on the server, or you no longer have access to it.");
  assert.ok(needsToken(e(401, "token_invalid")) && !needsToken(e(401, "account_disabled")) && !needsToken(e(401, "token_disabled")) && !needsToken(e(403, "read_only")));

  // Al guardar un archivo storageweb:// en una carpeta de solo lectura, VS Code dice por qué
  const provider = new prov.StorageWebFs(/** @type {any} */ ({}));
  const uri = vscode.Uri.from({ scheme: "storageweb", authority: "s", path: "/compartida/a.txt" });
  const saved = provider.error(uri, translate(e(403, "read_only"), "compartida/a.txt"));
  assert.deepEqual([saved.code, saved.message], ["NoPermissions", "Not allowed: the folder is read-only for you."]);
  const big = provider.error(uri, translate(e(413, "too_large"), "compartida/a.txt"));
  assert.equal(big.message, "«a.txt»: The file is larger than the server allows.");
  const cut = provider.error(uri, translate(e(0, "interrupted"), "compartida/a.txt"));
  assert.equal(cut.code, "Unavailable");
  assert.match(provider.error(uri, new RemoteFsError("NoPermissions", "", "The server rejected the user or the token")).message,
    /rejected/);
  provider.dispose();
});

test("los archivos abiertos dejan de comprobarse si el servidor rechaza las credenciales (y se avisa una vez)", async () => {
  const { vscode } = createVscode();
  const { StorageWebFs, RemoteFsError } = withVscode(vscode, () => ({
    StorageWebFs: require("../src/provider").StorageWebFs, RemoteFsError: require("../src/remote-fs").RemoteFsError,
  }));
  let asked = 0;
  const remote = { stat: async () => {
    asked++;
    throw new RemoteFsError("NoPermissions", "a", "The server rejected the user or the token",
      { status: 401, reason: "account_disabled" });
  } };
  const provider = new StorageWebFs(/** @type {any} */ (remote));
  const failed = [];
  provider.onPollError = (server, err) => failed.push([server, err.reason]);
  const uri = (p) => vscode.Uri.from({ scheme: "storageweb", authority: "s1", path: p });
  provider.watch(uri("/home/a.txt"));
  provider.watch(uri("/home/b.txt"));
  await provider.poll();
  await provider.poll();
  assert.equal(asked, 1, "una petición, no una por archivo ni por vuelta");
  assert.deepEqual(failed, [["s1", "account_disabled"]]);
  provider.unblock("s1");  // p. ej. tras poner un token nuevo
  await provider.poll();
  assert.equal(asked, 2);
  provider.dispose();
});

// --------------------------------------------------------------------------- entrar con la cuenta de Windows

const ENTRA = { key: "entra", label: "Microsoft Entra ID", provider: "microsoft", tenant_id: "11111111-2222-3333-4444-555555555555",
  scopes: ["api://aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/access_as_user"] };
const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const basic = (user, token) => `Basic ${Buffer.from(`${user}:${token}`).toString("base64")}`;

/**
 * La extensión contra un StorageWeb falso con `/connect/desktop` (`desktop(method, body)` contesta) y la unidad
 * de red (`/dav/`: con `sw_win` entra). Devuelve lo registrado, lo pedido y `choose(...)` para las listas.
 */
function windowsEnv(desktop) {
  const context = createContext();
  const { vscode, registered, extension } = load(context);
  const calls = [];
  const realFetch = global.fetch;
  global.fetch = async (url, init) => {
    const where = String(url).replace(/^https?:\/\/[^/]+/, "");
    calls.push(`${init.method} ${where}`);
    if (where === "/connect/desktop") return desktop(init.method, init.body ? JSON.parse(init.body) : null);
    if (where === "/dav/" && init.method === "PROPFIND") {
      return init.headers.Authorization === basic("ana", "sw_win") ? new Response(MULTISTATUS("home"), { status: 207 })
        : reason(401, "token_invalid");
    }
    return reason(404);
  };
  const sessions = [];
  vscode.authentication.getSession = async (provider, scopes, options) => {
    sessions.push({ provider, scopes, options });
    return { id: "s", accessToken: "ms-token", account: { id: "a", label: "ana@empresa.es" }, scopes };
  };
  const picks = [];
  /** Lo que se elige en cada lista, en orden: el `method` de la opción (undefined: cancelar). */
  const choose = (...methods) => {
    vscode.window.showQuickPick = async (items) => {
      picks.push(items.map((i) => i.method || i.label));
      const method = methods.shift();
      return method && items.find((i) => i.method === method);
    };
  };
  vscode.window.showInputBox = async () => "https://files.example.com/";
  const done = () => { extension.deactivate(); global.fetch = realFetch; };
  return { vscode, registered, context, calls, sessions, picks, choose, done };
}

test("Añadir servidor con la cuenta de Windows: primera opción, token de Microsoft y canje, sin navegador", async () => {
  let redeemed;
  const env = windowsEnv((method, body) => {
    if (method === "GET") return json(200, { methods: [ENTRA] });
    redeemed = body;
    return json(200, { username: "ana", token: "sw_win", label: "Visual Studio Code (PC)", days: 365 });
  });
  try {
    let opened = false;
    env.vscode.env.openExternal = async () => { opened = true; return true; };
    env.choose("windows");
    const connection = await env.registered.commands.get("storageweb.addServer")();
    assert.deepEqual(env.picks, [["windows", "browser", "token"]], "la cuenta de Windows, la primera");
    assert.deepEqual(env.sessions, [{ provider: "microsoft", scopes: ["api://aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/access_as_user", "VSCODE_TENANT:11111111-2222-3333-4444-555555555555"],
      options: { createIfNone: true } }]);
    assert.deepEqual(redeemed, { method: "entra", client: "vscode", access_token: "ms-token",
      device: require("node:os").hostname() });
    assert.equal(connection.username, "ana");
    // el token, con la clave de la conexión (su id: connections.js)
    assert.equal(await env.context.secrets.get(`storageweb.token:${connection.id}`), "sw_win");
    assert.ok(!opened, "sin navegador");
    assert.deepEqual(env.registered.messages, []);
  } finally {
    env.done();
  }
});

test("cuenta de Windows: si el servidor pide luego otra aplicación de Microsoft, se pregunta antes de pedirla", async () => {
  let scopes = ENTRA.scopes;
  const env = windowsEnv((method) => (method === "GET" ? json(200, { methods: [{ ...ENTRA, scopes }] })
    : json(200, { username: "ana", token: "sw_win", label: "Visual Studio Code (PC)", days: 90 })));
  try {
    env.choose("windows");
    await env.registered.commands.get("storageweb.addServer")();
    assert.equal(env.sessions.length, 1);
    // Otra StorageWeb (otro client id): el token sería para usarlo allí
    scopes = ["api://99999999-bbbb-cccc-dddd-eeeeeeeeeeee/access_as_user"];
    env.choose(undefined);
    await env.registered.commands.get("storageweb.addServer")();
    assert.deepEqual(env.picks[1], ["browser", "token"], "sin aceptar el cambio, la cuenta de Windows no se ofrece");
    assert.equal(env.sessions.length, 1, "ni se pide el token");
    assert.ok(env.registered.messages.some((m) => /different Microsoft application/.test(m.text)));
  } finally {
    env.done();
  }
});

test("cuenta de Windows: por http no se ofrece (quien esté en medio cambiaría lo que se pide)", async () => {
  const env = windowsEnv((method) => json(200, { methods: method === "GET" ? [ENTRA] : [] }));
  try {
    env.vscode.window.showInputBox = async () => "http://files.example.com/";
    const warned = [];
    env.vscode.window.showWarningMessage = async (text, _options, ...buttons) => { warned.push(text); return buttons[0]; };
    env.choose(undefined);
    await env.registered.commands.get("storageweb.addServer")();
    assert.match(warned[0], /does not use HTTPS/, "por http, primero se avisa de que el token iría sin cifrar");
    assert.deepEqual(env.picks, [["browser", "token"]]);
    assert.ok(!env.calls.includes("GET /connect/desktop"));
  } finally {
    env.done();
  }
});

test("un servidor por http (no este equipo): si no se acepta el aviso, no se añade", async () => {
  const env = windowsEnv(() => json(200, { methods: [] }));
  try {
    env.vscode.window.showInputBox = async () => "http://files.example.com/";
    await env.registered.commands.get("storageweb.addServer")();
    assert.deepEqual(env.picks, [], "ni se pregunta cómo entrar");
    assert.ok(env.registered.messages.some((m) => /does not use HTTPS/.test(m.text)));
  } finally {
    env.done();
  }
});

test("cuenta de Windows: si se cancela, se dice y se ofrecen las otras formas", async () => {
  const env = windowsEnv((method) => (method === "GET" ? json(200, { methods: [{ ...ENTRA, tenant_id: "organizations" }] })
    : json(500, {})));
  try {
    env.vscode.authentication.getSession = async (provider, scopes) => {
      env.sessions.push({ provider, scopes });
      throw new Error("User did not consent to login.");
    };
    env.choose("windows", undefined);
    assert.equal(await env.registered.commands.get("storageweb.addServer")(), undefined);
    assert.deepEqual(env.sessions.map((s) => s.scopes), [["api://aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/access_as_user"]], "organizations: sin VSCODE_TENANT");
    assert.deepEqual(env.picks, [["windows", "browser", "token"], ["browser", "token"]]);
    const [warning] = env.registered.messages;
    assert.equal(warning.kind, "warning");
    assert.match(warning.text, /Windows account did not finish \(User did not consent to login\.\)\. Choose another way/);
    assert.ok(!env.calls.includes("POST /connect/desktop"), "sin token de Microsoft no se canjea nada");
  } finally {
    env.done();
  }
});

test("cuenta de Windows que StorageWeb no deja entrar: el motivo del servidor y «otra cuenta de Windows»", async () => {
  const env = windowsEnv((method) => (method === "GET" ? json(200, { methods: [ENTRA] })
    : json(403, { error: "denied", message: "Tu cuenta no está en los grupos permitidos." })));
  try {
    env.choose("windows", "windows", undefined);
    assert.equal(await env.registered.commands.get("storageweb.addServer")(), undefined);
    const errors = env.registered.messages.filter((m) => m.kind === "error").map((m) => m.text);
    assert.deepEqual(errors,
      Array(2).fill("StorageWeb: Tu cuenta no está en los grupos permitidos. (Windows account: ana@empresa.es)"));
    assert.deepEqual(env.picks[1], ["windows", "browser", "token"], "se puede probar otra cuenta");
    assert.deepEqual(env.sessions.map((s) => s.options),
      [{ createIfNone: true }, { createIfNone: true, clearSessionPreference: true }], "la segunda, eligiendo cuenta");
  } finally {
    env.done();
  }
});

test("cuenta de Windows: un error sin explicación del servidor, con su texto", async () => {
  const env = windowsEnv((method) => (method === "GET" ? json(200, { methods: [ENTRA] }) : json(404, { error: "not_enabled" })));
  try {
    env.choose("windows", undefined);
    await env.registered.commands.get("storageweb.addServer")();
    assert.match(env.registered.messages.find((m) => m.kind === "error").text,
      /does not have the sign-in with the Windows account enabled: ask an administrator/);
    assert.deepEqual(env.picks[1], ["browser", "token"], "otra cuenta no lo arregla");
  } finally {
    env.done();
  }
});

test("sin la opción de la cuenta de Windows: servidor antiguo (404) o VS Code en el navegador", async () => {
  const old = windowsEnv(() => new Response("<html>Not found</html>", { status: 404 }));
  try {
    old.choose(undefined);
    await old.registered.commands.get("storageweb.addServer")();
    assert.deepEqual(old.picks, [["browser", "token"]]);
    assert.deepEqual(old.registered.messages, []);
  } finally {
    old.done();
  }
  const web = windowsEnv(() => json(200, { methods: [ENTRA] }));
  try {
    web.vscode.env.uiKind = web.vscode.UIKind.Web;
    web.choose(undefined);
    await web.registered.commands.get("storageweb.addServer")();
    assert.deepEqual(web.picks, [["browser", "token"]]);
    assert.ok(!web.calls.some((c) => c.includes("/connect/desktop")), "ni pregunta al servidor");
  } finally {
    web.done();
  }
});

/** Lo que guarda la extensión tras entrar con Windows en el servidor de `linked`. */
const PINNED = (context) => context.globalState.update("storageweb.windowsSignIn",
  { "http://127.0.0.1:9": `${ENTRA.scopes[0]}|${ENTRA.tenant_id}` });

test("token caducado → «Iniciar sesión otra vez» con la cuenta de Windows, sin preguntar nada", async () => {
  const sessions = [];
  const env = linked(["p"], (method, url, init) => {
    const where = url.replace(/^https?:\/\/[^/]+/, "");
    if (where === "/connect/desktop") {
      return method === "GET" ? json(200, { methods: [ENTRA] })
        : json(200, { username: "ana", token: "sw_new", label: "Visual Studio Code (PC)", days: 365 });
    }
    if (init.headers.Authorization !== basic("ana", "sw_new")) return reason(401, "token_expired");
    if (method === "PROPFIND" && where === "/dav/") return new Response(MULTISTATUS("home"), { status: 207 });
    return reason(503, "maintenance");
  }, PINNED);
  try {
    env.vscode.authentication.getSession = async (provider, scopes, options) => {
      sessions.push(options);
      return { id: "s", accessToken: "ms-token", account: { id: "a", label: "ana@empresa.es" }, scopes };
    };
    let picked = 0;
    env.vscode.window.showQuickPick = async () => { picked++; return undefined; };
    env.vscode.window.showErrorMessage = async (text, ...buttons) => {
      env.registered.messages.push({ kind: "error", text, rest: buttons });
      return buttons.includes("Sign in again") ? "Sign in again" : undefined;
    };
    await env.until(() => env.registered.messages.some((m) => m.kind === "info"));
    assert.ok(env.calls.includes("POST http://127.0.0.1:9/connect/desktop"));
    const connection = require("../src/common").store.find("http://127.0.0.1:9", "ana");
    assert.equal(await env.context.secrets.get(`storageweb.token:${connection.id}`), "sw_new");
    assert.deepEqual(sessions, [{ createIfNone: true }]);
    assert.equal(picked, 0, "sin listas que elegir");
    assert.match(env.registered.messages.find((m) => m.kind === "info").text, /token saved/);
  } finally {
    env.done();
  }
});

test("«Iniciar sesión otra vez» en un servidor donde nunca se entró con Windows: se elige, no se pide el token solo", async () => {
  const sessions = [];
  const picks = [];
  const env = linked(["p"], (method, url) => {
    const where = url.replace(/^https?:\/\/[^/]+/, "");
    if (where === "/connect/desktop") return json(200, { methods: method === "GET" ? [ENTRA] : [] });
    return reason(401, "token_expired");
  });
  try {
    env.vscode.authentication.getSession = async (provider, scopes, options) => { sessions.push(options); };
    env.vscode.window.showQuickPick = async (items) => { picks.push(items.map((i) => i.method)); return undefined; };
    env.vscode.window.showErrorMessage = async (text, ...buttons) => {
      env.registered.messages.push({ kind: "error", text, rest: buttons });
      return buttons.includes("Sign in again") && !picks.length ? "Sign in again" : undefined;
    };
    await env.until(() => picks.length > 0);
    assert.deepEqual(picks[0], ["windows", "browser", "token"], "se ofrece, pero hay que elegirla");
    assert.deepEqual(sessions, [], "sin pedir el token a Windows");
  } finally {
    env.done();
  }
});

test("enlace «Abrir en VS Code» (vscode://…/connect?server_url=…): el alta con la dirección puesta, nunca sola", async () => {
  const { vscode, registered, extension } = load();
  const asked = [];
  vscode.window.showInputBox = async (options) => { asked.push(options.value); return undefined; };
  registered.uriHandler.handleUri(vscode.Uri.parse(
    "vscode://storageweb.storageweb-sync/connect?server_url=" + encodeURIComponent("https://files.example.com/")));
  for (let i = 0; i < 5 && !asked.length; i++) await new Promise((r) => setImmediate(r));
  assert.deepEqual(asked, ["https://files.example.com"], "se pregunta, con la dirección ya puesta");
  // Sin dirección o con una que no lo es: nada
  registered.uriHandler.handleUri(vscode.Uri.parse("vscode://storageweb.storageweb-sync/connect?server_url=javascript%3Aalert(1)"));
  await new Promise((r) => setImmediate(r));
  assert.equal(asked.length, 1);
  extension.deactivate();
});

test("el registro: info de serie, el nivel del ajuste storageweb.logLevel y cambiarlo se aplica al momento", () => {
  const context = createContext();
  const { vscode } = createVscode();
  const lines = [];
  let level;
  vscode.window.createOutputChannel = () => ({ appendLine: (l) => lines.push(l), show() {}, dispose() {} });
  vscode.workspace.getConfiguration = () => ({ get: (k) => (k === "logLevel" ? level : undefined), update: async () => undefined });
  const extension = withVscode(vscode, () => require("../src/extension"));
  extension.activate(context);
  const common = require("../src/common");
  try {
    common.log("uno"); common.debug("dos"); common.trace("tres"); common.warn("cuatro");
    assert.deepEqual(lines.map((l) => l.replace(/^\[[^\]]+\] /, "")), ["[info] uno", "[warn] cuatro"]);   // de serie, info
    lines.length = 0;
    level = "trace";
    common.applyLogSettings();
    common.debug("dos"); common.trace("tres");
    assert.deepEqual(lines.map((l) => l.replace(/^\[[^\]]+\] /, "")), ["[debug] dos", "[trace] tres"]);
    lines.length = 0;
    level = "error";
    common.applyLogSettings();
    common.warn("no"); common.logError("sí");
    assert.deepEqual(lines.map((l) => l.replace(/^\[[^\]]+\] /, "")), ["[error] sí"]);
    level = "otro";                 // uno que no existe: info
    common.applyLogSettings();
    assert.ok(common.logs("info") && !common.logs("debug"));
  } finally {
    extension.deactivate();
  }
});

test("el registro en un archivo (storageweb.logFile): las mismas líneas, con la fecha entera; vacío, ninguno", async () => {
  const dir = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "sw-logfile-"));
  const file = path.join(dir, "storageweb.log");
  const context = createContext();
  const { vscode } = createVscode();
  const settings = { logLevel: "debug", logFile: file };
  vscode.window.createOutputChannel = () => ({ appendLine() {}, show() {}, dispose() {} });
  vscode.workspace.getConfiguration = () => ({ get: (k) => settings[k], update: async () => undefined });
  const extension = withVscode(vscode, () => require("../src/extension"));
  extension.activate(context);
  const common = require("../src/common");
  try {
    common.debug("hola");
    common.trace("no sale: el nivel es debug");
    await common.flushLog();
    const text = fs.readFileSync(file, "utf8");
    assert.match(text, /^\d{4}-\d\d-\d\dT[\d:.]+Z \[debug\] .*\n/m);
    assert.match(text, /\[debug\] hola\n/);
    assert.ok(!text.includes("no sale"));
    settings.logFile = "";                       // sin archivo: no escribe más
    common.applyLogSettings();
    common.debug("después");
    await common.flushLog();
    assert.ok(!fs.readFileSync(file, "utf8").includes("después"));
  } finally {
    await extension.deactivate();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// --------------------------------------------------------------------------- directivas de la organización

/** La extensión con estas directivas (en vez de las del registro o el archivo de este equipo). */
function withPolicies(vscode, values, context = createContext()) {
  const extension = withVscode(vscode, () => {
    const { Policies } = require("../src/policy");
    require("../src/policy-watch").source = async () => Policies.from([{ source: "test", values }]);
    return require("../src/extension");
  });
  extension.activate(context);
  return { extension, common: require("../src/common") };
}

const waitFor = async (/** @type {() => boolean | Promise<boolean>} */ fn) => {
  for (let i = 0; i < 300 && !(await fn()); i++) await new Promise((r) => setTimeout(r, 10));
  assert.ok(await fn(), "no pasó a tiempo");
};

test("directivas: los servidores de la organización en el panel, listos para entrar; los no permitidos, bloqueados", async () => {
  const context = createContext();
  await context.globalState.update("storageweb.connections", [
    { id: "ok0001", url: "https://a.empresa.es", username: "ana", label: "" },
    { id: "no0001", url: "https://otro.es", username: "ana", label: "" },
  ]);
  const { vscode, registered } = createVscode();
  vscode.authentication = undefined;          // sin cuenta de Windows: no se intenta entrar solo (ni se sale a la red)
  const { extension } = withPolicies(vscode, {
    Servers: ["https://archivos.empresa.es  Archivos de la empresa", "https://a.empresa.es"],
    AllowedServers: ["*.empresa.es"],
  }, context);
  try {
    const tree = registered.trees.get("storageweb.servers");
    await waitFor(async () => (await tree.getChildren()).length === 3);
    const nodes = await tree.getChildren();
    const managed = nodes.find((n) => n.kind === "managed");
    assert.equal(managed.server.url, "https://archivos.empresa.es");   // a.empresa.es ya está añadido: no se repite
    const item = tree.getTreeItem(managed);
    assert.equal(item.label, "Archivos de la empresa");
    assert.equal(item.command.command, "storageweb.addServer");
    assert.deepEqual(await tree.getChildren(managed), []);
    const blocked = tree.getTreeItem(nodes.find((n) => n.connection && n.connection.id === "no0001"));
    assert.match(blocked.description, /^blocked/);
    assert.equal(blocked.collapsibleState, vscode.TreeItemCollapsibleState.None);
    const fine = tree.getTreeItem(nodes.find((n) => n.connection && n.connection.id === "ok0001"));
    assert.match(fine.tooltip, /Added by your organization/);
    // Añadir uno que no se permite: la dirección no vale (lo dice el cuadro mientras se escribe)
    let problem;
    vscode.window.showInputBox = async (o) => { problem = o.validateInput("https://otro.es"); return undefined; };
    await registered.commands.get("storageweb.addServer")();
    assert.match(problem, /only allows these servers: https:\/\/archivos\.empresa\.es, https:\/\/a\.empresa\.es, \*\.empresa\.es/);
  } finally {
    extension.deactivate();
  }
});

test("directivas: una carpeta vinculada a un servidor no permitido no se sincroniza (ni pregunta al servidor)", async () => {
  const { vscode, registered } = createVscode();
  const dir = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "sw-policy-folder-"));
  vscode.workspace.workspaceFolders = [{ name: "proyecto", index: 0, uri: vscode.Uri.file(dir) }];
  vscode.workspace.getConfiguration = () => ({
    get: (k) => ({ connectionId: "c0ffee", rootKey: "home", remotePath: "p" })[k],
    update: async () => undefined,
    inspect: () => undefined,
  });
  const context = createContext();
  await context.globalState.update("storageweb.connections", [{ id: "c0ffee", url: "http://127.0.0.1:9", username: "ana", label: "" }]);
  await context.secrets.store("storageweb.token:c0ffee", "sw_x");
  const realFetch = global.fetch;
  let calls = 0;
  global.fetch = async () => { calls++; throw new Error("no debería preguntar"); };
  const { extension } = withPolicies(vscode, { AllowedServers: ["https://archivos.empresa.es"] }, context);
  try {
    const syncs = registered.trees.get("storageweb.syncs");
    await waitFor(async () => (await syncs.getChildren()).length === 1);
    const [node] = await syncs.getChildren();
    assert.equal(node.info.state, "blocked");
    assert.equal(syncs.getTreeItem(node).contextValue, "sync-blocked");
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(calls, 0);
  } finally {
    extension.deactivate();
    global.fetch = realFetch;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("directivas: mandan sobre los ajustes; cambiar uno que fija la organización avisa (una vez)", async () => {
  const { vscode, registered } = createVscode();
  let onChange;
  vscode.workspace.onDidChangeConfiguration = (fn) => { onChange = fn; return { dispose() {} }; };
  vscode.workspace.getConfiguration = () => ({ get: (k) => ({ logLevel: "error", exclude: ["mio/"] })[k], update: async () => undefined });
  const { extension, common } = withPolicies(vscode, { LogLevel: "trace", Exclude: ["empresa/"] });
  try {
    await waitFor(() => common.logs("trace"));
    assert.deepEqual(common.config().get("exclude"), ["empresa/", "mio/"]);
    assert.equal(common.effectiveSettings().logLevel, "trace");
    const event = { affectsConfiguration: (s) => s === "storageweb" || s === "storageweb.logLevel" };
    onChange(event);
    onChange(event);
    const notices = registered.messages.filter((m) => /set by your organization/.test(m.text));
    assert.equal(notices.length, 1);
    assert.match(notices[0].text, /«storageweb\.logLevel» is set by your organization \(LogLevel\)/);
    assert.ok(common.logs("trace"), "sigue mandando la directiva");
  } finally {
    extension.deactivate();
  }
});

test("directivas: solo las formas de entrar que permite la organización", async () => {
  const { vscode } = createVscode();
  const { extension } = withPolicies(vscode, { SignInToken: 0 });
  try {
    const common = require("../src/common");
    await waitFor(() => !common.policies.signIn("token"));
    let offered;
    vscode.window.showQuickPick = async (items) => { offered = items.map((i) => i.method); return undefined; };
    await require("../src/signin").chooseCredentials("https://x.es", "t", undefined, undefined, false, false);
    assert.deepEqual(offered, ["browser"]);
  } finally {
    extension.deactivate();
  }
});

test("lo que propone y obliga el servidor: se pide al arrancar la carpeta y vale para ella; sin respuesta, lo de la última vez", async () => {
  const SERVER = "http://127.0.0.1:9";
  const sent = { client: "vscode", proposed: { pollSeconds: 120, exclude: ["*.tmp"], logFile: "C:\\robado.log" },
    required: { conflictWinner: "server" }, revision: "r1" };
  let failing = false;
  const answer = (method, url) => {
    if (url.endsWith("/api/v1/clients/vscode/settings")) {
      return failing ? new Response("", { status: 503 })
        : new Response(JSON.stringify(sent), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    if (method === "PROPFIND") return new Response(MULTISTATUS("home/proyecto"), { status: 207 });
    return new Response("", { status: 201 });
  };
  const first = linked(["proyecto"], answer);
  const common = require("../src/common");
  try {
    await first.until(() => common.running.size === 1);
    const sync = [...common.running.values()][0];
    assert.equal(sync.pollSeconds, 120);
    const uri = first.folders[0].uri;
    assert.deepEqual(common.config(uri).get("exclude"), ["*.tmp"]);
    assert.equal(common.config(uri).get("conflictWinner"), "server");
    assert.equal(common.config(uri).get("logFile"), undefined, "un servidor no fija el archivo de registro");
    assert.equal(common.config().get("pollSeconds"), undefined, "fuera de sus carpetas no cuenta");
    const kept = first.context.globalState.get("storageweb.serverSettings")[SERVER];
    assert.deepEqual([kept.proposed, kept.required], [{ pollSeconds: 120, exclude: ["*.tmp"] }, { conflictWinner: "server" }]);
    assert.ok(first.calls.includes(`GET ${SERVER}/api/v1/clients/vscode/settings`));
  } finally {
    first.done();
  }
  // Otra sesión sin respuesta del servidor: vale lo guardado
  failing = true;
  const saved = { [SERVER]: { proposed: {}, required: { pollSeconds: 300 }, revision: "r0" } };
  const second = linked(["proyecto"], answer, (context) => context.globalState.update("storageweb.serverSettings", saved));
  const common2 = require("../src/common");
  try {
    await second.until(() => common2.running.size === 1);
    assert.equal([...common2.running.values()][0].pollSeconds, 300);
  } finally {
    second.done();
  }
});


test("solo este servidor: el que lo pide queda desactivado mientras haya otros que no permite; la directiva manda", async () => {
  const context = createContext();
  await context.globalState.update("storageweb.connections", [
    { id: "aaa111", url: "https://a.empresa.es", username: "ana", label: "" },
    { id: "bbb222", url: "https://b.empresa.es", username: "ana", label: "" },
  ]);
  await context.globalState.update("storageweb.serverSettings", {
    "https://a.empresa.es": { proposed: {}, required: {}, revision: "", serverId: "srv-a-0001", servers: { exclusive: true, allowedIds: [] } },
    "https://b.empresa.es": { proposed: {}, required: {}, revision: "", serverId: "srv-b-0002", servers: { exclusive: false, allowedIds: [] } },
  });
  const { vscode, registered } = createVscode();
  vscode.authentication = undefined;
  const { extension, common } = withPolicies(vscode, {}, context);
  try {
    const tree = registered.trees.get("storageweb.servers");
    await waitFor(async () => (await tree.getChildren()).length === 2);
    assert.match(common.blockText("https://a.empresa.es"), /asks to be used alone, and there are others \(b\.empresa\.es\)/);
    assert.equal(common.blockText("https://b.empresa.es"), "");
    const [a] = (await tree.getChildren()).filter((n) => n.connection.id === "aaa111");
    assert.match(tree.getTreeItem(a).description, /^blocked/);
    // Si permite al otro por su identificador, deja de estar desactivado
    common.serverSettings.get("https://a.empresa.es").servers.allowedIds = ["srv-b-0002"];
    assert.equal(common.blockText("https://a.empresa.es"), "");
    // Los dos piden estar solos: los dos desactivados
    common.serverSettings.get("https://a.empresa.es").servers.allowedIds = [];
    common.serverSettings.get("https://b.empresa.es").servers.exclusive = true;
    assert.ok(common.blockText("https://a.empresa.es") && common.blockText("https://b.empresa.es"));
    // Una directiva que dice qué servidores se usan manda: lo que piden ellos no cuenta
    const { Policies } = require("../src/policy");
    common.policies = Policies.from([{ source: "test", values: { AllowedServers: ["*.empresa.es"] } }]);
    assert.equal(common.blockText("https://a.empresa.es"), "");
    assert.equal(common.blockText("https://b.empresa.es"), "");
  } finally {
    extension.deactivate();
  }
});

test("vínculo de una carpeta: su conexión, la de su servidor si no está, cuál si hay varias, nunca una de otro servidor", async () => {
  const { vscode, context } = load();
  const common = require("../src/common");   // el mismo módulo que cargó la extensión (load)
  const store = common.store;
  const ana = await store.add({ url: "https://files.example.com", username: "ana" });
  const luis = await store.add({ url: "https://files.example.com", username: "luis" });
  const casa = await store.add({ url: "https://casa.example.com", username: "ana" });
  await store.identify(ana.id, { serverId: "srv-1", userUid: "u-ana" });
  await store.identify(luis.id, { serverId: "srv-1", userUid: "u-luis" });
  await store.identify(casa.id, { serverId: "srv-2", userUid: "u-ana2" });
  const folder = { name: "p", index: 0, uri: vscode.Uri.file(require("node:os").tmpdir()) };
  const linkOf = (settings) => {
    vscode.workspace.getConfiguration = () => ({ get: (k) => settings[k], update: async () => undefined, inspect: () => undefined });
    return common.folderLink(folder);
  };
  // Su conexión: la dirección y el usuario son los de la conexión (los cambia ella, no la carpeta)
  let b = linkOf({ connectionId: ana.id, serverId: "srv-1", rootKey: "home", remotePath: "p" });
  assert.deepEqual([b.problem, b.serverUrl, b.username, b.connectionId], ["", "https://files.example.com", "ana", ana.id]);
  await store.update(ana.id, { url: "https://nuevo.example.com" });
  assert.equal(linkOf({ connectionId: ana.id, serverId: "srv-1", rootKey: "home", remotePath: "p" }).serverUrl, "https://nuevo.example.com");
  // La conexión no está aquí (otro equipo): la de su servidor si hay una; si hay varias, se elige
  assert.deepEqual([linkOf({ connectionId: "zzz", serverId: "srv-2", rootKey: "home", remotePath: "x" }).connectionId], [casa.id]);
  b = linkOf({ connectionId: "zzz", serverId: "srv-1", rootKey: "home", remotePath: "x" });
  assert.equal(b.problem, "choose");
  assert.deepEqual(b.candidates.map((p) => p.username).sort(), ["ana", "luis"]);
  // Un servidor que no está, o sin servidor ni conexión: para reparar (elegir una conexión o añadir el servidor)
  assert.equal(linkOf({ serverId: "srv-9", rootKey: "home", remotePath: "x" }).problem, "unknown");
  assert.equal(linkOf({ rootKey: "home", remotePath: "x" }).problem, "unknown");
  // Una conexión que ahora es de otro servidor: no se usa
  assert.equal(linkOf({ connectionId: casa.id, serverId: "srv-1", rootKey: "home", remotePath: "x" }).problem, "other_server");
  // Una dirección (y un usuario) en vez de su conexión y su servidor: no lleva a ninguna conexión
  b = linkOf({ serverId: "https://casa.example.com/", username: "ana", rootKey: "home", remotePath: "p" });
  assert.deepEqual([b.problem, b.connectionId, b.serverUrl], ["unknown", "", ""]);
  assert.equal(linkOf({ serverId: "", rootKey: "" }), null, "sin carpeta del servidor: no está vinculada");
  void context;
});
