// El inicio de sesión con Microsoft (código de dispositivo) en un modal, sin recargar la página: los formularios con
// data-device-flow (registrar, renovar, reparar, dar permisos, iniciar sesión con la cuenta) se envían por fetch y el
// servidor devuelve el modal, que se abre aquí; pregunta cada pocos segundos si ya se inició sesión y, al terminar, va
// adonde diga el servidor (la página, ya con lo nuevo y el aviso). Cancelar o Esc lo cancelan en el servidor y lo
// cierran sin recargar. Lo usan Entra ID del inicio de sesión y el correo de las notificaciones
// (admin/settings/_device_flow.html, web/views/settings/device_flow.py).
(function () {
  "use strict";
  var t = window.SW.t;
  var timer = null;
  // La prueba de después, mientras algo se activa (un secreto, un permiso: Microsoft tarda unos minutos), cada 10 s
  // durante 3 minutos; luego sigue la página sola
  var RECHECK_SECONDS = 10, RECHECK_TRIES = 18;
  var ticker = null;        // la cuenta atrás hasta la siguiente comprobación (junto a Cerrar)

  function go(url) { if (window.SW.nav) window.SW.nav.go(url); else window.location.href = url; }

  function close(dialog) {
    clearTimeout(timer);
    clearInterval(ticker);
    if (dialog.open) dialog.close();
    dialog.remove();
  }

  function cancel(dialog) {
    var form = dialog.querySelector("form[data-device-cancel]");
    clearTimeout(timer);
    window.SW.fetch(form.action, { method: "POST", body: new FormData(form) })
      .then(function () { close(dialog); })
      .catch(function () { form.submit(); });
  }

  function start(dialog) {
    if (dialog.open) dialog.close();            // sin JavaScript se ve abierto; con él, como modal (con su fondo)
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
    var status = dialog.querySelector("#device-flow-status");
    dialog.addEventListener("cancel", function (e) { e.preventDefault(); cancel(dialog); });   // Esc
    dialog.querySelector("form[data-device-cancel]").addEventListener("submit", function (e) {
      e.preventDefault();
      cancel(dialog);
    });
    var wait = (parseInt(dialog.dataset.interval, 10) || 5) * 1000;
    var poll = function () {
      window.SW.getJSON(dialog.dataset.pollUrl, { method: "POST" }).then(function (data) {
        if (data.state === "pending") {
          if (data.interval) wait = data.interval * 1000;
          status.textContent = data.message || t("Waiting for you to sign in…");
          timer = setTimeout(poll, wait);
          return;
        }
        done(dialog, data);      // lo hecho, o lo que falló (un error, el código caducado): en el modal, nunca cerrarlo sin más
      }).catch(function () { timer = setTimeout(poll, wait * 2); });
    };
    clearTimeout(timer);
    timer = setTimeout(poll, wait);
  }

  // Al terminar: lo que se hizo y la comprobación de después (o, si no fue bien, por qué), en el mismo modal, que se
  // queda abierto hasta Cerrar (entonces la página se pone al día con lo nuevo, sin recargarla entera)
  function checkList(items) {
    var ul = window.SW.el("ul", "check-list");
    items.forEach(function (item) {
      var kind = item.ok ? "ok" : (item.ok === false ? "fail" : (item.pending ? "pending" : "unknown"));
      var li = window.SW.el("li", kind);
      li.appendChild(window.SW.el("span", "", item.ok ? "✓" : (item.ok === false ? "✕" : (item.pending ? "…" : "–"))));
      li.appendChild(window.SW.el("span", "", item.message));
      ul.appendChild(li);
    });
    return ul;
  }

  function done(dialog, data) {
    clearTimeout(timer);
    var body = dialog.querySelector(".sw-modal-body");
    var actions = body.querySelector(".sw-modal-actions");
    body.replaceChildren(body.querySelector(".sw-modal-head"));
    var steps = data.steps || [];
    // En rojo solo si falló lo que se hizo; lo que encuentre la prueba de después (p. ej. sin remitente) va en su lista
    var failed = data.state !== "done" || steps.some(function (i) { return i.ok === false; });
    dialog.classList.add(failed ? "is-danger" : "is-ok");
    var note = window.SW.el("p", "register-status" + (failed ? " is-bad" : ""), data.message || "");
    note.setAttribute("role", failed ? "alert" : "status");
    body.appendChild(note);
    if (steps.length) {
      body.appendChild(window.SW.el("p", "device-done-title", t("What was done")));
      body.appendChild(checkList(steps));
    }
    var countdown = window.SW.el("span", "muted small device-countdown", "");   // junto a Cerrar
    if (data.checks && data.checks.length) {
      body.appendChild(window.SW.el("p", "device-done-title", t("Connection test")));
      var list = checkList(data.checks);
      body.appendChild(list);
      var pendingNote = window.SW.el("p", "muted small", "");
      body.appendChild(pendingNote);
      // Un secreto o un permiso recién creados tardan en llegar a Microsoft: mientras algo siga «activándose», la
      // prueba se repite aquí mismo cada pocos segundos (data.recheck), unas cuantas veces
      var tries = 0;
      var again = function (checks) {
        var pending = checks.some(function (i) { return i.pending; });
        var more = Boolean(data.recheck) && tries < RECHECK_TRIES;
        pendingNote.textContent = !pending ? "" : more ? t("What is still being applied is checked again in a few seconds…")
          : t("What is still being applied is checked again by itself on the page.");
        clearInterval(ticker);
        countdown.textContent = "";
        if (!pending || !more) return;
        tries++;
        // Cuánto falta para la siguiente, segundo a segundo (que se vea que sigue), y «Comprobando…» mientras pregunta
        var left = RECHECK_SECONDS;
        var show = function () { countdown.textContent = t("Next check in %(num)s s…", { num: left }); };
        show();
        ticker = setInterval(function () { left = Math.max(left - 1, 1); show(); }, 1000);
        timer = setTimeout(function () {
          clearInterval(ticker);
          countdown.textContent = t("Checking…");
          window.SW.fetch(data.recheck, { method: "POST" }).then(window.SW.json).then(function (answer) {
            if (!dialog.isConnected || !answer.checks) return;
            var fresh = checkList(answer.checks);
            list.replaceWith(fresh);
            list = fresh;
            again(answer.checks);
          }).catch(function () {
            countdown.textContent = "";
            pendingNote.textContent = t("What is still being applied is checked again by itself on the page.");
          });
        }, RECHECK_SECONDS * 1000);
      };
      again(data.checks);
    }
    actions.textContent = "";
    body.appendChild(actions);
    countdown.classList.add("is-start");
    var closeButton = window.SW.el("button", "btn", t("Close"));
    closeButton.type = "button";
    actions.appendChild(countdown);
    actions.appendChild(closeButton);
    // Al cerrar: si el servidor dice qué partes cambiaron (renovar, reparar…) y es esta misma página, solo esas, sin
    // volver a montarla; si no, la página adonde vuelve
    var samePage = data.redirect && data.redirect.split("#")[0] === window.location.pathname + window.location.search;
    var finish = function () {
      close(dialog);
      if (data.swap && samePage && window.SW.swapParts) window.SW.swapParts(data.swap);
      else go(data.redirect || window.location.href);
    };
    closeButton.addEventListener("click", finish);
    dialog.addEventListener("cancel", function (e) { e.preventDefault(); e.stopImmediatePropagation(); finish(); }, true);
    closeButton.focus();
  }

  function open(html) {
    var old = document.getElementById("device-flow");
    if (old) close(old);
    var box = document.createElement("div");
    box.innerHTML = html;
    var dialog = box.querySelector("#device-flow");
    (document.querySelector(".app-main .page") || document.body).appendChild(dialog);
    if (window.SW.wire) window.SW.wire(dialog);  // el botón Copiar y su propio componente (abrirlo y preguntar)
  }

  // Empezar sin recargar. En captura: antes que la navegación sin recarga (softnav.js) y, en los que preguntan antes
  // (js-confirm), después de que se confirme (el segundo envío, con data-confirmed)
  window.SW.pageOn(document, "submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form[data-device-flow]") || !window.fetch) return;
    if (form.classList.contains("js-confirm") && form.dataset.confirmed !== "1") return;
    delete form.dataset.confirmed;
    e.preventDefault();
    e.stopPropagation();
    var host = form.closest("dialog");          // su primer paso (registrar), si lo tiene: deja paso al código
    window.SW.fetch(form.action, { method: "POST", body: new FormData(form) }).then(function (res) {
      var json = (res.headers.get("content-type") || "").indexOf("json") >= 0;
      return json ? res.json() : null;
    }).then(function (data) {
      if (!data) { form.submit(); return; }      // otra cosa (una página): como siempre
      if (data.ok === false || data.error) { window.SW.notify(data.message || data.error, "error"); return; }
      if (host && host.open) host.close();
      if (data.html) open(data.html);
    }).catch(function () { form.submit(); });
  }, true);

  // El primer paso de un inicio de sesión (registrar la aplicación del correo: nombre y permisos), en su propio modal:
  // el botón que lo abre (data-device-setup); su Cancelar (data-close) lo cierra common.js
  window.SW.pageOn(document, "click", function (e) {
    var opener = e.target.closest && e.target.closest("[data-device-setup]");
    var setup = opener && document.getElementById(opener.dataset.deviceSetup);
    if (setup && setup.showModal) {
      e.preventDefault();
      // Cada vez como de serie (nombre, meses…): lo escrito en una vez que se canceló no se queda
      var form = setup.querySelector("form");
      if (form) form.reset();
      // Qué aplicación, según desde dónde se abre: «Cuenta» (solo iniciar sesión con una cuenta) o «Aplicación»
      var delegated = setup.querySelector("[name=delegated_only]");
      if (delegated && form && opener.dataset.setupDelegated) {
        delegated.value = opener.dataset.setupDelegated === "1" ? "on" : "";
        form.dataset.delegated = opener.dataset.setupDelegated;
      }
      setup.showModal();
    }
  });

  // El modal es un componente: el que trae la página (uno en marcha al llegar, o sin fetch) y el que llega después se
  // abren y preguntan; al irse el modal, deja de preguntar
  window.SW.component("#device-flow", function (dialog, scope) {
    start(dialog);
    scope.later(function () { clearTimeout(timer); clearInterval(ticker); });
  });
  window.SW.onLeave(function () {                  // al irse sin recargar: deja de preguntar y quita el modal
    var dialog = document.getElementById("device-flow");
    if (dialog) close(dialog);
  });

  // Una prueba que espera a Microsoft (un secreto o un permiso recién creados que aún no acepta: el aviso «Se vuelve a
  // comprobar en unos segundos…» de check_summary, admin/settings/_state.html) se repite sola: a los data-recheck
  // segundos se vuelve a enviar su formulario (data-recheck-form: la prueba de ese Entra ID, la del correo por
  // Microsoft 365…). Un componente: también cuando el resultado llega sin recargar, y su espera se va con él
  window.SW.component("[data-recheck-form]", function (recheck, scope) {
    var again = setTimeout(function () {
      var form = document.getElementById(recheck.dataset.recheckForm);
      if (!form || !recheck.isConnected) return;
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }, (parseInt(recheck.dataset.recheck, 10) || 8) * 1000);
    scope.later(function () { clearTimeout(again); });
  });
})();
