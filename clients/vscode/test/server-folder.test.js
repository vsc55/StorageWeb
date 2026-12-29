// Con qué carpeta del servidor sincroniza cada carpeta: se guarda por su clave (`home` o el uid), así que cambiar su
// dirección no la pierde, y se puede cambiar por otra del mismo servidor o de otro sin que se borre nada. La extensión
// entera (con el `vscode` simulado) contra servidores de mentira, y los archivos y los ajustes de verdad en disco.
"use strict";
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const { createContext, createVscode, withVscode } = require("./vscode-mock");

const TEAM = "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19", OTHER = "9d1f0b52-6a1e-4f0c-8b7a-2c5e4d3f1a00";
const FAR = "11111111-2222-4333-8444-555555555555";
const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const etag = (text) => crypto.createHash("sha1").update(text).digest("hex").slice(0, 12);

/** Un StorageWeb de mentira: sus carpetas `{key, address, users, files}` (la personal, una por persona). */
function fakeServer(id, roots) {
  const server = { id, roots, requests: [] };
  server.answer = (method, url, init) => {
    const user = Buffer.from(init.headers.Authorization.replace("Basic ", ""), "base64").toString().split(":")[0];
    const headers = { "X-StorageWeb-Server": id };
    if (url.pathname.startsWith("/api/v1/clients/")) return json(200, { client: "vscode", server_id: id, user: {}, proposed: {},
      required: {}, servers: { exclusive: false, allowed_ids: [] }, revision: "r" });
    server.requests.push(`${method} ${decodeURIComponent(url.pathname)}`);
    const [ref = "", ...inside] = decodeURIComponent(url.pathname).replace(/^\/dav\//, "").split("/").filter(Boolean);
    const mine = server.roots.filter((r) => r.users.includes(user));
    const entry = (href, dir, text, extra = "") => `<d:response><d:href>${encodeURI(href)}${dir ? "/" : ""}</d:href><d:propstat><d:prop>${
      dir ? "<d:resourcetype><d:collection/></d:resourcetype>" : `<d:resourcetype/><d:getcontentlength>${text.length}</d:getcontentlength><d:getetag>"${etag(text)}"</d:getetag>`
    }${extra}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>`;
    const multi = (/** @type {string[]} */ all) => new Response(`<d:multistatus xmlns:d="DAV:" xmlns:sw="urn:storageweb">${all.join("")}</d:multistatus>`, { status: 207, headers });
    if (!ref) return multi([entry("/dav", true), ...mine.map((r) => entry(`/dav/${r.address}`, true, "", `<sw:root-key>${r.key}</sw:root-key>`))]);
    const root = mine.find((r) => r.address === ref || r.key === ref);
    const rel = inside.join("/");
    if (!root) return new Response("", { status: 404, headers });
    const { files } = root;
    const isDir = !rel || [...files.keys()].some((f) => f.startsWith(`${rel}/`));
    if (method === "PROPFIND") {
      if (!isDir && !files.has(rel)) return new Response("", { status: 404, headers });
      const all = [entry(`/dav/${[ref, rel].filter(Boolean).join("/")}`, isDir, files.get(rel))];
      if (init.headers.Depth === "1") {
        const names = new Set([...files.keys()].filter((f) => !rel || f.startsWith(`${rel}/`)).map((f) => f.slice(rel ? rel.length + 1 : 0).split("/")[0]));
        for (const n of names) {
          const child = [rel, n].filter(Boolean).join("/");
          all.push(entry(`/dav/${ref}/${child}`, !files.has(child), files.get(child)));
        }
      } else if (init.headers.Depth === "infinity") {
        const below = new Set();
        for (const f of files.keys()) {
          if (rel && !f.startsWith(`${rel}/`)) continue;
          const parts = f.split("/");
          for (let i = rel ? inside.length + 1 : 1; i <= parts.length; i++) below.add(parts.slice(0, i).join("/"));
        }
        for (const child of below) all.push(entry(`/dav/${ref}/${child}`, !files.has(child), files.get(child)));
      }
      return multi(all);
    }
    if (method === "GET") return files.has(rel) ? new Response(files.get(rel), { status: 200, headers }) : new Response("", { status: 404, headers });
    if (method === "PUT") {
      files.set(rel, Buffer.from(init.body).toString());
      return new Response("", { status: 201, headers: { ...headers, ETag: `"${etag(files.get(rel))}"` } });
    }
    if (method === "DELETE") return new Response(null, { status: files.delete(rel) ? 204 : 404, headers });
    return new Response("", { status: 405, headers });
  };
  return server;
}

/**
 * La extensión con una carpeta vinculada (`settings`: su `.vscode/settings.json`) y las conexiones `connections` a los
 * servidores `servers` (host → servidor). `pick`/`say`: lo que elige la persona en cada lista y en cada pregunta.
 */
async function start({ servers, connections, settings, local = {} }) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "sw-folder-"));
  const dir = path.join(base, "proyecto");
  fs.mkdirSync(dir);
  for (const [rel, text] of Object.entries(local)) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), text);
  }
  const { vscode, registered } = createVscode();
  const folder = { name: "proyecto", index: 0, uri: vscode.Uri.file(dir) };
  const env = { dir, folder, settings, registered, vscode, writes: [], pick: [], say: [], asked: [], opened: [] };
  let onChange = (/** @type {any} */ _e) => undefined;
  vscode.workspace.workspaceFolders = [folder];
  vscode.workspace.onDidChangeConfiguration = (fn) => { onChange = fn; return { dispose() {} }; };
  vscode.workspace.getConfiguration = () => ({
    get: (k) => settings[k],
    update: async (k, v) => {
      env.writes.push([k, v]);
      if (v === undefined) delete settings[k]; else settings[k] = v;
      onChange({ affectsConfiguration: (s) => s === "storageweb" });      // VS Code avisa de cada escritura
    },
    inspect: (k) => ({ workspaceFolderValue: settings[k] }),
    toJSON: () => ({ ...settings }),
  });
  vscode.workspace.fs = {
    readFile: async (u) => fs.promises.readFile(u.fsPath), stat: async (u) => fs.promises.stat(u.fsPath),
    writeFile: async (u, data) => fs.promises.writeFile(u.fsPath, data),
    createDirectory: async (u) => { await fs.promises.mkdir(u.fsPath, { recursive: true }); },
    delete: async (u) => fs.promises.rm(u.fsPath),
  };
  vscode.window.showQuickPick = async (items) => {
    const wanted = env.pick.shift();
    const found = wanted && items.find((/** @type {any} */ i) => i.label.replace(/^\$\([\w-]+\) /, "") === wanted);
    assert.ok(!wanted || found, `no está «${wanted}» en ${items.map((/** @type {any} */ i) => i.label).join(", ")}`);
    return found || undefined;
  };
  vscode.window.showWarningMessage = async (text, ...rest) => {
    registered.messages.push({ kind: "warning", text, rest });
    if (!(rest[0] && rest[0].modal)) return undefined;
    env.asked.push(text);
    return env.say.shift();
  };
  vscode.env.openExternal = async (u) => { env.opened.push(u.toString(true)); return true; };
  const context = createContext();
  context.globalStorageUri = vscode.Uri.file(path.join(base, "estado"));
  await context.globalState.update("storageweb.connections", connections.map((c) => ({ label: "", ...c })));
  for (const c of connections) await context.secrets.store(`storageweb.token:${c.id}`, "sw_x");
  const realFetch = global.fetch;
  global.fetch = async (url, init) => {
    const u = new URL(String(url));
    return servers[u.host].answer(init.method, u, init);
  };
  const extension = withVscode(vscode, () => require("../src/extension"));
  const common = require("../src/common");
  extension.activate(context);
  env.tree = () => registered.trees.get("storageweb.syncs");
  env.node = () => env.tree().getChildren()[0];
  env.item = () => env.tree().getTreeItem(env.node());
  env.command = (/** @type {string} */ id, /** @type {any} */ arg) => registered.commands.get(`storageweb.${id}`)(arg);
  env.local = () => Object.fromEntries(fs.readdirSync(dir, { recursive: true, withFileTypes: true }).filter((e) => e.isFile())
    .map((e) => path.join(e.parentPath, e.name)).map((f) => [path.relative(dir, f).split(path.sep).join("/"), fs.readFileSync(f, "utf8")]));
  env.settled = async (state = "ok") => {
    for (let i = 0; i < 500 && env.node().info.state !== state; i++) await new Promise((r) => setTimeout(r, 10));
    assert.equal(env.node().info.state, state, env.node().info.error);
  };
  env.sync = async () => {
    const s = common.running.get(folder.uri.toString());
    await s.sync();
  };
  env.done = () => {
    extension.deactivate();
    global.fetch = realFetch;
    fs.rmSync(base, { recursive: true, force: true });
  };
  return env;
}

