// Seguridad → Vulnerabilidades, pestaña Ahora: «Qué ha pasado» (los botones dejan solo un grupo de hechos:
// vulnerabilidades, actualizaciones, versiones nuevas). Los gráficos pequeños, su altura (data-height), la pone common.js.
(function () {
  "use strict";

  // «Qué ha pasado»: los botones dejan solo un grupo de hechos (vulnerabilidades, actualizaciones, versiones nuevas)
  window.SW.component(".adv-events", function (box, scope) {
    scope.on(box, "click", function (e) {
      var b = e.target.closest("[data-adv-events]");
      if (!b) return;
      box.querySelectorAll("[data-adv-events]").forEach(function (x) {
        var on = x === b;
        x.classList.toggle("is-active", on);
        x.setAttribute("aria-pressed", on ? "true" : "false");
      });
      filter();
    });
    // Lo que entra al ponerse al día sola (patch.js), con el grupo que se está viendo
    scope.on(document, "sw:content", function (e) { if (e.detail && e.detail.contains(box)) filter(); });
    function filter() {
      var active = box.querySelector("[data-adv-events].is-active");
      var group = active ? active.getAttribute("data-adv-events") : "";
      var shown = 0;
      // Por días (la cronología común, admin/settings/_timeline.html): un día sin nada de ese grupo no deja su título
      box.querySelectorAll(".timeline-group").forEach(function (day) {
        var here = 0;
        day.querySelectorAll("li[data-group]").forEach(function (li) {
          li.hidden = !!group && li.getAttribute("data-group") !== group;
          if (!li.hidden) here += 1;
        });
        day.hidden = !here;
        shown += here;
      });
      var none = box.querySelector(".adv-events-none");
      if (none) none.hidden = shown > 0;
    }
  });
})();
