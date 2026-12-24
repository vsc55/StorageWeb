// Mi perfil → Notificaciones: vincular Telegram. Mientras la persona pulsa «Iniciar» en el bot (otra pestaña o su
// teléfono), la página pregunta cada pocos segundos si Telegram ya lo ha visto (#telegram-wait, data-poll-url) y, cuando
// sí, se pone al día sin recargar entera. Deja de preguntar al irse o cuando el código caduca. Un componente: la
// espera que llega sin recargar también pregunta, y la que se va deja de hacerlo.
(function () {
  "use strict";
  window.SW.component("#telegram-wait", function (wait, scope) {
  if (!wait.dataset.pollUrl || !window.fetch) return;
  var timer = null;
  var ask = function () {
    window.SW.fetch(wait.dataset.pollUrl, { method: "POST" }).then(window.SW.json).then(function (data) {
      if (!wait.isConnected) return;                 // ya no está (otra página, o la parte se renovó)
      if (data.state === "pending") { timer = setTimeout(ask, 3000); return; }
      // Vinculado, caducado o un error: la página, con lo que haya (y su aviso)
      if (window.SW.nav && window.SW.nav.reload) window.SW.nav.reload(); else location.reload();
    }).catch(function () { if (wait.isConnected) timer = setTimeout(ask, 6000); });
  };
  timer = setTimeout(ask, 3000);
  scope.later(function () { clearTimeout(timer); timer = null; });
  });
})();
