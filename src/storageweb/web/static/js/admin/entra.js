// Entra ID: registro con código de dispositivo (consulta periódica).
(function () {
  "use strict";
  var t = window.SW.t;

  // Registro en Entra ID: consulta cada pocos segundos si el administrador ya inició sesión
  var regStatus = document.getElementById("register-status");
  var regForm = document.getElementById("register-poll-form");
  if (regStatus && regForm && window.fetch) {
    var wait = (parseInt(regStatus.dataset.interval, 10) || 5) * 1000;
    var poll = function () {
      window.SW.getJSON(regStatus.dataset.pollUrl, { method: "POST" }).then(function (data) {
        if (data.status === "pending") {
          if (data.interval) wait = data.interval * 1000;
          regStatus.textContent = data.message || t("Waiting for you to sign in…");
          setTimeout(poll, wait);
        } else if (data.status === "complete") {
          regStatus.textContent = t("Signed in. Registering the application in Entra ID…");
          window.location.href = data.redirect;
        } else {
          regStatus.classList.add("is-error");
          regStatus.textContent = data.message;
        }
      }).catch(function () { setTimeout(poll, wait * 2); });
    };
    setTimeout(poll, wait);
  }
  // Tarjeta de Entra ID: un secreto recién creado que Microsoft todavía no acepta se vuelve a probar solo (la prueba
  // de la tarjeta, que vuelve a la página con el resultado)
  var recheck = document.getElementById("entra-recheck");
  var testForm = document.getElementById("entra-test-form");
  if (recheck && testForm) {
    var again = setTimeout(function () { testForm.submit(); }, (parseInt(recheck.dataset.recheck, 10) || 8) * 1000);
    window.SW.onLeave(function () { clearTimeout(again); });     // al irse sin recargar, ya no
  }
})();
