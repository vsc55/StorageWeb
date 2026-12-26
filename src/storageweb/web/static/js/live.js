// Las páginas que se ponen al día solas (el explorador, Recientes, la papelera): si la página trae #live-config
// (web/live.py), pregunta cada «interval_seconds» —solo con la pestaña a la vista— si cambió lo que mira (GET
// /changes: un número, sin recorrer carpetas; en una carpeta de disco local, el servidor mira de vez en cuando si se
// cambió algo fuera de StorageWeb). Si cambió, la vuelve a pedir sin recargar (SW.nav.reload: la de ahora sigue a la
// vista hasta que la nueva está montada, con el scroll). Si la persona está a medias de algo —elegidos, escribiendo,
// un diálogo abierto, arrastrando, una subida, más filas cargadas al bajar— no le cambia la lista: le avisa con
// «Actualizar». Al irse de la página (otra sección, sin recargar), deja de preguntar.
//
// Una página que dice qué partes suyas cambian («parts» en #live-config: {% set live_parts %} antes de incluir
// _live.html) no se vuelve a montar: se piden y se toca solo lo distinto (patch.js), sin parpadeo. Se avisa solo si algo
// de lo que cambia se está usando (un campo escrito, un desplegable abierto), y se renueva entera si ya no tiene las
// mismas partes (la lista que estaba vacía). Una parte cara (data-live-query="summary=1", lo que hay que pedir para que
// venga) solo se pide si se ve; si no, se traerá al abrir su pestaña (data-tab-load). La lista que no enseña lo último
// (data-live-hold) o con más cargado al bajar se queda como está y se avisa.
//
// SW.live.state() dice cómo va (lo que vigila, la versión, la última pregunta, si está a medias y por qué) y
// SW.live.log() lo que pasó en cada pregunta; SW.live.ask() pregunta ya. Cada pregunta avisa con el evento sw:live
// (el panel DEV, pestaña «Al día», se pinta con eso).
(function () {
  "use strict";
  var SW = window.SW;
  if (!SW || !SW.component || !window.fetch) return;
  var t = SW.t || function (s) { return s; };

  var dragging = false;
  document.addEventListener("dragstart", function () { dragging = true; }, true);
  document.addEventListener("dragend", function () { dragging = false; }, true);
  document.addEventListener("drop", function () { dragging = false; }, true);

  function rowCount(main) { return main ? main.querySelectorAll("table.files tbody tr").length : 0; }

  // ¿Está a medias de algo? Entonces, mejor avisar que cambiarle la lista debajo. Dice qué (vacío: nada)
  function busyReason(main, rowsAtStart) {
    if (!main) return "sin contenido";
    if (dragging) return "arrastrando";
    if (document.querySelector("dialog[open]")) return "una ventana abierta";
    if (SW.pageDirty && SW.pageDirty()) return "subiendo o con cambios sin guardar";
    // Elegidos: lo marcado por la persona (distinto de como vino), no las casillas de un ajuste guardado que vienen
    // marcadas del servidor (la tabla de ajustes de VS Code)
    var picked = Array.prototype.some.call(main.querySelectorAll("table.files tbody input[type=checkbox]:checked, input.bulk-check:checked"),
      function (box) { return box.checked !== box.defaultChecked; });
    if (picked || main.querySelector("tr.is-selected")) return "elementos elegidos";
    if (main.querySelector("details.popover[open]")) return "un desplegable abierto";
    // Una lista que no enseña lo último (otra página, otro orden: data-live-hold, p. ej. el registro de la auditoría):
    // cambiarle las filas debajo movería lo que se está leyendo; mejor avisar, con su texto
    if (main.querySelector("[data-live-hold]")) return "otra página de la lista";
    var active = document.activeElement;
    if (active && main.contains(active) && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)) return "escribiendo";
    var typed = Array.prototype.some.call(main.querySelectorAll("input[type=search], input[type=text]"), function (i) {
      return i.value !== i.defaultValue;
    });
    if (typed) return "un filtro escrito sin enviar";
    if (rowCount(main) > rowsAtStart) return "más filas cargadas al bajar";
    if (main.querySelector("[data-loaded-more]")) return "más cargado al bajar";   // p. ej. la línea de tiempo de Mi actividad
    return "";
  }

  // Lo de la página de ahora (una a la vez) y lo que pasó en cada pregunta (las últimas, también de las de antes)
  var current = null, history = [];
  function note(entry) {
    history.push(entry);
    if (history.length > 40) history.shift();
    document.dispatchEvent(new CustomEvent("sw:live", { detail: entry }));
  }
  SW.live = {
    state: function () { return current ? current.snapshot() : null; },
    log: function () { return history.slice(); },
    ask: function () { if (current) current.askNow(); },
    // Lo que acaba de cambiar lo ha hecho esta página y ya lo enseña (p. ej. un favorito marcado sin recargar): la
    // versión de ahora se da por vista, sin recargar ni avisar
    settle: function () { if (current) current.settle(); },
    // La página, al día ya (al acabar algo que ha lanzado ella: la comprobación de Vulnerabilidades)
    refresh: function () { if (current) current.refresh(); else if (SW.nav && SW.nav.reload) SW.nav.reload(); else location.reload(); },
  };

  SW.component("#live-config", function (node, scope) {
    var cfg;
    try { cfg = JSON.parse(node.textContent); } catch (e) { return; }
    if (!cfg || !cfg.url || !cfg.ids || !cfg.interval_seconds) return;
    var main = node.closest(".app-main") || document.querySelector(".app-main");
    var rowsAtStart = rowCount(main);
    var version = cfg.version, timer = null, gone = false, notice = null, asking = false;
    var last = null, nextAt = 0;
    var parts = cfg.parts ? SW.splitSelectors(cfg.parts) : null;

    var query = cfg.ids.map(function (id) { return "id=" + encodeURIComponent(id); }).join("&");
    if (cfg.scan) query += "&address=" + encodeURIComponent(cfg.scan.address) + "&path=" + encodeURIComponent(cfg.scan.path);

    function askNext() {
      clearTimeout(timer);
      if (gone) return;
      nextAt = Date.now() + cfg.interval_seconds * 1000;
      timer = setTimeout(ask, cfg.interval_seconds * 1000);
    }
    function ask() {
      timer = null;
      if (gone || asking) return;
      if (document.hidden) { askNext(); return; }               // en otra pestaña: al volver (visibilitychange)
      asking = true;
      var started = performance.now();
      SW.fetch(cfg.url + "?" + query)
        .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error(String(r.status))); })
        .then(function (data) {
          var entry = { at: new Date(), ms: Math.round(performance.now() - started), answer: data && data.version, page: version };
          if (data && data.version && data.version !== version) changed(data.version, entry); else entry.result = "unchanged";
          last = entry;
          note(entry);
        })
        .catch(function (err) {
          last = { at: new Date(), ms: Math.round(performance.now() - started), page: version, result: "error",
                   error: String(err && err.message || err) };
          note(last);
        })
        .then(function () { asking = false; askNext(); });
    }
    function update() {
      hideNotice();
      gone = true;                         // la página nueva trae su #live-config (y otro vigilante)
      clearTimeout(timer);
      if (SW.nav && SW.nav.reload) SW.nav.reload(); else location.reload();
    }
    function hasMoreLoaded(el) {
      return el.matches("[data-loaded-more]") || el.querySelector("[data-loaded-more]") !== null;
    }
    // ``all``: también la lista que se dejó como estaba (el botón «Actualizar» de su aviso)
    function updateParts(all) {
      hideNotice();
      var url = new URL(location.pathname + location.search, location.href);
      var held = false, more = false;
      var wanted = parts.filter(function (sel) {
        var el = document.querySelector(sel);
        if (!el) return false;
        var shown = el.getClientRects().length > 0;
        if (el.dataset.liveQuery) {
          if (!shown) {
            el.dataset.tabLoad = url.pathname + "?" + el.dataset.liveQuery;
            delete el.dataset.tabLoading;
            return false;
          }
          new URLSearchParams(el.dataset.liveQuery).forEach(function (value, key) { url.searchParams.set(key, value); });
        }
        if (hasMoreLoaded(el)) { more = true; return false; }
        if (all || !shown || !el.closest("[data-live-hold]")) return true;
        held = true;
        return false;
      });
      if (more) showNotice("más cargado al bajar");
      else if (held) showNotice("otra página de la lista", function () { updateParts(true); });
      if (!wanted.length) return Promise.resolve();
      return SW.pageDocument(url.pathname + url.search).then(function (fresh) {
        if (gone) return;
        if (!fresh.getElementById("live-config")) throw new Error("not this page");
        var result = SW.patchParts(wanted.join(","), fresh);
        if (result.missing) { react({}); return; }                 // otra disposición: la página, entera
        if (result.held) showNotice("se está usando lo que cambia");
      });
    }
    function changed(newVersion, entry) {
      version = newVersion;                         // ya se sabe: no avisar dos veces por lo mismo
      if (parts) {
        entry.result = "merged";
        updateParts(false).catch(function () { version = entry.page; });      // sin red: en la próxima pregunta
        return;
      }
      // Una lista que sabe ponerse al día sola (data-live-merge: el explorador, files/live-merge.js): sin recargar ni
      // avisar, conservando lo elegido; si no puede (otras columnas…), como siempre
      var mergeable = !dragging && main && main.querySelector("[data-live-merge]");
      if (mergeable && mergeable.swLiveMerge) {
        entry.result = "merged";
        mergeable.swLiveMerge().then(function (done) {
          if (done) { rowsAtStart += done.delta || 0; return; }
          react(entry);
        });
        return;
      }
      react(entry);
    }
    function react(entry) {
      var why = busyReason(main, rowsAtStart);
      if (!why) { entry.result = "updated"; update(); return; }
      entry.result = "notice";
      entry.busy = why;
      showNotice(why);
    }
    function showNotice(why, action) {
      if (notice) return;
      notice = document.createElement("div");
      notice.className = "live-notice";
      notice.setAttribute("role", "status");
      var hold = main && main.querySelector("[data-live-hold]");
      notice.appendChild(document.createTextNode((hold && hold.getAttribute("data-live-hold") || t("Something changed here.")) + " "));
      var b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-small btn-primary";
      b.textContent = t("Update");
      b.addEventListener("click", action || update);
      notice.appendChild(b);
      // En desarrollo (serve --dev: #sw-debug), por qué no se puso al día sola (texto del panel DEV, sin traducir): un icono
      // de información junto a «Actualizar» que lo dice al pasar por encima (o con el teclado), sin más texto en el aviso
      if (why && document.getElementById("sw-debug")) {
        var info = document.createElement("span");
        info.className = "live-notice-info";
        info.tabIndex = 0;
        info.title = "DEV · no se actualizó sola: " + why;
        info.setAttribute("aria-label", info.title);
        info.appendChild(window.SW.icon("info", "icon-sm"));
        notice.appendChild(info);
      }
      var close = document.createElement("button");
      close.type = "button";
      close.className = "live-notice-close";
      close.setAttribute("aria-label", t("Close"));
      close.textContent = "×";
      close.addEventListener("click", hideNotice);
      notice.appendChild(close);
      document.body.appendChild(notice);
    }
    function hideNotice() { if (notice) { notice.remove(); notice = null; } }
    function visible() { if (!document.hidden && !timer && !asking && !gone) ask(); }

    current = {
      snapshot: function () {
        return { ids: cfg.ids, interval_seconds: cfg.interval_seconds, scan: cfg.scan || null, url: cfg.url, version: version,
                 asking: asking, last: last, nextAt: timer ? nextAt : 0, busy: parts ? "" : busyReason(main, rowsAtStart),
                 notice: !!notice, hidden: document.hidden };
      },
      askNow: function () { if (!asking && !gone) { clearTimeout(timer); timer = null; ask(); } },
      refresh: function () {
        if (!parts) { update(); return; }
        current.settle();
        updateParts(false).catch(function () { /* sin red: en la próxima pregunta */ });
      },
      settle: function () {
        SW.fetch(cfg.url + "?" + query)
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (data) { if (data && data.version) version = data.version; })
          .catch(function () { /* la próxima pregunta lo verá */ });
      },
    };
    var mine = current;
    document.addEventListener("visibilitychange", visible);
    scope.later(function () {
      gone = true;
      clearTimeout(timer);
      hideNotice();
      document.removeEventListener("visibilitychange", visible);
      if (current === mine) current = null;
    });
    askNext();
  }, { global: true });
})();
