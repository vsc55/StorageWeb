// Tareas de archivos en segundo plano (web/views/jobs.py, core/jobs.py): eliminar, mover y copiar varios. SW.jobs.start
// manda todo de una vez y abre un modal con la barra (cuántos, el que va, los que no pudo, Cancelar); «Seguir en
// segundo plano» lo deja en un aviso abajo a la izquierda que se ve en cualquier página (la tarea sigue en el servidor
// aunque se cambie de carpeta o se cierre la pestaña). En cada página se mira si quedan (solo si se empezó alguna:
// localStorage «sw.jobs») y al acabar se enseña el resultado.
(function () {
  "use strict";

  var SW = window.SW;
  var config = document.getElementById("jobs-config");
  if (!SW || !config) return;
  var base = JSON.parse(config.textContent).url;
  var t = SW.t;
  var KEY = "sw.jobs";
  var POLL_MS = 800;
  var watched = {};          // id → {job, chip}
  var dialog = null;         // el modal abierto: {id, el, parts}
  var timer = null;

  var TITLES = {
    "delete": "Deleting %(num)s items", "move": "Moving %(num)s items", "copy": "Copying %(num)s items",
    "restore": "Restoring %(num)s items", "purge": "Deleting %(num)s items for good",
    "empty": "Emptying the trash (%(num)s items)",
  };
  var FINISHED = {
    "delete": "%(done)s of %(total)s deleted.", "move": "%(done)s of %(total)s moved.",
    "copy": "%(done)s of %(total)s copied.", "restore": "%(done)s of %(total)s restored.",
    "purge": "%(done)s of %(total)s deleted for good.", "empty": "%(done)s of %(total)s deleted for good.",
  };

  function running(job) { return job.state === "running"; }

  function summary(job) {
    var text = t(FINISHED[job.action], { done: job.done, total: job.total });
    if (job.action === "delete" && job.trashed) text += " " + t("%(num)s went to the trash.", { num: job.trashed });
    if (job.state === "cancelled") text += " " + t("Cancelled.");
    if (job.state === "stopped" || job.state === "failed") text += " " + t("Stopped: %(reason)s", { reason: job.reason });
    if (job.failed) text += " " + t("%(num)s could not be done.", { num: job.failed });
    return text;
  }

  function remember() {
    SW.store(KEY, Object.keys(watched).length ? "1" : null);
  }

  // ------------------------------------------------------------------ el aviso de la esquina

  function chips() {
    var box = document.querySelector(".job-chips");
    if (!box) {
      box = SW.el("div", "job-chips");
      box.setAttribute("aria-live", "polite");
      document.body.appendChild(box);
    }
    return box;
  }

  function paintChip(entry) {
    var job = entry.job;
    if (!entry.chip) {
      entry.chip = SW.el("button", "job-chip");
      entry.chip.type = "button";
      entry.chip.addEventListener("click", function () { open(entry.job); });
      chips().appendChild(entry.chip);
    }
    var chip = entry.chip;
    chip.textContent = "";
    chip.classList.toggle("is-done", !running(job));
    chip.classList.toggle("has-errors", !!job.failed || job.state === "stopped" || job.state === "failed");
    chip.appendChild(SW.icon(running(job) ? "sync" : (job.failed ? "alert" : "check-circle"), "icon-sm"));
    var label = running(job) ? t(TITLES[job.action], { num: job.total }) + " · " + (job.done + job.failed) + "/" + job.total
      : summary(job);
    chip.appendChild(SW.el("span", "job-chip-text", label));
    chip.title = running(job) ? t("See how it is going") : t("See the result");
    var bar = SW.el("span", "job-chip-bar");
    bar.style.width = job.percent + "%";
    chip.appendChild(bar);
  }

  function hideChip(entry) {
    if (entry.chip && entry.chip.parentNode) entry.chip.parentNode.removeChild(entry.chip);
    entry.chip = null;
  }

  // ------------------------------------------------------------------ el modal

  function open(job) {
    closeDialog();
    var entry = watched[job.id];
    if (entry) hideChip(entry);
    var el = SW.el("dialog", "sw-modal is-wide job-modal");
    el.setAttribute("aria-labelledby", "job-title");
    var form = SW.el("form");
    form.method = "dialog";
    var title = SW.el("p", "sw-modal-message sw-modal-title");
    title.id = "job-title";
    var where = SW.el("p", "muted small job-where");
    // La misma barra que el modal de vulnerabilidades (admin/advisories.js)
    var progress = SW.el("div", "progress-panel");
    var bar = SW.el("progress", "sw-progress");
    var label = SW.el("p", "muted small");
    progress.appendChild(bar);
    progress.appendChild(label);
    var current = SW.el("p", "muted small job-current");
    var result = SW.el("p", "job-result");
    var errors = SW.el("ul", "job-errors small");
    var actions = SW.el("div", "sw-modal-actions");
    var background = SW.el("button", "btn btn-ghost");
    background.appendChild(SW.icon("clock", "icon-sm"));
    background.appendChild(document.createTextNode(t("Keep working in the background")));
    background.type = "button";
    var stop = SW.el("button", "btn btn-danger", t("Cancel"));
    stop.type = "button";
    var close = SW.el("button", "btn btn-primary", t("Close"));
    close.type = "button";
    actions.appendChild(background);
    actions.appendChild(stop);
    actions.appendChild(close);
    [title, where, progress, current, result, errors, actions].forEach(function (n) { form.appendChild(n); });
    el.appendChild(form);
    document.body.appendChild(el);
    dialog = { id: job.id, el: el, parts: { title: title, where: where, bar: bar, label: label, current: current,
      result: result, errors: errors, background: background, stop: stop, close: close } };
    background.addEventListener("click", function () { toBackground(); });
    stop.addEventListener("click", function () {
      stop.disabled = true;
      SW.fetch(base + "/" + encodeURIComponent(job.id) + "/cancel", { method: "POST" }).then(SW.json)
        .then(update, function () { stop.disabled = false; });
    });
    close.addEventListener("click", function () { finish(dialog && watched[dialog.id] ? watched[dialog.id].job : job); });
    el.addEventListener("cancel", function (e) {     // Esc: lo mismo que cerrar o dejarlo en segundo plano
      e.preventDefault();
      var cur = watched[job.id] ? watched[job.id].job : job;
      if (running(cur)) toBackground(); else finish(cur);
    });
    paintDialog(job);
    el.showModal();
  }

  function paintDialog(job) {
    if (!dialog || dialog.id !== job.id) return;
    var p = dialog.parts;
    p.title.textContent = t(TITLES[job.action], { num: job.total });
    p.where.textContent = job.destination ? job.source + " → " + job.destination : job.source;
    p.bar.max = job.total || 1;
    p.bar.value = job.done + job.failed;
    p.label.textContent = (job.done + job.failed) + " / " + job.total;
    p.current.textContent = running(job) && job.current ? t("Now: %(name)s", { name: job.current }) : "";
    p.current.hidden = !p.current.textContent;
    p.result.textContent = running(job) ? "" : summary(job);
    p.result.hidden = running(job);
    p.errors.textContent = "";
    (job.errors || []).forEach(function (e) { p.errors.appendChild(SW.el("li", "text-danger", e)); });
    p.errors.hidden = !(job.errors || []).length;
    p.background.hidden = !running(job);
    p.stop.hidden = !running(job);
    p.close.hidden = running(job);
  }

  function closeDialog() {
    if (!dialog) return;
    var el = dialog.el;
    dialog = null;
    if (el.open) el.close();
    if (el.parentNode) el.parentNode.removeChild(el);
  }

  function toBackground() {
    var id = dialog && dialog.id;
    closeDialog();
    if (id && watched[id]) paintChip(watched[id]);
  }

  // Visto el resultado: fuera de la lista y, en el explorador, la carpeta otra vez (ya no es la misma)
  function finish(job) {
    closeDialog();
    var entry = watched[job.id];
    if (entry) hideChip(entry);
    delete watched[job.id];
    remember();
    SW.fetch(base + "/" + encodeURIComponent(job.id) + "/dismiss", { method: "POST" }).catch(function () { /* da igual */ });
    if (document.getElementById("file-table") || document.querySelector(".trash-page")) {
      if (SW.nav) SW.nav.reload(); else window.location.reload();
    }
  }

  // ------------------------------------------------------------------ preguntar cómo va

  function update(job) {
    var entry = watched[job.id] || (watched[job.id] = { job: job, chip: null });
    var was = entry.job;
    entry.job = job;
    if (dialog && dialog.id === job.id) paintDialog(job);
    else {
      paintChip(entry);
      if (was && running(was) && !running(job)) SW.notify(summary(job), job.failed || job.state !== "done" ? "error" : "info");
    }
    remember();
  }

  function poll() {
    clearTimeout(timer);
    var ids = Object.keys(watched).filter(function (id) { return running(watched[id].job); });
    if (!ids.length) return;
    Promise.all(ids.map(function (id) {
      return SW.getJSON(base + "/" + encodeURIComponent(id)).then(update, function () {
        // Ya no existe (el servicio se reinició): se olvida
        if (watched[id]) { hideChip(watched[id]); delete watched[id]; remember(); }
      });
    })).then(function () { timer = setTimeout(poll, POLL_MS); });
  }

  function start(payload) {
    return SW.fetch(base, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
      .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); })
      .then(function (res) {
        if (!res.ok) { SW.error(res.data.error || res.data.message || t("Network error.")); return null; }
        watched[res.data.id] = { job: res.data, chip: null };
        remember();
        open(res.data);
        poll();
        return res.data;
      }, function () { SW.error(t("Network error.")); return null; });
  }

  // Al cargar cualquier página: las que quedaban (solo si se empezó alguna)
  if (SW.store(KEY)) {
    SW.getJSON(base).then(function (data) {
      (data.jobs || []).forEach(function (job) { watched[job.id] = { job: job, chip: null }; paintChip(watched[job.id]); });
      remember();
      poll();
    }, function () { /* sin sesión o sin red: ya se verá */ });
  }

  // Un formulario con data-job (post_button(job=…)): con JavaScript no se envía, se hace como tarea con su barra (lo
  // que lleva es lo que se manda a POST /jobs): borrar una carpeta, eliminar algo grande de la papelera, vaciarla. Va
  // después de su confirmación (common.js: el primer envío lo para js-confirm y el confirmado llega aquí)
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || !f.dataset || !f.dataset.job || e.defaultPrevented) return;
    e.preventDefault();
    var payload = JSON.parse(f.dataset.job);
    var forever = f.querySelector('input[name="forever"]');
    if (forever) {                                  // «Eliminar para siempre» en el modal (common.js lo añade)
      payload.forever = forever.value === "1";
      forever.remove();
    }
    start(payload);
  });

  SW.jobs = { start: start };
})();
