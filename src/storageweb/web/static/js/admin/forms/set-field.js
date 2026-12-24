// Formularios de la administración: un botón que pone un valor en un campo.
(function () {
  "use strict";
  var t = window.SW.t;

  // Un botón que pone un valor en un campo del mismo formulario, como si se hubiera escrito (la barra de guardar lo
  // ve; se aplica al guardar): <button type="button" data-set-field="nombre" data-set-value="2"> (Red y HTTPS → Comprobar:
  // «Usar 2» en los proxies encadenados). Un campo bloqueado (config.json o el entorno) no se toca. Con data-set-add, lo
  // añade a una lista de etiquetas (admin/tag-list.js) en vez de cambiarla entera: «Añadir 10.0.0.2» en los de confianza.
  // Con data-set-pressed es un atajo de varios (Apariencia → Carpetas: 100 · 500 · 1000 de una vez): queda marcado el que
  // coincide con lo de ahora, y se puede volver a pulsar
  window.SW.component("[data-set-field]", function (button, scope) {
    var pressed = button.hasAttribute("data-set-pressed");
    if (pressed) {
      var owner = button.closest("form");
      var watched = owner && owner.elements[button.dataset.setField];
      if (!watched) return;
      var mark = function () { button.setAttribute("aria-pressed", watched.value === button.dataset.setValue ? "true" : "false"); };
      scope.on(watched, "input", mark);
      scope.on(watched, "change", mark);
      scope.on(owner, "reset", function () { setTimeout(mark, 0); });
      mark();
    }
    scope.on(button, "click", function () {
      var form = button.closest("form");
      var field = form && form.elements[button.dataset.setField];
      if (!field || field.disabled) return;
      if (button.hasAttribute("data-set-add")) {
        var tags = field.nextElementSibling;
        var input = tags && tags.querySelector(".tags-input");
        if (input && input.swAdd) input.swAdd(button.dataset.setValue);
        else field.value = field.value ? field.value + ", " + button.dataset.setValue : button.dataset.setValue;
      }
      // Una casilla (un sí/no de un proveedor: su ↺ al de serie): «true»/«false»
      else if (field.type === "checkbox") field.checked = button.dataset.setValue === "true";
      else field.value = button.dataset.setValue;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
      if (pressed) return;
      button.disabled = true;
      window.SW.notify(t("Changed: save to keep it"), "info");
    });
  });
})();
