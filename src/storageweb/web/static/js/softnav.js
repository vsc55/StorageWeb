// Navegación parcial: ir a otra página sin recargar la web entera. Se pide la página, se cambia solo el contenido
// central (.app-main), el título y lo activo de la barra lateral, y se vuelven a ejecutar los scripts propios de la
// página (los de {% block scripts %}, en #page-scripts); los comunes (common.js, tables.js, jobs.js…) siguen como
// estaban. El historial (Atrás/Adelante) funciona igual.
//
// * Qué navega así (también los enlaces de la barra lateral a las páginas preparadas: data-soft-rail en base.html,
//   si la de ahora también lo está; y solo si la que llega lo está, si no se carga como siempre):
//   los enlaces dentro de un [data-soft="/prefijo/ …"] que llevan a una dirección que empieza por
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
  // Una página preparada: .app-main lleva data-soft (base.html, las de dentro de la web) o algo de dentro lo lleva
  function prepared(d) { return d.querySelector(".app-main[data-soft], .app-main [data-soft]"); }
  // Descargas (exportar una tabla o el informe, un ZIP, bajar de la papelera…): nunca por aquí; el navegador las baja. En
  // archivos, el visor y el editor no: ahí la extensión es la del archivo que se ve (/view/home/notas.txt)
  var DOWNLOAD = /\/(download|zip)(\/|$)|\/export[^/]*$|\.(csv|zip|json|txt|ya?ml|xml)$/i;
  var FILE_PAGES = /^\/(f|view|edit)\//;
  function prefixesOf(el) {
    var region = el && el.closest ? el.closest("[data-soft], [data-soft-rail]") : null;
    if (!region) return null;
    if (region.hasAttribute("data-soft-rail")) {
      // La barra lateral (base.html): las páginas preparadas, pero solo si esta también lo está (sus scripts se
      // limpian al irse); si no, como siempre
      if (!prepared(document)) return null;
      return (region.getAttribute("data-soft-rail") || "").split(/\s+/).filter(Boolean);
    }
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
    if (!FILE_PAGES.test(u.pathname) && DOWNLOAD.test(u.pathname)) return null;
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
    SW.showCurrent(document.querySelector(".rail"));     // en un móvil, la zona de ahora a la vista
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

  // Trae los scripts de la página nueva antes de ponerla (la de ahora sigue a la vista): al ponerla ya están en la caché
  // y se monta enseguida. Si no, con la red lenta pasaba el tope de swap() y se veía a medias: sin sus pestañas y con la
  // barra de guardar. Los que ya están en la caché contestan al momento, sin red; el que falle no la detiene
  function fetchScripts(doc) {
    var probe = document.createElement("link");
    if (!probe.relList || !probe.relList.supports || !probe.relList.supports("preload")) return Promise.resolve();
    return Promise.all(Array.prototype.map.call(doc.querySelectorAll("#page-scripts script[src]"), function (s) {
      return new Promise(function (resolve) {
        var link = document.createElement("link");
        link.rel = "preload";
        link.as = "script";
        link.href = s.getAttribute("src");
        ["load", "error"].forEach(function (type) {
          link.addEventListener(type, function () { link.remove(); resolve(); });
        });
        document.head.appendChild(link);
      });
    }));
  }

  function swap(doc) {
    var fresh = doc.querySelector(".app-main");
    var old = document.querySelector(".app-main");
    if (!fresh || !old) return false;
    SW.leavePage();                           // lo de la página que se va (escuchas, observadores…)
    if (SW.closeMenus) SW.closeMenus();       // el menú de la cuenta u otro que estuviera abierto
    document.title = doc.title;
    // Lo que la página entera lleva en <html> y puede cambiar con un ajuste (la marca de «sin guardar», de Sistema →
    // Apariencia): como lo trae la nueva, sin esperar a recargar
    ["data-unsaved-mark"].forEach(function (name) {
      var value = doc.documentElement.getAttribute(name);
      if (value !== null) document.documentElement.setAttribute(name, value);
    });
    syncRail(doc);
    var node = document.importNode(fresh, true);
    // Transparente hasta que sus scripts la montan (pestañas, barra de guardar…): si no, se ve un momento a medias.
    // Con opacity (no visibility), un campo sí puede coger el foco mientras; como mucho 2 s. Si las dos tienen el
    // menú de una zona de la administración, solo el contenido: el menú no parpadea (guardar, cambiar de página)
    var mounting = old.querySelector(".zone-nav") && node.querySelector(".zone-nav") ? "sw-mounting-page" : "sw-mounting";
    node.classList.add(mounting);
    var shown = false;
    var mounted = null;
    node.swMounted = new Promise(function (resolve) { mounted = resolve; });     // ya montada (go: opts.still)
    function show() { if (!shown) { shown = true; node.classList.remove(mounting); mounted(); } }
    setTimeout(show, 2000);
    old.replaceWith(node);
    runScripts(doc, show);
    SW.wire(node);
    var dbg = doc.getElementById("sw-debug");            // en desarrollo, lo del servidor de la página nueva (debug.js)
    var cur = document.getElementById("sw-debug");
    if (dbg && cur) cur.textContent = dbg.textContent;
    document.dispatchEvent(new CustomEvent("sw:content", { detail: node }));
    return node;
  }

  // ¿Se puede uno ir? (una página con cambios sin guardar lo pregunta, como al salir del navegador)
  function mayLeave() {
    return SW.pageDirty() ? SW.confirm(SW.t("Leave this page? The changes you made will be lost."), { ok: SW.t("Leave"), danger: true })
      : Promise.resolve(true);
  }

  // Ir a ``url`` (o enviar: ``opts.method``/``opts.body``). ``opts.push``: nueva entrada del historial;
  // ``opts.replace``: la cambia; ``opts.keepScroll``: sin volver arriba; ``opts.still``: la de antes sigue a la vista
  // hasta que la nueva está montada
  function go(url, opts) {
    opts = Object.assign({}, opts || {});
    // Ir a otra página (otra carpeta, otra sección, atrás/adelante) o a la misma con otros parámetros: la de ahora
    // sigue a la vista hasta que la nueva está montada y se cambia de golpe; solo se ve cambiar lo que es distinto
    // (el árbol y la lista de una carpeta), sin el parpadeo de montarla. Los envíos lo deciden en submit()
    if (opts.still === undefined && (!opts.method || opts.method === "GET")) opts.still = true;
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
        // Un formulario que devuelve un archivo (descargar, exportar): se guarda como lo haría el navegador
        var disposition = r.headers.get("Content-Disposition") || "";
        if (type.indexOf("text/html") < 0 && /attachment/i.test(disposition) && init.method !== "GET") {
          return r.blob().then(function (blob) {
            var name = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
            var a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = name ? decodeURIComponent(name[1]) : "";
            document.body.appendChild(a);
            a.click();
            a.remove();
            setTimeout(function () { URL.revokeObjectURL(a.href); }, 10000);
            return { saved: true };
          });
        }
        if (type.indexOf("text/html") < 0) throw new Error("not html");
        return r.text().then(function (html) {
          var doc = new DOMParser().parseFromString(html, "text/html");
          var ready = mine === seq && prepared(doc) ? fetchScripts(doc) : Promise.resolve();
          return ready.then(function () { return { r: r, doc: doc }; });
        });
      })
      .then(function (res) {
        if (mine !== seq || res.saved) return;  // ya se pidió otra; o era un archivo, ya guardado
        var doc = res.doc;
        var final = res.r.url || url;
        // Ir a una página que no está preparada (sin [data-soft]: una redirección a otra vista, como Personas en
        // Paneles): se carga como siempre; sus scripts no están hechos para ejecutarse sobre otra
        if (init.method === "GET" && !prepared(doc)) { location.href = final; return; }
        // Un enlace a un campo (#f-…): la respuesta no trae el ancla; se conserva para la dirección y para abrir su
        // pestaña (forms.js) cuando la página nueva ya está puesta
        var hash = String(url).indexOf("#") >= 0 ? String(url).slice(String(url).indexOf("#")) : "";
        if (hash && String(final).indexOf("#") < 0) final = String(final) + hash;
        // Un envío a otra dirección que vuelve a esta misma página (eliminar o renombrar un archivo: /delete/… y
        // de vuelta a la carpeta): como guardar en la misma página, quieta hasta que la nueva está montada, en el
        // mismo sitio y sin otra entrada en el historial
        if (init.method !== "GET" && !opts.still) {
          var back;
          try { back = new URL(final, location.href); } catch (e) { back = null; }
          if (back && back.pathname === location.pathname) {
            opts.still = opts.keepScroll = opts.keepOpen = opts.replace = true;
            opts.push = false;
          }
        }
        // Recargar la misma página: los desplegables (<details>) que estaban abiertos siguen abiertos (por su id o,
        // sin él, por su orden en la página)
        var opened = null;
        if (opts.keepOpen) {
          opened = {};
          Array.prototype.forEach.call(document.querySelectorAll(".app-main details"), function (d, i) {
            opened[d.id || "#" + i] = d.open;
          });
        }
        // Las zonas con su propia barra de desplazamiento (data-keep-scroll, por su id): «page» se queda donde estaba al
        // recargar la misma página (la lista del explorador al ponerse al día); «always», también al ir a otra (el
        // árbol de carpetas). La ventana ya se conserva sola
        var scrolled = {};
        Array.prototype.forEach.call(document.querySelectorAll(".app-main [data-keep-scroll][id]"), function (el) {
          if (opts.keepScroll || el.getAttribute("data-keep-scroll") === "always") {
            scrolled[el.id] = [el.scrollTop, el.scrollLeft];
          }
        });
        // Pone la página nueva; devuelve la promesa de que sus scripts ya la montaron
        function apply() {
          // Mientras se monta una página que se queda donde estaba (recargar, ponerse al día, guardar), sus scripts lo
          // saben (SW.nav.keepingScroll): no la llevan a su ancla (admin/forms.js, la pestaña de #audit-log)
          window.SW.nav.keepingScroll = Boolean(opts.keepScroll);
          var node = swap(doc);
          if (!node) { window.SW.nav.keepingScroll = false; location.href = final; return null; }
          node.swMounted.then(function () { setTimeout(function () { window.SW.nav.keepingScroll = false; }, 0); });
          Object.keys(scrolled).forEach(function (id) {
            var el = document.getElementById(id);
            if (el && el.hasAttribute("data-keep-scroll")) { el.scrollTop = scrolled[id][0]; el.scrollLeft = scrolled[id][1]; }
          });
          if (opened) {
            Array.prototype.forEach.call(node.querySelectorAll("details"), function (d, i) {
              var was = opened[d.id || "#" + i];
              if (was !== undefined) d.open = was;
            });
          }
          shownRows = false;
          if (opts.push) history.pushState({ soft: true }, "", final);
          else if (opts.replace) history.replaceState({ soft: true }, "", final);
          var target = null;
          try { target = hash.length > 1 ? document.getElementById(decodeURIComponent(hash.slice(1))) : null; } catch (e) { /* ancla rara */ }
          if (target && !opts.keepScroll) {
            // Los scripts de la página se ejecutaron antes de cambiar la dirección: ahora el ancla abre su pestaña.
            // Recargar la misma página (keepScroll) no: se queda donde estaba aunque la dirección lleve ancla
            window.dispatchEvent(new HashChangeEvent("hashchange"));
            window.SW.reveal(target, true);
          }
          else if (opts.keepScroll) {
            // Guardar y volver a la misma página: donde estaba; si algo no se aceptó, a su error
            var error = node.querySelector(".has-error, .field-error");
            if (error) node.swMounted.then(function () { error.scrollIntoView({ block: "center" }); });
          }
          else window.scrollTo(0, 0);
          // El foco, en el contenido nuevo (lectores de pantalla, teclado), salvo que ya lo tenga la búsqueda en la que
          // se estaba escribiendo (common.js)
          node.setAttribute("tabindex", "-1");
          if (!node.contains(document.activeElement)) node.focus({ preventScroll: true });
          return node.swMounted;
        }
        // Guardar en la misma página (still): el navegador sigue enseñando la de antes, quieta, hasta que la nueva
        // está montada, y entonces la cambia de golpe (View Transitions; sin animación: base.css). Si no, se veía
        // en blanco un momento, como al recargar. Sin esa API, como siempre
        if (opts.still && document.startViewTransition) {
          var vt = document.startViewTransition(function () { return apply() || Promise.resolve(); });
          // Otra navegación antes de acabar (atrás y adelante seguidos) salta esta: no es un error
          [vt.ready, vt.finished].forEach(function (p) { if (p && p.catch) p.catch(function () { /* saltada */ }); });
        } else apply();
      })
      .catch(function () {
        if (mine !== seq) return;
        if (!opts.method || opts.method === "GET") location.href = url;    // como siempre
        else location.reload();
      })
      .then(done, done);
  }

  // Volver a pedir esta página: sin recargar la web si está preparada (sus scripts se pueden ejecutar otra vez). La
  // de ahora sigue a la vista hasta que la nueva está montada (still): sin parpadeo
  function reload() {
    if (!prepared(document)) { location.reload(); return Promise.resolve(); }
    return mayLeave().then(function (ok) {
      if (ok) return go(location.href, { replace: true, keepScroll: true, keepOpen: true, still: true });
    });
  }

  // Las filas de una tabla, sin volver a montar la página: el botón de recargar de tables.js, los botones de la
  // paginación, «Por página» y ordenar en el servidor. Se pide ``url`` por detrás y se cambian el <tbody> de la tabla
  // (la de la página nueva con el mismo data-table o, sin él, la del mismo orden) y las partes que van con él
  // ([data-reload-part] con id: el recuento y los botones de la paginación); lo demás (filtros, columnas ocultas, lo
  // que se está escribiendo) se queda. Las filas nuevas se preparan (SW.wire) y se anuncian (sw:content): los scripts
  // de la página escuchan delegado. ``opts.push``: nueva entrada
  // del historial. Si algo no cuadra (otra página, la lista vacía sin tabla), la página entera, sin parpadeo
  var shownRows = false;                      // la entrada del historial de ahora la puso esto (atrás: solo filas)
  function tablesOf(root) { return Array.prototype.slice.call(root.querySelectorAll(".app-main table.files")); }
  function twinOf(doc, table) {
    var key = table.getAttribute("data-table");
    if (key) return doc.querySelector('.app-main table.files[data-table="' + key + '"]');
    return tablesOf(doc)[tablesOf(document).indexOf(table)] || null;
  }
  function rowsTo(table, url, opts) {
    opts = opts || {};
    var full = function () { return opts.push ? visit(url, { push: true }) : reload(); };
    if (!table || !prepared(document)) return full();
    var mine = ++seq;
    return SW.page(url).then(function (r) {
      if ((r.headers.get("Content-Type") || "").indexOf("text/html") < 0) throw new Error("not html");
      return r.text().then(function (html) { return { html: html, url: r.url || url }; });
    }).then(function (res) {
      if (mine !== seq) return;                // ya se pidió otra cosa
      var doc = new DOMParser().parseFromString(res.html, "text/html");
      var fresh = twinOf(doc, table);
      if (!prepared(doc) || !fresh || !fresh.tBodies[0] || !table.tBodies[0]) return full();
      ["data-sort-key", "data-sort-order"].forEach(function (name) {   // cómo está ordenada (tables.js, sw:content)
        if (fresh.hasAttribute(name)) table.setAttribute(name, fresh.getAttribute(name));
      });
      if (opts.push) {
        history.pushState({ soft: true, rows: true }, "", res.url);
        shownRows = true;
      }
      var dbg = doc.getElementById("sw-debug");            // en desarrollo, lo del servidor de esta petición
      var cur = document.getElementById("sw-debug");
      if (dbg && cur) cur.textContent = dbg.textContent;
      SW.swap(table.tBodies[0], fresh.tBodies[0]);
      Array.prototype.forEach.call(document.querySelectorAll(".app-main [data-reload-part][id]"), function (old) {
        var next = doc.getElementById(old.id);
        if (next) SW.swap(old, next);
      });
      if (opts.push && table.getBoundingClientRect().top < 0) table.scrollIntoView({ block: "start" });
    }).catch(function () { if (mine === seq) return full(); });
  }
  // La tabla de una paginación: la de su misma sección
  function pagerTable(pager) {
    var box = pager.parentElement;
    while (box && !box.querySelector("table.files")) box = box.parentElement;
    return box ? box.querySelector("table.files") : null;
  }

  // Unas partes de la página con las de ``url`` (enlaces data-soft-parts): nueva entrada del historial que, al volver
  // atrás o adelante, cambia también solo esas partes
  // ``replace``: buscar al escribir, sin otra entrada del historial
  function partsTo(parts, url, back, replace) {
    return SW.swapParts(parts, url).then(function (found) {
      if (!found) return visit(url, { push: !back });
      if (!back) history[replace ? "replaceState" : "pushState"]({ soft: true, parts: parts }, "", url);
    }).catch(function () { return visit(url, { push: !back }); });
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
      // data-soft-parts (como en los enlaces): solo esas partes, p. ej. «Por página» de una lista que no es una tabla
      var parts = form.getAttribute("data-soft-parts");
      // Buscar al escribir (common.js): cambia la dirección sin otra entrada del historial, y sin moverse de sitio
      var typed = Boolean(form.swTyped) && action.pathname === location.pathname;
      form.swTyped = false;
      if (parts) return partsTo(parts, action.href, false, typed);
      // «Por página» de una paginación: solo las filas de su tabla
      var pager = form.closest(".pager");
      if (pager && action.pathname === location.pathname) return rowsTo(pagerTable(pager), action.href, { push: true });
      return visit(action.href, typed ? { replace: true, keepScroll: true } : { push: true });
    }
    // Guardar un formulario que vuelve a esta misma página (los ajustes): sin otra entrada en el historial, en el
    // mismo sitio y con lo desplegado abierto; como si no se hubiera ido
    var same = action.pathname === location.pathname;
    return go(action.href, { method: "POST", body: data, push: !same, replace: same, keepScroll: same, keepOpen: same,
                                 still: same });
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
    // data-soft-parts="#a, #b": solo esas partes (la vista Carpetas de Integridad: otra carpeta), sin volver arriba;
    // si la página nueva no las tiene, la página entera
    var parts = a.getAttribute("data-soft-parts");
    if (parts) { partsTo(parts, u.href); return; }
    // Otra página de la misma tabla (Primera, Anterior, Siguiente, Última): solo sus filas
    var pager = a.closest(".pager");
    if (pager && u.pathname === location.pathname) { rowsTo(pagerTable(pager), u.href, { push: true }); return; }
    visit(u.href, { push: true });
  });

  // Los botones de recargar (data-reload): sin JavaScript son un enlace a la misma página
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-reload]");
    if (!b || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (b.classList.contains("is-busy")) return;
    b.classList.add("is-busy");
    var table = b.getAttribute("data-reload") === "rows" ? b.swTable : null;      // el de una tabla (tables.js)
    var done = function () { b.classList.remove("is-busy"); };
    var job = table && document.contains(table) ? rowsTo(table, location.href) : reload();
    Promise.resolve(job).then(done, done);
  });

  window.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || !f.closest || !f.closest("[data-soft]") || f.hasAttribute("data-no-soft") || f.target) return;
    // method="dialog" (o un botón con formmethod="dialog") solo cierra su <dialog>: lo hace el navegador, no es un envío
    var method = ((e.submitter && e.submitter.getAttribute("formmethod")) || f.getAttribute("method") || "").toLowerCase();
    if (method === "dialog") return;
    var action = actionOf(f, e.submitter);
    if (action.origin !== location.origin) return;
    // Subir: lo hace upload.js (o sin JavaScript). Solo los campos del formulario (form.elements): uno de dentro que es de
    // otro (form="…", «Subir los metadatos» de SAML dentro de los ajustes de Inicio de sesión) no cuenta, y uno de
    // fuera con form= sí
    if (Array.prototype.some.call(f.elements, function (el) { return el.type === "file"; })) return;
    e.preventDefault();
    submit(f, e.submitter);
  });

  // Atrás/Adelante: solo en páginas preparadas (las vistas Paneles llevan su propio historial: admin/panels.js)
  window.addEventListener("popstate", function (e) {
    if (!e.state || !e.state.soft || !prepared(document)) return;
    // Las entradas de un panel (admin/panels.js) las atiende él mientras se está en ese panel
    if (e.state.panel && SW.panelPath === location.pathname) return;
    // Atrás o adelante entre partes (las puso partsTo): solo esas partes
    if (e.state.parts) { partsTo(e.state.parts, location.href, true); return; }
    // Atrás o adelante entre páginas de una tabla (las puso rowsTo): solo sus filas
    var rows = (e.state.rows || shownRows) && tablesOf(document)[0];
    shownRows = !!e.state.rows;
    if (rows) {
      var pager = document.querySelector(".app-main .pager");
      rowsTo(pager ? pagerTable(pager) : rows, location.href);
      return;
    }
    go(location.href, { keepScroll: true });
  });
  history.replaceState(Object.assign({}, history.state || {}, { soft: true }), "");

  SW.nav = {
    go: function (url) { return visit(url, { push: true }); },
    rows: function (table, url) { return rowsTo(table, url, { push: true }); },
    submit: submit,
    reload: reload,
    softFor: softFor,
  };
})();
