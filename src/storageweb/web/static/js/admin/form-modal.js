// Un formulario con su propia página, en una ventana, sin salir de donde se está: la contraseña de otra cuenta (Personas →
// Usuarios), la caducidad de un token o uno nuevo (Sesiones y tokens).
// Los enlaces llevan data-form-modal: el formulario se pide al servidor (?fragment=form, el mismo que la página) y se
// envía pidiendo JSON; si algo no vale, el error sale dentro (.js-form-error) y la ventana sigue abierta. Si va bien, se
// cierra, sale su aviso y se renuevan las partes de data-form-swap; si la respuesta trae ``html`` (un secreto que se enseña una
// vez), sale en la ventana y se renuevan al cerrarla. Sin JavaScript (o si no se puede pedir el formulario), el
// enlace lleva a la página de siempre.
(function () {
  "use strict";

  var t = window.SW.t;

  // En la fase de captura: antes que admin/panels.js, que cargaría el enlace en el panel
  window.SW.pageOn(document, "click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var link = e.target.closest && e.target.closest("a[data-form-modal]");
    if (!link) return;
    e.preventDefault();
    e.stopPropagation();
    var url = new URL(link.href, location.href);
    url.searchParams.set("fragment", "form");
    window.SW.page(url.href)
      .then(window.SW.text)
      .then(function (html) { open(html, link); })
      .catch(function () { location.href = link.href; });
  }, true);

  function open(html, link) {
    var swap = link.dataset.formSwap;          // se lee ya: la fila del enlace puede renovarse con la ventana abierta
    var saved = false;
    var modal = window.SW.dialog({
      cls: "is-wide form-modal", html: html, focus: link, open: false,
      onClose: function () { if (saved && swap) window.SW.swapAfterAction(swap); }
    });
    var dialog = modal.dialog, close = modal.close;
    var form = dialog.querySelector("form");
    if (!form) { close(); location.href = link.href; return; }
    var error = dialog.querySelector(".js-form-error");
    var submit = form.querySelector("[type=submit]");
    var first = form.querySelector("[autofocus]") || submit;
    function name() {
      dialog.classList.toggle("is-large", !!dialog.querySelector("[data-modal-large]"));   // dos columnas: la ancha
      var title = dialog.querySelector(".sw-modal-title");
      if (title) { title.id = "form-modal-title"; dialog.setAttribute("aria-labelledby", title.id); }
    }
    name();
    var note = form.querySelector("textarea[maxlength]");
    if (note) note.after(window.SW.charsLeft(note));
    // El usuario que saldrá del nombre de una cuenta de servicio, mientras se escribe (core/accounts.create_service_account)
    var username = form.querySelector("[data-slug-of]");
    if (username) {
      var from = form.elements[username.dataset.slugOf];
      from.addEventListener("input", function () { username.textContent = window.SW.slug(from.value, 60); });
    }

    function start() {
      if (!dialog.open) dialog.showModal();
      first.focus();
    }
    function fail(message) {
      error.textContent = message;
      error.hidden = false;
      submit.disabled = false;
      start();
    }
    function show(html) {
      var tpl = document.createElement("template");
      tpl.innerHTML = html;
      form.replaceWith(tpl.content);
      window.SW.wire(dialog);
      name();
      dialog.querySelector("[data-copy], [data-close]").focus();
    }
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      submit.disabled = true;
      error.hidden = true;
      window.SW.fetch(form.action, { method: "POST", body: new FormData(form) })
        .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); })
        .then(function (res) {
          if (!res.ok) { fail(res.data.error || t("Network error.")); return; }
          saved = true;
          if (res.data.html) { show(res.data.html); return; }
          close();
          window.SW.notify(res.data.message, "ok");
        })
        .catch(function () { fail(t("Network error.")); });
    });
    start();
  }
})();
