// Tests en un navegador de verdad: Seguridad → Inicio de sesión: los métodos de inicio de sesión, Entra ID (grupos y roles, registrar, importar), LDAP y Probar. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, ENTRAID_KEY, noErrors, PASSWORD, signedIn } from "./common.mjs";

const page = signedIn("root");
test("mapeo de roles de Entra ID: la × de una fila se deshace con Descartar", async () => {
  // (Sin «Restablecer» por campo: el Entra ID es un elemento de la lista de proveedores OAuth2 / OIDC, un solo ajuste)
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/auth`);
  // Las filas que se ven (texto=rol), sin las ocultas por quitarlas
  const rows = `[...document.querySelectorAll('#mapping-table-${ENTRAID_KEY} tr')].filter((r) => !r.hidden)
                  .map((r) => r.querySelector('input').value + '=' + r.querySelector('select').value).join('|')`;
  const saved = await page.evaluate(rows);
  assert.equal(saved, "storageweb.admin=admin|lectores=user");     // sin una fila vacía al final: «Añadir mapeo»
  const idle = "document.querySelector('[data-save-bar]').classList.contains('is-idle')";
  const discard = "document.querySelector('[data-save-bar] button[type=reset]').click()";
  // La × de una fila: la quita; Descartar devuelve las de antes
  await page.evaluate(`document.querySelector('#mapping-table-${ENTRAID_KEY} .js-remove-row').click()`);
  await page.waitFor(`!(${rows}).includes('storageweb.admin')`);
  await page.waitFor(`!${idle}`);
  await page.evaluate(discard);
  await page.waitFor(`(${rows}) === ${JSON.stringify(saved)}`);
  await page.waitFor(idle);
  noErrors(page);
});
test("Inicio de sesión: guardar no recarga la web aunque dentro haya un campo de archivo de otro formulario", async () => {
  // Como «Subir los metadatos» de un proveedor SAML: un <input type=file form="…"> dentro del formulario de ajustes
  // pero de otro formulario. softnav solo deja al navegador los envíos con un archivo suyo (form.elements)
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate(`(() => {
    const form = document.querySelector('#mapping-table-${ENTRAID_KEY}').closest('form');
    const file = document.createElement('input');
    file.type = 'file'; file.setAttribute('form', 'otro-formulario'); file.hidden = true;
    form.appendChild(file);
    window.__misma = 1;
    form.requestSubmit();
  })()`);
  await page.waitFor("!!document.querySelector('.toast')");
  assert.equal(await page.evaluate("window.__misma"), 1, "guardar: sin recargar la web");
  noErrors(page);
});
test("Métodos de inicio de sesión: pestañas agrupadas y el interruptor de cada fila es el de su pestaña (Descartar lo devuelve)", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/auth`);
  // El grupo «Métodos de inicio de sesión» en las pestañas, con «Todos» y las de cada método debajo
  assert.ok(await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs > .tabs-group')].some((g) => g.textContent === 'Métodos de inicio de sesión')"));
  await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent === 'Todos').click()");
  const mirror = "document.querySelector('.auth-methods input[data-mirror=\"local_enabled\"]')";
  const real = "document.querySelector('input[name=\"local_enabled\"]')";
  const idle = "document.querySelector('[data-save-bar]').classList.contains('is-idle')";
  await page.waitFor(`${mirror} && ${mirror}.offsetParent !== null`);
  assert.equal(await page.evaluate(`${mirror}.checked === ${real}.checked`), true);
  const was = await page.evaluate(`${real}.checked`);
  await page.evaluate(`${mirror}.click()`);
  await page.waitFor(`${real}.checked === ${!was} && !${idle}`);
  // Descartar: el de la pestaña vuelve, y el de la fila con él
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`${real}.checked === ${was} && ${mirror}.checked === ${was} && ${idle}`);
  // El orden: Alt+↓ en el asa de «Local» la baja en su grupo y escribe el orden en el campo oculto; Descartar lo
  // devuelve y las filas vuelven a su sitio
  const order = "[...document.querySelectorAll('.auth-methods tbody tr[data-key]')].map((r) => r.dataset.key).join(',')";
  const field = "document.querySelector('input[name=\"security_login_order\"]').value";
  const before = await page.evaluate(order);
  assert.equal(await page.evaluate(field), "");
  await page.evaluate(`(() => { const g = document.querySelector('.auth-methods tr[data-key="local"] [data-grip]'); g.focus();
    g.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', altKey: true, bubbles: true, cancelable: true })); })()`);
  await page.waitFor(`(${order}) !== ${JSON.stringify(before)} && (${field}) === (${order}) && !${idle}`);
  assert.equal(await page.evaluate("document.activeElement.closest('tr').dataset.key"), "local");   // el foco, con ella
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`(${order}) === ${JSON.stringify(before)} && (${field}) === '' && ${idle}`);
  noErrors(page);
});
test("Métodos de inicio de sesión: la tabla cabe en su tarjeta en cualquier ancho, con el nombre y «Configurar» a la vista", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent === 'Todos').click()");
  try {
    for (const width of [1440, 1280, 1100, 1024, 800, 390]) {
      await page.send("Emulation.setDeviceMetricsOverride", { width, height: 900, deviceScaleFactor: 1, mobile: false });
      await page.waitFor(`innerWidth === ${width}`);
      const seen = await page.evaluate(`(() => {
        const box = document.querySelector('.auth-methods').parentElement;
        const row = box.querySelector('tr[data-key="local"]');
        return { over: box.scrollWidth - box.clientWidth, name: row.querySelector('.auth-methods-text').getBoundingClientRect().width,
                 cut: row.querySelector('.actions .btn').getBoundingClientRect().right > box.getBoundingClientRect().right + 1 };
      })()`);
      assert.equal(seen.over, 0, `a ${width} px sobran ${seen.over} px de tabla`);
      assert.ok(!seen.cut && seen.name >= 50, `a ${width} px: ${JSON.stringify(seen)}`);
    }
  } finally {
    await page.send("Emulation.clearDeviceMetricsOverride");
  }
  noErrors(page);
});
test("LDAP / AD: la plantilla pone sus ejemplos y su cifrado; «Probar conexión» sin datos avisa sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate(`[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'LDAP / AD').click()`);
  await page.evaluate("document.querySelector('input[name=preset][value=openldap]').click()");
  await page.waitFor("document.querySelector('[data-ldap-security]').value === 'starttls'"
    + " && document.querySelector('[data-ldap-server]').placeholder === 'ldap.example.com'");
  await page.evaluate("document.querySelector('input[name=preset][value=ad]').click()");
  await page.waitFor("document.querySelector('[data-ldap-security]').value === 'tls'"
    + " && document.querySelector('[data-ldap-base]').placeholder === 'DC=contoso,DC=local'");
  await page.evaluate("window.__misma = 1; document.querySelector('[data-ldap-check]').click()");
  await page.waitFor("!!document.querySelector('.toast')");          // «Escribe antes el servidor y el DN base»
  assert.equal(await page.evaluate("window.__misma"), 1);
  noErrors(page);
});
test("el lápiz junto al nombre de un proveedor abre Avanzado con su nombre listo para escribir", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate(`[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.includes('Entra ID')).click()`);
  await page.evaluate(`document.querySelector('[data-rename-field="${ENTRAID_KEY}_label"]').click()`);
  await page.waitFor(`document.activeElement?.name === "${ENTRAID_KEY}_label"`);
  noErrors(page);
});
test("Probar SSO: el botón «Probar» de un proveedor abre Probar → SSO con él elegido", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  // Su pestaña (la de su proveedor) y, en su cabecera, «Probar»
  await page.evaluate(`[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.includes('Entra ID')).click()`);
  await page.evaluate(`document.querySelector('[data-test-sso="${ENTRAID_KEY}"]').click()`);
  await page.waitFor("document.querySelector('.js-tabs > .tabs .tab.is-active')?.textContent.trim() === 'Probar'"
    + " && document.querySelector('.auth-tests > .tabs .tab.is-active')?.dataset.label === 'Un proveedor (SSO)'"
    + ` && document.querySelector('[data-test-sso-select]').value === '${ENTRAID_KEY}'`);
  noErrors(page);
});
test("Probar una cuenta: el enlace de cada método la abre con él; el resultado, sin recargar, y el de antes debajo", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  // El enlace de la cabecera de Local (provider_head): abre la pestaña con «Local» elegido
  await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.startsWith('Local')).click()");
  await page.evaluate("document.querySelector('[data-test-method=\"local\"]').click()");
  // La pestaña «Probar» y, dentro, «Cuenta» (la otra es «SSO»)
  await page.waitFor("document.querySelector('.js-tabs > .tabs .tab.is-active')?.textContent.trim() === 'Probar'"
    + " && document.querySelector('.auth-tests > .tabs .tab.is-active')?.dataset.label === 'Una cuenta'"
    + " && document.querySelector('[data-test-method-select]').value === 'local'");
  const test = (user, password) => page.evaluate(`(() => {
    document.querySelector('[data-test-user]').value = ${JSON.stringify(user)};
    document.querySelector('[data-test-password]').value = ${JSON.stringify(password)};
    document.querySelector('[data-test-run]').click(); })()`);
  const url = await page.evaluate("location.pathname");
  await test("root", PASSWORD);
  await page.waitFor("document.querySelector('[data-test-now] .auth-test-result.is-ok')");
  assert.ok(await page.evaluate("document.querySelector('[data-test-now]').textContent.includes('root entraría')"));
  assert.equal(await page.evaluate("document.querySelector('[data-test-password]').value"), "");   // no se queda
  // Otra: la nueva arriba, la de antes debajo con su título
  await test("nadie-con-este-nombre", "x");
  await page.waitFor("document.querySelector('[data-test-now] .auth-test-result.is-bad')"
    + " && document.querySelector('[data-test-before] .auth-test-result.is-ok')"
    + " && !document.querySelector('[data-test-before-title]').hidden");
  assert.equal(await page.evaluate("location.pathname"), url);                               // sin recargar
  // La de antes baja plegada (solo su franja); pulsarla la despliega
  const before = "document.querySelector('[data-test-before] .auth-test-result')";
  assert.ok(await page.evaluate(`${before}.classList.contains('is-folded')`));
  await page.evaluate(`${before}.querySelector('[data-result-fold]').click()`);
  await page.waitFor(`!${before}.classList.contains('is-folded')`);
  // Sus pestañas: Grupos enseña su panel y esconde el Resumen
  await page.evaluate(`${before}.querySelector('[data-result-tab="1"]').click()`);
  await page.waitFor(`!${before}.querySelector('[data-result-panel="1"]').hidden`
    + ` && ${before}.querySelector('[data-result-panel="0"]').hidden`);
  noErrors(page);
});
test("Entra ID: los App Roles que tardan en llegar entran en el desplegable ya abierto, aunque el foco no avisara", async () => {
  const { identifier } = await page.send("Page.addScriptToEvaluateOnNewDocument", { source: `
    const real = window.fetch; window.fetch = (url, options) => (/roles/.test(String(url))
      ? new Promise((done) => { window.__rolesArrive = done; }).then(() => real(url, options)) : real(url, options));` });
  await page.go(`${BASE}/admin/settings/auth`);
  await page.send("Page.removeScriptToEvaluateOnNewDocument", { identifier });
  const box = `[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder`;
  const offered = `[...document.querySelectorAll('${box} .combo-menu:not([hidden]) .combo-opt')].map((o) => o.textContent).join('|')`;
  await page.evaluate(`document.querySelector('${box} input').dispatchEvent(new Event('input', { bubbles: true }))`);
  await page.waitFor(`(${offered}).includes('StorageWeb.None')`);
  assert.ok(!(await page.evaluate(offered)).includes("Auditores"), "aún no han llegado");
  await page.evaluate("window.__rolesArrive()");
  await page.waitFor(`(${offered}).includes('Auditores')`);
  noErrors(page);
});
test("Entra ID: grupos y App Roles en una sola tabla, con «Puede entrar» y «Rol», que rellena los dos ajustes", async () => {
  const SIS = "11111111-1111-1111-1111-111111111111";
  await page.go(`${BASE}/admin/settings/auth`);
  // La pestaña lateral «Entra ID» y, dentro, «Usuarios y roles» (el foco no llega a un campo oculto)
  await page.evaluate(`(() => {
    [...document.querySelectorAll('.tabs .tab')].find((b) => b.textContent.trim().startsWith('Entra ID')).click();
    [...document.querySelectorAll('.entraid-page .tabs .tab')].find((b) => /Usuarios/.test(b.textContent)).click();
  })()`);
  const finder = `[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder input`;
  const type = (text) => page.evaluate(`(() => { const i = document.querySelector('${finder}');
    i.focus(); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  const enter = () => page.evaluate(`document.querySelector('${finder}').dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))`);
  const menu = `[...document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder .combo-menu:not([hidden]) .combo-opt')].map((o) => o.textContent).join('|')`;
  // Cada fila: nombre=puede entrar/rol (los campos de verdad: los grupos permitidos y el mapeo)
  const rows = `[...document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-table tbody tr[data-key]')].map((r) => r.querySelector('b').textContent + '='
                  + (r.querySelector('input[type=checkbox]').checked ? 'entra' : '-') + '/' + r.querySelector('select').value).join('|')`;
  const source = `document.querySelector('input[name=${ENTRAID_KEY}_allowed_groups]').value`;
  const mapping = `[...document.querySelectorAll('#mapping-table-${ENTRAID_KEY} tr')].filter((r) => !r.hidden)
                     .map((r) => r.querySelector('input').value + '=' + r.querySelector('select').value).join('|')`;
  const idle = "document.querySelector('[data-save-bar]').classList.contains('is-idle')";
  const discard = "document.querySelector('[data-save-bar] button[type=reset]').click()";
  const set = (key, what, value) => page.evaluate(`(() => {
    const el = document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-table tr[data-key="${key.toLowerCase()}"] ${what}');
    if (el.type === 'checkbox') el.checked = ${JSON.stringify(value)}; else el.value = ${JSON.stringify(value)};
    el.dispatchEvent(new Event('change', { bubbles: true })); })()`);

  const modeOf = `document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-mode .segment.is-active').getAttribute('data-mode')`;
  const column = `getComputedStyle(document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-table thead th:nth-child(3)')).display !== 'none'`;
  const warned = `!document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-unfinished').hidden`;
  // Lo guardado: el mapeo, sin grupos permitidos: «Quién puede entrar» = cualquiera, y la columna no se ve
  await page.waitFor(`(${rows}) === 'storageweb.admin=-/admin|lectores=-/user'`);
  assert.equal(await page.evaluate(modeOf), "any");
  assert.equal(await page.evaluate(column), false);
  assert.match(await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-note-line').textContent`), /Entra cualquier usuario/);
  // Sin escribir, los App Roles: los de StorageWeb y los que tiene la aplicación
  await type("");
  await page.waitFor(`(${menu}).includes('Auditores') && (${menu}).includes('StorageWeb.None')`);
  // Un grupo por su nombre: entrando cualquiera, no lo cambia; queda «sin efecto» hasta que tenga un rol
  await type("Sis");
  await page.waitFor(`(${menu}).includes('Sistemas')`);
  assert.ok((await page.evaluate(menu)).includes("Grupo de seguridad"));
  await enter();
  await page.waitFor(`(${rows}).endsWith('|Sistemas=-/')`);
  assert.ok(await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-table tr[data-key="${SIS}"]').classList.contains('is-pending')`));
  assert.equal(await page.evaluate(source), "");
  await page.evaluate(`document.querySelector('${finder}').blur()`);
  // «Solo los marcados» sin ninguno marcado: aparece la columna, avisa y no deja guardar (vacío sería «cualquiera»)
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-mode .segment[data-mode=only]').click()`);
  await page.waitFor(`${column} && ${warned}`);
  await page.evaluate("window.__stay = true; document.querySelector('[data-save-bar] button[type=submit]').click()");
  await page.waitFor("document.querySelector('.toast-error')");
  assert.ok(await page.evaluate("window.__stay === true && document.activeElement.getAttribute('data-mode') === 'only'"));
  // «Puede entrar»: va a los grupos permitidos (su Object ID), el aviso se va y la nota lo dice
  await set(SIS, "input[type=checkbox]", true);
  await page.waitFor(`${source} === '${SIS}' && !(${warned})`);
  await page.waitFor(`!${idle}`);
  assert.match(await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-note-line').textContent`), /Solo entran/);
  // Volver a «cualquiera» vacía la lista; y otra vez a «solo los marcados» recupera los que había
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-mode .segment[data-mode=any]').click()`);
  await page.waitFor(`${source} === '' && !(${column})`);
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-mode .segment[data-mode=only]').click()`);
  await page.waitFor(`${source} === '${SIS}'`);
  // «Rol»: una fila nueva en el mapeo; «sin rol propio» la quita
  await set(SIS, "select", "admin");
  await page.waitFor(`(${mapping}) === 'storageweb.admin=admin|lectores=user|${SIS}=admin'`);
  await set("lectores", "select", "");
  await page.waitFor(`(${mapping}) === 'storageweb.admin=admin|${SIS}=admin'`);
  // La fila no salta de sitio al cambiarla, y las cambiadas se marcan
  assert.equal(await page.evaluate(rows), "storageweb.admin=-/admin|lectores=-/|Sistemas=entra/admin");
  assert.equal(await page.evaluate(`[...document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-table tr.is-changed')].length`), 2);
  // Lo que ya está sale marcado en el buscador y no se elige otra vez (primero, que el desplegable tenga el grupo:
  // la búsqueda llega 250 ms después de escribir; si falla, el error dice qué había)
  await type("Sis");
  const menuState = `JSON.stringify({ menu: ${menu}, hidden: document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder .combo-menu').hidden,
    done: document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder .combo-opt.is-done').length, value: document.querySelector('${finder}').value,
    focus: document.activeElement === document.querySelector('${finder}') })`;
  try {
    await page.waitFor(`(${menu}).includes('Sistemas')`, 10000);
    await page.waitFor(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder .combo-menu:not([hidden]) .combo-opt.is-done')`, 10000);
  } catch (error) {
    throw new Error(`${error.message}\n  desplegable: ${await page.evaluate(menuState)}`);
  }
  // La ventana pierde el foco (Alt+Tab; en el CI de macOS, sin avisar): el campo lo conserva y el desplegable no se
  // cierra. Solo se cierra si el foco se va a otro sitio de la página (abajo, blur())
  await page.evaluate(`document.querySelector('${finder}').dispatchEvent(new FocusEvent('blur'))`);
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.ok(await page.evaluate(`!document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-adder .combo-menu').hidden`), "sigue abierto");
  await page.evaluate(`document.querySelector('${finder}').blur()`);
  // La × quita la fila de los dos ajustes
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRAID_KEY}] .gp-table tr[data-key="${SIS}"] [data-col=remove]').click()`);
  await page.waitFor(`${source} === '' && (${mapping}) === 'storageweb.admin=admin'`);
  // Descartar: todo como estaba
  await page.evaluate(discard);
  await page.waitFor(`(${rows}) === 'storageweb.admin=-/admin|lectores=-/user'`);
  await page.waitFor(`${source} === '' && (${mapping}) === 'storageweb.admin=admin|lectores=user'`);
  await page.waitFor(idle);
  noErrors(page);
});
test("importar de Entra ID: la lista se forma mientras se escribe, sin pulsar Buscar", async () => {
  await page.go(`${BASE}/admin/users/import`);
  await page.evaluate(`(() => { const i = document.querySelector('#import-search input[name=q]');
                               i.value = 'ju'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("[...document.querySelectorAll('#import-results tbody tr')].some((r) => r.textContent.includes('Juan Pérez'))");
  assert.ok(await page.evaluate("!document.querySelector('#import-results').textContent.includes('Pedro')"));
  assert.doesNotMatch(await page.evaluate("location.search"), /q=/, "lo buscado nunca en la URL (va por POST)");
  // La tabla que llega después también se ordena
  assert.ok(await page.evaluate("!!document.querySelector('#import-results th[data-sort] .sort-btn')"));
  await page.evaluate(`(() => { const i = document.querySelector('#import-search input[name=q]');
                               i.value = 'pe'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("document.querySelector('#import-results').textContent.includes('Pedro Ruiz')");
  noErrors(page);
});
test("importar de Entra ID: varias a la vez entre búsquedas, «Mostrar todos» va cargando y avisa de quién no podrá entrar", async () => {
  await page.go(`${BASE}/admin/users/import`);
  const type = (text) => page.evaluate(`(() => { const i = document.querySelector('#import-search input[name=q]');
                                                i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  const pick = (name) => page.evaluate(`(() => { const b = [...document.querySelectorAll('input.import-pick')]
                                                  .find((x) => x.dataset.name === ${JSON.stringify(name)});
                                                b.click(); })()`);
  await type("ju");
  await page.waitFor("document.querySelector('input.import-pick')");
  await pick("Juan Pérez");
  await type("pe");
  await page.waitFor("[...document.querySelectorAll('input.import-pick')].some((b) => b.dataset.name === 'Pedro Ruiz')");
  await pick("Pedro Ruiz");
  assert.match(await page.evaluate("document.getElementById('import-count').textContent"), /^2 /);
  // Juan, que no está a la vista, viaja en un campo oculto del formulario
  assert.equal(await page.evaluate("document.querySelectorAll('#import-kept input[name=external_ids]').length"), 1);
  // Mostrar todos: la primera página y, al bajar, la siguiente; la selección se conserva
  await page.evaluate("document.getElementById('import-all').click()");
  await page.waitFor("document.querySelector('#import-results tbody tr')");
  await page.evaluate("document.getElementById('import-more')?.scrollIntoView()");
  await page.waitFor("document.querySelectorAll('#import-results tbody tr').length === 2");
  assert.equal(await page.evaluate("document.querySelectorAll('input.import-pick:checked').length"), 2);
  // Juan no está asignado a la aplicación (Pedro sí): el aviso
  assert.ok(await page.evaluate("[...document.querySelectorAll('#import-results tbody tr')].find((r) => r.textContent.includes('Juan')).textContent.includes('no podrá entrar')"));
  await page.evaluate("document.getElementById('import-selected').click()");
  await page.waitFor("/2 personas importadas/.test(document.body.textContent)");
  noErrors(page);
});
test("Entra ID: registrar la aplicación abre su modal en la tarjeta (sin ir a otra página) y vuelve a lo de serie", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("window.__misma = 1");
  // Con la aplicación ya configurada (este servidor), «Registrar» no sale
  assert.ok(await page.evaluate(`!document.querySelector('.state-actions [data-device-setup=entraid-register-setup-${ENTRAID_KEY}]')`));
  // El modal, como lo abre su botón (sin aplicación configurada)
  await page.evaluate(`(() => { const a = document.createElement('a'); a.href = '#'; a.id = 'opener-test';
    a.dataset.deviceSetup = 'entraid-register-setup-${ENTRAID_KEY}'; document.querySelector('.state-actions').appendChild(a); })()`);
  const opener = "document.getElementById('opener-test')";
  await page.evaluate(`${opener}.click()`);
  await page.waitFor(`document.getElementById('entraid-register-setup-${ENTRAID_KEY}').open`);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin ir a otra página");
  const name = `document.querySelector('#entraid-register-setup-${ENTRAID_KEY} [name=app_name]')`;
  const initial = await page.evaluate(`${name}.value`);
  assert.ok(initial && await page.evaluate(`!!document.querySelector('#entraid-register-setup-${ENTRAID_KEY} [name=app_roles]')`));
  await page.evaluate(`${name}.value = 'Otra cosa'`);
  await page.evaluate(`document.querySelector('#entraid-register-setup-${ENTRAID_KEY} [data-close]').click()`);
  await page.evaluate(`${opener}.click()`);
  await page.waitFor(`document.getElementById('entraid-register-setup-${ENTRAID_KEY}').open`);
  assert.equal(await page.evaluate(`${name}.value`), initial, "cada vez, lo de serie");
  await page.evaluate(`document.getElementById('entraid-register-setup-${ENTRAID_KEY}').close()`);
  noErrors(page);
});
