// Formularios de la administración: un sí/no que depende de otro.
(function () {
  "use strict";
  var t = window.SW.t;

  // Un sí/no que depende de otro (data-needs="<name de la casilla de la que depende>"): con la otra apagada, su fila se
  // atenúa, dice por qué y no se puede cambiar. No se desactiva (disabled): una casilla desactivada no se envía y al
  // guardar se apagaría sin querer
  window.SW.component("input[type=checkbox][data-needs]", function (box, scope) {
    var form = box.form || box.closest("form");
    var main = form && form.querySelector('input[type=checkbox][name="' + box.getAttribute("data-needs") + '"]');
    var row = box.closest("label");
    if (!main || !row) return;
    var note = null;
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
      if (off && !note) {
        note = window.SW.el("span", "needs-note");
        note.textContent = t("Needs «%(name)s».", { name: mainName() });
        (row.querySelector(":scope > span") || row).appendChild(note);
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
