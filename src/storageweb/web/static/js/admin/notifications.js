// Sistema → Notificaciones: el modo cuenta del correo por Microsoft 365 y Telegram (añadir a «Chats» uno de los
// encontrados). La prueba que se repite sola con un secreto recién creado
// y el código de dispositivo, en el común: admin/device-flow.js.
(function () {
  "use strict";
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
