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
    // En el servidor y con su barra (jobs.js): sigue aunque se cambie de página; sin él, el formulario de siempre.
    // Antes, si algo ya tiene uno con su nombre en el destino, se pregunta qué hacer (askConflicts)
    if (window.SW.jobs) {
      var payload = { action: action, root: here.root, items: items, dest_root: destRoot, dest_path: destPath };
      var holder = document.getElementById("pick-dest");
      var url = holder && holder.dataset.conflicts;
      if (!url) { window.SW.jobs.start(payload); return; }
      window.SW.fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          if (!data.conflicts || !data.conflicts.length) { window.SW.jobs.start(payload); return; }
          askConflicts(action, data).then(function (each) {
            if (!each) return;                          // Cancelar
            payload.conflicts = each;
            window.SW.jobs.start(payload);
          });
        }, function () { window.SW.jobs.start(payload); });   // sin poder preguntar: la tarea dirá lo que choca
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

  // ------------------------------------------------------------------ si ya existe en el destino

  // «informe.pdf» → «informe (1).pdf»: cómo se llamará el que llega si se conservan los dos (el servidor busca el
  // primero libre: puede ser otro número)
  function keptName(name, isDir) {
    var dot = isDir ? -1 : name.lastIndexOf(".");
    return dot > 0 ? name.slice(0, dot) + " (1)" + name.slice(dot) : name + " (1)";
  }

  // La ventana de qué hacer con lo que ya existe (diseño C5): uno a uno, con «1 de N» y su barra cuando son varios;
  // de cada uno, el nombre entero, el tamaño y la fecha del que copias (o mueves) y del que ya está allí, y tres
  // botones: Omitir, Conservar ambos o Reemplazar (lo que había, a la papelera). «Hacer lo mismo con los que quedan»
  // decide el resto de una vez. Promesa: {ruta: elección} o null si se cancela
  function askConflicts(action, data) {
    return new Promise(function (resolve) {
      var list = data.conflicts;
      var each = {};
      var at = 0;
      var dialog = window.SW.el("dialog", "sw-modal is-wide conflict-modal");
      dialog.setAttribute("aria-labelledby", "conflict-title");
      var box = window.SW.el("div", "conflict-box");
      dialog.appendChild(box);
      document.body.appendChild(dialog);
      window.SW.onLeave(function () { if (dialog.open) dialog.close(); dialog.remove(); });

      var answered = false;
      function finish(value) {
        if (answered) return;
        answered = true;
        if (dialog.open) dialog.close();
        dialog.remove();
        resolve(value);
      }
      // Reemplazarse a sí mismo (copiar en su misma carpeta) no tiene sentido; sin poder borrar ahí, tampoco
      function canReplace(c) { return data.can_replace && !c.itself; }
      function choose(value, all) {
        var targets = all ? list.slice(at) : [list[at]];
        targets.forEach(function (c) { each[c.item] = value === "replace" && !canReplace(c) ? "keep" : value; });
        at += targets.length;
        if (at >= list.length) finish(each); else render();
      }
      function button(text, cls, icon, value, disabled, title) {
        var b = window.SW.el("button", "btn " + cls);
        b.type = "button";
        b.appendChild(window.SW.icon(icon, "icon-sm"));
        b.appendChild(document.createTextNode(text));
        if (disabled) b.disabled = true;
        if (title) b.title = title;
        b.addEventListener("click", function () { choose(value, rest && rest.checked); });
        return b;
      }
      var rest = null;

      function row(label, size, when, newer) {
        var tr = window.SW.el("tr");
        tr.appendChild(window.SW.el("th", null, label));
        tr.lastChild.scope = "row";
        tr.appendChild(window.SW.el("td", "num", size || "—"));
        var td = window.SW.el("td", "num", when || "—");
        if (newer) td.appendChild(window.SW.el("span", "conflict-newer", " · " + t("newer")));
        tr.appendChild(td);
        return tr;
      }

      function render() {
        var c = list[at];
        var left = list.length - at - 1;
        box.replaceChildren();
        // Cuál va y cuántos son (solo con varios)
        var top = window.SW.el("div", "conflict-top");
        top.appendChild(window.SW.el("span", null, t("Already exists in the destination")));
        if (list.length > 1) top.appendChild(window.SW.el("b", null, t("%(num)s of %(total)s", { num: at + 1, total: list.length })));
        box.appendChild(top);
        if (list.length > 1) {
          var steps = window.SW.el("div", "conflict-steps");
          list.forEach(function (_c, i) { steps.appendChild(window.SW.el("span", i <= at ? "is-done" : "")); });
          box.appendChild(steps);
        }
        var head = window.SW.el("div", "conflict-head");
        head.appendChild(window.SW.icon("alert", "conflict-icon"));
        var titles = window.SW.el("div", "conflict-titles");
        var title = window.SW.el("h2", null, c.name);
        title.id = "conflict-title";
        titles.appendChild(title);
        titles.appendChild(window.SW.el("small", "muted", t("There is already one with this name in %(where)s.", { where: data.where })));
        head.appendChild(titles);
        box.appendChild(head);
        // El que copias y el que ya está allí
        var table = window.SW.el("table", "conflict-facts");
        var thead = window.SW.el("thead");
        var hr = window.SW.el("tr");
        hr.appendChild(window.SW.el("th", null, ""));
        hr.appendChild(window.SW.el("th", "num", t("Size")));
        hr.appendChild(window.SW.el("th", "num", t("Modified")));
        thead.appendChild(hr);
        table.appendChild(thead);
        var tbody = window.SW.el("tbody");
        var mine = c.mtime || 0, theirs = c.dst_mtime || 0;
        tbody.appendChild(row(action === "move" ? t("The one you move") : t("The one you copy"), c.size_text, c.mtime_text,
                              mine > theirs + 1));
        tbody.appendChild(row(t("The one already there"), c.dst_size_text, c.dst_mtime_text, theirs > mine + 1));
        table.appendChild(tbody);
        box.appendChild(table);
        rest = null;
        if (left > 0) {
          var label = window.SW.el("label", "check conflict-rest");
          rest = window.SW.el("input");
          rest.type = "checkbox";
          label.appendChild(rest);
          label.appendChild(window.SW.el("span", "check-text", left === 1 ? t("Do the same with the one left")
            : t("Do the same with the %(num)s left", { num: left })));
          box.appendChild(label);
        }
        var actions = window.SW.el("div", "conflict-actions");
        var cancel = window.SW.el("button", "btn", list.length > 1 ? t("Cancel all") : t("Cancel"));
        cancel.type = "button";
        cancel.addEventListener("click", function () { finish(null); });
        actions.appendChild(cancel);
        var choices = window.SW.el("span", "conflict-choices");
        choices.appendChild(button(t("Skip"), "", "arrow-right", "skip"));
        var keep = button(t("Keep both"), "btn-primary", "copy", "keep", false,
                          t("The new one will be «%(name)s»", { name: keptName(c.name, c.is_dir) }));
        choices.appendChild(keep);
        choices.appendChild(button(t("Replace"), "btn-danger", "sync", "replace", !canReplace(c),
          c.itself ? t("It is the same one: it cannot replace itself.") : (!data.can_replace
            ? t("You cannot delete in the destination folder: replacing is not possible there.")
            : t("The one that was there goes to the trash"))));
        actions.appendChild(choices);
        box.appendChild(actions);
        keep.focus();
      }

      dialog.addEventListener("cancel", function (e) { e.preventDefault(); finish(null); });   // Esc
      render();
      dialog.showModal();
      box.querySelector(".btn-primary").focus();
    });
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
