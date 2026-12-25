// Lo que necesita quien usa el teclado, un lector de pantalla o ve poco contraste: la zona principal y cómo saltar a ella,
// ventanas y campos con nombre, el anillo del foco, y letra que se lee en los dos temas (WCAG 2.2, nivel AA).
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { BASE, PAGES, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
afterEach(() => noErrors(page));

/** Lo que mira en cada pestaña, dentro de la página: devuelve la lista de lo que está mal (vacía = todo bien). Un control
 * desactivado no cuenta (WCAG lo excluye), ni la letra transparente del editor. */
const LOOK = `(() => {
  const cv = document.createElement('canvas').getContext('2d', { willReadFrequently: true }), known = new Map();
  const rgba = (c) => { if (!known.has(c)) { cv.clearRect(0, 0, 1, 1); cv.fillStyle = c; cv.fillRect(0, 0, 1, 1);
    const d = cv.getImageData(0, 0, 1, 1).data; known.set(c, [d[0], d[1], d[2], d[3] / 255]); } return known.get(c); };
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const lum = (c) => { const f = c.slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
    return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
  const behind = (e) => { const all = []; for (let n = e; n; n = n.parentElement) { const s = getComputedStyle(n);
    if (s.backgroundImage !== 'none' && !n.matches('.app, select, input, label')) return null;
    const c = rgba(s.backgroundColor); if (c[3]) all.push(c); if (c[3] === 1) break; }
    return all.reverse().reduce((b, c) => over(c, b), rgba(getComputedStyle(document.documentElement).getPropertyValue('--bg').trim())); };
  const seen = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width >= 1 && r.height >= 1 && s.visibility !== 'hidden' && !e.closest('.sr-only, [hidden], #sw-debug'); };
  const words = (e) => (e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 40);
  const who = (e) => e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\\s+/).join('.') : '');
  const off = ':disabled, [aria-disabled=true], .is-disabled, .is-needs-off, .is-unavailable, .is-idle, label:has(> :disabled), .editor-text';
  const bad = [];
  if (document.querySelectorAll('main').length !== 1) bad.push('zonas principales: ' + document.querySelectorAll('main').length);
  if (!document.querySelector('main h1')) bad.push('sin h1');
  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('svg, script, template, iframe') || !seen(e)) continue;
    if ([...e.childNodes].some((n) => n.nodeType === 3 && n.nodeValue.trim()) && !e.closest(off)) {
      const bg = behind(e);
      if (bg) { let opacity = 1; for (let n = e; n; n = n.parentElement) opacity *= +getComputedStyle(n).opacity;
        const s = getComputedStyle(e), fg = rgba(s.color).slice(); fg[3] *= opacity;
        const [a, b] = [lum(over(fg, bg)), lum(bg)].sort((x, y) => y - x), ratio = (a + .05) / (b + .05);
        const size = parseFloat(s.fontSize), big = size >= 24 || (size >= 18.66 && +s.fontWeight >= 700);
        if (ratio < (big ? 3 : 4.5) - .02) bad.push('contraste ' + ratio.toFixed(2) + ': ' + who(e.parentElement) + ' > ' + who(e) + ' «' + words(e) + '»'); }
    }
    if (e.matches('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button]')) {
      const by = (e.getAttribute('aria-labelledby') || '').split(' ').map((id) => document.getElementById(id)).filter(Boolean).map(words).join('');
      if (!(e.getAttribute('aria-label') || by || words(e) || [...(e.labels || [])].map(words).join('') || e.title || e.querySelector('img[alt]:not([alt=""])')))
        bad.push('sin nombre: ' + who(e) + (e.name ? '[' + e.name + ']' : ''));
    }
  }
  return [...new Set(bad)];
})()`;

for (const scheme of ["light", "dark"]) {
  test(`tema ${scheme === "light" ? "claro" : "oscuro"}: la letra se lee, y los campos y botones tienen nombre`, async () => {
    await page.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: scheme }] });
    const wrong = [];
    for (const path of PAGES) {
      await page.go(BASE + path);
      const count = await page.evaluate("document.querySelectorAll('.js-tabs > .tabs .tab').length");
      for (let i = 0; i < Math.max(count, 1); i += 1) {
        if (count) await page.evaluate(`document.querySelectorAll('.js-tabs > .tabs .tab')[${i}].click()`);
        await page.waitFor("!document.querySelector('.app-main[class*=sw-mounting], .tab-panel:not([hidden])[data-tab-load]')", 4000).catch(() => {});
        for (const what of await page.evaluate(LOOK)) wrong.push(`${path} (${i}) ${what}`);
      }
    }
    await page.send("Emulation.setEmulatedMedia", { features: [] });
    assert.deepEqual(wrong, []);
  });
}

