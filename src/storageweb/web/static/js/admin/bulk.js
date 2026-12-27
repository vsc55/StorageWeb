// Selección múltiple y acciones en bloque (usuarios, sesiones). La barra (#bulk-form; con data-bulk-hide, solo a la vista
// con algo elegido; su [data-bulk-clear] quita la selección) es un componente
// (SW.component): las casillas de las filas se buscan cada vez y sus escuchas van delegadas en document (las filas
// pueden cambiar sin recargar la página: recargar, otra página de la tabla, ordenar), y se quitan cuando la barra se va.
(function () {
  "use strict";
  var t = window.SW.t;

  window.SW.component("#bulk-form", function (bulk) {
    var label = bulk.querySelector("#bulk-count");
    var labelText = label ? label.textContent : "";
    var checks = function () { return document.querySelectorAll(".bulk-check"); };
    var refresh = function () {
      var all = document.getElementById("bulk-all");
      var count = document.querySelectorAll(".bulk-check:checked").length;
      bulk.classList.toggle("has-selection", count > 0);
      if (bulk.hasAttribute("data-bulk-hide")) bulk.hidden = !count;
      var said = count ? t("%(count)s selected:", { count: count }) : labelText;
      if (label && label.textContent !== said) label.textContent = said;
      if (all) all.checked = count > 0 && count === checks().length;
    };
    var onChange = function (e) {
      if (e.target.id === "bulk-all") checks().forEach(function (c) { c.checked = e.target.checked; });
      if (e.target.id === "bulk-all" || (e.target.classList && e.target.classList.contains("bulk-check"))) refresh();
    };
    document.addEventListener("change", onChange);
    document.addEventListener("sw:content", refresh);        // filas nuevas: lo elegido de las que se fueron no cuenta
    var clear = bulk.querySelector("[data-bulk-clear]");
    if (clear) {
      clear.hidden = false;
      clear.addEventListener("click", function () { checks().forEach(function (c) { c.checked = false; }); refresh(); });
    }
    var action = bulk.querySelector("#bulk-action");
    var group = bulk.querySelector("#bulk-group");
    if (action && group) {
      var syncGroup = function () { group.hidden = action.value !== "add_group"; group.required = !group.hidden; };
      action.addEventListener("change", syncGroup);
      syncGroup();
    }
    refresh();
    return function () {
      document.removeEventListener("change", onChange);
      document.removeEventListener("sw:content", refresh);
    };
  });
})();