const files = (all) => new Map(Object.entries(all));
const ANA = { id: "c-ana", url: "https://uno.example.com", username: "ana", serverId: "srv-1" };
const LUIS = { id: "c-luis", url: "https://uno.example.com", username: "luis", serverId: "srv-1" };
const DOS = { id: "c-dos", url: "https://dos.example.com", username: "ana", serverId: "srv-2" };
const LINK = { connectionId: "c-ana", serverId: "srv-1", rootKey: TEAM, remotePath: "Codigo" };

function one() {
  return fakeServer("srv-1", [
    { key: "home", address: "home", users: ["ana"], files: files({ "p/de-ana.txt": "ana" }) },
    { key: "home", address: "home", users: ["luis"], files: files({ "p/de-luis.txt": "luis" }) },
    { key: TEAM, address: "compartido", users: ["ana", "luis"], files: files({ "Codigo/a.txt": "a", "Codigo/b.txt": "b", "Nuevo/c.txt": "c" }) },
    { key: OTHER, address: "otra", users: ["ana"], files: files({ "x.txt": "x" }) }]);
}

test("cambia la dirección a media sesión y otra carpeta se queda con la de antes: sigue con la suya, sin borrar nada", async () => {
  const server = one();
  const env = await start({ servers: { "uno.example.com": server }, connections: [ANA], settings: { ...LINK } });
  try {
    await env.settled();
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b" });
    assert.match(env.item().description, /compartido\/Codigo$/);
    // El administrador le cambia la dirección, y otra carpeta con un «Codigo» distinto toma la de antes
    server.roots[2].address = "shared";
    Object.assign(server.roots[3], { address: "compartido", files: files({ "Codigo/z.txt": "z" }) });
    server.roots[2].files.set("Codigo/d.txt", "d");
    await env.sync();
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b", "d.txt": "d" });
    assert.deepEqual([...server.roots[3].files.keys()], ["Codigo/z.txt"]);
    assert.equal(env.asked.length, 0, "no pregunta nada");
    assert.equal(env.settings.rootKey, TEAM);
    // Se enseña la de ahora y el navegador va a ella (se le pregunta al servidor en ese momento)
    await env.command("openInBrowser", env.node());
    assert.deepEqual(env.opened, ["https://uno.example.com/f/shared/Codigo"]);
    assert.match(env.item().description, /shared\/Codigo$/);
    assert.ok(server.requests.every((r) => /^\w+ \/dav\/($|3f2b6c1e)/.test(r)), "todo se pide por su uid");
  } finally {
    env.done();
  }
});

