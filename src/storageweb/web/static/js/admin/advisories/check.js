// Seguridad → Vulnerabilidades: «Comprobar ahora» y su ventana. La comprobación la empieza el servidor (un hilo: sigue
// aunque se cierre la página) y aquí se sigue con su barra partida en tres fases, a quién se pregunta y el tiempo;
// «Seguir en segundo plano» la cierra y «Ver el progreso» la vuelve a abrir; al acabar, el resultado ahí mismo y la
// página con él. Lo que comparte con la tabla (la clave de sus filtros), en window.SW.advisories (advisories.js).
(function () {
  "use strict";

  window.SW.component("#advisories-form", function (form, scope) {
  var t = window.SW.t;
  var el = window.SW.el;
  var startBtn = document.getElementById("advisories-start");
  var showBtn = document.getElementById("advisories-show");
  var running = document.getElementById("advisories-running");
  var statusUrl = form.dataset.statusUrl;

  var panel = null;        // las piezas del modal mientras está abierto
  var polling = null;
  // Cada comprobación lanzada desde aquí es una vuelta: lo que llega tarde de la anterior (una respuesta de estado que
  // tardó, los pasos del final del modal) ya no toca nada de la nueva
  var round = 0;
  var libraries = 0;       // cuántas se comprueban (el total de la primera fase)

  // Las tres fases, con el ancho de su trozo de barra (las versiones son casi todo el tiempo) y a quién preguntan
  var STEPS = [["versions", 3, "Versions"], ["vulnerabilities", 1.5, "Vulnerabilities"], ["details", 2, "Severity"]];
  var STEP_MS = 650;       // lo que se deja ver cada tramo que acabó demasiado deprisa para verlo (OSV contesta en una)
  var SOURCES = [["pypi.org", "versions"], ["registry.npmjs.org", "versions"], ["api.osv.dev", "osv"]];
  var DOING = {
    versions: "Asking for the newest versions (PyPI and npm)…",
    vulnerabilities: "Asking the vulnerability database (OSV.dev)…",
    details: "Severity of each vulnerability: %(done)s of %(total)s"
  };

  // Mientras dura, la banda pasa a «comprobando» (gris, su icono gira) y en lugar de «Comprobar ahora», «Ver el progreso»
  var bandState = (form.className.match(/is-(ok|updates|bad|severe|idle|running)/) || [])[1] || "idle";
  function setBusy(busy) {
    startBtn.disabled = busy;
    (document.getElementById("advisories-split") || startBtn).hidden = busy;     // con su menú
    showBtn.hidden = !busy;
    running.hidden = !busy;
    form.classList.remove("is-" + bandState, "is-running");
    form.classList.add(busy ? "is-running" : "is-" + (bandState === "running" ? "idle" : bandState));
    var use = form.querySelector(".adv-band-ic use");
    if (busy && use) use.setAttribute("href", "#i-sync");
  }

  function clock(seconds) {
    seconds = Math.max(0, Math.round(seconds));
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }
  function since(iso, until) {
    var from = Date.parse(iso || "");
    return isNaN(from) ? 0 : ((until ? Date.parse(until) : Date.now()) - from) / 1000;
  }
  function names(list) {
    list = list || [];
    return list.slice(0, 3).join(", ") + (list.length > 3 ? " " + t("+%(num)s", { num: list.length - 3 }) : "");
  }

  // El modal (diseño D): a quién se pregunta, una barra partida en las tres fases y el tiempo; al acabar (E), el
  // resultado ahí mismo y, al cerrarlo, la página con él
  function openPanel() {
    if (panel) return;
    var dialog = el("dialog", "sw-modal adv-check-modal");
    dialog.setAttribute("aria-labelledby", "adv-check-title");
    var head = el("div", "adv-check-head");
    var ic = el("span", "icon-box is-big is-round is-running");
    ic.appendChild(window.SW.icon("sync", "icon"));
    var title = el("h2", "adv-check-title");
    title.id = "adv-check-title";
    title.textContent = t("Checking the libraries");
    head.appendChild(ic);
    head.appendChild(title);
    var sub = el("p", "adv-check-sub");
    sub.setAttribute("aria-live", "polite");
    var body = el("div", "adv-check-body");
    var sources = el("div", "adv-check-sources");
    SOURCES.forEach(function (src) {
      var chip = el("span", "adv-check-src");
      chip.setAttribute("data-step", src[1]);
      chip.appendChild(window.SW.icon("check", "icon-sm"));
      chip.appendChild(document.createTextNode(src[0]));
      sources.appendChild(chip);
    });
    var bars = el("div", "adv-check-bars");
    bars.setAttribute("role", "progressbar");
    bars.setAttribute("aria-valuemin", "0");
    bars.setAttribute("aria-valuemax", "100");
    bars.setAttribute("aria-labelledby", "adv-check-title");
    var labels = el("div", "adv-check-labels");
    var segs = [], marks = [];
    STEPS.forEach(function (step) {
      var seg = el("span", "adv-check-seg");
      seg.style.flexGrow = step[1];
      seg.appendChild(el("span"));
      bars.appendChild(seg);
      segs.push(seg);
      var mark = el("span", "adv-check-label");
      mark.style.flexGrow = step[1];
      labels.appendChild(mark);
      marks.push(mark);
    });
    var note = el("p", "adv-check-note");
    note.textContent = t("Only the names and versions of the libraries go out; nothing about this server.");
    [sources, bars, labels, note].forEach(function (n) { body.appendChild(n); });
    var foot = el("div", "adv-check-foot");
    var time = el("span", "adv-check-time");
    time.appendChild(window.SW.icon("clock", "icon-sm"));
    var timeText = el("span");
    time.appendChild(timeText);
    var away = el("button", "btn");
    away.type = "button";
    away.setAttribute("data-adv-background", "");
    away.title = t("It goes on in the server even if you close this or leave the page.");
    away.textContent = t("Continue in the background");
    away.addEventListener("click", function () { dialog.close(); });
    foot.appendChild(time);
    foot.appendChild(el("span", "adv-check-grow"));
    foot.appendChild(away);
    [head, sub, body, foot].forEach(function (n) { dialog.appendChild(n); });
    document.body.appendChild(dialog);
    panel = { dialog: dialog, ic: ic, title: title, sub: sub, body: body, foot: foot, sources: sources, segs: segs,
              marks: marks, bars: bars, time: timeText, done: false, reload: false };
    dialog.addEventListener("close", function () {
      var was = panel;
      panel = null;                                   // cerrado: la comprobación sigue (o ya acabó)
      dialog.remove();
      if (was && was.reload) reloadPage();
    });
    dialog.showModal();
    away.focus();
    refresh();
  }

  function paint(job) {
    if (!panel || panel.done) return;
    var at = STEPS.map(function (s) { return s[0]; }).indexOf(job.phase);
    panel.at = at;
    if (job.phase === "versions" && job.total) libraries = job.total;
    STEPS.forEach(function (step, i) {
      var seg = panel.segs[i], fill = seg.firstChild;
      var busy = i === at && step[0] === "vulnerabilities";
      seg.classList.toggle("is-done", i < at);
      seg.classList.toggle("is-busy", busy);
      fill.style.width = i < at || busy ? "100%" : (i === at && job.total ? Math.round(100 * job.done / job.total) + "%" : "0");
      var mark = panel.marks[i];
      mark.className = "adv-check-label" + (i < at ? " is-done" : "") + (i === at ? " is-now" : "");
      mark.textContent = step[0] === "versions" && libraries ? t("Versions · %(num)s", { num: libraries }) : t(step[2]);
    });
    panel.bars.setAttribute("aria-valuenow", String(job.percent || 0));
    panel.sources.querySelectorAll("[data-step]").forEach(function (chip) {
      var mine = chip.getAttribute("data-step") === "versions" ? at === 0 : at > 0;
      chip.classList.toggle("is-now", mine);
      chip.classList.toggle("is-done", chip.getAttribute("data-step") === "versions" && at > 0);
    });
    var doing = DOING[job.phase];
    panel.sub.textContent = doing ? t(doing, { done: job.done || 0, total: job.total || 0 }) : t("Starting…");
    panel.time.textContent = clock(since(job.started_at));
  }

  // Al acabar con el modal abierto (diseño E): el resultado y lo que se puede hacer con él
  function showResult(job) {
    var s = job.summary || {};
    panel.done = true;
    panel.reload = true;                              // al cerrarlo, la página con el resultado
    var failed = !s.vulns_ok;
    var bad = failed || s.vuln_total > 0;
    panel.ic.className = "icon-box is-big is-round " + (bad ? "is-bad" : "is-ok");
    panel.ic.textContent = "";
    panel.ic.appendChild(window.SW.icon(bad ? "alert" : "check-circle", "icon"));
    panel.title.textContent = s.vulns_error === "failed" ? t("The check failed") : (failed ? t("Could not finish") : t("Check finished"));
    panel.sub.textContent = "";
    panel.sub.hidden = true;
    panel.body.textContent = "";
    var result = el("div", "adv-check-result " + (bad ? "is-bad" : "is-ok"));
    var head = el("strong");
    var detail = el("span", "small muted");
    if (s.vulns_error === "failed") {
      head.textContent = t("Something went wrong: the previous result is kept.");
    } else if (failed) {
      head.textContent = t("The vulnerability database did not answer");
      detail.textContent = t("The newest versions were checked (%(error)s).", { error: s.vulns_error_text || "" });
    } else {
      head.textContent = headline(s);
      detail.textContent = t("%(num)s libraries in %(time)s", { num: s.checked_count || libraries, time: clock(since(job.started_at, job.finished_at)) });
    }
    result.appendChild(head);
    if (detail.textContent) result.appendChild(detail);
    panel.body.appendChild(result);
    if (!failed) {
      var facts = el("dl", "adv-check-facts");
      [[t("With vulnerabilities"), s.vulnerable], [t("With a newer version"), s.behind_names]].forEach(function (f) {
        if (!f[1] || !f[1].length) return;
        facts.appendChild(el("dt", "", f[0]));
        facts.appendChild(el("dd", "", names(f[1])));
      });
      if (facts.children.length) panel.body.appendChild(facts);
    }
    panel.foot.textContent = "";
    panel.foot.appendChild(el("span", "adv-check-grow"));
    var close = el("button", "btn", t("Close"));
    close.type = "button";
    close.addEventListener("click", function () { panel.dialog.close(); });
    panel.foot.appendChild(close);
    var main = null;
    if (failed) {
      main = el("button", "btn btn-primary", t("Try again"));
      main.addEventListener("click", function () {
        panel.reload = false;
        panel.dialog.close();
        start();
      });
    } else if (s.vuln_total) {
      var only = "vulns";
      main = el("button", "btn btn-primary", t("See the ones with vulnerabilities"));
      main.addEventListener("click", function () {
        window.SW.store(window.SW.advisories.FILTER_KEY, only);            // la tabla, con solo esas
        panel.reload = false;
        panel.dialog.close();
        var url = new URL(window.location.href);
        url.searchParams.set("view", "table");
        url.hash = "advisories";
        if (window.SW.nav) window.SW.nav.go(url.toString()); else window.location.href = url.toString();
      });
    }
    if (main) {
      main.type = "button";
      panel.foot.appendChild(main);
      main.focus();
    } else {
      close.classList.add("btn-primary");
      close.focus();
    }
  }

  // «1 vulnerabilidad conocida · 6 con una versión más nueva», «Todo en orden»…
  function headline(s) {
    var parts = [];
    if (s.vuln_total) parts.push(s.vuln_total === 1 ? t("1 known vulnerability") : t("%(num)s known vulnerabilities", { num: s.vuln_total }));
    else parts.push(s.behind || s.unknown ? t("No known vulnerability") : t("Everything in order"));
    if (s.behind) parts.push(s.behind === 1 ? t("1 with a newer version") : t("%(num)s with newer versions", { num: s.behind }));
    if (s.unknown) parts.push(t("%(num)s without knowing the newest version", { num: s.unknown }));
    return parts.join(" · ");
  }

  function reloadPage() {
    if (window.SW.nav) window.SW.nav.reload(); else window.location.reload();
  }

  // Al acabar: si no hay nada de seguridad (todo al día, o solo versiones nuevas), el modal se cierra solo y la página
  // se pone al día con un aviso; con vulnerabilidades o si no se pudo terminar, se queda abierto con el resultado
  // Lo que acabó entre dos preguntas al servidor (la consulta a OSV y la gravedad suelen durar menos de un segundo) se
  // deja ver un momento, tramo a tramo, y al final todo en verde; luego ``then``
  function catchUp(job, then) {
    var mine = round;
    var steps = [];
    var at = typeof panel.at === "number" ? panel.at : -1;
    if (at < 0) steps.push({ phase: "versions", done: libraries || 1, total: libraries || 1 });
    if (at < 1) steps.push({ phase: "vulnerabilities", done: 0, total: 1 });
    if (at < 2) steps.push({ phase: "details", done: 1, total: 1 });
    var i = 0;
    (function next() {
      if (mine !== round) return;                        // ya se lanzó otra: lo de esta, fuera
      if (!panel || panel.done) { then(); return; }
      if (i < steps.length) {
        paint(Object.assign({}, job, steps[i++]));
        setTimeout(next, STEP_MS);
        return;
      }
      panel.segs.forEach(function (seg) { seg.classList.remove("is-busy"); seg.classList.add("is-done"); });
      panel.marks.forEach(function (mark) { mark.className = "adv-check-label is-done"; });
      panel.sources.querySelectorAll("[data-step]").forEach(function (chip) {
        chip.classList.remove("is-now");
        chip.classList.add("is-done");
      });
      panel.bars.setAttribute("aria-valuenow", "100");
      setTimeout(function () { if (mine === round) then(); }, STEP_MS);
    })();
  }

  function finished(job) {
    round += 1;                    // lo que esté en camino de esta comprobación ya no toca nada (p. ej. «en marcha»)
    clearInterval(polling);
    polling = null;
    setBusy(false);                // ya no corre: «Comprobar ahora» (y «Reintentar», que lo usa) vuelve a funcionar
    if (panel && !panel.done && !panel.closing) {
      panel.closing = true;
      catchUp(job, function () { decide(job); });
      return;
    }
    decide(job);
  }

  function decide(job) {
    var s = job.summary || {};
    if (panel && !panel.done && (!s.vulns_ok || s.vuln_total)) { showResult(job); return; }
    if (panel && !panel.done) {
      window.SW.notify(headline(s) + " · " + t("%(num)s libraries in %(time)s",
        { num: s.checked_count || libraries, time: clock(since(job.started_at, job.finished_at)) }), "info");
      panel.reload = true;
      panel.done = true;
      panel.dialog.close();                            // y al cerrarse, la página con el resultado
      return;
    }
    if (!panel) reloadPage();                          // en segundo plano: la página, con el resultado
  }

  function refresh() {
    var mine = round;
    return window.SW.getJSON(statusUrl)
      .then(function (job) {
        if (mine !== round) return;                     // la pidió la comprobación anterior: ya no cuenta
        if (!job.running) { if (polling || (panel && !panel.done)) finished(job); return; }
        setBusy(true);
        paint(job);
      })
      .catch(function () { /* un fallo de red puntual: el siguiente intento lo dirá */ });
  }

  function follow() {
    setBusy(true);
    if (!polling) {
      polling = setInterval(refresh, 1000);
      scope.later(function () { clearInterval(polling); polling = null; });   // al irse sin recargar
    }
  }

  function start() {
    if (startBtn.disabled) return;
    startBtn.disabled = true;
    round += 1;
    window.SW.fetch(form.action, { method: "POST" }).then(function (r) {
      // 202: empezada; 409: ya había una en marcha (otra pestaña u otro administrador): se sigue esa
      if (r.status !== 202 && r.status !== 409) throw new Error(r.status);
      follow();
      openPanel();
    }).catch(function () {
      startBtn.disabled = false;
      window.SW.error(t("The check could not be started."));
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    start();
  });

  showBtn.addEventListener("click", openPanel);

  // Al llegar a la página con una en marcha (empezada antes, o por otro administrador)
  if (form.hasAttribute("data-running")) follow();
  });
})();
