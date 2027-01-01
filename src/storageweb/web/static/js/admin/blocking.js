// Seguridad → Bloqueos. En Direcciones y Permitidas, la caja de añadir avisa de lo que va a pasar mientras se escribe
// (form[data-ip-check]: pregunta a settings.ip_check: si tu dirección está dentro —bloquearla no se puede: el botón se
// desactiva—, si es una red enorme, si choca con las permitidas o ya está, qué bloqueos deja sin efecto).
// En la pestaña Reglas, la escalera de lo que le pasa a una cuenta fallo tras fallo con los valores
// que hay en el formulario (también sin guardar), como core/throttle.LoginThrottle: los primeros «sin esperar» van
// libres; desde ahí cada fallo hace esperar el doble (1 s, 2 s, 4 s…) hasta la espera más larga; y al llegar a su
// límite, la cuenta queda bloqueada los minutos de bloqueo. Debajo, lo de una dirección. Se vuelve a dibujar al cambiar
// cualquier campo y tras «Descartar».
(function () {
  "use strict";
  var t = window.SW.t;

  var NOTE_ICONS = { ok: "check-circle", info: "info", warn: "alert", bad: "x" };
  window.SW.component("form[data-ip-check]", function (form, scope) {
    var input = form.querySelector('input[name="network"]');
    var notes = form.querySelector(".add-box-notes");
    var button = form.querySelector('button[type="submit"]');
    var kind = form.querySelector('input[name="kind"]').value;
    var timer = null;
    var seq = 0;
    function paint(lines) {
      notes.textContent = "";
      lines.forEach(function (line) {
        var li = window.SW.el("li", "is-" + line.tone);
        li.appendChild(window.SW.icon(NOTE_ICONS[line.tone] || "info", "icon-sm"));
        li.appendChild(window.SW.el("span", "", line.text));
        notes.appendChild(li);
      });
      notes.hidden = !lines.length;
      button.disabled = lines.some(function (line) { return line.tone === "bad"; });
    }
    // Una respuesta que llega tarde (de lo que se escribía antes) se descarta
    function ask() {
      var mine = ++seq;
      var body = new FormData();
      body.append("network", input.value);
      body.append("kind", kind);
      window.SW.getJSON(form.dataset.ipCheck, { method: "POST", body: body })
        .then(function (data) { if (mine === seq) paint(data.lines || []); })
        .catch(function () { /* sin red: sin aviso; el servidor lo comprueba igual al enviar */ });
    }
    scope.on(input, "input", function () {
      clearTimeout(timer);
      if (!input.value.trim()) { ++seq; paint([]); return; }
      timer = setTimeout(ask, 300);
    });
    scope.later(function () { clearTimeout(timer); });
  });

  // Desbloquear: una ventana con qué se desbloquea (data-facts de la fila), el motivo —respuestas rápidas que lo
  // rellenan y el cuadro; sin él, se vuelve a pedir— y, si se marca, añadirla a las permitidas. Pone «note» y
  // «allow» en el formulario de la fila y lo envía (data-quiet: sin recargar). Cancelar no hace nada. El contenido es
  // la plantilla #unban-template de la página (ya traducida)
  window.SW.component("button[data-ask-note]", function (button, scope) {
    scope.on(button, "click", function (e) {
      e.preventDefault();
      var template = document.getElementById("unban-template");
      if (!template) return;
      var form = button.form;
      var facts = JSON.parse(button.dataset.facts || "{}");
      var box = template.content.firstElementChild.cloneNode(true);
      Array.prototype.forEach.call(box.querySelectorAll("[data-slot]"), function (dd) {
        dd.textContent = facts[dd.dataset.slot] || "—";
      });
      var text = box.querySelector("[data-note-text]");
      var missing = box.querySelector("[data-note-missing]");
      var allow = box.querySelector("[data-also-allow]");
      var noteField = box.querySelector("[data-allow-note-field]");
      allow.addEventListener("change", function () {         // su nota, solo si se añade a las permitidas
        noteField.hidden = !allow.checked;
        if (allow.checked) noteField.querySelector("input").focus();
      });
      box.addEventListener("click", function (ev) {
        var chip = ev.target.closest && ev.target.closest("[data-note-chip]");
        if (!chip) return;
        text.value = chip.textContent.trim();
        missing.hidden = true;
        text.focus();
      });
      var ask = function () {
        window.SW.confirm(button.dataset.askNote, { content: box, ok: button.textContent.trim(), icon: "unlock", wide: true, warn: true })
          .then(function (ok) {
            if (!ok) return;
            var note = text.value.trim();
            if (!note) { missing.hidden = false; ask(); return; }
            form.elements.note.value = note;
            form.elements.allow.value = allow.checked ? "1" : "";
            form.elements.allow_note.value = allow.checked ? box.querySelector("[data-allow-note]").value.trim() : "";
            form.requestSubmit();
          });
      };
      ask();
      setTimeout(function () { text.focus(); }, 0);
    });
  });

  // Quitar de las permitidas: una ventana con lo que se quita (data-facts de la fila) y lo que pasará —si un bloqueo en
  // vigor la incluye, se aplicará: aviso en naranja—; aceptar envía su formulario (data-quiet: sin recargar). El
  // contenido es la plantilla #unallow-template de la página (ya traducida); sin JavaScript, la pregunta de js-confirm
  window.SW.component("button[data-confirm-remove]", function (button, scope) {
    scope.on(button, "click", function (e) {
      var template = document.getElementById("unallow-template");
      if (!template) return;
      e.preventDefault();
      e.stopPropagation();
      var form = button.form;
      var facts = JSON.parse(button.dataset.facts || "{}");
      var box = template.content.firstElementChild.cloneNode(true);
      Array.prototype.forEach.call(box.querySelectorAll("[data-slot]"), function (el) {
        el.textContent = facts[el.dataset.slot] || "—";
      });
      Array.prototype.forEach.call(box.querySelectorAll("[data-slot-row]"), function (el) {
        el.hidden = !facts[el.dataset.slotRow];
      });
      window.SW.confirm(button.dataset.confirmRemove, { content: box, ok: button.textContent.trim(), icon: "delete", danger: true, wide: true })
        .then(function (ok) {
          if (!ok) return;
          form.dataset.confirmed = "1";          // ya preguntado: js-confirm no vuelve a preguntar
          form.requestSubmit();
        });
    });
  });

  // Cambiar cuánto dura un bloqueo: la ventana con la duración (la plantilla #duration-template de la página); aceptar
  // pone «minutes» en el formulario de la fila y lo envía (data-quiet: sin recargar)
  window.SW.component("button[data-duration]", function (button, scope) {
    scope.on(button, "click", function (e) {
      var template = document.getElementById("duration-template");
      if (!template) return;
      e.preventDefault();
      var box = template.content.firstElementChild.cloneNode(true);
      window.SW.confirm(button.dataset.duration, { content: box, ok: t("Change"), icon: "clock" }).then(function (ok) {
        if (!ok) return;
        var chosen = box.querySelector("input[name=duration]:checked");
        button.form.elements.minutes.value = chosen ? chosen.value : "1440";
        button.form.requestSubmit();
      });
    });
  });

  // Las estadísticas de una dirección o red (los botones de las listas y de Ahora): un trozo de página que pinta el
  // servidor (settings.ip_stats), en el modal de solo mirar
  window.SW.component("[data-ip-stats]", function (button, scope) {
    scope.on(button, "click", function () {
      button.disabled = true;
      window.SW.page(button.dataset.ipStats)
        .then(window.SW.text)
        .then(function (html) {
          var box = document.createElement("div");
          box.innerHTML = html;
          window.SW.show(t("Statistics of %(network)s", { network: button.dataset.subject }), box, { large: true, icon: "trend" });
        })
        .catch(function () { window.SW.error(t("Network error.")); })
        .finally(function () { button.disabled = false; });
    });
  });

  // Dentro de la ventana: al pasar por encima de una cuenta (o con el foco), el gráfico atenúa lo de todos y dibuja
  // encima los fallos de esa cuenta en cada columna, con la misma escala; la cifra de arriba pasa a ser la suya
  window.SW.component(".blk-ip-stats", function (box, scope) {
    var bars = box.querySelector(".blk-ip-bars");
    var now = box.querySelector(".mini-chart-now");
    if (!bars || !now) return;
    var total = now.textContent;
    var top = Math.max(1, parseInt(bars.dataset.top, 10) || 1);
    var current = null;
    function show(row) {
      if (row === current) return;
      clear();
      current = row;
      var cols = row.dataset.ipAccount.split(",").map(Number);
      Array.prototype.forEach.call(bars.querySelectorAll(".blk-ip-focus"), function (bar, i) {
        var n = cols[i] || 0;
        bar.hidden = !n;
        bar.style.height = (n ? Math.max(n * 100 / top, 3) : 0) + "%";
      });
      box.classList.add("has-focus");
      row.classList.add("is-focus");
      now.textContent = row.dataset.total;
    }
    function clear() {
      if (!current) return;
      current.classList.remove("is-focus");
      current = null;
      box.classList.remove("has-focus");
      now.textContent = total;
    }
    scope.on(box, "mouseover", function (e) {
      var row = e.target.closest && e.target.closest("tr.blk-ip-account");
      if (row) show(row);
    });
    scope.on(box, "mouseout", function (e) {
      var row = e.target.closest && e.target.closest("tr.blk-ip-account");
      if (row && !row.contains(e.relatedTarget)) clear();
    });
    scope.on(box, "focusin", function (e) {
      var row = e.target.closest && e.target.closest("tr.blk-ip-account");
      if (row) show(row);
    });
    scope.on(box, "focusout", function (e) {
      if (e.target.closest && e.target.closest("tr.blk-ip-account")) clear();
    });
  });

  // Dentro de la ventana: otro periodo renueva su contenido (sin cerrarla ni abrir otra)
  window.SW.component("[data-ip-stats-swap]", function (button, scope) {
    scope.on(button, "click", function () {
      var box = button.closest(".blk-ip-stats");
      if (!box || button.getAttribute("aria-pressed") === "true") return;
      button.disabled = true;
      window.SW.page(button.dataset.ipStatsSwap)
        .then(window.SW.text)
        .then(function (html) {
          var holder = document.createElement("div");
          holder.innerHTML = html;
          var fresh = holder.querySelector(".blk-ip-stats");
          if (fresh) window.SW.swap(box, fresh);
        })
        .catch(function () { button.disabled = false; window.SW.error(t("Network error.")); });
    });
  });

  // Direcciones → bloquear: el desplegable «En» dice «Todos» con los cuatro marcados, si no los elegidos. Nunca se queda
  // sin ninguno (no hay nada que bloquear en ningún sitio): la última marcada no se puede desmarcar
  window.SW.component("details[data-services-pick]", function (pick, scope) {
    var label = pick.querySelector("[data-services-label]");
    var boxes = Array.prototype.slice.call(pick.querySelectorAll("input[type=checkbox]"));
    var all = pick.querySelector("[data-services-all]");
    var paint = function () {
      var on = boxes.filter(function (b) { return b.checked; });
      boxes.forEach(function (b) { b.disabled = on.length === 1 && b.checked; });
      if (all) all.disabled = on.length === boxes.length;
      label.textContent = on.length === boxes.length ? label.getAttribute("data-all")
        : on.map(function (b) { return b.parentNode.textContent.trim(); }).join(", ");
    };
    paint();
    scope.on(pick, "change", paint);
    // «Todos», al final del desplegable: marca los cuatro (en todo)
    if (all) scope.on(all, "click", function () { boxes.forEach(function (b) { b.checked = true; }); paint(); });
  });

  // Ahora → Cuentas más intentadas: la casilla de los nombres que no existen (el CSS oculta sus filas); se recuerda en
  // este navegador, también tras cambiar el periodo (la parte se renueva)
  window.SW.component("input[data-blk-unknown]", function (box, scope) {
    var key = "sw.blocking.unknown";
    var saved = window.SW.store(key);
    var paint = function () { box.title = box.getAttribute(box.checked ? "data-title-on" : "data-title-off"); };
    if (saved !== null && saved !== undefined) box.checked = saved === "1";
    paint();
    scope.on(box, "change", function () { window.SW.store(key, box.checked ? "1" : "0"); paint(); });
  });

  window.SW.component("[data-ladder]", function (box, scope) {
    var form = box.closest("form");
    if (!form) return;
    var steps = box.querySelector(".blk-steps");
    var note = box.querySelector(".blk-ladder-note");
    function num(name, fallback) {
      var el = form.elements[name];
      var n = el ? parseInt(el.value, 10) : NaN;
      return isNaN(n) ? fallback : n;
    }
    function on(name) {
      var el = form.elements[name];
      return Boolean(el && el.checked);
    }
    // Lo que espera una cuenta tras ``n`` fallos (LoginThrottle.account_delay)
    function delay(n, free, max) {
      return n <= free ? 0 : Math.min(Math.pow(2, Math.min(n - free - 1, 30)), max);
    }
    function step(cls, label, sub) {
      var li = window.SW.el("li", "blk-step " + cls);
      li.appendChild(window.SW.el("span", "blk-step-bar"));
      li.appendChild(window.SW.el("strong", "", label));
      li.appendChild(window.SW.el("small", "muted", sub));
      return li;
    }
    function draw() {
      var free = Math.max(0, num("security_account_free_failures", 2));
      var max = Math.max(1, num("security_account_max_wait_seconds", 60));
      var limit = Math.max(1, num("security_account_max_failures", 20));
      var minutes = Math.max(1, num("security_block_minutes", 15));
      steps.textContent = "";
      // Los fallos antes del bloqueo, juntando los que esperan lo mismo
      var from = 1;
      for (var n = 1; n < limit; n++) {
        var d = delay(n, free, max);
        if (n + 1 < limit && delay(n + 1, free, max) === d) continue;
        var label = from === n ? t("Failure %(num)s", { num: from }) : t("Failures %(from)s–%(to)s", { from: from, to: n });
        steps.appendChild(d ? step("is-wait", label, t("waits %(num)s s", { num: d }))
                            : step("is-free", label, t("no wait")));
        from = n + 1;
      }
      steps.appendChild(step("is-block", t("Failure %(num)s", { num: limit }),
                             t("blocked %(num)s min", { num: minutes })));
      var text = t("One address: at failure %(num)s, blocked %(min)s min.", { num: Math.max(1, num("security_ip_max_failures", 5)), min: minutes });
      if (on("security_ip_ban_enabled")) {
        var banFor = num("security_ip_ban_minutes", 60);
        text += " " + (banFor ? t("With automatic blocking, %(num)s offenses in %(window)s min block it for %(min)s min.",
                                   { num: num("security_ip_ban_threshold", 20), window: num("security_ip_ban_window_minutes", 10), min: banFor })
                              : t("With automatic blocking, %(num)s offenses in %(window)s min block it until an administrator removes it.",
                                   { num: num("security_ip_ban_threshold", 20), window: num("security_ip_ban_window_minutes", 10) }));
      }
      note.textContent = text;
      box.hidden = false;
    }
    scope.on(form, "input", draw);
    scope.on(form, "change", draw);
    scope.on(form, "reset", function () { setTimeout(draw, 0); });
    draw();
  });
})();
