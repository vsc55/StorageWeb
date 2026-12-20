// Formularios de la administración: un sí/no que depende de otro.
(function () {
  "use strict";
  var t = window.SW.t;

  // Un campo que depende de un sí/no (data-needs="<name de la casilla de la que depende>"): con la casilla apagada, su
  // fila se atenúa, dice por qué y no se puede cambiar. Una casilla (u opción) que depende de otra, o un campo de número o
  // de texto (Enlaces: los días; Integridad: cuántos archivos). No se desactiva (disabled): un campo desactivado no se
  // envía y al guardar se perdería; uno de escribir se queda en solo lectura (readonly sí se envía)
  window.SW.component("input[data-needs]", function (box, scope) {
    var form = box.form || box.closest("form");
    var main = form && form.querySelector('input[type=checkbox][name="' + box.getAttribute("data-needs") + '"]');
    var row = box.closest("label");
    if (!main || !row) return;
    var note = null;
    var typed = box.type !== "checkbox" && box.type !== "radio";      // un campo de escribir (número, texto)
    var mainName = function () {
      var label = main.closest("label");
      var copy = label ? label.cloneNode(true) : null;
      if (!copy) return "";
      copy.querySelectorAll(".mod-actions, .sr-only, small, .muted, .needs-note").forEach(function (el) { el.remove(); });
      return copy.textContent.replace(/\s+/g, " ").trim();
    };
    function update() {
      var off = !main.checked;
      row.classList.toggle("is-needs-off", off);
      box.setAttribute("aria-disabled", off ? "true" : "false");
      if (typed) box.readOnly = off;
      if (off && !note) {
        note = window.SW.el("span", "needs-note");
        note.textContent = t("Needs «%(name)s».", { name: mainName() });
        // En una casilla, dentro de su texto; en un campo de escribir, debajo de él
        if (typed) row.appendChild(note);
        else (row.querySelector(":scope > span") || row).appendChild(note);
      } else if (!off && note) { note.remove(); note = null; }
    }
    // Sin cambiar mientras la otra está apagada (ratón y teclado)
    scope.on(box, "click", function (e) { if (row.classList.contains("is-needs-off")) e.preventDefault(); });
    scope.on(main, "change", update);
    scope.on(form, "reset", function () { setTimeout(update, 0); });
    scope.on(form, "change", update);      // también ↺ y los borradores, que avisan desde el formulario
    update();
  });
})();
