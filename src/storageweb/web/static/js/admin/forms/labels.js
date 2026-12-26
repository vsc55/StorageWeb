// Formularios de la administración: el <label> de cada campo con ⓘ y ↺ (de qué control es su nombre).
(function () {
  "use strict";

  // Un <label> sin «for» se asocia con su primer control, y ⓘ y ↺ (la macro origin, en la línea del título) van antes
  // que el campo: el label sería de ese botón (pulsar el nombre lo dispararía y el campo se quedaría sin nombre).
  // Se le dice cuál es su campo y el campo toma de nombre el título, sin los botones
  var labelSeq = 0;
  window.SW.component("label .mod-actions", function (actions) {
    var label = actions.closest("label");
    if (!label || label.htmlFor) return;
    // Un sí/no (fila con interruptor, css/admin/08-settings-fields.css): las plantillas lo escriben con el texto suelto o en un
    // <span> con la ayuda dentro; se deja siempre igual —el texto y la ayuda en un bloque y ⓘ ↺ en su hueco, antes del
    // interruptor— para que no queden a media fila ni bajen de línea
    if (label.matches("label.check") && label.querySelector(":scope > input[type=checkbox]:is([data-field], [data-mirror])")) {
      var text = label.querySelector(":scope > span:not(.mod-actions):not(.mod-bar):not(.sr-only):not(.field-anchor)");
      if (!text) {
        text = window.SW.el("span");
        Array.prototype.slice.call(label.childNodes).forEach(function (node) {
          if (node.nodeType === 1 && node.matches("input, .mod-actions, .mod-bar, .sr-only, .field-anchor")) return;
          text.appendChild(node);
        });
        label.appendChild(text);
      }
      text.classList.add("check-text");
      label.appendChild(actions);
    }
    var control = Array.prototype.filter.call(label.querySelectorAll("input, select, textarea"), function (el) {
      return !el.closest(".mod-actions") && el.type !== "hidden";
    })[0];
    if (!control) return;
    if (!control.id) control.id = "sw-field-" + (++labelSeq);
    label.htmlFor = control.id;
    var row = actions.closest(".label-row") || actions.parentNode;
    if (!control.hasAttribute("aria-label") && !control.hasAttribute("aria-labelledby")) {
      var copy = row.cloneNode(true);
      copy.querySelectorAll(".mod-actions, .sr-only, small").forEach(function (el) { el.remove(); });
      var name = copy.textContent.replace(/\s+/g, " ").trim();
      if (name) control.setAttribute("aria-label", name);
    }
  });
})();
