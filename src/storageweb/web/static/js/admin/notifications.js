// Sistema → Notificaciones: la comprobación de Microsoft 365 que se repite sola con un secreto recién creado y Telegram
// (añadir a «Chats» uno de los encontrados). El código de dispositivo va en el modal común (admin/device-flow.js).
(function () {
  "use strict";
  // Un secreto recién creado que Microsoft aún no acepta: se vuelve a comprobar solo, como en la tarjeta de Entra ID
  // (también cuando el resultado llega sin recargar: admin/forms.js renueva esa parte y avisa con «sw:content»)
  // Un componente: el aviso de «se vuelve a comprobar» llega con el resultado (también renovado sin recargar) y su
  // espera se va con él (otro resultado, otra página)
  window.SW.component("#m365-recheck", function (recheck, scope) {
    var again = setTimeout(function () {
      var form = document.getElementById("m365-check-form");
      if (!form || !recheck.isConnected) return;
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }, (parseInt(recheck.dataset.recheck, 10) || 8) * 1000);
    scope.later(function () { clearTimeout(again); });
  });

  // Modo cuenta, paso 1: la tarjeta elegida es un ajuste (se guarda con el formulario); el botón de la aplicación
  // propia ([data-choice-action]: registrarla) se activa con ella elegida. También al llegar sin recargar
  function choice(card) {
    var radio = card.querySelector("input[type=radio]");
    var action = card.querySelector("[data-choice-action]");
    if (radio && action) action.disabled = !radio.checked;
  }
  window.SW.component(".notify-choice", choice);
  window.SW.pageOn(document, "change", function (e) {
    if (e.target.name === "email_signin_app") document.querySelectorAll(".notify-choice").forEach(choice);
  });

  // Añadir un chat encontrado (delegado: la lista llega sin recargar, admin/forms.js)
  window.SW.pageOn(document, "click", function (e) {
    var button = e.target.closest && e.target.closest(".js-add-chat");
    var chats = document.getElementById("telegram-chats");
    if (!button || !chats) return;
    var have = chats.value.split(/[\s,;]+/).map(function (x) { return x.trim(); }).filter(Boolean);
    if (have.indexOf(button.dataset.chat) < 0) have.push(button.dataset.chat);
    chats.value = have.join(", ");
    chats.dispatchEvent(new Event("input", { bubbles: true }));     // la barra de guardar ve el cambio
    if (chats.swRenderTags) chats.swRenderTags();                 // la etiqueta nueva (admin/tag-list.js)
    // En su lugar, que ya está (sin guardar todavía)
    button.replaceWith(window.SW.el("span", "small muted", window.SW.t("Added: save to keep it")));
  });
})();
