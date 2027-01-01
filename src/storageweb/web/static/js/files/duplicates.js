// Buscar → Duplicados (H2) y la consulta «duplicados:» (H1): desplegar las copias de una fila, marcarlas todas y la
// ventana «Quedarme con una» (H4). La ventana se pide al servidor (files.search_duplicates_resolve); su formulario lo
// envía jobs.js como tarea en segundo plano (data-job + data-job-fields: POST /jobs dedupe).
(function () {
  "use strict";

  var t = window.SW.t;

  window.SW.component("#dup-table", function (table, scope) {
    scope.on(table, "click", function (e) {
      var button = e.target.closest("[data-dup-toggle]");
      if (!button) return;
      var sub = document.getElementById(button.getAttribute("aria-controls"));
      if (!sub) return;
      var open = button.getAttribute("aria-expanded") !== "true";
      button.setAttribute("aria-expanded", open ? "true" : "false");
      button.closest("tr").classList.toggle("is-open", open);
      sub.hidden = !open;
    });
    var all = table.querySelector("[data-dup-all]");
    if (all) {
      scope.on(all, "change", function () {
        table.querySelectorAll('input[name="group"]:not(:disabled)').forEach(function (box) { box.checked = all.checked; });
      });
    }
  });

  // «Quedarme con una…»: en la cabecera de un grupo (un <summary>: que no lo pliegue) o en las copias de una fila
  window.SW.pageOn(document, "click", function (e) {
    var button = e.target.closest && e.target.closest("[data-dedupe]");
    if (!button) return;
    e.preventDefault();
    e.stopPropagation();
    button.disabled = true;
    window.SW.page(button.dataset.dedupe)
      .then(window.SW.text)
      .then(function (html) { open(html, button); })
      .catch(function () { window.SW.error(t("Network error.")); })
      .then(function () { button.disabled = false; });
  }, true);

  function open(html, button) {
    var modal = window.SW.dialog({ cls: "is-wide is-danger dedupe-modal", label: "dedupe-title", html: html, focus: button,
                                   open: false });
    var dialog = modal.dialog, close = modal.close;
    var form = dialog.querySelector("form");
    if (!form) { close(); return; }
    var submit = form.querySelector("[data-dedupe-submit]");
    // Cada copia dice qué le pasará: la elegida se queda, las demás van a la papelera o, si su carpeta no
    // tiene, se eliminan para siempre (las de solo lectura, no se tocan)
    function update() {
      var drops = 0, forever = 0;
      form.querySelectorAll(".dedupe-copy").forEach(function (label) {
        var radio = label.querySelector('input[name="keep_copy"]');
        var choice = radio.checked ? "keep" : (label.dataset.removable === "1" ? "drop" : "locked");
        if (choice === "drop") {
          drops += 1;
          if (label.dataset.toTrash !== "1") forever += 1;
        }
        label.classList.toggle("is-keep", choice === "keep");
        label.querySelectorAll("[data-choice]").forEach(function (chip) { chip.hidden = chip.dataset.choice !== choice; });
      });
      submit.querySelector("span").textContent = forever
        ? (drops === 1 ? t("Delete 1 copy") : t("Delete %(num)s copies", { num: drops }))
        : (drops === 1 ? t("Send 1 copy to the trash") : t("Send %(num)s copies to the trash", { num: drops }));
      submit.disabled = drops === 0;
    }
    form.addEventListener("change", update);
    // jobs.js recoge el formulario al llegar el envío al documento; la ventana se cierra después
    form.addEventListener("submit", function () { setTimeout(close, 0); });
    update();
    dialog.showModal();
    var chosen = form.querySelector('input[name="keep_copy"]:checked');
    if (chosen) chosen.focus();
  }
})();
