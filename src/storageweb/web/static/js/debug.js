// Herramientas de desarrollo: solo con «storageweb serve --dev» (base.html deja en #sw-debug lo que sabe el servidor
// de esta página y carga este script y css/debug.css). En producción nada de esto llega al navegador.
//
// * Al cargar: la cabecera (el cubo y el nombre en ASCII) y grupos plegados con el servidor (vista, plantillas,
//   tiempo, consultas SQL), la persona, los tiempos del navegador, los recursos, los datos JSON de la página, el
//   almacenamiento local y las ayudas SW.
// * En vivo: cada fetch (método, dirección, estado, tiempo, tamaño), cada navegación parcial (softnav.js), los errores
//   de JavaScript y de promesas, las violaciones de la CSP y las tareas largas (más de 50 ms).
// * Un panel (la píldora «DEV» abajo a la izquierda, o Ctrl+Mayús+D) con todo eso por pestañas, y además: el tiempo
//   del servidor partido (SQL, plantillas, la vista), las consultas con su tiempo y las repetidas, las últimas
//   peticiones al servidor con lo que dejaron (auditoría, notificaciones, log: web/devtools.py, /_dev/requests), la
//   sesión, los ajustes de la página con su origen, los componentes, «¿de dónde sale este estilo?», los textos sin
//   traducir, lo básico de accesibilidad y «ver como» (tema, idioma, ancho).
// * Más: de dónde sale cada consulta y abrirlo en VS Code, de qué plantilla sale un elemento, ver como otra persona o
//   un rol, el correo de prueba (las notificaciones no se envían: se ven aquí), simular lentitud, fallos o adelantar
//   el reloj, lo que corre por detrás, las cachés, recargar el CSS sin recargar la página y copiar como curl.
// * La píldora avisa sin abrirla: en rojo con errores, en ámbar con consultas repetidas, muchas o lentas, textos
//   sin traducir o componentes sin preparar (el porqué, en su title).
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
    console.log("Vista", info.endpoint, info.view_args, "· plantillas", templatesText(server.templates) || "—");
    if (server.repeated && server.repeated.length) console.warn("Consultas repetidas:", server.repeated);
    if (server.sql && server.sql.length) console.table(server.sql);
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
  var realFetch = null;
  if (window.fetch) {
    realFetch = window.fetch;
    window.fetch = function (input, init) {
      var started = performance.now();
      var method = (init && init.method) || (input && input.method) || "GET";
      var url = String((input && input.url) || input).replace(location.origin, "");
      return realFetch.apply(this, arguments).then(function (r) {
        var entry = { hora: now(), "método": method.toUpperCase(), "dirección": url, estado: r.status,
                      _curl: curlOf(method, url, headersOf(init), init && init.body),
                      tiempo: ms(performance.now() - started), "tamaño": r.headers.get("Content-Length") || "—",
                      servidor: (r.headers.get("Server-Timing") || "").replace(/^.*dur=([\d.]+).*$/, "$1 ms") };
        push(requests, entry);
        var ok = r.status < 400;
        if (tracing || !ok) {
          console.log("%c⇄ " + entry["método"] + " %c" + url + " %c" + r.status + " · " + entry.tiempo,
                      "color:#8b5cf6;" + BOLD, "", ok ? "color:#12b76a" : "color:#f04438;" + BOLD);
        }
        if (r.headers.get("X-SW-Debug") && panel && !panel.hidden && active === "server") loadServer();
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
    function text(v) { return v && v.nodeType ? v.textContent : typeof v === "object" ? JSON.stringify(v) : String(v === undefined ? "" : v); }
    rows.slice().reverse().forEach(function (r) {
      var tr = el("tr", r._dim ? "is-dim" : (r._warn ? "is-warn" : null));
      if (r._targets) {
        tr.classList.add("has-targets");
        tr.addEventListener("mouseenter", function () { outline(r._targets()); });
        tr.addEventListener("mouseleave", unoutline);
        tr.addEventListener("click", function (e) { if (!e.target.closest("button")) reveal(r._targets()); });
      }
      cols.forEach(function (c) {
        var v = r[c], td = el("td", typeof v === "number" ? "is-num" : null);
        if (v && v.nodeType) td.appendChild(v); else td.textContent = text(v);
        tr.appendChild(td);
      });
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
      if (r._curl) {
        var cb = el("button", "sw-dev-row-copy", "curl");
        cb.type = "button";
        cb.title = "Copiar como curl (la cookie de sesión, en $SESSION)";
        cb.addEventListener("click", function () { copyText(r._curl, cb, "✓"); });
        cell.appendChild(cb);
      }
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

  // ------------------------------------------------------------------ lo del servidor (web/devtools.py)
  function server() { return info.server || {}; }
  function templatesText(list) {
    return (list || []).map(function (t) { return t.name + (t.ms === null || t.ms === undefined ? " (pintándose)" : " " + t.ms + " ms"); }).join(", ");
  }
  // El tiempo del servidor, partido: SQL, plantillas (las que ya acabaron) y el resto (la vista y lo demás)
  function breakdown() {
    var s = server();
    var total = info.server_ms || 0, sql = s.sql_ms || 0, render = s.render_ms || 0;
    return { "Total (hasta pintar)": ms(total), "SQL": ms(sql) + " · " + (s.sql_count || 0) + " consultas",
             "Plantillas acabadas": ms(render), "Vista y lo demás": ms(Math.max(0, total - sql - render)) };
  }

  // Las peticiones que ha atendido el servidor (también las de detrás y los envíos que redirigen), con lo que dejaron
  var serverRequests = [], lastServerId = 0, serverLoading = false;
  function loadServer() {
    if (serverLoading || !window.fetch) return;
    serverLoading = true;
    (realFetch || window.fetch)("/_dev/requests?after=" + lastServerId, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : { requests: [] }; })
      .then(function (data) {
        (data.requests || []).forEach(function (r) { serverRequests.push(r); lastServerId = Math.max(lastServerId, r.id); });
        if (serverRequests.length > 60) serverRequests.splice(0, serverRequests.length - 60);
        renderPanel();
      })
      .catch(function () { /* el servidor no tiene las herramientas (no es serve --dev) */ })
      .then(function () { serverLoading = false; });
  }

  function section(box, title, rows) {
    if (!rows || !rows.length) return;
    box.appendChild(el("p", "sw-dev-note", title));
    box.appendChild(table(rows));
  }

  function serverTab() {
    var box = el("div");
    var bar = el("div", "sw-dev-bar");
    var refresh = el("button", "sw-dev-btn", "Actualizar");
    refresh.type = "button";
    refresh.addEventListener("click", loadServer);
    bar.appendChild(refresh);
    bar.appendChild(el("span", "sw-dev-note", "Las últimas peticiones al servidor, también las de detrás (acciones, filas, envíos que redirigen)"));
    box.appendChild(bar);
    if (!serverRequests.length) { box.appendChild(el("p", "sw-dev-empty", "Nada todavía.")); return box; }
    serverRequests.slice().reverse().forEach(function (r) {
      var d = el("details", "sw-dev-req");
      var flags = [r.sql_count + " SQL · " + r.sql_ms + " ms"];
      if (r.repeated.length) flags.push(r.repeated.length + " repetidas");
      if (r.audit.length) flags.push(r.audit.length + " auditoría");
      if (r.notify.length) flags.push(r.notify.length + " notificaciones");
      if (r.logs.length) flags.push(r.logs.length + " log");
      if (r.untranslated.length) flags.push(r.untranslated.length + " sin traducir");
      var sum = el("summary", r.status >= 400 ? "is-bad" : (r.repeated.length || r.ms > 500 ? "is-warn" : null),
                   r.at + "  " + r.method + " " + r.path + "  " + r.status + "  " + r.ms + " ms  ·  " + flags.join(" · "));
      d.appendChild(sum);
      var inner = el("div", "sw-dev-req-body");
      inner.appendChild(kv({ "Vista": r.endpoint, "Plantillas": templatesText(r.templates) || "—", "Pintar": ms(r.render_ms) }));
      section(inner, "Auditoría", r.audit.map(function (a) { return { "acción": a.action, nivel: a.level, persona: a.user || "", objeto: a.target || "", detalle: a.detail || "" }; }));
      section(inner, "Notificaciones puestas en cola", r.notify.map(function (n) { return { aviso: n.event, canal: n.channel, para: n.audience + (n.user_id ? " #" + n.user_id : "") }; }));
      section(inner, "Log", r.logs.map(function (l) { return { nivel: l.level, origen: l.logger, mensaje: l.message, _warn: l.level !== "INFO" }; }));
      section(inner, "Consultas repetidas", r.repeated.map(function (q) { return { veces: q.times, consulta: q.sql, "de dónde": originsNode(q) }; }));
      var curl = el("div", "sw-dev-bar");
      curl.appendChild(button("Copiar como curl", function (e) { copyText(curlOf(r.method, r.path, {}, null) + (r.method !== "GET" ? "   # sin el cuerpo" : ""), e.target); }));
      inner.appendChild(curl);
      section(inner, "Consultas lentas", r.slow.map(function (q) { return { ms: q.ms, consulta: q.sql }; }));
      section(inner, "Textos sin traducir", r.untranslated.map(function (t) { return { texto: t }; }));
      d.appendChild(inner);
      box.appendChild(d);
    });
    return box;
  }

  function sqlTab() {
    var s = server(), box = el("div");
    section(box, "Repetidas: la misma consulta varias veces (¿una por fila? se puede pedir todo de una vez)",
            (s.repeated || []).map(function (r) { return { veces: r.times, consulta: r.sql, "de dónde": originsNode(r) }; }));
    box.appendChild(el("p", "sw-dev-note", (s.sql_count || 0) + " consultas · " + (s.sql_ms || 0) +
                       " ms (hasta la primera fila; en ámbar, las de 20 ms o más)"));
    box.appendChild(table((s.sql || []).map(function (q, i) {
      return { "#": i + 1, ms: q.ms, consulta: q.sql, "parámetros": q.params, "de dónde": whereNode(q.where), _warn: q.ms >= 20 };
    })));
    return box;
  }

  function settingsTab() {
    var rows = server().settings || [];
    if (!rows.length) return el("p", "sw-dev-empty", "No es una página de ajustes.");
    return table(rows.map(function (r) {
      return { campo: r.label, ruta: r.path, valor: r.value, origen: r.origin, bloqueado: r.locked || "", _warn: !!r.locked };
    }));
  }

  // ------------------------------------------------------------------ resaltar elementos de la página
  var outlined = [];
  function outline(els) {
    unoutline();
    outlined = Array.prototype.slice.call(els || []).filter(Boolean);
    outlined.forEach(function (n) { n.classList.add("sw-dev-outline"); });
  }
  function unoutline() {
    outlined.forEach(function (n) { n.classList.remove("sw-dev-outline"); });
    outlined = [];
  }
  function reveal(els) {
    var first = (els || [])[0];
    if (!first) return;
    first.scrollIntoView({ block: "center", behavior: "smooth" });
    outline(els);
    setTimeout(unoutline, 2000);
  }
  // Una descripción corta de un elemento: etiqueta, id y clases
  function describe(n) {
    if (!n || !n.tagName) return "";
    var text = n.tagName.toLowerCase() + (n.id ? "#" + n.id : "");
    if (n.classList && n.classList.length) text += "." + Array.prototype.slice.call(n.classList, 0, 3).join(".");
    return text;
  }

  // ------------------------------------------------------------------ componentes (SW.component, common.js)
  function componentsTab() {
    if (!SW.component || !SW.component.list) return el("p", "sw-dev-empty", "Sin SW.component.");
    var pending = SW.component.pending();
    var rows = SW.component.list().map(function (selector) {
      var found = document.querySelectorAll(selector);
      var missing = pending.filter(function (p) { return p === selector; }).length;
      return { componente: selector, elementos: found.length, "sin preparar": missing, _warn: missing > 0,
               _targets: function () { return document.querySelectorAll(selector); } };
    });
    var box = el("div");
    box.appendChild(el("p", "sw-dev-note", rows.length + " componentes · " + pending.length + " elementos sin preparar (tiene que ser 0) · pasa el ratón por una fila para verlos"));
    box.appendChild(table(rows));
    return box;
  }

  // ------------------------------------------------------------------ ¿de dónde sale este estilo?
  var picking = false, picked = null;
  // Especificidad aproximada (a, b, c): ids; clases, atributos y pseudoclases; etiquetas y pseudoelementos
  function specificity(selector) {
    var s = selector.replace(/:where\([^)]*\)/g, "").replace(/:(not|is|has)\(/g, " (");
    var a = (s.match(/#[\w-]+/g) || []).length;
    var b = (s.match(/\.[\w-]+|\[[^\]]*\]|:(?!:)[\w-]+/g) || []).length;
    var c = (s.replace(/#[\w-]+|\.[\w-]+|\[[^\]]*\]|:[\w-]+/g, " ").match(/(^|[\s>+~(])[a-z][\w-]*/gi) || []).length +
            (s.match(/::[\w-]+/g) || []).length;
    return [a, b, c];
  }
  function splitTop(text) {
    var out = [], depth = 0, start = 0;
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i);
      if (ch === "(" || ch === "[") depth++;
      else if (ch === ")" || ch === "]") depth--;
      else if (ch === "," && !depth) { out.push(text.slice(start, i)); start = i + 1; }
    }
    out.push(text.slice(start));
    return out.map(function (s) { return s.trim(); }).filter(Boolean);
  }
  function matchingRules(node) {
    var found = [], order = 0;
    function walk(rules, file, where) {
      Array.prototype.forEach.call(rules, function (rule) {
        order++;
        if (rule.selectorText !== undefined && rule.style) {
          var best = null;
          splitTop(rule.selectorText).forEach(function (part) {
            if (/::/.test(part)) return;                    // los pseudoelementos no son el elemento
            try {
              if (node.matches(part)) {
                var sp = specificity(part);
                if (!best || sp.join(",") > best.sp.join(",")) best = { part: part, sp: sp };
              }
            } catch (e) { /* un selector que el navegador no sabe probar */ }
          });
          if (best) {
            var props = [];
            for (var i = 0; i < rule.style.length; i++) {
              var name = rule.style[i];
              props.push({ name: name, value: rule.style.getPropertyValue(name), important: rule.style.getPropertyPriority(name) === "important" });
            }
            found.push({ file: file, where: where, selector: best.part, sp: best.sp, order: order, props: props });
          }
        } else if (rule.cssRules) {
          var cond = rule.media ? rule.media.mediaText : rule.conditionText || "";
          var applies = true;
          if (rule.media && rule.media.mediaText) applies = window.matchMedia(rule.media.mediaText).matches;
          if (applies) walk(rule.cssRules, file, (where ? where + " " : "") + (rule.media ? "@media " : rule.conditionText ? "@" + (rule.constructor.name || "").replace(/^CSS|Rule$/g, "").toLowerCase() + " " : "") + cond);
        }
      });
    }
    Array.prototype.forEach.call(document.styleSheets, function (sheet) {
      var file = sheet.href ? sheet.href.replace(location.origin, "").replace(/^\/static\//, "") : "<style>";
      try { walk(sheet.cssRules, file, ""); } catch (e) { /* de otro origen: no se puede leer */ }
    });
    // Cómo gana: !important, especificidad y, a igual, la de después
    function key(r) { return [r.sp[0], r.sp[1], r.sp[2], r.order]; }
    found.sort(function (x, y) {
      var a = key(x), b = key(y);
      for (var i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
      return 0;
    });
    // Lo que pisa otra regla de después (o con !important): tachado
    var seen = {}, seenImportant = {};
    for (var j = found.length - 1; j >= 0; j--) {
      found[j].props.forEach(function (p) {
        p.overridden = p.important ? !!seenImportant[p.name] : !!(seen[p.name] || seenImportant[p.name]);
        if (p.important) seenImportant[p.name] = true; else seen[p.name] = true;
      });
    }
    return found;
  }
  function stylesTab() {
    var box = el("div");
    var bar = el("div", "sw-dev-bar");
    var pick = el("button", "sw-dev-btn" + (picking ? " is-on" : ""), picking ? "Pulsa un elemento… (Esc para dejarlo)" : "Elegir un elemento");
    pick.type = "button";
    pick.addEventListener("click", function () { picking = !picking; renderPanel(); });
    bar.appendChild(pick);
    if (picked) bar.appendChild(el("span", "sw-dev-note", describe(picked)));
    box.appendChild(bar);
    if (!picked) {
      box.appendChild(el("p", "sw-dev-empty", "Elige un elemento de la página: de qué plantilla sale (con enlace para abrirla) y las reglas de estilo que le aplican, de qué fichero y en qué orden ganan (las de abajo ganan; tachado, lo que pisa otra)."));
      return box;
    }
    var chain = templatesOf(picked);
    var tpl = el("p", "sw-dev-note", "Plantillas (de fuera a dentro): ");
    if (!chain.length) tpl.appendChild(document.createTextNode("ninguna marca (la pintó JavaScript, o es el documento)"));
    chain.forEach(function (name, i) { if (i) tpl.appendChild(document.createTextNode(" › ")); tpl.appendChild(templateLink(name)); });
    box.appendChild(tpl);
    var rules = matchingRules(picked);
    if (!rules.length) { box.appendChild(el("p", "sw-dev-empty", "Ninguna regla de las hojas de la aplicación.")); return box; }
    var list = el("div", "sw-dev-rules");
    rules.forEach(function (r) {
      var item = el("div", "sw-dev-rule");
      item.appendChild(el("div", "sw-dev-rule-head", r.file + (r.where ? "  " + r.where : "") + "   (" + r.sp.join(",") + ")"));
      item.appendChild(el("div", "sw-dev-rule-sel", r.selector));
      r.props.forEach(function (p) {
        item.appendChild(el("div", "sw-dev-prop" + (p.overridden ? " is-over" : ""), p.name + ": " + p.value + (p.important ? " !important" : "")));
      });
      list.appendChild(item);
    });
    box.appendChild(list);
    return box;
  }
  document.addEventListener("mouseover", function (e) {
    if (!picking || (panel && panel.contains(e.target)) || e.target === pillNode) return;
    outline([e.target]);
  }, true);
  document.addEventListener("click", function (e) {
    if (!picking || (panel && panel.contains(e.target)) || e.target === pillNode) return;
    e.preventDefault();
    e.stopPropagation();
    picking = false;
    picked = e.target;
    unoutline();
    active = "styles";
    if (panel && panel.hidden) toggle(); else renderPanel();
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && picking) { picking = false; unoutline(); renderPanel(); }
  });

  // ------------------------------------------------------------------ textos sin traducir
  function textTargets(text) {
    var out = [];
    var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (var n = walker.nextNode(); n && out.length < 20; n = walker.nextNode()) {
      if (n.nodeValue.indexOf(text) >= 0 && n.parentElement && !(panel && panel.contains(n))) out.push(n.parentElement);
    }
    return out;
  }
  function untranslated() {
    var rows = (server().untranslated || []).map(function (t) { return { texto: t, "dónde": "servidor" }; });
    (SW.tMissing ? SW.tMissing() : []).forEach(function (t) { rows.push({ texto: t, "dónde": "JavaScript (SW.t)" }); });
    return rows;
  }
  function textsTab() {
    if ((info.locale || "en") === "en") return el("p", "sw-dev-empty", "La página está en inglés, el idioma de los textos: no hay nada que traducir. Prueba con «Ver como» en otro idioma.");
    var rows = untranslated().map(function (r) {
      return { texto: r.texto, "dónde": r["dónde"], _targets: function () { return textTargets(r.texto.split("%(")[0].trim()); } };
    });
    var box = el("div");
    box.appendChild(el("p", "sw-dev-note", rows.length ? "Sin traducción al " + info.locale + " (tools/i18n.py update y su msgstr en el .po; los de JavaScript, además, en web/js_messages.py) · pasa el ratón para verlos en la página" : "Todo traducido."));
    if (rows.length) box.appendChild(table(rows));
    return box;
  }

  // ------------------------------------------------------------------ accesibilidad básica
  function visible(n) { return !!(n.offsetWidth || n.offsetHeight || n.getClientRects().length) && !(panel && panel.contains(n)); }
  function nameOf(n) {
    var label = n.getAttribute("aria-label") || n.getAttribute("title") || "";
    var by = n.getAttribute("aria-labelledby");
    if (by) by.split(/\s+/).forEach(function (id) { var t = document.getElementById(id); if (t) label += " " + t.textContent; });
    if (!label.trim()) label = (n.textContent || "").trim();
    if (!label.trim()) { var img = n.querySelector("img[alt]"); if (img) label = img.getAttribute("alt"); }
    return label.trim();
  }
  function a11yIssues() {
    var out = [];
    Array.prototype.forEach.call(document.querySelectorAll("button, a[href], [role=button], summary"), function (n) {
      if (visible(n) && !nameOf(n)) out.push({ problema: "Botón o enlace sin nombre", elemento: describe(n), _el: n });
    });
    Array.prototype.forEach.call(document.querySelectorAll("img"), function (n) {
      if (visible(n) && !n.hasAttribute("alt")) out.push({ problema: "Imagen sin alt", elemento: describe(n), _el: n });
    });
    Array.prototype.forEach.call(document.querySelectorAll("input, select, textarea"), function (n) {
      if (!visible(n) || /^(hidden|submit|button|reset|image)$/.test(n.type)) return;
      var labelled = n.getAttribute("aria-label") || n.getAttribute("aria-labelledby") || n.closest("label") ||
                     (n.id && document.querySelector('label[for="' + n.id + '"]')) || n.getAttribute("title");
      if (!labelled) out.push({ problema: n.placeholder ? "Campo con solo placeholder" : "Campo sin etiqueta", elemento: describe(n) + (n.name ? " [name=" + n.name + "]" : ""), _el: n });
    });
    var ids = {};
    Array.prototype.forEach.call(document.querySelectorAll("[id]"), function (n) {
      if (panel && panel.contains(n)) return;
      if (ids[n.id]) out.push({ problema: "id repetido", elemento: "#" + n.id, _el: n });
      ids[n.id] = true;
    });
    return out;
  }
  function a11yTab() {
    var issues = a11yIssues();
    var box = el("div");
    box.appendChild(el("p", "sw-dev-note", issues.length ? issues.length + " avisos (lo básico; no sustituye a una revisión) · pasa el ratón para verlos, pulsa para ir" : "Nada que avisar en lo básico (nombres de botones y enlaces, alt de las imágenes, etiquetas de los campos, ids repetidos)."));
    if (issues.length) box.appendChild(table(issues.map(function (i) {
      return { problema: i.problema, elemento: i.elemento, _warn: true, _targets: function () { return [i._el]; } };
    })));
    return box;
  }

  // ------------------------------------------------------------------ ver como
  function viewTab() {
    var box = el("div", "sw-dev-view");
    function group(title, buttons) {
      var row = el("div", "sw-dev-bar");
      row.appendChild(el("span", "sw-dev-note", title));
      buttons.forEach(function (b) {
        var btn = el("button", "sw-dev-btn" + (b.on ? " is-on" : ""), b.label);
        btn.type = "button";
        btn.addEventListener("click", b.go);
        row.appendChild(btn);
      });
      box.appendChild(row);
    }
    var theme = document.documentElement.getAttribute("data-theme");
    group("Tema (solo esta página, sin guardar):", ["light", "dark", "system"].map(function (code) {
      return { label: { light: "Claro", dark: "Oscuro", system: "Del sistema" }[code], on: theme === code,
               go: function () { document.documentElement.setAttribute("data-theme", code); renderPanel(); } };
    }));
    function lang(code) {
      var url = new URL(location.href);
      url.searchParams.set("_lang", code);
      location.href = url.toString();
    }
    var forced = server().view_as_lang;
    group("Idioma (se recuerda hasta quitarlo):", [
      { label: "Español", on: forced === "es", go: function () { lang("es"); } },
      { label: "English", on: forced === "en", go: function () { lang("en"); } },
      { label: "El de siempre", on: !forced, go: function () { lang("off"); } },
    ]);
    box.appendChild(peopleBox());
    function sized(w, h) { return function () { window.open(location.href, "sw-dev-" + w, "width=" + w + ",height=" + h); }; }
    group("Ancho (en una ventana aparte):", [
      { label: "Móvil 390×844", go: sized(390, 844) }, { label: "Tablet 820×1180", go: sized(820, 1180) },
      { label: "Portátil 1280×800", go: sized(1280, 800) },
    ]);
    return box;
  }

  // ------------------------------------------------------------------ la píldora: los avisos sin abrir el panel
  // Los avisos de la píldora (ámbar), cada uno con la pestaña donde se ve el porqué
  function warningItems() {
    var s = server(), out = [];
    if ((s.repeated || []).length) out.push({ text: s.repeated.length + (s.repeated.length === 1 ? " consulta repetida" : " consultas repetidas") + " (la misma varias veces: ¿una por fila?)", tab: "sql" });
    if ((s.sql_count || 0) > 40) out.push({ text: s.sql_count + " consultas (más de 40)", tab: "sql" });
    if ((info.server_ms || 0) > 500) out.push({ text: "respuesta lenta (" + ms(info.server_ms) + ")", tab: "page" });
    var texts = untranslated().length;
    if (texts && info.locale !== "en") out.push({ text: texts + " textos sin traducir", tab: "texts" });
    if (SW.component && SW.component.pending && SW.component.pending().length) out.push({ text: SW.component.pending().length + " elementos sin preparar", tab: "components" });
    return out;
  }
  function warnings() { return warningItems().map(function (w) { return w.text; }); }

  // ------------------------------------------------------------------ peticiones al panel del servidor (/_dev/)
  function devGet(url) {
    return (realFetch || window.fetch)(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); });
  }
  function devPost(url, body) {
    return (realFetch || window.fetch)(url, {
      method: "POST", credentials: "same-origin", body: JSON.stringify(body || {}),
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": SW.csrf || "" },
    }).then(function (r) { return r.json(); });
  }
  function button(label, onClick, cls) {
    var b = el("button", "sw-dev-btn" + (cls ? " " + cls : ""), label);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }
  function devState() { return server().dev || {}; }

  // ------------------------------------------------------------------ abrir en VS Code
  function vscode(file, line, text) {
    var a = el("a", "sw-dev-link", text || (file.split(/[\\/]/).pop() + (line ? ":" + line : "")));
    a.href = "vscode://file/" + String(file).replace(/\\/g, "/") + (line ? ":" + line : "");
    a.title = "Abrir en VS Code: " + file + (line ? ":" + line : "");
    return a;
  }
  function templateFile(name) {
    var files = server().template_files || {};
    return files[String(name).split("#")[0]] || null;
  }
  function templateLink(name) {
    var file = templateFile(name);
    return file ? vscode(file, null, name) : el("span", null, name);
  }
  // De dónde salió una consulta repetida: cada sitio en su línea, con las veces si son varias
  function originsNode(r) {
    if (!r.origins || r.origins.length < 2) return whereNode(r.where);
    var box = el("div");
    r.origins.forEach(function (o) {
      var line = el("div", "sw-dev-origin");
      line.appendChild(el("span", "sw-dev-times", o.times + "×"));
      line.appendChild(whereNode(o.where));
      box.appendChild(line);
    });
    return box;
  }
  function whereNode(where) {
    var box = el("span", "sw-dev-where");
    (where || []).forEach(function (w, i) {
      if (i) box.appendChild(document.createTextNode(" ← "));
      box.appendChild(vscode(w.file, w.line, w.at + " " + w.fn + "()"));
    });
    return box;
  }

  // ------------------------------------------------------------------ ¿de qué plantilla sale este elemento?
  // Las marcas que deja el servidor en desarrollo (web/devtools.py): <!--sw-tpl nombre--> … <!--/sw-tpl nombre-->
  function templatesOf(node) {
    var stack = [];
    var it = document.createNodeIterator(document, NodeFilter.SHOW_COMMENT);   // la del documento, antes de <html>
    for (var c = it.nextNode(); c; c = it.nextNode()) {
      if (!(c.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING)) break;   // ya pasado el elemento
      var data = c.data;
      if (data.indexOf("sw-tpl ") === 0) stack.push(data.slice(7));
      else if (data.indexOf("/sw-tpl ") === 0) {
        var name = data.slice(8), at = stack.lastIndexOf(name);
        if (at >= 0) stack.splice(at, 1);
      }
    }
    return stack;
  }

  // ------------------------------------------------------------------ recargar el CSS sin recargar la página
  function reloadCss() {
    var n = 0;
    Array.prototype.forEach.call(document.querySelectorAll('link[rel="stylesheet"]'), function (link) {
      var url;
      try { url = new URL(link.href); } catch (e) { return; }
      if (url.origin !== location.origin) return;
      url.searchParams.set("_v", String(Date.now()));
      var fresh = link.cloneNode();
      fresh.href = url.toString();
      fresh.onload = fresh.onerror = function () { link.remove(); };       // sin parpadeo: la vieja hasta que llega
      link.after(fresh);
      n += 1;
    });
    console.log("%c↻ CSS%c " + n + " hojas recargadas", "color:#12b76a;" + BOLD, "");
    return n;
  }

  // ------------------------------------------------------------------ copiar como curl
  function shell(text) { return "'" + String(text).replace(/'/g, "'\\''") + "'"; }
  function curlOf(method, url, headers, body) {
    var parts = ["curl", "-X", (method || "GET").toUpperCase(), shell(location.origin + url)];
    // La sesión es una cookie HttpOnly: no la ve el JavaScript. Cópiala de las herramientas del navegador
    parts.push("-b", shell("session=$SESSION"));
    Object.keys(headers || {}).forEach(function (k) { parts.push("-H", shell(k + ": " + headers[k])); });
    if (body instanceof FormData) {
      body.forEach(function (v, k) { parts.push("-F", shell(k + "=" + (typeof v === "string" ? v : "@" + (v.name || "archivo")))); });
    } else if (body !== undefined && body !== null && body !== "") {
      parts.push("--data-raw", shell(String(body)));
    }
    return parts.join(" ");
  }
  function headersOf(init) {
    var out = {};
    var h = init && init.headers;
    if (!h) return out;
    if (typeof h.forEach === "function" && !(h instanceof Array)) h.forEach(function (v, k) { out[k] = v; });
    else Object.keys(h).forEach(function (k) { out[k] = h[k]; });
    return out;
  }

  // ------------------------------------------------------------------ correo de prueba (lo que se habría enviado)
  var outbox = { capture: true, messages: [] };
  function loadOutbox() {
    devGet("/_dev/outbox").then(function (data) { outbox = data; renderPanel(); }).catch(function () { /* nada */ });
  }
  function outboxTab() {
    var box = el("div");
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button(outbox.capture ? "Correo de prueba: activado" : "Correo de prueba: apagado (se envía de verdad)", function () {
      devPost("/_dev/outbox/capture", { on: !outbox.capture }).then(loadOutbox);
    }, outbox.capture ? "is-on" : null));
    bar.appendChild(button("Actualizar", loadOutbox));
    bar.appendChild(button("Vaciar", function () { devPost("/_dev/outbox/clear").then(loadOutbox); }));
    box.appendChild(bar);
    box.appendChild(el("p", "sw-dev-note", "Con el correo de prueba, las notificaciones no salen del equipo: aquí se ve cómo quedaría cada una (correo, Microsoft 365, Teams, Telegram, webhook)."));
    if (!outbox.messages.length) { box.appendChild(el("p", "sw-dev-empty", "Nada todavía.")); return box; }
    outbox.messages.slice().reverse().forEach(function (m) {
      var d = el("details", "sw-dev-req");
      d.appendChild(el("summary", null, m.at + "  " + m.channel + "  " + ((m.to || []).join(", ") || "—") + (m.subject ? "  ·  " + m.subject : "")));
      var inner = el("div", "sw-dev-req-body");
      if (m.has_html) inner.appendChild(button("Ver el correo", function () { window.open("/_dev/outbox/" + m.id, "sw-dev-mail-" + m.id); }));
      if (m.text) inner.appendChild(el("pre", "sw-dev-pre", m.text));
      (m.texts || []).forEach(function (t) { inner.appendChild(el("pre", "sw-dev-pre", t)); });
      if (m.silent !== undefined) inner.appendChild(el("p", "sw-dev-note", (m.silent ? "sin sonido" : "con sonido") + (m.thread ? " · tema " + m.thread : "")));
      if (m.card) inner.appendChild(el("pre", "sw-dev-pre", JSON.stringify(m.card, null, 2)));
      if (m.payload) inner.appendChild(el("pre", "sw-dev-pre", JSON.stringify(m.payload, null, 2)));
      d.appendChild(inner);
      box.appendChild(d);
    });
    return box;
  }

  // ------------------------------------------------------------------ simular: lentitud, fallos y el reloj
  function simulateTab() {
    var box = el("div"), dev = devState(), sim = dev.simulate || {};
    function arm(body) { devPost("/_dev/simulate", body).then(function (d) { info.server.dev.simulate = d.simulate; pill(); renderPanel(); }); }
    var row = el("div", "sw-dev-bar");
    row.appendChild(el("span", "sw-dev-note", "Las siguientes peticiones al servidor (no las del panel):"));
    row.appendChild(button("+3 s a la siguiente", function () { arm({ delay_ms: 3000, times: 1 }); }));
    row.appendChild(button("+3 s a las 5 siguientes", function () { arm({ delay_ms: 3000, times: 5 }); }));
    [500, 503, 404, 403, 409].forEach(function (status) {
      row.appendChild(button(status + " en la siguiente", function () { arm({ status: status, times: 1 }); }));
    });
    row.appendChild(button("Quitar", function () { arm({ times: 0 }); }));
    box.appendChild(row);
    box.appendChild(el("p", "sw-dev-note", sim.times ? "Pendiente: " + sim.times + " peticiones" + (sim.delay_ms ? " · +" + sim.delay_ms + " ms" : "") + (sim.status ? " · error " + sim.status : "") : "Nada simulado."));
    var clockRow = el("div", "sw-dev-bar");
    clockRow.appendChild(el("span", "sw-dev-note", "Reloj de la aplicación:"));
    [1, 7, 30, 90, 365].forEach(function (days) {
      clockRow.appendChild(button("+" + days + " d", function () {
        devPost("/_dev/clock", { days: (dev.clock_days || 0) + days }).then(function (d) { info.server.dev.clock_days = d.days; pill(); renderPanel(); });
      }));
    });
    clockRow.appendChild(button("Hora real", function () {
      devPost("/_dev/clock", { days: 0 }).then(function (d) { info.server.dev.clock_days = d.days; pill(); renderPanel(); });
    }, !dev.clock_days ? "is-on" : null));
    box.appendChild(clockRow);
    box.appendChild(el("p", "sw-dev-note", (dev.clock_days ? "Adelantado " + dev.clock_days + " días. " : "") +
      "Recarga la página para verlo. Ojo: con el reloj adelantado caducan las sesiones, los enlaces y los códigos; solo afecta a este servidor de desarrollo."));
    return box;
  }

  // ------------------------------------------------------------------ ver como otra persona o un rol
  var people = null;
  function viewAs(spec) {
    var url = new URL(location.href);
    url.searchParams.set("_as", spec);
    location.href = url.toString();
  }
  function peopleBox() {
    var box = el("div");
    var current = server().view_as;
    var row = el("div", "sw-dev-bar");
    row.appendChild(el("span", "sw-dev-note", "Persona o rol (solo si entraste como administrador):"));
    if (current) row.appendChild(button("Volver a " + current.real, function () { viewAs("off"); }, "is-on"));
    box.appendChild(row);
    if (current) box.appendChild(el("p", "sw-dev-note", "Viendo como " + current.label + " (tú eres " + current.real + "): lo que hagas, lo haces como esa persona."));
    if (!people) {
      devGet("/_dev/people").then(function (d) { people = d; renderPanel(); }).catch(function () { people = { people: [], roles: [] }; });
      box.appendChild(el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    var roles = el("div", "sw-dev-bar");
    roles.appendChild(el("span", "sw-dev-note", "Rol:"));
    people.roles.forEach(function (r) {
      roles.appendChild(button(r.label, function () { viewAs("role:" + r.key); }, current && current.spec === "role:" + r.key ? "is-on" : null));
    });
    box.appendChild(roles);
    var who = el("div", "sw-dev-bar");
    who.appendChild(el("span", "sw-dev-note", "Persona:"));
    people.people.forEach(function (p) {
      who.appendChild(button(p.username + " (" + p.role + ")" + (p.enabled ? "" : " ✗"), function () { viewAs("user:" + p.uid); },
                             current && current.spec === "user:" + p.uid ? "is-on" : null));
    });
    box.appendChild(who);
    return box;
  }

  // ------------------------------------------------------------------ lo que corre por detrás
  var bg = null;
  function loadBackground() { devGet("/_dev/background").then(function (d) { bg = d; renderPanel(); }).catch(function () { /* nada */ }); }
  function backgroundTab() {
    var box = el("div");
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Actualizar", loadBackground));
    box.appendChild(bar);
    if (!bg) { loadBackground(); box.appendChild(el("p", "sw-dev-empty", "Cargando…")); return box; }
    var s = bg.scheduler || {};
    box.appendChild(kv({ "Programador": s.running ? "en marcha" : "parado", "Desde": s.started || "—", "Última vuelta": s.last || "—",
                         "Siguiente": s.next || "—", "Cada": (s.every || "—") + " s", "Hilos": (bg.threads || []).join(", ") }));
    section(box, "Trabajos", (bg.jobs || []).map(function (j) {
      return { trabajo: j.title || j.action || j.id, estado: j.state || (j.done ? "terminado" : "en marcha"),
               "%": j.percent === null || j.percent === undefined ? "—" : j.percent, persona: j.by || "" };
    }));
    box.appendChild(el("p", "sw-dev-note", "Tareas de mantenimiento (Ejecutar = como «Ejecutar ahora», con su barra)"));
    box.appendChild(table((bg.tasks || []).map(function (t) {
      return { tarea: t.label, nombre: t.name, "cada (min)": t.minutes === null ? "—" : t.minutes,
               "": button("Ejecutar", function () { if (SW.jobs) SW.jobs.start({ action: "maintenance", task: t.name }); }) };
    })));
    return box;
  }

  // ------------------------------------------------------------------ cachés del proceso
  var caches = null;
  function cachesTab() {
    var box = el("div");
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Vaciar todas", function () { devPost("/_dev/caches/clear").then(function (d) { caches = d.caches; renderPanel(); console.log("%c🧹 cachés vaciadas", "color:#12b76a;" + BOLD); }); }));
    bar.appendChild(button("Actualizar", function () { caches = null; renderPanel(); }));
    box.appendChild(bar);
    if (!caches) {
      devGet("/_dev/caches").then(function (d) { caches = d.caches; renderPanel(); }).catch(function () { caches = []; });
      box.appendChild(el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    box.appendChild(table(caches.map(function (c) { return { "caché": c.name, "qué guarda": c.what, "tamaño": c.size }; })));
    return box;
  }

  var TABS = {
    page: ["Página", function () {
      var server = info.server || {};
      var box = el("div");
      var w = warningItems(), bad = realErrors().length;
      if (bad || w.length) {
        box.appendChild(el("p", "sw-dev-note", "Por qué la píldora avisa"));
        var rows = w.map(function (x) {
          return { aviso: x.text, "": button("Ver", function () { showTab(x.tab); }), _warn: true };
        });
        if (bad) rows.unshift({ aviso: bad + (bad === 1 ? " error" : " errores") + " de JavaScript, CSP o red", "": button("Ver", function () { showTab("errors"); }), _warn: true });
        box.appendChild(table(rows));
      }
      box.appendChild(kv({ "Vista": info.endpoint, "Dirección": info.method + " " + location.pathname + location.search,
                           "Plantillas": templatesText(server.templates), "Servidor": ms(info.server_ms),
                           "Consultas SQL": server.sql_count || 0, "Persona": info.user ? info.user.username + " (" + info.user.role + ")" : "—",
                           "Idioma · tema": info.locale + " · " + info.theme, "Versión": info.version + " · Python " + info.python + " · Flask " + info.flask }));
      var src = server.view_source;
      if (src) {
        var open = el("p", "sw-dev-note", "Abrir en VS Code: ");
        open.appendChild(vscode(src.file, src.line, src.name));
        var seen = {};
        (server.templates || []).forEach(function (t) {
          if (seen[t.name]) return;
          seen[t.name] = true;
          open.appendChild(document.createTextNode(" · "));
          open.appendChild(templateLink(t.name));
        });
        box.appendChild(open);
      }
      box.appendChild(el("p", "sw-dev-note", "El tiempo del servidor, partido"));
      box.appendChild(kv(breakdown()));
      var t = timings();
      if (t) box.appendChild(kv(t));
      return box;
    }],
    sql: ["SQL", sqlTab],
    server: ["Servidor", serverTab],
    session: ["Sesión", function () { return kv(server().session || {}); }],
    settings: ["Ajustes", settingsTab],
    requests: ["Peticiones", function () { return table(requests); }],
    nav: ["Navegación", function () { return table(navigations); }],
    errors: ["Errores", function () {
      var box = el("div");
      if (errors.length && !realErrors().length) {
        box.appendChild(el("p", "sw-dev-note", "Ningún error de StorageWeb. Los de abajo (en gris) son de una extensión del navegador: no cuentan."));
      }
      box.appendChild(table(errors.map(function (x) {
        return { hora: x.hora, tipo: x.tipo, mensaje: x.mensaje, "dónde": x["dónde"], _dim: x.extension };
      })));
      return box;
    }],
    components: ["Componentes", componentsTab],
    styles: ["Elemento", stylesTab],
    texts: ["Textos", textsTab],
    a11y: ["Accesibilidad", a11yTab],
    view: ["Ver como", viewTab],
    outbox: ["Correo de prueba", outboxTab],
    simulate: ["Simular", simulateTab],
    background: ["Segundo plano", backgroundTab],
    caches: ["Cachés", cachesTab],
    data: ["Datos", function () { return kv(pageData()); }],
    store: ["Almacenamiento", function () { return kv(storeKeys()); }],
    sw: ["SW", function () { return table(helpers()); }],
  };

  // Todo lo de esta página, para pegarlo en un mensaje o una incidencia
  function fullReport() {
    return { "página": location.href, hora: new Date().toISOString(), navegador: navigator.userAgent,
             ventana: window.innerWidth + "×" + window.innerHeight, servidor: info, tiempos: timings(),
             recursos: resources(), peticiones: requests, errores: errors, navegaciones: navigations, datos: pageData(),
             almacenamiento: storeKeys(), avisos: warnings(), "peticiones del servidor": serverRequests,
             "sin traducir": untranslated(), accesibilidad: a11yIssues().map(function (i) { return { problema: i.problema, elemento: i.elemento }; }) };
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
    sql: function () { return (server().sql || []).map(function (q, i) { return { "#": i + 1, ms: q.ms, consulta: q.sql, "parámetros": q.params }; }); },
    server: function () {
      return serverRequests.map(function (r) {
        return { hora: r.at, "petición": r.method + " " + r.path, estado: r.status, ms: r.ms, sql: r.sql_count, repetidas: r.repeated.length,
                 "auditoría": r.audit.map(function (a) { return a.action; }).join(" "), notificaciones: r.notify.length, log: r.logs.length };
      });
    },
    session: function () { var d = server().session || {}; return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    settings: function () { return server().settings || []; },
    components: function () { return (SW.component ? SW.component.list() : []).map(function (c) { return { componente: c }; }); },
    styles: function () { return picked ? matchingRules(picked).map(function (r) { return { fichero: r.file, selector: r.selector, especificidad: r.sp.join(","), propiedades: r.props.map(function (p) { return (p.overridden ? "~" : "") + p.name + ": " + p.value; }).join("; ") }; }) : []; },
    texts: untranslated,
    a11y: function () { return a11yIssues().map(function (i) { return { problema: i.problema, elemento: i.elemento }; }); },
    view: function () { return []; },
    outbox: function () { return outbox.messages.map(function (m) { return { hora: m.at, canal: m.channel, para: (m.to || []).join(", "), asunto: m.subject || "" }; }); },
    simulate: function () { return [devState()]; },
    background: function () { return bg ? bg.tasks : []; },
    caches: function () { return caches || []; },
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
      if (b.dataset.tab === "texts") { var n = info.locale !== "en" ? untranslated().length : 0; b.textContent = "Textos" + (n ? " (" + n + ")" : ""); }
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
      b.addEventListener("click", function () {
        active = key;
        if (key === "server") loadServer();
        if (key === "outbox") loadOutbox();
        if (key === "background") loadBackground();
        if (key === "caches") caches = null;
        renderPanel();
      });
      tabs.appendChild(b);
    });
    head.appendChild(tabs);
    var css = el("button", "sw-dev-close", "Recargar CSS");
    css.type = "button";
    css.title = "Recargar las hojas de estilo sin recargar la página (Ctrl+Mayús+S)";
    css.addEventListener("click", reloadCss);
    head.appendChild(css);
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
  function showTab(key) {
    if (!panel) buildPanel();
    active = key;
    panel.hidden = false;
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
      pillNode.addEventListener("click", function () {
        if (moved) return;
        if (panel && !panel.hidden) { toggle(); return; }
        // Con errores o avisos, el panel se abre donde se ve el porqué
        if (realErrors().length) showTab("errors");
        else if (warningItems().length) showTab("page");
        else toggle();
      });
      document.body.appendChild(pillNode);
      draggable(pillNode);
    }
    var s = server(), warns = warnings(), dev = s.dev || {}, onNow = [];
    if (s.view_as) onNow.push("como " + s.view_as.label);
    if (dev.simulate && dev.simulate.times) onNow.push("simulando");
    if (dev.clock_days) onNow.push("reloj " + (dev.clock_days > 0 ? "+" : "") + dev.clock_days + " d");
    var bad = realErrors().length;
    pillNode.textContent = "DEV · " + info.endpoint + " · " + ms(info.server_ms) + " · " + (s.sql_count || 0) + " SQL" +
      ((s.repeated || []).length ? " (" + s.repeated.length + " rep.)" : "") +
      (onNow.length ? " · " + onNow.join(" · ") : "") +
      (bad ? " · ⚠ " + bad + (bad === 1 ? " error" : " errores")
           : (warns.length ? " · ⚠ " + warns.length + (warns.length === 1 ? " aviso" : " avisos") : ""));
    pillNode.classList.toggle("has-errors", bad > 0);
    pillNode.classList.toggle("has-warn", !bad && (warns.length > 0 || onNow.length > 0));
    var why = (bad ? [bad + (bad === 1 ? " error" : " errores") + " (pestaña Errores)"] : []).concat(warns, onNow);
    pillNode.title = "Herramientas de desarrollo (Ctrl+Mayús+D)" +
      (why.length ? "\n· " + why.join("\n· ") + "\nPulsa para ver el porqué" : "");
  }

  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey && e.shiftKey && (e.key === "D" || e.key === "d")) { e.preventDefault(); toggle(); }
    if (e.ctrlKey && e.shiftKey && (e.key === "S" || e.key === "s")) { e.preventDefault(); reloadCss(); }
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
        "  .sql()           las consultas SQL de la petición (con su tiempo); .repeated() las repetidas\n" +
        "  .server()        las últimas peticiones al servidor, con lo que dejaron (auditoría, notificaciones, log)\n" +
        "  .untranslated()  los textos sin traducir · .a11y() lo básico de accesibilidad\n" +
        "  .pick()          elegir un elemento: de qué plantilla sale y de dónde su estilo\n" +
        "  .css()           recargar el CSS sin recargar la página (Ctrl+Mayús+S)\n" +
        "  .as('role:user') ver como un rol (o 'user:<uid>'); .as('off') para volver\n" +
        "  .clock(7)        adelantar el reloj 7 días (0: la hora real) · .simulate({delay_ms, status, times})\n" +
        "  .outbox()        lo que se habría enviado (correo de prueba)\n" +
        "  .trace(true)     registrar cada fetch y tarea larga (false para parar)\n" +
        "  .copy()          copiar todo (JSON) al portapapeles; .report() lo devuelve\n" +
        "  .panel()         abrir o cerrar el panel (Ctrl+Mayús+D)", BLUE + ";" + BOLD, "font-family:monospace");
    },
    requests: function () { console.table(requests); return requests; },
    errors: function () { console.table(errors); return errors; },
    navigations: function () { console.table(navigations); return navigations; },
    data: function () { var d = pageData(); console.log(d); return d; },
    store: function () { var s = storeKeys(); console.table(s); return s; },
    sql: function () { var q = server().sql || []; console.table(q); return q; },
    repeated: function () { var q = server().repeated || []; console.table(q); return q; },
    server: function () { loadServer(); console.table(serverRequests); return serverRequests; },
    untranslated: function () { var u = untranslated(); console.table(u); return u; },
    a11y: function () { var a = a11yIssues(); console.table(a.map(function (i) { return { problema: i.problema, elemento: i.elemento }; })); return a; },
    pick: function () { picking = true; return "pulsa un elemento de la página"; },
    css: reloadCss,
    as: viewAs,
    clock: function (days) { return devPost("/_dev/clock", { days: days || 0 }); },
    simulate: function (body) { return devPost("/_dev/simulate", body || {}); },
    outbox: function () { return devGet("/_dev/outbox").then(function (d) { console.table(d.messages); return d; }); },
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
