// Navegación parcial: ir a otra página sin recargar la web entera. Se pide la página, se cambia solo el contenido
// central (.app-main), el título y lo activo de la barra lateral, y se vuelven a ejecutar los scripts propios de la
// página (los de {% block scripts %}, en #page-scripts); los comunes (common.js, tables.js, jobs.js…) siguen como
// estaban. El historial (Atrás/Adelante) funciona igual.
//
// * Qué navega así: los enlaces dentro de un [data-soft="/prefijo/ …"] que llevan a una dirección que empieza por
//   uno de esos prefijos (el explorador: data-soft="/f/"; «/ruta$» = solo esa dirección, con cualquier ?…), y los formularios de dentro de un [data-soft] (renombrar,
//   crear carpeta, borrar uno…: la respuesta, tras su redirección, se pinta igual). No: los que abren en otra
//   pestaña, descargan, suben archivos o llevan data-no-soft. Lo demás, como siempre.
// * Los scripts de cada página registran sus escuchas globales con SW.pageOn y su limpieza con SW.onLeave
//   (common.js): al irse se quitan, así volver a ejecutarlos no duplica nada; SW.guardUnload (cambios sin guardar)
//   también pregunta antes de irse así.
// * Si algo no encaja (otra plantilla sin .app-main, la entrada, un error de red), se navega como siempre.
// * SW.nav.go(url), SW.nav.submit(form), SW.nav.reload() y SW.nav.softFor(url, el) para los scripts. Un elemento
//   con data-reload (el botón de recargar del explorador y de las tablas) vuelve a pedir esta página: sin recargar la
//   web si la página está preparada (tiene un [data-soft]); si no, como F5.
(function () {
  "use strict";

  var SW = window.SW;
  if (!SW || !window.fetch || !window.DOMParser || !window.history || !history.pushState) return;
  var root = document.documentElement;
  var seq = 0;

  // ------------------------------------------------------------------ qué navega así
  function prefixesOf(el) {
    var region = el && el.closest ? el.closest("[data-soft]") : null;
    if (!region) return null;
    return (region.getAttribute("data-soft") || "").split(/\s+/).filter(Boolean);
  }

  // La dirección si ``url`` (desde el elemento ``el``) puede ir sin recargar; si no, null
  function softFor(url, el) {
    var prefixes = prefixesOf(el);
    if (!prefixes) return null;
    var u;
    try { u = new URL(url, location.href); } catch (e) { return null; }
    if (u.origin !== location.origin) return null;
    if (u.pathname === location.pathname && u.search === location.search && u.hash) return null;   // un ancla
    // «/ruta$»: esa dirección exacta (con cualquier ?…); si no, lo que empieza por ella
    if (prefixes.length && !prefixes.some(function (p) {
      return p.charAt(p.length - 1) === "$" ? u.pathname === p.slice(0, -1) : u.pathname.indexOf(p) === 0;
    })) return null;
    return u;
  }

  // ------------------------------------------------------------------ cambiar el contenido
  function syncRail(doc) {
    var now = document.querySelectorAll(".rail a.rail-item");
    var next = doc.querySelectorAll(".rail a.rail-item");
    if (now.length !== next.length) return;
    Array.prototype.forEach.call(now, function (a, i) {
      a.className = next[i].className;
      if (next[i].hasAttribute("aria-current")) a.setAttribute("aria-current", next[i].getAttribute("aria-current"));
      else a.removeAttribute("aria-current");
      a.innerHTML = next[i].innerHTML;        // el globo de los avisos
    });
  }

  // Los scripts de la página nueva, en su orden (async=false); los de datos (JSON), tal cual. ``ready()``, cuando
  // se ha ejecutado el último (o enseguida si no hay ninguno que cargar)
  function runScripts(doc, ready) {
    var holder = document.getElementById("page-scripts");
    var from = doc.getElementById("page-scripts");
    var last = null;
    if (holder && from) {
      holder.textContent = "";
      Array.prototype.forEach.call(from.children, function (s) {
        if (s.tagName !== "SCRIPT") { holder.appendChild(document.importNode(s, true)); return; }
        var n = document.createElement("script");
        Array.prototype.forEach.call(s.attributes, function (a) { n.setAttribute(a.name, a.value); });
        if (!s.src) n.textContent = s.textContent;
        n.async = false;
        holder.appendChild(n);
        if (s.src) last = n;
      });
    }
    if (!last) { ready(); return; }
    last.addEventListener("load", ready);
    last.addEventListener("error", ready);
  }

  function swap(doc) {
    var fresh = doc.querySelector(".app-main");
    var old = document.querySelector(".app-main");
    if (!fresh || !old) return false;
    SW.leavePage();                           // lo de la página que se va (escuchas, observadores…)
    document.title = doc.title;
    syncRail(doc);
    var node = document.importNode(fresh, true);
    // Transparente hasta que sus scripts la montan (pestañas, barra de guardar…): si no, se ve un momento a medias.
    // Con opacity (no visibility), un campo sí puede coger el foco mientras; como mucho 2 s
    node.classList.add("sw-mounting");
    var shown = false;
    function show() { if (!shown) { shown = true; node.classList.remove("sw-mounting"); } }
    setTimeout(show, 2000);
    old.replaceWith(node);
    runScripts(doc, show);
    SW.wire(node);
    Array.prototype.forEach.call(node.querySelectorAll(".toast"), SW.toast);
    var dbg = doc.getElementById("sw-debug");            // en desarrollo, lo del servidor de la página nueva (debug.js)
    var cur = document.getElementById("sw-debug");
    if (dbg && cur) cur.textContent = dbg.textContent;
    document.dispatchEvent(new CustomEvent("sw:content", { detail: node }));
    return node;
  }

  // ¿Se puede uno ir? (una página con cambios sin guardar lo pregunta, como al salir del navegador)
  function mayLeave() {
    return SW.pageDirty() ? SW.confirm(SW.t("Leave this page? The changes you made will be lost."), { ok: SW.t("Leave") })
      : Promise.resolve(true);
  }

  // Ir a ``url`` (o enviar: ``opts.method``/``opts.body``). ``opts.push``: nueva entrada del historial;
  // ``opts.replace``: la cambia; ``opts.keepScroll``: sin volver arriba
  function go(url, opts) {
    opts = opts || {};
    var mine = ++seq;
    var timer = setTimeout(function () { if (mine === seq) root.classList.add("is-navigating"); }, 120);
    function done() {
      clearTimeout(timer);
      if (mine === seq) root.classList.remove("is-navigating");
    }
    // SW.page: HTML, con la sesión y X-Requested-With (una sesión cerrada es el aviso de arriba, no la entrada)
    var init = { method: opts.method || "GET" };
    if (opts.body) {
      init.body = opts.body;
      init.headers = { "X-CSRF-Token": SW.csrf };
    }
    return SW.page(url, init)
      .then(function (r) {
        var type = r.headers.get("Content-Type") || "";
        if (type.indexOf("text/html") < 0) throw new Error("not html");
        return r.text().then(function (html) { return { r: r, html: html }; });
      })
      .then(function (res) {
        if (mine !== seq) return;               // ya se pidió otra
        var doc = new DOMParser().parseFromString(res.html, "text/html");
        var final = res.r.url || url;
        // Un enlace a un campo (#f-…): la respuesta no trae el ancla; se conserva para la dirección y para abrir su
        // pestaña (forms.js) cuando la página nueva ya está puesta
        var hash = String(url).indexOf("#") >= 0 ? String(url).slice(String(url).indexOf("#")) : "";
        if (hash && String(final).indexOf("#") < 0) final = String(final) + hash;
        // Recargar la misma página: los desplegables (<details>) que estaban abiertos siguen abiertos (por su id o,
        // sin él, por su orden en la página)
        var opened = null;
        if (opts.keepOpen) {
          opened = {};
          Array.prototype.forEach.call(document.querySelectorAll(".app-main details"), function (d, i) {
            opened[d.id || "#" + i] = d.open;
          });
        }
        var node = swap(doc);
        if (!node) { location.href = final; return; }
        if (opened) {
          Array.prototype.forEach.call(node.querySelectorAll("details"), function (d, i) {
            var was = opened[d.id || "#" + i];
            if (was !== undefined) d.open = was;
          });
        }
        if (opts.push) history.pushState({ soft: true }, "", final);
        else if (opts.replace) history.replaceState({ soft: true }, "", final);
        var target = null;
        try { target = hash.length > 1 ? document.getElementById(decodeURIComponent(hash.slice(1))) : null; } catch (e) { /* ancla rara */ }
        if (target) {
          // Los scripts de la página se ejecutaron antes de cambiar la dirección: ahora el ancla abre su pestaña
          window.dispatchEvent(new HashChangeEvent("hashchange"));
          target.scrollIntoView({ block: "center" });
        }
        else if (!opts.keepScroll) window.scrollTo(0, 0);
        node.setAttribute("tabindex", "-1");    // el foco, en el contenido nuevo (lectores de pantalla, teclado)
        node.focus({ preventScroll: true });
      })
      .catch(function () {
        if (mine !== seq) return;
        if (!opts.method || opts.method === "GET") location.href = url;    // como siempre
        else location.reload();
      })
      .then(done, done);
  }

  // Volver a pedir esta página: sin recargar la web si está preparada (sus scripts se pueden ejecutar otra vez)
  function reload() {
    if (!document.querySelector(".app-main [data-soft]")) { location.reload(); return Promise.resolve(); }
    return mayLeave().then(function (ok) {
      if (ok) return go(location.href, { replace: true, keepScroll: true, keepOpen: true });
    });
  }

  function visit(url, opts) {
    return mayLeave().then(function (ok) { if (ok) return go(url, opts || { push: true }); });
  }

  // Un formulario (con su botón, si lo trae)
  // El destino de un envío: el del botón pulsado (formaction, form_button de _forms.html) o el del formulario
  function actionOf(form, submitter) {
    var to = (submitter && submitter.getAttribute("formaction")) || form.getAttribute("action") || location.href;
    return new URL(to, location.href);
  }

  function submit(form, submitter) {
    var method = (form.getAttribute("method") || "get").toLowerCase();
    var action = actionOf(form, submitter);
    var data = new FormData(form);
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    if (method === "get") {
      action.search = new URLSearchParams(data).toString();
      return visit(action.href, { push: true });
    }
    return go(action.href, { method: "POST", body: data, push: true });
  }

  // ------------------------------------------------------------------ enlaces y formularios
  // En window (después que los de document): un script de la página que ya se ocupa de un enlace o un formulario
  // (preventDefault) tiene preferencia
  window.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download") || a.hasAttribute("data-no-soft")) return;
    var u = softFor(a.href, a);
    if (!u) return;
    e.preventDefault();
    visit(u.href, { push: true });
  });

  // Los botones de recargar (data-reload): sin JavaScript son un enlace a la misma página
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-reload]");
    if (!b || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    b.classList.add("is-busy");
    reload();
  });

  window.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || !f.closest || !f.closest("[data-soft]") || f.hasAttribute("data-no-soft") || f.target) return;
    var action = actionOf(f, e.submitter);
    if (action.origin !== location.origin) return;
    if (f.querySelector('input[type="file"]')) return;            // subir: lo hace upload.js (o sin JavaScript)
    e.preventDefault();
    submit(f, e.submitter);
  });

  // Atrás/Adelante: solo en páginas preparadas (las vistas Paneles llevan su propio historial: admin/panels.js)
  window.addEventListener("popstate", function (e) {
    if (e.state && e.state.soft && document.querySelector(".app-main [data-soft]")) go(location.href, { keepScroll: true });
  });
  history.replaceState(Object.assign({}, history.state || {}, { soft: true }), "");

  SW.nav = {
    go: function (url) { return visit(url, { push: true }); },
    submit: submit,
    reload: reload,
    softFor: softFor,
  };
})();
