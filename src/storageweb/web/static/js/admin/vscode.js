// Seguridad → VS Code (admin/settings/vscode.html). Pestaña Grupos: el orden, arrastrando (al final).
// Pestaña Ajustes: la tabla de los ajustes de la extensión del perfil
// elegido (todo el mundo o un grupo) y, a la derecha, el elegido. Elegir una fila enseña su ficha sin recargar (todas
// van en el formulario, ocultas: se guardan todas juntas) y deja ?setting= en la dirección; «Todos | Propone | Obliga» filtra
// la tabla. Al cambiar quién decide o el valor, la ficha de su fila («Obliga: 120», «Propone: 120», «Cada persona»,
// «Como para todo el mundo») y las cuentas de arriba se ponen al día. Sin JavaScript, cada fila es un enlace a ?setting= y la
// página se ve igual.
(function () {
  "use strict";
  var t = window.SW.t;
  var CHIPS = {
    required: { cls: "chip chip-sync", icon: "lock", text: function (v) { return t("Required") + ": " + v; } },
    proposed: { cls: "chip chip-proposed", icon: "server", text: function (v) { return t("Proposed") + ": " + v; } },
    inherit: { cls: "chip", icon: "globe", text: function () { return t("Everyone"); }, title: function () { return t("As for everyone"); } },
    free: { cls: "chip", icon: "user", text: function () { return t("Each person"); } }
  };

  window.SW.component("[data-vscode-settings]", function (box, scope) {
    var table = box.querySelector(".vsc-table");
    if (!table) return;

    var pick = function (key) {
      box.querySelectorAll("tr[data-vsc-row]").forEach(function (row) {
        var on = row.getAttribute("data-vsc-row") === key;
        row.classList.toggle("is-current", on);   // el que se ve al lado (no una selección: live.js)
        if (on) row.setAttribute("aria-current", "true"); else row.removeAttribute("aria-current");
      });
      box.querySelectorAll("[data-vsc-editor]").forEach(function (editor) {
        editor.hidden = editor.getAttribute("data-vsc-editor") !== key;
      });
      var url = new URL(location.href);
      url.searchParams.set("setting", key);
      history.replaceState(history.state, "", url.pathname + url.search + url.hash);
    };

    // Lo que se enseña de un valor: el texto de su opción, Activado/Desactivado, la lista o el número
    var shown = function (control) {
      if (!control) return "";
      if (control.type === "checkbox") return control.checked ? t("On") : t("Off");
      if (control.tagName === "SELECT") return control.options[control.selectedIndex] ? control.options[control.selectedIndex].text : "";
      if (control.tagName === "TEXTAREA") {
        var lines = control.value.split(/\r?\n/).map(function (x) { return x.trim(); }).filter(Boolean);
        return lines.length ? lines.join(", ") : t("(none)");
      }
      return control.value;
    };

    var modeOf = function (editor) {
      var on = editor.querySelector("input[type=radio]:checked");
      return on ? on.value : "free";
    };

    var counts = function () {
      var n = { free: 0, proposed: 0, required: 0, inherit: 0 };
      table.querySelectorAll("tr[data-vsc-row]").forEach(function (row) { n[row.getAttribute("data-mode")] += 1; });
      var set = function (name, value) {
        document.querySelectorAll('[data-vsc-count="' + name + '"]').forEach(function (el) { el.textContent = String(value); });
      };
      set("proposed", n.proposed);
      set("required", n.required);
      set("free", n.free);
      set("server", n.proposed + n.required);
    };

    var refresh = function (editor) {
      var key = editor.getAttribute("data-vsc-editor");
      var row = table.querySelector('tr[data-vsc-row="' + key + '"]');
      var mode = modeOf(editor);
      var chip = CHIPS[mode] || CHIPS.free;
      if (row) {
        row.setAttribute("data-mode", mode);
        var state = row.querySelector("[data-vsc-state]");
        if (state) {
          var span = document.createElement("span");
          span.className = chip.cls;
          if (chip.title) span.title = chip.title();
          span.appendChild(window.SW.icon(chip.icon, "icon icon-sm"));
          span.appendChild(document.createTextNode(chip.text(shown(editor.querySelector("[data-vsc-value]")))));
          state.replaceChildren(span);
        }
      }
      counts();
    };

    scope.on(box, "click", function (e) {
      var link = e.target.closest("[data-vsc-pick]");
      var row = !link && e.target.closest("tr[data-vsc-row]");
      if (link || row) {
        e.preventDefault();
        pick((link || row).getAttribute(link ? "data-vsc-pick" : "data-vsc-row"));
        return;
      }
      var filter = e.target.closest("[data-vsc-filter]");
      if (filter) {
        table.setAttribute("data-show", filter.getAttribute("data-vsc-filter"));
        box.querySelectorAll("[data-vsc-filter]").forEach(function (b) {
          var on = b === filter;
          b.classList.toggle("is-active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
      }
    });
    // Cambiar el valor de un ajuste que no se proponía ni obligaba es proponerlo
    var changed = function (e) {
      var editor = e.target.closest && e.target.closest("[data-vsc-editor]");
      if (!editor) {
        // Restablecer o Descartar (admin/forms.js) avisan desde el formulario: se repinta todo
        if (e.target === box.closest("form")) box.querySelectorAll("[data-vsc-editor]").forEach(refresh);
        return;
      }
      if (e.target.hasAttribute("data-vsc-value") && ["free", "inherit"].indexOf(modeOf(editor)) >= 0) {
        var propose = editor.querySelector('input[type=radio][value="proposed"]');
        if (propose && !propose.disabled) propose.checked = true;
      }
      refresh(editor);
    };
    scope.on(box.closest("form") || box, "change", changed);
    scope.on(box, "input", changed);
    // Un borrador recuperado (admin/forms.js) pone cada control como estaba: su fila se repinta, sin cambiar nada más
    scope.on(box, "sw:restore", function (e) {
      var editor = e.target.closest("[data-vsc-editor]");
      if (editor) refresh(editor);
    });
  });

  // Pestaña Conexión: buscar un equipo o una persona. Lo busca el servidor (?devices_q=, en todos, no solo en la página que
  // se ve) y se renueva solo la lista (#vsc-devices, con su paginador: SW.swapParts); el buscador, fuera de ella, no
  // pierde el foco. La dirección queda con lo buscado (F5 y volver lo traen) y vuelve a la primera página
  window.SW.component("[data-vsc-devices]", function (box, scope) {
    var timer = 0;
    scope.on(box, "input", function (e) {
      if (!e.target.matches || !e.target.matches("[data-vsc-device-search]")) return;
      clearTimeout(timer);
      timer = setTimeout(function () {
        var url = new URL(window.location.href);
        var wanted = e.target.value.trim();
        if (wanted) url.searchParams.set("devices_q", wanted); else url.searchParams.delete("devices_q");
        url.searchParams.delete("devices_page");
        history.replaceState(history.state, "", url.toString());
        window.SW.swapParts("#vsc-devices", url.toString());
      }, 300);
    });
    scope.later(function () { clearTimeout(timer); });
    // La ficha de un equipo: al pulsar su nombre se pide (views/settings/vscode.vscode_device) y va en una fila debajo;
    // otra vez, se cierra. Con una abierta (data-loaded-more), live.js avisa en vez de renovar la lista por debajo
    scope.on(box, "click", function (e) {
      var button = e.target.closest && e.target.closest("button[data-vsc-device]");
      if (!button || !box.contains(button)) return;
      var row = button.closest("tr");
      var open = row.nextElementSibling && row.nextElementSibling.classList.contains("vsc-device-detail");
      if (open) {
        row.nextElementSibling.remove();
        button.setAttribute("aria-expanded", "false");
        return;
      }
      button.disabled = true;
      window.SW.fetch(button.getAttribute("data-vsc-device")).then(window.SW.text).then(function (html) {
        var detail = document.createElement("tr");
        detail.className = "vsc-device-detail";
        detail.setAttribute("data-loaded-more", "");
        var cell = document.createElement("td");
        cell.colSpan = row.cells.length;
        detail.appendChild(cell);
        row.after(detail);
        window.SW.fill(cell, html);
        button.setAttribute("aria-expanded", "true");
      }).catch(function () {
        window.SW.notify(t("Could not connect to the server."), "error");
      }).then(function () { button.disabled = false; });
    });
  });

  // Pestaña Grupos: el orden se cambia arrastrando una fila por ⠿ (o con ↑ ↓ sobre él). Cada fila lleva su
  // vscode_group_order, que va con el formulario: la barra de guardar ve el cambio y Guardar lo aplica. Deshacer o un
  // borrador (admin/forms.js) ponen esos campos como estaban, en el orden de la página: las filas se recolocan para
  // que cada una vuelva a llevar el suyo
  window.SW.component("[data-vsc-groups]", function (list, scope) {
    var ORDER = 'input[name="vscode_group_order"]';
    var rows = function () {
      return Array.prototype.filter.call(list.children, function (li) { return li.hasAttribute("data-uid"); });
    };
    var renumber = function () {
      rows().forEach(function (li, i) {
        var n = li.querySelector("[data-vsc-prio]");
        if (n) n.textContent = String(i + 1);
      });
    };
    var moved = function () {
      renumber();
      var first = list.querySelector(ORDER);
      if (first) first.dispatchEvent(new Event("input", { bubbles: true }));   // la barra de guardar lo ve
    };
    var saved = rows().map(function (li) { return li.dataset.uid; });   // el orden guardado (el ↶ de una fila movida)
    scope.on(list, "sw:undo-order", function () {
      var by = {};
      rows().forEach(function (li) { by[li.dataset.uid] = li; });
      saved.forEach(function (uid) { if (by[uid]) list.appendChild(by[uid]); });
      moved();
    });
    // Arrastrar por ⠿ (o ↑ ↓ con el foco en él): la pieza común (common.js)
    window.SW.reorder(list, { on: scope.on, items: "li[data-uid]", handle: "[data-grip]", live: true,
                               key: function (li) { return li.dataset.uid; }, moved: moved });
    var settling = 0;
    var settle = function () {
      settling = 0;
      var want = Array.prototype.map.call(list.querySelectorAll(ORDER), function (input) { return input.value; });
      var by = {};
      rows().forEach(function (li) { by[li.dataset.uid] = li; });
      want.forEach(function (uid) { if (by[uid]) list.appendChild(by[uid]); });
      rows().forEach(function (li) {
        var input = li.querySelector(ORDER);
        if (input) input.value = li.dataset.uid;
      });
      renumber();
    };
    // forms.js avisa campo a campo: se recoloca una vez, cuando ya están todos
    scope.on(list, "sw:restore", function (e) {
      if (!e.target.matches || !e.target.matches(ORDER) || settling) return;
      settling = setTimeout(settle, 0);
    });
    scope.later(function () { if (settling) clearTimeout(settling); });
  });
})();
