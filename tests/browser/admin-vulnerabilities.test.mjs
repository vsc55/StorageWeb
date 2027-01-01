// Tests en un navegador de verdad: Seguridad → Vulnerabilidades: la comprobación, la banda, la tabla y las dependencias. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("vulnerabilidades: barra de progreso, segundo plano, la banda, la tabla por estados y las dependencias", async () => {
  await page.go(`${BASE}/admin/settings/vulnerabilities`);
  const start = "document.getElementById('advisories-start')";
  await page.evaluate(`${start}.click()`);
  await page.waitFor("document.querySelector('dialog.adv-check-modal[open] .adv-check-seg')");
  // A quién pregunta: PyPI y npm en la primera fase
  await page.waitFor("document.querySelector('.adv-check-src.is-now')");
  assert.ok(await page.evaluate("document.querySelector('.adv-check-src.is-now').textContent.includes('pypi.org')"));
  assert.ok(await page.evaluate(`${start}.disabled`), "no se puede pulsar otra vez mientras dura");
  assert.ok(await page.evaluate("document.querySelector('#advisories-band').classList.contains('is-running')"), "la banda, comprobando");
  // «Seguir en segundo plano» cierra el modal; la comprobación sigue y «Ver el progreso» la trae al frente
  await page.evaluate("document.querySelector('dialog.adv-check-modal [data-adv-background]').click()");
  await page.waitFor("!document.querySelector('dialog.adv-check-modal')");
  assert.ok(await page.evaluate("!document.getElementById('advisories-show').hidden"));
  await page.evaluate("document.getElementById('advisories-show').click()");
  await page.waitFor("document.querySelector('dialog.adv-check-modal[open] .adv-check-seg')");
  // Al acabar sin nada de seguridad (aquí, todo al día) el modal se cierra solo, con un aviso, y la página se pone al
  // día: la banda en verde y los filtros enganchados (con vulnerabilidades se quedaría abierto con el resultado)
  await page.waitFor("!document.querySelector('dialog.adv-check-modal')", 15000);
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Todo en orden'))");
  await page.waitFor("document.querySelector('.adv-filters[data-wired]') && document.readyState === 'complete'", 15000);
  assert.ok(await page.evaluate(`!${start}.disabled && !${start}.hidden`));
  assert.ok(await page.evaluate("document.querySelector('#advisories-band').classList.contains('is-ok')"), "todo en orden");
  // La flecha del botón abre el menú con cada cuánto se comprueba sola y el enlace a la Programación
  await page.evaluate("document.querySelector('.adv-more-btn').click()");
  assert.ok(await page.evaluate("document.querySelector('details.adv-more').open && !!document.querySelector('.adv-menu a[href*=schedule-vulnerability_check]')"));
  await page.evaluate("document.querySelector('.adv-more-btn').click()");
  // De serie, «Listas para actualizar», «Esperando» y «Con vulnerabilidades» encendidas a la vez (aquí, ninguna: el
  // aviso de vacío); «Todas» enseña las dos y apaga las otras; volver a encender una la filtra
  const rowsShown = "[...document.querySelectorAll('[data-adv-all] tbody tr.adv-row')].filter((r) => !r.hidden).length";
  const mode = (m) => `document.querySelector('[data-adv-filter="${m}"]')`;
  assert.equal(await page.evaluate(`${mode("ready")}.getAttribute('aria-pressed')`), "true", "de serie");
  assert.equal(await page.evaluate(`${mode("wait")}.getAttribute('aria-pressed')`), "true", "de serie");
  assert.equal(await page.evaluate(`${mode("vulns")}.getAttribute('aria-pressed')`), "true", "las dos");
  assert.equal(await page.evaluate(rowsShown), 0);
  assert.ok(await page.evaluate("!document.querySelector('[data-adv-none]').hidden"), "dice que ninguna");
  assert.ok(await page.evaluate("document.querySelector('.adv-table-box').hidden"), "sin tabla vacía");
  await page.evaluate(`${mode("all")}.click()`);
  assert.equal(await page.evaluate(rowsShown), 2);
  assert.ok(await page.evaluate("!document.querySelector('.adv-table-box').hidden"), "vuelve con filas");
  // Una sola tabla, con la fila de título de cada estado que tiene filas (aquí, solo «Al día»)
  assert.equal(await page.evaluate("[...document.querySelectorAll('tr.adv-sep')].filter((r) => !r.hidden).map((r) => r.dataset.advSep).join(',')"), "ok");
  assert.equal(await page.evaluate(`${mode("ready")}.getAttribute('aria-pressed')`), "false");
  assert.equal(await page.evaluate("localStorage.getItem('sw.advisories.view')"), "all");
  // «Recargar» de la tabla cambia solo sus filas (la página no se vuelve a montar) y se filtran igual
  await page.evaluate(`(() => {
    document.querySelector('#advisories').swOld = 1;
    window.__advBody = document.querySelector('#advisories [data-reload]').swTable.tBodies[0];
    document.querySelector('#advisories [data-reload]').click();
  })()`);
  await page.waitFor("window.__advBody && !document.contains(window.__advBody) && !document.querySelector('#advisories [data-reload].is-busy')");
  assert.equal(await page.evaluate("document.querySelector('#advisories').swOld"), 1, "la misma página");
  assert.equal(await page.evaluate(rowsShown), 2);
  await page.evaluate(`${mode("vulns")}.click()`);
  assert.equal(await page.evaluate(rowsShown), 0);
  assert.equal(await page.evaluate(`${mode("all")}.getAttribute('aria-pressed')`), "false");
  assert.ok(await page.evaluate("document.querySelector('tr.adv-sep').hidden"), "sin filas, sin título");
  await page.evaluate(`${mode("all")}.click()`);
  // 1 · El Origen de alfa se abre: flota (no lo corta el desplazamiento de la tabla) con el camino StorageWeb → zeta → alfa
  const why = "[...document.querySelectorAll('details.adv-why')].find((d) => d.closest('tr').cells[0].textContent.trim() === 'alfa')";
  await page.evaluate(`${why}.querySelector('summary').click()`);
  await page.waitFor(`${why}.open && ${why}.querySelector('.adv-why-body.is-floating')`);
  assert.equal(await page.evaluate(`[...${why}.querySelectorAll('.adv-path .adv-step')].map((s) => s.textContent.trim()).join('>')`),
    "StorageWeb>zeta>alfa 1.9.0");
  assert.ok(await page.evaluate(`${why}.closest('tr').classList.contains('is-why')`), "la fila, resaltada");
  // 3 · «Ver el diagrama»: alfa en el centro, zeta a su izquierda; pulsar zeta lo centra en ella
  await page.evaluate(`${why}.querySelector('[data-adv-diagram]').click()`);
  await page.waitFor("document.querySelector('dialog.adv-graph-modal[open] .adv-gnode.is-me')");
  assert.ok(await page.evaluate("!document.querySelector('details.adv-why[open]')"), "el globo se cierra");
  assert.equal(await page.evaluate("document.querySelector('.adv-graph-modal .adv-gnode.is-me').textContent.trim().startsWith('alfa')"), true);
  await page.evaluate("[...document.querySelectorAll('.adv-graph-modal button.adv-gnode')].find((b) => b.textContent.includes('zeta')).click()");
  await page.waitFor("document.querySelector('.adv-graph-modal .sw-modal-title').textContent.includes('zeta')");
  assert.ok(await page.evaluate("[...document.querySelectorAll('.adv-graph-modal .adv-gnode')].some((b) => b.textContent.includes('StorageWeb'))"));
  await page.evaluate("document.querySelector('dialog.adv-graph-modal .adv-graph-close').click()");
  await page.waitFor("!document.querySelector('dialog.adv-graph-modal')");
  // Cargada de una vez (no sin recargar) con un filtro puesto: sus piezas se preparan al cargar el script
  await page.evaluate("localStorage.setItem('sw.advisories.view', 'ready,wait')");
  await page.go(`${BASE}/admin/settings/vulnerabilities?view=diagram`);
  await page.waitFor("document.querySelector('[data-adv-full][data-adv-ready]') && document.querySelector('[data-adv-full]').classList.contains('is-empty') && !document.querySelector('[data-adv-none]').hidden");
  await page.evaluate("localStorage.setItem('sw.advisories.view', 'all')");
  // 2 · El árbol: StorageWeb → Siempre → zeta → alfa; el buscador deja lo que se llama así y lo que lleva a ello
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=tree\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-tree]') && document.querySelector('.adv-filters[data-wired]')");
  assert.ok(await page.evaluate("!!document.querySelector('#dep-pypi-zeta #dep-pypi-alfa')"), "alfa cuelga de zeta");
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'alf';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("!document.getElementById('dep-pypi-alfa').hidden && !document.getElementById('dep-pypi-zeta').hidden"));
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'nada-asi';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("document.querySelector('.adv-tree-box').hidden && !document.querySelector('[data-adv-none]').hidden"));
  // 4 · El diagrama completo: StorageWeb → zeta → alfa; el buscador marca la buscada; pulsarla abre su diagrama
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=diagram\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-full] .adv-gnode[data-fold=alfa]')");
  assert.ok(await page.evaluate("!!document.querySelector('[data-adv-full] path[data-from=\"@storageweb\"][data-to=pypi-zeta]') && !!document.querySelector('[data-adv-full] path[data-from=pypi-zeta][data-to=pypi-alfa]')"));
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'alf';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("document.querySelector('.adv-gnode[data-fold=alfa]').classList.contains('is-found') && document.querySelector('.adv-gnode[data-fold=zeta]').classList.contains('is-dim')"));
  // Se mueve: arrastrar una caja la cambia de sitio y su flecha la sigue; ese clic no abre su diagrama
  assert.ok(await page.evaluate(`(() => {
    const n = document.querySelector('.adv-gnode[data-fold=zeta]'), w = n.closest('.adv-graph-canvas');
    const r = n.getBoundingClientRect(), left = n.style.left;
    const path = w.querySelector('path[data-to=pypi-zeta]'), d = path.getAttribute('d');
    n.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, clientX: r.x + 5, clientY: r.y + 5, pointerId: 1 }));
    w.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.x + 65, clientY: r.y + 45, pointerId: 1 }));
    w.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 1 }));
    n.click();
    return n.style.left !== left && path.getAttribute('d') !== d && !document.querySelector('dialog.adv-graph-modal');
  })()`), "se arrastra");
  // Plegar: lo que cuelga de zeta (alfa) se va y el botón dice cuántas; «Desplegar todo» lo trae; «Plegar todo», fuera
  await page.evaluate("document.querySelector('[data-adv-fold=pypi-zeta]').click()");
  await page.waitFor("!document.querySelector('.adv-gnode[data-fold=alfa]') && document.querySelector('[data-adv-fold=pypi-zeta]').textContent === '+1'");
  assert.ok(await page.evaluate("!document.querySelector('dialog.adv-graph-modal')"), "plegar no abre el diagrama");
  await page.evaluate("document.querySelector('[data-adv-fold-all=expand]').click()");
  await page.waitFor("!!document.querySelector('.adv-gnode[data-fold=alfa]')");
  await page.evaluate("document.querySelector('[data-adv-fold-all=collapse]').click()");
  await page.waitFor("!document.querySelector('.adv-gnode[data-fold=alfa]')");
  await page.evaluate("document.querySelector('[data-adv-fold-all=expand]').click()");
  await page.waitFor("!!document.querySelector('.adv-gnode[data-fold=alfa]')");
  // De arriba abajo: zeta, debajo de StorageWeb (y no a su derecha: cada fila, centrada); y de vuelta, de izquierda a
  // derecha
  await page.evaluate("document.querySelector('[data-adv-dir=v]').click()");
  await page.waitFor(`(() => { const a = document.querySelector('.adv-gnode[data-key="@storageweb"]'), b = document.querySelector('.adv-gnode[data-fold=zeta]');
    return a && b && parseFloat(b.style.top) > parseFloat(a.style.top)
      && parseFloat(b.style.left) < parseFloat(a.style.left) + parseFloat(a.style.width); })()`);
  await page.evaluate("document.querySelector('[data-adv-dir=h]').click()");
  await page.waitFor("parseFloat(document.querySelector('.adv-gnode[data-fold=zeta]').style.left) > 0");
  // «Mostrar»: una ficha apagada se recuerda (aquí no hay de desarrollar: no cambia nada)
  await page.evaluate("document.querySelector('[data-adv-show=\"@tools\"]').click()");
  assert.equal(await page.evaluate("localStorage.getItem('sw.advisories.diagram.hide')"), "@tools");
  await page.evaluate("document.querySelector('[data-adv-show=\"@storageweb\"]').click(); document.querySelector('[data-adv-show=\"@nobody\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-full]').classList.contains('is-empty-show') && document.querySelector('.adv-full-empty').offsetParent && document.querySelector('.adv-show-menu summary').offsetParent");
  assert.ok(await page.evaluate("document.querySelector('[data-adv-none]').hidden"), "no es cosa de los filtros");
  await page.evaluate("document.querySelector('[data-adv-show=\"@storageweb\"]').click(); document.querySelector('[data-adv-show=\"@nobody\"]').click()");
  await page.waitFor("!document.querySelector('[data-adv-full]').classList.contains('is-empty')");
  await page.evaluate("document.querySelector('[data-adv-show=\"@tools\"]').click()");
  // Lo movido se recuerda (por orientación) y «Recolocar» lo olvida; «Ampliar» lo pone en toda la ventana y Esc lo
  // devuelve
  assert.ok(await page.evaluate("(localStorage.getItem('sw.advisories.diagram.pos:h') || '').includes('zeta')"), "posición guardada");
  await page.evaluate("document.querySelector('[data-adv-reset-pos]').click()");
  assert.equal(await page.evaluate("localStorage.getItem('sw.advisories.diagram.pos:h')"), null);
  // Zoom: alejar lo pone por debajo de 100 % (y se recuerda); «Recolocar» no lo cambia (usa lo que se ve con él);
  // el número lo devuelve al 100 %
  await page.evaluate("document.querySelector('[data-adv-zoom=out]').click()");
  await page.waitFor("parseFloat(document.querySelector('.adv-full-canvas').style.zoom) < 1");
  const zoomed = await page.evaluate("document.querySelector('.adv-full-canvas').style.zoom");
  await page.evaluate("document.querySelector('[data-adv-reset-pos]').click()");
  assert.equal(await page.evaluate("document.querySelector('.adv-full-canvas').style.zoom"), zoomed, "Recolocar no cambia el zoom");
  await page.waitFor("parseFloat(document.querySelector('.adv-full-canvas').style.zoom) < 1");
  assert.ok(await page.evaluate("parseFloat(localStorage.getItem('sw.advisories.diagram.zoom')) < 1"), "zoom recordado");
  await page.evaluate("document.querySelector('[data-adv-zoom=reset]').click()");
  await page.waitFor("parseFloat(document.querySelector('.adv-full-canvas').style.zoom) === 1 && localStorage.getItem('sw.advisories.diagram.zoom') === null");
  await page.evaluate("document.querySelector('[data-adv-max]').click()");
  await page.waitFor("document.querySelector('[data-adv-full]').classList.contains('is-max') && getComputedStyle(document.querySelector('[data-adv-full]')).position === 'fixed'");
  await page.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))");
  await page.waitFor("!document.querySelector('[data-adv-full]').classList.contains('is-max')");
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'alf';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  // Con un filtro (no «Todas»), solo lo que lo tiene y su camino: aquí, nada (el aviso de vacío); «Todas», de nuevo todo
  await page.evaluate(`${mode("ready")}.click()`);
  await page.waitFor("document.querySelector('[data-adv-full]').classList.contains('is-empty') && !document.querySelector('[data-adv-none]').hidden");
  await page.evaluate(`${mode("all")}.click()`);
  await page.waitFor("!document.querySelector('[data-adv-full]').classList.contains('is-empty') && !!document.querySelector('.adv-gnode[data-fold=alfa].is-found')");
  await page.evaluate("document.querySelector('.adv-gnode[data-fold=alfa]').click()");
  await page.waitFor("document.querySelector('dialog.adv-graph-modal[open] .adv-gnode.is-me')");
  await page.evaluate("document.querySelector('dialog.adv-graph-modal .adv-graph-close').click()");
  await page.waitFor("!document.querySelector('dialog.adv-graph-modal')");
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=table\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-table]')");
  // Otra comprobación, que ahora trae una vulnerabilidad en alfa: el modal se queda abierto con el resultado y «Ver
  // las que tienen vulnerabilidades» lleva a la tabla con solo esas (tras cambiar de vista sin recargar, el script de
  // la página se vuelve a preparar: antes de eso, el botón enviaría el formulario sin JavaScript)
  await page.waitFor("document.querySelector('.adv-filters[data-wired]')");
  await page.evaluate(`${start}.click()`);
  await page.waitFor("document.querySelector('dialog.adv-check-modal[open] .adv-check-result')", 20000);
  assert.ok(await page.evaluate("document.querySelector('.adv-check-result').textContent.includes('1 vulnerabilidad conocida')"));
  assert.ok(await page.evaluate("document.querySelector('.adv-check-facts').textContent.includes('alfa')"));
  await page.evaluate("[...document.querySelectorAll('dialog.adv-check-modal .sw-modal-actions button')].pop().click()");
  await page.waitFor("!document.querySelector('dialog.adv-check-modal') && document.querySelector('[data-adv-table]') && document.querySelector('.adv-filters[data-wired]') && document.querySelector('[data-adv-filter=all]').getAttribute('aria-pressed') === 'false' && document.querySelector('[data-adv-filter=vulns]').getAttribute('aria-pressed') === 'true'");
  await page.waitFor(`${rowsShown} === 1`);
  // La vista Diagrama cargada de una vez con una vulnerable: se dibuja (el orden del script) y la marca, con su aviso
  await page.go(`${BASE}/admin/settings/vulnerabilities?view=diagram`);
  await page.waitFor("document.querySelector('.adv-gnode[data-fold=alfa].is-state-bad')");
  assert.ok(await page.evaluate("document.querySelector('.adv-gnode[data-fold=alfa]').title.includes('GHSA-prue-ba00-0001')"));
  assert.ok(await page.evaluate("document.querySelector('.adv-gnode[data-fold=alfa]').title.includes('1 vulnerabilidades')"), "cuántas tiene, en su caja");
  await page.evaluate("document.querySelector('.adv-gnode[data-fold=alfa]').click()");
  await page.waitFor("document.querySelector('dialog.adv-graph-modal[open] .adv-graph-vulns:not([hidden])')");
  assert.ok(await page.evaluate("document.querySelector('dialog.adv-graph-modal').textContent.includes('1 vulnerabilidades')"), "y en su diagrama");
  assert.ok(await page.evaluate("document.querySelector('.adv-graph-vulns').textContent.includes('GHSA-prue-ba00-0001')"));
  assert.equal(await page.evaluate("document.querySelector('.adv-graph-vulns .adv-cve a').href"),
    "https://www.cve.org/CVERecord?id=CVE-2026-00001", "su CVE, directo a su ficha");
  await page.evaluate("document.querySelector('dialog.adv-graph-modal .adv-graph-close').click()");
  await page.waitFor("!document.querySelector('dialog.adv-graph-modal')");
  await page.evaluate("localStorage.setItem('sw.advisories.view', 'all')");
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=table\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-table]')");
  noErrors(page);
});
