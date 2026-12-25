// Formularios de la administración y el buzón de un enlace: subir un fichero soltándolo o eligiéndolo.
(function () {
  "use strict";

  // Subir un fichero soltándolo o eligiéndolo ([data-dropzone]: un <label> con su <input type=file form="…">; el logo y
  // las fotos de Apariencia, la lista de contraseñas comunes): se envía su formulario en cuanto hay fichero, así que
  // el botón de enviar de ese formulario ([data-dropzone-submit], el de sin JavaScript) se esconde. Con
  // data-dropzone="keep" no se envía (los metadatos de un proveedor SAML, que van con «Añadir»; los archivos del
  // buzón de un enlace, con «Enviar»): sus nombres quedan a la vista en [data-file-name]
  window.SW.component("[data-dropzone]", function (zone, scope) {
    var input = zone.querySelector("input[type=file]");
    if (!input || input.disabled) return;
    var formId = input.getAttribute("form");
    var keep = zone.dataset.dropzone === "keep";
    var name = zone.querySelector("[data-file-name]");
    var empty = name ? name.textContent : "";
    if (formId && !keep) {
      document.querySelectorAll("[data-dropzone-submit]").forEach(function (b) {
        if (b.getAttribute("form") === formId) b.hidden = true;
      });
    }
    function chosen() {
      var file = input.files && input.files[0];
      if (!keep) { if (file && input.form) input.form.requestSubmit(); return; }
      if (name) name.textContent = Array.from(input.files || []).map(function (f) { return f.name; }).join(", ") || empty;
      zone.classList.toggle("has-file", !!file);
    }
    scope.on(input, "change", chosen);
    scope.on(zone, "dragover", function (e) { e.preventDefault(); zone.classList.add("is-over"); });
    scope.on(zone, "dragleave", function () { zone.classList.remove("is-over"); });
    scope.on(zone, "drop", function (e) {
      e.preventDefault();
      zone.classList.remove("is-over");
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      input.files = e.dataTransfer.files;
      chosen();
    });
  });
})();
