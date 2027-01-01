// Tests en un navegador de verdad: Personas y roles: la ficha de usuario, las vistas Paneles, la contraseña de otra cuenta y el alta. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("ficha de usuario: la barra de guardar sale al cambiar algo y se va al descartar", async () => {
  await page.go(`${BASE}/admin/users/list`);
  const href = await page.evaluate("document.querySelector('td.actions .row-buttons a.btn-icon')?.getAttribute('href')");
  assert.ok(href, "hay un enlace a una ficha");
  await page.go(`${BASE}${href}`);
  const bar = "document.querySelector('[data-record-save=\"user-form\"]')";
  assert.ok(await page.evaluate(`${bar}.classList.contains('is-idle')`), "sin cambios, sin barra");
  await page.evaluate(`(() => { const s = document.querySelector('select[name=role][form=user-form]');
    s.value = s.value === 'admin' ? 'user' : 'admin'; s.dispatchEvent(new Event('change', {bubbles: true})); })()`);
  await page.waitFor(`!${bar}.classList.contains('is-idle')`);
  await page.evaluate(`${bar}.querySelector('button[type=reset]').click()`);
  await page.waitFor(`${bar}.classList.contains('is-idle')`);
  await page.evaluate(`(() => { const i = document.querySelector('input[name=display_name]');
    i.value = 'Nombre desde el navegador'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor(`!${bar}.classList.contains('is-idle')`);
  await page.evaluate("window.__misma = 1");
  await page.evaluate(`${bar}.querySelector('button[type=submit]').click()`);
  await page.waitFor(`!!document.querySelector('.toast') && ${bar}.classList.contains('is-idle')`);
  assert.equal(await page.evaluate("document.querySelector('input[name=display_name]').value"), "Nombre desde el navegador");
  assert.equal(await page.evaluate("window.__misma"), 1, "guardar: sin recargar la web");
  noErrors(page);
});
test("roles, vista Paneles: elegir, pestañas, guardar, la estrella y borrar sin recargar la página", async () => {
  // Tres roles, creados como lo haría el formulario de Nuevo rol
  await page.go(`${BASE}/admin/access/roles/list`);
  await page.evaluate(`(async () => {
    const csrf = document.querySelector('input[name=_csrf]').value;
    for (const label of ['Alfa', 'Beta', 'Gamma']) {
      const body = new URLSearchParams({ _csrf: csrf, label, permissions: 'download' });
      await fetch('/admin/access/roles/new', { method: 'POST', body });
    }
  })()`);
  await page.go(`${BASE}/admin/access/roles/panel?role=alfa`);
  await page.evaluate("window.__sinRecargar = true");
  const kept = "window.__sinRecargar === true";
  // Elegir otro en la lista
  await page.evaluate("[...document.querySelectorAll('.panel-list .panel-item')].find((a) => a.textContent.includes('Gamma')).click()");
  await page.waitFor("document.querySelector('.panel-detail .panel-detail-title').textContent.trim() === 'Gamma'");
  assert.ok(await page.evaluate(kept), "elegir no recarga");
  assert.match(await page.evaluate("location.search"), /role=gamma/);
  // Pestaña Permisos y guardar
  await page.evaluate("[...document.querySelectorAll('.panel-detail .tabs a')].find((a) => a.textContent.startsWith('Permisos')).click()");
  await page.waitFor("!!document.querySelector('#role-tab-form input[value=upload]')");
  await page.evaluate("document.querySelector('#role-tab-form input[value=upload]').click(); document.querySelector('[data-record-save=role-tab-form] button[type=submit]').click()");
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Cambios guardados'))");
  assert.ok(await page.evaluate("document.querySelector('#role-tab-form input[value=upload]').checked"));
  assert.ok(await page.evaluate(kept), "guardar no recarga");
  // La estrella: Gamma pasa a ser el de las cuentas nuevas
  await page.evaluate("document.querySelector('.panel-detail .role-title button.role-star').click()");
  await page.waitFor("!!document.querySelector('.panel-detail .role-title .role-star.is-on')");
  assert.ok(await page.evaluate(kept), "la estrella no recarga");
  // Borrar Beta: el modal propio y fuera de la lista, sin recargar
  await page.evaluate("[...document.querySelectorAll('.panel-list .panel-item')].find((a) => a.textContent.includes('Beta')).click()");
  await page.waitFor("document.querySelector('.panel-detail .panel-detail-title').textContent.trim() === 'Beta'");
  await page.evaluate("[...document.querySelectorAll('.panel-detail .tabs a')].find((a) => a.textContent.startsWith('General')).click()");
  await page.waitFor("!!document.querySelector('.panel-detail .danger-zone')");
  await page.evaluate("[...document.querySelectorAll('.panel-detail button.btn-danger')].find((b) => b.textContent.includes('Eliminar')).click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("![...document.querySelectorAll('.panel-list .panel-item')].some((a) => a.textContent.includes('Beta'))");
  assert.ok(await page.evaluate(kept), "borrar no recarga");
  // Atrás vuelve a la ficha anterior, también sin recargar
  await page.evaluate("history.back()");
  await page.waitFor("location.search.includes('role=beta') || location.search.includes('role=gamma')");
  assert.ok(await page.evaluate(kept));
  noErrors(page);
});
test("la página de una persona: la lista a la izquierda filtra al escribir y lleva a otra", async () => {
  await page.go(`${BASE}/admin/users/list`);
  // El buscador sale con más de ocho: sin tantas, las que falten
  await page.evaluate(`(async () => {
    const csrf = document.querySelector('input[name=_csrf]').value;
    for (let i = 0; i < 9; i += 1) {
      await fetch('/admin/users/new', { method: 'POST', body: new URLSearchParams({ _csrf: csrf, username: 'lista' + i, source: 'local', role: 'none',
        password: 'Una-Clave-Larga-2026', repeat_password: 'Una-Clave-Larga-2026', enabled: 'on' }) });
    }
  })()`);
  await page.go(`${BASE}/admin/users/list?q=lista3`);
  await page.evaluate("document.querySelector('table.files .user-cell').click()");
  await page.waitFor("!!document.querySelector('.record-page .record-sub .tab.is-active')");
  await page.evaluate("const f = document.querySelector('[data-record-filter]'); f.value = 'LISTA5'; f.dispatchEvent(new Event('input', { bubbles: true }))");
  await page.waitFor("[...document.querySelectorAll('.record-sub .tab')].filter((a) => !a.hidden).length === 1");
  await page.evaluate("[...document.querySelectorAll('.record-sub .tab')].find((a) => !a.hidden).click()");
  await page.waitFor("document.querySelector('#record-title')?.textContent.trim() === 'lista5'");
  noErrors(page);
});
test("usuarios: se busca al escribir, sin perder el foco ni lo escrito mientras llega la respuesta", async () => {
  await page.go(`${BASE}/admin/users/list`);
  await page.evaluate("window.__misma = 1; document.querySelector('form.search input[name=q]').focus()");
  const field = "document.querySelector('form.search input[name=q]')";
  const before = await page.evaluate("history.length");
  const write = async (text) => { for (const c of text) await page.send("Input.insertText", { text: c }); };
  await write("ro");
  await page.waitFor("new URL(location.href).searchParams.get('q') === 'ro'");
  await write("o");                                          // sigue en el campo de la página nueva
  await page.waitFor("new URL(location.href).searchParams.get('q') === 'roo'");
  await write("t");
  await page.waitFor("new URL(location.href).searchParams.get('q') === 'root' && document.querySelectorAll('table.files tbody tr').length === 1");
  assert.deepEqual(await page.evaluate(`[${field}.value, document.activeElement === ${field}, ${field}.selectionStart, window.__misma, history.length]`),
                   ["root", true, 4, 1, before]);
  // Un desplegable también filtra solo
  await page.evaluate("const s = document.querySelector('form.search select[name=enabled]'); s.value = '0'; s.dispatchEvent(new Event('change', { bubbles: true }))");
  await page.waitFor("new URL(location.href).searchParams.get('enabled') === '0'");
  noErrors(page);
});
test("usuarios y grupos, vista Paneles: elegir y cambiar de pestaña sin recargar; lo que usa JavaScript sigue funcionando", async () => {
  await page.go(`${BASE}/admin/users/panel`);
  await page.evaluate("window.__sinRecargar = true");
  const kept = "window.__sinRecargar === true";
  // Elegir a ana: su ficha, con el selector de carpetas («Examinar») y la barra de uso puestos por el JavaScript
  // (por el nombre de usuario exacto: «Juan Pérez», importado antes, también contiene «an»)
  await page.evaluate("[...document.querySelectorAll('.panel-list .panel-item')].find((a) => a.querySelector('.panel-item-text .muted').textContent.trim() === 'ana').click()");
  // Ana ya puede ser la elegida al abrir (la primera de la lista): se espera a que llegue la ficha pedida, no la de antes
  await page.waitFor("location.search.includes('user_uid=') && document.querySelector('.panel-list .is-selected .panel-item-text .muted').textContent.trim() === 'ana'");
  assert.ok(await page.evaluate(kept), "elegir una persona no recarga");
  assert.ok(await page.evaluate("!!document.querySelector('.panel-detail input[name=home_path]').closest('.path-field').querySelector('.path-browse')"),
            "Examinar en el campo de la carpeta personal");
  // Pestaña Grupos y vuelta a Perfil; guardar el perfil
  const tab = (name) => page.evaluate(`[...document.querySelectorAll('.panel-detail .record-tabs > .tabs .tab')].find((b) => b.textContent.startsWith('${name}')).click()`);
  const open = "document.querySelector('.panel-detail .record-tabs > .tabs .tab.is-active').textContent";
  const choose = (name) => page.evaluate(`[...document.querySelectorAll('.panel-list .panel-item')].find((a) => a.querySelector('.panel-item-text .muted').textContent.trim() === '${name}').click()`);
  const chosen = (name) => page.waitFor(`document.querySelector('.panel-list .is-selected .panel-item-text .muted').textContent.trim() === '${name}'`);
  await tab("Grupos");
  await page.waitFor("location.search.includes('tab=groups')");
  // Elegir a otra persona deja abierta la misma pestaña
  await choose("root");
  await chosen("root");
  await page.waitFor(`${open} === 'Grupos'`);
  await choose("ana");
  await chosen("ana");
  await tab("Perfil");
  // Con algo sin guardar, elegir a otra persona pregunta antes; al cancelar, sigue lo escrito
  await page.evaluate("const i = document.querySelector('.panel-detail input[name=email]'); i.value = 'a@b.example'; i.dispatchEvent(new Event('input', { bubbles: true }))");
  await page.waitFor("!document.querySelector('.panel-detail .save-bar').classList.contains('is-idle')");
  await choose("root");
  await page.waitFor("!!document.querySelector('dialog[open]')");
  await page.evaluate("document.querySelector('dialog[open] [data-close], dialog[open] .sw-modal-actions .btn').click()");
  await page.waitFor("!document.querySelector('dialog[open]')");
  assert.equal(await page.evaluate("document.querySelector('.panel-detail input[name=email]').value"), "a@b.example");
  await page.evaluate("document.querySelector('.panel-detail input[name=display_name]').value = 'Ana Pruebas'; [...document.querySelectorAll('.panel-detail button')].find((b) => b.textContent.includes('Guardar')).click()");
  await page.waitFor("document.querySelector('.panel-detail .panel-detail-title').textContent.trim() === 'Ana Pruebas'");
  assert.ok(await page.evaluate(kept), "guardar el perfil no recarga");
  assert.ok(await page.evaluate("!!document.querySelector('.panel-detail .path-browse')"), "Examinar sigue tras guardar");

  // Grupos: dos, creados como en Nuevo grupo
  await page.evaluate(`(async () => {
    const csrf = document.querySelector('input[name=_csrf]').value;
    for (const name of ['ventas', 'compras']) {
      await fetch('/admin/groups/new', { method: 'POST', body: new URLSearchParams({ _csrf: csrf, label: name }) });
    }
  })()`);
  // Nuevo grupo: «Añadir miembro» busca personas y la elegida pasa a la lista («Quitar»), sin crear nada aún; un clic
  // en el buscador (que se queda con el foco) vuelve a abrirlo para añadir otra
  await page.go(`${BASE}/admin/groups/new`);
  // Crear sin nombre: no se envía y el campo queda marcado («Obligatorio.» debajo) hasta que se escribe
  await page.evaluate("window.__noEnviado = true; document.querySelector('.record-edit form button[type=submit]').click()");
  await page.waitFor("!!document.querySelector('label.is-missing input[name=label]')");
  assert.equal(await page.evaluate("document.querySelector('label.is-missing .field-missing').textContent"), "Obligatorio.");
  assert.ok(await page.evaluate("window.__noEnviado === true"), "sin nombre no se envía");
  await page.evaluate("const l = document.querySelector('input[name=label]'); l.value = 'Obra'; l.dispatchEvent(new Event('input', { bubbles: true }))");
  await page.waitFor("!document.querySelector('label.is-missing')");
  await page.evaluate("const i = document.querySelector('#new-group-member'); i.focus(); i.value = 'luis'; i.dispatchEvent(new Event('input', { bubbles: true }))");
  await page.waitFor("!!document.querySelector('.combo-opt:not(.is-done)')");
  await page.evaluate("document.querySelector('.combo-opt:not(.is-done)').dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); document.querySelector('.combo-opt:not(.is-done)').click()");
  await page.waitFor("document.querySelectorAll('.picked-member input[name=user_uids]').length === 1");
  assert.equal(await page.evaluate("document.querySelector('#new-group-member').value"), "", "el buscador queda vacío");
  assert.ok(await page.evaluate("!document.querySelector('#new-group-member').name"), "lo escrito no se envía");
  assert.ok(await page.evaluate("document.querySelector('.combo-menu').hidden"), "elegir cierra el desplegable");
  await page.evaluate("document.querySelector('#new-group-member').click()");
  await page.waitFor("!document.querySelector('.combo-menu').hidden && !!document.querySelector('.combo-opt')");
  await page.evaluate("document.querySelector('.picked-member [data-unpick]').click()");
  await page.waitFor("!document.querySelector('.picked-member')");

  await page.go(`${BASE}/admin/groups/panel`);
  await page.evaluate("window.__sinRecargar = true");
  await page.evaluate("[...document.querySelectorAll('.panel-list .panel-item')].find((a) => a.textContent.includes('ventas')).click()");
  await page.waitFor("document.querySelector('.panel-detail').textContent.includes('ventas') && location.search.includes('group_uid=')");
  assert.ok(await page.evaluate(kept), "elegir un grupo no recarga");
  noErrors(page);
});
test("cambiar la contraseña de otra cuenta en un modal: el error sale dentro y al acertar se cierra con un aviso", async () => {
  const LUIS = "document.querySelector('a[data-form-modal][aria-label$=\" luis\"]')";
  const field = (name) => `document.querySelector('dialog.form-modal input[name=${name}]')`;
  await page.go(`${BASE}/admin/users/list`);
  await page.evaluate("window.sinRecargar = true");
  await page.evaluate(`${LUIS}.click()`);
  await page.waitFor("document.querySelector('dialog.form-modal[open]')");
  assert.match(await page.evaluate("document.querySelector('dialog.form-modal .sw-modal-title').textContent"), /luis/);
  // El medidor también en el modal (llega después: SW.onWire), con las reglas de luis
  await page.waitFor("!document.querySelector('dialog.form-modal .password-meter').hidden");
  assert.ok(await page.evaluate("!!document.querySelector('dialog.form-modal .password-meter[data-user-uid]')"));
  // Dos que no coinciden: el error se ve en el modal, que sigue abierto
  await page.evaluate(`${field("password")}.value = 'Una-Clave-Larga-2026'; ${field("repeat_password")}.value = 'Otra-Distinta-2026'`);
  await page.evaluate("document.querySelector('dialog.form-modal button[type=submit]').click()");
  await page.waitFor("!document.querySelector('dialog.form-modal .js-form-error').hidden");
  assert.match(await page.evaluate("document.querySelector('dialog.form-modal .js-form-error').textContent"),
    /no coinciden/);
  // El 400 de esa respuesta (es un error de validación, como en los demás formularios JSON) lo anota el navegador en la
  // consola: es el esperado, se quita y cualquier otro sigue haciendo fallar el test
  const expected = page.errors.findIndex((e) => / 400 .*\/password$/.test(e));
  assert.notEqual(expected, -1);
  page.errors.splice(expected, 1);
  // Una buena: se cierra, sale el aviso y la página no se ha recargado
  await page.evaluate(`${field("repeat_password")}.value = 'Una-Clave-Larga-2026'`);
  await page.evaluate("document.querySelector('dialog.form-modal button[type=submit]').click()");
  await page.waitFor("!document.querySelector('dialog.form-modal')");
  await page.waitFor("[...document.querySelectorAll('.toast-text')].some((t) => t.textContent.includes('luis'))");
  assert.equal(await page.evaluate("window.sinRecargar"), true);
  // Desde Paneles también (sin que el panel cargue la página de la contraseña) y Esc lo cierra
  await page.go(`${BASE}/admin/users/panel`);
  await page.evaluate("[...document.querySelectorAll('.panel-list a')].find((a) => a.textContent.includes('luis')).click()");
  await page.waitFor("document.querySelector('.panel-detail a[data-form-modal]')");
  await page.evaluate("document.querySelector('.panel-detail a[data-form-modal]').click()");
  await page.waitFor("document.querySelector('dialog.form-modal[open]')");
  assert.ok(await page.evaluate("location.pathname.endsWith('/admin/users/panel')"));
  for (const type of ["rawKeyDown", "keyUp"]) {
    await page.send("Input.dispatchKeyEvent", { type, key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  }
  await page.waitFor("!document.querySelector('dialog.form-modal')");
  noErrors(page);
});
test("alta de usuario y probador de contraseñas: el medidor con el nombre que se escribe y Generar", async () => {
  await page.go(`${BASE}/admin/users/new`);
  await page.waitFor("!document.querySelector('.password-meter').hidden");
  await page.evaluate(`(() => {
    const name = document.querySelector('input[name=username]'); name.value = 'mariano';
    name.dispatchEvent(new Event('input', { bubbles: true }));
    const pw = document.querySelector('[data-password-new]'); pw.value = 'mariano-Clave-26!';
    pw.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("[...document.querySelectorAll('.password-meter-rules .is-bad')].some((li) => /nombre de usuario/.test(li.textContent))");
  await page.evaluate("document.querySelector('.js-pw-generate').click()");
  await page.waitFor("document.querySelector('.password-meter .password-strength').classList.contains('is-s4')");
  assert.ok(await page.evaluate(`document.querySelector('[data-password-new]').value ===
    document.querySelector('[data-password-repeat]').value`));
  // El probador: Generar con las reglas de la página, ya probada y con su barra
  await page.go(`${BASE}/admin/settings/passwords`);
  // En tiempo real, sin pulsar «Probar»
  await page.evaluate(`(() => { const i = document.querySelector('input[name=test_password]'); i.value = 'abc';
    i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("document.querySelector('.password-test-result .password-strength').classList.contains('is-s0')");
  await page.evaluate(`(() => { const i = document.querySelector('input[name=test_password]'); i.value = 'Tr4n-qu1L0!casa-larga';
    i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("!document.querySelector('.password-test-result .password-strength').classList.contains('is-s0')");
  await page.evaluate("document.querySelector('.password-test-form .js-pw-generate').click()");
  await page.waitFor("!document.querySelector('.password-test-result').hidden");
  await page.waitFor("document.querySelector('.password-test-result .password-strength').classList.contains('is-s4')");
  assert.ok(await page.evaluate("document.querySelector('input[name=test_password]').value.length >= 20"));
  noErrors(page);
});

test("un error al guardar: se abre su pestaña, sale junto al campo y se va al corregirlo", async () => {
  await page.go(`${BASE}/admin/users/list`);
  await page.go(BASE + await page.evaluate("document.querySelector('td.actions .row-buttons a.btn-icon').getAttribute('href')"));
  const field = "document.querySelector('input[name=home_path][form=user-form]')";
  await page.evaluate(`(() => { const i = ${field}; i.value = '\\\\\\\\nas\\\\x';
    i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.evaluate("document.querySelector('[data-record-save=\"user-form\"] button[type=submit]').click()");
  await page.waitFor("document.querySelector('.form-error')");
  assert.equal(await page.evaluate(`${field}.value`), "\\\\nas\\x", "lo escrito sigue ahí");
  assert.ok(await page.evaluate(`${field}.offsetParent !== null`), "su pestaña es la abierta");
  assert.equal(await page.evaluate(`${field}.getAttribute('aria-invalid')`), "true");
  assert.match(await page.evaluate(`document.getElementById(${field}.getAttribute('aria-describedby').split(' ').pop()).textContent`),
    /ruta de red/);
  assert.equal(await page.evaluate("document.querySelectorAll('.toast-error').length"), 0);
  await page.evaluate(`(() => { const i = ${field}; i.value = ''; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor(`!${field}.hasAttribute('aria-invalid')`);
  assert.equal(await page.evaluate(`!!${field}.closest('.has-error')`), false);
  // Lo escrito sigue sin guardar (la barra está) y Descartar vuelve a la ficha guardada
  const bar = "document.querySelector('[data-record-save=\"user-form\"]')";
  assert.equal(await page.evaluate(`${bar}.classList.contains('is-idle')`), false);
  await page.evaluate(`${bar}.querySelector('button[type=reset]').click()`);
  await page.waitFor(`!document.querySelector('.form-error') && ${bar}.classList.contains('is-idle')`);
  page.errors.splice(0, page.errors.length, ...page.errors.filter((e) => !/ 400 .*\/admin\/users\//.test(e)));
  noErrors(page);
});

test("las preguntas llevan su tono: desactivar en naranja, eliminar en rojo", async () => {
  await page.go(`${BASE}/admin/users/list`);
  await page.go(BASE + await page.evaluate("document.querySelector('a[data-form-modal][aria-label$=\" luis\"]').getAttribute('href').split('/password')[0]"));
  const ask = async (action) => {
    await page.evaluate(`document.querySelector('form[action$="/${action}"] button').click()`);
    await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
    const cls = await page.evaluate("document.querySelector('dialog.sw-modal[open]').className");
    await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=cancel]').click()");
    await page.waitFor("!document.querySelector('dialog.sw-modal')");
    return cls;
  };
  assert.match(await ask("status"), /is-warn/);
  assert.match(await ask("delete"), /is-danger/);
  noErrors(page);
});
