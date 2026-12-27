// Sugerencias al escribir: input[data-suggest] = la dirección que, con un POST {q}, contesta {items: [{value, label,
// source}]} (una persona: además detail e initials; y more_count, las que no caben) (p. ej. las direcciones de correo de las cuentas y de Entra ID en Sistema → Notificaciones). Lo escrito
// va en el cuerpo, nunca en la URL (quedaría en los registros del proxy y del servidor). El desplegable es el común
// (admin/combo.js): debajo de cada una, su dirección y de dónde sale; escrita una dirección completa, también
// «usar lo escrito tal cual». Elegir una la pone en el campo o, en una lista de etiquetas (admin/tag-list.js, que va
// antes y le pasa su data-suggest), la añade. Con data-suggest-known, solo vale lo que se encuentra (una cuenta): no se ofrece
// usar lo escrito, y es una lista (con su flecha): sin escribir nada salen todas y escribir las filtra;
// la elegida se ve con su avatar, en lugar del campo. Va después de combo.js y tag-list.js.
(function () {
  "use strict";
  var t = window.SW.t;
  var EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

  function wire(input) {
    if (input.swSuggest || input.disabled) return;
    input.swSuggest = true;
    var url = input.dataset.suggest;
    var known = input.dataset.suggestKnown !== undefined;
    var chosen = null;                    // la elegida: al volver a abrir la lista salen todas, no solo ella
    var listing = [];                     // las que salen ahora en la lista
    var answers = {};                     // texto → lo que se encontró: si ya se sabe, sale sin «Buscando…»
    var asked = {};                       // texto → promesa (sin volver a preguntar lo mismo)
    var holder = input.closest(".tags");
    if (!holder) {                        // un campo suelto: el desplegable, pegado a él
      holder = document.createElement("div");
      input.parentNode.insertBefore(holder, input);
      holder.appendChild(input);
    }
    if (known) holder.appendChild(window.SW.icon("chevron-down", "icon-sm combo-arrow"));
    // Elegida de la lista: su ficha en lugar del campo, con «Cambiar»; lo elegido sigue yendo en el campo
    function pickedCard(item) {
      var field = input.closest("label") || holder;
      var card = document.createElement("div");
      card.className = "token-owner " + field.className;
      var face = window.SW.el("span", "avatar avatar-user", item.initials);
      face.setAttribute("aria-hidden", "true");
      var text = document.createElement("span");
      text.append(window.SW.el("strong", null, item.label), window.SW.el("small", "muted", item.detail));
      var change = window.SW.el("button", "btn btn-small", t("Change"));
      change.type = "button";
      change.addEventListener("click", function () { card.remove(); field.hidden = false; input.focus(); });
      card.append(face, text, change);
      field.after(card);
      field.hidden = true;
      change.focus();
    }
    function wanted(query) { return known && query === chosen ? "" : query.trim(); }
    function ask(q) {
      if (!asked[q]) {
        asked[q] = window.SW.fetch(url, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: q })
        }).then(window.SW.json).then(function (data) {
          return (answers[q] = { items: data.items || [], more: data.more_count || 0 });
        }).catch(function () { delete asked[q]; return { items: [], more: 0 }; });
      }
      return asked[q];
    }
    if (known) ask("");                   // la lista entera, ya: al pulsar el campo sale al momento
    window.SW.combo(holder, input, {
      searches: function (query) { return known || query.trim().length >= 2; },
      search: function (query) {
        return ask(wanted(query).toLowerCase());
      },
      taken: function (value) { return input.swHas ? input.swHas(value) : false; },
      render: function (query, found, ui) {
        var q = wanted(query);
        var listed = [];
        found = found || answers[q.toLowerCase()];
        if (known || q.length >= 2) {
          if (!found) ui.note(t("Searching…"));
          else if (!found.items.length) ui.note(t("Nothing found for «%(text)s».", { text: q }));
          else found.items.forEach(function (item, i) {
            if (!i) listing = found.items;
            listed.push(item.value.toLowerCase());
            ui.option(item.value, item.label || item.value, item.detail || item.value + (item.source ? " · " + item.source : ""), "user", q,
                      item.initials ? { avatar: { text: item.initials } } : null);
          });
          if (found && found.more) ui.note(t("And %(num)s more: write more of the name.", { num: found.more }));
        }
        if (!known && EMAIL.test(q) && listed.indexOf(q.toLowerCase()) < 0) {
          ui.section(t("Other"));
          ui.option(q, t("Use «%(text)s» as it is", { text: q }), t("An address written by hand"), "send", "");
        }
      },
      choose: function (value) {
        if (input.swAdd) { input.swAdd(value); return; }
        input.value = chosen = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));     // la barra de guardar
        input.dispatchEvent(new Event("change", { bubbles: true }));
        var item = known && listing.find(function (one) { return one.value === value; });
        if (item) pickedCard(item);
      }
    });
  }

  // Un componente: también los campos que llegan después (una tarjeta renovada, una lista de etiquetas)
  window.SW.component("input[data-suggest]", wire);
})();
