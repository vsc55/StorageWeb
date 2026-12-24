// Seguridad → Credenciales (admin/credentials/*.html). Componentes (SW.component), también para lo que llega sin
// recargar:
// - [data-cred-filter] (la lista del menú, con más de ocho): filtra las credenciales por su nombre (data-fold).
// - [data-rotate]: «Avisar antes» solo con una fecha en «Cambiarla antes del».
// - form[data-cred-new] (Nueva credencial): al elegir otra tarjeta, solo se ven (y se envían y se exigen) los campos de
//   ese tipo: los demás van en su fieldset desactivado y oculto.
// - form[data-cred-change] (la pestaña Cambiar): «Probar con lo escrito» envía lo escrito (sin guardarlo) y pinta, de
//   cada sitio que la usa, si entra con la guardada y con lo escrito. «Guardar» se enciende cuando lo escrito entra en
//   todos (o sin cambiar cómo entra: solo la fecha); si en alguno no, aparece «Guardarla aunque no entre en todos».
//   Cambiar lo escrito después de probar vuelve a apagarlo: lo probado ya no es lo que se guardaría.
(function () {
  "use strict";

  window.SW.component("[data-cred-filter]", function (input, scope) {
    var list = input.closest(".record-sub");
    var none = list.querySelector(".record-sub-none");
    scope.on(input, "input", function () {
      var wanted = window.SW.fold(input.value.trim());
      var shown = 0;
      list.querySelectorAll("[data-fold]").forEach(function (item) {
        var hit = !wanted || window.SW.fold(item.getAttribute("data-fold")).indexOf(wanted) >= 0;
        item.hidden = !hit;
        if (hit) shown += 1;
      });
      if (none) none.hidden = shown > 0;
    });
  });

  // «Avisar antes» solo tiene sentido con «Cambiarla antes del»: sin fecha no se ve
  window.SW.component("[data-rotate]", function (box, scope) {
    var date = box.querySelector("input[name=rotate_by]");
    var warn = box.querySelector("[data-warn-days]");
    if (!date || !warn) return;
    var show = function () { warn.hidden = !date.value; };
    scope.on(date, "input", show);
    scope.on(date, "change", show);
    show();
  });

  window.SW.component("form[data-cred-new]", function (form, scope) {
    var show = function () {
      var chosen = form.querySelector("input[name=kind]:checked");
      form.querySelectorAll("[data-cred-kind]").forEach(function (part) {
        var on = chosen && part.getAttribute("data-cred-kind") === chosen.value;
        part.disabled = !on;
        part.hidden = !on;
      });
    };
    scope.on(form, "change", function (e) { if (e.target.name === "kind") show(); });
    show();
  });

  window.SW.component("form[data-cred-change]", function (form, scope) {
    var save = form.querySelector("[data-cred-save]");
    var anyway = form.querySelector("[data-cred-anyway]");
    var anywayBox = anyway && anyway.querySelector("input");
    var tryButton = form.querySelector("[data-cred-try]");
    var box = form.querySelector("#cred-try");
    var uses = tryButton && !tryButton.disabled;
    // Lo que la hace entrar (sin la fecha): si no cambia, se guarda sin probar
    var fields = function () {
      return Array.prototype.filter.call(form.elements, function (el) {
        return el.name && !el.disabled && ["_csrf", "part", "rotate_by", "anyway"].indexOf(el.name) < 0;
      });
    };
    var snapshot = function () { return fields().map(function (el) { return el.name + "=" + el.value; }).join("&"); };
    var initial = snapshot();
    var tested = null;          // lo que había escrito al probar, y si entró en todos
    var refresh = function () {
      if (!save) return;
      var now = snapshot();
      var changed = now !== initial;
      var fresh = tested && tested.state === now;
      if (anyway) anyway.hidden = !(fresh && !tested.ok);
      save.disabled = uses && changed && !(fresh && (tested.ok || (anywayBox && anywayBox.checked)));
    };
    scope.on(form, "input", refresh);
    scope.on(form, "change", refresh);
    if (tryButton) {
      scope.on(tryButton, "click", function () {
        var state = snapshot();
        tryButton.disabled = true;
        tryButton.classList.add("is-busy");
        window.SW.fetch(form.getAttribute("data-try-url"), { method: "POST", body: new FormData(form) })
          .then(window.SW.json)
          .then(function (answer) {
            tested = { state: state, ok: !!answer.ok };
            if (box) window.SW.fill(box, answer.html);
          })
          .catch(function () { window.SW.notify(window.SW.t("It could not be tested."), "error"); })
          .then(function () {
            tryButton.disabled = false;
            tryButton.classList.remove("is-busy");
            refresh();
          });
      });
    }
    refresh();
  });
})();
