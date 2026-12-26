// Manejar Edge o Chrome sin ventana por su protocolo de depuración (Chrome DevTools Protocol), con el WebSocket
// de Node 18+. Sin dependencias. Lo usan las capturas de la documentación (tools/screenshots/capture.mjs) y los
// tests de navegador (tests/browser/*.test.mjs).
//
//   const page = await launch(browser, { lang: "es-ES" });
//   await page.go(url); const n = await page.evaluate("document.title"); await page.close();
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const PREFIX = "storageweb-cdp-";
const STALE_HOURS = 6;

// Los perfiles que dejó una ejecución cortada (el proceso de Node murió antes de close: un test parado, Ctrl+C):
// cada uno pesaba cientos de MB y se iban acumulando en la carpeta temporal. Solo los de hace horas: uno reciente
// puede ser de otra ejecución en marcha
function sweepStale() {
  const limit = Date.now() - STALE_HOURS * 3600 * 1000;
  let names = [];
  try { names = readdirSync(tmpdir()).filter((n) => n.startsWith(PREFIX)); } catch { return; }
  for (const name of names) {
    const dir = path.join(tmpdir(), name);
    try {
      if (statSync(dir).mtimeMs < limit) rmSync(dir, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 });
    } catch { /* en uso o ya borrado */ }
  }
}

/**
 * Arranca el navegador sin ventana y abre una conexión con su página.
 * @param {string} browser ruta del ejecutable
 * @param {{lang?: string, args?: string[]}} [options]
 */
