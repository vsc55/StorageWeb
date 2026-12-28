// Sistema → Monitorización, pestaña Acceso:
// - «Añadir <tu dirección>» ([data-mon-add]): la pone en la lista de redes que pueden leer las métricas (la de etiquetas
//   de admin/tag-list.js, como si se escribiera y se pulsara Intro; queda sin guardar). El botón no sale mientras ya
//   está en la lista (también tras quitarla o tras «Descartar»: se mira en cada clic de la página).
// - «Escribir uno a mano» ([data-mon-by-hand]): enseña u oculta el campo del token debajo de los botones (sin
//   JavaScript está siempre a la vista). Empieza abierto si el campo tiene un error o algo escrito (un borrador).
(function () {
  "use strict";

  window.SW.component("[data-mon-add]", function (button, scope) {
    var source = document.querySelector('[name="metrics_allowed_networks"]');
    if (!source) return;
    var ip = button.dataset.monAdd;
    function listed() {
      return source.value.split(/[,\n]/).some(function (x) {
        x = x.trim();
        return x === ip || x === ip + "/32" || x === ip + "/128";
      });
    }
    function refresh() { button.hidden = listed(); }
    scope.on(button, "click", function () {
      var tags = source.nextElementSibling;
      var input = tags && tags.querySelector(".tags-input");
      if (input && input.swAdd) input.swAdd(ip);
      refresh();
    });
    // Quitar una etiqueta, Descartar…: después de cualquier clic, mirarlo otra vez
    scope.on(document, "click", function () { window.setTimeout(refresh, 0); });
    refresh();
  });

  window.SW.component("[data-mon-by-hand]", function (button, scope) {
    var field = document.getElementById(button.getAttribute("aria-controls"));
    if (!field) return;
    var input = field.querySelector("input");
    function show(open) {
      field.hidden = !open;
      button.setAttribute("aria-expanded", open ? "true" : "false");
    }
    show(button.getAttribute("aria-expanded") === "true" || !!(input && input.value));
    scope.on(button, "click", function () {
      var open = field.hidden;
      show(open);
      if (open && input) input.focus();
    });
  });
})();