test("sin acceso a la carpeta: en pausa, sin borrar nada, y el aviso ofrece elegir otra (con su dirección, no su uid)", async () => {
  const server = one();
  const env = await start({ servers: { "uno.example.com": server }, connections: [ANA], settings: { ...LINK } });
  try {
    await env.settled();
    server.roots[2].users = [];
    await env.sync();
    await env.settled("error");
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b" });
    const notice = env.registered.messages.at(-1);
    assert.match(notice.text, /no longer have access to «compartido\/Codigo»/);
    assert.deepEqual(notice.rest, ["Synchronize now", "Choose another folder…", "Unlink"]);
    assert.ok(!env.registered.messages.some((m) => m.text.includes(TEAM)));
    assert.ok(!env.node().info.error.includes(TEAM));
  } finally {
    env.done();
  }
});

test("cambiar la carpeta del servidor: confirma con las dos, junta sin borrar, y volver a la primera tampoco borra", async () => {
  const server = one();
  const env = await start({ servers: { "uno.example.com": server }, connections: [ANA], settings: { ...LINK } });
  try {
    await env.settled();
    const before = { ...env.settings };
    // Cancelar en la lista o en la pregunta: el vínculo queda como estaba
    await env.command("changeFolder", env.node());
    env.pick = ["otra", "Use this folder"];
    await env.command("changeFolder", env.node());
    assert.deepEqual(env.asked, ["«proyecto» is synchronized with «uno.example.com · compartido/Codigo». Synchronize it with «uno.example.com · otra» instead?"]);
    assert.deepEqual(env.settings, before);
    assert.deepEqual(env.writes, []);
    // La otra compartida, entera: la clave se quita antes y se pone la última
    env.pick = ["otra", "Use this folder"];
    env.say = ["Change"];
    await env.command("changeFolder", env.node());
    await env.settled();
    assert.deepEqual([env.settings.rootKey, env.settings.remotePath, env.settings.serverId], [OTHER, undefined, "srv-1"]);
    assert.deepEqual(env.writes[0], ["rootKey", undefined]);
    assert.deepEqual(env.writes.at(-1), ["rootKey", OTHER]);
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b", "x.txt": "x" });
    assert.deepEqual([...server.roots[3].files.keys()].sort(), ["a.txt", "b.txt", "x.txt"]);
    // Aquí se borra uno y se vuelve a la primera: lo que se recordaba de ella ya no vale, así que no se borra allí
    fs.rmSync(path.join(env.dir, "a.txt"));
    await env.sync();
    env.pick = ["compartido", "Codigo", "Use this folder"];
    env.say = ["Change"];
    await env.command("changeFolder", env.node());
    await env.settled();
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b", "x.txt": "x" });
    assert.deepEqual([...server.roots[2].files.keys()].sort(), ["Codigo/a.txt", "Codigo/b.txt", "Codigo/x.txt", "Nuevo/c.txt"]);
  } finally {
    env.done();
  }
});

