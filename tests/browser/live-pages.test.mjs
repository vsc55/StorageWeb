// Tests en un navegador de verdad: las páginas que se ponen al día solas (static/js/live.js) tocan solo lo que cambia
// (static/js/patch.js). Los lanza tests/integration/web/test_browser.py contra un servidor real (STORAGEWEB_TEST_URL).
import assert from "node:assert/strict";
import { before, test } from "node:test";

import { BASE, noErrors, openBrowser, PASSWORD, signedIn } from "./common.mjs";

const page = signedIn("root");

/** Las páginas con partes que se ponen al día (``live_parts`` en su plantilla): una nueva se añade aquí. */
const LIVE_PAGES = [
  ...["security_status", "audit", "blocking", "integrity", "integrity?view=groups", "integrity?view=folders", "apps", "vscode",
    "vulnerabilities", "sessions"].map((key) => `/admin/settings/${key}`),
  "/profile/activity?view=table", "/profile/activity?view=timeline", "/recent", "/recent?view=folders", "/recent?view=story",
  "/recent?view=calendar", "/trash?view=list", "/trash?view=explorer",
  // el Resumen (admin/overview), con cada forma de enseñar Tendencias y Espacio
  ...["zones", "pending", "security", "trends&layout=one", "trends&layout=each", "space&layout=list", "space&layout=forecast",
    "space&layout=usage"].map((view) => `/admin/?view=${view}`),
];

/** Abre todas las pestañas de la página una vez y espera a lo que traen al abrirse. */
async function openEveryTab() {
  const count = await page.evaluate("document.querySelectorAll('.js-tabs .tabs .tab').length");
  for (let i = 0; i < count; i++) await page.evaluate(`document.querySelectorAll('.js-tabs .tabs .tab')[${i}].click()`);
  await page.waitFor("!document.querySelector('.app-main [data-tab-load]')");
}

/** Pide la página otra vez, la compara como live.js y dice qué se ha tocado (vacío: nada). */
const TOUCHED = `(async () => {
  const cfg = JSON.parse(document.getElementById('live-config').textContent);
  if (!cfg.parts) return ['no dice sus partes'];
  const url = new URL(location.href);
  if (document.querySelector('[data-live-query]')) url.searchParams.set('summary', '1');
  const fresh = await SW.pageDocument(url.pathname + url.search);
  const said = (n) => (n.outerHTML || n.nodeValue || '').replace(/\\s+/g, ' ').slice(0, 200);
  const seen = [];
  const watch = new MutationObserver(() => {});
  watch.observe(document.querySelector('.app-main'), { childList: true, subtree: true, attributes: true, attributeOldValue: true });
  const result = SW.patchParts(cfg.parts, fresh);
  for (const r of watch.takeRecords()) {
    if (r.target.closest('.tabs')) continue;                 // el punto de cada pestaña se pinta otra vez
    r.removedNodes.forEach((n) => seen.push('quita ' + said(n)));
    r.addedNodes.forEach((n) => seen.push('pone ' + said(n)));
    if (r.type === 'attributes' && r.target.getAttribute(r.attributeName) !== r.oldValue) seen.push(r.attributeName + '=' + r.oldValue + ' en ' + said(r.target));
  }
  watch.disconnect();
  if (result.missing || result.held) seen.push(JSON.stringify(result));
  return seen;
})()`;

const post = (path, fields) => page.evaluate(`SW.fetch('${path}', { method: 'POST', redirect: 'manual', body: new URLSearchParams(${JSON.stringify(fields)}) }).then((r) => r.status)`);
const newToken = (label) => post("/profile/tokens", { label, scope: "read", days: "30" });
const newFolder = (name) => post("/mkdir/home/", { name });
/** Un intento de entrar fallido, desde otro navegador (sin la sesión de la página). */
async function failedSignIn(username) {
  const form = await fetch(`${BASE}/login?show_page=1`);
  const cookie = form.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ");
  const csrf = /name="_csrf" value="([^"]+)"/.exec(await form.text())[1];
  await fetch(`${BASE}/login`, { method: "POST", redirect: "manual", headers: { cookie }, body: new URLSearchParams({ _csrf: csrf, username, password: "no es esta" }) });
}

