// Explorador: mover y copiar. El selector de carpeta de destino (botones Mover/Copiar de la barra) y arrastrar
// filas a una carpeta de la tabla o del árbol (Ctrl o Alt: copiar). Los dos acaban en el mismo formulario
// (#transfer-form → files.transfer). Necesita el núcleo (app.js, SW.files). El selector (#pick-dest) y la tabla
// (arrastrar, delegado en ella y en document) son componentes.
(function () {
  "use strict";

  var files = window.SW && window.SW.files;
  if (!files) return;
  var t = window.SW.t;
  var here = files.here;

  function submitTransfer(action, items, destRoot, destPath) {
    // En el servidor y con su barra (jobs.js): sigue aunque se cambie de página; sin él, el formulario de siempre
    if (window.SW.jobs) {
      window.SW.jobs.start({ action: action, root: here.root, items: items, dest_root: destRoot, dest_path: destPath });
      return;
    }
    var f = document.getElementById("transfer-form");
    if (!f) return;
    f.querySelector('input[name="action"]').value = action;
    f.querySelector('input[name="dest_root"]').value = destRoot;
    f.querySelector('input[name="dest_path"]').value = destPath;
    window.SW.setHidden(f, "items", items);
    f.submit();
  }

  // ------------------------------------------------------------------ el selector de destino

  var picker = null;
  var pick = { action: "move", items: [], root: here.root, path: here.path, roots: null };

  function encodePath(p) { return p.split("/").filter(Boolean).map(encodeURIComponent).join("/"); }

  // Por qué no se pueden poner aquí ("" = sí se puede)
  function pickProblem() {
    var r = (pick.roots || []).find(function (x) { return x.name === pick.root; });
    if (!r) return t("You cannot write in this folder.");
    var perms = r.permissions;
    var inside = pick.root === here.root && pick.items.some(function (rel) {
      return pick.path === rel || pick.path.indexOf(rel + "/") === 0;
    });
    if (inside) return t("A folder cannot go inside itself.");
    if (pick.action === "move" && pick.root === here.root) {
      if (pick.path === here.path) return t("They are already in this folder: choose another one.");
      return perms.indexOf("rename") !== -1 ? "" : t("You cannot write in this folder.");
    }
    return perms.indexOf("upload") !== -1 ? "" : t("You cannot write in this folder.");
  }
  function pickAllowed() { return !pickProblem(); }

  function renderPicker() {
    var list = document.getElementById("pick-list");
    var crumbs = document.getElementById("pick-crumbs");
    var ok = document.getElementById("pick-ok");
    var note = document.getElementById("pick-note");
    document.getElementById("pick-root").value = pick.root;
    crumbs.innerHTML = "";
    var parts = pick.path.split("/").filter(Boolean);
    var top = document.createElement("button");
    top.type = "button";
    top.textContent = "/";
    top.addEventListener("click", function () { pick.path = ""; renderPicker(); });
    crumbs.appendChild(top);
    parts.forEach(function (part, i) {
      var sep = document.createElement("span");
      sep.className = "sep"; sep.textContent = "›";
      var b = document.createElement("button");
      b.type = "button"; b.textContent = part;
      b.addEventListener("click", function () { pick.path = parts.slice(0, i + 1).join("/"); renderPicker(); });
      crumbs.appendChild(sep);
      crumbs.appendChild(b);
    });
    var problem = pickProblem();
    ok.disabled = !!problem;
    note.hidden = !problem;
    note.textContent = problem;
    list.innerHTML = '<li class="muted">' + t("Loading…") + "</li>";
    var url = picker.dataset.browse.replace("ROOTNAME", encodeURIComponent(pick.root)) + encodePath(pick.path);
    window.SW.getJSON(url)
      .then(function (data) {
        list.innerHTML = "";
        var dirs = (data.entries || []).filter(function (e) { return e.type === "dir"; });
        if (pick.path) {
          var up = document.createElement("li");
          var ub = document.createElement("button");
          ub.type = "button"; ub.textContent = "↑ ..";
          ub.addEventListener("click", function () { pick.path = parts.slice(0, -1).join("/"); renderPicker(); });
          up.appendChild(ub);
          list.appendChild(up);
        }
        dirs.forEach(function (e) {
          var li = document.createElement("li");
          var b = document.createElement("button");
          b.type = "button";
          b.appendChild(window.SW.icon("folder", "icon-sm folder-icon"));
          b.appendChild(document.createTextNode(e.name));
          b.addEventListener("click", function () { pick.path = e.path; renderPicker(); });
          li.appendChild(b);
          list.appendChild(li);
        });
        if (!dirs.length && !pick.path) list.innerHTML = '<li class="muted">' + t("No subfolders.") + "</li>";
      }, function () {
        list.innerHTML = '<li class="muted">' + t("Could not read this folder.") + "</li>";
      });
  }

  function openPicker(action, sel) {
    if (!picker || !sel.length) return;
    pick.action = action;
    pick.items = sel.map(function (r) { return r.dataset.rel; });
    pick.root = here.root;
    pick.path = here.path;
    var n = sel.length;
    document.getElementById("pick-title").textContent = action === "move"
      ? (n === 1 ? t("Move «%(name)s» to…", { name: sel[0].dataset.name }) : t("Move %(num)s items to…", { num: n }))
      : (n === 1 ? t("Copy «%(name)s» to…", { name: sel[0].dataset.name }) : t("Copy %(num)s items to…", { num: n }));
    var ok = document.getElementById("pick-ok");
    ok.textContent = "";
    ok.appendChild(window.SW.icon("check", "icon-sm"));
    ok.appendChild(document.createTextNode(action === "move" ? t("Move here") : t("Copy here")));
    var load = pick.roots ? Promise.resolve(pick.roots)
      : window.SW.getJSON(picker.dataset.roots).then(function (d) { pick.roots = d.roots || []; return pick.roots; });
    load.then(function (roots) {
      var select = document.getElementById("pick-root");
      select.innerHTML = "";
      roots.forEach(function (r) {
        window.SW.option(select, r.name, r.label + (r.read_only ? " (" + t("read-only") + ")" : ""));
      });
      renderPicker();
      picker.showModal();
    });
  }

  window.SW.component("#pick-dest", function (dialog, scope) {
    picker = dialog;
    scope.later(function () { if (picker === dialog) picker = null; });
    scope.on(dialog.querySelector("#pick-root"), "change", function (e) {
      pick.root = e.target.value; pick.path = ""; renderPicker();
    });
    scope.on(dialog.querySelector("#pick-cancel"), "click", function () { dialog.close(); });
    scope.on(dialog.querySelector("#pick-ok"), "click", function () {
      if (!pickAllowed()) return;
      dialog.close();
      submitTransfer(pick.action, pick.items, pick.root, pick.path);
    });
  });

  files.actions.move = function (sel) { openPicker("move", sel); };
  files.actions.copy = function (sel) { openPicker("copy", sel); };

  // ------------------------------------------------------------------ arrastrar filas a una carpeta (Ctrl: copiar)

  var DRAG_TYPE = "application/x-storageweb-items";
  var dragging = null;

  window.SW.component("#file-table", function (table, scope) {
  scope.on(table, "dragstart", function (e) {
    var row = e.target.closest && e.target.closest('tr.file-row[draggable="true"]');
    if (!row) return;
    if (!files.checkbox(row).checked) files.selectOnly(row);
    dragging = files.selected().map(function (r) { return r.dataset.rel; });
    e.dataTransfer.effectAllowed = "copyMove";
    e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(dragging));
    e.dataTransfer.setData("text/plain", files.selected().map(function (r) { return r.dataset.name; }).join("\n"));
  });
  scope.on(table, "dragend", function () { dragging = null; });

  function dropTarget(el) {
    var row = el.closest("tr.file-row");
    if (row && files.isDir(row) && !files.checkbox(row).checked) return { el: row, root: here.root, path: row.dataset.rel };
    var item = el.closest(".tree-item[data-drop-root]");
    if (item) return { el: item, root: item.dataset.dropRoot, path: item.dataset.dropPath || "" };
    return null;
  }

  function clearTargets() {
    document.querySelectorAll(".drop-target").forEach(function (x) { x.classList.remove("drop-target"); });
  }

  scope.on(document, "dragover", function (e) {
    if (!dragging) return;
    var target = dropTarget(e.target);
    clearTargets();
    if (!target) return;
    var copy = e.ctrlKey || e.altKey;
    if (!copy && target.root === here.root && target.path === here.path) return;  // ya están aquí
    e.preventDefault();
    e.dataTransfer.dropEffect = copy ? "copy" : "move";
    target.el.classList.add("drop-target");
  });
  scope.on(document, "dragleave", function (e) {
    if (dragging && e.target.classList && e.target.classList.contains("drop-target")) e.target.classList.remove("drop-target");
  });
  scope.on(document, "drop", function (e) {
    if (!dragging) return;
    var target = dropTarget(e.target);
    clearTargets();
    if (!target) return;
    e.preventDefault();
    var items = dragging;
    dragging = null;
    submitTransfer(e.ctrlKey || e.altKey ? "copy" : "move", items, target.root, target.path);
  });
  });
})();