test("el vínculo cambiado a mano: lo que se recuerda de una carpeta no se usa con otra", async () => {
  const server = one();
  const env = await start({ servers: { "uno.example.com": server }, connections: [ANA], settings: { ...LINK } });
  try {
    await env.settled();
    Object.assign(env.settings, { remotePath: "Nuevo" });
    await env.vscode.workspace.getConfiguration().update("autoSync", true);      // VS Code avisa de que cambiaron
    await env.settled();
    await env.sync();
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b", "c.txt": "c" });
  } finally {
    env.done();
  }
});

test("cambiar de servidor: se elige también su carpeta; si se cancela ahí, no cambia nada", async () => {
  const two = fakeServer("srv-2", [{ key: "home", address: "home", users: ["ana"], files: files({ "h.txt": "h" }) },
    { key: FAR, address: "compartido", users: ["ana"], files: files({ "lejos.txt": "lejos" }) }]);
  const env = await start({ servers: { "uno.example.com": one(), "dos.example.com": two }, connections: [ANA, DOS], settings: { ...LINK } });
  try {
    await env.settled();
    const before = { ...env.settings };
    env.pick = ["dos.example.com"];
    env.say = ["Use it"];
    await env.command("changeConnection", env.node());
    assert.deepEqual(env.settings, before);
    env.pick = ["dos.example.com", "compartido", "Use this folder"];
    env.say = ["Use it"];
    await env.command("changeConnection", env.node());
    await env.settled();
    assert.deepEqual(env.settings, { connectionId: "c-dos", serverId: "srv-2", rootKey: FAR });
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b", "lejos.txt": "lejos" });
    assert.deepEqual([...two.roots[1].files.keys()].sort(), ["a.txt", "b.txt", "lejos.txt"]);
    assert.ok(!env.asked.some((q) => /start.* from scratch/i.test(q)), "ya se ha elegido: no se pregunta otra vez");
  } finally {
    env.done();
  }
});

