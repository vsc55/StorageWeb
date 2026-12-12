// Las columnas del explorador de archivos y su panel de detalles (files/browse.html), como las quiere cada persona, igual
// que en el Explorador de Windows: cuáles se ven (el menú «Columnas», también con el clic derecho en una cabecera),
// en qué orden (arrastrar una cabecera a otro sitio de la tabla), su ancho (arrastrar su borde) y el panel de la
// derecha plegado o no. Se guarda en su cuenta
// (POST files.layout_save, JSON: core/files.clean_layout). Cambiar qué columnas se ven vuelve a pedir la página sin
// recargar la web (SW.nav.reload: el servidor pinta sus celdas); moverlas, el ancho y el panel cambian aquí mismo.
(function () {
  "use strict";
  var SW = window.SW;
  var MIN = 50, MAX = 1200;

  SW.component(".explorer", function (explorer, scope) {
    var table = explorer.querySelector("#file-table");
    var menu = document.getElementById("browse-columns");
    var list = menu && menu.querySelector(".browse-columns-list");
    var toggle = document.querySelector("[data-details-toggle]");
    if (!table || !list) return;
    var timer = null;

    // ---------------------------------------------------------------- guardar
    function layout() {
      var items = Array.prototype.slice.call(list.querySelectorAll("li[data-col]"));
      // Solo los anchos que la persona cambió (distintos del de serie de este servidor, data-default): los demás
      // siguen a lo que diga Sistema → Archivos
      var widths = {};
      function keep(key, el) {
        if (el && +el.dataset.width && +el.dataset.width !== +el.dataset.default) widths[key] = +el.dataset.width;
      }
      items.forEach(function (li) { keep(li.dataset.col, li); });
      return {
        order: items.map(function (li) { return li.dataset.col; }),
        shown: items.filter(function (li) { return li.querySelector("input").checked; })
          .map(function (li) { return li.dataset.col; }),
        widths: widths,
        details: !explorer.classList.contains("details-off"),
      };
    }

    // Uno detrás de otro (cada uno con la revisión que dejó el anterior). Con la revisión de lo que tiene la página
    // (data-layout-rev): si ya no es la de ahora (lo cambió la administración, lo de serie u otra pestaña), el servidor
    // no lo guarda (409) y la página se pone al día, en vez de pisar lo de otro con lo que había aquí
    var queue = Promise.resolve();
    function save(body, reload) {
      clearTimeout(timer);
      queue = queue.then(function () {
        var data = body || layout();
        if (!data.reset) data.rev = table.dataset.layoutRev;
        return SW.fetch(list.dataset.url, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
        }).then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (json) {
            if (res.status === 409) {
              SW.notify(json.error, "info");
              if (SW.nav) SW.nav.reload();
              return;
            }
            if (!res.ok) throw new Error(json.error || String(res.status));
            if (json.rev) table.dataset.layoutRev = json.rev;
            if (SW.live && SW.live.settle) SW.live.settle();        // lo de ahora es lo que acaba de guardar
            if (reload && SW.nav) SW.nav.reload();
          });
        });
      }).catch(function () { SW.error(SW.t("Could not save the columns: try again.")); });
      return queue;
    }

    // Lo que cambia poco a poco (el ancho al arrastrar): una vez, al parar
    function saveSoon() {
      clearTimeout(timer);
      timer = setTimeout(function () { save(null, false); }, 500);
    }
    scope.later(function () { clearTimeout(timer); });

    // ---------------------------------------------------------------- anchos
    // Cada columna con su ancho; lo que sobra se lo queda la columna de sacrificio del final (.col-filler, sin ancho):
    // estrechar una no mueve las demás y ensanchar una toma primero de ella. Solo si no caben todas, la tabla se
    // desplaza (su ancho mínimo, la suma de las columnas)
    function sizeTable() {
      var total = 0;
      Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th) {
        if (th.classList.contains("col-filler")) return;
        var w = +th.dataset.width;
        if (w) th.style.width = w + "px";
        total += w || th.offsetWidth || 0;
      });
      table.classList.add("is-sized");
      table.style.minWidth = total + "px";
    }
    sizeTable();

    // Arrastrar el borde (.col-resize) o doble clic en él (el ancho justo para lo más largo): SW.columnWidths, común
    // con las tablas data-resize (tables.js); aquí cada ancho va a su cabecera, a la lista del menú y a la cuenta
    function setWidth(th, w) {
      th.dataset.width = w;
      var li = list.querySelector('li[data-col="' + th.dataset.col + '"]');
      if (li) li.dataset.width = w;
      sizeTable();
    }
    SW.columnWidths(table, {
      on: scope.on, min: MIN, max: MAX,
      start: function (th) { th.draggable = false; },
      set: setWidth,
      end: function (th) { th.draggable = true; saveSoon(); },
    });

    // ---------------------------------------------------------------- orden: arrastrar una cabecera
    var TYPE = "application/x-storageweb-column";
    var moving = null;

    function clearMarks() {
      Array.prototype.forEach.call(document.querySelectorAll(".col-drop-before, .col-drop-after"), function (n) {
        n.classList.remove("col-drop-before", "col-drop-after");
      });
    }

    function after(el, e) {
      var r = el.getBoundingClientRect();
      return el.tagName === "LI" ? e.clientY > r.top + r.height / 2 : e.clientX > r.left + r.width / 2;
    }

    // Pone ``key`` delante (o detrás) de ``target`` en la lista del menú (la que lleva el orden de todas)
    function place(key, target, behind) {
      var li = list.querySelector('li[data-col="' + key + '"]');
      var other = list.querySelector('li[data-col="' + target + '"]');
      if (!li || !other || li === other) return false;
      list.insertBefore(li, behind ? other.nextSibling : other);
      return true;
    }

    // Mueve la columna ``from`` delante (o detrás) de ``to`` en la cabecera y en cada fila, sin volver a pedir nada
    // (las filas que lleguen luego ya vienen en el orden guardado); las que ocupan toda la fila (vacía, «más»), no
    function moveCells(from, to, behind) {
      var count = table.tHead.rows[0].cells.length;
      Array.prototype.forEach.call(table.rows, function (row) {
        if (row.cells.length !== count) return;
        var cell = row.cells[from], ref = row.cells[to];
        row.insertBefore(cell, behind ? ref.nextSibling : ref);
      });
    }

    scope.on(table.tHead, "dragstart", function (e) {
      var th = e.target.closest && e.target.closest("th[data-col][draggable=true]");
      if (!th) return;
      moving = th.dataset.col;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData(TYPE, moving);
    });
    scope.on(table.tHead, "dragover", function (e) {
      var th = moving && e.target.closest("th[data-col][draggable=true]");
      clearMarks();
      if (!th || th.dataset.col === moving) return;
      e.preventDefault();
      th.classList.add(after(th, e) ? "col-drop-after" : "col-drop-before");
    });
    scope.on(table.tHead, "drop", function (e) {
      var th = moving && e.target.closest("th[data-col][draggable=true]");
      clearMarks();
      if (!th) return;
      e.preventDefault();
      var from = table.tHead.querySelector('th[data-col="' + moving + '"]');
      var behind = after(th, e);
      if (from && place(moving, th.dataset.col, behind)) {
        moveCells(from.cellIndex, th.cellIndex, behind);
        save(null, false);
      }
      moving = null;
    });
    scope.on(table.tHead, "dragend", function () { moving = null; clearMarks(); });

    // ---------------------------------------------------------------- el menú «Columnas»
    scope.on(list, "change", function (e) {
      if (e.target.matches("input[type=checkbox]")) save(null, true);
    });
    // Como en el Explorador de Windows: el clic derecho en una cabecera abre la lista de columnas
    scope.on(table.tHead, "contextmenu", function (e) {
      if (!e.target.closest("th[data-col]")) return;
      e.preventDefault();
      menu.open = true;
      var first = list.querySelector("input");
      if (first) first.focus();
    });
    // «Restablecer los anchos»: los de serie, sin tocar cuáles se ven ni su orden
    var widths = menu.querySelector("[data-layout-widths]");
    if (widths) scope.on(widths, "click", function () {
      var now = layout();
      now.widths = {};
      save(now, true);
    });
    var reset = menu.querySelector("[data-layout-reset]");
    if (reset) scope.on(reset, "click", function () { save({ reset: true }, true); });

    // ---------------------------------------------------------------- el panel de detalles
    if (toggle) {
      scope.on(toggle, "click", function () {
        var open = !explorer.classList.toggle("details-off");
        toggle.setAttribute("aria-pressed", open ? "true" : "false");
        save(null, false);
      });
    }
  });
})();
