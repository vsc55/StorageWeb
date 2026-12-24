// «Quién entra» de una carpeta compartida (Acceso → Carpetas compartidas → la carpeta): un solo buscador de grupos,
// personas y grupos del directorio (Entra ID) con el desplegable común (admin/combo.js), sin elegir antes el tipo. Lo
// elegido sale en la tabla al momento (una fila «nuevo · sin guardar», data-sw-added: Descartar la quita, admin/
// forms.js) con el permiso de al lado. Lo buscado va en el cuerpo de un POST, nunca en la URL: primero lo de
// StorageWeb (access.candidates) y, aparte, el directorio (where=directory, más lento: su sección dice «Buscando…»
// hasta que llega). «Comprobar a una persona» pregunta al servidor con las entradas que hay ahora en la tabla (también
// las que aún no se han guardado). Sin JavaScript, el tipo y el identificador a mano.
(function () {
  "use strict";
  if (!window.fetch || !window.SW.combo) return;
  var t = window.SW.t;
  var KINDS = { group: "group", user: "user", all: "everyone" };

  window.SW.component("#who", function (box, scope) {
    var form = box.closest("form");
    var input = box.querySelector("#who-search");
    var level = box.querySelector("#who-level");
    var rows = box.querySelector("#who-rows");
    var none = rows.querySelector(".who-none");
    var tpl = box.querySelector("#who-row");
    var stale = box.querySelector(".who-stale");
    var kindSelect = box.querySelector(".who-kind");
    if (kindSelect) kindSelect.remove();          // con JavaScript el tipo lo dice lo elegido
    input.removeAttribute("name");                // y lo escrito no se envía con el formulario
    level.removeAttribute("name");
    // admin/forms.js ya tomó la foto de partida con esos campos: lo de ahora es lo de partida (si no, «1 cambio»)
    form.dispatchEvent(new Event("sw:rebase"));

    var known = {};                               // valor del desplegable → lo que se sabe de él
    var asked = {};                               // texto → promesa (lo de StorageWeb)
    var directory = {};                           // texto → null (no se pudo leer) | {groups} | undefined (buscando)
    var post = function (url, body) {
      return window.SW.getJSON(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                      body: JSON.stringify(body) });
    };
    var keyOf = function (text) { return text.trim().toLowerCase(); };

    function local(text) {
      var key = keyOf(text);
      if (!asked[key]) {
        asked[key] = post(box.dataset.candidates, { q: text.trim() })
          .catch(function () { delete asked[key]; return null; });
      }
      return asked[key];
    }

    var searchesDirectory = function (text) { return box.hasAttribute("data-directory") && keyOf(text).length >= 2 && !window.SW.isGuid(text.trim()); };

    function askDirectory(text) {
      var key = keyOf(text);
      if (key in directory) return;
      directory[key] = undefined;
      post(box.dataset.candidates, { q: text.trim(), where: "directory" }).then(function (data) {
        directory[key] = data.readable === false && !(data.groups || []).length ? null : { groups: data.groups || [] };
      }, function () { directory[key] = null; }).then(function () {
        if (keyOf(input.value) === key && document.activeElement === input) combo.refresh();
      });
    }

    // Lo que hay ahora en la tabla (sin lo quitado): para no ofrecer dos veces lo mismo y para «Comprobar»
    function current() {
      return Array.prototype.filter.call(rows.querySelectorAll("tr.who-row"), function (tr) {
        return !tr.hidden && !tr.hasAttribute("data-sw-removed");
      }).map(function (tr) {
        var select = tr.querySelector('select[name="entry_access_level"]');
        return { kind: tr.dataset.kind, ref: tr.dataset.ref, access_level: select ? select.value : "write" };
      });
    }
    var taken = function (value) {
      var parts = value.split(":"), kind = parts[0] === "dir" ? "group" : parts[0], ref = parts.slice(1).join(":");
      return current().some(function (e) { return e.kind === kind && (kind === "all" || e.ref === ref); });
    };

    function update() {
      var visible = current().length;
      none.hidden = visible > 0;
      stale.hidden = !form.querySelector("#who-rows [data-sw-added], #who-rows [data-sw-removed]");
    }

    function addRow(value) {
      var info = known[value] || {};
      var parts = value.split(":");
      var kind = parts[0] === "dir" ? "group" : parts[0];
      var ref = kind === "all" ? "*" : parts.slice(1).join(":");
      var row = tpl.content.firstElementChild.cloneNode(true);
      row.setAttribute("data-sw-added", "");
      row.dataset.kind = kind;
      row.dataset.ref = ref;
      row.querySelector('input[name="entry_kind"]').value = kind;
      row.querySelector('input[name="entry_ref"]').value = ref;
      var label = info.label || ref;
      row.querySelector('[data-who="label"]').textContent = label;
      var face = row.querySelector('[data-who="initials"]');
      face.textContent = info.initials || "?";
      face.classList.toggle("avatar-user", kind === "user");
      face.classList.toggle("group-avatar", kind !== "user");
      face.classList.toggle("who-all", kind === "all");
      var chip = row.querySelector('[data-who="kind"]');
      chip.textContent = t(KINDS[kind]) + (parts[0] === "dir" && info.method ? " · " + info.method : "");
      chip.className = "who-chip is-" + kind;
      row.querySelector('[data-who="detail"]').textContent = info.detail || "";
      var select = row.querySelector('select[name="entry_access_level"]');
      select.value = level.value;
      select.setAttribute("aria-label", t("Permission for %(name)s", { name: label }));
      rows.insertBefore(row, none);
      input.value = "";
      form.dispatchEvent(new Event("change", { bubbles: true }));
      update();
    }

    function option(ui, prefix, item, query, square) {
      var value = prefix + ":" + (item.ref || item.uid);
      known[value] = item;
      ui.option(value, item.label, item.detail, null, query, {
        avatar: { text: item.initials, square: square, off: item.enabled === false },
        disabled: item.enabled === false, side: item.enabled === false ? t("disabled") : ""
      });
    }

    var combo = window.SW.combo(input.parentNode, input, {
      search: local,
      render: function (query, found, ui) {
        var q = query.trim();
        if (!found) { ui.note(t("Searching…")); return; }
        var shown = 0;
        if (found.all) {
          known["all:*"] = { label: found.all_label, initials: "✱", detail: t("Every enabled account") };
          ui.option("all:*", found.all_label, t("Every enabled account"), null, q,
                    { avatar: { text: "✱", square: true } });
          shown++;
        }
        if (found.groups.length) {
          ui.section(t("Groups"));
          found.groups.forEach(function (g) { option(ui, "group", g, q, true); });
          if (found.more_group_count) ui.note(t("And %(num)s more: write more of the name.", { num: found.more_group_count }));
          shown += found.groups.length;
        }
        if (found.people.length) {
          ui.section(t("People"));
          found.people.forEach(function (p) { option(ui, "user", p, q, false); });
          if (found.more_people_count) ui.note(t("And %(num)s more: write more of the name.", { num: found.more_people_count }));
          shown += found.people.length;
        }
        if (searchesDirectory(query)) {
          ui.section(t("In the directory"));
          var key = keyOf(query);
          if (!(key in directory)) askDirectory(query);
          var dir = directory[key];
          if (dir === undefined) ui.note(t("Searching the directory…"));
          else if (dir === null) ui.note(t("The directory cannot be read: type the Object ID."));
          else if (!dir.groups.length) ui.note(t("No group of the directory matches."));
          else dir.groups.forEach(function (g) { option(ui, "dir", g, q, true); shown++; });
        }
        if (window.SW.isGuid(q)) {
          known["group:" + q.toLowerCase()] = { label: q, initials: "ID", detail: t("Object ID of a group") };
          ui.option("group:" + q.toLowerCase(), q, t("Add it as a group (Object ID)"), "plus", "");
        } else if (!shown && !searchesDirectory(query)) {
          ui.note(t("No group or person matches «%(text)s».", { text: q }));
        }
      },
      taken: taken,
      choose: addRow
    });

    scope.on(form, "change", function () { update(); });
    scope.on(form, "reset", function () { setTimeout(update, 0); });
    scope.on(rows, "click", function (e) {
      if (e.target.closest && e.target.closest(".js-remove-row")) setTimeout(update, 0);
    });

    // Comprobar a una persona: con lo que hay ahora en la tabla
    var check = box.querySelector("#who-check");
    var result = box.querySelector("#who-check-result");
    if (check) {
      var people = {};
      window.SW.combo(check.parentNode, check, {
        search: local,
        render: function (query, found, ui) {
          if (!found) { ui.note(t("Searching…")); return; }
          if (!found.people.length) { ui.note(t("Nobody matches «%(text)s».", { text: query.trim() })); return; }
          found.people.forEach(function (p) {
            people[p.uid] = p;
            ui.option(p.uid, p.label, p.detail, null, query.trim(), { avatar: { text: p.initials, off: p.enabled === false } });
          });
        },
        choose: function (uid) {
          check.value = (people[uid] || {}).label || uid;
          var readOnly = form.querySelector('input[name="read_only"]');
          post(box.dataset.check, { user_uid: uid, entries: current(), read_only: Boolean(readOnly && readOnly.checked) })
            .then(function (data) {
              result.textContent = data.text;
              result.className = "small who-check-result is-" + data.access_level;
              result.hidden = false;
            }, function () { result.textContent = t("Network error."); result.hidden = false; });
        }
      });
    }
    update();
  });
})();
