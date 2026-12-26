// Tests en un navegador de verdad: Sistema → Copias de seguridad, la pestaña Retención. Lo lanza
// tests/integration/web/test_browser.py contra un servidor real (STORAGEWEB_TEST_URL), como el resto (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
const URL_BACKUPS = `${BASE}/admin/settings/backups`;
const openTab = (label) => page.evaluate(
  `[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith(${JSON.stringify(label)})).click()`);
const visible = (selector) => `document.querySelector('${selector}').offsetParent !== null`;
const count = (place) => `document.querySelector('#bk-forecast-${place} .bk-forecast-figures strong').textContent.trim()`;

test("copias: la retención dice lo que habrá con los números sin guardar, y qué copias se irían, y deja proteger", async () => {
  await page.go(URL_BACKUPS);
  await openTab("Retención");
  const before = await page.evaluate(count("backup"));
  await page.click('[data-retention-panel="backup"] [data-retention-preset="7,0,0,0,0"]');
  await page.waitFor(`${count("backup")} === '7'`);
  assert.notEqual(before, "7", "de serie, la equilibrada");
  assert.equal(await page.evaluate("document.querySelector('[name=maintenance_backup_keep_daily_count]').value"), "0");
  assert.equal(await page.evaluate(`document.querySelector('[data-retention-panel="backup"] [data-retention-preset="7,0,0,0,0"]').getAttribute('aria-pressed')`), "true");
  // Un número a mano: ninguna de las políticas ya hechas, y otra cuenta
  await page.evaluate(`(() => { const i = document.querySelector('[name=maintenance_backup_keep_count]');
    i.value = '1'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor(`${count("backup")} === '1'`);
  assert.ok(await page.evaluate(`!document.querySelector('[data-retention-panel="backup"] [data-retention-preset][aria-pressed="true"]')`));
  // Las hechas a mano: con la casilla, dejan de estar entre las que nunca se eliminan solas
  assert.ok(await page.evaluate(visible("[data-retention-manual]")));
  await page.click("[name=maintenance_backup_rotate_manual]");
  await page.waitFor(`!(${visible("[data-retention-manual]")})`);
  await page.click("[name=maintenance_backup_rotate_manual]");
  // Las que se irían, sin guardar nada; al proteger una desde la ventana, se queda
  await page.click("[data-retention-preview]");
  const modal = "document.querySelector('dialog.bk-leaving-modal[open]')";
  const going = (n) => page.waitFor(`!!${modal} && ${modal}.querySelectorAll('.is-gone button[name=protected]').length === ${n}`);
  await going(2);
  await page.evaluate(`${modal}.querySelector('.is-gone button[name=protected]').click()`);
  await going(1);
  assert.match(await page.evaluate(`${modal}.querySelector('.is-kept').textContent`), /Protegida/);
  // Y se deja de proteger ahí mismo, entre las que se quedan
  await page.evaluate(`${modal}.querySelector('.is-kept button.is-pinned').click()`);
  await going(2);
  await page.evaluate(`${modal}.querySelector('.is-gone button[name=protected]').click()`);
  await going(1);
  await page.evaluate(`${modal}.querySelector('[data-close]').click()`);
  await page.waitFor(`!${modal}`);
  await page.waitFor("document.querySelector('#bk-protected-count').textContent.trim().startsWith('1 ')");
  assert.equal(await page.evaluate("document.querySelector('[name=maintenance_backup_keep_count]').value"), "1", "lo escrito sigue ahí");
  // En Copias, la protegida lo dice y se deja de proteger sin recargar
  await openTab("Copias");
  await page.evaluate("window.__misma = 1");
  await page.click("#backups button.is-pinned");
  await page.waitFor("!document.querySelector('#backups button.is-pinned')");
  // Lo demás de una copia, en su menú: Restaurar lo cierra y abre su pestaña
  await page.evaluate("(() => { const m = document.querySelector('#backups .bk-more'); m.open = true; m.querySelector('[data-bk-restore]').click(); })()");
  await page.waitFor("!document.querySelector('#backups .bk-more[open]') && document.querySelector('.js-tabs .tabs .tab.is-active').textContent.trim().startsWith('Restaurar')");
  assert.equal(await page.evaluate("window.__misma"), 1);
  noErrors(page);
});

test("copias: Ahora dice hasta dónde se puede volver y lo que viene, y lleva a la retención", async () => {
  await page.go(URL_BACKUPS);
  await openTab("Ahora");
  const step = (n) => page.evaluate(`(() => { const s = [...document.querySelectorAll('.bk-reach > li')][${n}].querySelector('.bk-reach-places');
    return [s.children.length, s.querySelectorAll('.is-done').length]; })()`);
  const [places, done] = await step(1);
  assert.ok(places === 14 && done >= 1 && done < 14, `una al día: ${done} de ${places}`);
  assert.match(await page.evaluate("document.querySelector('#bk-reach-title').textContent"), /Puedes volver/);
  assert.match(await page.evaluate("document.querySelector('.bk-upcoming').textContent"), /Ninguna copia automática programada/);
  await page.click('#bk-now [data-bk-tab="#bk-retention"]');
  await page.waitFor(visible("#bk-retention"));
  noErrors(page);
});

test("copias: los escalones de fuera del servidor son otros", async () => {
  await page.go(URL_BACKUPS);
  await openTab("Retención");
  await page.click('[data-retention-place="offsite"]');
  await page.waitFor(`${visible('[data-retention-panel="offsite"]')} && !(${visible('[data-retention-panel="backup"]')})`);
  assert.ok(!(await page.evaluate(visible("[data-retention-preview]"))), "sin una ubicación, nada que mirar allí");
  const here = await page.evaluate("document.querySelector('[name=maintenance_backup_keep_yearly_count]').value");
  await page.click('[data-retention-panel="offsite"] [data-retention-preset="14,31,26,24,10"]');
  await page.waitFor("document.querySelector('[name=maintenance_offsite_keep_yearly_count]').value === '10'");
  assert.equal(await page.evaluate("document.querySelector('[name=maintenance_backup_keep_yearly_count]').value"), here);
  noErrors(page);
});
