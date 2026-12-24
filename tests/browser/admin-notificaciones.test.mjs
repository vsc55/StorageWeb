// Tests en un navegador de verdad: Sistema → Notificaciones: el correo, la prueba, Microsoft 365 y qué se avisa. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("modo Cuenta guardado: cambiar «Enviar a» saca la barra de guardar", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  const save = (method, auth) => page.evaluate(`(async () => {
    const data = new FormData(document.querySelector('form.settings-form'));
    data.set('notifications_email_method', '${method}'); data.set('notifications_email_graph_auth', '${auth}'); data.set('notifications_email_login_app', 'public');
    const r = await fetch(location.pathname, {method: 'POST', body: data, redirect: 'manual'});
    return r.type === 'opaqueredirect' || r.status === 302; })()`);
  assert.ok(await save("graph", "user"), "guardado en modo cuenta");
  await page.go(`${BASE}/admin/settings/notifications`);
  assert.ok(await page.evaluate("document.querySelector('input[name=notifications_email_graph_auth][value=user]').checked"));
  const to = "document.querySelector('[name=notifications_email_to]').nextElementSibling.querySelector('.tags-input')";
  await page.evaluate(`(() => { const i = ${to}; i.value = 'ops@example.com';
    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); })()`);
  await page.waitFor("document.querySelectorAll('form .is-dirty').length > 0");
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  // Lo deja como estaba
  await page.evaluate("localStorage.removeItem('sw-drafts:' + SW.csrf)");
  assert.ok(await save("smtp", "app"));
  noErrors(page);
});
test("la notificación de prueba se envía sin recargar la página y su resultado sale como aviso", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.evaluate("window.__misma = 1");
  // Teams sin configurar: sin botón de prueba (no tendría con qué enviar); su formulario, si se envía, lo dice en un
  // aviso y la página es la misma
  assert.ok(await page.evaluate("!document.querySelector('button[form=notify-test-teams]')"), "sin botón hasta configurarlo");
  await page.evaluate("document.getElementById('notify-test-teams').requestSubmit()");
  await page.waitFor("!!document.querySelector('.toast-error')");
  assert.match(await page.evaluate("document.querySelector('.toast-error').textContent"), /todavía no está configurado/);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  // «Enviar a» son etiquetas de correo: una dirección con Intro se añade; algo que no lo es, no
  const to = "document.querySelector('[name=notifications_email_to]').nextElementSibling.querySelector('.tags-input')";
  assert.ok(await page.evaluate(`!!${to} && ${to}.getAttribute('role') === 'combobox'`), "con buscador");
  // Buscar por el nombre: el desplegable ofrece la cuenta con su dirección; elegirla la añade
  await page.evaluate(`(() => { const i = ${to}; i.focus(); i.value = 'luis'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor("[...document.querySelectorAll('.tags .combo-menu:not([hidden]) .combo-opt')].some((o) => o.textContent.includes('luis@example.com'))", 10000);
  await page.evaluate("[...document.querySelectorAll('.tags .combo-menu .combo-opt')].find((o) => o.textContent.includes('luis@example.com')).click()");
  assert.match(await page.evaluate("document.querySelector('[name=notifications_email_to]').value"), /luis@example\.com/);
  // El remitente, un campo suelto: también busca, y lo buscado nunca va en la URL (es un POST)
  const sender = "document.querySelector('[name=notifications_email_sender]')";
  await page.evaluate(`(() => { const i = ${sender}; i.focus(); i.value = 'gil'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor(`!!${sender}.closest('.combo-holder').querySelector('.combo-menu:not([hidden]) .combo-opt')`, 10000);
  await page.evaluate(`${sender}.closest('.combo-holder').querySelector('.combo-opt').click()`);
  assert.equal(await page.evaluate(`${sender}.value`), "luis@example.com");
  const typeIn = (text) => page.evaluate(`(() => { const i = ${to}; i.value = ${JSON.stringify(text)};
    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return i.validationMessage; })()`);
  assert.equal(await typeIn("ops@example.com"), "");
  assert.match(await page.evaluate("document.querySelector('[name=notifications_email_to]').value"), /ops@example\.com/);
  assert.match(await typeIn("noesuncorreo"), /no es una dirección de correo/);
  // Escribir para buscar no esconde las que ya están (en las de correo, lo escrito es un nombre, no un filtro)
  await page.evaluate(`(() => { const i = ${to}; i.value = 'zz'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  assert.ok(await page.evaluate("[...document.querySelector('[name=notifications_email_to]').nextElementSibling.querySelectorAll('.tag')].every((x) => !x.hidden)"));
  // «Chats» de Telegram, también etiquetas: un número o @canal con Intro; otra cosa, no
  const chats = "document.querySelector('[name=notifications_telegram_chats]').nextElementSibling.querySelector('.tags-input')";
  const chatIn = (text) => page.evaluate(`(() => { const i = ${chats}; i.value = ${JSON.stringify(text)};
    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return i.validationMessage; })()`);
  assert.equal(await chatIn("-1001234567890"), "");
  assert.match(await page.evaluate("document.querySelector('[name=notifications_telegram_chats]').value"), /-1001234567890/);
  assert.match(await chatIn("hola mundo"), /no es un chat/);
  await page.evaluate(`(() => { ${chats}.value = ''; })()`);
  await page.evaluate(`(() => { ${to}.value = ''; ${sender}.value = ''; localStorage.removeItem('sw-drafts:' + SW.csrf); })()`);
  // Renovar una parte con un selector que lleva comas dentro (:is(a, b)): la de ese campo, sin tocar lo demás
  await page.evaluate("document.querySelector('[name=notifications_email_sender]').closest('label').__vieja = 1");
  await page.evaluate("SW.swapParts(':is(label, .field):has(#f-notifications-email-sender)')");
  await page.waitFor("!document.querySelector('[name=notifications_email_sender]').closest('label').__vieja");
  assert.equal(await page.evaluate("window.__misma"), 1);
  // Probar la conexión de Microsoft 365 (aquí, sin configurar): el resultado en una línea, renovada sin recargar
  await page.evaluate("document.getElementById('m365-check-form').requestSubmit()");
  await page.waitFor("!!document.querySelector('#notify-email-state [data-check-result]')");
  assert.equal(await page.evaluate("window.__misma"), 1, "probar la conexión tampoco recarga");
  // Sus detalles, en un modal que se cierra
  await page.evaluate("document.querySelector('[data-open-dialog=m365-check-details]').click()");
  await page.waitFor("document.getElementById('m365-check-details').open");
  assert.ok(await page.evaluate("document.querySelectorAll('#m365-check-details .check-list li').length > 0"));
  await page.evaluate("document.querySelector('#m365-check-details [data-close-dialog]').click()");
  await page.waitFor("!document.getElementById('m365-check-details').open");
  // Ocultar: se va de la página, sin recargar
  await page.evaluate("document.querySelector('button[form=m365-check-hide-form]').click()");
  await page.waitFor("!document.querySelector('[data-check-result]') && !document.getElementById('m365-check-details')");
  assert.equal(await page.evaluate("window.__misma"), 1);
  noErrors(page);
});
test("el inicio de sesión con Microsoft (registrar la aplicación del correo) sale en un modal que se cancela", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.evaluate("window.__misma = 1");
  // Primero el paso de cómo será (nombre, solo con una cuenta y el resumen de lo que se crea), en su modal
  await page.evaluate("document.querySelector('.state-side [data-device-setup]').click()");
  await page.waitFor("document.getElementById('m365-register-setup').open");
  const summary = (sel) => `getComputedStyle(document.querySelector('${sel}')).display !== 'none'`;
  assert.ok(await page.evaluate(summary(".device-setup-app")) && !(await page.evaluate(summary(".device-setup-user"))));
  // Lo escrito en una vez que se cancela no se queda: al volver a abrirlo, lo de serie
  const months = "document.querySelector('#m365-register-setup [name=secret_months]')";
  const serie = await page.evaluate(`${months}.value`);
  await page.evaluate(`${months}.value = '99'`);
  await page.evaluate("document.querySelector('#m365-register-setup [data-close-dialog]').click()");
  await page.evaluate("document.querySelector('.state-side [data-device-setup]').click()");
  await page.waitFor("document.getElementById('m365-register-setup').open");
  assert.equal(await page.evaluate(`${months}.value`), serie, "vuelve a lo de serie");
  // Desde «Cuenta»: pulsar la opción «Una aplicación propia» solo la elige y enseña su botón (no abre nada); el
  // botón abre el de solo iniciar sesión con una cuenta
  await page.evaluate("document.getElementById('m365-register-setup').close()");
  const own = "document.querySelector('input[name=notifications_email_login_app][value=own]')";
  const ownButton = `${own}.closest('.choice').querySelector('[data-choice-action]')`;
  const ownMore = `getComputedStyle(${own}.closest('.choice').querySelector('.choice-more')).display`;
  assert.equal(await page.evaluate(ownMore), "none", "oculto hasta elegirla");
  await page.evaluate(`${own}.closest('.choice-row').querySelector('.choice-title').click()`);
  assert.ok(await page.evaluate(`${own}.checked && ${ownMore} !== "none"`));
  assert.ok(await page.evaluate("!document.getElementById('m365-register-setup').open"), "elegir no abre el registro");
  await page.evaluate(`${ownButton}.click()`);
  await page.waitFor(`document.getElementById('m365-register-setup').open && ${summary(".device-setup-user")} && !(${summary(".device-setup-app")})`);
  assert.equal(await page.evaluate("document.querySelector('#m365-register-setup [name=delegated_only]').value"), "on");
  await page.evaluate("document.getElementById('m365-register-setup-form').requestSubmit()");
  await page.waitFor("!!document.querySelector('#device-flow') && document.querySelector('#device-flow').matches(':modal')");
  assert.ok(await page.evaluate("!document.getElementById('m365-register-setup').open"), "el primer paso deja paso al código");
  assert.equal(await page.evaluate("location.pathname"), "/admin/settings/notifications", "en la misma página");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.equal(await page.evaluate("document.getElementById('device-code').value"), "CTHMX4422");
  // Sigue preguntando sin cerrarse (el código no se ha canjeado)
  await new Promise((r) => setTimeout(r, 1500));
  assert.ok(await page.evaluate("document.querySelector('#device-flow').open"));
  // Cancelar: el modal se va y los botones siguen activos para empezar otra vez
  await page.evaluate("[...document.querySelectorAll('#device-flow button')].find((b) => b.textContent.trim() === 'Cancelar').click()");
  await page.waitFor("!document.querySelector('#device-flow')");
  assert.ok(await page.evaluate("!document.querySelector('.state-side [data-device-setup]').disabled"));
  noErrors(page);
});
test("notificaciones, qué se avisa: chips por canal, ↺ de la fila, «Ninguno» del grupo y «no llega a nadie»", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  const row = "document.querySelector('.notify-event-row[data-event=ip_banned]')";
  // De serie va a todos los canales: quitar uno la marca como cambiada y ↺ la devuelve
  await page.evaluate(`${row}.querySelector('input[name=notify_ip_banned_email]').click()`);
  await page.waitFor(`${row}.classList.contains('is-mod') && ${row}.querySelector('.notify-event-reset').classList.contains('is-shown')`);
  await page.evaluate(`${row}.querySelector('.notify-event-reset').click()`);
  await page.waitFor(`!${row}.classList.contains('is-mod') && ${row}.querySelector('input[name=notify_ip_banned_email]').checked`);
  // «Ninguno» del grupo: todas las de Seguridad, apagadas (también en los canales apagados); «Todos a todos», todas
  await page.evaluate("document.querySelector('.notify-event-group[data-group=security] [data-notify-event-all=off]').click()");
  assert.equal(await page.evaluate("[...document.querySelectorAll('.notify-event-group[data-group=security] input')].some((b) => b.checked)"), false);
  await page.evaluate("document.querySelector('.notify-event-group[data-group=security] [data-notify-event-all=on]').click()");
  assert.equal(await page.evaluate("[...document.querySelectorAll('.notify-event-group[data-group=security] input')].every((b) => b.checked)"), true);
  await page.evaluate("document.querySelector('.notify-event-group[data-group=security] [data-notify-event-all=off]').click()");
  // Solo en un canal apagado (en estas pruebas no hay ninguno encendido): «no llega a nadie»
  await page.evaluate(`${row}.querySelector('input[name=notify_ip_banned_webhook]').click()`);
  await page.waitFor(`!${row}.querySelector('.notify-event-warn').hidden`);
  assert.match(await page.evaluate(`${row}.querySelector('.notify-event-warn').textContent`), /No llega a nadie/);
  // Lo deja como estaba (Descartar)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  noErrors(page);
});
