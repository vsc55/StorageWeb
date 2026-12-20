// Sistema → Almacenamiento. Cuatro piezas (la CSP no deja style= en el HTML):
// - .loc-history (pestaña Espacio): el alto de cada parte de cada barra (data-height, en %) y la raya del aviso
//   (data-bottom).
// - [data-loc-filter] (la lista del menú, con más de ocho): filtra las ubicaciones por su nombre o su dirección (data-fold).
// - .loc-new (Nueva ubicación): de las explicaciones de cada tipo, solo la del elegido.
// - .loc-diag (pestaña Conexión): el esquema de la conexión, rehecho al escribir: cada [data-names] junta lo que hay
//   en esos campos del formulario (data-sep; vacío = data-empty; data-fmt con __V__), y cada [data-flag] se ve solo
//   con su casilla marcada; la dirección completa, la de lo escrito (se pide al servidor al dejar de escribir).
(function () {
  "use strict";

  var pct = function (value) { return Math.max(0, Math.min(100, Number(value) || 0)) + "%"; };

  window.SW.component(".loc-history", function (chart) {
    chart.querySelectorAll("[data-height]").forEach(function (part) { part.style.height = pct(part.getAttribute("data-height")); });
    chart.querySelectorAll("[data-bottom]").forEach(function (line) { line.style.bottom = pct(line.getAttribute("data-bottom")); });
  });

  window.SW.component("[data-loc-filter]", function (input, scope) {
    var list = input.closest(".loc-sub");
    var none = list.querySelector(".loc-sub-none");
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

  window.SW.component(".loc-new", function (form, scope) {
    form.classList.add("is-js");
    var show = function () {
      var checked = form.querySelector('input[name="type"]:checked');
      form.querySelectorAll(".loc-type-more").forEach(function (more) {
        more.classList.toggle("is-on", !!checked && more.getAttribute("data-type") === checked.value);
      });
    };
    scope.on(form, "change", show);
    show();
  });

  window.SW.component(".loc-diag", function (diag, scope) {
    var form = document.getElementById("loc-form");
    if (!form) return;
    var valueOf = function (name) {
      var el = form.elements[name];
      if (!el) return "";
      if (el.type === "checkbox") return el.checked ? "on" : "";
      return String(el.value || "").trim();
    };
    var paint = function () {
      diag.querySelectorAll("[data-names]").forEach(function (part) {
        var values = part.getAttribute("data-names").split(" ").filter(Boolean).map(valueOf).filter(Boolean);
        var text = values.join(part.getAttribute("data-sep") || " / ");
        var fmt = part.getAttribute("data-fmt");
        part.classList.toggle("is-empty", !text);
        part.textContent = text ? (fmt ? fmt.replace("__V__", text) : text) : (part.getAttribute("data-empty") || "");
      });
      diag.querySelectorAll("[data-flag]").forEach(function (flag) { flag.hidden = !valueOf(flag.getAttribute("data-flag")); });
    };
    // La dirección como queda con lo escrito ([data-live-address]): se pide al servidor (sin secretos, sin conectarse:
    // locations.address_draft) un momento después de dejar de escribir
    var address = diag.querySelector("[data-live-address]");
    var url = diag.getAttribute("data-address-url");
    var timer = null;
    var asked = 0;
    var ask = function () {
      if (!address || !url) return;
      var data = new FormData(form);
      ["_csrf", "then"].forEach(function (name) { data.delete(name); });
      form.querySelectorAll('input[type="password"], textarea').forEach(function (el) { if (el.name) data.delete(el.name); });
      var mine = ++asked;
      window.SW.fetch(url, { method: "POST", body: data }).then(window.SW.json).then(function (got) {
        if (mine !== asked) return;                     // ya se pidió otra con lo escrito después
        address.textContent = got.address || "—";
        address.classList.toggle("is-empty", !got.address);
      }).catch(function () { /* sin red: se queda la de antes */ });
    };
    var later = function () { clearTimeout(timer); timer = setTimeout(ask, 350); };
    scope.on(form, "input", function () { paint(); later(); });
    scope.on(form, "change", function () { paint(); later(); });
    scope.on(form, "reset", function () { setTimeout(function () { paint(); ask(); }, 0); });
    return function () { clearTimeout(timer); };
  });
})();
