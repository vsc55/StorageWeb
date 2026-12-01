// El alta de grupo (input[data-directory-input], «Grupo externo»): buscar el grupo por su nombre en el directorio del
// origen elegido (input[name=source]:checked[data-directory-search]: Entra ID u otro con directorio) y elegirlo. El
// desplegable es el común (admin/combo.js); elegir uno pone su identificador (Object ID…) y rellena lo que esté
// vacío: el nombre que se ve, la descripción y el identificador de StorageWeb (el que propone el servidor a partir
// del nombre). Lo buscado va en el cuerpo de un POST, nunca en la URL. El formulario también llega sin recargar (los
// paneles de Grupos, admin/panels.js): se prepara al llegar (un componente).
(function () {
  "use strict";
  if (!window.fetch || !window.SW.combo) return;
  var t = window.SW.t;
  var GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  function wire(input) {
    if (input.swDirectory) return;
    input.swDirectory = true;
    var form = input.form || document;
    var known = {};                       // id (en minúsculas) → grupo ({name, description, suggested_name})
    var asked = {};                       // dirección + texto → promesa
    function url() {
      var checked = form.querySelector("input[name=source]:checked");
      return checked ? checked.getAttribute("data-directory-search") : null;
    }
    function searchable(query) {
      var q = query.trim();
      return Boolean(url()) && q.length >= 2 && !GUID.test(q);
    }
    function fill(field, value) {
      var el = form.querySelector("input[name=" + field + "]");
      if (el && !el.value && value) {
        el.value = value;
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    var holder = document.createElement("div");
    input.parentNode.insertBefore(holder, input);
    holder.appendChild(input);
    window.SW.combo(holder, input, {
      searches: searchable,
      search: function (query) {
        var address = url();
        var q = query.trim();
        var key = address + "\n" + q.toLowerCase();
        if (!asked[key]) {
          asked[key] = window.SW.getJSON(address, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: q })
          }).then(function (data) {
            return { groups: data.groups || [], readable: data.readable !== false };
          }).catch(function () { delete asked[key]; return { groups: [], readable: false }; });
        }
        return asked[key];
      },
      render: function (query, found, ui) {
        var q = query.trim();
        if (!searchable(query)) return;
        if (!found) ui.note(t("Searching…"));
        else if (!found.readable) ui.note(t("The directory cannot be read: type the Object ID."));
        else if (!found.groups.length) ui.note(t("No group starts with «%(text)s».", { text: q }));
        else found.groups.forEach(function (g) {
          known[String(g.id).toLowerCase()] = g;
          ui.option(g.id, g.name, g.id, "users", q);
        });
      },
      choose: function (id) {
        input.value = id;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        var group = known[String(id).toLowerCase()];
        if (!group) return;
        fill("label", group.name);
        fill("description", group.description);
        fill("name", group.suggested_name);
      }
    });
  }

  // Un componente: también el formulario que llega sin recargar (los paneles de Grupos)
  window.SW.component("input[data-directory-input]", wire);
})();
