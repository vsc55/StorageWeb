// Sistema → Apariencia → Explorador (web/views/settings/browse.py), maestro y detalle. Cada tabla de columnas (la de
// lo de serie y la de una persona) es la forma de editarlas: cada columna con su casilla (se ve o no), su ancho y ↑ ↓
// para su orden; lo que se guarda son dos campos ocultos («type, size, mtime» y «name:420, mtime:170»,
// data-browse-columns/-widths), así que en lo de serie Restablecer (↺), Descartar y los borradores de admin/forms.js
// van como en cualquier ajuste: cuando cambian por debajo, la tabla se repinta. Elegir en la lista de la izquierda
// cambia lo de la derecha sin recargar (?person=<uid>: la lista y la persona se piden de nuevo; lo de serie, que son
// campos del formulario, solo se oculta, con lo escrito).
(function () {
  "use strict";
  var SW = window.SW;

  function items(text) {
    return String(text || "").split(/[,\s]+/).map(function (s) { return s.trim(); }).filter(Boolean);
  }

  // Una tabla de columnas: dos zonas (tbody[data-zone]): las que se ven, en su orden (Nombre fija la primera), y las
  // que no, en su orden de serie (data-index). Se arrastran dentro de la primera o de una zona a otra; con teclado,
  // ↑ ↓ y −/+ (pasar a la otra zona)
  SW.component("[data-browse-defaults]", function (box, scope) {
    var columns = box.querySelector("input[data-browse-columns]");
    var widths = box.querySelector("input[data-browse-widths]");
    var shownZone = box.querySelector("tbody[data-zone=shown]");
    var hiddenZone = box.querySelector("tbody[data-zone=hidden]");
    if (!columns || !widths || !shownZone || !hiddenZone) return;
    var table = box;                       // las dos listas (dos tablas): todo se busca y se escucha en el editor

    function rows() { return Array.prototype.slice.call(table.querySelectorAll("tr[data-col]")); }
    function shownRows() { return Array.prototype.slice.call(shownZone.querySelectorAll("tr[data-col]")); }
    function hiddenRows() { return Array.prototype.slice.call(hiddenZone.querySelectorAll("tr[data-col]")); }
    function isShown(row) { return row.parentNode === shownZone; }
    function width(row) { return row.querySelector("input[type=number]"); }
    function hint(zone) { return zone.querySelector(".browse-drop-hint"); }

    // A una zona: en la de las que se ven, delante de ``ref`` (null: al final); en la otra, en su sitio de serie
    function put(row, zone, ref) {
      if (zone === shownZone) { shownZone.insertBefore(row, ref || hint(shownZone)); return; }
      var after = hiddenRows().filter(function (r) { return r !== row && +r.dataset.index > +row.dataset.index; })[0];
      hiddenZone.insertBefore(row, after || hint(hiddenZone));
    }

    // Los recuentos de las dos listas y cada fila, si se aparta de lo de serie (data-default-pos: su sitio entre las
    // que se ven, -1 = no se ve; un ancho escrito siempre es propio): su punto ámbar y su ↺
    function arrows() {
      var shown = shownRows();
      var counts = { shown: shown.length, hidden: hiddenRows().length };
      box.querySelectorAll("[data-count]").forEach(function (el) { el.textContent = counts[el.dataset.count]; });
      rows().forEach(function (row) {
        var base = Number(row.dataset.defaultPos);
        var pos = shown.indexOf(row);
        var changed = width(row).value !== "" || (base >= 0) !== (pos >= 0) || (pos >= 0 && pos !== base);
        var dot = row.querySelector(".browse-diff");
        if (dot) {
          dot.classList.toggle("is-on", changed);
          if (changed) dot.title = dot.dataset.diffTitle; else dot.removeAttribute("title");
        }
        var reset = row.querySelector("[data-reset-row]");
        if (reset) { reset.classList.toggle("is-off", !changed); reset.disabled = !changed; }
      });
    }

    // De los campos ocultos a la tabla (al empezar, al recuperar un borrador, Restablecer o Descartar)
    function render() {
      var shown = items(columns.value);
      var sizes = {};
      items(widths.value).forEach(function (pair) {
        var bits = pair.split(":");
        if (bits.length === 2) sizes[bits[0]] = bits[1];
      });
      var list = rows();
      shown.forEach(function (key) {
        var row = list.filter(function (r) { return r.dataset.col === key; })[0];
        if (row) shownZone.insertBefore(row, hint(shownZone));
      });
      list.filter(function (r) { return shown.indexOf(r.dataset.col) < 0; })
        .sort(function (a, b) { return +a.dataset.index - +b.dataset.index; })
        .forEach(function (row) { hiddenZone.insertBefore(row, hint(hiddenZone)); });
      rows().forEach(function (row) { width(row).value = sizes[row.dataset.col] || ""; });
      arrows();
    }

    // De la tabla a los campos ocultos (y la barra de guardar se entera)
    function write() {
      columns.value = shownRows().map(function (r) { return r.dataset.col; }).join(", ");
      widths.value = rows().filter(function (r) { return width(r).value; })
        .map(function (r) { return r.dataset.col + ":" + width(r).value; }).join(", ");
      columns.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function changed() { arrows(); write(); }

    // ↺ de una fila: ancho vacío y, si es una columna, en su zona y su sitio de lo de serie
    function resetRow(row) {
      if (!width(row).disabled) width(row).value = "";
      if (!row.hasAttribute("draggable")) return;
      var base = Number(row.dataset.defaultPos);
      if (base < 0) { put(row, hiddenZone); return; }
      var others = shownRows().filter(function (r) { return r !== row; });
      put(row, shownZone, others[base] || null);
    }

    columns.swRenderTags = render;
    widths.swRenderTags = render;
    scope.on(columns, "swrestore", render);
    scope.on(widths, "swrestore", render);
    // «Descartar» (reset del formulario de ajustes): los campos vuelven a lo de partida al acabar el evento
    if (columns.form) scope.on(columns.form, "reset", function () { setTimeout(render, 0); });
    scope.on(table, "input", function (e) { if (e.target.type === "number") changed(); });
    scope.on(table, "click", function (e) {
      var button = e.target.closest("button");
      if (!button || !table.contains(button)) return;
      var row = button.closest("tr");
      if (button.hasAttribute("data-reset-row")) {
        resetRow(row);
        changed();
        var next = row.querySelector("input:not(:disabled)");
        if (next) next.focus();
        return;
      }
      if (button.hasAttribute("data-toggle-col")) {
        put(row, isShown(row) ? hiddenZone : shownZone, null);
        changed();
        var again = row.querySelector(isShown(row) ? ".browse-hide" : ".browse-show");
        if (again) again.focus();
        return;
      }
    });
    // Con el teclado, el asa: Alt+↑ / Alt+↓ mueve la fila entre las que se ven
    scope.on(table, "keydown", function (e) {
      var grip = e.target.closest && e.target.closest("[data-grip]");
      if (!grip || !e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
      var row = grip.closest("tr");
      var list = shownRows(), at = list.indexOf(row), to = at + (e.key === "ArrowUp" ? -1 : 1);
      if (at < 0 || to < 0 || to >= list.length) return;
      e.preventDefault();
      shownZone.insertBefore(row, to > at ? list[to].nextSibling : list[to]);
      changed();
      grip.focus();
    });

    // Arrastrar: dentro de las que se ven, delante o detrás de la fila sobre la que se suelta; a la otra zona, a su
    // sitio de serie. La raya de dónde caerá, con .is-drop-before / .is-drop-after (o la zona vacía, .is-drop)
    var dragging = null;
    function clearMarks() {
      table.querySelectorAll(".is-drop-before, .is-drop-after, .is-drop").forEach(function (el) {
        el.classList.remove("is-drop-before", "is-drop-after", "is-drop");
      });
    }
    function target(e) {
      var zone = e.target.closest && e.target.closest("tbody[data-zone]");
      if (!zone || !table.contains(zone)) return null;
      var over = e.target.closest("tr[data-col]");
      if (zone === hiddenZone && dragging && dragging.hasAttribute("data-keep")) return null;     // Nombre siempre se ve
      if (over && (over === dragging || over.parentNode !== zone)) over = null;
      var after = over ? e.clientY > over.getBoundingClientRect().top + over.getBoundingClientRect().height / 2 : false;
      return { zone: zone, over: over, after: after };
    }
    scope.on(table, "dragstart", function (e) {
      var row = e.target.closest && e.target.closest("tr[draggable=true]");
      if (!row || e.target.closest("input, button:not([data-grip])")) { if (row) e.preventDefault(); return; }
      dragging = row;
      row.classList.add("is-dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", row.dataset.col);
    });
    scope.on(table, "dragover", function (e) {
      if (!dragging) return;
      var at = target(e);
      clearMarks();
      if (!at) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (at.zone === shownZone && at.over) at.over.classList.add(at.after ? "is-drop-after" : "is-drop-before");
      else at.zone.classList.add("is-drop");
    });
    scope.on(table, "drop", function (e) {
      if (!dragging) return;
      var at = target(e);
      clearMarks();
      if (!at) return;
      e.preventDefault();
      if (at.zone === shownZone) put(dragging, shownZone, at.over ? (at.after ? at.over.nextSibling : at.over) : null);
      else put(dragging, hiddenZone);
      changed();
    });
    scope.on(table, "dragend", function () {
      if (dragging) dragging.classList.remove("is-dragging");
      dragging = null;
      clearMarks();
    });
    scope.later(function () { delete columns.swRenderTags; delete widths.swRenderTags; });
    render();
  });

  // «Así se ve»: la cabecera del explorador con las columnas que se ven, en su orden y con su ancho (el escrito o el de
  // serie), a escala, y el panel de detalles si está abierto; se repinta con cada cambio de su parte de la página
  SW.component("[data-browse-preview]", function (box, scope) {
    var pane = box.closest(".browse-pane-part") || box.parentNode;
    var PANEL = 260;
    function widthOf(row) {
      var input = row.querySelector("input[type=number]");
      return Number(input && (input.value || input.placeholder)) || 100;
    }
    function el(tag, cls, text) {
      var node = document.createElement(tag);
      if (cls) node.className = cls;
      if (text) node.textContent = text;
      return node;
    }
    function render() {
      var editor = pane.querySelector("[data-browse-defaults]");
      if (!editor) return;
      var cols = Array.prototype.map.call(editor.querySelectorAll("tbody[data-zone=shown] tr[data-col]"), function (row) {
        return { label: row.dataset.label, width: widthOf(row), name: row.hasAttribute("data-keep") };
      });
      var panel = pane.querySelector("input[name=browse_details], input[data-panel-default]");
      var open = panel ? panel.checked : true;
      var room = box.clientWidth || 700;
      var used = cols.reduce(function (sum, c) { return sum + c.width; }, 0) + (open ? PANEL : 0) + 40;
      var scale = Math.min(1, room / used);
      box.textContent = "";
      var main = el("div", "bp-main");
      var head = el("div", "bp-head");
      cols.forEach(function (c, i) {
        var cell = el("span", "bp-cell" + (c.name ? " is-name" : ""), c.name ? c.label + " ↑" : c.label);
        cell.style.width = Math.round(c.width * scale) + "px";
        head.appendChild(cell);
      });
      head.appendChild(el("span", "bp-gap"));
      main.appendChild(head);
      (box.dataset.rows || "").split("|").forEach(function (name) {
        var line = el("div", "bp-row");
        var cell = el("span", "bp-cell", name);
        cell.style.width = Math.round((cols[0] ? cols[0].width : 360) * scale) + "px";
        line.appendChild(cell);
        main.appendChild(line);
      });
      box.appendChild(main);
      if (open) {
        var side = el("div", "bp-side");
        side.style.width = Math.round(PANEL * scale) + "px";
        side.appendChild(el("span", "bp-thumb"));
        side.appendChild(el("span", "bp-side-title", box.dataset.panel || ""));
        side.appendChild(el("span", "bp-line"));
        side.appendChild(el("span", "bp-line is-short"));
        box.appendChild(side);
      }
    }
    var soon = function () { setTimeout(render, 0); };
    scope.on(pane, "input", render);
    scope.on(pane, "change", soon);
    scope.on(pane, "click", soon);                 // ↑ ↓ −/+ ↺ (cambian el orden sin un «change» en la tabla)
    scope.on(pane, "drop", soon);
    var form = box.closest("form");
    if (form) scope.on(form, "reset", soon);
    scope.on(window, "resize", soon);
    soon();
  });

  // El panel de detalles de una persona: su punto ámbar y su ↺ (a lo de serie, data-panel-default)
  function panelState(input) {
    var changed = input.checked !== (input.dataset.panelDefault === "1");
    var label = input.closest("label");
    var dot = label && label.querySelector(".browse-diff");
    if (dot) {
      dot.classList.toggle("is-on", changed);
      if (changed) dot.title = dot.dataset.diffTitle; else dot.removeAttribute("title");
    }
    var reset = label && label.querySelector("[data-reset-panel]");
    if (reset) { reset.classList.toggle("is-off", !changed); reset.disabled = !changed; }
  }

  // La lista de la izquierda: elegir es ir a esa dirección (?person=<uid>) sin recargar, y la barra de guardar parte
  // de lo que hay; lo escrito en lo de serie sigue en su borrador. Lo de la persona de ahora sin guardar se perdería
  // (sus campos llevan su uid): antes, se pregunta
  SW.component("[data-browse-master]", function (box, scope) {
    var detail = box.querySelector("#browse-detail");
    var fields = detail ? Array.prototype.slice.call(detail.querySelectorAll("input[name^='p_']")) : [];
    var now = function (el) { return el.type === "checkbox" ? String(el.checked) : el.value; };
    var start = new Map(fields.map(function (el) { return [el, now(el)]; }));
    var pending = function () { return fields.some(function (el) { return now(el) !== start.get(el); }); };
    scope.on(box, "change", function (e) {
      if (e.target.matches && e.target.matches("input[data-panel-default]")) panelState(e.target);
    });
    var form = box.closest("form");
    if (form) scope.on(form, "reset", function () {
      setTimeout(function () { box.querySelectorAll("input[data-panel-default]").forEach(panelState); }, 0);
    });
    scope.on(box, "click", function (e) {
      var undo = e.target.closest("[data-reset-panel]");
      if (undo) {
        e.preventDefault();
        var input = undo.closest("label").querySelector("input[data-panel-default]");
        input.checked = input.dataset.panelDefault === "1";
        panelState(input);
        input.dispatchEvent(new Event("change", { bubbles: true }));
        input.focus();
        return;
      }
      // «Recargar»: lo que tiene ahora (la persona pudo cambiarlo mientras); es ir a la misma dirección
      var reload = e.target.closest("[data-browse-reload]");
      var link = reload ? null : e.target.closest("a[data-browse-pick]");
      if (!reload && (!link || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey)) return;
      if (!SW.nav) return;
      e.preventDefault();
      if (link && link.getAttribute("aria-current")) return;
      var go = function () { if (reload) SW.nav.reload(); else SW.nav.go(link.href); };
      if (!pending()) { go(); return; }
      var who = detail.querySelector(".browse-pane-head h3");
      SW.confirm(SW.t("Discard the unsaved changes of %(name)s?", { name: who ? who.textContent.trim() : "" }),
                 { ok: SW.t("Discard"), danger: true }).then(function (ok) {
        if (!ok) return;
        fields.forEach(function (el) {           // como estaban: el borrador de la página no se las lleva
          if (el.type === "checkbox") el.checked = start.get(el) === "true"; else el.value = start.get(el);
          el.dispatchEvent(new Event("change", { bubbles: true }));
        });
        go();
      });
    });
  });
})();
