// La dirección de una carpeta compartida (Acceso → Carpetas compartidas → la carpeta, pestaña «Dónde está»): debajo
// del campo, dónde queda en la web y en la unidad de red con lo escrito. Al crearla (data-address-from), la dirección
// sigue al nombre visible —«RR. HH.» → «rr-hh», con -2, -3… si ya la tiene otra (data-taken), como
// core/shares.address_for— hasta que se escribe a mano; vaciarla la vuelve a atar al nombre. Sin JavaScript la saca
// el servidor al guardar.
(function () {
  "use strict";
  var MAX = 60;                                   // core/shares.MAX_ADDRESS_CHARS - 4: deja sitio al -2, -3…

  function slug(text) {
    return window.SW.fold(text).replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, MAX).replace(/-+$/, "");
  }

  window.SW.component("label.share-address", function (box, scope) {
    var input = box.querySelector("input[name=address]");
    var where = box.querySelector("[data-address-where]");
    var web = box.querySelector("[data-address-web]");
    var dav = box.querySelector("[data-address-dav]");
    if (!input) return;

    function paint() {
      var value = input.value.trim() || "…";
      if (web) web.textContent = where.dataset.web.replace("{address}", value);
      if (dav) dav.textContent = where.dataset.dav.replace("{address}", value);
    }

    var from = input.dataset.addressFrom && input.form ? input.form.elements[input.dataset.addressFrom] : null;
    if (from) {
      var taken = (input.dataset.taken || "").split(",").filter(Boolean);
      var made = function () {
        var base = slug(from.value) || "carpeta";
        for (var n = 1; ; n++) {
          var candidate = n === 1 ? base : base + "-" + n;
          if (taken.indexOf(candidate) < 0) return candidate;
        }
      };
      // Sigue al nombre mientras la dirección sea la que salió de él (o esté vacía)
      var follows = !input.value || input.value === made();
      scope.on(from, "input", function () {
        if (!follows) return;
        input.value = from.value.trim() ? made() : "";
        input.dispatchEvent(new Event("input", { bubbles: true }));     // forms.js la marca como cambiada
      });
      scope.on(input, "input", function (e) {
        if (e.isTrusted) follows = !input.value.trim();
      });
    }
    scope.on(input, "input", paint);
    paint();
  });
})();