// Otra sesión abierta: así Sesiones y tokens tiene también su barra de las elegidas
before(async () => {
  const other = await openBrowser();
  try { await other.login(BASE, "ana", PASSWORD); } finally { await other.close(); }
});

for (const path of LIVE_PAGES) {
  test(`página viva: ${path} no toca nada si no hay nada nuevo`, async () => {
    await page.go(`${BASE}${path}`);
    await page.waitFor("!!SW.live.state()");
    await openEveryTab();
    assert.deepEqual(await page.evaluate(TOUCHED), []);
    noErrors(page);
  });
}

/** Lo que pasa por detrás en cada página y dónde se tiene que ver. */
const CHANGES = [
  ["/admin/settings/security_status", () => failedSignIn("vivo-estado"), "document.querySelector('#security-events').textContent.includes('vivo-estado')"],
  ["/admin/settings/blocking", () => failedSignIn("vivo-bloqueos"), "document.querySelector('#blk-now').textContent.includes('vivo-bloqueos')"],
  ["/admin/settings/apps", () => newToken("vivo-apps"), "document.querySelector('#apps-now').textContent.includes('vivo-apps')"],
  ["/admin/settings/sessions", () => newToken("vivo-sesiones"), "['#sessions-now', '#sessions-tokens'].every((s) => document.querySelector(s).textContent.includes('vivo-sesiones'))"],
  ["/profile/activity?view=table", () => newToken("vivo-tabla"), "document.querySelector('table[data-table=my-activity] tbody').innerHTML.includes('vivo-tabla') || document.querySelector('#activity-data').textContent.includes('vivo-tabla')"],
  ["/profile/activity?view=timeline", () => newToken("vivo-linea"), "document.querySelector('#act-timeline').textContent.includes('vivo-linea')"],
  ["/trash?view=list", async () => { await newFolder("vivo-lista"); await post("/delete/home/vivo-lista", {}); }, "!!document.querySelector('#trash-table tr.is-new') && document.querySelector('#trash-table').textContent.includes('vivo-lista')"],
  ["/trash?view=explorer", async () => { await newFolder("vivo-arbol"); await post("/delete/home/vivo-arbol", {}); }, "document.querySelector('#trash-pick').textContent.includes('vivo-arbol')"],
];
for (const [path, change, arrived] of CHANGES) {
  test(`página viva: ${path} enseña lo nuevo sin volver a montarse`, async () => {
    if (path.startsWith("/trash")) { await newFolder("vivo-antes"); await post("/delete/home/vivo-antes", {}); }     // que no esté vacía
    await page.go(`${BASE}${path}`);
    await page.waitFor("!!SW.live.state()");
    const parts = await page.evaluate(`(() => {
      document.querySelector('.app-main').swMark = 'misma';
      const parts = JSON.parse(document.getElementById('live-config').textContent).parts.split(', ').map((s) => document.querySelector(s)).filter(Boolean);
      parts.forEach((el) => { el.swMark = 'misma'; });
      window.__parts = parts;
      return parts.length;
    })()`);
    assert.ok(parts > 0);
    await change();
    await page.evaluate("SW.live.ask()");
    await page.waitFor(arrived);
    assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "misma", "la página no se vuelve a montar");
    assert.ok(await page.evaluate("window.__parts.every((el) => el.isConnected)"), "ni ninguna de sus partes");
    assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso");
    assert.deepEqual(await page.evaluate("SW.component.pending()"), []);
    assert.deepEqual(await page.evaluate(TOUCHED), [], "y ha quedado como la del servidor");
    noErrors(page);
  });
}

