// Explorador: la columna «Compartido» (cuántos enlaces activos tiene cada archivo o carpeta). Al pulsar el número se
// abre la ventana de sus enlaces (links.at, un trozo de HTML: _links_at.html): su resumen y actividad. Dentro: «pantallas»
// (data-screen; data-go="<pantalla>" enseña esa y esconde sus hermanas) y los formularios (data-link-form) que se
// mandan aquí en JSON; después la ventana se vuelve a pedir (en la misma pantalla) y la lista de detrás se pone al
// día sola (live.js + live-merge.js).
(function () {
  "use strict";
  var SW = window.SW;
  var t = SW.t;
  var REFRESH_SECONDS = 10;       // la ventana abierta se pone al día sola (visitas, descargas, lo que cambien otros)

  function send(url, body) {
    return SW.fetch(url, { method: "POST", body: body })
      .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); });
  }

  function open(button) {
    // El marco de los diseños: «Enlaces para compartir», el archivo y dónde está, y la ✕; cada forma, su ancho y su
    // alto fijos (files.css): dentro solo se desplaza su lista (.links-scroll)
    var dialog = document.createElement("dialog");
    dialog.className = "sw-modal links-modal";
    var body = SW.el("div", "links-frame");
    var head = SW.el("div", "links-frame-head");
    var heading = SW.el("div", "links-frame-title");
    var title = SW.el("h2", "", t("Share links"));
    title.id = "links-modal-title";
    var table = button.closest("table");
    var where = SW.el("p", "muted small", [button.dataset.title, table && table.dataset.location].filter(Boolean).join(" · "));
    heading.appendChild(title);
    heading.appendChild(where);
    var tools = SW.el("div", "links-frame-tools");
    var refresh = SW.el("button", "btn btn-ghost btn-icon");
    refresh.type = "button";
    refresh.title = t("Reload");
    refresh.setAttribute("aria-label", t("Reload"));
    refresh.appendChild(SW.icon("sync", "icon-sm"));
    var close = SW.el("button", "btn btn-ghost btn-icon");
    close.type = "button";
    close.title = t("Close");
    close.setAttribute("aria-label", t("Close"));
    close.appendChild(SW.icon("x", "icon-sm"));
    tools.appendChild(refresh);
    tools.appendChild(close);
    head.appendChild(heading);
    head.appendChild(tools);
    dialog.setAttribute("aria-labelledby", title.id);
    var content = SW.el("div", "links-modal-content");
    body.appendChild(head);
    body.appendChild(content);
    dialog.appendChild(body);
    document.body.appendChild(dialog);

    function url() { return button.dataset.linksAt; }

    // Lo que se ve ahora (las pantallas abiertas), para volver a ellas al pedir la ventana de nuevo
    function shown() {
      return Array.prototype.map.call(content.querySelectorAll("[data-screen]:not([hidden])"),
                                      function (s) { return s.dataset.screen; });
    }

    // Dónde estaba cada lista que se desplaza (por su pantalla), para dejarla igual al pedir la ventana de nuevo
    function scrolls() {
      var at = {};
      Array.prototype.forEach.call(content.querySelectorAll(".links-scroll"), function (box, i) {
        var screen = box.closest("[data-screen]");
        at[(screen ? screen.dataset.screen : "") + "#" + i] = box.scrollTop;
      });
      return at;
    }

    function load(keep, quiet) {
      var at = scrolls();
      return SW.fetch(url(), { headers: { Accept: "text/html" } })
        .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
        .then(function (html) {
          content.innerHTML = html;
          edited = false;
          SW.wire(content);
          (keep || []).forEach(function (id) { go(id, true); });
          Array.prototype.forEach.call(content.querySelectorAll(".links-scroll"), function (box, i) {
            var screen = box.closest("[data-screen]");
            var top = at[(screen ? screen.dataset.screen : "") + "#" + i];
            if (top) box.scrollTop = top;
          });
          bars();
        })
        .catch(function () { if (!quiet) SW.error(t("Network error.")); });
    }

    // Al día sola: cada REFRESH_SECONDS, salvo con la pestaña oculta o a medias de algo (escribiendo, cambiando un
    // enlace, un menú abierto); ↻, ya
    var edited = false;          // algo escrito o elegido en un formulario sin guardar (lista y detalle: siempre a la vista)
    content.addEventListener("input", function () { edited = true; });
    content.addEventListener("change", function () { edited = true; });
    function busy() {
      var active = document.activeElement;
      return document.hidden || edited || !!content.querySelector("form[data-screen]:not([hidden]), details.popover[open]") ||
        (active && content.contains(active) && /^(INPUT|SELECT|TEXTAREA)$/.test(active.tagName));
    }
    var timer = setInterval(function () { if (!busy()) load(shown(), true); }, REFRESH_SECONDS * 1000);
    refresh.addEventListener("click", function () { load(shown()); });

    // Una pantalla: la enseña y esconde sus hermanas; marca lo que lleva a ella (pestañas, la lista del detalle)
    function go(id, quiet) {
      var screen = content.querySelector('[data-screen="' + id + '"]');
      if (!screen) return;
      var siblings = Array.prototype.filter.call(screen.parentNode.children, function (s) { return s.dataset.screen; });
      siblings.forEach(function (s) { s.hidden = s !== screen; });
      var ids = siblings.map(function (s) { return s.dataset.screen; });
      Array.prototype.forEach.call(content.querySelectorAll("[data-go]"), function (b) {
        if (ids.indexOf(b.dataset.go) < 0 || b.closest("[data-screen]") === screen) return;
        var on = b.dataset.go === id;
        b.classList.toggle("is-on", on);
        if (b.getAttribute("role") === "tab") b.setAttribute("aria-selected", on ? "true" : "false");
        else if (b.classList.contains("link-pick")) { if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current"); }
      });
      if (quiet) return;
      var focus = screen.querySelector(".links-back, select, input:not([type=hidden])");
      if (focus) focus.focus();
    }

    // Las barras de «Resumen y actividad»: su alto (la CSP no deja style= en el HTML)
    function bars() {
      Array.prototype.forEach.call(content.querySelectorAll(".links-bar[data-height]"), function (b) {
        b.style.height = Math.max(4, +b.dataset.height) + "%";
      });
    }

    function changed() { if (SW.live) SW.live.ask(); }      // la columna, al día detrás de la ventana (live-merge.js)

    function finish() {
      clearInterval(timer);
      if (dialog.open) dialog.close();
      dialog.remove();
    }

    // Un menú (el código QR) dentro de lo que se desplaza se recortaría: se pone fijo en la pantalla
    content.addEventListener("toggle", function (e) {
      var d = e.target;
      if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("popover") || !d.open) return;
      Array.prototype.forEach.call(content.querySelectorAll("details.popover[open]"), function (o) { if (o !== d) o.open = false; });
      var pop = d.querySelector(".popover-body");
      var r = d.querySelector("summary").getBoundingClientRect();
      pop.classList.add("is-fixed");
      var w = pop.offsetWidth, h = pop.offsetHeight;
      pop.style.left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8)) + "px";
      pop.style.top = (r.bottom + 6 + h > window.innerHeight - 8 ? Math.max(8, r.top - 6 - h) : r.bottom + 6) + "px";
    }, true);
    content.addEventListener("scroll", function () {
      Array.prototype.forEach.call(content.querySelectorAll("details.popover[open]"), function (o) { o.open = false; });
    }, true);

    content.addEventListener("click", function (e) {
      var to = e.target.closest("[data-go]");
      if (to) {
        var menu = to.closest("details.popover");
        if (menu) menu.open = false;
        go(to.dataset.go);
        return;
      }
    });

    content.addEventListener("submit", function (e) {
      var form = e.target.closest("form[data-link-form]");
      if (!form) return;
      e.preventDefault();
      var menu = form.closest("details.popover");
      if (menu) menu.open = false;
      var ask = form.dataset.confirm ? SW.confirm(form.dataset.confirm, { danger: true, ok: t("Remove") })
                                     : Promise.resolve(true);
      ask.then(function (yes) {
        if (!yes) return;
        var sending = form.querySelector("button[type=submit]");
        if (sending) sending.disabled = true;
        // Tras cambiar, de vuelta a donde estaba (la pantalla del enlace, no la del formulario); tras quitar, a la lista
        var keep = shown().filter(function (s) { return s.indexOf("edit-") !== 0; });
        var back = form.dataset.back ? { dataset: { go: form.dataset.back } } : null;
        send(form.action, new FormData(form))
          .then(function (answer) {
            if (!answer.ok) { SW.error(answer.data.error || t("Network error.")); return; }
            if (answer.data.message) SW.notify(answer.data.message);
            changed();
            return load(back ? keep.concat([back.dataset.go]) : keep);
          })
          .catch(function () { SW.error(t("Network error.")); })
          .then(function () { if (sending && sending.isConnected) sending.disabled = false; });
      });
    });
    close.addEventListener("click", finish);
    dialog.addEventListener("cancel", function (e) { e.preventDefault(); finish(); });     // Esc
    SW.onLeave(function () { clearInterval(timer); if (dialog.isConnected) dialog.remove(); });
    load().then(function () {
      if (!dialog.isConnected) return;
      dialog.showModal();
      var first = content.querySelector("[data-screen]:not([hidden]) .link-pick");
      (first || close).focus();
    });
  }

  SW.component("#file-table", function (table, scope) {
    scope.on(table, "click", function (e) {
      var button = e.target.closest("button[data-links-at]");
      if (!button) return;
      e.preventDefault();
      open(button);                       // app.js no elige la fila: es un botón
    });
  });
})();
