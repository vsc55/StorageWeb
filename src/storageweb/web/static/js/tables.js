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
//   ordenada con data-sort-key y data-sort-order. Ordenar vuelve a la primera página: quita ?page=. Con varias listas en
//   la misma página, table[data-sort-arg="tokens_"]: ?tokens_sort=, ?tokens_order= y ?tokens_page=.
// * No se ordenan la columna de las casillas, la de las acciones (cabecera vacía o solo para lectores de pantalla) ni
//   las <th data-no-sort>. Las cabeceras pasan a ser botones (teclado y lectores de pantalla) y llevan aria-sort.
//
// Columnas
// * Con 3 o más columnas que se puedan quitar, un botón «Columnas» encima abre la lista para enseñar u ocultar cada
//   una (la primera, las casillas y las acciones siempre se ven). Se recuerda por tabla en este navegador
//   (SW.store; la tabla se identifica por data-table o, si no lo trae, por la página y su posición en ella).
//   Ocultar es una clase en la tabla (hide-col-N, css/admin/03-tables.css): vale también para las filas que lleguen después.
//   Una <th data-hidden> empieza oculta hasta que la persona elija otra cosa (columnas que están ahí por si acaso).
//   El botón (solo el icono) va en la última cabecera, a la derecha (la de las acciones; si no hay, la última columna,
//   que entonces no se puede quitar), sin gastar una línea encima; su lista se abre fija sobre la página (dentro del
//   scroll de la tabla se recortaría) y se cierra al desplazar. Con table[data-tools="#selector"], dentro de ese
//   elemento (una barra que ya está ahí: la papelera, la paginación de la auditoría), con su texto.
//
// Anchos (table[data-resize])
// * Sin tocar, cada columna con el ancho que le da el navegador (la plantilla puede ajustarlas a lo más largo y dejar
//   el resto a la última, como la Auditoría). Arrastrar el borde derecho de una cabecera la ensancha o la estrecha: la
//   tabla pasa a anchos fijos y la columna elástica —la <th data-fill> o, si no hay, la última— se queda con lo que
//   sobra (o lo da cuando falta; si ni así cabe, la tabla se desplaza). Con una <th data-fill> la tabla cabe desde el
//   principio (las demás se estrechan si hace falta). La de las acciones, con su ancho y pegada a la derecha. Doble clic en el borde: el ancho justo para lo más largo de esa columna. Se recuerda por tabla
//   en este navegador (SW.store, la misma clave que las columnas con «:widths»). Lo de arrastrar y el doble clic es
//   SW.columnWidths, el mismo del explorador de archivos (files/columns.js).
//
// Orden (table[data-reorder])
// * Arrastrar una cabecera delante o detrás de otra mueve la columna entera (SW.reorder, como el explorador de
//   archivos): todas menos las casillas, las acciones y la última (la del botón Columnas). Cada columna lleva su
//   posición en la plantilla (data-col-id, que también da la clave de su ancho y su orden) y el orden se recuerda por
//   tabla en este navegador (la misma clave con «:order»); las filas que llegan después (recargar, otra página)
//   vienen en el de la plantilla y se colocan como las de ahora. «Restablecer el orden y los anchos» en Columnas.
//
// Filas de detalle (tr[data-detail], una o varias seguidas justo después de la suya)
// * Un desplegable colgando de una fila (los enlaces de un archivo en Acceso → Enlaces): empiezan ocultas (hidden) y
//   las abre o cierra un botón [data-detail-toggle] de su fila (aria-expanded; la fila, .is-open). Al ordenar van
//   siempre detrás de la suya, en su orden, y no cuentan para el tipo de la columna. Con tantas celdas como la cabecera
//   son filas como las demás (se mueven con las columnas y las ocultan las quitadas); una de una sola celda (colspan)
//   no, ni lo que lleve dentro (css/admin/03-tables.css). Junto a Recargar y Columnas, un botón las abre todas o, si
//   ya lo están, las cierra todas.
// * tr[data-detail][data-detail-load="url"], de una sola celda: su contenido (lo caro de calcular: la ficha de un token) se
//   pide al abrirla, con «Cargando…» mientras llega, y se quita al cerrarla; no entra en lo de abrirlas todas. Al ponerse al día la lista (live.js, patch.js), la de
//   una abierta se vuelve a pedir y se cambia solo lo distinto.
//
// No se tocan: table[data-plain] (el explorador de archivos, la matriz de accesos, formularios en tabla).
(function () {
  "use strict";

  var t = window.SW.t;
  var lang = (document.documentElement.lang || "en").toLowerCase();
  var collator = new Intl.Collator(lang || undefined, { numeric: true, sensitivity: "base" });
  var MAX_COLUMNS = 20;          // las clases hide-col-1 … hide-col-20 de css/admin/03-tables.css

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
    var values = Array.prototype.filter.call(table.tBodies[0].rows, function (row) { return !row.hasAttribute("data-detail"); })
      .map(function (row) { return cellValue(row, th.cellIndex); })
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

  // Las filas de detalle de ``row``: las tr[data-detail] seguidas justo después
  function detailsOf(row) {
    var out = [];
    for (var next = row.nextElementSibling; next && next.hasAttribute("data-detail"); next = next.nextElementSibling) out.push(next);
    return out;
  }

  // El contenido de una fila de detalle que se pide al abrirla (data-detail-load); al cerrarla se quita
  function loadDetail(detail, open) {
    var cell = detail.cells[0];
    if (!open) { cell.replaceChildren(); return; }
    var box = window.SW.el("div", "detail-loading");
    box.setAttribute("role", "status");
    box.append(window.SW.el("span", "spinner"), window.SW.el("span", null, t("Loading…")));
    cell.replaceChildren(box);
    window.SW.fetch(detail.dataset.detailLoad).then(window.SW.text).then(function (html) {
      if (!detail.hidden) window.SW.fill(cell, html);
    }).catch(function () { box.textContent = t("Could not connect to the server."); });
  }

  // La lista se ha puesto al día (patch.js): las que están abiertas, también, tocando solo lo que ha cambiado. Sin red o si el
  // token ya no existe se quedan como están
  document.addEventListener("sw:patched", function () {
    document.querySelectorAll("tr[data-detail-load]:not([hidden])").forEach(function (detail) {
      if (!detail.getClientRects().length) return;                       // en otra pestaña
      window.SW.fetch(detail.dataset.detailLoad).then(window.SW.text).then(function (html) {
        var now = detail.cells[0].firstElementChild;
        var fresh = new DOMParser().parseFromString(html, "text/html").body.firstElementChild;
        if (!now || !fresh || !detail.isConnected || detail.hidden) return;
        if (now.classList.contains("detail-loading")) window.SW.fill(detail.cells[0], html);    // aún no había llegado, o falló
        else window.SW.patch(now, fresh);
      }).catch(function () { /* la próxima vez */ });
    });
  });

  // Abre (``open``) o cierra las filas de detalle de ``row``; ``button``, el suyo
  function setDetails(row, button, open) {
    detailsOf(row).forEach(function (d) {
      d.hidden = !open;
      if (d.dataset.detailLoad) loadDetail(d, open);
    });
    button.setAttribute("aria-expanded", open ? "true" : "false");
    row.classList.toggle("is-open", open);
  }

  // El botón «Expandir todo / Contraer todo» de una tabla con filas de detalle (o null): con alguna cerrada, las abre
  // todas; si no, las cierra. Su icono y su texto dicen lo que hará
  function detailsButton(table) {
    var toggles = function () {
      return Array.prototype.filter.call(table.querySelectorAll("[data-detail-toggle]"), function (b) {
        return b.closest("table") === table;
      });
    };
    if (!toggles().length || table.querySelector("tr[data-detail-load]")) return null;
    var button = window.SW.el("button", "btn btn-small btn-icon table-details");
    button.type = "button";
    var anyClosed = function () { return toggles().some(function (b) { return b.getAttribute("aria-expanded") !== "true"; }); };
    table.swPaintDetails = function () {
      var expand = anyClosed();
      var text = t(expand ? "Expand all" : "Collapse all");
      button.title = text;
      button.setAttribute("aria-label", text);
      button.replaceChildren(window.SW.icon(expand ? "maximize" : "minimize", "icon-sm"));
    };
    button.addEventListener("click", function () {
      var open = anyClosed();
      toggles().forEach(function (b) { setDetails(b.closest("tr"), b, open); });
      table.swPaintDetails();
    });
    table.swPaintDetails();
    return button;
  }

  // ------------------------------------------------------------------ ordenar
  function sortBy(table, th, descending) {
    var index = th.cellIndex;
    var type = columnType(table, th);
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows).filter(function (r) {
      return !r.hasAttribute("data-detail") && (r.cells.length > 1 || !r.cells[0] || r.cells[0].colSpan <= 1);
    });
    // Cada fila con su detalle (filas de detalle): van juntas
    rows.forEach(function (r) { r.swDetail = detailsOf(r); });
    if (rows.length < 2) return setSorted(table, th, descending);
    rows.sort(function (r1, r2) {
      var a = cellValue(r1, index), b = cellValue(r2, index);
      var blank = isEmpty(a) || isEmpty(b);
      if (blank) return isEmpty(a) === isEmpty(b) ? 0 : (isEmpty(a) ? 1 : -1);   // lo vacío, al final (también en descendente)
      var result = compare(type, a, b);
      return descending ? -result : result;
    });
    rows.forEach(function (row) {
      body.appendChild(row);
      row.swDetail.forEach(function (d) { body.appendChild(d); });
    });
    setSorted(table, th, descending);
  }

  function setSorted(table, th, descending) {
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (cell) {
      if (cell.hasAttribute("aria-sort")) cell.setAttribute("aria-sort", "none");
    });
    th.setAttribute("aria-sort", descending ? "descending" : "ascending");
  }

  // La dirección de la misma página ordenada por ``key`` (en el servidor): vuelve a la primera página (?page=)
  function serverUrl(table, key, descending) {
    var url = new URL(location.href);
    var arg = table.dataset.sortArg || "";
    url.searchParams.set(arg + "sort", key);
    url.searchParams.set(arg + "order", descending ? "desc" : "asc");
    url.searchParams.delete(arg + "page");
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
          var to = serverUrl(table, th.dataset.sortServer, descending);
          // Solo las filas (softnav.js); la página entera si no hay navegación sin recargar
          if (window.SW.nav && window.SW.nav.rows) window.SW.nav.rows(table, to);
          else if (window.SW.nav && window.SW.nav.softFor(to, table)) window.SW.nav.go(to);
          else location.href = to;
        }
        else sortBy(table, th, descending);
      });
    });
  }

  // ------------------------------------------------------------------ columnas
  function tableKey(table) {
    if (table.dataset.table) return "sw.table.cols:" + table.dataset.table;
    var all = Array.prototype.slice.call(document.querySelectorAll("table.files:not([data-plain])"));
    return "sw.table.cols:" + location.pathname + ":" + Math.max(all.indexOf(table), 0);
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
    for (var n = 1; n <= MAX_COLUMNS; n++) table.classList.remove("hide-col-" + n);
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
    // Con columnas que se mueven o se ensanchan: volver al orden y los anchos de la plantilla
    if (table.hasAttribute("data-reorder") || table.hasAttribute("data-resize")) {
      var layout = window.SW.el("button", "btn btn-small btn-ghost");
      layout.appendChild(window.SW.icon("reset", "icon-sm"));
      layout.appendChild(document.createTextNode(t(table.hasAttribute("data-reorder") ? "Reset order and widths" : "Reset widths")));
      layout.type = "button";
      layout.addEventListener("click", function () {
        if (table.swResetOrder) table.swResetOrder();
        if (table.swResetWidths) table.swResetWidths();
      });
      body.appendChild(layout);
    }
    menu.appendChild(body);
    // Después de mover una columna (orden): la lista en el orden de ahora y cada clase hide-col-N en su sitio
    table.swApplyHidden = function () {
      columns.sort(function (a, b) { return a.th.cellIndex - b.th.cellIndex; });
      columns.forEach(function (col) { body.insertBefore(col.box.parentNode, reset); });
      applyHidden(table, columns, columns.filter(function (c) { return !c.box.checked; }).map(function (c) { return c.label; }));
    };

    // Recargar (data-reload, softnav.js): junto a Columnas, salvo en lo que llega dentro de un diálogo
    var reloadBtn = null;
    if (!table.closest("dialog")) {
      reloadBtn = window.SW.el("button", "btn btn-small btn-icon table-reload");
      reloadBtn.type = "button";
      // Solo sus filas (y la paginación), sin tocar lo demás de la página (softnav.js)
      reloadBtn.setAttribute("data-reload", "rows");
      reloadBtn.swTable = table;
      reloadBtn.title = t("Reload");
      reloadBtn.setAttribute("aria-label", t("Reload"));
      reloadBtn.appendChild(window.SW.icon("sync", "icon-sm"));
      // Sin softnav.js (páginas sin sesión), como F5
      reloadBtn.addEventListener("click", function () { if (!window.SW.nav) location.reload(); });
    }
    var allBtn = detailsButton(table);                 // filas de detalle: abrir o cerrar todas
    if (slot) {
      // En una barra, del tamaño de lo que tiene al lado (normales en la de la papelera, pequeños en la paginación)
      var near = Array.prototype.filter.call((slot.parentElement || slot).querySelectorAll(".btn"),
                                             function (b) { return !slot.contains(b); })[0];
      if (near && !near.classList.contains("btn-small")) {
        summary.classList.remove("btn-small");
        if (reloadBtn) reloadBtn.classList.remove("btn-small");
      }
      var bar = window.SW.el("div", "table-tools");
      if (allBtn) bar.appendChild(allBtn);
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
      if (allBtn) tools.appendChild(allBtn);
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
  // la elástica (th[data-fill]; si no hay, la última) con lo que sobra o lo que da cuando falta. Con una th[data-fill],
  // además, la tabla cabe desde el principio: si no, cede primero la elástica (hasta FILL_MIN o su data-fill-min) y luego las que no se
  // han tocado, a partes proporcionales (hasta AUTO_MIN); se vuelve a ajustar al cambiar de ancho. La de las acciones
  // (la última, sin título) se queda con su ancho, sin borde, y pegada a la derecha (css/admin/03-tables.css).
  // Una th[data-keep-width] tampoco cede al caber (una IP o un código: cortados no sirven); th[data-fill-min] = lo menos
  // que se queda la elástica, si no es FILL_MIN.
  // Recordado por tabla en este navegador
  var FILL_MIN = 160, AUTO_MIN = 64;
  function wireWidths(table) {
    if (!table.hasAttribute("data-resize")) return;
    var key = tableKey(table) + ":widths";
    var heads = headsOf(table);
    var last = heads[heads.length - 1];          // la última no se mueve (orden): siempre la misma
    var actions = last.dataset.colActions ? last : null;
    var fill = table.querySelector("thead th[data-fill]") || (actions ? heads[heads.length - 2] : last);
    var fit = !!table.querySelector("thead th[data-fill]");
    // Lo menos que se queda la elástica: FILL_MIN, o lo que diga su th[data-fill-min] (una de textos cortos, como el
    // navegador de Sesiones abiertas, deja así sitio a las demás)
    var fillMin = +(fill && fill.dataset.fillMin) || FILL_MIN;
    if (actions) table.classList.add("has-actions-end");
    var widths = {};
    try { widths = JSON.parse(window.SW.store(key) || "{}") || {}; } catch (e) { widths = {}; }
    function some() { return Object.keys(widths).length > 0; }
    var base = {};                                 // el ancho de cada una sin fijar (por su id): el punto de partida

    // Anchos fijos: los guardados y, de las demás (menos la elástica), el que tienen sin fijar; con fit, que quepa
    function fix() {
      heads = headsOf(table);                    // en el orden de ahora (orden)
      if (!table.classList.contains("is-sized")) {
        base = {};
        heads.forEach(function (th) { base[colId(th)] = th.getBoundingClientRect().width; });
        // Una th[data-keep-width]: lo que ocupa su texto más largo (scrollWidth: también el que se corta con «…»)
        heads.forEach(function (th, i) {
          if (!th.hasAttribute("data-keep-width")) return;
          Array.prototype.forEach.call(table.tBodies[0] ? table.tBodies[0].rows : [], function (row) {
            var cell = row.cells[i];
            // (no las filas de detalle; + 2 px: scrollWidth es entero y un texto de 92,4 px no cabe en 92)
            if (cell && cell.colSpan === 1) base[colId(th)] = Math.max(base[colId(th)], cell.scrollWidth + 2);
          });
        });
      }
      var room = fit ? (table.parentElement.clientWidth || 0) : 0;
      var set = {}, auto = 0, fixed = 0;
      heads.forEach(function (th) {
        var id = colId(th), natural = Math.round(base[id] || 0);
        if (th === fill || !natural) return;     // una columna oculta (Columnas) no cuenta
        // Las acciones y las th[data-keep-width] (una IP: cortada no sirve) se quedan con lo suyo, sin ceder al caber
        var keep = th === actions || th.hasAttribute("data-keep-width");
        if (keep && !widths[id]) { set[id] = natural; fixed += natural; }
        else if (!widths[id]) { set[id] = natural; auto += natural; }
        else { set[id] = widths[id]; fixed += widths[id]; }
      });
      // Que quepa: lo que no se ha tocado, en proporción a lo que pide, sin bajar de AUTO_MIN (las que se quedan en el
      // mínimo dejan el resto a las demás)
      if (fit && room && auto && fixed + auto + fillMin > room) {
        var free = heads.filter(function (th) { var id = colId(th); return th !== fill && th !== actions && !th.hasAttribute("data-keep-width") && set[id] && !widths[id]; })
          .map(colId);
        var budget = room - fixed - fillMin, floored = true;
        while (floored && free.length) {
          floored = false;
          var asked = free.reduce(function (sum, id) { return sum + set[id]; }, 0);
          var factor = Math.max(budget, 0) / asked;
          free = free.filter(function (id) {
            var low = Math.min(AUTO_MIN, set[id]);     // una más estrecha que AUTO_MIN (las casillas) no crece
            if (set[id] * factor >= low) return true;
            set[id] = low;
            budget -= low;
            floored = true;
            return false;
          });
          if (!floored) free.forEach(function (id) { set[id] = Math.floor(set[id] * factor); });
        }
      }
      var total = 0;
      heads.forEach(function (th) {
        var id = colId(th);
        th.style.width = th === fill || !set[id] ? "" : set[id] + "px";
        if (th !== fill && set[id]) total += set[id];
      });
      table.classList.add("is-sized");
      table.style.minWidth = total + fillMin + "px";
      // Ni a su mínimo cabe (una ventana estrecha): su caja se desplaza a lo ancho solo entonces (.table-fit.is-wide);
      // si no, sin caja de desplazamiento, la cabecera de table.is-sticky-head se queda arriba al bajar por la página
      if (fit) table.parentElement.classList.toggle("is-wide", !!room && total + fillMin > room);
    }
    function free() {
      heads.forEach(function (th) { th.style.width = ""; });
      table.classList.remove("is-sized");
      table.style.minWidth = "";
    }
    // Sin filas (solo la de «no hay nada», de lado a lado) no hay nada que medir: el navegador reparte lo que sobra y
    // las que no ceden se lo quedarían todo
    function isEmpty() {
      return !Array.prototype.some.call(table.tBodies, function (body) {
        return Array.prototype.some.call(body.rows, function (row) { return !row.classList.contains("row-empty"); });
      });
    }
    function needsFix() { return !isEmpty() && (fit || some()); }

    heads.forEach(function (th) {
      if (th === fill || th === actions || th === last) return;
      var grip = window.SW.el("span", "col-resize");
      grip.setAttribute("aria-hidden", "true");
      grip.title = t("Drag to change the width; double click: fit to the longest");
      th.appendChild(grip);
    });
    window.SW.columnWidths(table, {
      // Mientras se arrastra el borde, la cabecera no se arrastra entera (orden)
      start: function (th) { th.swWasDraggable = th.draggable; th.draggable = false; if (!table.classList.contains("is-sized")) fix(); },
      set: function (th, w) { widths[colId(th)] = w; fix(); },
      end: function (th) {
        if (th.swWasDraggable) th.draggable = true;
        window.SW.store(key, some() ? JSON.stringify(widths) : null);
      },
    });
    // Una tabla que no se ve (en una pestaña cerrada) mide 0: los anchos, cuando se vea; con fit, también cada vez que
    // cambia el ancho que tiene (la ventana, el panel de al lado)
    // Reajustar cambia el alto de la tabla y, con él, puede aparecer o irse la barra vertical de la página, que cambia el
    // ancho de la caja: se hace en el fotograma siguiente (dentro del aviso, el navegador lo corta con «ResizeObserver
    // loop completed with undelivered notifications») y, si la caja vuelve a ensancharse a lo de hace dos cambios (la barra
    // que entra y sale), no se recalcula: oscilaría
    var seen = 0, before = 0, frame = 0;
    if (window.ResizeObserver && table.parentElement) {
      new ResizeObserver(function () {
        if (frame) return;
        frame = window.requestAnimationFrame(function () {
          frame = 0;
          var now = table.parentElement ? table.parentElement.clientWidth : 0;
          if (!now || now === seen || !needsFix()) return;
          // La barra que entra y sale: se queda con lo calculado para el más estrecho (cabe también en el ancho)
          if (now === before && now > seen && now - seen <= 24) { before = seen; seen = now; return; }
          var first = !seen;
          before = seen;
          seen = now;
          if (first && table.classList.contains("is-sized") && !fit) return;
          free();
          fix();
        });
      }).observe(table.parentElement);
    }
    if (needsFix() && table.getBoundingClientRect().width) { seen = table.parentElement.clientWidth; fix(); }
    // Filas nuevas (recargar, otra página): las columnas sin ancho guardado, otra vez a lo que pidan las de ahora
    table.swRefit = function () {
      if (isEmpty()) free();
      else if (needsFix() && table.getBoundingClientRect().width) { free(); fix(); }
    };
    table.swResetWidths = function () {
      widths = {};
      window.SW.store(key, null);
      free();
      if (fit) fix();
    };
  }

  // ------------------------------------------------------------------ orden
  function headsOf(table) { return Array.prototype.slice.call(table.tHead.rows[0].cells); }
  function colId(th) { return +th.dataset.colId; }

  // Pone las celdas de cada fila (la cabecera también) en el orden ``ids``; ``from`` es el orden en que están ahora
  // (el de la cabecera, salvo filas que llegan en el de la plantilla). Las filas con otro número de celdas (vacías, de
  // una celda con colspan) no se tocan
  function arrange(rows, from, ids) {
    var same = from.every(function (id, i) { return id === ids[i]; });
    Array.prototype.forEach.call(rows, function (row) {
      if (row.cells.length !== from.length) return;
      row.swCols = true;
      if (same) return;
      var cells = Array.prototype.slice.call(row.cells);
      ids.forEach(function (id) { row.appendChild(cells[from.indexOf(id)]); });
    });
  }

  // SW.moveColumn(table, from, to, behind): la columna ``from`` delante (o detrás) de ``to``, en la cabecera y en cada
  // fila; las que ocupan toda la fila (vacía, «más», detalle) no. La comparten las tablas data-reorder (abajo) y el
  // explorador de archivos (files/columns.js, que guarda el orden en la cuenta)
  window.SW.moveColumn = function (table, from, to, behind) {
    var count = table.tHead.rows[0].cells.length;
    Array.prototype.forEach.call(table.rows, function (row) {
      if (row.cells.length !== count || row.closest("table") !== table) return;
      var cell = row.cells[from], ref = row.cells[to];
      row.insertBefore(cell, behind ? ref.nextSibling : ref);
    });
  };

  function wireOrder(table) {
    if (!table.hasAttribute("data-reorder")) return;
    var key = tableKey(table) + ":order";
    var heads = headsOf(table);
    var count = heads.length;
    var identity = heads.map(colId);
    heads.forEach(function (th, i) {
      if (i === count - 1 || isCheckColumn(th) || isActionsColumn(th)) return;
      th.draggable = true;
      th.classList.add("col-movable");
      th.title = t("Drag to move the column");
    });
    var stored = null;
    try { stored = JSON.parse(window.SW.store(key) || "null"); } catch (e) { stored = null; }
    // Solo si es el mismo juego de columnas y las que no se mueven siguen en su sitio (la plantilla pudo cambiar)
    var valid = Array.isArray(stored) && stored.length === count &&
      stored.slice().sort(function (a, b) { return a - b; }).every(function (id, i) { return id === i; }) &&
      heads.every(function (th, i) { return th.draggable || stored[i] === i; });
    if (valid) arrange(table.rows, identity, stored);
    else arrange(table.rows, identity, identity);

    window.SW.reorder(table.tHead, {
      on: function (target, type, fn, o) { target.addEventListener(type, fn, o); },
      items: "th[draggable=true]", axis: "x", type: "application/x-storageweb-column",
      key: function (th) { return th.dataset.colId; },
      place: function (th, at) { window.SW.moveColumn(table, th.cellIndex, at.over.cellIndex, at.after); },
      moved: function () {
        var ids = headsOf(table).map(colId);
        var moved = ids.some(function (id, i) { return id !== i; });
        window.SW.store(key, moved ? JSON.stringify(ids) : null);
        if (table.swApplyHidden) table.swApplyHidden();
        if (table.swRefit) table.swRefit();
      },
    });
    // Arrastrar no ordena: el clic que llega al soltar sobre la misma cabecera se descarta
    table.tHead.addEventListener("dragend", function () {
      table.swJustDragged = true;
      setTimeout(function () { table.swJustDragged = false; }, 0);
    });
    table.tHead.addEventListener("click", function (e) { if (table.swJustDragged) { e.preventDefault(); e.stopPropagation(); } }, true);
    // Filas que llegan después (recargar, otra página): en el orden de la plantilla
    table.swPlaceRows = function (body) {
      var fresh = Array.prototype.filter.call(body.rows, function (r) { return !r.swCols; });
      arrange(fresh, identity, headsOf(table).map(colId));
    };
    table.swResetOrder = function () {
      arrange(table.rows, headsOf(table).map(colId), identity);
      window.SW.store(key, null);
      if (table.swApplyHidden) table.swApplyHidden();
    };
  }

  // ------------------------------------------------------------------ todas
  function wire(table) {
    if (!table.tHead || !table.tHead.rows.length || !table.tBodies.length || table.dataset.tableReady === "1") return;
    if (table.hasAttribute("data-plain")) return;
    table.dataset.tableReady = "1";
    headsOf(table).forEach(function (th, i) { th.dataset.colId = i; });   // su posición en la plantilla
    // La de las acciones (la última, sin título), antes de que Columnas ponga su lista dentro
    var end = headsOf(table)[headsOf(table).length - 1];
    if (isActionsColumn(end) && !isCheckColumn(end)) end.dataset.colActions = "1";
    // Filas de detalle: el botón de la fila abre o cierra la de debajo (también en las filas que lleguen después)
    table.addEventListener("click", function (e) {
      var button = e.target.closest && e.target.closest("[data-detail-toggle]");
      var row = button && button.closest("tr");
      if (!row || row.closest("table") !== table) return;
      if (!detailsOf(row).length) return;
      e.preventDefault();
      setDetails(row, button, detailsOf(row)[0].hidden);
      if (table.swPaintDetails) table.swPaintDetails();
    });
    wireOrder(table);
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
    if (table.swPlaceRows) table.swPlaceRows(body);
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
})();
