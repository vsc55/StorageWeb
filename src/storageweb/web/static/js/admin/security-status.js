// Seguridad → Estado de la seguridad: la barra que reparte las comprobaciones (a corregir, a revisar, para saber, bien)
// en proporción; cuántas de cada una vienen en data-grow (la CSP no deja «style=» en el HTML)
(function () {
  "use strict";
  window.SW.component(".sec-share", function (bar) {
    bar.querySelectorAll("[data-grow]").forEach(function (part) {
      part.style.flexGrow = String(Math.max(0, parseInt(part.getAttribute("data-grow"), 10) || 0));
    });
  });
})();