test("página viva: en Sesiones, una fila abierta sigue abierta aunque cambie lo que dice", async () => {
  await page.go(`${BASE}/admin/settings/sessions?tab=sessions`);
  await page.waitFor("!!document.querySelector('#sessions-list [data-detail-toggle]')");
  const said = await page.evaluate(`(() => {
    const list = document.querySelector('#sessions-list');
    const fresh = document.importNode(list, true);
    list.querySelector('[data-detail-toggle]').click();
    const [row, detail] = [fresh.querySelector('tr[data-key]:not(.people-group):not([data-detail])'), fresh.querySelector('tr[data-detail]')];
    row.cells[row.cells.length - 2].textContent = 'otra hora';
    detail.querySelector('.detail-big').textContent = 'otra cosa';
    SW.patch(list.querySelector('tbody'), fresh.querySelector('tbody'));
    const now = document.querySelector('#sessions-list tr[data-detail]');
    return [now.hidden, now.textContent.includes('otra cosa'), document.querySelector('#sessions-list [data-detail-toggle]').getAttribute('aria-expanded')];
  })()`);
  assert.deepEqual(said, [false, true, "true"]);
  noErrors(page);
});

test("página viva: en Bloqueos se pone al día sin tocar lo que se está escribiendo ni avisar", async () => {
  await page.go(`${BASE}/admin/settings/blocking`);
  await page.waitFor("!!document.querySelector('.js-tabs .tabs .tab')");
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'Direcciones').click()");
  await page.evaluate("(() => { const f = document.querySelector('#blk-ip-rules input[name=network]'); f.focus(); f.value = '203.0.113.'; })()");
  await post("/admin/settings/blocking/ip", { kind: "ban", network: "198.51.100.77", minutes: "60", note: "viva" });
  await page.evaluate("SW.live.ask()");
  await page.waitFor("document.querySelector('#blk-ip-rules tbody').textContent.includes('198.51.100.77')");
  assert.ok(await page.evaluate("document.activeElement.name === 'network' && document.activeElement.value === '203.0.113.'"));
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false);
  await page.evaluate("document.activeElement.value = ''");
  noErrors(page);
});

test("página viva: al cambiar una parte se conservan lo marcado, lo desplegado, el foco y lo escrito", async () => {
  await page.go(`${BASE}/admin/settings/security_status`);
  const said = await page.evaluate(`(() => {
    const make = (html) => { const box = document.createElement('section'); box.innerHTML = html; return box; };
    const row = (key, text) => '<div class="row" data-key="' + key + '"><input type="checkbox" name="ids" value="' + key + '"><b>' + text + '</b></div>';
    const now = make('<p>1 caso</p><details><summary>Más</summary><i>dentro</i></details><input name="q" value=""><button class="btn is-ok">Ir</button>' + row('a', 'uno') + row('b', 'dos') + row('c', 'tres'));
    document.querySelector('.app-main').appendChild(now);
    const [details, q, b] = [now.querySelector('details'), now.querySelector('[name=q]'), now.querySelector('[data-key=b]')];
    details.open = true; q.value = 'a medias'; q.focus(); b.querySelector('input').checked = true;
    // Entra «d» arriba, se va «a», «c» pasa delante de «b» y «b» dice otra cosa
    const held = SW.patch(now, make('<p>2 casos</p><details><summary>Más</summary><i>dentro, cambiado</i></details><input name="q" value=""><button class="btn is-bad">Ir</button>' + row('d', 'nueva') + row('c', 'tres') + row('b', 'dos bis')));
    const out = { held, keys: [...now.querySelectorAll('.row')].map((r) => r.dataset.key).join(), same: now.querySelector('[data-key=b]') === b,
      ticked: b.querySelector('input').checked, text: b.textContent, open: details.isConnected && details.open, inside: details.querySelector('i').textContent,
      typed: document.activeElement === q && q.value, first: now.querySelector('p').textContent, tone: now.querySelector('button').className };
    // El campo que se está escribiendo cambia en el servidor: se deja y se dice
    out.field = SW.patch(now, make('<p>2 casos</p><input name="q" value="otra cosa">')) && q.isConnected && q.value;
    now.remove();
    return out;
  })()`);
  assert.deepEqual(said, { held: false, keys: "d,c,b", same: true, ticked: true, text: "dos bis", open: true, inside: "dentro, cambiado",
    typed: "a medias", first: "2 casos", tone: "btn is-bad", field: "a medias" });
  noErrors(page);
});
