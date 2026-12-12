// Conectar una aplicación (/connect/<cliente>): al permitir, vuelve a la aplicación sola (vscode://…; data-auto).
// Si el navegador no la abre sin un clic, queda el botón. Al cancelar no vuelve sola: queda solo el botón.
"use strict";
(function () {
  var link = document.getElementById("connect-return");
  if (link && link.getAttribute("data-auto") === "1") {
    window.location.href = link.href;
  }
})();
