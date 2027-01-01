// Tests en un navegador de verdad: Seguridad → Contraseñas: el probador, la programación y la lista de comunes. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("contraseñas: el probador dice regla por regla si se aceptaría", async () => {
  await page.go(`${BASE}/admin/settings/passwords`);
  const form = "document.querySelector('.password-test-form')";
  // Antes de escribir: «Las reglas de ahora», todas a la vista y esperando (en gris; las apagadas también)
  assert.ok(await page.evaluate("document.querySelectorAll('.password-rules li.is-wait').length >= 3 && !!document.querySelector('.password-rules li.is-off')"));
  assert.ok(await page.evaluate("document.querySelector('.password-test-result').hidden"));
  await page.evaluate(`(() => { const f = ${form}; f.querySelector('[name=test_password]').value = 'qwertyuiop'; f.querySelector('.js-try').click(); })()`);
  await page.waitFor("!document.querySelector('.password-test-result').hidden");
  assert.match(await page.evaluate("document.querySelector('.password-test-summary').textContent"), /Se rechazaría/);
  assert.ok(await page.evaluate("!!document.querySelector('.password-checks li.is-bad')"), "la regla que falla");
  await page.evaluate(`(() => { const f = ${form}; f.querySelector('[name=test_password]').value = 'caballo-grapa-bateria'; f.querySelector('.js-try').click(); })()`);
  await page.waitFor("document.querySelector('.password-test-summary').textContent === 'Se aceptaría.'");
  assert.ok(await page.evaluate("!document.querySelector('.password-checks li.is-bad')"));
  // Cuatro pestañas a la izquierda, la de las filtraciones (apagadas de serie) con su punto gris; lo escrito en el probador
  // no es un cambio sin guardar (sus campos no son del formulario de los ajustes)
  assert.deepEqual(await page.evaluate("[...document.querySelectorAll('.js-tabs.tabs-side button.tab')].map((b) => b.firstChild.textContent.trim())"),
                   ["Reglas", "Rechazadas", "Filtraciones", "Probar"]);
  assert.ok(await page.evaluate("document.querySelector('#password-band').classList.contains('is-ok')"));   // las filtraciones apagadas: para saber
  await page.evaluate(`${form}.querySelector('[name=test_password]').focus()`);
  await page.send("Input.insertText", { text: "-mas" });
  await page.waitFor("document.querySelector('.password-test-summary').textContent !== ''");
  assert.equal(await page.evaluate("document.querySelector('[data-save-status]').textContent.trim()"), "Guarda para aplicar los cambios.");
  // Ver la contraseña
  await page.evaluate("document.querySelector('.js-pw-show').click()");
  assert.equal(await page.evaluate(`${form}.querySelector('[name=test_password]').classList.contains('is-masked')`), false);
  assert.equal(await page.evaluate("document.querySelector('.js-pw-show').getAttribute('aria-pressed')"), "true");
  // Nunca un campo de contraseña ni un formulario: el navegador no ofrece guardarla
  assert.equal(await page.evaluate("document.querySelectorAll('#password-test input[type=password], #password-test form').length"), 0);
  // Las reglas de la página, aunque no estén guardadas: marcar «una mayúscula» y probar otra vez
  await page.evaluate("document.querySelector('form.settings-form input[name=security_password_require][value=upper]').click()");
  await page.evaluate(`${form}.querySelector('.js-try').click()`);
  await page.waitFor("document.querySelector('.password-test-summary').textContent.startsWith('Se rechazaría')");
  assert.match(await page.evaluate("document.querySelector('.password-checks li.is-bad').textContent"), /mayúscula/);
  // Esa regla, «sin guardar»; su enlace abre su pestaña (Reglas) con el campo
  await page.waitFor("!document.querySelector('.password-rules li[data-field=security_password_require] .password-unsaved').hidden");
  assert.ok(await page.evaluate("document.querySelector('.password-rules li[data-field=security_password_min_length] .password-unsaved').hidden"));
  await page.evaluate("document.querySelector('.password-rules li[data-field=security_password_require] a').click()");
  await page.waitFor("document.getElementById('f-security-password_require').closest('.tab-panel').getClientRects().length > 0");
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Probar')).click()");
  // Sin la regla del nombre de usuario, el campo del usuario no sale
  await page.evaluate("document.querySelector('form.settings-form input[name=security_password_reject_username]').click()");
  assert.equal(await page.evaluate("getComputedStyle(document.querySelector('.js-test-username')).display"), "none");
  noErrors(page);
});
test("contraseñas: «Cambiar la programación…» del desplegable de Vulnerabilidades e Integridad va sin recargar", async () => {
  for (const [name, anchor] of [["vulnerabilities", "f-schedule-vulnerability_check"], ["integrity", "mt-task-integrity_check"]]) {
    await page.go(`${BASE}/admin/settings/${name}`);
    await page.evaluate("window.__samePage = true");
    await page.evaluate(`(() => { const a = document.querySelector('.btn-split-menu a[href$="#${anchor}"]'); a.closest('details').open = true; a.click(); })()`);
    await page.waitFor("location.pathname.endsWith('/admin/settings/maintenance')");
    assert.equal(await page.evaluate("window.__samePage"), true, `${name}: la página no se recargó`);
  }
  noErrors(page);
});
test("contraseñas: la lista de comunes sin recargar: subir una y volver a la predeterminada (con su pregunta)", async () => {
  await page.go(`${BASE}/admin/settings/passwords`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Rechazadas')).click()");
  await page.evaluate("window.__samePage = true");
  // Subir: elegir el fichero en la franja (data-dropzone, de un formulario oculto con form=) lo envía solo; su botón
  // (el de sin JavaScript) no se ve
  assert.ok(await page.evaluate("document.querySelector('#common-list button[form=password-list-upload]').hidden"));
  await page.evaluate(`(() => {
    const input = document.querySelector('#common-list [data-dropzone] input[type=file]');
    const dt = new DataTransfer();
    dt.items.add(new File(['Mi-Clave-De-Empresa1\\n'], 'lista.txt', { type: 'text/plain' }));
    input.files = dt.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('1 contraseñas'))");
  await page.waitFor("document.querySelector('#common-list').textContent.includes('Actualizada el')");
  // Volver a la predeterminada: un botón de fuera (form_button) que pregunta antes, y tampoco recarga
  await page.evaluate("document.querySelector('#common-list button[formaction$=\"/list/reset\"]').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Se vuelve a usar la lista predeterminada'))");
  await page.waitFor("document.querySelector('#common-list').textContent.includes('La que viene con StorageWeb')");
  // Las direcciones, una por fila (el fichero y el servidor), con copiar y quitar
  const rows = "[...document.querySelectorAll('.tags.is-rows .tag.is-row')]";
  assert.ok(await page.evaluate(`${rows}.length >= 1 && ${rows}.every((r) => r.querySelector('.tag-copy') && r.querySelector('.tag-remove:not(.tag-copy)'))`));
  assert.match(await page.evaluate(`${rows}[0].title`), /^https:\/\//);
  // Descargar ahora: la tarea, con el modal de siempre (aquí sin internet: acaba diciendo que no se pudo descargar)
  await page.evaluate("document.querySelector('#common-list button[form=password-list-download]').click()");
  const modal = "document.querySelector('dialog.job-modal[open]')";
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.sw-modal-title').textContent.includes('Lista de contraseñas comunes')`);
  await page.waitFor(`!${modal}.classList.contains('is-running')`, 15000);
  await page.evaluate(`[...${modal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  assert.equal(await page.evaluate("window.__samePage"), true, "la página no se recargó");
  // «Cambiar la programación…»: a Mantenimiento sin recargar, con la tarea a la vista (su pestaña abierta)
  await page.evaluate("document.querySelector('#common-list a[href$=\"#f-schedule-common_passwords\"]').click()");
  await page.waitFor("location.pathname.endsWith('/admin/settings/maintenance')");
  await page.waitFor("(() => { const f = document.getElementById('f-schedule-common_passwords'); return !!f && !!f.closest('.tab-panel:not([hidden])') && f.getClientRects().length > 0; })()");
  assert.equal(await page.evaluate("window.__samePage"), true, "la página no se recargó");
  noErrors(page);
});
test("una acción sin recargar: si se corta la petición de la página se repite, y si tampoco llega se dice", async () => {
  // Subir una lista con las ``cuts`` primeras peticiones de la página cortadas (como un cambio de red)
  const upload = async (cuts) => {
    await page.go(`${BASE}/admin/settings/passwords`);
    await page.evaluate(`(() => {
      const send = window.fetch;
      let left = ${cuts};
      window.fetch = (url, options) => ((options || {}).method || "GET") === "GET" && String(url).endsWith("/admin/settings/passwords") && left-- > 0
        ? Promise.reject(new TypeError("Failed to fetch")) : send(url, options);
      const input = document.querySelector('#common-list [data-dropzone] input[type=file]');
      const dt = new DataTransfer();
      dt.items.add(new File(['Mi-Clave-De-Empresa1\\n'], 'lista.txt', { type: 'text/plain' }));
      input.files = dt.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
  };
  const reset = "SW.fetch('/admin/settings/passwords/list/reset', { method: 'POST' }).then((r) => r.ok)";
  const notUpdated = "[...document.querySelectorAll('.toast-error')].some((t) => t.textContent.includes('No se ha podido actualizar la página'))";
  await upload(1);
  await page.waitFor("document.querySelector('#common-list').textContent.includes('Actualizada el')");
  assert.equal(await page.evaluate(notUpdated), false);
  assert.ok(await page.evaluate(reset));
  await upload(2);
  await page.waitFor(notUpdated);
  assert.ok(await page.evaluate(reset));
  noErrors(page);
});
