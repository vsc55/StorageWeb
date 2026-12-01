// La papelera (templates/trash.html), en sus dos vistas, y lo de dentro de una carpeta borrada (trash_item.html).
// - Por trozos (puede haber millones): cada tabla trae storage.page_size filas y al final «Mostrar más»
//   (.trash-more): al verla al bajar, o al pulsarla, se piden las siguientes (?rows=1) y se ponen en su lugar.
//   Buscar y ordenar los hace el servidor: buscar cambia solo las filas; ordenar, la página sin recargar.
// - Lista: desplegar una carpeta borrada en la misma tabla (sus filas, de trash.rows) y elegir varios para
//   restaurarlos o eliminarlos de una vez (tareas en segundo plano: SW.jobs, jobs.js).
// - Explorador: ocupa el alto de la ventana (la lista con su propio scroll); elegir una fila rellena el detalle (doble
//   clic o Intro en una carpeta, entrar) y «Restaurar en otra carpeta…» abre un selector de destino.
// - Cambiar de vista o de carpeta, ordenar y entrar en una carpeta borrada no recargan la web entera: lo hace
//   softnav.js (data-soft en .trash-page), que vuelve a ejecutar este script; por eso sus escuchas en document y
//   window van con SW.pageOn (se quitan al irse).
// - Lo que se engancha a la página son componentes (SW.component, common.js): el buscador, la barra de elegir varios,
//   el explorador, el diálogo de restaurar en otra carpeta, cada «Mostrar más» y el alto; valen también para lo que
//   llega sin recargar (recargar u ordenar solo las filas, buscar, desplegar).
(function () {
  "use strict";

  var SW = window.SW;
  var t = SW.t;
  var config = JSON.parse((document.getElementById("trash-config") || {}).textContent || "{}");

  function url(name, uid) { return config[name].replace("UIDUIDUID", encodeURIComponent(uid)); }

  // ------------------------------------------------------------------ Por trozos: «Mostrar más»
  // Las filas que llegan (?rows=1) van en lugar de la fila «Mostrar más», con su data-of si es de una carpeta
  // desplegada (al plegarla se van con ella)
  function loadMore(row) {
    if (!row || row.dataset.loading) return;
    row.dataset.loading = "1";
    var link = row.querySelector(".trash-more-btn");
    SW.fetch(link.dataset.rows, { headers: { "Accept": "text/html" } })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
      .then(function (html) {
        var holder = document.createElement("tbody");
        holder.innerHTML = html;
        Array.prototype.slice.call(holder.children).forEach(function (child) {
          if (row.dataset.of) child.dataset.of = row.dataset.of;
          row.before(child);
          SW.wire(child);
        });
        row.remove();
        updateSelection();
      })
      .catch(function () { delete row.dataset.loading; SW.error(t("Network error.")); });
  }

  // Se cargan solas al verlas (al bajar); sin IntersectionObserver, al pulsarlas
  var seen = "IntersectionObserver" in window ? new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      if (!en.isIntersecting) return;
      seen.unobserve(en.target);
      loadMore(en.target);
    });
  }, { rootMargin: "300px" }) : null;

  if (seen) SW.onLeave(function () { seen.disconnect(); });
  // Cada «Mostrar más», venga de donde venga (la página, buscar, desplegar, otro trozo, recargar las filas)
  SW.component("tr.trash-more", function (row, scope) {
    if (!seen) return;
    seen.observe(row);
    scope.later(function () { seen.unobserve(row); });
  });

  SW.pageOn(document, "click", function (e) {
    var link = e.target.closest(".trash-more-btn");
    if (!link || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    loadMore(link.closest("tr"));
  });

  // ------------------------------------------------------------------ Lista: buscar (en el servidor)
  SW.component("#trash-search", function (search, scope) {
    var table = document.getElementById("trash-table");
    if (!table) return;
    var timer = null;
    var asked = 0;            // las respuestas que llegan tarde (de una búsqueda anterior) no pisan la última
    scope.on(search, "input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        var mine = ++asked;
        var url = new URL(window.location.href);
        url.searchParams.delete("offset");
        if (search.value.trim()) url.searchParams.set("q", search.value.trim()); else url.searchParams.delete("q");
        var rows = new URL(url.toString());
        rows.searchParams.set("rows", "1");
        SW.fetch(rows.toString(), { headers: { "Accept": "text/html" } })
          .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
          .then(function (html) {
            if (mine !== asked || !document.body.contains(table)) return;     // otra búsqueda, u otra página
            var body = table.tBodies[0];
            body.innerHTML = html;
            SW.wire(body);
            history.replaceState({ soft: true }, "", url.toString());
            updateSelection();
          })
          .catch(function () { if (mine === asked) SW.error(t("Network error.")); });
      }, 300);
    });
    scope.later(function () { clearTimeout(timer); });
  });

  // ------------------------------------------------------------------ Lista: desplegar carpetas
  function keyOf(row) { return row.dataset.sub ? row.dataset.item + "/" + row.dataset.sub : row.dataset.item; }

  function collapse(key) {
    document.querySelectorAll("tr[data-of]").forEach(function (r) {
      var of = r.dataset.of || "";
      if (of === key || of.indexOf(key + "/") === 0) r.remove();
    });
  }

  SW.pageOn(document, "click", function (e) {
    var button = e.target.closest(".trash-toggle[data-rows]");
    if (!button) return;
    var row = button.closest("tr");
    var key = keyOf(row);
    var open = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", String(!open));
    button.querySelector("use").setAttribute("href", open ? "#i-chevron-right" : "#i-chevron-down");
    if (open) { collapse(key); return; }
    SW.fetch(button.dataset.rows, { headers: { "Accept": "text/html" } })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
      .then(function (html) {
        var holder = document.createElement("tbody");
        holder.innerHTML = html;
        var after = row;
        Array.prototype.slice.call(holder.children).forEach(function (child) {
          child.dataset.of = key;
          after.after(child);
          after = child;
          SW.wire(child);
        });
        updateSelection();
      })
      .catch(function () {
        button.setAttribute("aria-expanded", "false");
        button.querySelector("use").setAttribute("href", "#i-chevron-right");
        SW.error(t("Network error."));
      });
  });

  // ------------------------------------------------------------------ Lista: elegir varios
  var bulk = null;
  var all = null;

  function checked() {
    return Array.prototype.filter.call(document.querySelectorAll(".trash-check"), function (c) {
      return c.checked && !c.closest("tr").hidden;
    });
  }

  function updateSelection() {
    if (!bulk) return;
    var n = checked().length;
    var was = bulk.hidden;
    bulk.hidden = n === 0;
    document.getElementById("trash-bulk-count").textContent = t("%(num)s selected", { num: n });
    if (was !== bulk.hidden) fit();
  }

  SW.pageOn(document, "change", function (e) {
    if (e.target.classList && e.target.classList.contains("trash-check")) updateSelection();
  });

  SW.component("#trash-bulk", function (el, scope) {
    bulk = el;
    all = document.getElementById("trash-all");
    scope.later(function () { if (bulk === el) { bulk = null; all = null; } });
    if (all) {
      scope.on(all, "change", function () {
        document.querySelectorAll(".trash-row:not(.trash-child):not([hidden]) .trash-check").forEach(function (c) {
          c.checked = all.checked;
        });
        updateSelection();
      });
    }
    if (bulk) {
      scope.on(bulk, "click", function (e) {
        var button = e.target.closest("[data-bulk]");
        if (!button) return;
        var items = checked().map(function (c) { return c.value; });
        if (button.dataset.bulk === "clear") {
          document.querySelectorAll(".trash-check").forEach(function (c) { c.checked = false; });
          if (all) all.checked = false;
          updateSelection();
          return;
        }
        if (!items.length || !SW.jobs) return;
        if (button.dataset.bulk === "restore") { SW.jobs.start({ action: "restore", items: items }); return; }
        SW.confirm(t("Delete %(num)s items for good? This cannot be undone.", { num: items.length }),
                   { danger: true, ok: t("Delete for good") })
          .then(function (ok) { if (ok) SW.jobs.start({ action: "purge", items: items }); });
      });
    }
  });

  // Ordenar es en el servidor (tables.js: data-sort-server): aquí sin recargar la página; en la captura, antes de
  // que tables.js la cambie entera. Fuera de la papelera (trash_item.html), como siempre
  SW.pageOn(document, "click", function (e) {
    var button = e.target.closest("#trash-table .sort-btn, #trash-pick .sort-btn");
    if (!button || !document.querySelector(".trash-page")) return;
    var th = button.closest("th");
    if (!th || !th.dataset.sortServer) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    var url = new URL(window.location.href);
    url.searchParams.set("sort", th.dataset.sortServer);
    url.searchParams.set("order", th.getAttribute("aria-sort") === "ascending" ? "desc" : "asc");
    url.searchParams.delete("offset");
    // Solo las filas de la tabla (softnav.js), como el botón de recargar
    var table = th.closest("table");
    if (SW.nav && SW.nav.rows) SW.nav.rows(table, url.toString());
    else if (SW.nav) SW.nav.go(url.toString());
    else window.location.href = url.toString();
  }, true);

  // ------------------------------------------------------------------ El alto de la ventana (las dos vistas)
  // El explorador entero, o la tabla de la lista, llegan justo al final de la ventana y lo de dentro se desplaza (la
  // página no); en pantallas estrechas, como siempre (la página se desplaza)
  var explorer = null;
  function fitted() { return explorer || document.querySelector(".trash-list-scroll"); }
  // Lo que se desplaza: la página o, si el diseño lo hace, el contenedor del contenido
  function scroller(box) {
    for (var el = box.parentElement; el && el !== document.body; el = el.parentElement) {
      var overflow = getComputedStyle(el).overflowY;
      if ((overflow === "auto" || overflow === "scroll") && el.scrollHeight > el.clientHeight) return el;
    }
    return document.scrollingElement || document.documentElement;
  }
  function fit() {
    var box = fitted();
    if (!box) return;
    if (window.matchMedia("(max-width: 960px)").matches) { box.style.height = ""; return; }
    var least = explorer ? 380 : 240;
    box.style.height = "";
    var top = box.getBoundingClientRect().top + window.scrollY;
    var height = Math.max(least, window.innerHeight - top - 16);
    box.style.height = height + "px";
    // Lo que quede debajo (márgenes del contenido, el pie) haría que la página se moviera un poco: se descuenta
    var page = scroller(box);
    var extra = page.scrollHeight - page.clientHeight;
    if (extra > 0) box.style.height = Math.max(least, height - extra) + "px";
  }
  SW.pageOn(window, "resize", fit);

  // ------------------------------------------------------------------ Explorador: el detalle
  var pick = null;
  var detail = null;
  var current = null;

  function open(href) {
    if (SW.nav) SW.nav.go(href); else window.location.href = href;
  }

  function show(row) {
    if (!detail) return;
    pick.querySelectorAll("tr.is-selected").forEach(function (r) { r.classList.remove("is-selected"); });
    row.classList.add("is-selected");
    current = row;
    var d = row.dataset;
    document.getElementById("trash-detail-empty").hidden = true;
    detail.hidden = false;
    document.getElementById("trash-detail-icon").querySelector("use").setAttribute("href", d.dir === "1" ? "#i-folder" : "#i-file");
    document.getElementById("trash-detail-name").textContent = d.name;
    document.getElementById("trash-detail-size").textContent = d.size;
    document.getElementById("trash-detail-where").textContent = d.where;
    document.getElementById("trash-detail-when").textContent = d.when;
    document.getElementById("trash-detail-by").textContent = d.by;
    document.getElementById("trash-detail-expires").textContent = d.expires || "—";
    var restore = document.getElementById("trash-detail-restore");
    restore.action = url("restore", d.uid);
    restore.querySelector('input[name="sub"]').value = d.sub || "";
    var purge = document.getElementById("trash-detail-purge");
    purge.action = url("purge", d.uid);
    purge.querySelector('input[name="sub"]').value = d.sub || "";
    purge.dataset.confirm = t("Delete «%(name)s» for good? This cannot be undone.", { name: d.name });
    // Una carpeta puede ser mucho: como tarea, con su barra (jobs.js)
    if (d.dir === "1") purge.dataset.job = JSON.stringify({ action: "purge", items: [d.sub ? d.uid + "/" + d.sub : d.uid] });
    else delete purge.dataset.job;
    var download = document.getElementById("trash-detail-download");
    if (download) {
      download.href = url("download", d.uid) + (d.sub ? "?p=" + encodeURIComponent(d.sub) : "");
      download.lastChild.textContent = d.dir === "1" ? t("Download as ZIP without restoring") : t("Download without restoring");
    }
    var open = document.getElementById("trash-detail-open");
    open.hidden = !d.open;
    if (d.open) open.href = d.open;
  }

  SW.component("#trash-pick", function (el, scope) {
    explorer = document.querySelector(".trash-explorer");
    pick = el;
    detail = document.getElementById("trash-detail-body");
    current = null;
    scope.later(function () { if (pick === el) { pick = null; explorer = null; detail = null; current = null; } });
    fit();
    if (pick) {
      scope.on(pick, "click", function (e) {
        var row = e.target.closest("tr[data-uid]");
        if (row) show(row);
      });
      scope.on(pick, "dblclick", function (e) {
        var row = e.target.closest("tr[data-open]");
        if (row) open(row.dataset.open);
      });
      scope.on(pick, "keydown", function (e) {
        var row = e.target.closest("tr[data-uid]");
        if (!row || e.key !== "Enter") return;
        if (row.dataset.open && current === row) open(row.dataset.open); else show(row);
      });
    }
  });

  // ------------------------------------------------------------------ Explorador: restaurar en otra carpeta
  var dialog = null;
  var dest = { root: "", path: "", roots: [] };

  function crumbs() {
    var nav = document.getElementById("trash-dest-crumbs");
    nav.textContent = "";
    var parts = dest.path ? dest.path.split("/") : [];
    var top = SW.el("button", "btn btn-small btn-ghost", t("Top"));
    top.type = "button";
    top.addEventListener("click", function () { go(""); });
    nav.appendChild(top);
    parts.forEach(function (part, i) {
      nav.appendChild(SW.el("span", "muted", "/"));
      var b = SW.el("button", "btn btn-small btn-ghost", part);
      b.type = "button";
      b.addEventListener("click", function () { go(parts.slice(0, i + 1).join("/")); });
      nav.appendChild(b);
    });
  }

  function go(path) {
    dest.path = path;
    crumbs();
    var list = document.getElementById("trash-dest-list");
    list.textContent = "";
    var where = config.browse.replace("ROOTNAME", encodeURIComponent(dest.root)) +
      path.split("/").filter(Boolean).map(encodeURIComponent).join("/");
    SW.getJSON(where).then(function (data) {
      var dirs = (data.entries || []).filter(function (e) { return e.type === "dir"; });
      if (!dirs.length) list.appendChild(SW.el("li", "muted small", t("No folders inside.")));
      dirs.forEach(function (e) {
        var li = SW.el("li");
        var b = SW.el("button", "pick-item");
        b.type = "button";
        b.appendChild(SW.icon("folder", "icon-sm folder-icon"));
        b.appendChild(SW.el("span", null, e.name));
        b.addEventListener("click", function () { go(path ? path + "/" + e.name : e.name); });
        li.appendChild(b);
        list.appendChild(li);
      });
    }, function () { list.appendChild(SW.el("li", "text-danger small", t("Network error."))); });
  }

  SW.component("#trash-dest", function (el, scope) {
    dialog = el;
    scope.later(function () { if (dialog === el) dialog = null; });
    var elsewhere = document.getElementById("trash-detail-elsewhere");
    if (elsewhere && dialog) {
      scope.on(elsewhere, "click", function () {
        if (!current) return;
        document.getElementById("trash-dest-title").textContent =
          t("Restore «%(name)s» to…", { name: current.dataset.name });
        var form = document.getElementById("trash-dest-form");
        form.action = url("restore_to", current.dataset.uid);
        form.querySelector('input[name="sub"]').value = current.dataset.sub || "";
        SW.getJSON(config.roots).then(function (data) {
          var select = document.getElementById("trash-dest-root");
          select.textContent = "";
          dest.roots = (data.roots || []).filter(function (r) { return r.permissions.indexOf("upload") >= 0; });
          dest.roots.forEach(function (r) { SW.option(select, r.name, r.label); });
          if (!dest.roots.length) { SW.error(t("You cannot upload to any folder.")); return; }
          dest.root = dest.roots[0].name;
          select.value = dest.root;
          select.onchange = function () { dest.root = select.value; go(""); };
          go("");
          dialog.showModal();
        }, function () { SW.error(t("Network error.")); });
      });
      scope.on(document.getElementById("trash-dest-cancel"), "click", function () { dialog.close(); });
      scope.on(document.getElementById("trash-dest-form"), "submit", function () {
        var form = document.getElementById("trash-dest-form");
        form.querySelector('input[name="dest_root"]').value = dest.root;
        form.querySelector('input[name="dest_path"]').value = dest.path;
      });
    }
  });

  // ------------------------------------------------------------------ Filas nuevas sin recargar
  // Recargar, ordenar o paginar cambian solo el <tbody> (softnav.js): su «Mostrar más» se vigila, lo elegido de las
  // filas que se fueron deja de contar y el detalle del explorador se vacía si su fila ya no está
  SW.pageOn(document, "sw:content", function (e) {
    var body = e.detail;
    if (!body || body.tagName !== "TBODY" || !body.closest("table[data-table^=trash], #trash-table, #trash-pick")) return;
    if (all) all.checked = false;
    updateSelection();
    if (current && !document.contains(current)) {
      current = null;
      if (detail) detail.hidden = true;
      var empty = document.getElementById("trash-detail-empty");
      if (empty) empty.hidden = false;
    }
    fit();
  });

  // ------------------------------------------------------------------ El alto, al cargar y si lo de encima cambia
  // (fuentes, los botones que pone tables.js, la barra de elegir): un componente de la página de la papelera
  SW.component(".trash-page", function (page, scope) {
    fit();
    if ("ResizeObserver" in window) {
      var watch = new ResizeObserver(function () { fit(); });
      Array.prototype.forEach.call(page.querySelectorAll(".trash-head, .trash-bar, #trash-bulk"), function (n) {
        watch.observe(n);
      });
      scope.later(function () { watch.disconnect(); });
    }
  });
})();
