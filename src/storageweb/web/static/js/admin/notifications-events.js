// Sistema → Notificaciones → Qué se avisa (templates/admin/settings/notifications.html, [data-notify-events]): cada
// aviso es una fila con un chip por canal (sus casillas notify_<aviso>_<canal>). Aquí, lo que cambia al tocarlas:
// * la raya y ↺ de la fila cuando no va como de serie (data-default: all = todos los canales, none = ninguno);
// * «Todos a todos / Ninguno» de cada grupo: todos los canales, también los apagados (marcado en uno apagado, empieza
//   a llegar en cuanto se encienda);
// * el aviso de la fila si solo está marcada en canales apagados (no llega a nadie).
// Cambia las casillas como si se pulsaran: la barra de guardar (admin/forms.js) las cuenta
(function () {
  "use strict";
  var SW = window.SW, t = SW.t;

  SW.component("[data-notify-events]", function (box, scope) {
    function boxes(row) { return Array.prototype.slice.call(row.querySelectorAll("input[type=checkbox]")); }

    function paint(row) {
      var all = boxes(row);
      var marked = all.filter(function (b) { return b.checked; });
      var byDefault = row.getAttribute("data-default") === "all";
      var changed = all.some(function (b) { return b.checked !== byDefault; });
      row.classList.toggle("is-mod", changed);
      var reset = row.querySelector(".notify-event-reset");
      if (reset) reset.classList.toggle("is-shown", changed);
      // No llega a nadie: marcada, pero solo en canales apagados
      var dead = marked.length && marked.every(function (b) { return b.getAttribute("data-on") !== "true"; });
      var warn = row.querySelector(".notify-event-warn");
      if (warn) {
        warn.hidden = !dead;
        if (dead) {
          var names = marked.map(function (b) { return b.closest("label").textContent.trim(); });
          warn.lastElementChild.textContent = t("It reaches no one: %(names)s off.", { names: names.join(", ") });
        }
      }
    }

    function set(list, on) {
      list.forEach(function (b) {
        if (b.disabled || b.checked === on) return;
        b.checked = on;
        b.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }

    box.querySelectorAll(".notify-event-row").forEach(paint);
    scope.on(box, "change", function (e) {
      var row = e.target.closest && e.target.closest(".notify-event-row");
      if (row) paint(row);
    });
    scope.on(box, "click", function (e) {
      var reset = e.target.closest(".notify-event-reset");
      if (reset) {
        var row = reset.closest(".notify-event-row");
        set(boxes(row), row.getAttribute("data-default") === "all");
        paint(row);
        return;
      }
      var all = e.target.closest("[data-notify-event-all]");
      if (all) {
        var group = all.closest(".notify-event-group");
        set(Array.prototype.slice.call(group.querySelectorAll(".notify-event-row input[type=checkbox]")),
            all.getAttribute("data-notify-event-all") === "on");
        group.querySelectorAll(".notify-event-row").forEach(paint);
      }
    });
    // Descartar (el formulario vuelve a lo guardado): repintar cuando termine
    var form = box.closest("form");
    if (form) scope.on(form, "reset", function () { setTimeout(function () { box.querySelectorAll(".notify-event-row").forEach(paint); }, 0); });
  });
})();
