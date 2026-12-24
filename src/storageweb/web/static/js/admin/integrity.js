// Seguridad → Integridad, «Poner en cuarentena» y «Liberar» una carpeta (admin/settings/integrity.html): al elegir la carpeta, la
// ruta mira en ella al Examinar (path-picker.js lee data-browse y el campo root_key al abrir): las personales se llaman
// todas «home», así que cada opción lleva su raíz y dónde buscar (la carpeta de esa persona).
(function () {
  "use strict";
  window.SW.component("form.integrity-folder-form", function (form, scope) {
    var select = form.querySelector("select[name=place]");
    var root = form.querySelector("input[name=root_key]");
    var path = form.querySelector("input[name=path]");
    if (!select || !root || !path) return;
    function sync() {
      var option = select.options[select.selectedIndex];
      if (!option) return;
      root.value = option.getAttribute("data-root-key") || "";
      path.setAttribute("data-browse", option.getAttribute("data-browse") || "");
    }
    sync();
    scope.on(select, "change", function () { sync(); path.value = ""; });
  });
})();
