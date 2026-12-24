// Sugerencias al escribir: input[data-suggest] = la dirección que, con un POST {q}, contesta {items: [{value, label,
// source}]} (p. ej. las direcciones de correo de las cuentas y de Entra ID en Sistema → Notificaciones). Lo escrito
// va en el cuerpo, nunca en la URL (quedaría en los registros del proxy y del servidor). El desplegable es el común
// (admin/combo.js): debajo de cada una, su dirección y de dónde sale; escrita una dirección completa, también
// «usar lo escrito tal cual». Elegir una la pone en el campo o, en una lista de etiquetas (admin/tag-list.js, que va
// antes y le pasa su data-suggest), la añade. Va después de combo.js y tag-list.js.
(function () {
  "use strict";
  var t = window.SW.t;
  var EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

  function wire(input) {
    if (input.swSuggest || input.disabled) return;
    input.swSuggest = true;
    var url = input.dataset.suggest;
    var asked = {};                       // texto → promesa (sin volver a preguntar lo mismo)
    var holder = input.closest(".tags");
    if (!holder) {                        // un campo suelto: el desplegable, pegado a él
      holder = document.createElement("div");
      input.parentNode.insertBefore(holder, input);
      holder.appendChild(input);
    }
    window.SW.combo(holder, input, {
      searches: function (query) { return query.trim().length >= 2; },
      search: function (query) {
        var q = query.trim().toLowerCase();
        if (!asked[q]) {
          asked[q] = window.SW.fetch(url, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: q })
          }).then(window.SW.json).then(function (data) { return data.items || []; })
            .catch(function () { delete asked[q]; return []; });
        }
        return asked[q];
      },
      taken: function (value) { return input.swHas ? input.swHas(value) : false; },
      render: function (query, found, ui) {
        var q = query.trim();
        var listed = [];
        if (q.length >= 2) {
          if (!found) ui.note(t("Searching…"));
          else if (!found.length) ui.note(t("Nothing found for «%(text)s».", { text: q }));
          else found.forEach(function (item) {
            listed.push(item.value.toLowerCase());
            ui.option(item.value, item.label || item.value, item.value + (item.source ? " · " + item.source : ""), "user", q);
          });
        }
        if (EMAIL.test(q) && listed.indexOf(q.toLowerCase()) < 0) {
          ui.section(t("Other"));
          ui.option(q, t("Use «%(text)s» as it is", { text: q }), t("An address written by hand"), "send", "");
        }
      },
      choose: function (value) {
        if (input.swAdd) { input.swAdd(value); return; }
        input.value = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));     // la barra de guardar
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
  }

  // Un componente: también los campos que llegan después (una tarjeta renovada, una lista de etiquetas)
  window.SW.component("input[data-suggest]", wire);
})();
