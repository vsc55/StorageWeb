// Tests en un navegador de verdad: lo que hace un usuario en el explorador, el visor y el editor. Lo lanza
// tests/integration/web/test_browser.py contra un servidor real con sus datos (STORAGEWEB_TEST_URL). Cualquier error
// de la consola (JavaScript o la CSP) hace fallar el test.
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, PASSWORD, signedIn } from "./common.mjs";

const page = signedIn("ana");

const rows = () => page.evaluate("document.querySelectorAll('tr.file-row').length");

test("explorador: seleccionar una fila muestra la barra de selección", async () => {
  await page.go(`${BASE}/f/home/`);
  assert.ok(await page.evaluate("!!document.querySelector('tr.file-row[data-name=\"notas.md\"]')"));
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"texto.txt\"] input.row-check').click()");
  await page.waitFor("!document.getElementById('selection-bar').hidden");
  assert.match(await page.evaluate("document.getElementById('selection-count').textContent"), /1 seleccionado/);
  // Siempre una línea: aunque la barra sea estrecha, se quedan los iconos (con su nombre en aria-label)
  const bar = "document.getElementById('selection-bar')";
  const oneLine = `(() => { const b = ${bar}; const h = b.querySelector('.sel-clear').getBoundingClientRect().height; return b.getBoundingClientRect().height < h * 2; })()`;
  assert.ok(await page.evaluate(oneLine), "una sola línea");
  await page.evaluate(`${bar}.style.width = '420px'`);
  await page.waitFor(`getComputedStyle(${bar}.querySelector('.sel-actions .btn > span')).display === 'none'`);
  assert.ok(await page.evaluate(oneLine), "estrecha, también una línea");
  assert.ok(await page.evaluate(`${bar}.querySelector('[data-action=delete]').getAttribute('aria-label').length > 0`));
  await page.evaluate(`${bar}.style.width = ''`);
  noErrors(page);
});

test("explorador: entrar en carpetas, volver y recargar sin recargar la web entera", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("window.__misma = 1");
  // Una carpeta de la lista: cambia el contenido y la dirección, no la página
  await page.evaluate("document.querySelector('#file-table a[href$=\"/f/home/Navegar\"], #file-table a[href$=\"/f/home/Navegar/\"]').click()");
  await page.waitFor("location.pathname.indexOf('/f/home/Navegar') === 0 && /Navegar/.test(document.querySelector('.breadcrumbs').textContent)");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  assert.match(await page.evaluate("document.title"), /Navegar/);
  // Las migas: de vuelta a la raíz
  await page.evaluate("document.querySelector('.breadcrumbs a').click()");
  await page.waitFor("location.pathname === '/f/home/' && !!document.querySelector('tr.file-row[data-name=\"notas.md\"]')");
  // Atrás: otra vez en la carpeta
  await page.evaluate("history.back()");
  await page.waitFor("location.pathname.indexOf('/f/home/Navegar') === 0 && !!document.getElementById('file-table')");
  // Recargar la carpeta: lo nuevo aparece sin recargar la web
  await page.evaluate("(async () => { const f = new FormData(); f.append('_csrf', SW.csrf); f.append('name', 'Recien'); await fetch(location.pathname.replace('/f/', '/mkdir/'), { method: 'POST', body: f }); })()");
  await page.evaluate("document.querySelector('.listing-toolbar [data-reload]').click()");
  // El contenido llega antes de que sus scripts (app.js, otra vez) lo enganchen: se espera a que la fila sea suya
  await page.waitFor("!!document.querySelector('tr.file-row[data-name=\"Recien\"]') && !!SW.files && " +
    "SW.files.rows.indexOf(document.querySelector('tr.file-row[data-name=\"Recien\"]')) >= 0");
  assert.equal(await page.evaluate("window.__misma"), 1, "recargar tampoco recarga la web");
  // Lo que sigue funcionando tras cambiar el contenido: elegir una fila enseña la barra de selección
  await page.evaluate("document.querySelector('tr.file-row input.row-check').click()");
  await page.waitFor("!document.getElementById('selection-bar').hidden");
  noErrors(page);
});

test("el modal propio pide confirmación antes de borrar", async () => {
  await page.go(`${BASE}/f/home/`);
  const button = "document.querySelector('tr.file-row[data-name=\"borrar.txt\"] form.js-delete button')";
  await page.evaluate(`${button}.click()`);
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=cancel]').click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  assert.ok(await page.evaluate("!!document.querySelector('tr.file-row[data-name=\"borrar.txt\"]')"), "cancelar no borra");
  await page.evaluate(`${button}.click()`);
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  // Borrar no recarga la web entera (softnav.js): la carpeta llega de nuevo sin él
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("!document.querySelector('tr.file-row[data-name=\"borrar.txt\"]') && !!document.getElementById('file-table')");
  noErrors(page);
});

