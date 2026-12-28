// Capturas de pantalla para la documentación: maneja Edge/Chrome sin ventana por su protocolo de depuración
// (Chrome DevTools Protocol) con el WebSocket de Node 18+. Sin dependencias.
//
//   node capture.mjs <plan.json> <ruta del navegador>
//
// Lo lanza tools/screenshots/demo, que prepara la demo y el plan: dirección base, contraseña, carpeta de
// salida y la lista de capturas ({file, path, as, tab, js, keep_focus, scheme, width, height, mobile, wait}). Con "format": "png", sin
// pérdida; con "styles", también el estilo calculado de cada elemento y de sus ::before/::after, junto a la captura
// (<fichero>.styles.json): lo compara tools/screenshots/compare_css.py tras un cambio de CSS.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

import { launch, sleep } from "../cdp.mjs";

/**
 * Se ejecuta en la página (se envía con toString): cambia cada ruta ``from`` por ``to`` en el texto y en los
 * campos, y el resto de esa ruta pasa a barras normales («…\backups» → «…/backups»).
 * @param {[string, string][]} pairs
 */
function disguisePaths(pairs) {
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const fix = (text) => pairs.reduce((t, [from, to]) =>
    t.replace(new RegExp(esc(from) + "([^\\s<>\"']*)", "g"), (_m, rest) => to + rest.replace(/\\/g, "/")), text);
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) n.nodeValue = fix(n.nodeValue);
  document.querySelectorAll("input, textarea").forEach((el) => {
    el.value = fix(el.value);
    el.placeholder = fix(el.placeholder);
  });
}

/**
 * Se ejecuta en la página: cada elemento visible del cuerpo (por su camino de etiquetas y posición) → todas sus
 * propiedades calculadas, y las de ::before y ::after si tienen contenido.
 */
function computedStyles() {
  const out = {};
  const key = (el) => {
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && n !== document.documentElement; n = n.parentElement) {
      let i = 1;
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === n.tagName) i++;
      parts.unshift(n.tagName.toLowerCase() + ":" + i);
    }
    return parts.join(">");
  };
  const dump = (style) => {
    const values = [];
    for (let i = 0; i < style.length; i++) values.push(style[i] + "=" + style.getPropertyValue(style[i]));
    return values.join(";");
  };
  for (const el of document.body.querySelectorAll("*")) {
    if (el.closest("script, style, template, svg symbol")) continue;
    const k = key(el);
    out[k] = dump(getComputedStyle(el));
    for (const pseudo of ["::before", "::after"]) {
      const ps = getComputedStyle(el, pseudo);
      if (ps.content && ps.content !== "none" && ps.content !== "normal") out[k + pseudo] = dump(ps);
    }
  }
  return JSON.stringify(out);
}

/**
 * Se ejecuta en la página: abre la pestaña que se llama así (la primera; ``path``, una dentro de otra). Si no está, falla con
 * las que hay: una pestaña que cambia de nombre o de sitio no puede dejar una captura de otra cosa sin que nadie lo vea.
 * @param {string[]} path
 */
function openTabs(path) {
  const named = (tab) => (tab.dataset.label || tab.textContent).trim();
  for (const name of path) {
    const tabs = [...document.querySelectorAll(".tabs .tab")];
    const found = tabs.find((tab) => named(tab) === name);
    if (!found) throw new Error(`No hay ninguna pestaña «${name}»: ${tabs.map(named).join(", ")}`);
    found.click();
  }
}

const [planFile, browser] = process.argv.slice(2);
const plan = JSON.parse(readFileSync(planFile, "utf8"));

const page = await launch(browser, { lang: "es-ES" });
const { send, evaluate, go } = page;
try {
  await send("Network.enable");
  // Sin el «Headless»: la sesión de las capturas sale en varias páginas con su navegador
  const userAgent = (await evaluate("navigator.userAgent")).replace("Headless", "");
  await send("Emulation.setUserAgentOverride", { userAgent, acceptLanguage: "es-ES,es" });
  // Lo que pondría el proxy HTTPS de una instalación real (la demo tiene behind_proxy y la cookie segura;
  // Edge y Chrome admiten cookies seguras en 127.0.0.1). La IP es inventada, de un rango de documentación.
  await send("Network.setExtraHTTPHeaders", { headers: {
    "Accept-Language": "es-ES,es;q=0.9", "X-Forwarded-Proto": "https", "X-Forwarded-For": "192.0.2.15",
  } });

  // Cada persona inicia sesión una vez: al cambiar, se guardan sus cookies y se ponen al volver a ella (si no, tendría una
  // sesión abierta por cada cambio, y se verían en Sesiones, en su perfil y en su actividad)
  const cookies = new Map();
  let current = null;       // usuario con la sesión abierta
  for (const shot of plan.shots) {
    const width = shot.width || 1280, height = shot.height || 800, mobile = !!shot.mobile;
    await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
    await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: shot.scheme || "light" }] });

    const wanted = shot.as || null;
    if (wanted !== current) {
      if (current) cookies.set(current, (await send("Network.getAllCookies")).cookies);
      await send("Network.clearBrowserCookies");
      if (wanted && cookies.has(wanted)) await send("Network.setCookies", { cookies: cookies.get(wanted) });
      else if (wanted) await page.login(plan.base, wanted, plan.password);
      current = wanted;
    }

    await go(plan.base + shot.path);
    // Los trabajos en segundo plano de capturas anteriores (una tarea de Mantenimiento lanzada a mano) se recuerdan en
    // el navegador y su línea saldría abajo en todas las siguientes: fuera, salvo en la captura que la enseña
    if (!shot.keep_jobs) await evaluate("localStorage.removeItem('sw.jobs'); document.querySelectorAll('.job-dock').forEach((d) => d.remove())");
    try {
      if (shot.tab) await evaluate(`(${openTabs.toString()})(${JSON.stringify([shot.tab].flat())})`);
      if (shot.js) await evaluate(shot.js);
    } catch (err) {
      throw new Error(`${shot.file}: ${err.message}`, { cause: err });
    }
    await sleep(shot.wait || 400);
    // Las rutas reales de la demo (carpeta temporal de este equipo) se ven como las de un servidor Linux
    await evaluate(`(${disguisePaths.toString()})(${JSON.stringify(plan.replace || [])})`);
    if (!shot.keep_focus) await evaluate("document.activeElement && document.activeElement.blur && !document.querySelector('dialog[open]') && document.activeElement.blur()");
    // Por si /jobs la trajo otra vez mientras se esperaba
    if (!shot.keep_jobs) await evaluate("document.querySelectorAll('.job-dock').forEach((d) => d.remove())");
    const png = plan.format === "png";
    const { data } = await send("Page.captureScreenshot", png ? { format: "png" } : { format: "webp", quality: 88 });
    const target = path.join(plan.out, shot.file);
    mkdirSync(path.dirname(target), { recursive: true });
    writeFileSync(target, Buffer.from(data, "base64"));
    if (plan.styles) writeFileSync(target + ".styles.json", await evaluate(`(${computedStyles.toString()})()`));
    console.log(`  ${shot.file}`);
  }
} finally {
  await page.close();
}
