// Formularios de la administración: subir un fichero soltándolo o eligiéndolo.
(function () {
  "use strict";

  // Subir un fichero soltándolo o eligiéndolo ([data-dropzone]: un <label> con su <input type=file form="…">; el logo y
  // las fotos de Apariencia, la lista de contraseñas comunes): se envía su formulario en cuanto hay fichero, así que
  // el botón de enviar de ese formulario ([data-dropzone-submit], el de sin JavaScript) se esconde
  window.SW.component("[data-dropzone]", function (zone, scope) {
    var input = zone.querySelector("input[type=file]");
    if (!input || input.disabled) return;
    var formId = input.getAttribute("form");
    if (formId) {
      document.querySelectorAll("[data-dropzone-submit]").forEach(function (b) {
        if (b.getAttribute("form") === formId) b.hidden = true;
      });
    }
    function send() {
      if (input.files && input.files.length && input.form) input.form.requestSubmit();
    }
    scope.on(input, "change", send);
    scope.on(zone, "dragover", function (e) { e.preventDefault(); zone.classList.add("is-over"); });
    scope.on(zone, "dragleave", function () { zone.classList.remove("is-over"); });
    scope.on(zone, "drop", function (e) {
      e.preventDefault();
      zone.classList.remove("is-over");
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      input.files = e.dataTransfer.files;
      send();
    });
  });
})();