test("favoritos: la X aparece al pasar el ratón y lo quita sin recargar", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate(`fetch('/favorites', { method: 'POST', credentials: 'same-origin',
    headers: { 'Accept': 'application/json' },
    body: new URLSearchParams({ _csrf: document.querySelector('input[name=_csrf]').value, address: 'home', path: 'Muchos' }) })`);
  await page.go(`${BASE}/f/home/`);
  const x = "document.querySelector('#fav-list .fav-remove')";
  // Sin ratón (hover: none, como el navegador sin ventana de algunas CI) la X se ve siempre: es para pantallas táctiles
  if (await page.evaluate("matchMedia('(hover: hover)').matches")) {
    assert.equal(await page.evaluate(`getComputedStyle(${x}).opacity`), "0", "sin el ratón encima no se ve");
    const box = await page.evaluate(`(() => { const r = document.querySelector('#fav-list li').getBoundingClientRect();
                                             return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
    await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: box.x, y: box.y });
  }
  await page.waitFor(`getComputedStyle(${x}).opacity === "1"`);
  await page.evaluate("window.sinRecargar = true");
  await page.evaluate(`${x}.querySelector('button').click()`);
  await page.waitFor("!document.getElementById('fav-list')");
  assert.equal(await page.evaluate("window.sinRecargar"), true, "sin recargar la página");
  assert.equal(await page.evaluate("document.querySelector('tr.file-row[data-name=\"Muchos\"]').dataset.fav"), "0");
  noErrors(page);
});

test("carpeta con muchos archivos: carga más al bajar y el filtro busca entre todos", async () => {
  await page.go(`${BASE}/f/home/Muchos/`);
  assert.equal(await rows(), 50);
  await page.evaluate("document.getElementById('load-more').scrollIntoView()");
  await page.waitFor("document.querySelectorAll('tr.file-row').length >= 100");
  await page.evaluate("document.getElementById('load-more').scrollIntoView()");
  await page.waitFor("document.querySelectorAll('tr.file-row').length === 120");
  await page.evaluate(`(() => { const f = document.getElementById('filter-input'); f.value = 'f11';
                               f.dispatchEvent(new Event('input')); })()`);
  await page.waitFor("document.querySelectorAll('tr.file-row').length === 10");
  assert.match(await page.evaluate("document.getElementById('listing-status').textContent"), /coinciden/);
  await page.evaluate(`(() => { const f = document.getElementById('filter-input'); f.value = '';
                               f.dispatchEvent(new Event('input')); })()`);
  // Sin filtro vuelve el principio de la carpeta: 50 filas, o más si con ellas el botón queda cerca de la vista (con
  // filas más bajas, como en Linux, carga otro trozo solo: es lo que tiene que hacer)
  await page.waitFor("document.querySelectorAll('tr.file-row').length >= 50 && " +
                     "!/coinciden/.test(document.getElementById('listing-status').textContent)");
  assert.equal(await page.evaluate("document.querySelector('tr.file-row').dataset.name"), "f000.txt");
  noErrors(page);
});

test("visor: el diagrama Mermaid se dibuja en su marco aislado", async () => {
  await page.go(`${BASE}/view/home/notas.md`);
  assert.equal(await page.evaluate("document.querySelector('.md strong').textContent"), "negrita");
  await page.waitFor("(() => { const f = document.querySelector('.md-diagram iframe');" +
                     " return f && f.getBoundingClientRect().height > 40; })()", 15000);
  assert.equal(await page.evaluate("document.querySelector('.md-diagram iframe').getAttribute('sandbox')"),
    "allow-scripts");
  noErrors(page);
});

test("visor: un diagrama de Gantt se dibuja al ancho del marco, sin encoger la letra", async () => {
  await page.go(`${BASE}/view/home/notas.md`);
  await page.waitFor("document.querySelectorAll('.md-diagram.is-drawn').length === 2", 15000);
  // A su tamaño mide unos 124 px de alto (más el margen del marco); encogido desde 1200 px de ancho, bastante menos
  const height = await page.evaluate("document.querySelectorAll('.md-diagram iframe')[1].getBoundingClientRect().height");
  assert.ok(height >= 130, `el Gantt mide ${height} px de alto: sale encogido`);
  noErrors(page);
});

test("visor: el código sale con colores y sin descuadrar las líneas", async () => {
  await page.go(`${BASE}/view/home/script.py`);
  await page.waitFor("document.getElementById('viewer-text').classList.contains('hljs')");
  const info = await page.evaluate(`(() => {
    const items = [...document.querySelectorAll('#viewer-text > li')];
    return { lines: items.length, text: items.map((li) => li.textContent).join("|"),
             keyword: document.querySelector('#viewer-text .hljs-keyword')?.textContent,
             docLines: items.filter((li) => li.querySelector('.hljs-string')).length,
             color: getComputedStyle(document.querySelector('#viewer-text .hljs-keyword')).color };
  })()`);
  assert.equal(info.lines, 4);
  assert.equal(info.text, 'def saluda(nombre):|    """Varias|    líneas"""|    return f"hola {nombre}"  # fin');
  assert.equal(info.keyword, "def");
  assert.ok(info.docLines >= 3, "la cadena de varias líneas se colorea en cada una");
  assert.notEqual(info.color, await page.evaluate("getComputedStyle(document.body).color"), "tiene su color");
  noErrors(page);
});

test("visor: una imagen se ve entera y al pulsarla, a su tamaño", async () => {
  await page.go(`${BASE}/view/home/foto.png`);
  await page.waitFor("(() => { const i = document.querySelector('#viewer-image img'); return i && i.complete && i.naturalWidth === 1; })()");
  assert.ok(await page.evaluate("document.getElementById('viewer-media-error').hidden"), "sin aviso de error");
  await page.evaluate("document.getElementById('viewer-image').click()");
  assert.equal(await page.evaluate("document.getElementById('viewer-image').getAttribute('aria-pressed')"), "true");
  noErrors(page);
});

test("explorador: la miniatura de una imagen sustituye a su icono", async () => {
  await page.go(`${BASE}/f/home/`);
  const cell = "document.querySelector('tr.file-row[data-name=\"foto.png\"] .name-cell')";
  await page.waitFor(`${cell}.classList.contains('has-thumb')`);
  assert.equal(await page.evaluate(`getComputedStyle(${cell}.querySelector('svg.file-icon')).display`), "none");
  // Y en el panel de detalle, al seleccionarla
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"foto.png\"] input.row-check').click()");
  await page.waitFor("!document.getElementById('details-thumb').hidden");
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"foto.png\"] input.row-check').click()");
  noErrors(page);
});

test("compartir enlace: la ventana lo crea y el enlace abre el archivo", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"texto.txt\"] input.row-check').click()");
  await page.evaluate("document.querySelector('#selection-bar [data-action=link]').click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] .links-form')");
  assert.equal(await page.evaluate("document.querySelectorAll('dialog.sw-modal[open] input[type=password]').length"), 0);
  assert.equal(await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-actions').lastElementChild.textContent"), "Crear enlace");
  // Intro en un campo lo crea, no cierra la ventana; creado, el botón se va y otro Intro no hace nada
  const enter = (field) => page.evaluate(`document.querySelector('dialog.sw-modal[open] ${field}')
    .dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }))`);
  await enter(".links-form input[type=text]");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] .links-done input')");
  await enter(".links-done input");
  assert.ok(await page.evaluate("!document.querySelector('dialog.sw-modal[open]').textContent.includes('Crear enlace')"));
  const url = await page.evaluate("document.querySelector('dialog.sw-modal[open] .links-done input').value");
  assert.match(url, /\/s\/[A-Za-z0-9_-]{30,}$/);
  await page.go(url.replace(/^https?:\/\/[^/]+/, BASE));
  assert.match(await page.evaluate("document.body.textContent"), /texto\.txt/);
  noErrors(page);
});

test("editor: colores debajo del cuadro, al día al escribir, y ocupa toda la ventana", async () => {
  await page.go(`${BASE}/edit/home/script.py`);
  await page.waitFor("document.querySelector('.editor-wrap').classList.contains('is-colored')");
  assert.equal(await page.evaluate("document.querySelector('#editor-colors .hljs-keyword').textContent"), "def");
  assert.equal(await page.evaluate("getComputedStyle(document.getElementById('editor-text')).color"),
    "rgba(0, 0, 0, 0)", "el texto del cuadro es transparente: se ven los colores de debajo");
  await page.evaluate(`(() => { const box = document.getElementById('editor-text');
                               box.value = 'import os\\n' + box.value; box.dispatchEvent(new Event('input')); })()`);
  await page.waitFor("document.getElementById('editor-colors').textContent.startsWith('import os')");
  const same = await page.evaluate(`document.getElementById('editor-colors').textContent.replace(/\\n $/, '')
                                    === document.getElementById('editor-text').value`);
  assert.ok(same, "debajo está el mismo texto que en el cuadro");
  // Números de línea: uno por línea (5 tras añadir «import os»), al lado del texto y sin taparlo
  assert.equal(await page.evaluate("document.getElementById('editor-lines').textContent"), "1\n2\n3\n4\n5");
  const sides = await page.evaluate(`[document.getElementById('editor-gutter').getBoundingClientRect().right,
    document.getElementById('editor-text').getBoundingClientRect().left]`);
  assert.ok(sides[0] <= sides[1] + 1, `los números no tapan el texto (${sides})`);
  await page.evaluate(`(() => { const b = document.getElementById('editor-text'); b.focus();
                               b.setSelectionRange(b.value.length, b.value.length); b.dispatchEvent(new Event('select')); })()`);
  const band = await page.evaluate("parseFloat(document.getElementById('editor-current').style.top)");
  assert.ok(band > 12 + 3 * 20, `la línea del cursor (la 5) está marcada (${band}px)`);
  // Se quitan desde la barra de estado: el texto empieza en el borde
  await page.evaluate("document.getElementById('editor-numbers').click()");
  const off = await page.evaluate(`[getComputedStyle(document.getElementById('editor-gutter')).display,
    document.getElementById('editor-text').getBoundingClientRect().left - document.querySelector('.editor-wrap').getBoundingClientRect().left,
    document.getElementById('editor-numbers').getAttribute('aria-pressed')]`);
  assert.deepEqual(off, ["none", 0, "false"]);
  await page.evaluate("document.getElementById('editor-numbers').click()");
  assert.equal(await page.evaluate("getComputedStyle(document.getElementById('editor-gutter')).display"), "block");
  const status = await page.evaluate(`[document.querySelector('.editor-chip').textContent,
    document.getElementById('editor-indent').textContent, document.getElementById('editor-eol').textContent]`);
  assert.deepEqual(status, ["Python", "Espacios: 4", "LF"], "barra de estado");
  await page.evaluate("document.getElementById('editor-text').setSelectionRange(10, 10)");
  await page.evaluate("document.getElementById('editor-text').dispatchEvent(new Event('select'))");
  assert.match(await page.evaluate("document.getElementById('editor-position').textContent"), /^Línea 2, columna 1/);
  const gap = await page.evaluate("innerHeight - document.querySelector('.editor-box').getBoundingClientRect().bottom");
  assert.ok(gap >= 0 && gap < 80, `el cuadro llega casi al final de la ventana (quedan ${gap}px)`);
  // Se deja como estaba: con cambios sin guardar, salir de la página pediría confirmación
  await page.evaluate(`(() => { const box = document.getElementById('editor-text');
                               box.value = box.value.replace(/^import os\\n/, ''); box.dispatchEvent(new Event('input')); })()`);
  assert.equal(await page.evaluate("document.getElementById('editor-state').hidden"), true);
  noErrors(page);
});

test("editor: barra de herramientas (Markdown y comentar código) y Tab con varias líneas", async () => {
  const value = () => page.evaluate("document.getElementById('editor-text').value");
  const select = (from, to) => page.evaluate(`document.getElementById('editor-text').setSelectionRange(${from}, ${to})`);
  // Markdown: negrita sobre la selección, y otra vez la quita
  await page.go(`${BASE}/edit/home/notas.md`);
  const md = await value();
  const at = md.indexOf("Texto");
  await select(at, at + 5);
  await page.evaluate("document.querySelector('[data-cmd=bold]').click()");
  assert.ok((await value()).includes("**Texto**"));
  await page.evaluate("document.querySelector('[data-cmd=bold]').click()");
  assert.equal(await value(), md, "pulsar otra vez quita el formato");
  await page.evaluate("document.querySelector('[data-cmd=list]').click()");
  assert.ok((await value()).includes("- Texto"), "lista");
  await page.evaluate("document.querySelector('[data-cmd=list]').click()");
  assert.equal(await value(), md);
  // Código: Ctrl+/ comenta y descomenta las líneas; Tab y Mayús+Tab sangran con espacios (como el archivo)
  await page.go(`${BASE}/edit/home/script.py`);
  const py = await value();
  await select(0, py.length);
  await page.press("/", { ctrl: true, code: "Slash" });
  const commented = await value();
  assert.ok(commented.split("\n").filter((l) => l.trim()).every((l) => l.trimStart().startsWith("# ")), commented);
  await select(0, commented.length);
  await page.press("/", { ctrl: true, code: "Slash" });
  assert.equal(await value(), py);
  await select(0, py.length);
  await page.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
  assert.ok((await value()).split("\n").filter((l) => l).every((l) => l.startsWith("    ")), "sangría de 4 espacios");
  await select(0, (await value()).length);
  await page.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, modifiers: 8 });
  assert.equal(await value(), py);
  assert.equal(await page.evaluate("document.getElementById('editor-state').hidden"), true, "todo como estaba");
  noErrors(page);
});

test("editor: Ctrl+S guarda y vuelve al visor", async () => {
  await page.go(`${BASE}/view/home/texto.txt`);
  await page.evaluate("document.querySelector('a[href=\"/edit/home/texto.txt\"]').click()");
  await page.waitFor("location.pathname === '/edit/home/texto.txt' && !document.querySelector('.app-main[class*=sw-mounting]')");   // ya montada (editor.js)
  await page.evaluate(`(() => { const box = document.getElementById('editor-text');
                               box.value = 'primera línea\\nañadida desde el navegador';
                               box.dispatchEvent(new Event('input')); box.focus(); })()`);
  assert.equal(await page.evaluate("document.getElementById('editor-state').hidden"), false, "marca los cambios");
  await page.press("s", { ctrl: true });            // guarda y vuelve al visor, sin recargar la web
  await page.waitFor("location.pathname === '/view/home/texto.txt' && !!document.getElementById('viewer-text')");
  assert.equal(await page.evaluate("location.pathname"), "/view/home/texto.txt",
    await page.evaluate("(document.querySelector('.flashes, .flash, .toast') || {}).textContent || document.title"));
  assert.match(await page.evaluate("document.getElementById('viewer-text').textContent"), /añadida desde el navegador/);
  noErrors(page);
});

test("mover: el selector de destino enseña las carpetas y no deja ponerlo donde ya está", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"texto.txt\"] input.row-check').click()");
  await page.evaluate("document.querySelector('#selection-bar [data-action=move]').click()");
  await page.waitFor("document.getElementById('destination-dest').open");
  const many = "[...document.querySelectorAll('#destination-list button')].find((b) => b.textContent.includes('Muchos'))";
  await page.waitFor(`!!${many}`);
  assert.equal(await page.evaluate("document.getElementById('destination-ok').disabled"), true, "ya está en esta carpeta");
  await page.evaluate(`${many}.click()`);
  await page.waitFor("!document.getElementById('destination-ok').disabled");
  await page.evaluate("document.getElementById('destination-cancel').click()");
  await page.waitFor("!document.getElementById('destination-dest').open");
  noErrors(page);
});

test("copiar: si ya existe, la ventana pregunta qué hacer (uno a uno) y «Omitir» no lo toca", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"texto.txt\"] input.row-check').click()");
  await page.evaluate("document.querySelector('#selection-bar [data-action=copy]').click()");
  await page.waitFor("document.getElementById('destination-dest').open && !document.getElementById('destination-ok').disabled");
  await page.evaluate("document.getElementById('destination-ok').click()");       // la misma carpeta: choca consigo mismo
  const modal = "document.querySelector('dialog.conflict-modal[open]')";
  await page.waitFor(`!!${modal}`);
  assert.match(await page.evaluate(`${modal}.querySelector('h2').textContent`), /texto\.txt/);
  assert.match(await page.evaluate(`${modal}.textContent`), /El que copias.*El que ya está allí/s);
  const button = (text) => `[...${modal}.querySelectorAll('button')].find((b) => b.textContent.trim() === '${text}')`;
  assert.ok(await page.evaluate(`${button("Reemplazar")}.disabled`), "no puede reemplazarse a sí mismo");
  await page.evaluate(`${button("Omitir")}.click()`);
  await page.waitFor(`!${modal}`);
  const jobModal = "document.querySelector('dialog.job-modal[open]')";
  await page.waitFor(`!!${jobModal} && !${jobModal}.classList.contains('is-running')`, 15000);
  assert.match(await page.evaluate(`${jobModal}.textContent`), /1 omitidos: ya había uno con ese nombre/);
  await page.evaluate(`[...${jobModal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${jobModal}`);
  assert.ok(await page.evaluate("!document.querySelector('tr.file-row[data-name=\"texto (1).txt\"]')"), "no se copió");
  await page.evaluate("document.querySelector('#selection-bar [data-action=clear]').click()");
  noErrors(page);
});

test("copiar a una carpeta sin papelera: la ventana avisa de que Reemplazar elimina para siempre", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("document.querySelector('tr.file-row[data-name=\"texto.txt\"] input.row-check').click()");
  await page.evaluate("document.querySelector('#selection-bar [data-action=copy]').click()");
  await page.waitFor("document.getElementById('destination-dest').open && !document.getElementById('destination-ok').disabled");
  await page.evaluate("(() => { const s = document.getElementById('destination-root'); s.value = 'bare'; s.dispatchEvent(new Event('change', { bubbles: true })); })()");
  await page.waitFor("document.getElementById('destination-root').value === 'bare' && !document.getElementById('destination-ok').disabled");
  await page.evaluate("document.getElementById('destination-ok').click()");
  const modal = "document.querySelector('dialog.conflict-modal[open]')";
  await page.waitFor(`!!${modal}`);
  assert.match(await page.evaluate(`${modal}.querySelector('.quota-notice.is-warn').textContent`), /no tiene papelera.*para siempre/);
  const button = (text) => `[...${modal}.querySelectorAll('button')].find((b) => b.textContent.trim() === '${text}')`;
  assert.equal(await page.evaluate(`${button("Reemplazar")}.disabled`), false, "se puede, pero avisando");
  await page.evaluate(`${button("Cancelar")}.click()`);
  await page.waitFor(`!${modal}`);
  await page.evaluate("document.querySelector('#selection-bar [data-action=clear]').click()");
  noErrors(page);
});

test("eliminar varios: barra de progreso, segundo plano, sigue al cambiar de página y el resultado", async () => {
  await page.go(`${BASE}/f/home/Lote/`);
  await page.evaluate("document.getElementById('select-all').click()");
  await page.evaluate("document.querySelector('#selection-bar [data-action=delete]').click()");
  const confirm = "document.querySelector('dialog.sw-modal[open]:not(.job-modal)')";
  await page.waitFor(confirm);
  assert.match(await page.evaluate(`${confirm}.textContent`), /Mover 12 elementos a la papelera/);
  // El mismo modal que el resto de confirmaciones de borrar (con su raya roja) y la opción de no pasar por la papelera
  assert.ok(await page.evaluate(`${confirm}.classList.contains('is-danger')`), "con el estilo de peligro");
  assert.deepEqual(await page.evaluate(`[...${confirm}.querySelectorAll('button')].map((b) => b.textContent)`),
    ["Cancelar", "Eliminar para siempre", "Mover a la papelera"]);
  await page.evaluate(`${confirm}.querySelector('button[value=ok]').click()`);
  // La ventana de la tarea, con su barra; «Seguir en segundo plano» la deja como una línea abajo a la izquierda
  const jobModal = "document.querySelector('dialog.job-modal[open]')";
  const card = "document.querySelector('.job-dock .job-card')";
  await page.waitFor(`!!${jobModal} && ${jobModal}.classList.contains('is-running')`);
  assert.match(await page.evaluate(`${jobModal}.textContent`), /Eliminando 12 elementos/);
  await page.evaluate(`[...${jobModal}.querySelectorAll('button')].find((b) => b.textContent === 'Seguir en segundo plano').click()`);
  await page.waitFor(`!${jobModal} && !!${card} && !${card}.hidden`);
  // Otra página: la tarea sigue en el servidor y su línea vuelve a salir; al acabar dice cómo y abre el resultado
  await page.go(`${BASE}/f/home/`);
  await page.waitFor(`!!${card}`);
  await page.waitFor(`!!${card} && ${card}.classList.contains('is-ok')`, 15000);
  assert.match(await page.evaluate(`${card}.textContent`), /12 de 12 eliminados/);
  await page.waitFor("!document.documentElement.classList.contains('is-navigating')");
  await page.evaluate(`${card}.querySelector('.job-card-open').click()`);
  await page.waitFor(`!!${jobModal}`);
  assert.match(await page.evaluate(`${jobModal}.querySelector('.job-banner').textContent`), /12 a la papelera/);
  await page.evaluate(`[...${jobModal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${jobModal}`);
  assert.ok(await page.evaluate("!document.querySelector('.job-dock .job-card')"), "visto: ya no sale");
  await page.go(`${BASE}/f/home/Lote/`);
  assert.equal(await rows(), 0);
  noErrors(page);
});

test("papelera: Lista (desplegar, restaurar uno de dentro y ordenar) y Explorador (detalle y otra carpeta)", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("SW.fetch('/delete/home/Viejo', { method: 'POST', body: new FormData() })");
  await page.evaluate("SW.fetch('/delete/home/Monton', { method: 'POST', body: new FormData() })");
  await page.go(`${BASE}/trash?view=list`);
  // Buscar es en el servidor: cambia solo las filas
  const typeIn = (text) => `(() => { const s = document.getElementById('trash-search'); s.value = '${text}'; s.dispatchEvent(new Event('input')); })()`;
  // En una máquina lenta (el CI de Windows) la respuesta puede tardar, y si la página se pone al día sola a mitad
  // (live.js, por lo que borró en segundo plano la prueba de antes) se lleva lo escrito: se vuelve a escribir
  const search = async (text, done) => {
    for (let tries = 1; ; tries++) {
      await page.evaluate(typeIn(text));
      try { await page.waitFor(done, 8000); return; } catch (err) { if (tries >= 3) throw err; }
    }
  };
  await search("zzz-nada", "!!document.querySelector('#trash-table tr.row-empty') && location.search.includes('q=zzz-nada')");
  await search("", "!document.querySelector('#trash-table tr.row-empty') && document.querySelectorAll('tr.trash-row').length > 1");
  // Por trozos: una carpeta con más de tables.folder_page_size (50) trae 50 y «Mostrar más» trae el resto en su sitio
  const many = "[...document.querySelectorAll('tr.trash-row')].find((r) => r.querySelector('.name').textContent.trim() === 'Monton')";
  await page.evaluate(`${many}.querySelector('.trash-toggle').click()`);
  const shownInMany = `document.querySelectorAll('tr.trash-child[data-of="' + ${many}.dataset.uid + '"][data-path]').length`;
  await page.waitFor(`${shownInMany} === 50 && !!document.querySelector('tr.trash-more[data-of]')`);
  await page.evaluate("document.querySelector('tr.trash-more[data-of] .trash-more-btn').click()");
  await page.waitFor(`${shownInMany} === 60 && !document.querySelector('tr.trash-more[data-of]')`);
  await page.evaluate(`${many}.querySelector('.trash-toggle').click()`);     // plegarla: se van todas, también las cargadas después
  assert.equal(await page.evaluate(shownInMany), 0);
  // Lista: la carpeta borrada se despliega en la misma tabla, también sus subcarpetas
  const old = "[...document.querySelectorAll('tr.trash-row')].find((r) => r.querySelector('.name').textContent.trim() === 'Viejo')";
  await page.evaluate(`${old}.querySelector('.trash-toggle').click()`);
  await page.waitFor("!!document.querySelector('tr.trash-child[data-path=\"sub\"]')");
  await page.evaluate("document.querySelector('tr.trash-child[data-path=\"sub\"] .trash-toggle').click()");
  await page.waitFor("!!document.querySelector('tr.trash-child[data-path=\"sub/recuperar.txt\"]')");
  // Elegir solo el de dentro y restaurarlo (una tarea, con su barra)
  await page.evaluate("document.querySelector('tr.trash-child[data-path=\"sub/recuperar.txt\"] .trash-check').click()");
  await page.waitFor("!document.getElementById('trash-bulk').hidden");
  await page.evaluate("document.querySelector('#trash-bulk [data-bulk=restore]').click()");
  const jobModal = "document.querySelector('dialog.job-modal[open]')";
  await page.waitFor(`!!${jobModal} && ${jobModal}.classList.contains('is-ok')`, 15000);
  assert.match(await page.evaluate(`${jobModal}.textContent`), /1 de 1 restaurados/);
  await page.waitFor("!document.documentElement.classList.contains('is-navigating')");
  await page.evaluate(`[...${jobModal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${jobModal}`);
  // Explorador: elegir una fila llena el detalle; «Restaurar en otra carpeta…» abre el selector con las carpetas
  // En una ventana de escritorio (la de las pruebas es pequeña: ahí los paneles se apilan y la página se desplaza)
  await page.send("Emulation.setDeviceMetricsOverride", { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
  await page.go(`${BASE}/trash?view=explorer`);
  // Ocupa justo la ventana (la página no se desplaza) y sin botón Columnas (lo demás está en el panel de detalle)
  const box = await page.evaluate("JSON.stringify({ bottom: document.querySelector('.trash-explorer').getBoundingClientRect().bottom, h: window.innerHeight, scroll: document.scrollingElement.scrollHeight })");
  assert.ok(JSON.parse(box).bottom <= JSON.parse(box).h, "el explorador cabe en la ventana: " + box);
  assert.ok(JSON.parse(box).scroll - JSON.parse(box).h <= 1, "sin scroll de la página: " + box);
  assert.ok(await page.evaluate("!document.querySelector('.table-columns') && !!document.querySelector('.trash-center-head #trash-tools [data-reload]')"),
            "sin Columnas en el explorador; Recargar, sí");
  await page.evaluate("document.querySelector('#trash-pick tbody tr[data-uid]').click()");
  await page.waitFor("!document.getElementById('trash-detail-body').hidden");
  await page.evaluate("document.getElementById('trash-detail-elsewhere').click()");
  await page.waitFor("document.getElementById('trash-dest').open && document.querySelectorAll('#trash-dest-root option').length > 0");
  await page.waitFor("document.querySelectorAll('#trash-dest-list li').length > 0");
  await page.evaluate("document.getElementById('trash-dest-cancel').click()");
  await page.waitFor("!document.getElementById('trash-dest').open");
  // La Lista, igual: la tabla llega al final de la ventana, se desplaza ella (la página no) y la cabecera queda fija
  await page.go(`${BASE}/trash?view=list`);
  const list = await page.evaluate("JSON.stringify({ bottom: document.querySelector('.trash-list-scroll').getBoundingClientRect().bottom, h: window.innerHeight, scroll: document.scrollingElement.scrollHeight, overflow: getComputedStyle(document.querySelector('.trash-list-scroll')).overflowY, sticky: getComputedStyle(document.querySelector('#trash-table th')).position })");
  assert.ok(JSON.parse(list).bottom <= JSON.parse(list).h && JSON.parse(list).bottom >= JSON.parse(list).h - 60,
            "la lista llega al final de la ventana: " + list);
  const layout = await page.evaluate("JSON.stringify(['html', 'body', '.app', '.app-main', '.trash-page'].map((q) => { const n = document.querySelector(q); const c = getComputedStyle(n); const r = n.getBoundingClientRect(); return q + ' ' + Math.round(r.top) + '-' + Math.round(r.bottom) + ' sh' + n.scrollHeight + ' ' + c.paddingBottom + '/' + c.marginBottom + ' ' + c.overflowY + ' ' + c.height + ' ' + c.minHeight; }))");
  assert.ok(JSON.parse(list).scroll - JSON.parse(list).h <= 1, "sin scroll de la página: " + list + " " + layout);
  assert.equal(JSON.parse(list).overflow, "auto");
  assert.equal(JSON.parse(list).sticky, "sticky");
  await page.send("Emulation.clearDeviceMetricsOverride");
  // Lista: el buscador y Columnas en una misma línea; ordenar (en el servidor, sin recargar) por tamaño deja las
  // carpetas arriba
  await page.go(`${BASE}/trash?view=list`);
  assert.ok(await page.evaluate("!!document.querySelector('.trash-over #trash-tools .table-columns')"), "Columnas en la barra");
  await page.evaluate("window.__sinRecargar = 1");
  await page.evaluate("[...document.querySelectorAll('#trash-table th .sort-btn')].find((b) => /Tamaño/.test(b.textContent)).click()");
  await page.waitFor("location.search.includes('sort=size') && document.querySelector('#trash-table').dataset.sortKey === 'size'");
  assert.ok(await page.evaluate("!!document.querySelector('#trash-table tbody tr .trash-toggle')"), "una carpeta, la primera");
  assert.equal(await page.evaluate("window.__sinRecargar"), 1, "ordenar no recarga");
  // Recargar cambia solo las filas: la página es la misma (su marca) y se conserva el orden de ahora
  await page.evaluate(`(() => {
    document.querySelector('.app-main').swMark = 'papelera';
    window.__trashBody = document.querySelector('#trash-table tbody');
    document.querySelector('#trash-tools [data-reload]').click();
  })()`);
  await page.waitFor("!document.contains(window.__trashBody) && !document.querySelector('#trash-tools [data-reload].is-busy')");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "papelera", "la página no se vuelve a montar");
  assert.equal(await page.evaluate("document.querySelector('#trash-table').dataset.sortKey"), "size");
  // Cambiar de vista no recarga la página (solo su contenido) y Atrás vuelve a la Lista
  await page.evaluate("document.querySelector('.list-head .segment:not(.is-active)').click()");
  await page.waitFor("!!document.querySelector('.trash-explorer') && location.search.includes('view=explorer')");
  assert.equal(await page.evaluate("window.__sinRecargar"), 1, "sin recargar");
  assert.ok(await page.evaluate("!document.querySelector('.table-columns')"), "sin Columnas tras cambiar al explorador");
  await page.evaluate("history.back()");
  await page.waitFor("!!document.getElementById('trash-table') && !document.querySelector('.trash-explorer')");
  assert.equal(await page.evaluate("window.__sinRecargar"), 1, "Atrás tampoco recarga");
  noErrors(page);
});

test("los avisos de error usan el mismo modal que el resto (la raya roja) con un solo botón", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate("void window.SW.error('No se pudieron subir: prueba')");   // sin esperar a su promesa (se resuelve al cerrarlo)
  const dialog = "document.querySelector('dialog.sw-modal[open]')";
  await page.waitFor(dialog);
  assert.ok(await page.evaluate(`${dialog}.classList.contains('is-danger')`), "con la raya roja");
  assert.deepEqual(await page.evaluate(`[...${dialog}.querySelectorAll('button')].map((b) => [b.textContent, b.className])`),
    [["OK", "btn btn-primary"]]);
  await page.evaluate(`${dialog}.querySelector('button').click()`);
  await page.waitFor(`!${dialog}`);
  noErrors(page);
});

test("subir: un archivo elegido sube por partes y aparece en la carpeta", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.evaluate(`(() => {
    window.antesDeSubir = true;
    const dt = new DataTransfer();
    dt.items.add(new File(["subido desde el navegador\\n"], "subido.txt", { type: "text/plain" }));
    const input = document.getElementById("file-input");
    input.files = dt.files;
    input.dispatchEvent(new Event("change"));
  })()`);
  // Al acabar recarga la página. Si algo falla, un aviso espera un clic: que el test diga cuál, no que se cuelgue
  try {
    // Al acabar, la carpeta llega otra vez sin recargar la web (softnav.js): la marca sigue ahí
    await page.waitFor("!!document.querySelector('tr.file-row[data-name=\"subido.txt\"]')", 15000);
  } catch (e) {
    const state = await page.evaluate(`JSON.stringify({
      modal: document.querySelector('dialog.sw-modal[open]')?.textContent.trim() || '',
      panel: document.getElementById('upload-panel')?.hidden, still: !!window.antesDeSubir,
      progress: document.querySelector('#upload-panel .label')?.textContent || '',
      detail: document.querySelector('#upload-panel .detail')?.textContent || '' })`);
    assert.fail(`no se subió: ${state} ${JSON.stringify(page.errors)} ${e.message}`);
  }
  noErrors(page);
});

test("editor: lo escrito que no llegó a guardarse se ofrece al volver y se recupera", async () => {
  await page.go(`${BASE}/edit/home/borrador.txt`);
  // Guardar deja una copia en la pestaña; el envío no llega (como si la sesión se hubiera cerrado): el archivo sigue
  // en la misma versión. Un submit sintético dispara el aviso sin enviar el formulario.
  await page.evaluate(`(() => { const box = document.getElementById('editor-text');
    box.value = 'cambio sin guardar\\n'; box.dispatchEvent(new Event('input', { bubbles: true }));
    document.getElementById('editor-form').dispatchEvent(new Event('submit', { cancelable: true })); })()`);
  await page.go(`${BASE}/edit/home/borrador.txt`);
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent"), /no se guardaron/);
  const saved = await page.evaluate("document.getElementById('editor-text').value");   // lo que hay en el archivo
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("document.getElementById('editor-text').value === 'cambio sin guardar\\n'");
  // Recuperado queda «sin guardar» (avisaría al salir): se deja como estaba para poder seguir navegando
  await page.evaluate(`(() => { const box = document.getElementById('editor-text');
    box.value = ${JSON.stringify(saved)}; box.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("document.getElementById('editor-state').hidden"), "sin cambios pendientes");
  // Una vez recuperado (o rechazado), no se vuelve a ofrecer
  await page.go(`${BASE}/edit/home/borrador.txt`);
  await new Promise((r) => setTimeout(r, 300));
  assert.ok(await page.evaluate("!document.querySelector('dialog.sw-modal[open]')"));
  noErrors(page);
});

test("contraseña nueva: el medidor dice la fortaleza y las reglas, y Generar pone una que las cumple", async () => {
  await page.go(`${BASE}/profile/security`);
  await page.evaluate("document.querySelector('.password-meter').closest('details').open = true");
  await page.waitFor("!document.querySelector('.password-meter').hidden");
  assert.ok(await page.evaluate("document.querySelector('.js-rules-text').hidden"), "la lista sustituye al texto");
  await page.evaluate(`(() => { const i = document.querySelector('[data-password-new]');
    i.value = 'abc'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("document.querySelector('.password-meter .password-strength').classList.contains('is-s0')");
  assert.ok(await page.evaluate("!!document.querySelector('.password-meter-rules .is-bad')"));
  await page.evaluate("document.querySelector('.js-pw-generate').click()");
  await page.waitFor("document.querySelector('[data-password-new]').type === 'text'");
  await page.waitFor("document.querySelector('.password-meter .password-strength').classList.contains('is-s4')");
  const state = await page.evaluate(`(() => ({
    a: document.querySelector('[data-password-new]').value, b: document.querySelector('[data-password-repeat]').value,
    match: document.querySelector('.password-match').textContent, bad: document.querySelectorAll('.password-meter-rules .is-bad').length,
    copy: !document.querySelector('.js-pw-copy').hidden }))()`);
  assert.ok(state.a.length >= 20 && state.a === state.b, "la misma en los dos campos");
  assert.equal(state.match, "Coinciden.");
  assert.equal(state.bad, 0);
  assert.ok(state.copy, "se puede copiar");
  noErrors(page);
});

test("recientes: «Ir» abre la carpeta con el archivo elegido (también lejos del primer trozo) y la X lo quita sin recargar", async () => {
  // l55 está más allá de los 50 primeros de «Lejos» (tables.folder_page_size)
  await page.go(`${BASE}/view/home/Lejos/l55.txt`);
  await page.go(`${BASE}/recent`);
  const go = "[...document.querySelectorAll('a.btn')].find((a) => a.href.includes('focus=l55.txt'))";
  assert.ok(await page.evaluate(`!!${go}`), "su botón Ir");
  await page.evaluate(`${go}.click()`);
  await page.waitFor("document.querySelector('tr.file-row.is-focus')?.dataset.name === 'l55.txt' && !document.querySelector('.app-main[class*=sw-mounting]')");
  assert.ok(await page.evaluate("document.querySelector('tr.file-row.is-focus input[type=checkbox]').checked"), "elegido");
  assert.ok(await page.evaluate("!document.getElementById('selection-bar').hidden"), "con su barra");
  const r = await page.evaluate("JSON.stringify(document.querySelector('tr.file-row.is-focus').getBoundingClientRect())");
  const box = JSON.parse(r);
  assert.ok(box.top >= 0 && box.bottom <= await page.evaluate("innerHeight"), "a la vista: " + r);
  // La X de «Recientes»: sin recargar la web entera (softnav.js) y la fila ya no está
  await page.go(`${BASE}/recent`);
  await page.evaluate("window.__misma = 1");
  await page.evaluate("[...document.querySelectorAll('form')].find((f) => f.querySelector('input[name=path][value=\"Lejos/l55.txt\"]')).querySelector('button').click()");
  await page.waitFor("!document.querySelector('a[href*=\"focus=l55.txt\"]')");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  noErrors(page);
});

test("sesión cerrada con la página abierta: el JavaScript avisa una vez y lleva a la entrada", async () => {
  await page.go(`${BASE}/f/home/`);
  // Se cierra la sesión en el servidor y se deja en el navegador la cookie vieja (como cuando la cierra un admin o
  // se desactiva la cuenta con la página abierta)
  const { cookies } = await page.send("Network.getCookies", { urls: [BASE] });
  await page.evaluate(`fetch('/logout', { method: 'POST', credentials: 'same-origin', redirect: 'manual',
    body: new URLSearchParams({ _csrf: window.SW.csrf }) })`);
  await page.send("Network.setCookies", { cookies });
  // Sin esperar a la promesa: con la sesión terminada no se resuelve nunca (a propósito)
  await page.evaluate("window.respondido = false; void window.SW.fetch('/recent').then(() => { window.respondido = true; })");
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent"), /sesión ha terminado/);
  assert.equal(await page.evaluate("window.respondido"), false, "quien pidió no recibe la página de inicio de sesión");
  await page.navigating("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  assert.match(await page.evaluate("location.pathname + location.search"), /^\/login\?next=%2Ff%2Fhome%2F/);
  // El 401 de /recent lo provoca este escenario (el navegador lo anota en la consola): se quita; cualquier otro, no
  const expected = page.errors.findIndex((e) => / 401 .*\/recent$/.test(e));
  assert.notEqual(expected, -1);
  page.errors.splice(expected, 1);
  noErrors(page);
  await page.login(BASE, "ana", PASSWORD);                            // para lo que venga detrás
});

test("explorador de la API: Scalar carga la especificación de este servidor sin salir de él", async () => {
  await page.go(`${BASE}/api/v1/docs`);
  await page.waitFor("!!document.querySelector('.scalar-app') && document.body.innerText.includes('Consultar')", 20000);
  // Nada de fuera: ni fuentes, ni telemetría, ni el asistente (la CSP lo bloquearía y la consola lo diría)
  const external = await page.evaluate(
    "performance.getEntriesByType('resource').map((e) => e.name).filter((u) => !u.startsWith(location.origin))");
  assert.deepEqual(external, []);
  assert.equal(await page.evaluate("document.body.innerText.includes('Ask AI')"), false);
  noErrors(page);
});

test("inicio: personalizar quita, añade y ordena las piezas; «Hecho» lo guarda y «Restablecer» vuelve a las de serie", async () => {
  await page.go(`${BASE}/home`);
  const shown = "Array.from(document.querySelectorAll('.home-w')).filter((w) => !w.hidden && getComputedStyle(w).display !== 'none').map((w) => w.dataset.key).join(',')";
  const before = await page.evaluate(shown);
  assert.ok(before.includes("space") && before.includes("fav"), before);
  await page.evaluate("document.querySelector('[data-home=toggle]').click()");
  await page.waitFor("document.getElementById('home').classList.contains('is-editing')");
  // Quitar «Favoritos», añadir «Dónde has entrado» (al final) y subir «Mi carpeta» un puesto
  await page.evaluate("document.querySelector('#w-fav [data-remove]').click()");
  await page.evaluate("document.querySelector('.home-add[data-add=devices]').click()");
  await page.evaluate("document.querySelector('#w-space [data-move=\"-1\"]').click()");
  assert.equal(await page.evaluate("!!document.querySelector('.home-add[data-add=fav]:not([hidden])')"), true);
  await page.evaluate("document.querySelector('[data-home=toggle]').click()");
  await page.waitFor("!!document.querySelector('.toast')");
  await page.go(`${BASE}/home`);
  const after = (await page.evaluate(shown)).split(",");
  assert.ok(!after.includes("fav") && after[after.length - 1] === "devices", after.join(","));
  const order = before.split(",").filter((k) => k !== "fav");
  const i = order.indexOf("space");
  [order[i - 1], order[i]] = [order[i], order[i - 1]];
  assert.deepEqual(after.slice(0, -1), order);
  // Restablecer: las de serie, y se guarda como tales
  await page.evaluate("document.querySelector('[data-home=toggle]').click()");
  await page.evaluate("document.querySelector('[data-home=reset]').click()");
  await page.evaluate("document.querySelector('[data-home=toggle]').click()");
  await page.waitFor("!!document.querySelector('.toast')");
  await page.go(`${BASE}/home`);
  assert.equal(await page.evaluate(shown), before);
  noErrors(page);
});

test("al día: lo creado o borrado por otro lado entra o sale solo, sin recargar ni avisar, aunque haya algo elegido", async () => {
  await page.go(`${BASE}/f/home/Navegar`);
  await page.waitFor("!!document.getElementById('live-config') && !!document.getElementById('file-table')");
  await page.evaluate("window.__sinRecargar = 1");
  // Una carpeta nueva creada por detrás (como haría la unidad de red o la extensión de VS Code): entra en su sitio,
  // marcada como nueva (files/live-merge.js), sin recargar la web ni la lista
  const mkdir = (name) => page.evaluate(`fetch('/mkdir/home/Navegar', { method: 'POST', credentials: 'same-origin',
    headers: { 'X-CSRF-Token': SW.csrf, 'Content-Type': 'application/x-www-form-urlencoded' },
    body: 'name=${name}' }).then((r) => r.status)`);
  const has = (name) => `[...document.querySelectorAll('#file-table tr.file-row')].some((r) => r.dataset.name === '${name}')`;
  await page.evaluate("document.querySelector('#file-table tbody').swMark = 'lista'");
  await mkdir("Vivo");
  await page.waitFor(has("Vivo"), 15000);
  assert.equal(await page.evaluate("window.__sinRecargar"), 1);           // sin recargar la web entera
  assert.equal(await page.evaluate("document.querySelector('#file-table tbody').swMark"), "lista");   // ni la tabla
  assert.equal(await page.evaluate("document.querySelector('#file-table tr.file-row[data-name=\"Vivo\"]').classList.contains('is-new')"), true);
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false);
  // Con algo elegido, igual: entra lo nuevo, sin aviso, y lo elegido sigue elegido (con su detalle)
  await page.evaluate("document.querySelector('#file-table tr.file-row[data-name=\"Vivo\"] input.row-check').click()");
  await mkdir("Vivo2");
  await page.waitFor(has("Vivo2"), 15000);
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false);
  assert.equal(await page.evaluate("document.querySelector('#file-table tr.file-row[data-name=\"Vivo\"] input.row-check').checked"), true);
  assert.equal(await page.evaluate("document.getElementById('details-body').hidden"), false);
  // Lo que se borra por detrás, sale
  await page.evaluate(`fetch('/delete/home/Navegar/Vivo2', { method: 'POST', credentials: 'same-origin',
    headers: { 'X-CSRF-Token': SW.csrf, 'Accept': 'application/json' } }).then((r) => r.status)`);
  await page.waitFor(`!(${has("Vivo2")})`, 15000);
  assert.equal(await page.evaluate("window.__sinRecargar"), 1);
  noErrors(page);
});

test("«Archivos» de la barra vuelve a la carpeta en la que estabas (tras Recientes), sin recargar la web", async () => {
  await page.go(`${BASE}/f/home/Navegar/Sub`);
  await page.waitFor("!!document.getElementById('file-table')");
  await page.evaluate("window.__sinRecargar = 2");
  await page.evaluate("document.querySelector('.rail a[href=\"/recent\"]').click()");
  await page.waitFor("location.pathname === '/recent'");
  await page.evaluate("document.querySelector('.rail a[href=\"/files\"]').click()");
  await page.waitFor("location.pathname.indexOf('/f/home/Navegar/Sub') === 0 && !!document.getElementById('file-table')");
  assert.equal(await page.evaluate("window.__sinRecargar"), 2);
  noErrors(page);
});

test("mi actividad: el detalle se abre, Cerrar no navega y sigue al pasar de página de la tabla", async () => {
  await page.go(`${BASE}/profile/activity?view=table&topic=files&period=all&per_page=50`);
  // Recargar en la barra de la paginación y la cabecera arriba del todo al bajar
  assert.ok(await page.evaluate("!!document.querySelector('#act-tools [data-reload]')"), "botón de recargar");
  await page.evaluate("window.scrollTo(0, document.body.scrollHeight)");
  await page.waitFor("Math.abs(document.querySelector('.act-table thead th').getBoundingClientRect().top) < 2");
  await page.evaluate("window.scrollTo(0, 0)");
  await page.go(`${BASE}/profile/activity?view=table&topic=files&period=all&per_page=10`);
  const first = "document.querySelector('#activity tbody .act-open')";
  const title = "document.getElementById('act-detail-title').textContent";
  await page.evaluate("window.sinRecargar = true");
  await page.evaluate(`${first}.click()`);
  await page.waitFor("document.getElementById('activity-detail').open");
  const before = await page.evaluate(title);
  assert.equal(before, await page.evaluate(`${first}.textContent`));
  await page.evaluate("document.querySelector('#activity-detail [data-close]').click()");
  await page.waitFor("!document.getElementById('activity-detail').open");
  assert.ok((await page.evaluate("location.href")).includes("/profile/activity"), "Cerrar no sale de la página");
  // Siguiente página: solo cambian las filas (y los datos del detalle con ellas)
  await page.evaluate("document.querySelector('.pager a[rel=next], .pager a[href*=\"page=2\"]').click()");
  await page.waitFor(`${first} && ${first}.textContent !== ${JSON.stringify(before)}`);
  await page.evaluate(`${first}.click()`);
  await page.waitFor("document.getElementById('activity-detail').open");
  assert.equal(await page.evaluate(title), await page.evaluate(`${first}.textContent`));
  await page.evaluate("document.querySelector('#activity-detail [data-close]').click()");
  // Ordenar por «Qué» (en el servidor: solo cambian las filas) y el detalle sigue con lo nuevo
  await page.evaluate("document.querySelector('.act-table th[data-sort-server=action] .sort-btn').click()");
  await page.waitFor("document.querySelector('.act-table th[data-sort-server=action]').getAttribute('aria-sort') === 'ascending'");
  await page.evaluate(`${first}.click()`);
  await page.waitFor("document.getElementById('activity-detail').open");
  assert.equal(await page.evaluate(title), await page.evaluate(`${first}.textContent`));
  await page.evaluate("document.querySelector('#activity-detail [data-close]').click()");
  assert.equal(await page.evaluate("window.sinRecargar"), true, "sin recargar la página");
  noErrors(page);
});

test("mi actividad: la línea de tiempo trae más al llegar abajo y el detalle sirve también en lo nuevo", async () => {
  await page.go(`${BASE}/profile/activity?view=timeline&topic=files&period=all`);
  const items = "document.querySelectorAll('#act-timeline .act-item').length";
  const before = await page.evaluate(items);
  assert.ok(before > 0 && await page.evaluate("!!document.querySelector('#act-timeline [data-more-url]')"), "hay más");
  assert.equal(await page.evaluate("!!document.querySelector('.pager')"), false, "sin páginas");
  await page.evaluate("window.sinRecargar = true");
  await page.evaluate("document.querySelector('#act-timeline [data-more-url]').scrollIntoView()");
  await page.waitFor(`${items} > ${before}`);
  // Un día que sigue en el trozo nuevo no se repite
  const days = await page.evaluate("[...document.querySelectorAll('#act-timeline .act-day')].map((d) => d.dataset.day)");
  assert.equal(new Set(days).size, days.length, "cada día una vez");
  const last = "[...document.querySelectorAll('#act-timeline .act-body > .act-open')].at(-1)";
  await page.evaluate(`${last}.click()`);
  await page.waitFor("document.getElementById('activity-detail').open");
  assert.equal(await page.evaluate("document.getElementById('act-detail-title').textContent"),
               await page.evaluate(`${last}.textContent`));
  await page.evaluate("document.querySelector('#activity-detail [data-close]').click()");
  assert.equal(await page.evaluate("window.sinRecargar"), true, "sin recargar la página");
  noErrors(page);
});

test("buscar: los resultados llegan en segundo plano, el panel del resultado enseña la línea y los filtros cuentan", async () => {
  await page.go(`${BASE}/search?q=${encodeURIComponent('contenido:negrita')}`);
  // Busca dentro de notas.md («Texto con **negrita**.»): llega sola, sin recargar, con el trozo que coincide
  await page.waitFor("document.querySelector('.finder-done') && document.querySelectorAll('tr.finder-row').length >= 1");
  assert.match(await page.evaluate("document.querySelector('tr.finder-row .finder-snippet').textContent"), /negrita/);
  // El panel del resultado: la línea con lo buscado, marcado; Cerrar lo quita
  await page.evaluate("document.querySelector('tr.finder-row').click()");
  await page.waitFor("document.querySelector('[data-finder-peek]:not([hidden]) .finder-line.is-hit mark')");
  assert.equal(await page.evaluate("document.querySelector('.finder-line.is-hit mark').textContent.toLowerCase()"), "negrita");
  await page.evaluate("document.querySelector('[data-finder-peek-close]').click()");
  await page.waitFor("document.querySelector('[data-finder-peek]').hidden");
  // El panel de filtros cuenta lo encontrado; marcar una casilla filtra lo que se ve al momento, sin volver a buscar
  await page.evaluate("document.querySelector('[data-finder-facets]').click()");
  await page.waitFor("document.querySelector('.finder-facet-item input')");
  const visibleRows = () => page.evaluate("[...document.querySelectorAll('tr.finder-row')].filter((r) => !r.hidden).length");
  const total = await visibleRows();
  await page.evaluate("[...document.querySelectorAll('fieldset.finder-facet')].pop().querySelector('input').click()");
  const marked = await page.evaluate("document.querySelectorAll('.finder-facet-item input:checked').length");
  assert.equal(marked, 1);
  assert.ok(await visibleRows() <= total);
  await page.evaluate("document.querySelector('[data-facets-clear]').click()");
  assert.equal(await visibleRows(), total, "Quitar las marcas lo enseña todo otra vez");
  await page.evaluate("document.querySelector('[data-finder-facets]').click()");     // se recuerda: lo dejamos cerrado
  // El historial (H8): al pulsar en la caja sale el desplegable; ↓ elige, Supr quita sin recargar, Esc lo cierra
  const box = "document.querySelector('.finder-search input[name=q]')";
  await page.evaluate(`${box}.focus(); ${box}.click()`);
  await page.waitFor("!document.querySelector('[data-finder-history-menu]').hidden");
  const opts = () => page.evaluate("document.querySelectorAll('[data-finder-history-menu] .finder-history-opt').length");
  const had = await opts();
  assert.ok(had >= 1);
  await page.evaluate(`${box}.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true}))`);
  assert.equal(await page.evaluate("document.querySelector('.finder-history-opt[aria-selected=true]') !== null"), true);
  // Supr quita la elegida sin recargar (no hay botón de quitar en la línea: pulsarla es buscar)
  assert.equal(await page.evaluate("document.querySelector('[data-finder-history-menu] .btn')"), null);
  await page.evaluate(`window.__misma = 1; ${box}.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true}))`);
  await page.waitFor(`document.querySelectorAll('.finder-history-opt').length === ${had - 1}`);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  if (had > 1) {
    await page.evaluate(`${box}.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))`);
    assert.equal(await page.evaluate("document.querySelector('[data-finder-history-menu]').hidden"), true);
  }
  // Las condiciones: añadir una fila y quitarla
  await page.evaluate("document.querySelector('[data-finder-advanced]').click()");
  await page.waitFor("!document.getElementById('finder-advanced').hidden");
  const conds = () => page.evaluate("document.querySelectorAll('.finder-cond').length");
  const before = await conds();
  await page.evaluate("document.querySelector('[data-finder-add-cond]').click()");
  assert.equal(await conds(), before + 1);
  await page.evaluate("[...document.querySelectorAll('[data-finder-remove]')].pop().click()");
  assert.equal(await conds(), before);
  noErrors(page);
});

test("en uso: el explorador abierto lo marca solo, dice quién y se libera sin recargar", async () => {
  await page.go(`${BASE}/f/home/`);
  await page.waitFor("!!SW.live.state()");
  // Otro programa lo abre por la unidad de red, con un token de la misma persona
  const token = await page.evaluate(`SW.fetch('/profile/tokens', { method: 'POST',
    body: new URLSearchParams({ label: 'Office', scope: 'write', days: '30' }) })
    .then((r) => r.text()).then((said) => (/sw_[A-Za-z0-9_-]{20,}/.exec(said) || [''])[0])`);
  assert.ok(token, "el token recién creado se enseña una vez");
  const locked = await fetch(`${BASE}/dav/home/texto.txt`, { method: "LOCK", headers: { authorization: `Bearer ${token}`, depth: "0" },
    body: '<d:lockinfo xmlns:d="DAV:"><d:lockscope><d:exclusive/></d:lockscope><d:locktype><d:write/></d:locktype></d:lockinfo>' });
  assert.equal(locked.status, 200);
  const row = "document.querySelector('tr.file-row[data-name=\"texto.txt\"]')";
  await page.evaluate("window.__misma = 1; SW.live.ask()");
  await page.waitFor(`!!${row}.querySelector('.mark-in-use')`);
  await page.evaluate(`${row}.querySelector('td.num, td.col-date').click()`);
  const box = "document.getElementById('details-in-use')";
  assert.equal(await page.evaluate(`${box}.hidden`), false);
  assert.match(await page.evaluate(`${box}.querySelector('span').textContent`), /^En uso por .+ hasta las /);
  await page.evaluate(`${box}.querySelector('button').click()`);
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor(`!${row}.querySelector('.mark-in-use')`);
  assert.equal(await page.evaluate(`${box}.hidden`), true);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  noErrors(page);
});
