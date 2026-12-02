// Sistema → Carpetas del servidor: la lista de carpetas permitidas (storage.allowed_folders) como una lista con lo
// que se sabe de cada una (cuántas carpetas en uso tiene dentro, si existe, su espacio libre: #allowed-info, por la
// ruta tal como está en el ajuste), un campo para añadir (con Examinar, admin/path-picker.js, scope=allowed) y una ×
// para quitar. El campo de verdad sigue siendo el <textarea> (oculto): es lo que se envía y lo que ven los
// borradores, Descartar y Restablecer de admin/forms.js, que repinta la lista con textarea.swRenderTags(). Sin
// JavaScript, se ve y se edita el <textarea>.
//
// Fuera de la lista, dos botones la rellenan (queda como borrador hasta guardar): [data-allow-all] (las que ya están
// en uso, cuando no hay ninguna) y [data-allow-one] (una carpeta en uso que se queda fuera); [data-allow-other] lleva
// al campo de añadir.
(function () {
  "use strict";
  var t = window.SW.t;
  var ABSOLUTE = /^([a-zA-Z]:[\\/]|\/|\\\\)/;

  window.SW.component("[data-allowed-folders]", function (box, scope) {
    var field = box.querySelector("textarea[name=allowed_folders]");
    var list = box.querySelector(".allowed-list");
    var adder = box.querySelector(".allowed-add");
    var input = adder && adder.querySelector("input");
    if (!field || !list) return;
    var locked = field.disabled;
    var info = {};
    try { info = JSON.parse((document.getElementById("allowed-info") || {}).textContent || "{}"); } catch (e) { info = {}; }

    var lines = function () {
      return field.value.split(/\r?\n/).map(function (x) { return x.trim(); }).filter(Boolean);
    };
    var same = function (a, b) { return a.replace(/[\\/]+$/, "").toLowerCase() === b.replace(/[\\/]+$/, "").toLowerCase(); };
    var has = function (path) { return lines().some(function (x) { return same(x, path); }); };

    function badge(text, cls) {
      return window.SW.el("span", "badge" + (cls ? " " + cls : ""), text);
    }

    function render() {
      list.textContent = "";
      var items = lines();
      if (!items.length) {
        list.appendChild(window.SW.el("li", "list-empty muted small", t("No allowed folders: any folder of the server is valid.")));
      }
      items.forEach(function (path) {
        var known = info[path];
        var li = window.SW.el("li", "allowed-item");
        li.appendChild(window.SW.icon("folder", "icon-sm"));
        li.appendChild(window.SW.el("code", "", path));
        if (!known) li.appendChild(badge(t("new: checked when saving")));
        else if (known.network) li.appendChild(badge(t("network: not checked")));
        else if (known.exists === false) li.appendChild(badge(t("does not exist"), "badge-err"));
        else if (known.used) li.appendChild(badge(t("In use: %(num)s", { num: known.used }), "allowed-used"));
        else li.appendChild(badge(t("unused")));
        li.appendChild(window.SW.el("span", "allowed-free muted small",
                                    known && known.free ? t("%(size)s free", { size: known.free }) : ""));
        if (!locked) {
          var remove = window.SW.el("button", "btn btn-small btn-icon");
          remove.type = "button";
          remove.setAttribute("aria-label", t("Remove %(path)s", { path: path }));
          remove.title = remove.getAttribute("aria-label");
          remove.dataset.allowRemove = path;
          remove.appendChild(window.SW.icon("x", "icon-sm"));
          li.appendChild(remove);
        }
        list.appendChild(li);
      });
    }

    // Cambia la lista como si se hubiera escrito: la barra de guardar y los borradores lo ven
    function set(items) {
      field.value = items.join("\n");
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
      render();
    }
    function add(path) {
      path = String(path || "").trim();
      if (!path) return false;
      if (!ABSOLUTE.test(path)) {
        window.SW.notify(t("Write an absolute path (it starts with / or a drive letter)."), "error");
        return false;
      }
      if (has(path)) {
        window.SW.notify(t("It is already in the list."), "info");
        return false;
      }
      set(lines().concat([path]));
      return true;
    }

    box.querySelector(".allowed-raw").hidden = true;
    list.hidden = false;
    if (adder) adder.hidden = false;
    field.swRenderTags = render;           // forms.js: tras recuperar un borrador, Descartar o Restablecer
    render();

    scope.on(box, "click", function (e) {
      var remove = e.target.closest("[data-allow-remove]");
      if (remove) {
        var path = remove.dataset.allowRemove;
        set(lines().filter(function (x) { return x !== path; }));
        if (input) input.focus();
        return;
      }
      if (e.target.closest("[data-allow-add]") && add(input.value)) input.value = "";
    });
    if (input) {
      scope.on(input, "keydown", function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();                    // no envía el formulario: añade
        if (add(input.value)) input.value = "";
      });
    }
    // Los botones de los avisos (fuera de la lista, en la misma pestaña)
    scope.on(document, "click", function (e) {
      var all = e.target.closest("[data-allow-all]");
      if (all) {
        var wanted = [];
        try { wanted = JSON.parse(all.dataset.allowAll); } catch (err) { wanted = []; }
        set(wanted);
        all.disabled = true;
        window.SW.notify(t("Added: save to keep it"), "info");
        return;
      }
      var one = e.target.closest("[data-allow-one]");
      if (one) {
        if (add(one.dataset.allowOne)) window.SW.notify(t("Added: save to keep it"), "info");
        one.disabled = true;
        return;
      }
      if (e.target.closest("[data-allow-other]") && input) input.focus();
    });
  });
})();
