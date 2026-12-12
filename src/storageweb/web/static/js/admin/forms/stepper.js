// Formularios de la administración: el contador − / + de un campo numérico.
(function () {
  "use strict";
  var t = window.SW.t;

  // Un contador: − y + alrededor de un campo numérico (<span class="stepper js-stepper"><input type="number" min max>),
  // dentro de sus límites; cambia el campo como si se hubiera escrito (la barra de guardar lo ve). Bloqueado, sin botones
  window.SW.component(".js-stepper", function (box, scope) {
    var input = box.querySelector("input[type=number]");
    if (!input) return;
    var make = function (delta, icon, label) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "stepper-btn";
      b.setAttribute("aria-label", label);
      b.disabled = input.disabled;
      b.appendChild(window.SW.icon(icon, "icon-sm"));
      scope.on(b, "click", function () {
        var min = input.min === "" ? -Infinity : Number(input.min);
        var max = input.max === "" ? Infinity : Number(input.max);
        var next = Math.min(max, Math.max(min, (Number(input.value) || 0) + delta));
        if (String(next) === input.value) return;
        input.value = String(next);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
      return b;
    };
    box.insertBefore(make(-1, "minus", t("One less")), input);
    box.appendChild(make(1, "plus", t("One more")));
    return function () { box.querySelectorAll(".stepper-btn").forEach(function (b) { b.remove(); }); };
  });
})();
