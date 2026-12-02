// Ficha de una ubicación (Sistema → Almacenamiento externo): no es una página de ajustes (sin data-watch), así que lo
// que se escribe no queda como borrador ni cuenta como «cambios sin guardar» de los ajustes. Solo se sabe si hay cambios
// para el panel de la derecha (.loc-edit.is-changed: «Guardar y probar» y «Descartar» en vez de «Probar
// ahora») y para avisar antes de salir con ellos
(function () {
  "use strict";

  window.SW.component("#loc-form", function (form, scope) {
    var page = form.closest(".loc-edit");
    var state = function () {
      return Array.prototype.map.call(form.elements, function (el) {
        if (!el.name || el.name === "_csrf") return "";
        return el.name + "=" + (el.type === "checkbox" ? el.checked : el.value);
      }).join("&");
    };
    var initial = state();
    var submitting = false;
    var changed = function () { return state() !== initial; };
    if (page) page.classList.add("is-watched");
    var refresh = function () { if (page) page.classList.toggle("is-changed", changed()); };
    // Los botones del panel van con form="loc-form": los cambios llegan por el propio formulario
    scope.on(form, "input", refresh);
    scope.on(form, "change", refresh);
    scope.on(form, "reset", function () { setTimeout(refresh, 0); });
    scope.on(form, "submit", function () { submitting = true; });
    window.SW.guardUnload(function () { return form.isConnected && !submitting && changed(); });
    refresh();
  });
})();
