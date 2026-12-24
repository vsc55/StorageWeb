// Tests en un navegador de verdad: los formularios de ajustes: la barra de guardar y sus borradores, Descartar, F5, las etiquetas, «Por página», soltar ficheros y la ficha ⓘ. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("cambiar un ajuste marca el campo y despierta la barra de guardar", async () => {
  await page.go(`${BASE}/admin/settings/appearance`);
  assert.ok(await page.evaluate("document.querySelector('[data-save-bar]').classList.contains('is-idle')"));
  await page.evaluate(`(() => { const i = document.querySelector('input[name=tables_folder_page_size]');
                               i.value = '300'; i.dispatchEvent(new Event('input', {bubbles: true}));
                               i.dispatchEvent(new Event('change', {bubbles: true})); })()`);
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  assert.ok(await page.evaluate("!!document.querySelector('.is-dirty')"));
  noErrors(page);
});
test("vista previa: las extensiones son etiquetas; añadir una avisa y Descartar la quita", async () => {
  // Sin borradores de los tests de antes: con ellos, Descartar pregunta primero (descarta los de todas las páginas)
  await page.go(`${BASE}/admin/settings/preview`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/preview`);
  await page.waitFor("document.querySelectorAll('.tags .tag').length > 5");
  const hasZzz = "[...document.querySelectorAll('.tags .tag')].some((t) => t.firstChild.textContent === 'zzz')";
  await page.evaluate(`(() => { const i = document.querySelector('.tags-input'); i.value = 'zzz';
                               i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); })()`);
  await page.waitFor(hasZzz);
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  // Descartar (forms.js) vuelve el campo a lo de antes y las etiquetas se repintan (swRenderTags de tag-list.js)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`!(${hasZzz})`);
  await page.waitFor("document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  noErrors(page);
});
test("tablas y listas: «Por página» de serie sigue a las opciones (quitar la elegida pasa a la anterior) y sin opciones no se guarda", async () => {
  await page.go(`${BASE}/admin/settings/appearance`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/appearance`);
  const list = "document.querySelector('textarea[name=tables_page_sizes]').nextElementSibling";
  const select = "document.querySelector('select[name=tables_per_page]')";
  const options = `[...${select}.options].map((o) => o.value).join(',')`;
  const remove = (n) => page.evaluate(`[...${list}.querySelectorAll('.tag')].find((t) => t.firstChild.textContent === '${n}').querySelector('.tag-remove').click()`);
  const add = (n) => page.evaluate(`(() => { const i = ${list}.querySelector('.tags-input'); i.value = '${n}';
                                             i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); })()`);
  assert.equal(await page.evaluate(options), "10,25,50,100,250,500");
  assert.equal(await page.evaluate(`${select}.value`), "25");
  await remove("25");                                                   // la elegida: pasa a la anterior
  assert.equal(await page.evaluate(`${select}.value`), "10");
  assert.equal(await page.evaluate(options), "10,50,100,250,500");
  await remove("10");                                                   // sin anterior: la siguiente
  assert.equal(await page.evaluate(`${select}.value`), "50");
  await add("30");                                                      // aparece en su sitio (en orden)
  assert.equal(await page.evaluate(options), "30,50,100,250,500");
  assert.equal(await page.evaluate(`${select}.value`), "50");
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  for (const n of ["30", "50", "100", "250", "500"]) await remove(n);
  assert.equal(await page.evaluate(`${select}.options.length`), 0);
  // Sin opciones: Guardar no envía y el campo dice por qué
  await page.evaluate("window.__misma = 1; document.querySelector('[data-save-bar] button[type=submit]').click()");
  assert.equal(await page.evaluate("window.__misma"), 1, "no se envió");
  assert.ok(await page.evaluate(`${list}.querySelector('.tags-input').validationMessage.length > 0`), "dice por qué");
  // Descartar lo deja como estaba (y el desplegable con él, sin la marca de «sin guardar»)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`${select}.options.length === 6`);
  assert.equal(await page.evaluate(`${select}.value`), "25");
  await page.waitFor("!document.querySelector('.is-dirty')");
  // Quitar la elegida y volver a ponerla: el desplegable recupera la de antes (no se quedó «sin guardar»)
  await remove("25");
  assert.equal(await page.evaluate(`${select}.value`), "10");
  await add("25");
  assert.equal(await page.evaluate(`${select}.value`), "25");
  await page.waitFor("document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  // Pero si se elige otra a mano, ya no se recupera
  await remove("25");
  await page.evaluate(`(() => { const s = ${select}; s.value = '50'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await add("25");
  assert.equal(await page.evaluate(`${select}.value`), "50");
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`${select}.value === '25'`);
  // La barra de guardar, en la columna de los ajustes (no debajo de las pestañas)
  await remove("10");
  const lefts = await page.evaluate("JSON.stringify([document.querySelector('[data-save-bar]').getBoundingClientRect().left, document.querySelector('.tab-panel:not([hidden])').getBoundingClientRect().left])");
  const [barLeft, panelLeft] = JSON.parse(lefts);
  assert.ok(Math.abs(barLeft - panelLeft) <= 2, "la barra empieza donde los ajustes: " + lefts);
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  noErrors(page);
});
test("apariencia: las zonas de soltar el logo y las fotos (data-dropzone de admin/forms/dropzone.js) esconden su botón Subir", async () => {
  await page.go(`${BASE}/admin/settings/appearance`);
  for (const form of ["logo-upload", "login-image-upload", "brand-link-image-upload"]) {
    assert.ok(await page.evaluate(`document.querySelector('[data-dropzone-submit][form=${form}]').hidden`), form);
  }
  noErrors(page);
});
test("ubicaciones: cambiar solo una opción (Búsqueda) cuenta como cambio sin guardar", async () => {
  // Las opciones cuentan por cuál está marcada, no por su valor (SW.formState, admin/forms.js): antes, cambiar solo
  // «Búsqueda» no marcaba la ficha ni pedía confirmación al salir
  await page.go(`${BASE}/admin/locations/new?type=sftp`);
  await page.waitFor("!!document.querySelector('#loc-form input[name=search_mode]')");
  const changed = "document.querySelector('.record-edit').classList.contains('is-changed')";
  assert.equal(await page.evaluate(changed), false);
  const pick = (value) => page.evaluate(`(() => { const r = document.querySelector('#loc-form input[name=search_mode][value=${value}]');
    r.click(); r.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const before = await page.evaluate("document.querySelector('#loc-form input[name=search_mode]:checked').value");
  await pick(before === "off" ? "names" : "off");
  await page.waitFor(changed);
  await pick(before);
  await page.waitFor(`!(${changed})`);
  noErrors(page);
});
test("un borrador no pisa lo que se guardó después por otro lado (registrar una aplicación, otra pestaña…)", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  const set = (name, value) => `(() => { const i = document.querySelector('[name=${name}]'); i.value = '${value}';
    i.dispatchEvent(new Event('input', {bubbles: true})); i.dispatchEvent(new Event('change', {bubbles: true})); })()`;
  await page.evaluate(set("notifications_remind_hours", "48"));
  await page.evaluate(set("notifications_language", "en"));
  await page.waitFor("document.querySelectorAll('form .is-dirty').length === 2");
  // Por detrás (como el registro en Entra ID, que guarda solo): otro valor guardado en uno de los dos campos
  const saved = await page.evaluate(`(async () => {
    const data = new FormData(document.querySelector('form.settings-form'));
    data.set('notifications_remind_hours', '12'); data.set('notifications_language', '');
    const r = await fetch(location.pathname, {method: 'POST', body: data, redirect: 'manual'});
    return r.type === 'opaqueredirect' || r.status === 302; })()`);
  assert.ok(saved, "guardado por detrás");
  await page.go(`${BASE}/admin/settings/files`);
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.waitFor("!!document.querySelector('[name=notifications_remind_hours]')");
  assert.equal(await page.evaluate("document.querySelector('[name=notifications_remind_hours]').value"), "12",
    "el campo cambiado en el servidor enseña lo guardado");
  assert.equal(await page.evaluate("document.querySelector('[name=notifications_language]').value"), "en",
    "lo demás del borrador sigue");
  assert.equal(await page.evaluate("document.querySelectorAll('form .is-dirty').length"), 1);
  // Lo deja como estaba: descarta el borrador y vuelve a guardar las 24 h de serie
  await page.evaluate(`(async () => {
    localStorage.removeItem('sw.drafts:' + SW.csrf);
    const data = new FormData(document.querySelector('form.settings-form'));
    data.set('notifications_remind_hours', '24'); data.set('notifications_language', '');
    await fetch(location.pathname, {method: 'POST', body: data, redirect: 'manual'}); })()`);
  noErrors(page);
});
test("F5 enseña lo guardado: ni lo elegido sin guardar ni un campo cambiado se quedan al recargar", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  // La tarjeta del modo cuenta es un ajuste: elegirla es un cambio sin guardar
  const own = "document.querySelector('input[name=notifications_email_login_app][value=own]')";
  await page.evaluate(`${own}.click()`);
  assert.ok(await page.evaluate(`${own}.checked`));
  await page.waitFor("document.querySelectorAll('form .is-dirty').length > 0");
  // Y un campo del formulario cambiado sin guardar
  await page.evaluate(`(() => { const i = document.querySelector('[name=notifications_remind_hours]'); i.value = '7';
    i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  // F5 de verdad (la recarga del navegador, que restaura lo que había en los campos; location.reload() no lo hace)
  await page.markPrevious();
  await page.send("Page.reload", {});
  await page.newDocument();
  await page.waitFor("!!document.querySelector('[name=notifications_remind_hours]')");
  assert.ok(await page.evaluate("document.querySelector('input[name=notifications_email_login_app][value=public]').checked"), "lo guardado");
  assert.equal(await page.evaluate("document.querySelector('[name=notifications_remind_hours]').value"), "24");
  assert.equal(await page.evaluate("document.querySelectorAll('form .is-dirty').length"), 0);
  noErrors(page);
});
test("ajustes: ⓘ abre la ficha (diálogo o panel), el nombre del campo enfoca el campo y un sí/no que depende de otro", async () => {
  await page.go(`${BASE}/admin/settings/general`);
  // Pulsar el nombre de un campo con ⓘ delante: el foco va al campo (el <label> no es del botón)
  await page.evaluate("localStorage.removeItem('sw.field-info.mode'); document.querySelector('[data-field-info=app_name]').closest('label').querySelector('.label-row').click()");
  assert.equal(await page.evaluate("document.activeElement && document.activeElement.name"), "app_name");
  assert.equal(await page.evaluate("!!document.querySelector('.field-info-dialog')"), false, "no abre la ficha");
  // ⓘ del idioma: diálogo centrado con sus valores (las opciones del desplegable)
  await page.evaluate("document.querySelector('[data-field-info=default_locale]').click()");
  await page.waitFor("document.querySelector('.field-info-dialog[open]')");
  assert.ok(await page.evaluate("[...document.querySelectorAll('.field-info-values code')].map((c) => c.textContent).join(',')").then((v) => /en/.test(v) && /es/.test(v)));
  await page.evaluate("document.querySelector('.fi [data-fi-tab=env]').click()");
  assert.match(await page.evaluate("document.querySelector('[data-fi-panel=env]:not([hidden]) pre').textContent"), /^STORAGEWEB_DEFAULT_LOCALE=/);
  // A panel: se queda al pulsar ⓘ en otro campo; Esc lo cierra
  await page.evaluate("document.querySelector('.fi [data-fi-mode]').click()");
  await page.waitFor("document.querySelector('.field-info-panel') && !document.querySelector('.field-info-dialog')");
  await page.evaluate("document.querySelector('[data-field-info=app_name]').click()");
  await page.waitFor("document.querySelector('.field-info-panel #field-info-path') && document.querySelector('.field-info-panel #field-info-path').textContent === 'app_name'");
  await page.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await page.waitFor("!document.querySelector('.field-info-panel')");
  await page.evaluate("localStorage.removeItem('sw.field-info.mode')");
  // Vista previa: con «Abrir los archivos en el navegador» apagado, los que dependen de él no se pueden cambiar
  await page.go(`${BASE}/admin/settings/preview`);
  await page.evaluate("document.querySelector('input[name=preview_enabled]').click()");
  await page.waitFor("document.querySelector('input[name=preview_images]').closest('label').classList.contains('is-needs-off')");
  const before = await page.evaluate("document.querySelector('input[name=preview_images]').checked");
  await page.evaluate("document.querySelector('input[name=preview_images]').click()");
  assert.equal(await page.evaluate("document.querySelector('input[name=preview_images]').checked"), before, "no cambia");
  await page.evaluate("document.querySelector('input[name=preview_enabled]').click()");
  await page.waitFor("!document.querySelector('input[name=preview_images]').closest('label').classList.contains('is-needs-off')");
  // Un campo de número que depende de una casilla (Enlaces → Ajustes, los días): atenuado, en solo lectura (se envía)
  await page.go(`${BASE}/admin/settings/links`);
  const days = "document.querySelector('input[name=links_default_days]')";
  const links = "document.querySelector('input[name=links_enabled]')";
  if (!(await page.evaluate(`${links}.checked`))) await page.evaluate(`${links}.click()`);
  await page.waitFor(`!${days}.readOnly && !${days}.closest('label').classList.contains('is-needs-off')`);
  await page.evaluate(`${links}.click()`);
  await page.waitFor(`${days}.readOnly && ${days}.closest('label').classList.contains('is-needs-off') && !${days}.disabled`);
  await page.evaluate(`${links}.click()`);
  await page.waitFor(`!${days}.readOnly`);
  noErrors(page);
});

test("general: el buscador de la zona horaria calcula en el navegador la diferencia con UTC de lo que enseña", async () => {
  await page.go(`${BASE}/admin/settings/general`);
  const input = "document.querySelector('input[name=timezone]')";
  const typed = (text) => `(() => { const i = ${input}; i.focus(); i.value = ${JSON.stringify(text)};
                                     i.dispatchEvent(new Event("input", {bubbles: true})); })()`;
  // Por ciudad: Madrid, con su diferencia (UTC+01:00 o +02:00, según el horario de verano) y la hora de allí
  await page.evaluate(typed("madrid"));
  await page.waitFor("[...document.querySelectorAll('.combo-opt')].some((o) => o.textContent.includes('Madrid'))");
  const side = await page.evaluate("[...document.querySelectorAll('.combo-opt')].find((o) => o.textContent.includes('Madrid')).querySelector('.combo-side').textContent");
  assert.match(side, /^UTC\+0[12]:00 · \d/);
  // Por diferencia: «+09» encuentra Tokio (sin horario de verano: siempre UTC+09:00)
  await page.evaluate(typed("+09"));
  await page.waitFor("[...document.querySelectorAll('.combo-opt')].some((o) => o.textContent.includes('Tokio') || o.textContent.includes('Tokyo'))");
  assert.ok(await page.evaluate("[...document.querySelectorAll('.combo-opt .combo-side')].every((s) => s.textContent.startsWith('UTC+09:00'))"));
  await page.evaluate(`${input}.blur()`);
  noErrors(page);
});
test("archivos → ocultos: añadir un patrón de un clic y probar una ruta con lo escrito, sin guardar", async () => {
  await page.go(`${BASE}/admin/settings/files`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/files`);
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith('Ocultos')).click()");
  await page.waitFor("!!document.querySelector('[data-files-suggest] button[data-pattern=\"@eaDir/\"]')");
  // De un clic: pasa a la lista (sin guardar) y el botón desaparece
  await page.evaluate("document.querySelector('[data-files-suggest] button[data-pattern=\"@eaDir/\"]').click()");
  await page.waitFor("[...document.querySelectorAll('.tags .tag')].some((t) => t.firstChild.textContent === '@eaDir/')");
  assert.ok(await page.evaluate("document.querySelector('[data-files-suggest] button[data-pattern=\"@eaDir/\"]').hidden"));
  assert.ok(await page.evaluate("!!document.querySelector('.is-dirty')"), "la lista queda sin guardar");
  // Probar una ruta: con el patrón recién añadido (aún sin guardar) la ruta queda oculta, y dice por qué
  await page.evaluate(`(() => { const i = document.querySelector('[data-files-probe-input]');
                               i.value = 'Fotos/@eaDir/miniatura.jpg'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor("document.querySelectorAll('[data-files-probe-results] li').length === 1");
  const line = await page.evaluate("document.querySelector('[data-files-probe-results] li').textContent");
  assert.match(line, /oculto/);
  assert.match(line, /@eaDir\//);
  // Intro la deja en la lista de probadas y vacía la caja (no envía el formulario de los ajustes)
  await page.evaluate(`document.querySelector('[data-files-probe-input]').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))`);
  await page.waitFor("document.querySelector('[data-files-probe-input]').value === ''");
  assert.equal(await page.evaluate("location.pathname"), "/admin/settings/files");
  await page.evaluate("localStorage.clear()");
  noErrors(page);
});
