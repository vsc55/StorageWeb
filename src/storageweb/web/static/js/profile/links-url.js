// Mi perfil → Enlaces para compartir: el icono de enlace de cada fila (button[data-link-url]) abre una ventana con la
// dirección del enlace y Copiar (lo que había antes en la tabla, que ocupaba media fila). Lo de dentro lo pinta el
// servidor en un <template> por fila (profile/profile.html), con su id en data-link-url; aquí solo se abre
(function () {
  "use strict";
  var t = window.SW.t;

  window.SW.component("table[data-link-urls]", function (table, scope) {
    scope.on(table, "click", function (e) {
      var button = e.target.closest("button[data-link-url]");
      var source = button && document.getElementById(button.dataset.linkUrl);
      if (!source) return;
      e.preventDefault();
      var box = window.SW.el("div", "links-url-box");
      box.appendChild(source.content.cloneNode(true));
      var title = box.querySelector(".sw-modal-title");
      if (title) title.id = "links-url-title";
      var actions = window.SW.el("div", "sw-modal-actions");
      var close = window.SW.el("button", "btn", t("Close"));
      close.type = "button";
      close.setAttribute("data-close", "");
      actions.appendChild(close);
      box.appendChild(actions);
      window.SW.dialog({ cls: "is-wide links-url-modal", label: "links-url-title", content: box,
                         focus: button, open: true });
      var input = box.querySelector("input[readonly]");
      if (input) { input.focus(); input.select(); }
    });
  });
})();
