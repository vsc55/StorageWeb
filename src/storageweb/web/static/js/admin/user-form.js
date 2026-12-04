// Ficha de usuario: la contraseña solo aplica a usuarios locales (alta). La barra «Cambios sin guardar» de la ficha es
// la común de las fichas (form[data-record], admin/forms.js).
(function () {
  "use strict";

  // Formulario de usuario nuevo: la contraseña solo aplica a usuarios locales
  window.SW.component("#source-select", function (source) {
    var pwdField = document.querySelector(".js-local-only");
    var pwdInputs = pwdField ? pwdField.querySelectorAll("input[type=password], input[data-password-new], input[data-password-repeat]") : [];
    var sync = function () {
      var isLocal = source.value === "local";
      if (!pwdField) return;
      pwdField.hidden = !isLocal;
      pwdInputs.forEach(function (input) {
        input.required = isLocal;
        if (!isLocal) input.value = "";
      });
    };
    source.addEventListener("change", sync);
    sync();
  });
})();
