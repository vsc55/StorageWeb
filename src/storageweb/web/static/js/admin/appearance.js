// Sistema → Apariencia (admin/settings/appearance.html). Tema y marca: el logo y la foto de la entrada se suben al
// soltarlos en su zona o al elegirlos (también la foto de la página de un enlace) (su formulario aparte, por la navegación sin recarga; sin JavaScript, con su
// botón Subir, que aquí se esconde), y «Otro…» del color: mover su selector marca esa opción. Tablas y listas: el
// selector segmentado de «Por página» de serie, reflejo del <select> real (oculto; tag-list.js le pone las opciones),
// y su ejemplo. Carpetas: los atajos de cuántos de una vez y las filas de ejemplo, que siguen a lo elegido.
(function () {
  "use strict";
  var SW = window.SW;

  SW.component("[data-dropzone]", function (zone, scope) {
    var input = zone.querySelector("input[type=file]");
    if (!input || input.disabled) return;
    var box = zone.closest(".brand-zone");
    var submit = box && box.querySelector("[data-dropzone-submit]");
    if (submit) submit.hidden = true;
    function send() {
      if (input.files && input.files.length && input.form) input.form.requestSubmit();
    }
    scope.on(input, "change", send);
    scope.on(zone, "dragover", function (e) { e.preventDefault(); zone.classList.add("is-over"); });
    scope.on(zone, "dragleave", function () { zone.classList.remove("is-over"); });
    scope.on(zone, "drop", function (e) {
      e.preventDefault();
      zone.classList.remove("is-over");
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      input.files = e.dataTransfer.files;
      send();
    });
  });

  // «Otro…»: elegirlo abre el selector de color (su muestra solo se ve con esa opción elegida); mover el selector
  // marca la opción
  // El fondo de la página de un enlace: «Como la entrada» y «Aleatoria» (radios) excluyen los elegidos (casillas,
  // uno o varios); al quitar el último elegido vuelve «Como la entrada»
  SW.component("[data-share-art]", function (box, scope) {
    var checks = function () { return box.querySelectorAll("input[name=share_art]"); };
    var modes = function () { return box.querySelectorAll("input[name=share_art_mode]"); };
    scope.on(box, "change", function (e) {
      var input = e.target;
      if (input.name === "share_art_mode" && input.checked) {
        checks().forEach(function (c) { c.checked = false; });
      } else if (input.name === "share_art") {
        var any = Array.prototype.some.call(checks(), function (c) { return c.checked; });
        modes().forEach(function (m) { m.checked = !any && m.value === "login"; });
      }
    });
  });

  SW.component("[data-swatch-custom]", function (picker, scope) {
    var box = picker.closest(".color-swatches");
    var other = box && box.querySelector("input[type=radio][value=custom]");
    scope.on(picker, "input", function () {
      if (other && !other.checked) {
        other.checked = true;
        other.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
    if (other) scope.on(other.closest("label"), "click", function () {
      if (picker.disabled) return;
      setTimeout(function () {
        try { if (picker.showPicker) { picker.showPicker(); return; } } catch (err) { /* sin gesto: el clic */ }
        picker.click();
      }, 0);
    });
  });

  // Un selector segmentado que refleja un <select> (data-seg-for = su nombre): sus botones son sus opciones, pulsar uno
  // lo elige; se repinta cuando el <select> cambia o cambian sus opciones (tag-list.js), al Descartar y al recuperar
  // un borrador. Lo elegido también va a los [data-preview-per] (el ejemplo del pie de una lista)
  SW.component("[data-seg-for]", function (box, scope) {
    var form = box.closest("form");
    var select = form && form.elements[box.dataset.segFor];
    if (!select) return;
    function render() {
      box.textContent = "";
      Array.prototype.forEach.call(select.options, function (option) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "seg-choice-btn";
        button.dataset.value = option.value;
        button.textContent = option.textContent;
        button.setAttribute("aria-pressed", option.value === select.value ? "true" : "false");
        button.disabled = select.disabled;
        box.appendChild(button);
      });
      document.querySelectorAll("[data-preview-per]").forEach(function (el) { el.textContent = select.value || "—"; });
    }
    scope.on(box, "click", function (e) {
      var button = e.target.closest("button[data-value]");
      if (!button || select.disabled || select.value === button.dataset.value) return;
      select.value = button.dataset.value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    scope.on(select, "change", render);
    scope.on(select, "swrestore", render);
    scope.on(form, "reset", function () { setTimeout(render, 0); });
    var watch = new MutationObserver(render);
    watch.observe(select, { childList: true });
    scope.later(function () { watch.disconnect(); });
    render();
  });

  // Los atajos de un número (Carpetas: 100 · 500 · 1000 de una vez): lo ponen como si se hubiera escrito; el que
  // coincide con lo de ahora, marcado
  SW.component("[data-preset-for]", function (button, scope) {
    var form = button.closest("form");
    var field = form && form.elements[button.dataset.presetFor];
    if (!field) return;
    function mark() { button.setAttribute("aria-pressed", field.value === button.dataset.value ? "true" : "false"); }
    scope.on(button, "click", function () {
      if (field.disabled) return;
      field.value = button.dataset.value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    });
    scope.on(field, "input", mark);
    scope.on(field, "change", mark);
    scope.on(form, "reset", function () { setTimeout(mark, 0); });
    mark();
  });

  // La carpeta grande de ejemplo: cuántos de una vez ({n}, entre 50 y 5000) y el modo (su pie); {p}, las páginas
  SW.component("[data-big-zone]", function (zone, scope) {
    var size = zone.querySelector("input[name=page_size]");
    var preview = zone.querySelector("[data-big-preview]");
    if (!size || !preview) return;
    var total = Number(preview.dataset.total) || 1840;
    function paint() {
      var n = Math.round(Math.min(5000, Math.max(50, Number(size.value) || 50)));
      var mode = zone.querySelector("input[name=listing_mode]:checked");
      preview.dataset.mode = mode ? mode.value : "scroll";
      preview.querySelectorAll("[data-tpl]").forEach(function (el) {
        el.textContent = el.dataset.tpl.replace("{n}", Math.min(n, total)).replace("{p}", Math.ceil(total / n));
      });
    }
    scope.on(zone, "input", paint);
    scope.on(zone, "change", paint);
    if (size.form) scope.on(size.form, "reset", function () { setTimeout(paint, 0); });
    paint();
  });

  // Las filas de ejemplo de la marca de lo reciente: sin marca con 0 horas
  SW.component("[data-recent-zone]", function (zone, scope) {
    var field = zone.querySelector("input[name=recent_hours]");
    if (!field) return;
    function paint() { zone.classList.toggle("is-no-recent", Number(field.value) === 0); }
    scope.on(field, "input", paint);
    scope.on(field, "change", paint);
    var form = field.form;
    if (form) scope.on(form, "reset", function () { setTimeout(paint, 0); });
    paint();
  });
})();
