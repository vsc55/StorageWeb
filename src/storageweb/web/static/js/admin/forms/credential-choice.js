// Con qué entra: «Una credencial guardada» (Seguridad → Credenciales) o «Escrita aquí», donde se escribe un usuario y
// una contraseña (una ubicación, la cuenta de servicio de un directorio LDAP, el correo SMTP). [data-cred-choice] son
// los dos botones; dentro de su [data-cred-scope], cada parte es un [data-cred-part="saved"|"here"]: la que no se usa
// va desactivada (ni se envía ni se exige: el usuario obligatorio de lo escrito, con una credencial elegida). Que se
// vea o no lo dice el CSS (08-settings-fields.css), también sin JavaScript.
(function () {
  "use strict";

  window.SW.component("[data-cred-choice]", function (choice, scope) {
    var box = choice.closest("[data-cred-scope]") || choice.parentNode;
    var apply = function () {
      var chosen = choice.querySelector("input[type=radio]:checked");
      var mode = chosen ? chosen.value : "here";
      box.querySelectorAll("[data-cred-part]").forEach(function (part) {
        part.disabled = part.getAttribute("data-cred-part") !== mode;
      });
    };
    scope.on(choice, "change", apply);
    apply();
  });
})();
