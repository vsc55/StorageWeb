// Ficha de una ubicación (Sistema → Almacenamiento): no es una página de ajustes (sin data-watch), así que lo
// que se escribe no queda como borrador ni cuenta como «cambios sin guardar» de los ajustes. La barra de guardar es la
// de siempre de una ficha ([data-record-save="loc-form"], admin/_page.html record_save_bar): sale solo con cambios y
// dice cuántos hay («2 cambios sin guardar · probado ✓»); .record-edit.is-changed mientras haya alguno, y se avisa antes
// de salir con ellos (los textos, en [data-loc-texts]). Lo que cambia de la conexión (dentro de [data-loc-conn]:
// dónde está, con qué entra; una ubicación nueva, todo) hay que probarlo antes: «Probar lo escrito» ([data-loc-try],
// en la pestaña Conexión) lo prueba sin guardar (locations.test_draft) y «Guardar» ([data-loc-save]) solo se activa
// cuando esa prueba pasó con exactamente lo que hay escrito. Lo demás (el nombre, la búsqueda, el aviso de espacio)
// se guarda sin probar.
(function () {
  "use strict";

  window.SW.component("#loc-form", function (form, scope) {
    var page = form.closest(".record-edit") || form;
    var isNew = !(form.querySelector('input[name="original_uid"]') || {}).value;
    // Lo que vale cada campo ahora (por nombre); ``conn``: solo los de la conexión
    var snapshot = function (conn) {
      var out = {};
      Array.prototype.forEach.call(form.elements, function (el) {
        if (!el.name || el.name === "_csrf" || el.type === "submit" || el.type === "button" || el.disabled) return;
        if (conn && !el.closest("[data-loc-conn]")) return;
        if ((el.type === "checkbox" || el.type === "radio") && !el.checked) {
          if (!(el.name in out)) out[el.name] = "";
          return;
        }
        out[el.name] = el.type === "checkbox" ? "on" : el.value;
      });
      return out;
    };
    var same = function (a, b) { return JSON.stringify(a) === JSON.stringify(b); };
    var initial = snapshot(false);
    var initialConn = snapshot(true);
    var submitting = false;
    var passed = null;                       // la conexión escrita cuando pasó la prueba
    var tryBtn = page.querySelector("[data-loc-try]");
    var bar = document.querySelector('[data-record-save="loc-form"]');
    var saveBtn = bar && bar.querySelector('button[type="submit"]');
    var note = bar && bar.querySelector("[data-record-save-status]");
    var texts = form.querySelector("[data-loc-texts]");
    var text = function (key) { return texts ? texts.getAttribute("data-" + key) || "" : ""; };
    var result = page.querySelector(".loc-try-result");
    page.classList.add("is-watched");

    var changes = function () {
      var now = snapshot(false);
      return Object.keys(now).filter(function (name) { return now[name] !== initial[name]; }).length;
    };
    var connChanged = function () { return isNew || !same(snapshot(true), initialConn); };
    var tested = function () { return passed !== null && same(passed, snapshot(true)); };
    var refresh = function () {
      var count = changes();
      var needsTest = connChanged();
      page.classList.toggle("is-changed", count > 0);
      if (bar) bar.classList.toggle("is-idle", count === 0);
      // «Guardar» de la barra y el de la ventana del nombre ([data-loc-save]): la misma regla
      var ok = count > 0 && (!needsTest || tested());
      [saveBtn].concat(Array.prototype.slice.call(document.querySelectorAll("[data-loc-save]"))).forEach(function (b) {
        if (!b) return;
        b.disabled = !ok;
        if (ok) b.removeAttribute("title"); else b.title = text("locked-title");
      });
      if (note && count > 0) {
        var line = count === 1 ? text("one") : text("some").replace("__N__", String(count));
        if (needsTest) line += " · " + text(tested() ? "tested" : "untested");
        note.textContent = line;
      }
      if (result && !result.hidden && passed !== null && !tested()) { result.hidden = true; passed = null; }
    };
    // Lo que falta o no vale, marcado de una vez antes de probar (SW.markInvalid, admin/forms.js)
    var markMissing = function () { return window.SW.markInvalid(form, window.SW.t("Needed to test it.")); };
    if (tryBtn) {
      scope.on(tryBtn, "click", function () {
        if (!markMissing()) {
          if (result) { result.hidden = false; result.className = "small loc-try-result is-bad"; result.textContent = window.SW.t("Fill in the marked fields to test it."); }
          return;
        }
        var sent = snapshot(true);
        tryBtn.disabled = true;
        if (result) { result.hidden = false; result.className = "small loc-try-result is-busy"; result.textContent = window.SW.t("Checking…"); }
        window.SW.fetch(tryBtn.getAttribute("data-loc-try"), { method: "POST", body: new FormData(form) })
          .then(window.SW.json)
          .then(function (data) {
            passed = data.ok ? sent : null;
            if (result) { result.className = "small loc-try-result " + (data.ok ? "is-ok" : "is-bad"); result.textContent = data.message; }
            refresh();
          })
          .catch(function () {
            passed = null;
            if (result) { result.className = "small loc-try-result is-bad"; result.textContent = window.SW.t("Network error."); }
            refresh();
          })
          .then(function () { tryBtn.disabled = false; });
      });
    }
    // Los campos de este formulario, también los de fuera (la ventana del nombre, con form=); los del estado van a
    // otro formulario (form="loc-mode-form") y no cuentan aquí
    scope.on(document, "input", function (e) { if (e.target.form === form) refresh(); });
    scope.on(document, "change", function (e) { if (e.target.form === form) refresh(); });
    scope.on(form, "reset", function () { setTimeout(function () { passed = null; refresh(); }, 0); });
    // Al guardar se prueba (test_after_save) solo si cambió algo de la conexión: cambiar el nombre no se conecta a nada
    scope.on(form, "submit", function () {
      submitting = true;
      if (form.elements.test_after_save) form.elements.test_after_save.value = connChanged() ? "1" : "";
    });
    window.SW.guardUnload(function () { return form.isConnected && !submitting && changes() > 0; });
    refresh();
  });

  // El estado (pestaña Estado): sus campos son de #loc-mode-form (form=), que se guarda aparte (data-quiet: renueva
  // #loc-state y lo demás sin recargar) con su propia barra de guardar de siempre ([data-record-save="loc-mode-form"]):
  // sale solo si algo cambió; «Descartar» deja lo de antes; al guardar, lo nuevo pasa a ser lo de antes
  window.SW.component("#loc-mode-form", function (form, scope) {
    var bar = document.querySelector('[data-record-save="loc-mode-form"]');
    if (!bar) return;
    var base = window.SW.formState(form);
    var submitting = false;
    var dirty = function () { return window.SW.formState(form) !== base; };
    var refresh = function () { bar.classList.toggle("is-idle", !dirty()); };
    scope.on(document, "input", function (e) { if (e.target.form === form) refresh(); });
    scope.on(document, "change", function (e) { if (e.target.form === form) refresh(); });
    scope.on(form, "reset", function () { setTimeout(refresh, 0); });
    scope.on(form, "submit", function () { submitting = true; });
    scope.on(document, "sw:content", function (e) {
      if (e.detail && e.detail.id === "loc-state") { base = window.SW.formState(form); submitting = false; refresh(); }
    });
    window.SW.guardUnload(function () { return form.isConnected && !submitting && dirty(); });
    refresh();
  });

  // La ventana del nombre y la descripción («Editar» de la cabecera; sus campos son de #loc-form): al abrirla se
  // apunta lo que había; «Cancelar» o Esc lo devuelven (y avisan al formulario: la barra lo cuenta otra vez)
  window.SW.component("#loc-name-dialog", function (dialog, scope) {
    var fields = Array.prototype.slice.call(dialog.querySelectorAll("input[name], textarea[name]"));
    var before = null;
    var restore = function () {
      if (!before) return;
      fields.forEach(function (el, i) {
        if (el.value !== before[i]) { el.value = before[i]; el.dispatchEvent(new Event("input", { bubbles: true })); }
      });
    };
    var watch = new MutationObserver(function () {
      if (dialog.open) before = fields.map(function (el) { return el.value; });
    });
    watch.observe(dialog, { attributes: true, attributeFilter: ["open"] });
    scope.on(dialog, "cancel", restore);
    scope.on(dialog, "click", function (e) {
      if (e.target.closest && e.target.closest("[data-loc-name-cancel]")) { restore(); dialog.close(); }
    });
    return function () { watch.disconnect(); };
  });
})();
