// Buscar → Duplicados (H2) y la consulta «duplicados:» (H1): desplegar las copias de una fila, marcarlas todas y la
// ventana «Quedarme con una» (H4). La ventana se pide al servidor (files.search_duplicates_resolve); su formulario lo
// envía jobs.js como tarea en segundo plano (data-job + data-job-fields: POST /jobs dedupe).
(function () {
  "use strict";

  var t = window.SW.t;

  window.SW.component("#dup-table", function (table, ctx) {
    ctx.on(table, "click", function (e) {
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
      ctx.on(all, "change", function () {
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
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { open(html, button); })
      .catch(function () { window.SW.error(t("Network error.")); })
      .then(function () { button.disabled = false; });
  }, true);

  function open(html, button) {
    var dialog = window.SW.el("dialog", "sw-modal is-wide dedupe-modal");
    dialog.setAttribute("aria-labelledby", "dedupe-title");
    var tpl = document.createElement("template");
    tpl.innerHTML = html;
    dialog.appendChild(tpl.content);
    var form = dialog.querySelector("form");
    if (!form) return;
    var submit = form.querySelector("[data-dedupe-submit]");
    document.body.appendChild(dialog);
    window.SW.onLeave(function () { if (dialog.open) dialog.close(); dialog.remove(); });   // al irse sin recargar
    window.SW.wire(dialog);

    function close() {
      if (dialog.open) dialog.close();
      dialog.remove();
      button.focus();
    }
    // Cada copia dice qué le pasará: la elegida se queda, las demás van a la papelera (las de solo lectura, no)
    function update() {
      var drops = 0;
      form.querySelectorAll(".dedupe-copy").forEach(function (label) {
        var radio = label.querySelector('input[name="keep"]');
        var state = radio.checked ? "keep" : (label.dataset.removable === "1" ? "drop" : "locked");
        if (state === "drop") drops += 1;
        label.classList.toggle("is-keep", state === "keep");
        label.querySelectorAll("[data-state]").forEach(function (chip) { chip.hidden = chip.dataset.state !== state; });
      });
      submit.querySelector("span").textContent = drops === 1 ? t("Send 1 copy to the trash")
        : t("Send %(num)s copies to the trash", { num: drops });
      submit.disabled = drops === 0;
    }
    form.addEventListener("change", update);
    dialog.addEventListener("cancel", function (e) { e.preventDefault(); close(); });   // Esc
    dialog.querySelectorAll("[data-dedupe-close]").forEach(function (b) { b.addEventListener("click", close); });
    // jobs.js recoge el formulario al llegar el envío al documento; la ventana se cierra después
    form.addEventListener("submit", function () { setTimeout(close, 0); });
    update();
    dialog.showModal();
    var chosen = form.querySelector('input[name="keep"]:checked');
    if (chosen) chosen.focus();
  }
})();
