// El menú de la zona (admin/_layout.html): «‹» lo pliega a icono y nombre corto (~90 px) y lo despliega otra vez. Al
// momento en la página y se guarda en la cuenta (POST admin.zone_nav), para todas las zonas y la próxima vez: la
// página llega ya plegada desde el servidor (sin parpadeo)
(function () {
  "use strict";
  if (!window.SW) return;
  window.SW.component("[data-zone-fold]", function (button, scope) {
    scope.on(button, "click", function () {
      var layout = button.closest(".zone-layout");
      if (!layout) return;
      var folded = !layout.classList.contains("is-folded");
      layout.classList.toggle("is-folded", folded);
      button.setAttribute("aria-expanded", folded ? "false" : "true");
      button.title = folded ? button.dataset.labelUnfold : button.dataset.labelFold;
      button.setAttribute("aria-label", button.title);
      window.SW.fetch(button.dataset.zoneFold, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ folded: folded }),
      }).catch(function () { /* sin red: se queda así en esta página */ });
    });
  });
})();
