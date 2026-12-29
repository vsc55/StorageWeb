// El cliente WebDAV (dav.js) sin StorageWeb: el motivo de los errores y las descargas cortadas a medias.
"use strict";
const assert = require("node:assert/strict");
const http = require("node:http");
const { test } = require("node:test");

const { AGENT_HEADER, DavClient, DavError, setAgent } = require("../src/dav");

/** Un cliente cuyo `fetch` responde lo que diga `answer(method, url)`. */
function clientWith(answer) {
  const calls = [];
  const fetch = async (url, init) => {
    calls.push(`${init.method} ${url}`);
    return answer(init.method, String(url));
  };
  return { client: new DavClient("https://files.example.com", "ana", "sw_x", { fetch: /** @type {any} */ (fetch) }), calls };
}

test("el motivo de StorageWeb (X-StorageWeb-Reason) queda en DavError.reason", async () => {
  const cases = [[401, "account_disabled"], [401, "token_expired"], [401, "token_disabled"], [403, "read_only"], [403, "ip_banned"],
    [503, "maintenance"], [413, "too_large"]];
  for (const [status, code] of cases) {
    const { client } = clientWith(() => new Response(`${status} Error\nNo cabe`, {
      status, headers: { "X-StorageWeb-Reason": code, ...(status === 503 ? { "Retry-After": "30" } : {}) } }));
    await assert.rejects(client.put("home/a.txt", Buffer.from("x")), (err) => {
      assert.ok(err instanceof DavError);
      assert.deepEqual([err.status, err.reason, err.path], [status, code, "home/a.txt"]);
      if (status === 413) assert.equal(err.detail, "No cabe", "el texto del motivo, como con el 507");
      return true;
    });
  }
  // Sin cabecera, sin código (401 = credenciales rechazadas, como siempre); un valor raro se limpia
  const { client } = clientWith(() => new Response("", { status: 401 }));
  await assert.rejects(client.roots(), (err) => err.status === 401 && err.reason === "");
  const odd = clientWith(() => new Response("", { status: 403, headers: { "X-StorageWeb-Reason": " Read_Only<script> " } }));
  await assert.rejects(odd.client.remove("home/a.txt"), (err) => err.reason === "read_onlyscript");
  // La raíz vinculada que ya no está: stat da null (404), sin distinguir si es que ya no hay acceso
  const gone = clientWith(() => new Response("", { status: 404 }));
  assert.equal(await gone.client.stat("compartida/proyecto"), null);
});

test("una descarga con menos bytes de los anunciados o que falla al leer es un error de red, sin datos", async () => {
  const short = clientWith(() => new Response("solo un trozo", { status: 200, headers: { "Content-Length": "1000" } }));
  await assert.rejects(short.client.download("home/a.txt"), (err) => {
    assert.ok(err instanceof DavError);
    assert.deepEqual([err.status, err.reason], [0, "interrupted"]);
    assert.match(err.message, /13 of 1000 bytes/);
    return true;
  });
  const broken = clientWith(() => new Response(new ReadableStream({
    start(c) { c.enqueue(new TextEncoder().encode("un poco")); c.error(new Error("socket hang up")); },
  }), { status: 200 }));
  await assert.rejects(broken.client.get("home/a.txt"), (err) => err.status === 0 && err.reason === "interrupted");
  // Un listado cortado, igual (nunca un listado a medias que haría creer que faltan archivos)
  const listing = clientWith(() => new Response("<d:multistatus", { status: 207, headers: { "Content-Length": "5000" } }));
  await assert.rejects(listing.client.list("home"), (err) => err.status === 0 && err.reason === "interrupted");
  // Completa: se acepta; comprimida, Content-Length es lo que ocupa comprimida (fetch la descomprime): no se compara
  const ok = clientWith(() => new Response("hola", { status: 200, headers: { ETag: '"v1"', "Content-Length": "4" } }));
  assert.deepEqual(await ok.client.download("home/a.txt"), { data: Buffer.from("hola"), etag: "v1" });
  const gzip = clientWith(() => new Response("hola", { status: 200,
    headers: { ETag: '"v2"', "Content-Length": "2", "Content-Encoding": "gzip" } }));
  assert.deepEqual(await gzip.client.download("home/a.txt"), { data: Buffer.from("hola"), etag: "v2" });
});

