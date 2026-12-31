// Tareas en segundo plano (web/views/jobs.py, core/jobs/): eliminar, mover y copiar varios, la papelera y «Ejecutar
// ahora» de Sistema → Mantenimiento (action «maintenance»: el título es la tarea, sin total la barra va y viene y el
// resultado son cifras que da el servidor, job.result). SW.jobs.start manda todo de una vez.
//
// Cada tarea abre una ventana con el porcentaje, la barra y lo último que ha hecho (✓) con lo que hace ahora; al
// acabar, un titular verde, ámbar o rojo y el informe (cada cifra con su icono, o lo que no se pudo). «Seguir en
// segundo plano» la cierra y deja la tarea como una línea en el panel de abajo a la izquierda (.job-dock), con su
// barra fina, que vuelve a abrir la ventana; ahí se apilan varias y siguen en cualquier página (la tarea sigue en el
// servidor aunque se cambie de carpeta o se cierre la pestaña). Al acabar, lo que enseña la página se pone al día: en
// Mantenimiento solo la fila de esa tarea ([data-jobs-reload] + #mt-task-<nombre>); en el explorador y la papelera, la
// página (SW.nav, sin recargar la web entera). En cada página se mira si quedan (solo si se empezó alguna:
// localStorage «sw.jobs»).
(function () {
  "use strict";

  // Si ``url`` lleva a la página en la que ya se está (la misma ruta; la consulta y el ancla no cuentan)
  function hereAlready(url) {
    try { return new URL(url, location.href).pathname === location.pathname; } catch (e) { return false; }
  }

  var SW = window.SW;
  var config = document.getElementById("jobs-config");
  if (!SW || !config) return;
  var base = JSON.parse(config.textContent).url;
  var t = SW.t;
  var KEY = "sw.jobs";
  var POLL_MS = 800;
  var cards = {};            // id → {job, el, parts, steps}: la línea de cada tarea en el panel
  var modal = null;          // la ventana abierta: {id, el, parts}
  var timer = null;

  var TITLES = {
    "delete": "Deleting %(num)s items", "move": "Moving %(num)s items", "copy": "Copying %(num)s items",
    "restore": "Restoring %(num)s items", "purge": "Deleting %(num)s items for good",
    "empty": "Emptying the trash (%(num)s items)", "orphan_delete": "Deleting a folder nobody uses",
    "finder_index_clear": "Emptying the search index",
    "dedupe": "Deleting %(num)s duplicate copies",
  };
  var FINISHED = {
    "delete": "%(done)s of %(total)s deleted.", "move": "%(done)s of %(total)s moved.",
    "copy": "%(done)s of %(total)s copied.", "restore": "%(done)s of %(total)s restored.",
    "purge": "%(done)s of %(total)s deleted for good.", "empty": "%(done)s of %(total)s deleted for good.",
    "orphan_delete": "%(done)s of %(total)s deleted for good.",
    "finder_index_clear": "%(done)s of %(total)s entries removed from the index.",
    "dedupe": "%(done)s of %(total)s copies deleted.",
  };
  var KIND_ICONS = { fixed: "wrench", warn: "alert", bad: "alert" };

  function running(job) { return job.state === "running"; }

  function titleOf(job) {
    return job.action === "maintenance" ? job.source_label : t(TITLES[job.action], { num: job.total });
  }

  function whereOf(job) {
    if (job.action === "maintenance") return "";
    return job.destination_label ? job.source_label + " → " + job.destination_label : job.source_label;
  }

  // Cuánto lleva: «3/10»; en mantenimiento, el porcentaje (sus pasos son internos: sitios × trozos…) o, si no se
  // sabe el total, cuántos lleva
  function countOf(job) {
    if (job.waiting) return t("Waiting for its turn");
    if (job.action !== "maintenance") return (job.done + job.failed) + "/" + job.total;
    if (job.percent !== null) return job.percent + " %";
    return job.done ? String(job.done) : "";
  }

  // «4 s», «2 min 10 s», «1 h 5 min»
  function duration(seconds) {
    var s = Math.max(0, Math.round(seconds || 0));
    if (s < 60) return s + " s";
    if (s < 3600) return Math.floor(s / 60) + " min" + (s % 60 ? " " + (s % 60) + " s" : "");
    return Math.floor(s / 3600) + " h" + (Math.floor((s % 3600) / 60) ? " " + Math.floor((s % 3600) / 60) + " min" : "");
  }

  // Lo que dice una tarea de archivos al acabar («12 de 12 eliminados. 12 fueron a la papelera.»)
  function summary(job) {
    var text = t(FINISHED[job.action], { done: job.done, total: job.total });
    if ((job.action === "delete" || job.action === "dedupe") && job.trashed) text += " " + t("%(num)s went to the trash.", { num: job.trashed });
    if (job.skipped) text += " " + t("%(num)s skipped: there was already one with that name.", { num: job.skipped });
    if (job.state === "cancelled") text += " " + t("Cancelled.");
    if (job.state === "stopped" || job.state === "failed") text += " " + t("Stopped: %(reason)s", { reason: job.reason });
    if (job.failed) text += " " + t("%(num)s could not be done.", { num: job.failed });
    return text;
  }

  // Cómo acabó, igual para todas: titular, tono (ok, warn, bad), una línea debajo y el informe (las cifras que piden
  // atención, notas y lo que no se pudo). Las de solo información: una sola, en la línea de debajo; más, en su propia
  // tabla (etiqueta | valor), no una detrás de otra en un párrafo
  function outcome(job) {
    if (job.action === "maintenance") {
      var r = job.result;
      if (!r) {
        return { headline: job.state === "cancelled" ? t("Cancelled.") : t("Stopped: %(reason)s", { reason: job.reason }),
          tone: "bad", detail: "", figures: [], info: [], notes: [], errors: [], tasks: [] };
      }
      var infos = r.figures.filter(function (f) { return f.kind === "info"; });
      return {
        headline: r.headline, tone: r.tone,
        detail: r.detail || (infos.length === 1 ? infos[0].label + ": " + infos[0].text : ""),
        figures: r.figures.filter(function (f) { return f.kind !== "info"; }),
        info: infos.length > 1 ? infos : [], notes: r.notes || [], errors: [],
        tasks: r.tasks || [], details: r.details || null,
      };
    }
    var bad = job.state === "stopped" || job.state === "failed";
    return { headline: summary(job), tone: bad ? "bad" : (job.failed || job.state === "cancelled" ? "warn" : "ok"),
      detail: whereOf(job), figures: [], info: [], notes: [], errors: job.errors || [], tasks: [] };
  }

  function remember() {
    SW.store(KEY, Object.keys(cards).length ? "1" : null);
  }

  // ------------------------------------------------------------------ las líneas del panel (segundo plano)

  function dock() {
    var box = document.querySelector(".job-dock");
    if (!box) {
      box = SW.el("div", "job-dock");
      box.setAttribute("role", "region");
      box.setAttribute("aria-label", t("Background jobs"));
      box.setAttribute("aria-live", "polite");
      document.body.appendChild(box);
    }
    return box;
  }

  function build(card) {
    var el = SW.el("div", "job-card");
    var open = SW.el("button", "job-card-open");
    open.type = "button";
    open.title = t("See how it is going");
    var state = SW.el("span", "job-card-state");
    var title = SW.el("span", "job-card-title");
    var count = SW.el("span", "job-card-count");
    open.appendChild(state);
    open.appendChild(title);
    open.appendChild(count);
    var close = SW.el("button", "job-card-close");
    close.type = "button";
    close.title = t("Close");
    close.setAttribute("aria-label", t("Close"));
    close.appendChild(SW.icon("x", "icon-sm"));
    var line = SW.el("span", "job-card-line");
    el.appendChild(open);
    el.appendChild(close);
    el.appendChild(line);
    open.addEventListener("click", function () { openModal(card); });
    close.addEventListener("click", function () { dismiss(card); });
    card.el = el;
    card.parts = { state: state, title: title, count: count, close: close, line: line };
    dock().appendChild(el);
  }

  function paint(card) {
    var job = card.job;
    var p = card.parts;
    var run = running(job);
    var o = run ? null : outcome(job);
    card.el.className = "job-card is-" + (run ? "running" : o.tone);
    card.el.hidden = !!(modal && modal.id === job.id);        // con su ventana abierta, la línea sobra
    p.state.textContent = "";
    p.state.appendChild(SW.icon(run ? (job.waiting ? "clock" : "sync") : (o.tone === "ok" ? "check-circle" : "alert"), "icon-sm" + (run && !job.waiting ? " is-spinning" : "")));
    p.title.textContent = titleOf(job);
    p.count.textContent = run ? countOf(job) : o.headline;
    p.close.hidden = run;
    var indeterminate = run && !job.waiting && job.percent === null;
    p.line.hidden = !run;
    p.line.style.width = (indeterminate ? 100 : job.percent || 0) + "%";
    p.line.classList.toggle("is-indeterminate", indeterminate);
    if (modal && modal.id === job.id) paintModal(card);
  }

  // ------------------------------------------------------------------ la ventana

  function openModal(card) {
    closeModal();
    var el = SW.el("dialog", "sw-modal job-modal");
    el.setAttribute("aria-labelledby", "job-modal-title");
    var top = SW.el("div", "job-top");
    var head = SW.el("div", "job-head");
    var title = SW.el("h2", "job-title");
    title.id = "job-modal-title";
    var pct = SW.el("span", "job-pct");
    head.appendChild(title);
    head.appendChild(pct);
    var where = SW.el("p", "job-where muted small");
    var bar = SW.el("div", "job-bar");
    var fill = SW.el("span");
    bar.appendChild(fill);
    var steps = SW.el("ul", "job-steps");
    // Los pasos de una tarea que los dice de antemano: la lista de comprobación común (la de registrar en Entra ID)
    var checks = SW.el("ul", "check-list job-checks");
    checks.hidden = true;
    var banner = SW.el("div", "job-banner");
    var bannerIcon = SW.el("span", "job-banner-icon");
    var bannerText = SW.el("div");
    var headline = SW.el("strong");
    var detail = SW.el("span", "small");
    bannerText.appendChild(headline);
    bannerText.appendChild(detail);
    banner.appendChild(bannerIcon);
    banner.appendChild(bannerText);
    var report = SW.el("div", "job-report");
    [head, where, bar, steps, checks, banner, report].forEach(function (n) { top.appendChild(n); });
    var foot = SW.el("div", "job-foot");
    var time = SW.el("span", "job-time muted small");
    var actions = SW.el("div", "job-actions");
    var stop = SW.el("button", "btn btn-ghost", t("Cancel"));
    var background = SW.el("button", "btn btn-primary", t("Keep working in the background"));
    var close = SW.el("button", "btn btn-primary", t("Close"));
    [stop, background, close].forEach(function (b) { b.type = "button"; actions.appendChild(b); });
    foot.appendChild(time);
    foot.appendChild(actions);
    el.appendChild(top);
    el.appendChild(foot);
    document.body.appendChild(el);
    modal = { id: card.job.id, el: el, parts: { title: title, pct: pct, where: where, bar: bar, fill: fill, steps: steps,
      checks: checks, banner: banner, bannerIcon: bannerIcon, headline: headline, detail: detail, report: report, time: time, stop: stop,
      background: background, close: close } };
    stop.addEventListener("click", function () {
      stop.disabled = true;
      SW.fetch(base + "/" + encodeURIComponent(card.job.id) + "/cancel", { method: "POST" }).then(SW.json)
        .then(update, function () { stop.disabled = false; });
    });
    background.addEventListener("click", closeModal);
    close.addEventListener("click", function () { dismiss(card); });
    el.addEventListener("cancel", function (e) {     // Esc: en marcha, a segundo plano; terminada, cerrar
      e.preventDefault();
      if (running(card.job)) closeModal(); else dismiss(card);
    });
    paint(card);
    el.showModal();
  }

  function closeModal() {
    if (!modal) return;
    var el = modal.el;
    var card = cards[modal.id];
    modal = null;
    if (el.open) el.close();
    if (el.parentNode) el.parentNode.removeChild(el);
    if (card) paint(card);                          // vuelve su línea al panel
  }

  function paintModal(card) {
    var job = card.job;
    var p = modal.parts;
    var run = running(job);
    var o = run ? null : outcome(job);
    modal.el.className = "sw-modal job-modal is-" + (run ? "running" : o.tone);
    p.title.textContent = titleOf(job);
    p.pct.textContent = run && !job.waiting && job.percent !== null ? job.percent + " %" : "";
    p.where.textContent = whereOf(job);
    p.where.hidden = !run || !p.where.textContent;
    p.bar.hidden = !run;
    var indeterminate = run && !job.waiting && job.percent === null;
    p.fill.style.width = (indeterminate ? 100 : job.percent || 0) + "%";
    p.fill.classList.toggle("is-indeterminate", indeterminate);
    // Una tarea que dice sus pasos de antemano (job.plan: la copia de seguridad): todos, los hechos con ✓, el de ahora
    // girando (si falló, ✗) y los que faltan, apagados; también al acabar. Si no, lo último que hizo (✓) y lo de ahora
    p.steps.textContent = "";
    p.checks.textContent = "";
    var planned = job.plan && job.plan.length;
    if (planned) {
      job.plan.forEach(function (step, i) {
        var kind = i < job.done || job.state === "done" ? "ok" : (i === job.done ? (run ? "pending" : "fail") : "unknown");
        var li = SW.el("li", kind);
        li.appendChild(SW.el("span", "", { ok: "✓", pending: "…", fail: "✕" }[kind] || "–"));
        li.appendChild(SW.el("span", "", step));
        p.checks.appendChild(li);
      });
    }
    p.checks.hidden = !planned;
    p.steps.hidden = true;
    var shown = run && !planned ? card.steps.slice(-4) : [];
    shown.forEach(function (step, i) {
      var now = i === shown.length - 1 && step === job.current_item;
      var li = SW.el("li", now ? "is-now" : "is-done");
      li.appendChild(SW.icon(now ? "sync" : "check", "icon-sm"));
      li.appendChild(SW.el("span", "", step));
      p.steps.appendChild(li);
    });
    if (!planned) p.steps.hidden = !shown.length;
    // Terminada: el titular y el informe
    p.banner.hidden = run;
    p.report.textContent = "";
    if (!run) {
      p.bannerIcon.textContent = "";
      p.bannerIcon.appendChild(SW.icon(o.tone === "ok" ? "check-circle" : "alert"));
      p.headline.textContent = o.headline;
      p.detail.textContent = o.detail;
      p.detail.hidden = !o.detail;
      if (o.figures.length) {
        var dl = SW.el("dl", "job-figures");
        o.figures.forEach(function (f) {
          var zero = f.value ? "" : " is-zero";
          var dt = SW.el("dt", "is-" + f.kind + zero);
          dt.appendChild(SW.icon(f.value ? KIND_ICONS[f.kind] : "check", "icon-sm"));
          dt.appendChild(SW.el("span", "", f.label));
          dl.appendChild(dt);
          var dd = SW.el("dd", "is-" + f.kind + zero);
          if (f.url) {                              // la auditoría de sus casos, o la página del detalle
            var a = SW.el("a", "", f.text);
            a.href = f.url;
            dd.appendChild(a);
          } else dd.textContent = f.text;
          dl.appendChild(dd);
        });
        p.report.appendChild(dl);
      }
      if (o.info.length) {                          // las de solo información, una por fila
        var facts = SW.el("dl", "job-figures job-info");
        o.info.forEach(function (f) {
          facts.appendChild(SW.el("dt", "", f.label));
          var dd = SW.el("dd", "");
          if (f.url) {
            var link = SW.el("a", "", f.text);
            link.href = f.url;
            dd.appendChild(link);
          } else dd.textContent = f.text;
          facts.appendChild(dd);
        });
        p.report.appendChild(facts);
      }
      if (o.tasks.length) {                         // varias tareas: una línea cada una con su titular
        var list = SW.el("dl", "job-figures job-tasks");
        o.tasks.forEach(function (one) {
          var dt = SW.el("dt", "is-" + one.tone);
          dt.appendChild(SW.icon(one.tone === "ok" ? "check-circle" : "alert", "icon-sm"));
          if (one.details && one.tone !== "ok" && !hereAlready(one.details.url)) {   // lo que pide atención: a donde verlo
            var link = SW.el("a", "", one.label);
            link.href = one.details.url;
            link.title = t("See the detail in %(page)s", { page: one.details.label });
            dt.appendChild(link);
          } else dt.appendChild(SW.el("span", "", one.label));
          list.appendChild(dt);
          list.appendChild(SW.el("dd", "is-" + one.tone, one.headline));
        });
        p.report.appendChild(list);
      }
      o.notes.forEach(function (n) { p.report.appendChild(SW.el("p", "job-note", n)); });
      // «Ver el detalle en…»: no si ya se está en esa página (p. ej. «Actualizar ahora» en Sistema → Buscador); sí
      // desde Mantenimiento, de donde se lanzan todas
      if (o.details && !hereAlready(o.details.url)) {
        var more = SW.el("a", "job-details", t("See the detail in %(page)s", { page: o.details.label }) + " →");
        more.href = o.details.url;
        p.report.appendChild(more);
      }
      if (o.errors.length) {
        var ul = SW.el("ul", "job-errors small");
        o.errors.forEach(function (e) {      // con el nombre delante, si el motivo no lo dice ya
          ul.appendChild(SW.el("li", "text-danger", e.error.indexOf(e.name) < 0 ? e.name + ": " + e.error : e.error));
        });
        p.report.appendChild(ul);
      }
    }
    p.report.hidden = run || !p.report.childNodes.length;
    p.time.textContent = run && job.waiting ? countOf(job) : run
      ? [job.action === "maintenance" ? "" : countOf(job), t("Running…"), duration(job.duration_seconds)].filter(Boolean).join(" · ")
      : t("Took %(time)s", { time: duration(job.duration_seconds) });
    p.stop.hidden = !run || job.cancellable === false;
    p.background.hidden = !run;
    p.close.hidden = run;
  }

  // ------------------------------------------------------------------ al acabar

  // Lo que enseña la página, al día. En Mantenimiento, solo las filas de sus tareas (la última vez y lo que
  // encontraron), traídas de la página sin tocar el resto; en el explorador y la papelera, la página (sin recargar la
  // web entera)
  function refreshPage(job) {
    // Una página que dice qué partes renovar (data-jobs-swap="#a, #b": Seguridad → Integridad tras «Comprobar ahora»):
    // solo lo que cambia en ellas (patch.js), sin tocar lo demás (un formulario a medias sigue igual)
    var parts = document.querySelector("[data-jobs-swap]");
    if (parts && SW.patchParts) {
      SW.pageDocument().then(function (fresh) {
        SW.splitSelectors(parts.getAttribute("data-jobs-swap")).forEach(function (part) { SW.patchParts(part, fresh); });
      }).catch(function () { /* sin red: ya se verá */ });
      return;
    }
    var table = document.querySelector("[data-jobs-reload]");
    if (table && job.action === "maintenance") {
      if (!(job.tasks || []).length) return;
      SW.page(window.location.href).then(function (r) { return r.ok ? r.text() : null; }).then(function (html) {
        if (!html) return;
        var doc = new DOMParser().parseFromString(html, "text/html");
        var swap = function (old, fresh) { old.replaceWith(fresh); if (SW.wire) SW.wire(fresh); };
        // Una vista en la que una tarea sale en dos sitios o cambia de sitio: entera
        var whole = table.getAttribute("data-jobs-reload") === "whole";
        if (!whole) {
          whole = job.tasks.some(function (name) {
            var sel = '[data-task-part="' + name + '"]';
            var olds = document.querySelectorAll(sel);
            var fresh = doc.querySelectorAll(sel);
            if (!olds.length || olds.length !== fresh.length) return true;
            Array.prototype.forEach.call(olds, function (old, i) { swap(old, fresh[i]); });
            return false;
          });
        }
        if (whole) {
          var fresh = doc.querySelector("[data-jobs-reload]");
          var current = document.querySelector("[data-jobs-reload]");
          if (fresh && current) swap(current, fresh);
        }
        document.dispatchEvent(new CustomEvent("sw:jobs-refreshed"));
      }).catch(function () { /* sin red: ya se verá al volver a la página */ });
      return;
    }
    if (!(document.getElementById("file-table") || document.querySelector(".trash-page, [data-jobs-reload-page]"))) return;
    if (SW.nav) SW.nav.reload(); else window.location.reload();
  }

  // Visto el resultado: fuera del panel y de la lista del servidor
  function dismiss(card) {
    if (modal && modal.id === card.job.id) closeModal();
    if (card.el && card.el.parentNode) card.el.parentNode.removeChild(card.el);
    delete cards[card.job.id];
    remember();
    SW.fetch(base + "/" + encodeURIComponent(card.job.id) + "/dismiss", { method: "POST" }).catch(function () { /* da igual */ });
  }

  // ------------------------------------------------------------------ preguntar cómo va

  function show(job) {
    var card = cards[job.id];
    if (!card) {
      card = cards[job.id] = { job: job, steps: [] };
      build(card);
    }
    card.job = job;
    // Lo que va haciendo, para la lista de la ventana (lo último, con ✓, y lo de ahora)
    if (running(job) && job.current_item && card.steps[card.steps.length - 1] !== job.current_item) {
      card.steps.push(job.current_item);
      if (card.steps.length > 20) card.steps.shift();
    }
    paint(card);
    return card;
  }

  function update(job) {
    var was = cards[job.id] && cards[job.id].job;
    show(job);
    if (was && running(was) && !running(job)) refreshPage(job);
    remember();
  }

  function poll() {
    clearTimeout(timer);
    var ids = Object.keys(cards).filter(function (id) { return running(cards[id].job); });
    if (!ids.length) return;
    Promise.all(ids.map(function (id) {
      return SW.getJSON(base + "/" + encodeURIComponent(id)).then(update, function () {
        // Ya no existe (el servicio se reinició): se olvida
        if (cards[id]) dismiss(cards[id]);
      });
    })).then(function () { timer = setTimeout(poll, POLL_MS); });
  }

  function start(payload) {
    return SW.fetch(base, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
      .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); })
      .then(function (res) {
        if (!res.ok) { SW.error(res.data.error || t("Network error.")); return null; }
        openModal(show(res.data));
        if (!running(res.data)) refreshPage(res.data);      // ya acabó (muy rápida)
        remember();
        poll();
        return res.data;
      }, function () { SW.error(t("Network error.")); return null; });
  }

  // Al cargar cualquier página: las que quedaban (solo si se empezó alguna), como líneas del panel
  if (SW.store(KEY)) {
    SW.getJSON(base).then(function (data) {
      (data.jobs || []).slice().reverse().forEach(show);
      remember();
      poll();
    }, function () { /* sin sesión o sin red: ya se verá */ });
  }

  // Un formulario con data-job (post_button(job=…)): con JavaScript no se envía, se hace como tarea con su barra (lo
  // que lleva es lo que se manda a POST /jobs): borrar una carpeta, eliminar algo grande de la papelera, vaciarla,
  // «Ejecutar ahora». Va después de su confirmación (common.js: el primer envío lo para js-confirm y el confirmado
  // llega aquí)
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || !f.dataset || !f.dataset.job || e.defaultPrevented) return;
    e.preventDefault();
    var payload = JSON.parse(f.dataset.job);
    if (f.dataset.jobList) {                        // las casillas marcadas (también las de fuera, con form=…)
      payload.items = Array.prototype.filter.call(f.elements, function (el) {
        return el.name === f.dataset.jobList && el.checked && !el.disabled;
      }).map(function (el) { return el.value; });
      if (!payload.items.length) { SW.error(t("Nothing selected.")); return; }
    }
    if (f.dataset.jobFields) {                      // otros campos del formulario (la ventana «Quedarme con una»)
      f.dataset.jobFields.split(" ").forEach(function (name) {
        var el = f.elements[name];
        if (!el) return;
        payload[name] = el.type === "checkbox" ? el.checked : el.value;
      });
    }
    var forever = f.querySelector('input[name="forever"]');
    if (forever) {                                  // «Eliminar para siempre» en el modal (common.js lo añade)
      payload.forever = forever.value === "1";
      forever.remove();
    }
    start(payload);
  });

  SW.jobs = { start: start };
})();
