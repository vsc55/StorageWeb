// Entra ID: la tarjeta de Inicio de sesión (el código de dispositivo va en el modal común: admin/device-flow.js).
(function () {
  "use strict";
  // Tarjeta de Entra ID: un secreto recién creado que Microsoft todavía no acepta se vuelve a probar solo (la prueba
  // de la tarjeta, que vuelve a la página con el resultado)
  // (también cuando el resultado llega sin recargar: admin/forms.js renueva esa parte y avisa con «sw:content»)
  // Un componente: el aviso de «se vuelve a comprobar» llega con el resultado (también renovado sin recargar) y su
  // espera se va con él (otro resultado, otra página)
  window.SW.component("#entra-recheck", function (recheck, scope) {
    var again = setTimeout(function () {
      var form = document.getElementById("entra-test-form");
      if (!form || !recheck.isConnected) return;
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }, (parseInt(recheck.dataset.recheck, 10) || 8) * 1000);
    scope.later(function () { clearTimeout(again); });
  });
})();
