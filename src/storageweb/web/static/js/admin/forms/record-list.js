// La lista de la izquierda de una ficha (carpetas aparte: ubicaciones, credenciales, personas, grupos): con más de ocho,
// un buscador ([data-record-filter]) que deja a la vista los que casan (su data-fold: el nombre y lo que lo acompaña).
// Dentro de un formulario (personas y grupos), Intro busca en todos, en la vista Lista. La lista larga
// (.record-sub.is-long) se desplaza por su cuenta y, al abrir la página, enseña el abierto.
(function () {
  "use strict";

  window.SW.component("[data-record-filter]", function (input, scope) {
    var box = input.closest(".tabs");
    var none = box.querySelector(".record-sub-none");
    scope.on(input, "input", function () {
      var wanted = window.SW.fold(input.value.trim());
      var shown = 0;
      box.querySelectorAll("[data-fold]").forEach(function (item) {
        var hit = !wanted || window.SW.fold(item.getAttribute("data-fold")).indexOf(wanted) >= 0;
        item.hidden = !hit;
        if (hit) shown += 1;
      });
      if (none) none.hidden = shown > 0;
    });
  });

  window.SW.component(".record-sub.is-long", function (list) {
    var open = list.querySelector(".tab.is-active");
    if (!open || list.scrollHeight <= list.clientHeight) return;
    list.scrollTop = open.offsetTop - list.offsetTop - (list.clientHeight - open.offsetHeight) / 2;
  });
})();
