// Herramientas de desarrollo: solo con «storageweb serve --dev» (base.html deja en #sw-debug lo que sabe el servidor
// de esta página y carga este script y css/debug.css). En producción nada de esto llega al navegador.
//
// * Al cargar: la cabecera (el cubo y el nombre en ASCII) y grupos plegados con el servidor (vista, plantillas,
//   tiempo, consultas SQL), la persona, los tiempos del navegador, los recursos, los datos JSON de la página, el
//   almacenamiento local y las ayudas SW.
// * En vivo: cada fetch (método, dirección, estado, tiempo, tamaño), cada navegación parcial (softnav.js), los errores
//   de JavaScript y de promesas, las violaciones de la CSP y las tareas largas (más de 50 ms).
// * Un panel (la píldora «DEV» abajo a la izquierda, o Ctrl+Mayús+D) con todo eso por pestañas.
// * SW.debug en la consola: help(), info, requests(), errors(), data(), store(), sql(), trace(true|false), panel().
(function () {
  "use strict";

  var node = document.getElementById("sw-debug");
  if (!node || !window.console) return;
  var info;
  try { info = JSON.parse(node.textContent); } catch (e) { return; }
  var SW = window.SW || (window.SW = {});
  // Sus estilos (la píldora y el panel), junto a este script: así solo llegan en desarrollo
  // La píldora no sale hasta que llegan (sin ellos sería un botón más al final de la página: un momento de scroll)
  var here = document.currentScript && document.currentScript.src;
  var styled = new Promise(function (resolve) {
    if (!here) { resolve(); return; }
    var css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = here.replace(/js\/debug\.js(\?.*)?$/, "css/debug.css");
    css.onload = css.onerror = function () { resolve(); };
    css.setAttribute("data-sw-late", "");      // la espera esto mismo; ready.js no la cuenta (aún está llegando)
    document.head.appendChild(css);
  });
  var BLUE = "color:#4f8af7", DIM = "color:#8a94a6", BOLD = "font-weight:600";
  var requests = [], errors = [], navigations = [], tracing = false;

  function ms(value) { return value >= 0 ? Math.round(value) + " ms" : "—"; }
  function kb(bytes) { return bytes > 0 ? (bytes / 1024).toFixed(1) + " KB" : "—"; }
  function now() { return new Date().toLocaleTimeString(); }
  function push(list, item) { list.push(item); if (list.length > 200) list.shift(); }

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
    console.log("%c v" + info.version + " %c modo desarrollo %c " + info.method + " " + info.path + " → " + info.endpoint,
                "background:#4f8af7;color:#fff;border-radius:3px 0 0 3px;padding:1px 4px",
                "background:#f79009;color:#fff;padding:1px 4px",
                "background:#1f2937;color:#e5e7eb;border-radius:0 3px 3px 0;padding:1px 4px");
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
        if (/^sw[.\-_]/.test(k)) out[k] = localStorage.getItem(k);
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
      "Servidor (vista + plantilla)": ms(info.server_ms),
      "Primer byte (TTFB)": ms(nav.responseStart - nav.requestStart),
      "DOM listo": ms(nav.domContentLoadedEventEnd),
      "Carga completa": ms(nav.loadEventEnd || performance.now()),
      "HTML transferido": kb(nav.transferSize),
    };
  }

  function resources() {
    return (performance.getEntriesByType ? performance.getEntriesByType("resource") : [])
      .filter(function (r) { return /\.(js|css|svg|png|webp|woff2?)(\?|$)/.test(r.name); })
      .map(function (r) {
        return { archivo: r.name.replace(location.origin, ""), tiempo: ms(r.duration), transferido: kb(r.transferSize),
                 "caché": r.transferSize === 0 ? "sí" : "no" };
      });
  }

  function report() {
    banner();
    var server = info.server || {};
    console.groupCollapsed("%c▸ Servidor%c " + info.endpoint + " · " + ms(info.server_ms) + " · " +
                           (server.sql_count || 0) + " consultas SQL", BLUE + ";" + BOLD, DIM);
    console.log("StorageWeb", info.version, "· Python", info.python, "· Flask", info.flask, "· perfil de ajustes", info.profile);
    console.log("Vista", info.endpoint, info.view_args, "· plantillas", (server.templates || []).join(", ") || "—");
    if (server.sql && server.sql.length) console.table(server.sql.map(function (q) { return { SQL: q }; }));
    console.groupEnd();
    console.groupCollapsed("%c▸ Persona%c " + (info.user ? info.user.username + " (" + info.user.role + ")" : "sin sesión") +
                           " · " + info.locale + " · tema " + info.theme, BLUE + ";" + BOLD, DIM);
    if (info.user) console.log("Permisos:", info.user.permissions.join(", ") || "ninguno");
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
  if (window.fetch) {
    var realFetch = window.fetch;
    window.fetch = function (input, init) {
      var started = performance.now();
      var method = (init && init.method) || (input && input.method) || "GET";
      var url = String((input && input.url) || input).replace(location.origin, "");
      return realFetch.apply(this, arguments).then(function (r) {
        var entry = { hora: now(), "método": method.toUpperCase(), "dirección": url, estado: r.status,
                      tiempo: ms(performance.now() - started), "tamaño": r.headers.get("Content-Length") || "—",
                      servidor: (r.headers.get("Server-Timing") || "").replace(/^.*dur=([\d.]+).*$/, "$1 ms") };
        push(requests, entry);
        var ok = r.status < 400;
        if (tracing || !ok) {
          console.log("%c⇄ " + entry["método"] + " %c" + url + " %c" + r.status + " · " + entry.tiempo,
                      "color:#8b5cf6;" + BOLD, "", ok ? "color:#12b76a" : "color:#f04438;" + BOLD);
        }
        renderPanel();
        return r;
      }, function (err) {
        push(requests, { hora: now(), "método": method, "dirección": url, estado: "error de red", tiempo: ms(performance.now() - started) });
        console.log("%c⇄ " + method + " " + url + " · error de red", "color:#f04438;" + BOLD, err);
        renderPanel();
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
    push(errors, { hora: now(), tipo: extension ? kind + " (extensión)" : kind, mensaje: message, "dónde": detail || "",
                   extension: extension });
    renderPanel();
    pill();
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
        if (tracing || t.duration > 200) console.log("%c⏱ tarea larga%c " + ms(t.duration), "color:#f79009;" + BOLD, DIM);
      });
    }).observe({ type: "longtask", buffered: true });
  } catch (e) { /* el navegador no lo sabe medir */ }
  // Navegación parcial (softnav.js): qué página, cuánto tardó
  var navStarted = 0;
  document.addEventListener("sw:content", function () {
    var took = navStarted ? performance.now() - navStarted : 0;
    navStarted = 0;
    push(navigations, { hora: now(), "dirección": location.pathname + location.search, tiempo: ms(took) });
    console.log("%c↪ navegación parcial%c " + location.pathname + location.search + (took ? " · " + ms(took) : ""),
                "color:#12b76a;" + BOLD, "");
    renderPanel();
  });
  new MutationObserver(function () {
    if (document.documentElement.classList.contains("is-navigating") && !navStarted) navStarted = performance.now();
  }).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

  // ------------------------------------------------------------------ el panel
  var panel = null, active = "page", pillNode = null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }

  function table(rows) {
    if (!rows || !rows.length) return el("p", "sw-dev-empty", "Nada todavía.");
    var cols = Object.keys(rows[0]).filter(function (c) { return c.charAt(0) !== "_"; });
    var t = el("table", "sw-dev-table");
    var head = el("tr");
    cols.forEach(function (c) { head.appendChild(el("th", null, c)); });
    head.appendChild(el("th", "sw-dev-copy-col"));
    t.appendChild(el("thead")).appendChild(head);
    var body = el("tbody");
    function text(v) { return typeof v === "object" ? JSON.stringify(v) : String(v === undefined ? "" : v); }
    rows.slice().reverse().forEach(function (r) {
      var tr = el("tr", r._dim ? "is-dim" : null);
      cols.forEach(function (c) { tr.appendChild(el("td", null, text(r[c]))); });
      // Copiar la línea: una consulta SQL, tal cual; lo demás, «columna: valor» por línea
      var cell = el("td", "sw-dev-copy-col");
      var b = el("button", "sw-dev-row-copy", "⧉");
      b.type = "button";
      b.title = "Copiar esta línea";
      b.addEventListener("click", function () {
        var out = r.consulta !== undefined ? String(r.consulta)
          : cols.map(function (c) { return c + ": " + text(r[c]); }).join("\n");
        copyText(out, b, "✓");
      });
      cell.appendChild(b);
      tr.appendChild(cell);
      body.appendChild(tr);
    });
    t.appendChild(body);
    return t;
  }

  function kv(obj) {
    return table(Object.keys(obj).map(function (k) {
      var v = obj[k];
      return { clave: k, valor: typeof v === "object" ? JSON.stringify(v, null, 1) : String(v) };
    }));
  }

  var TABS = {
    page: ["Página", function () {
      var server = info.server || {};
      var box = el("div");
      box.appendChild(kv({ "Vista": info.endpoint, "Dirección": info.method + " " + location.pathname + location.search,
                           "Plantillas": (server.templates || []).join(", "), "Servidor": ms(info.server_ms),
                           "Consultas SQL": server.sql_count || 0, "Persona": info.user ? info.user.username + " (" + info.user.role + ")" : "—",
                           "Idioma · tema": info.locale + " · " + info.theme, "Versión": info.version + " · Python " + info.python + " · Flask " + info.flask }));
      var t = timings();
      if (t) box.appendChild(kv(t));
      return box;
    }],
    sql: ["SQL", function () { return table(((info.server || {}).sql || []).map(function (q, i) { return { "#": i + 1, consulta: q }; })); }],
    requests: ["Peticiones", function () { return table(requests); }],
    nav: ["Navegación", function () { return table(navigations); }],
    errors: ["Errores", function () {
      return table(errors.map(function (x) {
        return { hora: x.hora, tipo: x.tipo, mensaje: x.mensaje, "dónde": x["dónde"], _dim: x.extension };
      }));
    }],
    data: ["Datos", function () { return kv(pageData()); }],
    store: ["Almacenamiento", function () { return kv(storeKeys()); }],
    sw: ["SW", function () { return table(helpers()); }],
  };

  // Todo lo de esta página, para pegarlo en un mensaje o una incidencia
  function fullReport() {
    return { "página": location.href, hora: new Date().toISOString(), navegador: navigator.userAgent,
             ventana: window.innerWidth + "×" + window.innerHeight, servidor: info, tiempos: timings(),
             recursos: resources(), peticiones: requests, errores: errors, navegaciones: navigations, datos: pageData(),
             almacenamiento: storeKeys() };
  }

  // Una tabla (filas de objetos) como texto con tabuladores: se pega bien en una hoja de cálculo o un mensaje
  function asText(rows) {
    if (!rows || !rows.length) return "";
    var cols = Object.keys(rows[0]).filter(function (c) { return c.charAt(0) !== "_"; });
    return [cols.join("\t")].concat(rows.map(function (r) {
      return cols.map(function (c) { var v = r[c]; return typeof v === "object" ? JSON.stringify(v) : String(v === undefined ? "" : v); }).join("\t");
    })).join("\n");
  }

  var TAB_ROWS = {
    page: function () { var r = fullReport(); return [{ clave: "servidor", valor: r.servidor }, { clave: "tiempos", valor: r.tiempos }]; },
    sql: function () { return ((info.server || {}).sql || []).map(function (q, i) { return { "#": i + 1, consulta: q }; }); },
    requests: function () { return requests; },
    nav: function () { return navigations; },
    errors: function () { return errors; },
    data: function () { var d = pageData(); return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    store: function () { var d = storeKeys(); return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    sw: helpers,
  };

  function copyText(text, button, doneLabel) {
    var done = function () {
      if (!button) return;
      var label = button.textContent;
      button.textContent = doneLabel || "Copiado";
      setTimeout(function () { button.textContent = label; }, 1200);
    };
    if (SW.copy) SW.copy(text).then(function (ok) { if (ok) done(); });
    else if (navigator.clipboard) navigator.clipboard.writeText(text).then(done);
  }

  function renderPanel() {
    if (!panel || panel.hidden) return;
    var body = panel.querySelector(".sw-dev-body");
    body.textContent = "";
    body.appendChild(TABS[active][1]());
    Array.prototype.forEach.call(panel.querySelectorAll(".sw-dev-tab"), function (b) {
      b.classList.toggle("is-on", b.dataset.tab === active);
      if (b.dataset.tab === "errors") b.textContent = "Errores" + (realErrors().length ? " (" + realErrors().length + ")" : "");
      if (b.dataset.tab === "requests") b.textContent = "Peticiones (" + requests.length + ")";
    });
  }

  function buildPanel() {
    panel = el("section", "sw-dev-panel");
    panel.hidden = true;
    panel.setAttribute("aria-label", "Herramientas de desarrollo");
    var head = el("div", "sw-dev-head");
    head.appendChild(el("strong", null, "StorageWeb · desarrollo"));
    var tabs = el("div", "sw-dev-tabs");
    Object.keys(TABS).forEach(function (key) {
      var b = el("button", "sw-dev-tab", TABS[key][0]);
      b.type = "button";
      b.dataset.tab = key;
      b.addEventListener("click", function () { active = key; renderPanel(); });
      tabs.appendChild(b);
    });
    head.appendChild(tabs);
    var copyTab = el("button", "sw-dev-close", "Copiar");
    copyTab.type = "button";
    copyTab.title = "Copiar esta pestaña (texto con tabuladores)";
    copyTab.addEventListener("click", function () { copyText(asText(TAB_ROWS[active]()), copyTab); });
    head.appendChild(copyTab);
    var copyAll = el("button", "sw-dev-close", "Copiar todo");
    copyAll.type = "button";
    copyAll.title = "Copiar todo lo de esta página (JSON): para una incidencia";
    copyAll.addEventListener("click", function () { copyText(JSON.stringify(fullReport(), null, 2), copyAll); });
    head.appendChild(copyAll);
    var close = el("button", "sw-dev-close", "×");
    close.type = "button";
    close.title = "Cerrar (Ctrl+Mayús+D)";
    close.addEventListener("click", toggle);
    head.appendChild(close);
    panel.appendChild(head);
    panel.appendChild(el("div", "sw-dev-body"));
    document.body.appendChild(panel);
  }

  function toggle() {
    if (!panel) buildPanel();
    panel.hidden = !panel.hidden;
    renderPanel();
  }

  // La píldora se arrastra a donde no moleste (se recuerda en este navegador; doble clic la devuelve a su sitio).
  // Un clic sin arrastrar abre el panel
  var PILL_KEY = "sw.dev-pill", moved = false;
  function place(node, x, y) {
    var w = node.offsetWidth, h = node.offsetHeight;
    x = Math.max(4, Math.min(window.innerWidth - w - 4, x));
    y = Math.max(4, Math.min(window.innerHeight - h - 4, y));
    node.style.left = x + "px";
    node.style.top = y + "px";
    node.style.bottom = "auto";
    return { x: x, y: y };
  }
  function draggable(node) {
    try {
      var saved = JSON.parse(localStorage.getItem(PILL_KEY) || "null");
      if (saved) place(node, saved.x, saved.y);
    } catch (e) { /* sin almacenamiento: en su sitio */ }
    var start = null;
    node.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      var r = node.getBoundingClientRect();
      start = { x: e.clientX, y: e.clientY, left: r.left, top: r.top };
      moved = false;
      node.setPointerCapture(e.pointerId);
    });
    node.addEventListener("pointermove", function (e) {
      if (!start) return;
      var dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 4) return;
      moved = true;
      node.classList.add("is-dragging");
      place(node, start.left + dx, start.top + dy);
    });
    node.addEventListener("pointerup", function () {
      if (!start) return;
      start = null;
      node.classList.remove("is-dragging");
      if (moved) {
        var r = node.getBoundingClientRect();
        try { localStorage.setItem(PILL_KEY, JSON.stringify({ x: Math.round(r.left), y: Math.round(r.top) })); } catch (e) { /* nada */ }
        setTimeout(function () { moved = false; }, 0);    // el «click» que llega justo después no abre el panel
      }
    });
    node.addEventListener("dblclick", function () {
      node.style.left = node.style.top = node.style.bottom = "";
      try { localStorage.removeItem(PILL_KEY); } catch (e) { /* nada */ }
    });
    window.addEventListener("resize", function () {
      if (node.style.top) { var r = node.getBoundingClientRect(); place(node, r.left, r.top); }
    });
  }

  var stylesReady = false;
  styled.then(function () { stylesReady = true; });

  function pill() {
    if (!stylesReady) { styled.then(pill); return; }        // sin sus estilos, todavía no
    if (!pillNode) {
      pillNode = el("button", "sw-dev-pill");
      pillNode.type = "button";
      pillNode.title = "Herramientas de desarrollo (Ctrl+Mayús+D)";
      pillNode.addEventListener("click", function () { if (!moved) toggle(); });
      document.body.appendChild(pillNode);
      draggable(pillNode);
    }
    var server = info.server || {};
    pillNode.textContent = "DEV · " + info.endpoint + " · " + ms(info.server_ms) + " · " + (server.sql_count || 0) + " SQL" +
      (realErrors().length ? " · ⚠ " + realErrors().length : "");
    pillNode.classList.toggle("has-errors", realErrors().length > 0);
  }

  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey && e.shiftKey && (e.key === "D" || e.key === "d")) { e.preventDefault(); toggle(); }
  });

  // ------------------------------------------------------------------ SW.debug
  SW.debug = {
    info: info,
    help: function () {
      console.log("%cSW.debug%c\n" +
        "  .info            lo que sabe el servidor de esta página\n" +
        "  .requests()      las peticiones fetch (tabla)\n" +
        "  .errors()        errores de JS, promesas y CSP\n" +
        "  .navigations()   las navegaciones parciales\n" +
        "  .data()          los bloques JSON de la página (#…-config)\n" +
        "  .store()         lo que guarda la aplicación en localStorage\n" +
        "  .sql()           las consultas SQL de la petición\n" +
        "  .trace(true)     registrar cada fetch y tarea larga (false para parar)\n" +
        "  .copy()          copiar todo (JSON) al portapapeles; .report() lo devuelve\n" +
        "  .panel()         abrir o cerrar el panel (Ctrl+Mayús+D)", BLUE + ";" + BOLD, "font-family:monospace");
    },
    requests: function () { console.table(requests); return requests; },
    errors: function () { console.table(errors); return errors; },
    navigations: function () { console.table(navigations); return navigations; },
    data: function () { var d = pageData(); console.log(d); return d; },
    store: function () { var s = storeKeys(); console.table(s); return s; },
    sql: function () { var q = (info.server || {}).sql || []; console.table(q); return q; },
    trace: function (on) { tracing = on !== false; console.log("Registro detallado", tracing ? "activado" : "desactivado"); },
    panel: toggle,
    report: fullReport,
    copy: function () { copyText(JSON.stringify(fullReport(), null, 2)); return "copiado"; },
  };

  // Tras una navegación parcial, lo del servidor es el de la página nueva (softnav.js trae su #sw-debug)
  document.addEventListener("sw:content", function () {
    var fresh = document.getElementById("sw-debug");
    try { if (fresh) { info = JSON.parse(fresh.textContent); SW.debug.info = info; } } catch (e) { /* el de antes */ }
    pill();
  });

  function start() {
    report();
    pill();
  }
  if (document.readyState === "complete") setTimeout(start, 0);
  else window.addEventListener("load", function () { setTimeout(start, 0); });   // tras load: ya hay loadEventEnd
})();