const key = async (name, code) => {
  for (const type of ["rawKeyDown", "keyUp"]) await page.send("Input.dispatchKeyEvent", { type, key: name, code: name, windowsVirtualKeyCode: code });
};

test("lo primero al tabular es «Ir al contenido», y lleva el foco dentro", async () => {
  await page.go(BASE + "/admin/users/list");
  await key("Tab", 9);
  assert.equal(await page.evaluate("document.activeElement.textContent"), "Ir al contenido");
  assert.ok(await page.evaluate("document.activeElement.getBoundingClientRect().top >= 0"), "con el foco se ve");
  await page.evaluate("document.activeElement.click()");
  assert.equal(await page.evaluate("document.activeElement.id"), "main-content");
  assert.equal(await page.evaluate("location.hash"), "", "sin tocar la dirección");
  assert.ok(await page.evaluate("document.querySelector('.skip-link').getBoundingClientRect().bottom <= 0"), "sin el foco, no se ve");
});

test("toda ventana tiene nombre: las preguntas, las de mirar y la ⓘ de un ajuste", async () => {
  const named = `(() => { const d = [...document.querySelectorAll('dialog[open]')].pop();
    return (document.getElementById(d.getAttribute('aria-labelledby')) || {}).textContent.trim(); })()`;
  await page.go(BASE + "/admin/settings/links");
  await page.evaluate("void SW.confirm('¿Seguro?')");
  assert.equal(await page.evaluate(named), "¿Seguro?");
  await page.evaluate("void SW.show('Encima', document.createElement('p'))");
  assert.equal(await page.evaluate(named), "Encima", "cada una con su título, también una encima de otra");
  await page.evaluate("document.querySelectorAll('dialog[open]').forEach((d) => d.close())");
  await page.waitFor("!document.querySelector('dialog[open]')");
  await page.evaluate("document.querySelector('[data-field-info]').click()");
  await page.waitFor("document.querySelector('#field-info-title')");
  assert.ok(await page.evaluate("(document.querySelector('.field-info-dialog, .field-info-panel').getAttribute('aria-labelledby')) === 'field-info-title'"));
});

test("los buscadores enseñan el foco igual que los demás campos", async () => {
  await page.send("Emulation.setFocusEmulationEnabled", { enabled: true });      // sin ventana, la página no se cree enfocada
  for (const [path, input] of [["/admin/search?q=red", ".search-box input"], ["/f/home/", ".filter input"], ["/home", ".home-search input"], ["/search", ".finder-box input"]]) {
    await page.go(BASE + path);
    await page.evaluate(`document.querySelector('${input}').focus()`);
    const ring = await page.evaluate(`(() => { for (let n = document.querySelector('${input}'); n; n = n.parentElement) {
      const s = getComputedStyle(n); if (s.outlineStyle === 'solid' && parseFloat(s.outlineWidth) >= 2) return s.outlineWidth + ' ' + s.outlineOffset; } return ''; })()`);
    assert.equal(ring, "2px 2px", `${path}: el anillo, alrededor de la caja`);
  }
});
