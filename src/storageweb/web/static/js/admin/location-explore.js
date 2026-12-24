// Explorar una ubicación (Sistema → Almacenamiento → Explorar): borrar para siempre una carpeta que no usa
// nadie. «Borrar…» ([data-orphan]) abre el diálogo con su nombre, tamaño y fecha; «Borrar para siempre» solo se
// activa al escribir el nombre exacto, y va como tarea en segundo plano (POST /jobs orphan_delete, jobs.js: su barra y
// al acabar se renueva la página, [data-jobs-reload-page]). Sin jobs.js, el formulario de siempre
(function () {
  "use strict";

  window.SW.component("#orphan-dialog", function (dialog, scope) {
    var form = dialog.querySelector("form");
    var input = form.querySelector('input[name="confirm"]');
    var submit = form.querySelector('button[type="submit"]');
    var title = dialog.querySelector("[data-orphan-title]");
    var facts = dialog.querySelector("[data-orphan-facts]");
    var expected = dialog.querySelector("[data-orphan-expected]");
    var current = null;

    var sync = function () { submit.disabled = !current || input.value.trim() !== current.name; };

    scope.on(document, "click", function (e) {
      var button = e.target.closest && e.target.closest("[data-orphan]");
      if (!button) return;
      current = { rel: button.dataset.orphan, name: button.dataset.orphanName };
      title.textContent = title.dataset.orphanTitle.replace("__NAME__", current.name);
      var parts = [];
      if (button.dataset.orphanSize) parts.push(facts.dataset.sizeTemplate.replace("__SIZE__", button.dataset.orphanSize));
      if (button.dataset.orphanModified) parts.push(facts.dataset.modifiedTemplate.replace("__TIME__", button.dataset.orphanModified));
      facts.textContent = parts.join(" ");
      facts.hidden = !parts.length;
      expected.textContent = current.name;
      form.querySelector('input[name="path"]').value = current.rel;
      input.value = "";
      sync();
      dialog.showModal();
      input.focus();
    });
    scope.on(input, "input", sync);
    scope.on(form, "submit", function (e) {
      if (!window.SW.jobs) return;
      e.preventDefault();
      if (submit.disabled || !current) return;
      dialog.close();
      window.SW.jobs.start({ action: "orphan_delete", location_uid: dialog.dataset.locationUid, items: [current.rel],
                             confirm: input.value.trim() });
    });
  });
})();
