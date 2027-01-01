// Explorador de archivos (files/browse.html): el núcleo. Renombrar, quitar favoritos, selección, panel de detalle,
// borrar, descargar y la barra de acciones. Lo demás va en js/files/, cargado detrás de este en el mismo orden:
//   files/transfer.js  mover y copiar (selector de destino y arrastrar filas a una carpeta)
//   files/listing.js   carpetas que no caben en la página (cargar más, filtro en el servidor) y el filtro
//   files/upload.js    subida por partes (no depende de la tabla)
// Comparten lo de aquí a través de SW.files (solo si hay tabla): las filas, la selección y dos registros,
// onRow (lo que se engancha a cada fila, también a las que llegan después) y actions (botones de la barra).
// Todo son componentes (SW.component, common.js): la tabla (sus escuchas, delegadas en ella), cada fila (los ganchos
// de onRow, también en las que llegan después) y los formularios de renombrar y de quitar un favorito.
(function () {
  "use strict";

  var t = window.SW.t;

  // ------------------------------------------------------------------ acciones de la tabla

  function wireRename(f) {
    if (f.swRename) return;
    f.swRename = true;
    f.addEventListener("submit", function (e) {
      if (f.dataset.renamed === "1") { delete f.dataset.renamed; return; }
      e.preventDefault();
      window.SW.prompt(t("Rename «%(name)s»", { name: f.dataset.name }), f.dataset.name, { ok: t("Rename") }).then(function (name) {
        name = (name || "").trim();
        if (!name || name === f.dataset.name) return;
        f.querySelector('input[name="name"]').value = name;
        f.dataset.renamed = "1";
        if (window.SW.nav) window.SW.nav.submit(f); else f.submit();
      });
    });
  }
  window.SW.component("form.js-rename", wireRename);

  // ------------------------------------------------------------------ favoritos: la X de la lista
  // Quita el favorito sin recargar; si es la carpeta en la que estás, el formulario sigue (y la estrella se apaga)
  window.SW.component("form.fav-remove", function (f) {
    f.addEventListener("submit", function (e) {
      if (f.hasAttribute("data-here")) return;
      e.preventDefault();
      // getAttribute: el formulario tiene un campo «action», que tapa la propiedad f.action
      window.SW.fetch(f.getAttribute("action"), { method: "POST", body: new FormData(f) })
        .then(function (r) {
          if (!r.ok) throw new Error(r.status);
          var li = f.closest("li");
          var list = li.parentNode;
          li.remove();
          // El formulario lleva «root_key» (la clave guardada); la tabla y data-address dicen su dirección
          favoriteChanged(f.dataset.address || f.elements.address.value, f.elements.path.value, false);
          if (!list.children.length) {   // sin favoritos: fuera la sección
            var title = list.previousElementSibling;
            if (title && title.classList.contains("panel-title")) title.remove();
            list.remove();
          }
        })
        .catch(function () { window.SW.error(t("Network error.")); });
    });
  });

  // Un favorito marcado o quitado sin recargar: su fila (data-fav, la estrella de la columna Favorito), el panel de
  // detalle si es la elegida y la versión que vigila live.js (el cambio es nuestro: no avisar de él)
  function favoriteChanged(address, path, on) {
    var table = document.getElementById("file-table");
    if (table && table.dataset.address === address) {
      table.querySelectorAll("tr.file-row").forEach(function (row) {
        if (row.dataset.path !== path) return;
        row.dataset.fav = on ? "1" : "0";
        var mark = row.querySelector("[data-fav-mark]");
        if (mark) mark.hidden = !on;
      });
    }
    var fav = document.getElementById("details-fav");
    if (fav && fav.dataset.path === path) {
      fav.classList.toggle("is-on", on);
      fav.setAttribute("aria-pressed", on ? "true" : "false");
      fav.querySelector("span").textContent = on ? t("Remove from favorites") : t("Add to favorites");
    }
    if (window.SW.live && window.SW.live.settle) window.SW.live.settle();
  }

  // ------------------------------------------------------------------ explorador: selección y detalle

  // Los ganchos de cada fila (onRow): una vez por fila, también en las que llegan después (el componente de abajo)
  var rowHooks = [];
  function wireRow(row) {
    if (row.swRow) return;
    row.swRow = true;
    rowHooks.forEach(function (fn) { fn(row); });
  }

  window.SW.component("#file-table", function (table, scope) {

  // Las filas de la página. Es SIEMPRE el mismo array (cargar más y el filtro lo cambian en el sitio): los
  // módulos de js/files/ lo leen a través de SW.files.rows
  var rows = Array.prototype.slice.call(table.querySelectorAll("tr.file-row"));
  var selectAll = document.getElementById("select-all");
  var bar = document.getElementById("selection-bar");
  var barCount = document.getElementById("selection-count");
  var details = {
    empty: document.getElementById("details-empty"),
    multi: document.getElementById("details-multi"),
    multiCount: document.getElementById("details-multi-count"),
    body: document.getElementById("details-body"),
    icon: document.getElementById("details-icon"),
    name: document.getElementById("details-name"),
    kind: document.getElementById("details-kind"),
    size: document.getElementById("details-size"),
    mtime: document.getElementById("details-mtime"),
    open: document.getElementById("details-open"),
    download: document.getElementById("details-download"),
    fav: document.getElementById("details-fav"),
    blocked: document.getElementById("details-blocked"),
    inUse: document.getElementById("details-in-use"),
    thumb: document.getElementById("details-thumb"),
    byLabel: document.getElementById("details-by-label"),
    by: document.getElementById("details-by")
  };
  var actions = {};

  function checkbox(row) { return row.querySelector("input.row-check"); }
  function selected() { return rows.filter(function (r) { return checkbox(r).checked; }); }
  function isDir(row) { return row.dataset.dir === "1"; }
  function isBlocked(row) { return row.dataset.blocked === "1"; }     // en cuarentena (Integridad)

  // Envía un formulario de fila como si lo hubiera enviado el usuario (con su confirmación/prompt)
  // Enviar el formulario de una fila (si lo tiene), como si se hubiera pulsado su botón
  function submitRow(form) { if (form) SW.submit(form); }

  function countText(n) {
    return n === 1 ? t("1 selected") : t("%(count)s selected", { count: n });
  }

  function update() {
    var sel = selected();
    var n = sel.length;
    rows.forEach(function (r) { r.classList.toggle("is-selected", checkbox(r).checked); });
    if (bar) {
      bar.hidden = n === 0;
      barCount.textContent = countText(n);
      var quarantined = sel.some(isBlocked);
      bar.querySelectorAll("[data-action]").forEach(function (b) {
        var a = b.dataset.action;
        if (quarantined) { b.disabled = true; return; }          // en cuarentena (Integridad): nada que hacer
        if (a === "download") b.disabled = n === 0 || sel.some(function (r) { return !r.dataset.zipUrl; });
        if (a === "move" || a === "copy") b.disabled = n === 0;
        if (a === "rename" || a === "link") b.disabled = n !== 1;
        if (a === "delete") b.disabled = n === 0;
      });
    }
    var visible = rows.filter(function (r) { return !r.hidden; });
    if (selectAll) {
      selectAll.checked = n > 0 && n === visible.length;
      selectAll.indeterminate = n > 0 && n < visible.length;
    }
    details.empty.hidden = n !== 0;
    details.multi.hidden = n < 2;
    details.body.hidden = n !== 1;
    if (n >= 2) details.multiCount.textContent = countText(n);
    if (n === 1) {
      var r = sel[0];
      details.name.textContent = r.dataset.name;
      details.kind.textContent = r.dataset.kindLabel;
      details.size.textContent = r.dataset.sizeText;
      details.mtime.textContent = r.dataset.mtimeText;
      if (details.by) {                                   // «Subido por Ana García» (la fecha, al pasar por encima)
        details.byLabel.hidden = details.by.hidden = !r.dataset.by;
        details.byLabel.textContent = r.dataset.byLabel || "";
        details.by.textContent = r.dataset.by || "";
        details.by.title = r.dataset.byWhen || "";
      }
      details.icon.querySelector("use").setAttribute("href", isDir(r) ? "#i-folder" : "#i-file");
      details.icon.setAttribute("class", "icon icon-xl " + (isDir(r) ? "folder-icon" : "file-icon"));
      showThumb(r.dataset.thumb || "");
      var blockedRow = isBlocked(r);                         // en cuarentena: el aviso en grande y nada más
      if (details.blocked) details.blocked.hidden = !blockedRow;
      details.body.classList.toggle("is-quarantined", blockedRow);
      // Quien puede analizarlo (un administrador con el permiso de cuarentena): Descargar y las copias, nada más
      details.body.classList.toggle("can-analyze", blockedRow && r.dataset.analyze === "1");
      if (details.inUse) {                                   // en uso desde la unidad de red: quién, y soltarlo
        var releaseForm = details.inUse.querySelector("form");
        details.inUse.hidden = !r.dataset.inUse;
        details.inUse.querySelector("span").textContent = r.dataset.inUse || "";
        releaseForm.hidden = !r.dataset.releaseUrl;
        releaseForm.action = r.dataset.releaseUrl || "";
      }
      details.open.hidden = blockedRow || (!isDir(r) && !r.dataset.viewUrl);     // carpetas y archivos que se ven en el visor
      details.open.setAttribute("href", isDir(r) ? r.dataset.href : (r.dataset.viewUrl || "#"));
      if (details.download) {
        var link = isDir(r) ? r.dataset.zipUrl : r.dataset.downloadUrl;  // una carpeta se descarga como ZIP
        details.download.hidden = !link;
        details.download.setAttribute("href", link || "#");
      }
      if (details.fav) {
        var on = r.dataset.fav === "1";
        details.fav.dataset.path = r.dataset.path;
        details.fav.classList.toggle("is-on", on);
        details.fav.setAttribute("aria-pressed", on ? "true" : "false");
        details.fav.querySelector("span").textContent = on ? t("Remove from favorites") : t("Add to favorites");
      }
    }
    // Lo elegido cambió: lo que el panel añade por su cuenta (files/file-about.js: copias, historia y huella) lo sigue
    details.body.dispatchEvent(new CustomEvent("sw:details", { bubbles: true, detail: { row: n === 1 ? sel[0] : null } }));
  }

  // La miniatura en el panel de detalle (imágenes con data-thumb): en lugar del icono, si llega a cargar
  function showThumb(url) {
    if (!details.thumb) return;
    details.thumb.hidden = true;
    details.icon.hidden = false;
    if (!url) { details.thumb.removeAttribute("src"); return; }
    details.thumb.onload = function () { details.thumb.hidden = false; details.icon.hidden = true; };
    details.thumb.onerror = function () { details.thumb.hidden = true; details.icon.hidden = false; };
    details.thumb.src = url;
  }

  // Favoritos desde el panel de detalle: se marca o se quita sin recargar (lo elegido sigue elegido); la lista de
  // favoritos de la izquierda se renueva sola (#fav-block)
  if (details.fav) {
    scope.on(details.fav, "click", function () {
      var address = details.fav.dataset.address, path = details.fav.dataset.path || "";
      var body = new URLSearchParams({ address: address, path: path });
      window.SW.fetch(details.fav.dataset.favUrl, { method: "POST", body: body }).then(function (res) {
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      }).then(function (data) {
        favoriteChanged(address, path, !!data.favorite);
        return window.SW.swapParts("#fav-block");
      }).catch(function () { window.SW.error(t("Network error.")); });
    });
  }

  // Soltado: la fila se pone al día ya, sin esperar a la próxima pregunta (live.js)
  if (details.inUse) {
    scope.on(details.inUse, "sw:quiet-done", function () {
      details.inUse.hidden = true;
      if (window.SW.live) window.SW.live.ask();
    });
  }

  function selectOnly(row) {
    rows.forEach(function (r) { checkbox(r).checked = r === row; });
    update();
  }

  // Eventos de las filas, delegados en la tabla: valen para las de la página y las que llegan después (cargar más,
  // filtro en el servidor)
  scope.on(table, "change", function (e) {
    if (e.target.matches && e.target.matches("tr.file-row input.row-check")) update();
  });
  scope.on(table, "click", function (e) {
    var row = e.target.closest("tr.file-row");
    if (!row || e.target.closest("a, button, input, label, form")) return;
    selectOnly(row);
  });
  scope.on(table, "dblclick", function (e) {
    var row = e.target.closest("tr.file-row");
    if (!row || e.target.closest("a, button, input, label, form") || !row.dataset.href) return;
    if (window.SW.nav && window.SW.nav.softFor(row.dataset.href, row)) window.SW.nav.go(row.dataset.href);
    else window.location.href = row.dataset.href;
  });

  // «Ir» de Recientes (?focus=<nombre>, fila .is-focus): el archivo, elegido (con su detalle) y a la vista
  var focused = rows.filter(function (r) { return r.classList.contains("is-focus"); })[0];
  if (focused) {
    selectOnly(focused);
    focused.scrollIntoView({ block: "center" });
  }

  if (selectAll) {
    scope.on(selectAll, "change", function () {
      rows.forEach(function (r) { if (!r.hidden) checkbox(r).checked = selectAll.checked; });
      update();
    });
  }

  function deleteMany(sel) {
    // Con papelera (data-trash en la tabla) se puede deshacer; «slow»: el almacenamiento copia cada archivo (S3, Azure)
    var toTrash = table ? table.dataset.trash : "";
    var text = toTrash ? t("Move %(num)s items to the trash?", { num: sel.length })
      + (toTrash === "slow" ? " " + t("It may take a while: this storage copies each file to move it.") : "")
      : t("Delete %(num)s items? This cannot be undone.", { num: sel.length });
    // Con papelera y si se puede saltar (data-can-skip-trash): también «Eliminar para siempre»
    var forever = toTrash && table.dataset.canSkipTrash;
    window.SW.confirm(text, { danger: true, icon: "delete", ok: toTrash ? t("Move to the trash") : undefined,
      extra: forever ? { label: t("Delete for good"), value: "forever" } : undefined })
      .then(function (ok) {
        if (!ok) return;
        // En el servidor y con su barra (jobs.js): sigue aunque se cambie de página; sin él, como siempre
        if (window.SW.jobs && table) {
          window.SW.jobs.start({ action: "delete", address: table.dataset.address, forever: ok === "forever",
            items: sel.map(function (r) { return r.dataset.path; }) });
        } else deleteNow(sel);
      });
  }

  function deleteNow(sel) {
    var forms = sel.map(function (r) { return r.querySelector("form.js-delete"); }).filter(Boolean);
    var chain = Promise.resolve();
    forms.forEach(function (f) {
      chain = chain.then(function () {
        return window.SW.fetch(f.action, { method: "POST", body: new FormData(f), headers: { "Accept": "*/*" } });
      });
    });
    function again() { if (window.SW.nav) window.SW.nav.reload(); else window.location.reload(); }
    chain.then(again, function () { window.SW.error(t("Network error.")).then(again); });
  }

  // ------------------------------------------------------------------ descargar (uno, o varios como ZIP)

  function downloadMany(sel) {
    if (sel.length === 1 && !isDir(sel[0]) && sel[0].dataset.downloadUrl) { window.location.href = sel[0].dataset.downloadUrl; return; }
    if (sel.length === 1 && sel[0].dataset.zipUrl) { window.location.href = sel[0].dataset.zipUrl; return; }
    var f = document.getElementById("zip-form");
    if (!f) return;
    window.SW.setHidden(f, "items", sel.map(function (r) { return r.dataset.path; }));
    f.submit();  // la respuesta es un adjunto: la página se queda donde está
  }

  // ------------------------------------------------------------------ la barra de acciones

  actions.download = downloadMany;
  actions.rename = function (sel) { if (sel.length === 1) submitRow(sel[0].querySelector("form.js-rename")); };
  actions["delete"] = function (sel) {
    if (sel.length === 1) submitRow(sel[0].querySelector("form.js-delete"));
    else deleteMany(sel);
  };

  function runAction(action) {
    var sel = selected();
    if (action === "clear") { rows.forEach(function (r) { checkbox(r).checked = false; }); update(); return; }
    if (sel.some(isBlocked)) { window.SW.notify(t("Blocked by Integrity: an administrator has to release it first."), "error"); return; }
    if (sel.length && actions[action]) actions[action](sel);
  }

  scope.on(document, "click", function (e) {
    var b = e.target.closest && e.target.closest("#selection-bar [data-action], #details [data-action]");
    if (b) runAction(b.dataset.action);
  });

  scope.on(document, "keydown", function (e) {
    if (e.key === "Escape" && selected().length && !e.target.closest("input, textarea, select")) runAction("clear");
  });

  // ------------------------------------------------------------------ lo que usan los módulos de js/files/

  var api = {
    table: table,
    here: { address: table.dataset.address, path: table.dataset.path || "" },
    rows: rows,
    checkbox: checkbox,
    selected: selected,
    isDir: isDir,
    selectOnly: selectOnly,
    update: update,
    wireRow: wireRow,
    wireRename: wireRename,
    actions: actions,
    // Engancha ``fn`` a cada fila: a las que ya hay y a las que lleguen después (wireRow)
    onRow: function (fn) { rowHooks.push(fn); rows.forEach(function (row) { if (row.swRow) fn(row); }); }
  };
  window.SW.files = api;
  scope.later(function () { if (window.SW.files === api) window.SW.files = null; });

  update();
  });

  // Cada fila: sus ganchos (onRow), también las que llegan después
  window.SW.component("#file-table tr.file-row", wireRow);
})();
