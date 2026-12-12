// Formularios de la administración: un botón que pone un valor en un campo.
(function () {
  "use strict";
  var t = window.SW.t;

  // Un botón que pone un valor en un campo del mismo formulario, como si se hubiera escrito (la barra de guardar lo
  // ve; se aplica al guardar): <button type="button" data-set-field="nombre" data-set-value="2"> (Red y HTTPS → Comprobar:
  // «Usar 2» en los proxies encadenados). Un campo bloqueado (config.json o el entorno) no se toca
  window.SW.component("[data-set-field]", function (button, scope) {
    scope.on(button, "click", function () {
      var form = button.closest("form");
      var field = form && form.elements[button.dataset.setField];
      if (!field || field.disabled) return;
      // Una casilla (un sí/no de un proveedor: su ↺ al de serie): «true»/«false»
      if (field.type === "checkbox") field.checked = button.dataset.setValue === "true";
      else field.value = button.dataset.setValue;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
      button.disabled = true;
      window.SW.notify(t("Changed: save to keep it"), "info");
    });
  });
})();