export async function launch(browser, options = {}) {
  // Antes de crear el perfil temporal: con una ruta equivocada, el perfil se quedaba en la carpeta temporal
  if (!existsSync(browser)) throw new Error(`No se encuentra el navegador: ${browser}`);
  // Un perfil nuevo en cada arranque, a propósito: cada fichero de pruebas empieza sin cookies, sesión ni lo guardado en
  // localStorage, y dos ejecuciones a la vez (tests y capturas) no chocan (el navegador no abre dos sobre el mismo
  // perfil). Se borra al cerrar
  sweepStale();
  const profile = mkdtempSync(path.join(tmpdir(), PREFIX));
  const args = [
    "--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "--disable-sync",
    // Sin descargas propias del navegador (componentes, modelos, informes de fallos): llenaban el perfil temporal
    // (Edge, unos 450 MB por arranque) y no hacen falta para probar la aplicación
    "--disable-component-update", "--disable-background-networking", "--disable-breakpad",
    "--disable-crash-reporter",
    ...(options.scrollbars ? [] : ["--hide-scrollbars"]),     // scrollbars: true, para capturas que las enseñen
    // Siempre del mismo tamaño: sin esto, en Windows la ventana sin pantalla sale a veces más pequeña y lo que se
    // coloca según el sitio que queda (listas emergentes, el alto de la papelera) cambia de una vez a otra
    `--window-size=${options.windowSize || "1280,900"}`,
    `--lang=${options.lang || "es-ES"}`, "--force-color-profile=srgb",   // y Emulation más abajo (Linux, macOS)
    // Solo habla con el servidor local: sin buscar un proxy (en Windows, la detección automática retrasa la
    // primera página unos 30 segundos)
    "--no-proxy-server",
    // En los contenedores y algunas CI de Linux el sandbox del navegador no puede crear sus espacios de nombres
    ...(process.platform === "linux" && process.env.CI ? ["--no-sandbox"] : []),
    ...(options.args || []), "about:blank",
  ];
  const proc = spawn(browser, args, { stdio: "ignore" });
  // Si no arranca (sin permiso, no es un ejecutable…): se dice por qué y el perfil se borra (close), en vez de que el
  // proceso de Node se caiga con el error sin atender y deje el perfil
  let failed = null;
  proc.on("error", (err) => { failed = err; });
  let ws;
  const exited = new Promise((resolve) => {
    if (proc.exitCode !== null) resolve();
    else proc.once("exit", resolve);
  });
  const close = async () => {
    try { ws?.close(); } catch { /* ya cerrado */ }
    proc.kill();
    // Se espera a que salga (como mucho 5 s) y se reintenta el borrado: en Windows sus procesos hijos sueltan el perfil
    // un poco después, y con medio segundo fijo el borrado fallaba sin decir nada y el perfil se quedaba
    await Promise.race([exited, sleep(5000)]);
    try {
      rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
    } catch (err) {
      console.warn(`No se pudo borrar el perfil temporal ${profile}: ${err.message}`);
    }
  };
  try {
    // El navegador escribe el puerto elegido en DevToolsActivePort (puerto y, en la segunda línea, la ruta del
    // navegador). En Windows, mientras lo escribe, abrirlo falla (EBUSY/EPERM) o se lee a medias: se reintenta hasta
    // que está entero
    let port = "";
    const file = path.join(profile, "DevToolsActivePort");
    for (let i = 0; i < 200 && !port && !failed; i++) {
      if (existsSync(file)) {
        try {
          const [first, second] = readFileSync(file, "utf8").split("\n");
          if (/^\d+$/.test(first.trim()) && second?.trim()) port = first.trim();
        } catch { /* aún lo tiene abierto el navegador */ }
      }
      if (!port) await sleep(100);
    }
    if (failed) throw new Error(`No arranca el navegador (${browser}): ${failed.message}`);
    if (!port) throw new Error("El navegador no abrió el puerto de depuración");
    const target = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find((t) => t.type === "page");
    ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  } catch (err) {
    await close();
    throw err;
  }

  let seq = 0;
  const pending = new Map();
  const listeners = new Set();
  /** Errores de la página: excepciones de JavaScript y mensajes de error de la consola (p. ej. la CSP). */
  const errors = [];
  /** Las últimas peticiones de la página (sin los estáticos que llegan bien) y cómo acabaron: lo que dice ``waitFor``
   * cuando algo no llega. */
  const requests = new Map();
  const RECENT_REQUESTS = 6;
  const noteRequest = ({ method, params }) => {
    if (method === "Network.requestWillBeSent" && !params.request.url.startsWith("data:")) {
      requests.set(params.requestId, { what: `${params.request.method} ${params.request.url}`, result: "sin respuesta" });
      if (requests.size > RECENT_REQUESTS) requests.delete(requests.keys().next().value);
    }
    const request = requests.get(params.requestId);
    if (!request) return;
    if (method === "Network.responseReceived") {
      request.result = String(params.response.status);
      if (params.response.status < 400 && request.what.includes("/static/")) requests.delete(params.requestId);
    }
    else if (method === "Network.loadingFailed") request.result = params.errorText || "cortada";
  };
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
      else resolve(msg.result);
    } else if (msg.method) {
      if (msg.method === "Runtime.exceptionThrown") {
        errors.push(msg.params.exceptionDetails?.exception?.description || msg.params.exceptionDetails?.text);
      } else if (msg.method === "Log.entryAdded" && msg.params.entry.level === "error") {
        errors.push(`${msg.params.entry.source}: ${msg.params.entry.text} ${msg.params.entry.url || ""}`.trim());
      } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
        errors.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
      }
      if (msg.method.startsWith("Network.")) noteRequest(msg);
      for (const fn of [...listeners]) fn(msg);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
  /** El siguiente evento ``method`` (p. ej. ``Page.loadEventFired``). */
  const next = (method) => new Promise((resolve) => {
    const fn = (msg) => { if (msg.method === method) { listeners.delete(fn); resolve(msg.params); } };
    listeners.add(fn);
  });
  /** Ejecuta ``expression`` en la página (espera a las promesas) y devuelve su valor. */
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`JavaScript: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}`);
    return r.result?.value;
  };
  /** Espera a que ``expression`` sea verdadera (o falla tras ``ms``). 15 s de serie: la máquina de Windows del CI es
   * lenta y con 5 s fallaban escenarios distintos cada vez (lo que pasa no tarda más: acaba en cuanto se cumple). */
  const WAIT_MS = 15000;
  const waitFor = async (expression, ms = WAIT_MS) => {
    const deadline = Date.now() + ms;
    while (Date.now() < deadline) {
      if (await evaluate(`!!(${expression})`)) return;
      await sleep(50);
    }
    throw new Error([`No llegó a cumplirse: ${expression}`, ...errors.map((text) => `  error de la página: ${text}`),
      ...[...requests.values()].reverse().map((r) => `  ${r.result} ← ${r.what}`)].join("\n"));
  };
  // Esperar a «la página nueva» no puede ser esperar al siguiente Page.loadEventFired: si la página de antes aún
  // estaba cargando (p. ej. se recargó sola al acabar una subida y faltaban las miniaturas), ese aviso llega tarde y se
  // toma por el de la nueva, que todavía no ha ejecutado sus scripts (los tests fallaban a veces, sobre todo en la
  // CI). Se marca el documento de antes y se espera a otro, sin la marca, ya cargado del todo.
  const markPrevious = async () => {
    try { await evaluate("window.__swPrevious = true"); } catch { /* sin documento todavía */ }
  };
  const newDocument = async (ms = 15000) => {
    const deadline = Date.now() + ms;
    while (Date.now() < deadline) {
      try {
        if (await evaluate("!window.__swPrevious && document.readyState === 'complete'")) return;
      } catch { /* el documento se está cambiando */ }
      await sleep(50);
    }
    throw new Error("La página nueva no terminó de cargar");
  };
  const go = async (url) => {
    await markPrevious();
    await send("Page.navigate", { url });
    await newDocument();
  };
  /** Ejecuta ``expression`` (que navega: enviar un formulario, un clic) y espera a la página nueva. */
  const navigating = async (expression) => {
    await markPrevious();
    try {
      await evaluate(expression);
    } catch (err) {
      if (!/context|destroyed|navigat/i.test(String(err && err.message))) throw err;   // se fue antes de contestar
    }
    await newDocument();
  };
  /** Inicia sesión con el formulario de usuario y contraseña. */
  const login = async (base, username, password) => {
    await go(`${base}/login?show_page=1`);
    await navigating(`(() => {
      document.querySelector("details.login-local")?.setAttribute("open", "");
      const form = document.querySelector("form input[name=username]").form;
      form.username.value = ${JSON.stringify(username)};
      form.password.value = ${JSON.stringify(password)};
      form.submit();
    })()`);
  };
  /** Pulsa una tecla en la página (eventos de teclado de verdad, como el usuario). */
  const press = async (key, { ctrl = false, code = "" } = {}) => {
    const modifiers = ctrl ? (process.platform === "darwin" ? 4 : 2) : 0;
    const base = { key, code: code || `Key${key.toUpperCase()}`, modifiers,
                   windowsVirtualKeyCode: key.length === 1 ? key.toUpperCase().charCodeAt(0) : 0 };
    await send("Input.dispatchKeyEvent", { type: "rawKeyDown", ...base });
    await send("Input.dispatchKeyEvent", { type: "keyUp", ...base });
  };

  /** Pone el ratón encima del primer elemento que casa con ``selector`` (un movimiento de verdad: activa :hover). */
  const hover = async (selector) => {
    const box = await evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return null; el.scrollIntoView({ block: "center" }); const r = el.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
    if (!box) throw new Error(`No está: ${selector}`);
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: box.x, y: box.y });
    return box;
  };
  /** Un clic de ratón de verdad en el centro del elemento: lo recibe lo que esté encima en ese punto (si algo lo tapa,
   * el clic no le llega, como al usuario; ``el.click()`` no lo vería). */
  const click = async (selector) => {
    const box = await hover(selector);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await send("Input.dispatchMouseEvent", { type, x: box.x, y: box.y, button: "left", clickCount: 1 });
    }
  };

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Log.enable");
  await send("Network.enable");
  // La página se cree siempre con el foco, como la ventana de delante: sin esto depende de la máquina, y si no lo tiene
  // «focus» y «blur» no llegan (un desplegable que se abre al entrar en su campo no se abría)
  await send("Emulation.setFocusEmulationEnabled", { enabled: true });
  // --lang solo vale en Windows: en Linux el navegador mira LANGUAGE/LANG y en macOS las preferencias del sistema.
  // Así el idioma de las páginas (Accept-Language) y el de navigator/Intl es el pedido en cualquier sistema.
  const lang = options.lang || "es-ES";
  const userAgent = await evaluate("navigator.userAgent");
  await send("Emulation.setUserAgentOverride", { userAgent, acceptLanguage: `${lang},${lang.split("-")[0]}` });
  await send("Emulation.setLocaleOverride", { locale: lang.replace("_", "-") });
  return { send, next, evaluate, waitFor, go, navigating, markPrevious, newDocument, login, press, hover, click, errors, close };
}

/** El navegador de este equipo: ``STORAGEWEB_BROWSER``, Edge o Chrome en los sitios de siempre, o ``null``. */
export function findBrowser() {
  const which = (name) => {
    for (const dir of (process.env.PATH || "").split(path.delimiter)) {
      const file = path.join(dir, name);
      if (dir && existsSync(file)) return file;
    }
    return "";
  };
  const candidates = [process.env.STORAGEWEB_BROWSER || "",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    which("google-chrome"), which("google-chrome-stable"), which("chromium"), which("chromium-browser"),
    which("microsoft-edge")];
  return candidates.find((p) => p && existsSync(p)) || null;
}
