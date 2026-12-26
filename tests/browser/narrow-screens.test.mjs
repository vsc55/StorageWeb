// La web en un móvil (390 px) y en una tableta (768 px): nada se sale de la pantalla, los nombres se leen y se ve en
// qué página se está.
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { BASE, PAGES, signedIn } from "./common.mjs";

const page = signedIn("root");

async function resize(width) {
  await page.send("Emulation.setDeviceMetricsOverride", { width, height: 900, deviceScaleFactor: 1, mobile: false });
  await page.waitFor(`innerWidth === ${width}`);
}
/** Lo que la página se sale a lo ancho, en px (0 = nada). Las tablas se reajustan en el fotograma siguiente: se le da un
 * segundo para acabar en 0. */
async function overflow() {
  const over = "document.documentElement.scrollWidth - innerWidth";
  try {
    await page.waitFor(`(${over}) <= 0`, 1000);
    return 0;
  } catch {
    return page.evaluate(over);
  }
}
/** El elemento que se sale (el más interior), para el mensaje del fallo; lo que se desplaza dentro de su caja no cuenta. */
const culprit = () => page.evaluate(`(() => {
  const out = (el) => el.getBoundingClientRect().right > innerWidth + 0.5;
  const held = (el) => { while ((el = el.parentElement) && el !== document.body) if (getComputedStyle(el).overflowX !== 'visible') return true; return false; };
  const el = [...document.querySelectorAll('.app-main *')].filter((e) => out(e) && !held(e)).pop();
  return el ? el.parentElement.className + ' > ' + el.outerHTML.slice(0, 160) : 'sin elemento a la vista';
})()`);
afterEach(async () => {
  await page.send("Emulation.clearDeviceMetricsOverride");
  assert.deepEqual(page.errors, [], "errores en la consola");
});

for (const width of [390, 768]) {
  test(`a ${width} px ninguna página se sale de la pantalla, en ninguna de sus pestañas`, async () => {
    await resize(width);
    const wide = [];
    for (const path of PAGES) {
      await page.go(BASE + path);
      // Cada pestaña de la página (sus paneles se enseñan al pulsarla; los que se piden al abrirla, al llegar)
      const count = await page.evaluate("document.querySelectorAll('.js-tabs > .tabs .tab').length");
      for (let i = 0; i < Math.max(count, 1); i += 1) {
        if (count) await page.evaluate(`document.querySelectorAll('.js-tabs > .tabs .tab')[${i}].click()`);
        await page.waitFor("![...document.querySelectorAll('[data-tab-load]')].some((el) => el.offsetParent)");
        // Un desplegable cerrado también cuenta: abierto es como se usa
        await page.evaluate("document.querySelectorAll('.profile-more').forEach((d) => { d.open = true; })");
        const over = await overflow();
        if (over > 0) wide.push(`${path} (pestaña ${i}): +${over} px, ${await culprit()}`);
      }
    }
    assert.deepEqual(wide, []);
  });
}

test("Usuarios y Grupos: el nombre tiene sitio y no se parte letra a letra; si no cabe todo, se desplaza la tabla", async () => {
  for (const path of ["/admin/users/list", "/admin/groups/list"]) {
    await page.go(BASE + path);
    for (const width of [1366, 1024, 768, 390]) {
      await resize(width);
      await page.waitFor("document.querySelector('td.name').offsetWidth >= 190");
      assert.equal(await overflow(), 0, `${path} a ${width} px se sale de la pantalla`);
      const cut = await page.evaluate(`(() => { const t = document.querySelector('.table-fit > table');
        return t.querySelector('td.actions').getBoundingClientRect().right - t.parentElement.getBoundingClientRect().right; })()`);
      assert.ok(cut <= 1, `${path} a ${width} px: las acciones, siempre a la vista (${cut} px fuera)`);
    }
  }
});

test("en los paneles, si la ficha va debajo de la lista, la lista ocupa todo el ancho; si va al lado, no crece", async () => {
  for (const path of ["/admin/users/panel", "/admin/groups/panel", "/admin/access/roles/panel"]) {
    await page.go(BASE + path);
    for (const width of [390, 760, 800, 1000, 1600]) {
      await resize(width);
      const gap = await page.evaluate(`(() => { const box = document.querySelector('.master-detail');
        const [list, detail] = ['.panel-list', '.panel-detail'].map((s) => box.querySelector(s).getBoundingClientRect());
        return detail.top >= list.bottom - 1 ? box.clientWidth - list.width : Math.max(0, list.width - 340); })()`);
      assert.ok(gap <= 1, `${path} a ${width} px: a la lista le faltan o le sobran ${gap} px`);
    }
  }
});

test("en un móvil, la zona y la página de ahora están a la vista, también al ir a otra sin recargar", async () => {
  await resize(390);
  const visible = `[".rail", ".zone-nav ul"].every((bar) => { const b = document.querySelector(bar).getBoundingClientRect();
    const r = document.querySelector(bar + " [aria-current], " + bar + " .is-current").getBoundingClientRect();
    return r.left >= b.left - 1 && r.right <= b.right + 1; })`;
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor(visible);
  await page.evaluate("window.__misma = 1; SW.nav.go('/admin/settings/notifications')");
  await page.waitFor(`location.pathname === '/admin/settings/notifications' && window.__misma === 1 && ${visible}`);
});

test("en un móvil, una confirmación con un botón largo enseña también «Cancelar»", async () => {
  await resize(390);
  await page.go(`${BASE}/home`);
  await page.evaluate("void SW.confirm('¿Seguro?', { ok: 'Restablecer todos los ajustes web a los predeterminados', danger: true })");
  const inside = await page.evaluate(`(() => { const d = document.querySelector('dialog[open]'); const b = d.getBoundingClientRect();
    return [...d.querySelectorAll('button')].map((x) => { const r = x.getBoundingClientRect(); return r.left >= b.left && r.right <= b.right; }); })()`);
  assert.deepEqual(inside, [true, true]);
  await page.press("Escape", { code: "Escape" });
});
