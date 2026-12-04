// Ficha de una ubicación (Sistema → Almacenamiento externo): no es una página de ajustes (sin data-watch), así que lo
// que se escribe no queda como borrador ni cuenta como «cambios sin guardar» de los ajustes. Se sabe si hay cambios
// para el panel de la derecha (.loc-edit.is-changed: «Probar», «Guardar» y «Descartar» en vez de «Probar ahora») y
// para avisar antes de salir con ellos. «Probar» ([data-loc-try]) prueba lo escrito sin guardar (locations.try_draft) y
// el resultado sale en la tarjeta; «Guardar» ([data-loc-save]) solo se activa cuando esa prueba pasó con exactamente lo
// que hay escrito (cambiar algo después lo vuelve a desactivar)
(function () {
  "use strict";

  window.SW.component("#loc-form", function (form, scope) {
    var page = form.closest(".loc-edit");
    var state = function () {
      return Array.prototype.map.call(form.elements, function (el) {
        if (!el.name || el.name === "_csrf") return "";
        return encodeURIComponent(el.name) + "=" + encodeURIComponent(el.type === "checkbox" ? el.checked : el.value);
      }).join("&");
    };
    var initial = state();
    var submitting = false;
    var changed = function () { return state() !== initial; };
    if (page) page.classList.add("is-watched");
    var tryBtn = page && page.querySelector("[data-loc-try]");
    var saveBtn = page && page.querySelector("[data-loc-save]");
    var result = page && page.querySelector(".loc-try-result");
    var passed = null;                       // lo que había escrito cuando pasó la prueba
    var gate = function () {
      if (!saveBtn) return;
      var ok = passed !== null && passed === state();
      saveBtn.disabled = !ok;
      if (ok) saveBtn.removeAttribute("title"); else saveBtn.title = saveBtn.getAttribute("data-locked-title") || "";
      if (!ok && result && !result.hidden && passed !== null) { result.hidden = true; passed = null; }
    };
    var refresh = function () { if (page) page.classList.toggle("is-changed", changed()); gate(); };
    // Lo que falta o no vale, marcado de una vez antes de probar (SW.markInvalid, admin/forms.js)
    var markMissing = function () { return window.SW.markInvalid(form, window.SW.t("Needed to test it.")); };
    if (tryBtn) {
      scope.on(tryBtn, "click", function () {
        if (!markMissing()) {
          if (result) { result.hidden = false; result.className = "small loc-try-result is-bad"; result.textContent = window.SW.t("Fill in the marked fields to test it."); }
          return;
        }
        var sent = state();
        tryBtn.disabled = true;
        if (result) { result.hidden = false; result.className = "small loc-try-result is-busy"; result.textContent = window.SW.t("Checking…"); }
        window.SW.fetch(tryBtn.getAttribute("data-loc-try"), { method: "POST", body: new FormData(form) })
          .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
          .then(function (data) {
            passed = data.ok ? sent : null;
            if (result) { result.className = "small loc-try-result " + (data.ok ? "is-ok" : "is-bad"); result.textContent = data.message; }
            gate();
          })
          .catch(function () {
            passed = null;
            if (result) { result.className = "small loc-try-result is-bad"; result.textContent = window.SW.t("Network error."); }
            gate();
          })
          .then(function () { tryBtn.disabled = false; });
      });
    }
    // Los botones del panel van con form="loc-form": los cambios llegan por el propio formulario
    scope.on(form, "input", refresh);
    scope.on(form, "change", refresh);
    scope.on(form, "reset", function () { setTimeout(refresh, 0); });
    scope.on(form, "submit", function () { submitting = true; });
    window.SW.guardUnload(function () { return form.isConnected && !submitting && changed(); });
    refresh();
  });
})();
