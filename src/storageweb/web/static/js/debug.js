// Solo en desarrollo (serve --dev): lo que sabe el servidor de esta página, en la consola y en el panel «DEV». Este es
// el núcleo: lee los datos de la página, pinta la cabecera y recoge en vivo peticiones, errores y navegaciones. El
// panel va en static/js/debug/ (panel, inspect, tools, values, live, report, groups y main, en ese orden: base.html)
// y comparte con este archivo SW.debugParts (D). Sus estilos, css/debug.css (los carga este archivo).
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var node = document.getElementById("sw-debug");
  if (!node || !window.console) return;
  // Lo que comparten las piezas del panel (static/js/debug/*.js, cargadas después): cada una publica aquí lo suyo que
  // usan las demás, y aquí vive el estado que cambian varias (D.panel, D.active…)
  var D = SW.debugParts = {};
  D.info = undefined;
  try { D.info = JSON.parse(node.textContent); } catch (e) { return; }
  // Sus estilos (la píldora y el panel), junto a este script: así solo llegan en desarrollo
  // La píldora no sale hasta que llegan (sin ellos sería un botón más al final de la página: un momento de scroll)
  // Con su versión (?v=, data-css-url de base.html: url_for como todo): sin ella, el navegador podía quedarse con una vieja
  var here = document.currentScript;
  var cssUrl = here && here.getAttribute("data-css-url");
  var styled = new Promise(function (resolve) {
    if (!cssUrl) { resolve(); return; }
    var css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = cssUrl;
    css.onload = css.onerror = function () { resolve(); };
    css.setAttribute("data-sw-late", "");      // la espera esto mismo; ready.js no la cuenta (aún está llegando)
    document.head.appendChild(css);
  });
  var BLUE = "color:#4f8af7", DIM = "color:#8a94a6", BOLD = "font-weight:600";
  var requests = [];
  var errors = [];
  var navigations = [];
  D.tracing = false;

  function ms(value) { return value >= 0 ? Math.round(value) + " ms" : "—"; }
  function transferred(bytes) { return bytes > 0 ? SW.formatSize(bytes) : "—"; }
  function now() { return new Date().toLocaleTimeString(); }
  function push(list, item) { list.push(item); if (list.length > 200) list.shift(); }

  // Lo que se guarda va con su nombre en inglés, como todo el código; el panel (que es solo en español) le pone aquí el
  // título de cada columna, en este orden
  var HEADINGS = {
    requests: { at: "hora", method: "método", url: "dirección", status: "estado", took: "tiempo", size: "tamaño", server: "servidor" },
    navigations: { at: "hora", url: "dirección", took: "tiempo" },
    errors: { at: "hora", kind: "tipo", message: "mensaje", where: "dónde" },
    issues: { theme: "tema", problem: "problema", element: "elemento" },
    texts: { text: "texto", where: "dónde" },
  };
  // Las filas de una lista con esos títulos: las columnas que lleva alguna. Lo que empieza por «_» (cómo se pinta la
  // fila) lo pone extra(fila), si se da
  function titled(kind, rows, extra) {
    var titles = HEADINGS[kind];
    var keys = Object.keys(titles).filter(function (k) { return rows.some(function (row) { return row[k] !== undefined; }); });
    return rows.map(function (row) {
      var out = {};
      keys.forEach(function (k) { out[titles[k]] = row[k] === undefined ? "—" : row[k]; });
      return Object.assign(out, extra ? extra(row) : null);
    });
  }

  // ------------------------------------------------------------------ la cabecera
  var CUBE = ["   +------+  ", "  /      /|  ", " +------+ |  ", " |      | +  ", " |      |/   ", " +------+    "];
  var GLYPHS = {
    S: [" ____  ", "/ ___| ", "\\___ \\ ", " ___) |", "|____/ ", "       "],
    t: [" _   ", "| |_ ", "| __|", "| |_ ", " \\__|", "     "],
    o: ["       ", "  ___  ", " / _ \\ ", "| (_) |", " \\___/ ", "       "],
    r: ["      ", " _ __ ", "| '__|", "| |   ", "|_|   ", "      "],
    a: ["       ", "  __ _ ", " / _` |", "| (_| |", " \\__,_|", "       "],
    g: ["       ", "  __ _ ", " / _` |", "| (_| |", " \\__, |", " |___/ "],
    e: ["      ", "  ___ ", " / _ \\", "|  __/", " \\___|", "      "],
    W: ["__        __", "\\ \\      / /", " \\ \\ /\\ / / ", "  \\ V  V /  ", "   \\_/\\_/   ", "            "],
    b: [" _     ", "| |__  ", "| '_ \\ ", "| |_) |", "|_.__/ ", "       "],
  };
  function banner() {
    var lines = CUBE.map(function (cube, row) {
      return cube + "StorageWeb".split("").map(function (ch) { return GLYPHS[ch][row]; }).join("");
    });
    console.log("%c" + lines.join("\n"), "color:#4f8af7;font-family:monospace;font-weight:600;line-height:1.1");
    console.log("%c v" + D.info.version + " %c modo desarrollo %c " + D.info.method + " " + D.info.path + " → " + D.info.endpoint,
                "background:#4f8af7;color:#fff;border-radius:3px 0 0 3px;padding:1px 4px",
                "background:#f79009;color:#fff;padding:1px 4px",
                "background:#1f2937;color:#e5e7eb;border-radius:0 3px 3px 0;padding:1px 4px");
    if (D.info.server_id) console.log("%cservidor %c" + D.info.server_id, DIM, BOLD);
    console.log("%cSW.debug.help()%c para ver qué hay · Ctrl+Mayús+D abre el panel", BLUE + ";" + BOLD, DIM);
  }

  // ------------------------------------------------------------------ lo de la página
  function pageData() {
    var out = {};
    Array.prototype.forEach.call(document.querySelectorAll('script[type="application/json"][id]'), function (s) {
      if (s.id === "i18n-messages" || s.id === "sw-debug") return;
      try { out[s.id] = JSON.parse(s.textContent); } catch (e) { out[s.id] = "(no es JSON)"; }
    });
    return out;
  }

  function storeKeys() {
    var out = {};
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (/^sw\./.test(k)) out[k] = localStorage.getItem(k);
      }
    } catch (e) { /* sin almacenamiento */ }
    return out;
  }

  function helpers() {
    return Object.keys(SW).sort().map(function (k) { return { nombre: "SW." + k, tipo: typeof SW[k] }; });
  }

  function timings() {
    var nav = (performance.getEntriesByType && performance.getEntriesByType("navigation")[0]) || null;
    if (!nav) return null;
    return {
      "Servidor (vista + plantilla)": ms(D.info.server_ms),
      "Primer byte (TTFB)": ms(nav.responseStart - nav.requestStart),
      "DOM listo": ms(nav.domContentLoadedEventEnd),
      "Carga completa": ms(nav.loadEventEnd || performance.now()),
      "HTML transferido": transferred(nav.transferSize),
    };
  }

  function resources() {
    return (performance.getEntriesByType ? performance.getEntriesByType("resource") : [])
      .filter(function (r) { return /\.(js|css|svg|png|webp|woff2?)(\?|$)/.test(r.name); })
      .map(function (r) {
        return { archivo: r.name.replace(location.origin, ""), tiempo: ms(r.duration), transferido: transferred(r.transferSize),
                 "caché": r.transferSize === 0 ? "sí" : "no" };
      });
  }

  function report() {
    banner();
    var server = D.info.server || {};
    console.groupCollapsed("%c▸ Servidor%c " + D.info.endpoint + " · " + ms(D.info.server_ms) + " · " +
                           (server.sql_count || 0) + " consultas SQL", BLUE + ";" + BOLD, DIM);
    console.log("StorageWeb", D.info.version, "· Python", D.info.python, "· Flask", D.info.flask, "· perfil de ajustes", D.info.profile);
    console.log("Identificador del servidor", D.info.server_id || "—", "(server.id o al azar; cabecera X-StorageWeb-Server)");
    console.log("Vista", D.info.endpoint, D.info.view_args, "· plantillas", D.templatesText(server.templates) || "—");
    if (server.repeated && server.repeated.length) console.warn("Consultas repetidas:", server.repeated);
    if (server.sql && server.sql.length) console.table(server.sql);
    console.groupEnd();
    console.groupCollapsed("%c▸ Persona%c " + (D.info.user ? D.info.user.username + " (" + D.info.user.role + ")" : "sin sesión") +
                           " · " + D.info.locale + " · tema " + D.info.theme, BLUE + ";" + BOLD, DIM);
    if (D.info.user) console.log("Permisos:", D.info.user.permissions.join(", ") || "ninguno");
    console.groupEnd();
    var t = timings();
    if (t) {
      console.groupCollapsed("%c▸ Tiempos%c carga completa " + t["Carga completa"], BLUE + ";" + BOLD, DIM);
      console.table(t);
      console.table(resources());
      console.groupEnd();
    }
    var data = pageData();
    console.groupCollapsed("%c▸ Datos de la página%c " + Object.keys(data).length + " bloques JSON", BLUE + ";" + BOLD, DIM);
    Object.keys(data).forEach(function (k) { console.log("#" + k, data[k]); });
    console.groupEnd();
    console.groupCollapsed("%c▸ Almacenamiento local y ayudas SW", BLUE + ";" + BOLD);
    console.table(storeKeys());
    console.table(helpers());
    console.log("Elementos en la página:", document.getElementsByTagName("*").length);
    console.groupEnd();
  }

  // ------------------------------------------------------------------ en vivo
  // Cada fetch: método, dirección, estado, tiempo y tamaño (SW.fetch, SW.page y los demás pasan por aquí)
  D.realFetch = null;
  if (window.fetch) {
    D.realFetch = window.fetch;
    window.fetch = function (input, init) {
      var started = performance.now();
      var method = (init && init.method) || (input && input.method) || "GET";
      var url = String((input && input.url) || input).replace(location.origin, "");
      if (/^\/changes\?/.test(url)) return D.realFetch.apply(this, arguments);   // la página preguntando sola (live.js)
      return D.realFetch.apply(this, arguments).then(function (r) {
        var entry = { at: now(), method: method.toUpperCase(), url: url, status: r.status,
                      curl: D.curlOf(method, url, D.headersOf(init), init && init.body),
                      took: ms(performance.now() - started), size: r.headers.get("Content-Length") || "—",
                      server: (r.headers.get("Server-Timing") || "").replace(/^.*dur=([\d.]+).*$/, "$1 ms") };
        push(requests, entry);
        var ok = r.status < 400;
        if (D.tracing || !ok) {
          console.log("%c⇄ " + entry.method + " %c" + url + " %c" + r.status + " · " + entry.took,
                      "color:#8b5cf6;" + BOLD, "", ok ? "color:#12b76a" : "color:#f04438;" + BOLD);
        }
        if (r.headers.get("X-StorageWeb-Debug") && D.panel && !D.panel.hidden && D.active === "server") D.loadServer();
        if (r.status >= 500) D.loadServer();          // un error del servidor: su traza, en Errores (y la píldora en rojo)
        D.renderPanel();
        return r;
      }, function (err) {
        push(requests, { at: now(), method: method, url: url, status: "error de red", took: ms(performance.now() - started) });
        console.log("%c⇄ " + method + " " + url + " · error de red", "color:#f04438;" + BOLD, err);
        D.renderPanel();
        throw err;
      });
    };
  }

  // Lo que viene de una extensión del navegador (moz-extension://, chrome-extension://…) no es de la página: se
  // apunta aparte (en gris, «extensión») y no cuenta en la píldora
  // Firefox, por privacidad, a veces da solo «moz-extension» (sin «://…»)
  var EXTENSION = /^(moz|chrome|safari|safari-web|ms-browser)-extension(:|$)/;
  function realErrors() { return errors.filter(function (x) { return !x.extension; }); }

  function caught(kind, message, detail, source) {
    var extension = EXTENSION.test(source || detail || "");
    push(errors, { at: now(), kind: extension ? kind + " (extensión)" : kind, message: message, where: detail || "",
                   extension: extension });
    D.renderPanel();
    D.pill();
  }
  window.addEventListener("error", function (e) {
    caught("JavaScript", e.message, (e.filename || "").replace(location.origin, "") + ":" + e.lineno + ":" + e.colno, e.filename);
  });
  window.addEventListener("unhandledrejection", function (e) {
    caught("Promesa sin catch", String(e.reason && e.reason.message || e.reason), "");
  });
  // La CSP no deja scripts ni estilos en línea: aquí se ve qué lo intentó (y desde dónde)
  document.addEventListener("securitypolicyviolation", function (e) {
    var where = (e.sourceFile || "").replace(location.origin, "") + (e.lineNumber ? ":" + e.lineNumber : "");
    var extension = EXTENSION.test(e.sourceFile || "");
    // (el «debug.js:…» que pone la consola a la derecha es solo quién escribe este aviso; el origen es «desde»)
    console.log("%c⛔ CSP%c bloqueó " + (e.blockedURI || "algo en línea") + " (" + e.violatedDirective + ") · desde " +
                (where || "la página") + (extension ? " · una extensión del navegador, no StorageWeb" : ""),
                extension ? DIM + ";" + BOLD : "color:#f04438;" + BOLD, extension ? DIM : "");
    caught("CSP", e.violatedDirective + " · " + (e.blockedURI || "en línea"), where, e.sourceFile);
  });
  // Tareas largas: lo que tiene la página ocupada (sin responder) más de 50 ms
  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (t) {
        if (D.tracing || t.duration > 200) console.log("%c⏱ tarea larga%c " + ms(t.duration), "color:#f79009;" + BOLD, DIM);
      });
    }).observe({ type: "longtask", buffered: true });
  } catch (e) { /* el navegador no lo sabe medir */ }
  // Navegación parcial (softnav.js): qué página, cuánto tardó
  var navStarted = 0;
  document.addEventListener("sw:content", function () {
    var took = navStarted ? performance.now() - navStarted : 0;
    navStarted = 0;
    push(navigations, { at: now(), url: location.pathname + location.search, took: ms(took) });
    console.log("%c↪ navegación parcial%c " + location.pathname + location.search + (took ? " · " + ms(took) : ""),
                "color:#12b76a;" + BOLD, "");
    D.renderPanel();
  });
  new MutationObserver(function () {
    if (document.documentElement.classList.contains("is-navigating") && !navStarted) navStarted = performance.now();
  }).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { BLUE, BOLD, errors, helpers, ms, navigations, pageData, realErrors, report, requests,
    resources, storeKeys, styled, timings, titled });
})();
