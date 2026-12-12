// Las tablas de la aplicación (table.files): ordenar al pulsar una cabecera y elegir qué columnas se ven. Lo hace este
// script para todas (se carga en todas las páginas, después de common.js), sin que cada plantilla tenga que hacer
// nada; también con las que llegan después sin recargar (paneles, resultados de importar…: SW.component).
//
// Ordenar
// * En el navegador, ascendente y descendente. El tipo de cada columna sale de su <th data-sort> («text», «number»,
//   «version», «date», «size») o, si no lo trae, de lo que hay en ella: números, fechas como las escribe la página
//   (22/11/26, 16:46 en castellano; 11/22/26, 4:46 PM en inglés), tamaños (1,2 MB) o texto (sin distinguir mayúsculas
//   ni tildes; 1.10 después de 1.9). El valor es el texto de la celda o su data-sort-value. Lo vacío («—») va siempre al
//   final.
// * En el servidor, las tablas que van por páginas (Usuarios, Auditoría): solo las columnas con <th
//   data-sort-server="clave">, que llevan a la misma página con ?sort=clave&order=asc|desc; la tabla dice cómo está
//   ordenada con data-sort-key y data-sort-order.
// * No se ordenan la columna de las casillas, la de las acciones (cabecera vacía o solo para lectores de pantalla) ni
//   las <th data-no-sort>. Las cabeceras pasan a ser botones (teclado y lectores de pantalla) y llevan aria-sort.
// * table[data-dirs-first]: como en el explorador, las carpetas (filas con data-dir="1") van siempre antes que los
//   archivos, se ordene por la columna que se ordene.
//
// Columnas
// * Con 3 o más columnas que se puedan quitar, un botón «Columnas» encima abre la lista para enseñar u ocultar cada
//   una (la primera, las casillas y las acciones siempre se ven). Se recuerda por tabla en este navegador
//   (SW.store; la tabla se identifica por data-table o, si no lo trae, por la página y su posición en ella).
//   Ocultar es una clase en la tabla (hide-col-N, css/admin/03-tablas.css): vale también para las filas que lleguen después.
//   Una <th data-hidden> empieza oculta hasta que la persona elija otra cosa (columnas que están ahí por si acaso).
//   El botón (solo el icono) va en la última cabecera, a la derecha (la de las acciones; si no hay, la última columna,
//   que entonces no se puede quitar), sin gastar una línea encima; su lista se abre fija sobre la página (dentro del
//   scroll de la tabla se recortaría) y se cierra al desplazar. Con table[data-tools="#selector"], dentro de ese
//   elemento (una barra que ya está ahí: la papelera, la paginación de la auditoría), con su texto.
//
// Anchos (table[data-resize])
// * Sin tocar, cada columna con el ancho que le da el navegador (la plantilla puede ajustarlas a lo más largo y dejar
//   el resto a la última, como la Auditoría). Arrastrar el borde derecho de una cabecera la ensancha o la estrecha: la
//   tabla pasa a anchos fijos y la última columna se queda con lo que sobra (o lo da cuando falta; si ni así cabe, la
//   tabla se desplaza). Doble clic en el borde: el ancho justo para lo más largo de esa columna. Se recuerda por tabla
//   en este navegador (SW.store, la misma clave que las columnas con «:widths»). Lo de arrastrar y el doble clic es
//   SW.columnWidths, el mismo del explorador de archivos (files/columns.js).
//
// No se tocan: table[data-plain] (el explorador de archivos, la matriz de accesos, formularios en tabla).
(function () {
  "use strict";

  var t = window.SW.t;
  var lang = (document.documentElement.lang || "en").toLowerCase();
  var collator = new Intl.Collator(lang || undefined, { numeric: true, sensitivity: "base" });
  var MAX_COLUMNS = 20;          // las clases hide-col-1 … hide-col-20 de css/admin/03-tablas.css

  // ------------------------------------------------------------------ valores
  function cellValue(row, index) {
    var cell = row.cells[index];
    if (!cell) return "";
    return cell.hasAttribute("data-sort-value") ? cell.getAttribute("data-sort-value") : cell.textContent.trim();
  }

  function isEmpty(value) { return value === "" || value === "—" || value === "-"; }

  var SIZE_UNITS = { b: 1, kb: 1024, mb: 1048576, gb: 1073741824, tb: 1099511627776 };
  var SIZE_RE = /^(-?[\d.,]+)\s*(B|KB|MB|GB|TB|KiB|MiB|GiB|TiB)$/i;
  var DATE_RE = /^(\d{1,2})\/(\d{1,2})\/(\d{2,4})(?:,?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp]\.?\s?[Mm]\.?)?)?$/;
  var NUMBER_RE = /^-?[\d\s.,]*\d$/;

  function toNumber(text) {
    var s = text.replace(/\s/g, "");
    // «1.234,5» (castellano) o «1,234.5» (inglés): el último separador con 1–2 cifras detrás es el decimal
    if (/,\d{1,2}$/.test(s)) s = s.replace(/\./g, "").replace(",", ".");
    else s = s.replace(/,/g, "");
    return parseFloat(s);
  }

  function toSize(text) {
    var m = SIZE_RE.exec(text);
    if (!m) return NaN;
    return toNumber(m[1]) * (SIZE_UNITS[m[2].toLowerCase().replace("i", "")] || 1);
  }

  function toDate(text) {
    var m = DATE_RE.exec(text);
    if (!m) return NaN;
    var a = +m[1], b = +m[2], year = +m[3];
    var day = lang.indexOf("en") === 0 ? b : a, month = lang.indexOf("en") === 0 ? a : b;
    if (year < 100) year += 2000;
    var hour = m[4] ? +m[4] : 0;
    if (m[7]) {                                          // 4:46 PM
      var pm = /^p/i.test(m[7]);
      if (hour === 12) hour = pm ? 12 : 0; else if (pm) hour += 12;
    }
    return Date.UTC(year, month - 1, day, hour, m[5] ? +m[5] : 0, m[6] ? +m[6] : 0);
  }

  // El tipo de una columna: el de su <th data-sort> o el que tienen todos sus valores no vacíos
  function columnType(table, th) {
    if (th.dataset.sort) return th.dataset.sort;
    var values = Array.prototype.map.call(table.tBodies[0].rows, function (row) { return cellValue(row, th.cellIndex); })
      .filter(function (v) { return !isEmpty(v); });
    if (!values.length) return "text";
    var all = function (test) { return values.every(test); };
    if (all(function (v) { return !isNaN(toDate(v)); })) return "date";
    if (all(function (v) { return !isNaN(toSize(v)); })) return "size";
    if (all(function (v) { return NUMBER_RE.test(v) && !isNaN(toNumber(v)); })) return "number";
    return "text";
  }

  function compare(type, a, b) {
    if (type === "number" || type === "date" || type === "size") {
      var parse = type === "date" ? toDate : type === "size" ? toSize : toNumber;
      var x = parse(a), y = parse(b);
      if (!isNaN(x) && !isNaN(y)) return x - y;
    }
    return collator.compare(a, b);      // «version» también: la comparación numérica ordena 1.9 < 1.10
  }

  // ------------------------------------------------------------------ ordenar
  function sortBy(table, th, descending) {
    var index = th.cellIndex;
    var type = columnType(table, th);
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows).filter(function (r) { return r.cells.length > 1 || !r.cells[0] || r.cells[0].colSpan <= 1; });
    if (rows.length < 2) return setSorted(table, th, descending);
    var dirsFirst = table.hasAttribute("data-dirs-first");
    rows.sort(function (r1, r2) {
      if (dirsFirst && (r1.dataset.dir === "1") !== (r2.dataset.dir === "1")) return r1.dataset.dir === "1" ? -1 : 1;
      var a = cellValue(r1, index), b = cellValue(r2, index);
      var blank = isEmpty(a) || isEmpty(b);
      if (blank) return isEmpty(a) === isEmpty(b) ? 0 : (isEmpty(a) ? 1 : -1);   // lo vacío, al final (también en descendente)
      var result = compare(type, a, b);
      return descending ? -result : result;
    });
    rows.forEach(function (row) { body.appendChild(row); });
    setSorted(table, th, descending);
  }

  function setSorted(table, th, descending) {
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (cell) {
      if (cell.hasAttribute("aria-sort")) cell.setAttribute("aria-sort", "none");
    });
    th.setAttribute("aria-sort", descending ? "descending" : "ascending");
  }

  // La dirección de la misma página ordenada por ``key`` (en el servidor): vuelve a la primera página
  function serverUrl(key, descending) {
    var url = new URL(location.href);
    url.searchParams.set("sort", key);
    url.searchParams.set("order", descending ? "desc" : "asc");
    url.searchParams.delete("page");
    return url.toString();
  }

  // Las columnas que no se ordenan ni se quitan: casillas, acciones (sin texto visible) y las marcadas
  function isCheckColumn(th) { return th.classList.contains("col-check") || th.classList.contains("check-col") || !!th.querySelector("input[type=checkbox]"); }
  function isActionsColumn(th) {
    var visible = th.cloneNode(true);
    Array.prototype.forEach.call(visible.querySelectorAll(".sr-only"), function (n) { n.remove(); });
    return !visible.textContent.trim() || th.classList.contains("actions");
  }
  function label(th) {
    var visible = th.cloneNode(true);
    Array.prototype.forEach.call(visible.querySelectorAll(".sr-only, .sort-arrow"), function (n) { n.remove(); });
    return visible.textContent.trim().replace(/\s+/g, " ");
  }

  function wireSort(table) {
    var server = table.querySelector("th[data-sort-server]") !== null;
    var current = table.dataset.sortKey || "";
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th) {
      if (th.hasAttribute("data-no-sort") || isCheckColumn(th) || isActionsColumn(th)) return;
      if (server && !th.dataset.sortServer) return;          // van por páginas: solo las que sabe ordenar el servidor
      var text = label(th);
      var button = document.createElement("button");
      button.type = "button";
      button.className = "sort-btn";
      button.title = t("Sort by %(column)s", { column: text });
      while (th.firstChild) button.appendChild(th.firstChild);
      th.appendChild(button);
      th.setAttribute("aria-sort", "none");
      if (server && th.dataset.sortServer === current) {
        th.setAttribute("aria-sort", table.dataset.sortOrder === "desc" ? "descending" : "ascending");
      }
      button.addEventListener("click", function () {
        var descending = th.getAttribute("aria-sort") === "ascending";   // la primera vez, ascendente; luego alterna
        if (server) {
          var to = serverUrl(th.dataset.sortServer, descending);
          // Solo las filas (softnav.js); la página entera si la tabla lo pide o no hay navegación sin recargar
          if (window.SW.nav && window.SW.nav.rows && !table.hasAttribute("data-reload-page")) window.SW.nav.rows(table, to);
          else if (window.SW.nav && window.SW.nav.softFor(to, table)) window.SW.nav.go(to);
          else location.href = to;
        }
        else sortBy(table, th, descending);
      });
    });
  }

  // ------------------------------------------------------------------ columnas
  function tableKey(table) {
    if (table.dataset.table) return "sw-cols:" + table.dataset.table;
    var all = Array.prototype.slice.call(document.querySelectorAll("table.files:not([data-plain])"));
    return "sw-cols:" + location.pathname + ":" + Math.max(all.indexOf(table), 0);
  }

  // Lo elegido en este navegador o, si no se ha tocado, las columnas <th data-hidden>
  function readHidden(key, defaults) {
    var stored = window.SW.store(key);
    if (stored === null || stored === undefined) return defaults.slice();
    try { return JSON.parse(stored); } catch (e) { return defaults.slice(); }
  }

  function saveHidden(key, hidden, defaults) {
    var same = hidden.length === defaults.length && hidden.every(function (h) { return defaults.indexOf(h) >= 0; });
    window.SW.store(key, same ? null : JSON.stringify(hidden));
  }

  function applyHidden(table, columns, hidden) {
    columns.forEach(function (col) {
      var off = hidden.indexOf(col.label) !== -1;
      table.classList.toggle("hide-col-" + (col.th.cellIndex + 1), off);
      col.box.checked = !off;
    });
  }

  function wireColumns(table) {
    // data-no-columns: sin Columnas; con un hueco (data-tools), Recargar sí (el Explorador de la papelera)
    var noColumns = table.hasAttribute("data-no-columns");
    if (noColumns && !table.dataset.tools) return;
    var cells = Array.prototype.slice.call(table.tHead.rows[0].cells);
    if (cells.length > MAX_COLUMNS) return;
    var slot = table.dataset.tools ? document.querySelector(table.dataset.tools) : null;
    var host = slot ? null : cells[cells.length - 1];          // la última cabecera: ahí va el botón
    var columns = cells.filter(function (th, i) {
      return i > 0 && th !== host && !isCheckColumn(th) && !isActionsColumn(th) && !(i === 1 && isCheckColumn(cells[0]));
    }).map(function (th) { return { th: th, label: label(th) }; });
    // Tablas pequeñas: sin Columnas; con su hueco en una barra (data-tools: las que van por páginas), Recargar sí
    var few = noColumns || columns.length < 3;
    if (few && !slot) return;
    var key = tableKey(table);
    var defaults = columns.filter(function (c) { return c.th.hasAttribute("data-hidden"); }).map(function (c) { return c.label; });

    var menu = window.SW.el("details", "popover table-columns" + (host ? " in-head" : ""));
    var summary = window.SW.el("summary", "btn btn-small" + (host ? " btn-icon" : ""));
    summary.appendChild(window.SW.icon("list", "icon-sm"));
    if (host) {
      summary.title = t("Columns");
      summary.setAttribute("aria-label", t("Columns"));
    } else summary.appendChild(document.createTextNode(t("Columns")));
    menu.appendChild(summary);
    var body = window.SW.el("div", "popover-body table-columns-body");
    body.setAttribute("role", "group");
    body.setAttribute("aria-label", t("Columns"));
    columns.forEach(function (col) {
      var row = window.SW.el("label", "check");
      col.box = document.createElement("input");
      col.box.type = "checkbox";
      col.box.checked = true;
      row.appendChild(col.box);
      row.appendChild(document.createTextNode(" " + col.label));
      body.appendChild(row);
      col.box.addEventListener("change", function () {
        var hidden = columns.filter(function (c) { return !c.box.checked; }).map(function (c) { return c.label; });
        saveHidden(key, hidden, defaults);
        applyHidden(table, columns, hidden);
        if (table.swRefit) table.swRefit();          // anchos fijos (data-resize): la que vuelve, con el suyo
      });
    });
    var reset = window.SW.el("button", "btn btn-small btn-ghost");
    reset.appendChild(window.SW.icon("eye", "icon-sm"));
    reset.appendChild(document.createTextNode(t("Show all columns")));
    reset.type = "button";
    reset.addEventListener("click", function () {
      saveHidden(key, [], defaults);
      applyHidden(table, columns, []);
      if (table.swRefit) table.swRefit();
    });
    body.appendChild(reset);
    menu.appendChild(body);

    // Recargar (data-reload, softnav.js): junto a Columnas, salvo en lo que llega dentro de un diálogo o lo marcado
    var reloadBtn = null;
    if (!table.closest("dialog") && !table.hasAttribute("data-no-reload")) {
      reloadBtn = window.SW.el("button", "btn btn-small btn-icon table-reload");
      reloadBtn.type = "button";
      // Solo sus filas (y la paginación), sin tocar lo demás de la página (softnav.js); con data-reload-page, la
      // página entera (scripts que preparan fila a fila)
      reloadBtn.setAttribute("data-reload", table.hasAttribute("data-reload-page") ? "" : "rows");
      reloadBtn.swTable = table;
      reloadBtn.title = t("Reload");
      reloadBtn.setAttribute("aria-label", t("Reload"));
      reloadBtn.appendChild(window.SW.icon("sync", "icon-sm"));
      // Sin softnav.js (páginas sin sesión), como F5
      reloadBtn.addEventListener("click", function () { if (!window.SW.nav) location.reload(); });
    }
    if (slot) {
      // En una barra, del tamaño de lo que tiene al lado (normales en la de la papelera, pequeños en la paginación)
      var near = Array.prototype.filter.call((slot.parentElement || slot).querySelectorAll(".btn"),
                                             function (b) { return !slot.contains(b); })[0];
      if (near && !near.classList.contains("btn-small")) {
        summary.classList.remove("btn-small");
        if (reloadBtn) reloadBtn.classList.remove("btn-small");
      }
      var bar = window.SW.el("div", "table-tools");
      if (reloadBtn) bar.appendChild(reloadBtn);
      if (!few) bar.appendChild(menu);
      slot.appendChild(bar);
    } else {
      // En la celda, una fila: lo que ya tenía (su título, el botón de ordenar) a la izquierda y los botones a la
      // derecha, alineados (con un float y cosas en línea, cada uno quedaba a una altura)
      host.classList.add("has-columns");
      var split = window.SW.el("div", "th-split");
      var caption = window.SW.el("span", "th-split-label");
      while (host.firstChild) caption.appendChild(host.firstChild);
      split.appendChild(caption);
      var tools = window.SW.el("span", "table-head-tools");
      if (reloadBtn) tools.appendChild(reloadBtn);
      tools.appendChild(menu);
      split.appendChild(tools);
      host.appendChild(split);
      // Su lista, fija junto al botón (dentro del scroll de la tabla se recortaría); al desplazar se cierra. Se
      // coloca en el mismo clic que la abre: el evento «toggle» llega en otra tarea y, hasta entonces, la lista ya
      // abierta podía verse un momento en otro sitio
      summary.addEventListener("click", function (e) {
        e.preventDefault();
        menu.open = !menu.open;
        place();
      });
      menu.addEventListener("toggle", place);
    }
    applyHidden(table, columns, few ? [] : readHidden(key, defaults));      // sin el botón, nada oculto

    // Debajo del botón y alineada con su borde derecho, siempre dentro de la pantalla: si no cabe debajo, encima; si
    // tampoco, donde quepa más con su propio scroll
    function place() {
      if (!menu.open || !host) return;
      var GAP = 6, EDGE = 8;
      var vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
      body.style.maxHeight = "";
      body.style.right = "auto";
      body.style.left = "0px";
      body.style.top = "0px";
      var r = summary.getBoundingClientRect();
      var b = body.getBoundingClientRect();
      var w = b.width, h = b.height;
      var left = Math.max(EDGE, Math.min(r.right - w, vw - w - EDGE));
      var below = vh - r.bottom - GAP - EDGE, above = r.top - GAP - EDGE;
      var top = r.bottom + GAP;
      if (h > below && above > below) {
        top = Math.max(EDGE, r.top - GAP - h);
        if (h > above) body.style.maxHeight = above + "px";
      } else if (h > below) {
        body.style.maxHeight = Math.max(below, 80) + "px";
      }
      // Si algún contenedor cambia la referencia de «fixed» (transform, filter…), se resta lo que esté movida
      body.style.left = Math.round(left - b.left) + "px";
      body.style.top = Math.round(top - b.top) + "px";
    }
  }

  // ------------------------------------------------------------------ anchos
  // SW.columnWidths(table, opts): el borde de cada cabecera (.col-resize, css en css/files/) se arrastra para cambiar su
  // ancho y, con doble clic, se pone el justo para lo más largo de esa columna (cabecera y filas). Lo comparten las
  // tablas data-resize (abajo) y el explorador de archivos (files/columns.js, que guarda los anchos en la cuenta).
  // opts: set(th, ancho) lo aplica; start(th)/end(th) al empezar y al acabar (end también tras el doble clic); min y
  // max en px; on(target, tipo, fn) para añadir los oyentes (el scope.on de un componente; si no, addEventListener)
  function needed(cell, inner) {
    // Una copia de su contenido en una sonda invisible de ancho «lo que ocupe» dentro de la misma celda (con sus mismos
    // estilos), más su relleno: el contenido de verdad puede estar recortado al ancho de ahora
    var probe = document.createElement("div");
    probe.setAttribute("aria-hidden", "true");
    probe.style.cssText = "position: absolute; left: 0; top: 0; visibility: hidden; width: max-content; white-space: nowrap";
    Array.prototype.forEach.call((inner || cell).childNodes, function (node) {
      if (!(node.classList && node.classList.contains("col-resize"))) probe.appendChild(node.cloneNode(true));
    });
    cell.appendChild(probe);
    var width = probe.getBoundingClientRect().width;
    probe.remove();
    var css = getComputedStyle(cell);
    return Math.ceil(width + (parseFloat(css.paddingLeft) || 0) + (parseFloat(css.paddingRight) || 0));
  }

  window.SW.columnWidths = function (table, opts) {
    var min = opts.min || 48, max = opts.max || 1200;
    var on = opts.on || function (target, type, fn, o) { target.addEventListener(type, fn, o); };
    function clamp(w) { return Math.round(Math.min(max, Math.max(min, w))); }
    on(table, "pointerdown", function (e) {
      var grip = e.target.closest(".col-resize");
      if (!grip || e.button !== 0) return;
      var th = grip.closest("th");
      e.preventDefault();
      if (opts.start) opts.start(th);
      var startX = e.clientX, start = th.getBoundingClientRect().width;
      table.classList.add("is-resizing");
      grip.setPointerCapture(e.pointerId);
      function move(ev) { opts.set(th, clamp(start + ev.clientX - startX)); }
      function up() {
        grip.removeEventListener("pointermove", move);
        grip.removeEventListener("pointerup", up);
        grip.removeEventListener("pointercancel", up);
        table.classList.remove("is-resizing");
        if (opts.end) opts.end(th);
      }
      grip.addEventListener("pointermove", move);
      grip.addEventListener("pointerup", up);
      grip.addEventListener("pointercancel", up);
    });
    // Un clic en el borde no ordena por esa columna
    on(table, "click", function (e) {
      if (e.target.closest(".col-resize")) { e.preventDefault(); e.stopPropagation(); }
    }, true);
    on(table, "dblclick", function (e) {
      var grip = e.target.closest(".col-resize");
      if (!grip) return;
      e.preventDefault();
      var th = grip.closest("th");
      var index = th.cellIndex;
      // La cabecera: solo su título (el borde sobresale y contaría), con sitio para la flecha de orden
      var widest = needed(th, th.querySelector(".sort-link, .sort-btn")) + 12;
      Array.prototype.forEach.call(table.tBodies[0].rows, function (row) {
        var cell = row.cells[index];
        if (cell && !row.hidden && row.cells.length === table.tHead.rows[0].cells.length) widest = Math.max(widest, needed(cell));
      });
      opts.set(th, clamp(widest));
      if (opts.end) opts.end(th);
    });
  };

  // table[data-resize]: sin tocar, los anchos que le dé el navegador (y la plantilla); con alguno cambiado, todas fijas y
  // la última con lo que sobra (o lo que da cuando falta). Recordado por tabla en este navegador
  var LAST_MIN = 160;
  function wireWidths(table) {
    if (!table.hasAttribute("data-resize")) return;
    var key = tableKey(table) + ":widths";
    var heads = Array.prototype.slice.call(table.tHead.rows[0].cells);
    var last = heads[heads.length - 1];
    var widths = {};
    try { widths = JSON.parse(window.SW.store(key) || "{}") || {}; } catch (e) { widths = {}; }
    function some() { return Object.keys(widths).length > 0; }

    // Anchos fijos: los guardados y, de las demás (menos la última), el que tienen ahora
    function fix() {
      var natural = heads.map(function (th) { return th.getBoundingClientRect().width; });
      var total = 0;
      heads.forEach(function (th, i) {
        if (th === last) { th.style.width = ""; return; }
        var w = widths[i] || Math.round(natural[i]);
        th.style.width = natural[i] ? w + "px" : "";            // una columna oculta (Columnas) no cuenta
        if (natural[i]) total += w;
      });
      table.classList.add("is-sized");
      table.style.minWidth = total + LAST_MIN + "px";
    }
    function free() {
      heads.forEach(function (th) { th.style.width = ""; });
      table.classList.remove("is-sized");
      table.style.minWidth = "";
    }

    heads.forEach(function (th) {
      if (th === last) return;
      var grip = window.SW.el("span", "col-resize");
      grip.setAttribute("aria-hidden", "true");
      grip.title = t("Drag to change the width; double click: fit to the longest");
      th.appendChild(grip);
    });
    window.SW.columnWidths(table, {
      start: function () { if (!table.classList.contains("is-sized")) fix(); },
      set: function (th, w) { widths[th.cellIndex] = w; fix(); },
      end: function () { window.SW.store(key, some() ? JSON.stringify(widths) : null); },
    });
    if (some()) fix();
    // Filas nuevas (recargar, otra página): las columnas sin ancho guardado, otra vez a lo que pidan las de ahora
    table.swRefit = function () { if (some()) { free(); fix(); } };
  }

  // ------------------------------------------------------------------ todas
  function wire(table) {
    if (!table.tHead || !table.tHead.rows.length || !table.tBodies.length || table.dataset.tableReady === "1") return;
    if (table.hasAttribute("data-plain")) return;
    table.dataset.tableReady = "1";
    wireSort(table);
    wireColumns(table);
    wireWidths(table);
  }

  // Las listas de columnas abiertas en una cabecera se cierran al desplazar o cambiar el tamaño (van fijas)
  function closeHeadMenus(e) {
    Array.prototype.forEach.call(document.querySelectorAll(".table-columns.in-head[open]"), function (d) {
      if (!e || !e.target || !e.target.nodeType || !d.contains(e.target)) d.open = false;
    });
  }
  window.addEventListener("scroll", closeHeadMenus, true);
  window.addEventListener("resize", closeHeadMenus);
  document.addEventListener("click", function (e) {
    Array.prototype.forEach.call(document.querySelectorAll(".table-columns.in-head[open]"), function (d) {
      if (!d.contains(e.target)) d.open = false;
    });
  });

  // Un componente de la base: cada tabla, la de la página y las que lleguen después (paneles, importar, modales…)
  window.SW.component("table.files", wire, { global: true });
  // Filas nuevas de una tabla ya preparada (recargar o paginar solo las filas, softnav.js): ordenadas como estaban
  // (en el navegador) o con la cabecera al día (en el servidor: data-sort-key/order de la página nueva)
  document.addEventListener("sw:content", function (e) {
    var body = e.detail;
    var table = body && body.tagName === "TBODY" ? body.parentElement : null;
    if (!table || table.dataset.tableReady !== "1" || !table.tHead) return;
    if (table.swRefit) table.swRefit();
    var server = table.querySelector("th[data-sort-server]") !== null;
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th) {
      if (server && th.dataset.sortServer) {
        var on = th.dataset.sortServer === table.dataset.sortKey;
        th.setAttribute("aria-sort", on ? (table.dataset.sortOrder === "desc" ? "descending" : "ascending") : "none");
      }
    });
    if (server) return;
    var sorted = table.querySelector("thead th[aria-sort=ascending], thead th[aria-sort=descending]");
    if (sorted) sortBy(table, sorted, sorted.getAttribute("aria-sort") === "descending");
  });
  // Lo de antes (Personas → Importar lo llama con los resultados que llegan mientras se escribe)
  window.SW.sortable = function (root) {
    Array.prototype.forEach.call((root || document).querySelectorAll("table.files"), wire);
  };
})();