test("otra cuenta del mismo servidor: la compartida sigue si tiene acceso; la personal es otra y se elige", async () => {
  const server = one();
  const env = await start({ servers: { "uno.example.com": server }, connections: [ANA, LUIS], settings: { ...LINK } });
  try {
    await env.settled();
    env.vscode.window.showQuickPick = async (items) => {
      const luis = items.find((i) => i.description === "luis");
      if (luis) return luis;
      env.chose = (env.chose || 0) + 1;
      return undefined;                                                          // cancela la carpeta
    };
    await env.command("changeConnection", env.node());
    await env.settled();
    assert.deepEqual([env.settings.connectionId, env.settings.rootKey, env.settings.remotePath, env.chose], ["c-luis", TEAM, "Codigo", undefined]);
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b" });
    // La personal de Ana no es la de Luis: se pide la carpeta, y sin ella no cambia
    Object.assign(env.settings, { connectionId: "c-ana", rootKey: "home", remotePath: "p" });
    await env.command("changeConnection", env.node());
    assert.deepEqual([env.settings.connectionId, env.chose], ["c-ana", 1]);
    assert.ok(server.roots[1].files.size === 1 && server.roots[0].files.has("p/de-ana.txt"));
  } finally {
    env.done();
  }
});

test("un vínculo sin su carpeta (o con una dirección en vez de su clave) no sincroniza y ofrece elegirla", async () => {
  const server = one();
  for (const rootKey of [undefined, "compartido"]) {
    const env = await start({ servers: { "uno.example.com": server }, connections: [ANA],
      settings: { connectionId: "c-ana", serverId: "srv-1", rootKey }, local: { "mio.txt": "mio" } });
    try {
      await env.settled("nofolder");
      assert.equal(env.item().command.command, "storageweb.changeFolder");
      assert.equal(env.item().contextValue, "sync-nofolder");
      for (let i = 0; i < 100 && !env.registered.messages.length; i++) await new Promise((r) => setTimeout(r, 10));
      assert.match(env.registered.messages[0].text, /linked to a server but not to one of its folders/);
      env.pick = ["compartido", "Codigo", "Use this folder"];
      env.say = ["Change"];
      await env.command("changeFolder", env.node());
      await env.settled();
      assert.deepEqual([env.settings.rootKey, env.settings.remotePath], [TEAM, "Codigo"]);
      assert.deepEqual(Object.keys(env.local()), ["a.txt", "b.txt", "mio.txt"]);
      server.roots[2].files.delete("Codigo/mio.txt");
    } finally {
      env.done();
    }
  }
});

test("al reanudar sin registro de la última vez, lo que está en los dos sitios se compara: no se dice que haya cambiado", async () => {
  const server = one();
  const env = await start({ servers: { "uno.example.com": server }, connections: [ANA], settings: { ...LINK } });
  try {
    await env.settled();
    await env.command("pause", env.node());
    await env.settled("paused");
    const memory = path.join(env.dir, "..", "estado");
    for (const name of fs.readdirSync(memory)) fs.rmSync(path.join(memory, name));
    fs.writeFileSync(path.join(env.dir, "nuevo.txt"), "n");
    env.say = ["Resume"];
    await env.command("resume", env.node());
    await env.settled();
    const { text, rest } = env.registered.messages.find((m) => m.text.includes("resumes"));
    assert.match(text, /upload 1 and download 0; delete 0 here and 0 on the server; 0 files changed on both sides/);
    assert.match(rest[0].detail, /^2 files are on both sides without a record/);
    assert.deepEqual(env.local(), { "a.txt": "a", "b.txt": "b", "nuevo.txt": "n" });      // sin copias de conflicto
    assert.equal(server.roots[2].files.get("Codigo/nuevo.txt"), "n");
  } finally { env.done(); }
});