test("el servidor corta la conexión a mitad de la descarga (fetch de verdad)", async () => {
  const server = http.createServer((req, res) => {
    res.writeHead(200, { "Content-Length": "100000", "Content-Type": "application/octet-stream" });
    res.write(Buffer.alloc(1000, 65));
    setTimeout(() => res.socket.destroy(), 20);  // como al desactivar la cuenta o perder el acceso a mitad
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = /** @type {import("node:net").AddressInfo} */ (server.address());
  try {
    const client = new DavClient(`http://127.0.0.1:${port}`, "ana", "sw_x");
    await assert.rejects(client.download("home/grande.bin"), (err) => {
      assert.ok(err instanceof DavError, String(err));
      assert.deepEqual([err.status, err.reason], [0, "interrupted"]);
      return true;
    });
  } finally {
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
  }
});

/** Un `<d:response>` del servidor. @param {string} path @param {string} [etag]  sin él, una carpeta */
function responseOf(path, etag) {
  return `<d:response><d:href>/dav/${path}</d:href><d:propstat><d:prop>${etag ? `<d:resourcetype/><d:getetag>"${etag}"</d:getetag>`
    : "<d:resourcetype><d:collection/></d:resourcetype>"}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>`;
}

test("la carpeta del servidor se pide entera en una petición, y no se manda otra vez si nada ha cambiado", async () => {
  const body = `<d:multistatus xmlns:d="DAV:">${responseOf("home/p/")}${responseOf("home/p/src/")}${responseOf("home/p/src/a.js", "1")}`
    + `${responseOf("home/p/node_modules/")}${responseOf("home/p/node_modules/x.js", "2")}${responseOf("home/p/b.txt", "3")}</d:multistatus>`;
  /** @type {any[]} */
  const asked = [];
  const client = new DavClient("https://files.example.com", "ana", "sw_x", { fetch: /** @type {any} */ (async (url, init) => {
    asked.push([init.method, url, init.headers.Depth, init.headers["If-None-Match"]]);
    return init.headers["If-None-Match"] === '"v1"' ? new Response(null, { status: 412 })
      : new Response(body, { status: 207, headers: { ETag: '"v1"' } });
  }) });
  const skip = (rel, isDir) => isDir && rel === "node_modules";     // lo de dentro de una excluida tampoco cuenta
  assert.deepEqual([...(await client.walk("home/p", skip)).keys()].sort(), ["b.txt", "src/a.js"]);
  assert.deepEqual([...(await client.walk("home/p", skip)).keys()].sort(), ["b.txt", "src/a.js"]);
  const url = "https://files.example.com/dav/home/p";
  assert.deepEqual(asked, [["PROPFIND", url, "infinity", undefined], ["PROPFIND", url, "infinity", '"v1"']]);
});

test("si el servidor no da la carpeta entera (finite_depth), carpeta a carpeta y sin volver a pedirlo; otro 403 es un error", async () => {
  let depths = "";
  const client = new DavClient("https://files.example.com", "ana", "sw_x", { fetch: /** @type {any} */ (async (url, init) => {
    depths += init.headers.Depth[0];
    if (init.headers.Depth === "infinity") return new Response("", { status: 403, headers: { "X-StorageWeb-Reason": "finite_depth" } });
    const inside = String(url).endsWith("/src") ? responseOf("home/p/src/a.js", "1") : responseOf("home/p/src/");
    return new Response(`<d:multistatus xmlns:d="DAV:">${inside}</d:multistatus>`, { status: 207 });
  }) });
  assert.deepEqual([...(await client.walk("home/p")).keys()], ["src/a.js"]);
  assert.deepEqual([...(await client.walk("home/p")).keys()], ["src/a.js"]);
  assert.equal(depths, "i1111");
  const banned = clientWith(() => new Response("", { status: 403, headers: { "X-StorageWeb-Reason": "ip_banned" } }));
  await assert.rejects(banned.client.walk("home/p"), (err) => err.reason === "ip_banned");
});

test("la traza (setTrace): cada petición con su respuesta, sus condiciones y su ETag, nunca el token", async () => {
  const { setTrace } = require("../src/dav");
  const lines = [];
  setTrace((line) => lines.push(line));
  try {
    const { client } = clientWith((method) => method === "PUT"
      ? new Response("", { status: 201, headers: { ETag: '"v2"' } })
      : new Response("403 Forbidden", { status: 403, headers: { "X-StorageWeb-Reason": "read_only" } }));
    await client.put("home/a.txt", Buffer.from("hola"), { ifMatch: "v1" });
    await assert.rejects(client.remove("home/b.txt"));
    assert.equal(lines.length, 2);
    assert.match(lines[0], /^PUT https:\/\/files\.example\.com\/dav\/home\/a\.txt → 201 \(\d+ ms, 4 B sent, .*If-Match: "v1", ETag: "v2"\)$/);
    assert.match(lines[1], /^DELETE .*\/dav\/home\/b\.txt → 403 \(.*reason: read_only\)$/);
    assert.ok(lines.every((l) => !l.includes("sw_x") && !/authorization|basic /i.test(l)));
  } finally {
    setTrace(null);
  }
});

test("lo que fija el servidor (clientSettings): la API con el token como Bearer, también con subruta; 404 = nada", async () => {
  const seen = [];
  const fetch = async (url, init) => {
    seen.push([String(url), init.headers.Authorization]);
    return new Response(JSON.stringify({ client: "vscode", server_id: "srv-0001-a", user: { uid: "u-ana-1", username: "ana" },
      proposed: { pollSeconds: 120 }, required: {}, servers: { exclusive: true, allowed_ids: ["srv-0002-b"] }, revision: "abc" }),
      { status: 200, headers: { "Content-Type": "application/json" } });
  };
  const client = new DavClient("https://files.example.com/sw", "ana", "sw_x", { fetch: /** @type {any} */ (fetch) });
  assert.deepEqual(await client.clientSettings(), { serverId: "srv-0001-a", userUid: "u-ana-1", proposed: { pollSeconds: 120 }, required: {},
    revision: "abc", servers: { exclusive: true, allowedIds: ["srv-0002-b"] } });
  assert.equal(client.serverId, "srv-0001-a");
  assert.deepEqual(seen, [["https://files.example.com/sw/api/v1/clients/vscode/settings", "Bearer sw_x"]]);
  const old = clientWith(() => new Response("", { status: 404 }));
  assert.equal(await old.client.clientSettings(), null);
  const off = clientWith(() => new Response("", { status: 401, headers: { "X-StorageWeb-Reason": "tokens_disabled" } }));
  await assert.rejects(off.client.clientSettings(), (err) => err instanceof DavError && err.reason === "tokens_disabled");
});

test("se presenta en el User-Agent y en su cabecera (otras extensiones cambian el User-Agent del fetch)", async () => {
  const seen = [];
  setAgent("StorageWeb-Sync/9.9.9 (Code 1.99; PC-ANA)");
  const fetch = async (url, init) => { seen.push(init.headers); return new Response("", { status: 200 }); };
  const client = new DavClient("http://127.0.0.1:1/", "ana", "sw_x", { fetch });
  await client.request("OPTIONS", "/");
  assert.equal(seen[0]["User-Agent"], "StorageWeb-Sync/9.9.9 (Code 1.99; PC-ANA)");
  assert.equal(seen[0][AGENT_HEADER], "StorageWeb-Sync/9.9.9 (Code 1.99; PC-ANA)");
  setAgent("");
});

test("credenciales rechazadas (token revocado): no se vuelven a enviar; frenado (throttled): sí", async () => {
  let calls = 0, reason = "token_invalid";
  const fetch = async () => { calls++; return new Response("", { status: 401, headers: { "X-StorageWeb-Reason": reason } }); };
  const client = new DavClient("https://files.example.com", "ana", "sw_viejo", { fetch: /** @type {any} */ (fetch) });
  await assert.rejects(client.request("PROPFIND", "/"), (e) => e instanceof DavError && e.reason === "token_invalid");
  assert.equal(client.refused, "token_invalid");
  // Ni WebDAV ni la API: el mismo error sin preguntar (cada intento cuenta como un fallo de esta IP en el servidor)
  await assert.rejects(client.request("PROPFIND", "/"), (e) => e.status === 401 && e.reason === "token_invalid");
  await assert.rejects(client.clientSettings(), (e) => e.status === 401 && e.reason === "token_invalid");
  assert.equal(calls, 1);
  // Frenado: pasa solo, se sigue preguntando
  reason = "throttled";
  const other = new DavClient("https://files.example.com", "ana", "sw_bueno", { fetch: /** @type {any} */ (fetch) });
  await assert.rejects(other.request("PROPFIND", "/"));
  await assert.rejects(other.request("PROPFIND", "/"));
  assert.equal(other.refused, "");
  assert.equal(calls, 3);
});
