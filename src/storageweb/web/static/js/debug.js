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
    if (info.server_id) console.log("%cservidor %c" + info.server_id, DIM, BOLD);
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
    console.log("Identificador del servidor", info.server_id || "—", "(server.instance_id o al azar; cabecera X-StorageWeb-Server)");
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
      if (/^\/changes\?/.test(url)) return realFetch.apply(this, arguments);   // la página preguntando sola (live.js)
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
        if (r.status >= 500) loadServer();          // un error del servidor: su traza, en Errores (y la píldora en rojo)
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

  function table(rows, newestFirst) {
    if (!rows || !rows.length) return el("p", "sw-dev-empty", "Nada todavía.");
    var cols = Object.keys(rows[0]).filter(function (c) { return c.charAt(0) !== "_"; });
    var t = el("table", "sw-dev-table");
    var head = el("tr");
    cols.forEach(function (c) { head.appendChild(el("th", null, c)); });
    head.appendChild(el("th", "sw-dev-copy-col"));
    t.appendChild(el("thead")).appendChild(head);
    var body = el("tbody");
    function text(v) { return v && v.nodeType ? v.textContent : typeof v === "object" ? JSON.stringify(v) : String(v === undefined ? "" : v); }
    (newestFirst ? rows.slice().reverse() : rows).forEach(function (r) {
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
        if (pillNode) pill();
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
      if (r.error) inner.appendChild(traceNode(r.error));
      if (r.profile) inner.appendChild(el("p", "sw-dev-note", "Perfilada: ábrela con ?_profile=1 para ver el perfil en su pestaña."));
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
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Comprobar el plan de todas", checkAllPlans));
    var scans = fullScans().length;
    bar.appendChild(el("span", "sw-dev-note" + (scans ? " is-warn" : ""), (s.sql_count || 0) + " consultas · " + (s.sql_ms || 0) +
                       " ms (hasta la primera fila; en ámbar, las de 20 ms o más)" +
                       (Object.keys(plans).length ? " · " + (scans ? scans + " recorren una tabla entera" : "todas usan índice") : "")));
    box.appendChild(bar);
    if (planShown && plans[planShown]) box.appendChild(planNode(planShown, plans[planShown]));
    box.appendChild(table((s.sql || []).map(function (q, i) {
      return { "#": i + 1, ms: q.ms, consulta: q.sql, "parámetros": q.params, "de dónde": whereNode(q.where), plan: planCell(q.sql),
               _warn: q.ms >= 20 || (plans[q.sql] && plans[q.sql].full_scans) };
    })));
    return box;
  }

  function settingsTab() {
    var rows = server().settings || [];
    if (!rows.length) return el("p", "sw-dev-empty", "No es una página de ajustes.");
    return table(rows.map(function (r) {
      return { campo: r.label, ruta: r.path, valor: r.value === "••••" ? maskedNode("settings", r.path) : r.value,
               origen: r.origin, bloqueado: r.locked || "", _warn: !!r.locked };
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
            var shorthands = {};
            for (var i = 0; i < rule.style.length; i++) {
              var name = rule.style[i], value = rule.style.getPropertyValue(name);
              // «background: var(--x)»: sus partes salen vacías (la variable se resuelve después); se enseña la corta
              if (!value) {
                var short = name.split("-")[0];
                value = rule.style.getPropertyValue(short);
                if (!value || shorthands[short]) continue;
                shorthands[short] = true;
                name = short;
              }
              props.push({ name: name, value: value, important: rule.style.getPropertyPriority(name) === "important" });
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
    pick.addEventListener("click", function () { startPick(!picking); });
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
    var shownCtx = {};
    chain.forEach(function (name) {
      var base = name.split("#")[0];
      if (shownCtx[base]) return;
      shownCtx[base] = true;
      var ctx = contextNode(base, false);
      if (ctx) box.appendChild(ctx);
    });
    var mbar = el("div", "sw-dev-bar");
    mbar.appendChild(button(measuring ? "Ocultar las medidas" : "Ver las medidas en la página", function () { measuring = !measuring; drawMeasures(); renderPanel(); }, measuring ? "is-on" : null));
    mbar.appendChild(button(gridOn ? "Quitar la rejilla" : "Rejilla de 8 px", function () { gridOn = !gridOn; drawMeasures(); renderPanel(); }, gridOn ? "is-on" : null));
    mbar.appendChild(el("span", "sw-dev-note", "Naranja: margen · verde: relleno · azul: contenido · las líneas, la distancia a sus vecinos"));
    box.appendChild(mbar);
    box.appendChild(kv(measures(picked)));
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
  function startPick(on) {
    picking = on !== false;
    if (!picking) unoutline();
    renderPanel();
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
    drawMeasures();
    groupOf("styles").remembered = "styles";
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
    return out.concat(contrastIssues());
  }
  function a11yTab() {
    var issues = a11yIssues();
    var box = el("div");
    box.appendChild(el("p", "sw-dev-note", issues.length ? issues.length + " avisos (lo básico; no sustituye a una revisión) · pasa el ratón para verlos, pulsa para ir" : "Nada que avisar en lo básico (nombres de botones y enlaces, alt de las imágenes, etiquetas de los campos, ids repetidos, contraste)."));
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Contraste en claro y en oscuro", checkBothThemes));
    bar.appendChild(el("span", "sw-dev-note", "El contraste de cada texto con su fondo (WCAG AA: 4.5:1, o 3:1 en letra grande); con fondo de imagen o degradado no se mide."));
    box.appendChild(bar);
    if (contrastBoth) {
      section(box, "Contraste en los dos temas (" + contrastBoth.length + ")", contrastBoth.map(function (i) {
        return { tema: i.tema, problema: i.problema, elemento: i.elemento, _warn: true };
      }));
    }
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
      { label: "Pseudo-idioma", on: forced === "pseudo", go: function () { lang("pseudo"); } },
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
    if ((info.server_ms || 0) > 500) out.push({ text: "respuesta lenta: " + ms(info.server_ms) + " (avisa a partir de 500 ms)", tab: "page" });
    var texts = untranslated().length;
    if (texts && info.locale !== "en") out.push({ text: texts + " textos sin traducir", tab: "texts" });
    if (SW.component && SW.component.pending && SW.component.pending().length) out.push({ text: SW.component.pending().length + " elementos sin preparar", tab: "components" });
    return out;
  }
  function warnings() { return warningItems().map(function (w) { return w.text; }); }
  // Por qué avisa una pestaña (lo que cuenta su marca): sus avisos de la píldora o, si no tiene, su estado
  function whyNode(key) {
    if (key === "summary") return null;
    var st = status(key);
    if (st.tone !== "warn" && st.tone !== "bad") return null;
    var mine = warningItems().filter(function (w) { return w.tab === key; }).map(function (w) { return w.text; });
    if (!mine.length) mine = [st.value + (st.sub ? " · " + st.sub : "")];
    var box = el("div", "sw-dev-why" + (st.tone === "bad" ? " is-bad" : ""));
    mine.forEach(function (text) { box.appendChild(el("div", null, "⚠ " + text.charAt(0).toUpperCase() + text.slice(1))); });
    return box;
  }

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
  function iconButton(icon, label, onClick, cls) {
    var b = el("button", "sw-dev-btn sw-dev-icon-btn" + (cls ? " " + cls : ""));
    b.type = "button";
    b.title = label;
    b.setAttribute("aria-label", label);
    b.appendChild(SW.icon ? SW.icon(icon) : document.createTextNode(label));
    b.addEventListener("click", onClick);
    return b;
  }
  // Copiar desde un botón de icono: el icono pasa un momento a ✓
  function copyFromIcon(text, b) {
    copyText(text, null);
    var use = b.querySelector("use");
    if (!use) return;
    var was = use.getAttribute("href");
    use.setAttribute("href", "#i-check");
    b.classList.add("is-done");
    setTimeout(function () { use.setAttribute("href", was); b.classList.remove("is-done"); }, 1200);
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
  // Cada hoja se cambia por una nueva (con «?_v=»); la vieja se quita cuando llega la nueva, sin parpadeo. Si se pide
  // otra vez antes de que lleguen (a mano y «en vivo» a la vez), se cambia la última pedida de cada una, no las dos
  function reloadCss() {
    var n = 0;
    Array.prototype.forEach.call(document.querySelectorAll('link[rel="stylesheet"]:not([data-sw-old])'), function (link) {
      var url;
      try { url = new URL(link.href); } catch (e) { return; }
      if (url.origin !== location.origin) return;
      url.searchParams.set("_v", String(Date.now()));
      var fresh = link.cloneNode();
      fresh.removeAttribute("data-sw-old");
      fresh.href = url.toString();
      link.setAttribute("data-sw-old", "");
      var old = link;
      fresh.onload = fresh.onerror = function () {
        // se va la vieja y, si llegó otra antes que esta, también las que esta vino a cambiar
        old.remove();
        var prev = fresh.previousElementSibling;
        while (prev && prev.matches && prev.matches("link[data-sw-old]") && prev.href.split("?")[0] === fresh.href.split("?")[0]) {
          var gone = prev;
          prev = prev.previousElementSibling;
          gone.remove();
        }
      };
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
    box.appendChild(sampleBar());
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
    // Vulnerabilidades (CVE) inventadas en varias bibliotecas (/_dev/advisories): en las comprobaciones siguientes y,
    // al momento, en el último resultado (Seguridad → Vulnerabilidades, el Resumen, el modal al acabar)
    var adv = dev.advisories || {};
    function advSim(body) {
      devPost("/_dev/advisories", body).then(function (d) { info.server.dev.advisories = d.advisories; pill(); renderPanel(); });
    }
    var advRow = el("div", "sw-dev-bar");
    advRow.appendChild(el("span", "sw-dev-note", "Vulnerabilidades (CVE) y versiones nuevas simuladas en varias bibliotecas:"));
    advRow.appendChild(button("En las comprobaciones", function () { advSim({ on: !adv.on }); }, adv.on ? "is-on" : null));
    advRow.appendChild(button("Ya, en el último resultado", function () { advSim({ apply: true }); }, adv.applied ? "is-on" : null));
    advRow.appendChild(button("Quitarlas", function () { advSim({ on: false, apply: false }); }));
    box.appendChild(advRow);
    box.appendChild(el("p", "sw-dev-note", (adv.on ? "Cada comprobación (el botón o la tarea) saldrá con ellas. " : "") +
      (adv.applied ? "El último resultado las lleva (el real se guarda para «Quitarlas»). " : "") +
      "Una crítica, dos altas, una moderada y una baja (con su CVE), y versiones nuevas en otras cuatro; en lo que pide StorageWeb, un extra, una dependencia de otra y una de JavaScript. Recarga Seguridad → Vulnerabilidades para verlas."));
    // PAM simulado (/_dev/pam, providers/pam.simulate): disponible aunque el servidor sea Windows, con cuentas de
    // ejemplo, para ver su pestaña, «Probar una cuenta» y entrar con ellas. Sigue al reiniciar; al apagarlo, PAM se apaga
    var pamRow = el("div", "sw-dev-bar");
    pamRow.appendChild(el("span", "sw-dev-note", "PAM (cuentas del sistema) en este servidor:"));
    pamRow.appendChild(button(dev.pam ? "Simulado: apagar" : "Simular", function () {
      devPost("/_dev/pam", { on: !dev.pam }).then(function (d) {
        if (d.error) { console.warn("[dev] PAM: " + d.error); return; }
        info.server.dev.pam = d.on; pill(); renderPanel();
        // La página se pone al día sola (lo de PAM cambia en Inicio de sesión, la entrada, las alertas): recarga suave
        // si la página la tiene (softnav), y si no, normal
        if (SW.nav && SW.nav.reload && document.querySelector(".app-main[data-soft]")) SW.nav.reload(); else location.reload();
      });
    }, dev.pam ? "is-on" : null));
    box.appendChild(pamRow);
    box.appendChild(el("p", "sw-dev-note", (dev.pam ? "Simulado: PAM cuenta como disponible (también en Windows). " : "") +
      "Cuentas de ejemplo, contraseña «demo»: juan (users, developers), admin (users, wheel, sudo) e invitado (guests). " +
      "La página se recarga sola al cambiarlo. Sigue tras reiniciar el servidor; al apagarlo, si PAM estaba encendido se apaga."));
    return box;
  }

  // ------------------------------------------------------------------ proxies inversos simulados (/_dev/proxy)
  // Cada petición del propio equipo llega como si pasara por estos proxies (devtools._ProxySim): para probar Red y
  // HTTPS → Comprobar, la IP real del usuario y los bloqueos sin montar un nginx. «proxyDraft» es lo que se edita;
  // se manda con «Aplicar»
  var proxyState = null, proxyDraft = null, proxyError = "";
  var PROXY_PRESETS = [
    { label: "nginx en este equipo", proxies: [{ name: "nginx", ip: "127.0.0.1" }] },
    { label: "CDN + nginx", proxies: [{ name: "CDN", ip: "198.51.100.20" }, { name: "nginx", ip: "127.0.0.1" }] },
    { label: "Docker + Traefik", proxies: [{ name: "Traefik", ip: "172.18.0.2" }] },
    { label: "Balanceador + nginx", proxies: [{ name: "balanceador", ip: "10.0.0.5" }, { name: "nginx", ip: "127.0.0.1" }] },
    { label: "Proxy en otra red (no es de confianza)", proxies: [{ name: "proxy externo", ip: "192.0.2.10" }] },
  ];
  function proxyCopy(state) {
    return { on: !!state.on, client: state.client, spoof: state.spoof || "", https: !!state.https, behind: !!state.behind,
             proxies: (state.proxies || []).map(function (p) { return { name: p.name, ip: p.ip }; }) };
  }
  function proxyApply(body) {
    devPost("/_dev/proxy", body).then(function (d) {
      proxyState = d;
      proxyError = d.error || "";
      if (!d.error) proxyDraft = proxyCopy(d);
      if (info.server.dev) info.server.dev.proxy = { on: d.on, count: (d.proxies || []).length, behind: d.behind };
      pill();
      renderPanel();
      // La página, con la simulación nueva (o sin ella), sin pulsar F5: navegación suave si la página la tiene (el
      // panel sigue abierto); si no, una recarga normal. Con un error (una IP que no vale), no: se queda y lo dice
      if (d.error) return;
      if (SW.nav && SW.nav.reload && document.querySelector(".app-main[data-soft]")) SW.nav.reload();
      else location.reload();
    });
  }
  // Lo que llevará cada petición con el borrador (como _proxy_headers en el servidor)
  function proxyPreview(d) {
    var hops = d.proxies.length;
    if (!hops) return {};
    var forwarded = (d.spoof ? [d.spoof] : []).concat([d.client]).concat(d.proxies.slice(0, -1).map(function (p) { return p.ip; }));
    var repeat = function (value) { return new Array(hops).fill(value).join(", "); };
    return { "Conecta (REMOTE_ADDR)": d.proxies[hops - 1].ip, "X-Forwarded-For": forwarded.join(", "),
             "X-Forwarded-Proto": repeat(d.https ? "https" : location.protocol.replace(":", "")), "X-Forwarded-Host": repeat(location.host) };
  }
  function proxyField(value, key, onInput, placeholder) {
    var input = el("input", "sw-dev-input");
    input.value = value || "";
    input.placeholder = placeholder || "";
    input.dataset.focusKey = "proxy:" + key;
    input.addEventListener("input", function () { onInput(input.value.trim()); });
    return input;
  }
  function proxyCheck(label, checked, onChange, title) {
    var box = el("label", "sw-dev-note");
    var input = el("input");
    input.type = "checkbox";
    input.checked = !!checked;
    input.addEventListener("change", function () { onChange(input.checked); renderPanel(); });
    box.appendChild(input);
    box.appendChild(document.createTextNode(" " + label));
    if (title) box.title = title;
    return box;
  }
  function proxyTab() {
    var box = el("div");
    if (!proxyState) {
      devGet("/_dev/proxy").then(function (d) { proxyState = d; proxyDraft = proxyCopy(d); renderPanel(); });
      box.appendChild(el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    var s = proxyState, d = proxyDraft;
    box.appendChild(el("p", "sw-dev-note", "Cada petición de esta pestaña del navegador (no las del panel ni los ficheros) llega como si pasara por estos " +
      "proxies, de fuera hacia dentro: el último es el que conecta con StorageWeb. La aplicación tiene ahora " + s.hops + " proxy(s) " +
      "encadenado(s) y " + (s.trusted || []).length + " red(es) de confianza (Red y HTTPS → Proxy y HTTPS)."));
    var presets = el("div", "sw-dev-bar");
    presets.appendChild(el("span", "sw-dev-note", "Escenario:"));
    PROXY_PRESETS.forEach(function (preset) {
      presets.appendChild(button(preset.label, function () {
        d.proxies = preset.proxies.map(function (p) { return { name: p.name, ip: p.ip }; });
        d.on = true;
        renderPanel();
      }));
    });
    box.appendChild(presets);
    var who = el("div", "sw-dev-bar");
    who.appendChild(el("span", "sw-dev-note", "Usuario (su IP):"));
    who.appendChild(proxyField(d.client, "client", function (v) { d.client = v; }, "203.0.113.50"));
    box.appendChild(who);
    d.proxies.forEach(function (p, i) {
      var row = el("div", "sw-dev-bar");
      row.appendChild(el("span", "sw-dev-note", (i + 1) + (i === d.proxies.length - 1 ? " · conecta:" : " ·")));
      row.appendChild(proxyField(p.name, "name" + i, function (v) { p.name = v; }, "nombre"));
      row.appendChild(proxyField(p.ip, "ip" + i, function (v) { p.ip = v; }, "IP"));
      if (i > 0) row.appendChild(button("↑", function () { d.proxies.splice(i - 1, 0, d.proxies.splice(i, 1)[0]); renderPanel(); }));
      row.appendChild(button("Quitar", function () { d.proxies.splice(i, 1); renderPanel(); }));
      box.appendChild(row);
    });
    var add = el("div", "sw-dev-bar");
    add.appendChild(button("+ Añadir un proxy delante", function () { d.proxies.unshift({ name: "proxy " + (d.proxies.length + 1), ip: "10.0.0." + (d.proxies.length + 5) }); renderPanel(); }));
    add.appendChild(button("+ Añadir uno detrás", function () { d.proxies.push({ name: "proxy " + (d.proxies.length + 1), ip: "127.0.0.1" }); renderPanel(); }));
    box.appendChild(add);
    var options = el("div", "sw-dev-bar");
    options.appendChild(proxyCheck("El navegador manda una X-Forwarded-For falsa", !!d.spoof,
      function (on) { d.spoof = on ? "1.2.3.4" : ""; }, "Lo que haría alguien que intenta hacerse pasar por otra IP: va delante de todo"));
    if (d.spoof) options.appendChild(proxyField(d.spoof, "spoof", function (v) { d.spoof = v; }, "1.2.3.4"));
    options.appendChild(proxyCheck("Llegan como HTTPS", d.https, function (on) { d.https = on; },
      "X-Forwarded-Proto: https. Ojo: las direcciones que genere la aplicación irán a https:// y este servidor de desarrollo es http"));
    if (!s.real_behind) {
      options.appendChild(proxyCheck("Como si server.behind_proxy estuviera activado", d.behind, function (on) { d.behind = on; },
        "Solo en este proceso: se quita al reiniciar. Sin esto, la aplicación ignora las cabeceras (es lo que hace sin proxy)"));
    }
    box.appendChild(options);
    if (!s.real_behind && !d.behind) {
      box.appendChild(el("p", "sw-dev-note sw-dev-warn", "Este servidor arrancó sin server.behind_proxy: sin la casilla de arriba la aplicación " +
        "ignora las cabeceras (como haría de verdad) y Red y HTTPS sigue diciendo «Sin proxy»."));
    }
    var preview = proxyPreview(d);
    if (Object.keys(preview).length) box.appendChild(kv(preview));
    if (d.proxies.length > 1) {
      box.appendChild(el("p", "sw-dev-note", "Un proxy de delante con IP pública (una CDN) no se distingue de un usuario: Comprobar solo reconoce como " +
        "proxies los de las redes de confianza, así que ahí no puede avisar de los saltos (se ponen a mano)."));
    }
    if (proxyError) box.appendChild(el("p", "sw-dev-note sw-dev-warn", proxyError));
    var actions = el("div", "sw-dev-bar");
    actions.appendChild(button(s.on ? "Aplicar los cambios" : "Simular", function () { d.on = true; proxyApply(d); }, "is-on"));
    if (s.on) actions.appendChild(button("Quitar la simulación", function () { var off = proxyCopy(d); off.on = false; proxyApply(off); }));
    actions.appendChild(button("Ver Red y HTTPS → Comprobar", function () { location.href = "/admin/settings/network"; }));
    box.appendChild(actions);
    box.appendChild(el("p", "sw-dev-note", s.on
      ? "Simulando " + s.proxies.length + " proxy(s)" + (s.behind ? ", como si behind_proxy estuviera activado" : "") + ". Recarga la página para verlo; " +
        "con la IP de usuario que pongas pueden saltar los bloqueos por intentos fallidos."
      : "Sin simular: las peticiones llegan tal cual."));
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

  // ------------------------------------------------------------------ el plan de las consultas (¿usa un índice?)
  var plans = {}, planShown = null;
  function explainQuery(sql) {
    return devPost("/_dev/explain", { sql: sql })
      .then(function (d) { plans[sql] = d; return d; })
      .catch(function () { plans[sql] = { error: "sin respuesta" }; });
  }
  function fullScans() {
    return Object.keys(plans).filter(function (k) { return plans[k] && plans[k].full_scans; });
  }
  function explainable(sql) { return /^\s*(SELECT|WITH|UPDATE|DELETE|INSERT|REPLACE)\b/i.test(sql); }
  function planCell(sql) {
    if (!explainable(sql)) return "—";
    var p = plans[sql];
    if (!p) return button("plan", function () { planShown = sql; explainQuery(sql).then(renderPanel); });
    if (p.error) return button("error", function () { planShown = sql; renderPanel(); }, "is-bad");
    return button(p.full_scans ? "⚠ recorre la tabla" : "índice ✓", function () {
      planShown = planShown === sql ? null : sql;
      renderPanel();
    }, p.full_scans ? "is-warn" : "is-ok");
  }
  function planNode(sql, p) {
    var wrap = el("div", "sw-dev-plan");
    wrap.appendChild(el("p", "sw-dev-note", "Plan de la consulta: " + sql));
    if (p.error) { wrap.appendChild(el("pre", "sw-dev-pre is-bad", p.error)); return wrap; }
    var depth = {};
    (p.plan || []).forEach(function (row) {
      depth[row.id] = row.parent && depth[row.parent] !== undefined ? depth[row.parent] + 1 : 0;
      var line = el("div", "sw-dev-plan-row" + (row.full_scan ? " is-warn" : (row.temp ? " is-temp" : "")),
                    new Array(depth[row.id] + 1).join("   ") + row.detail);
      wrap.appendChild(line);
    });
    wrap.appendChild(el("p", "sw-dev-note", "SEARCH … USING INDEX: va directo por un índice · SCAN tabla: la recorre entera (en ámbar) · " +
                        "SCAN … USING INDEX: recorre el índice entero · USE TEMP B-TREE: ordena o agrupa aparte."));
    return wrap;
  }
  function checkAllPlans() {
    var todo = [];
    (server().sql || []).forEach(function (q) { if (explainable(q.sql) && !plans[q.sql] && todo.indexOf(q.sql) < 0) todo.push(q.sql); });
    return todo.reduce(function (chain, sql) { return chain.then(function () { return explainQuery(sql); }); }, Promise.resolve())
      .then(renderPanel);
  }

  // ------------------------------------------------------------------ consola SQL (solo lectura)
  var CONSOLE_KEY = "sw.dev-sql", consoleResult = null, consoleText = null;
  function consoleHistory() {
    try { return JSON.parse(localStorage.getItem(CONSOLE_KEY) || "[]"); } catch (e) { return []; }
  }
  function consoleTab() {
    var box = el("div");
    var area = el("textarea", "sw-dev-sql");
    area.dataset.focusKey = "console";
    area.rows = 4;
    area.spellcheck = false;
    area.setAttribute("aria-label", "Consulta SQL");
    area.value = consoleText !== null ? consoleText : (consoleHistory()[0] || "SELECT name, type FROM sqlite_master ORDER BY type, name");
    area.addEventListener("input", function () { consoleText = area.value; });
    function remember(sql) {
      var hist = consoleHistory().filter(function (h) { return h !== sql; });
      hist.unshift(sql);
      try { localStorage.setItem(CONSOLE_KEY, JSON.stringify(hist.slice(0, 15))); } catch (e) { /* nada */ }
    }
    function run() {
      var sql = area.value.trim();
      if (!sql) return;
      consoleText = area.value;
      remember(sql);
      devPost("/_dev/sql", { sql: sql }).then(function (d) { consoleResult = d; renderPanel(); });
    }
    function plan() {
      var sql = area.value.trim();
      if (!sql) return;
      consoleText = area.value;
      devPost("/_dev/explain", { sql: sql }).then(function (d) { consoleResult = { plan: d, sql: sql }; renderPanel(); });
    }
    area.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); run(); }
    });
    box.appendChild(area);
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Ejecutar (Ctrl+Enter)", run, "is-on"));
    bar.appendChild(button("Ver el plan", plan));
    var hist = consoleHistory();
    if (hist.length) {
      var sel = el("select", "sw-dev-select");
      sel.setAttribute("aria-label", "Consultas anteriores");
      sel.appendChild(el("option", null, "Anteriores…"));
      hist.forEach(function (h) { var o = el("option", null, h.length > 90 ? h.slice(0, 90) + "…" : h); o.value = h; sel.appendChild(o); });
      sel.addEventListener("change", function () { if (sel.selectedIndex > 0) { consoleText = sel.value; renderPanel(); } });
      bar.appendChild(sel);
    }
    bar.appendChild(el("span", "sw-dev-note", "Solo lectura, la base de datos de este servidor: las primeras 200 filas, 3 s como mucho."));
    box.appendChild(bar);
    var r = consoleResult;
    if (!r) return box;
    if (r.error) { box.appendChild(el("pre", "sw-dev-pre is-bad", r.error)); return box; }
    if (r.plan) { box.appendChild(planNode(r.sql, r.plan)); return box; }
    box.appendChild(el("p", "sw-dev-note", r.rows.length + (r.more ? "+ filas (hay más)" : " filas") + " · " + r.ms + " ms"));
    if (!r.rows.length) return box;
    box.appendChild(table(r.rows.map(function (row) {
      var o = {};
      r.columns.forEach(function (c, i) { o[c.charAt(0) === "_" ? " " + c : c] = row[i] === null ? "NULL" : row[i]; });
      return o;
    })));
    return box;
  }

  // ------------------------------------------------------------------ el perfil de una carga (?_profile=1)
  var profileData = null;
  function profileTab() {
    var s = server(), box = el("div");
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button(s.profiling ? "Perfilar otra vez" : "Perfilar esta página", function () {
      var url = new URL(location.href);
      url.searchParams.set("_profile", "1");
      location.href = url.toString();
    }, s.profiling ? null : "is-on"));
    bar.appendChild(el("span", "sw-dev-note", "Vuelve a cargar la página con el perfilador de Python: qué funciones se llevan el tiempo (la vista, las consultas, la plantilla)."));
    box.appendChild(bar);
    if (!s.profiling) { box.appendChild(el("p", "sw-dev-empty", "Esta carga no se perfiló.")); return box; }
    if (!profileData) {
      devGet("/_dev/requests/" + s.request_id).then(function (d) { profileData = d; renderPanel(); })
        .catch(function () { profileData = { profile: [] }; renderPanel(); });
      box.appendChild(el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    function row(p) {
      return { "función": p.file ? vscode(p.file, p.line, p.at + " " + p.fn + "()") : p.at + " " + p.fn + "()", llamadas: p.calls,
               "propio ms": p.own_ms, "total ms": p.total_ms, _warn: p.total_ms >= 50 && p.ours };
    }
    var rows = profileData.profile || [];
    box.appendChild(el("p", "sw-dev-note", "Petición " + profileData.method + " " + profileData.path + " · " + profileData.ms + " ms (con el perfilador, más lenta)"));
    section(box, "De StorageWeb, por tiempo total (con todo lo que llaman)", rows.filter(function (p) { return p.ours; }).map(row));
    section(box, "Lo demás (Flask, Jinja, SQLite…), por tiempo propio", rows.filter(function (p) { return !p.ours; }).map(row));
    return box;
  }

  // ------------------------------------------------------------------ comparar con la carga anterior de la misma página
  var PREV_KEY = "sw.dev-prev:", previous = null;
  (function comparePrevious() {
    var key = PREV_KEY + info.endpoint + " " + location.pathname;
    var now = { sql: server().sql_count || 0, ms: info.server_ms || 0, at: Date.now() };
    try {
      previous = JSON.parse(localStorage.getItem(key) || "null");
      localStorage.setItem(key, JSON.stringify(now));
    } catch (e) { previous = null; }
  })();
  function compared() {
    if (!previous) return null;
    var sql = (server().sql_count || 0) - previous.sql, took = Math.round((info.server_ms || 0) - previous.ms);
    var mins = Math.max(0, Math.round((Date.now() - previous.at) / 60000));
    return { sql: sql, ms: took, ago: mins < 1 ? "hace un momento" : (mins < 120 ? "hace " + mins + " min" : "hace " + Math.round(mins / 60) + " h"),
             text: (sql > 0 ? "+" : "") + sql + " consultas · " + (took > 0 ? "+" : "") + took + " ms" };
  }

  // ------------------------------------------------------------------ errores del servidor (500) con su traza
  function serverErrors() {
    var out = [], here = server();
    if (here.error) out.push({ at: "esta página", method: info.method, path: location.pathname + location.search, error: here.error });
    serverRequests.forEach(function (r) {
      if (r.error && r.id > (here.request_id || 0)) out.push({ at: r.at, method: r.method, path: r.path, error: r.error });
    });
    return out;
  }
  // Los errores que cuentan: los del navegador y los del servidor desde que se cargó esta página (y el suyo)
  function badCount() { return realErrors().length + serverErrors().length; }
  function traceNode(err) {
    var box = el("div", "sw-dev-trace");
    box.appendChild(el("p", "sw-dev-trace-head", err.type + ": " + err.message));
    var frames = err.frames || [], last = -1;
    frames.forEach(function (f, i) { if (f.ours) last = i; });
    frames.forEach(function (f, i) {
      var line = el("div", "sw-dev-frame" + (f.ours ? "" : " is-dim") + (i === last ? " is-here" : ""));
      line.appendChild(f.ours ? vscode(f.file, f.line, f.at + " " + f.fn + "()") : el("span", null, f.at + " " + f.fn + "()"));
      if (f.code) line.appendChild(el("code", null, f.code));
      box.appendChild(line);
    });
    return box;
  }

  // ------------------------------------------------------------------ medir: el elemento elegido, sus márgenes y distancias
  var measuring = false, gridOn = false, measureLayer = null;
  function px(v) { return Math.round(v * 10) / 10 + " px"; }
  function sides(cs, prop, suffix) {
    return ["Top", "Right", "Bottom", "Left"].map(function (s) { return parseFloat(cs[prop + s + (suffix || "")]) || 0; });
  }
  function sidesText(v) {
    return v[0] === v[1] && v[1] === v[2] && v[2] === v[3] ? px(v[0]) : v.map(function (x) { return Math.round(x * 10) / 10; }).join(" ") + " px";
  }
  function neighbour(n, dir) {
    var x = n[dir];
    while (x && !visible(x)) x = x[dir];
    return x;
  }
  function overlaps(a, b) { return a.bottom > b.top && a.top < b.bottom; }
  function gapTo(r, other) {
    var q = other.getBoundingClientRect();
    if (overlaps(q, r)) return { text: px(r.left >= q.right ? r.left - q.right : q.left - r.right) + " en horizontal", horizontal: true, q: q };
    return { text: px(r.top >= q.bottom ? r.top - q.bottom : q.top - r.bottom) + " en vertical", horizontal: false, q: q };
  }
  function measures(n) {
    var cs = getComputedStyle(n), r = n.getBoundingClientRect();
    var m = sides(cs, "margin"), p = sides(cs, "padding"), b = sides(cs, "border", "Width");
    var out = {
      "Caja": px(r.width) + " × " + px(r.height) + "  (contenido " + px(r.width - p[1] - p[3] - b[1] - b[3]) + " × " + px(r.height - p[0] - p[2] - b[0] - b[2]) + ")",
      "Margen": sidesText(m), "Borde": sidesText(b), "Relleno": sidesText(p),
      "Posición": cs.display + " · " + cs.position + (cs.gap && cs.gap !== "normal" ? " · gap " + cs.gap : ""),
    };
    var prev = neighbour(n, "previousElementSibling"), next = neighbour(n, "nextElementSibling");
    if (prev) out["Hasta el anterior (" + describe(prev) + ")"] = gapTo(r, prev).text;
    if (next) out["Hasta el siguiente (" + describe(next) + ")"] = gapTo(r, next).text;
    var parent = n.parentElement;
    if (parent && parent !== document.body) {
      var pcs = getComputedStyle(parent), pr = parent.getBoundingClientRect();
      var pp = sides(pcs, "padding"), pb = sides(pcs, "border", "Width");
      var inner = { top: pr.top + pb[0] + pp[0], right: pr.right - pb[1] - pp[1], bottom: pr.bottom - pb[2] - pp[2], left: pr.left + pb[3] + pp[3] };
      out["Dentro de su padre (" + describe(parent) + ")"] = "arriba " + px(r.top - inner.top) + " · derecha " + px(inner.right - r.right) +
        " · abajo " + px(inner.bottom - r.bottom) + " · izquierda " + px(r.left - inner.left);
    }
    return out;
  }
  function box(cls, left, top, width, height, text) {
    var d = el("div", cls, text || "");
    d.style.left = left + "px";
    d.style.top = top + "px";
    d.style.width = Math.max(0, width) + "px";
    d.style.height = Math.max(0, height) + "px";
    return d;
  }
  function drawMeasures() {
    if (measureLayer) measureLayer.remove();
    measureLayer = null;
    if (!(measuring && picked && picked.isConnected) && !gridOn) return;
    measureLayer = el("div", "sw-dev-measure");
    if (gridOn) measureLayer.appendChild(el("div", "sw-dev-grid"));
    if (measuring && picked && picked.isConnected) {
      var n = picked, cs = getComputedStyle(n), r = n.getBoundingClientRect();
      var m = sides(cs, "margin"), p = sides(cs, "padding"), b = sides(cs, "border", "Width");
      measureLayer.appendChild(box("sw-dev-m-margin", r.left - m[3], r.top - m[0], r.width + m[1] + m[3], r.height + m[0] + m[2]));
      measureLayer.appendChild(box("sw-dev-m-padding", r.left + b[3], r.top + b[0], r.width - b[1] - b[3], r.height - b[0] - b[2]));
      measureLayer.appendChild(box("sw-dev-m-content", r.left + b[3] + p[3], r.top + b[0] + p[0],
                                   r.width - b[1] - b[3] - p[1] - p[3], r.height - b[0] - b[2] - p[0] - p[2]));
      measureLayer.appendChild(box("sw-dev-m-label", r.left, Math.max(0, r.top - 18), 0, 0, Math.round(r.width) + " × " + Math.round(r.height)));
      ["previousElementSibling", "nextElementSibling"].forEach(function (dir) {
        var other = neighbour(n, dir);
        if (!other) return;
        var g = gapTo(r, other), q = g.q;
        if (g.horizontal) {
          var x1 = Math.min(r.right, q.right), x2 = Math.max(r.left, q.left), y = (Math.max(r.top, q.top) + Math.min(r.bottom, q.bottom)) / 2;
          measureLayer.appendChild(box("sw-dev-m-gap is-h", x1, y, x2 - x1, 0, g.text.split(" ")[0]));
        } else {
          var y1 = Math.min(r.bottom, q.bottom), y2 = Math.max(r.top, q.top), x = (Math.max(r.left, q.left) + Math.min(r.right, q.right)) / 2;
          measureLayer.appendChild(box("sw-dev-m-gap is-v", x, y1, 0, y2 - y1, g.text.split(" ")[0]));
        }
      });
    }
    document.body.appendChild(measureLayer);
  }
  var redraw = null;
  function scheduleMeasures() {
    if (redraw || (!measuring && !gridOn)) return;
    redraw = requestAnimationFrame(function () { redraw = null; drawMeasures(); });
  }
  window.addEventListener("scroll", scheduleMeasures, true);
  window.addEventListener("resize", scheduleMeasures);

  // ------------------------------------------------------------------ contraste de los textos (WCAG)
  var colorCanvas = null, colorCache = {};
  function rgba(color) {
    if (colorCache[color]) return colorCache[color];
    var m = /^rgba?\(([^)]+)\)$/.exec(color || ""), out;
    if (m) {
      var p = m[1].split(/[\s,/]+/).filter(Boolean).map(function (x) { return /%$/.test(x) ? parseFloat(x) / 100 : parseFloat(x); });
      out = [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
    } else {
      if (!colorCanvas) { colorCanvas = document.createElement("canvas"); colorCanvas.width = colorCanvas.height = 1; }
      var ctx = colorCanvas.getContext("2d", { willReadFrequently: true });
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "rgba(0, 0, 0, 0)";
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 1, 1);
      var d = ctx.getImageData(0, 0, 1, 1).data;
      out = [d[0], d[1], d[2], d[3] / 255];
    }
    colorCache[color] = out;
    return out;
  }
  function blend(top, under) {
    var a = top[3];
    return [top[0] * a + under[0] * (1 - a), top[1] * a + under[1] * (1 - a), top[2] * a + under[2] * (1 - a)];
  }
  function luminance(c) {
    var v = c.slice(0, 3).map(function (x) { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  }
  function ratio(a, b) {
    var l1 = luminance(a), l2 = luminance(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function backgroundOf(n) {
    var layers = [];
    for (var x = n; x && x.nodeType === 1; x = x.parentElement) {
      var cs = getComputedStyle(x);
      if (cs.backgroundImage && cs.backgroundImage !== "none") return null;     // una imagen o un degradado: no se sabe
      var c = rgba(cs.backgroundColor);
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    var out = [255, 255, 255];
    for (var i = layers.length - 1; i >= 0; i--) out = blend(layers[i], out);
    return out;
  }
  function ownText(n) {
    for (var c = n.firstChild; c; c = c.nextSibling) if (c.nodeType === 3 && c.data.trim()) return c.data.trim();
    return "";
  }
  function contrastNow() {
    var out = [], seen = 0;
    var all = document.body.querySelectorAll("*");
    for (var i = 0; i < all.length && seen < 2500; i++) {
      var n = all[i];
      if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|svg|path|OPTION)$/.test(n.tagName) || n.closest(".sw-dev-panel, .sw-dev-pill, .sw-dev-measure")) continue;
      var text = ownText(n);
      if (!text) continue;
      seen += 1;
      var r = n.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1) continue;
      var cs = getComputedStyle(n);
      if (cs.visibility === "hidden" || n.closest("[hidden], [aria-hidden=true], :disabled, [aria-disabled=true]")) continue;
      var bg = backgroundOf(n);
      if (!bg) continue;
      var fg = rgba(cs.color);
      if (!fg[3]) continue;
      var shown = fg[3] < 1 ? blend(fg, bg) : fg;
      var size = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700;
      var min = size >= 24 || (size >= 18.66 && bold) ? 3 : 4.5;
      var got = ratio(shown, bg);
      if (got < min) {
        out.push({ problema: "Contraste " + got.toFixed(1) + ":1 (mínimo " + min + ")",
                   elemento: describe(n) + " «" + (text.length > 40 ? text.slice(0, 40) + "…" : text) + "»", _el: n,
                   colors: { fg: "rgb(" + shown.map(Math.round).slice(0, 3).join(", ") + ")",
                             bg: "rgb(" + bg.map(Math.round).join(", ") + ")",
                             size: cs.fontSize + (bold ? " negrita" : "") } });
      }
    }
    return out;
  }
  var contrastCache = null;
  function contrastIssues() {
    var theme = document.documentElement.getAttribute("data-theme") || "";
    if (!contrastCache || contrastCache.theme !== theme || Date.now() - contrastCache.at > 3000) {
      contrastCache = { at: Date.now(), theme: theme, list: contrastNow() };
    }
    return contrastCache.list;
  }
  // En claro y en oscuro: cambia el tema un momento (sin transiciones, que darían colores a medias) y lo deja como estaba
  var contrastBoth = null;
  function checkBothThemes() {
    var root = document.documentElement, was = root.getAttribute("data-theme");
    root.classList.add("sw-dev-notransition");
    var found = [];
    ["light", "dark"].forEach(function (theme) {
      root.setAttribute("data-theme", theme);
      colorCache = {};
      void document.body.offsetHeight;
      contrastNow().forEach(function (i) { i.tema = theme === "light" ? "claro" : "oscuro"; found.push(i); });
    });
    if (was === null) root.removeAttribute("data-theme"); else root.setAttribute("data-theme", was);
    void document.body.offsetHeight;
    root.classList.remove("sw-dev-notransition");
    colorCache = {};
    contrastCache = null;
    contrastBoth = found;
    renderPanel();
  }

  // ------------------------------------------------------------------ el CSS en vivo: se recarga solo al guardar
  var LIVE_KEY = "sw.dev-css-live", cssVersion = null;
  function liveCss() { try { return localStorage.getItem(LIVE_KEY) !== "0"; } catch (e) { return true; } }
  function setLiveCss(on) {
    try { localStorage.setItem(LIVE_KEY, on ? "1" : "0"); } catch (e) { /* nada */ }
    cssVersion = null;
    renderPanel();
  }
  function pollCss() {
    if (document.hidden || !liveCss()) return;
    devGet("/_dev/css-version").then(function (d) {
      if (cssVersion !== null && d.version > cssVersion) reloadCss();
      cssVersion = d.version;
    }).catch(function () { /* nada */ });
  }
  setInterval(pollCss, 1000);

  // ------------------------------------------------------------------ una notificación de ejemplo, al correo de prueba
  var notifyEvents = null, sampleEvent = null, sampleResult = null;
  function sampleBar() {
    var bar = el("div", "sw-dev-bar");
    if (!notifyEvents) {
      devGet("/_dev/notify").then(function (d) { notifyEvents = d.events; renderPanel(); }).catch(function () { notifyEvents = []; });
      return bar;
    }
    var sel = el("select", "sw-dev-select");
    sel.setAttribute("aria-label", "Aviso de ejemplo");
    notifyEvents.forEach(function (e) {
      var o = el("option", null, e.label + (e.personal ? " (personal)" : ""));
      o.value = e.key;
      if (e.key === sampleEvent) o.selected = true;
      sel.appendChild(o);
    });
    sel.addEventListener("change", function () { sampleEvent = sel.value; });
    bar.appendChild(el("span", "sw-dev-note", "Un aviso de ejemplo:"));
    bar.appendChild(sel);
    bar.appendChild(button("Escribirlo por todos los canales", function () {
      sampleEvent = sel.value;
      devPost("/_dev/notify", { event: sel.value }).then(function (d) { sampleResult = d; loadOutbox(); });
    }));
    if (sampleResult) {
      var failed = Object.keys(sampleResult.failed || {});
      bar.appendChild(el("span", "sw-dev-note" + (sampleResult.error || failed.length ? " is-warn" : ""),
        sampleResult.error || ("Escrito: " + (sampleResult.done || []).join(", ") +
                               (failed.length ? " · no se pudo: " + failed.map(function (k) { return k + " (" + sampleResult.failed[k] + ")"; }).join(", ") : ""))));
    }
    return bar;
  }

  // ------------------------------------------------------------------ el contexto de las plantillas
  function contextNode(name, open) {
    var vars = (server().contexts || {})[name];
    if (!vars) return null;
    var d = el("details", "sw-dev-ctx");
    if (open) d.open = true;
    d.appendChild(el("summary", null, "Lo que recibe " + name + " (" + Object.keys(vars).length + " variables)"));
    d.appendChild(jsonView(vars, "ctx:" + name));
    return d;
  }

  // ------------------------------------------------------------------ los valores con forma: árbol, tablas y visor
  // Una tabla clave · tipo · valor donde cada objeto o lista se abre en su sitio (los de una o dos claves, ya
  // abiertos), una lista de objetos con las mismas claves se abre como tabla, y al pulsar una fila su valor entero
  // sale a la derecha con «Copiar JSON» y «Copiar ruta». Lo abierto y lo elegido se recuerdan mientras se repinta
  // el panel (``id``: Datos, Sesión, Almacenamiento, el contexto de cada plantilla).
  var jsonStates = {};
  var ISO_DATE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/;
  function jsonKind(v) {
    if (v === null || v === undefined) return "null";
    if (Array.isArray(v)) return "arr";
    if (typeof v === "object") return "obj";
    if (typeof v === "number") return "num";
    if (typeof v === "boolean") return "bool";
    if (ISO_DATE.test(v) && !isNaN(Date.parse(v))) return "date";
    return "str";
  }
  function composite(v) { var k = jsonKind(v); return k === "obj" || k === "arr"; }
  function typeChip(v) {
    var k = jsonKind(v);
    var label = { null: "nulo", arr: "lista [" + (v && v.length) + "]", obj: "objeto {" + (v && Object.keys(v).length) + "}",
                  num: "número", bool: "sí/no", date: "fecha", str: "texto" }[k];
    return el("span", "sw-dev-ty is-" + k, label);
  }
  function agoText(iso) {
    var mins = Math.round((Date.now() - Date.parse(iso)) / 60000), future = mins < 0;
    mins = Math.abs(mins);
    var text = mins < 1 ? "ahora" : mins < 60 ? mins + " min" : mins < 2880 ? Math.round(mins / 60) + " h" : Math.round(mins / 1440) + " d";
    return mins < 1 ? text : (future ? "dentro de " : "hace ") + text;
  }
  // Una hora en segundos (time.time()) en una clave que la nombra: «notify_test_at», «until», «exp»…
  var TIME_KEY = /(^|[_-])(at|until|exp|expires|time|ts|since|started|finished)$/i;
  function scalarNode(v, key) {
    var k = jsonKind(v);
    if (k === "null") return el("span", "sw-dev-v-null", "nulo");
    if (k === "bool") return el("span", "sw-dev-v-bool", v ? "sí" : "no");
    // una hora: en una clave que la nombra o, si tiene decimales (time.time()), en cualquiera
    if (k === "num" && v > 1e9 && v < 4e9 && ((key !== undefined && TIME_KEY.test(String(key))) || v % 1 !== 0)) {
      var when = new Date(v * 1000), stamp = el("span");
      stamp.appendChild(el("span", "sw-dev-v-num", String(v)));
      stamp.appendChild(el("span", "sw-dev-v-hint", when.toLocaleString() + " · " + agoText(when.toISOString())));
      return stamp;
    }
    if (k === "num") return el("span", "sw-dev-v-num", String(v));
    if (/^•+$/.test(v)) return el("span", "sw-dev-v-mask", v);
    if (k === "date") {
      var box = el("span");
      box.appendChild(el("span", "sw-dev-v-date", v));
      box.appendChild(el("span", "sw-dev-v-hint", agoText(v)));
      return box;
    }
    return el("span", "sw-dev-v-str", v);
  }
  function previewText(v) {
    if (Array.isArray(v)) {
      if (!v.length) return "[]";
      if (v.every(function (x) { return !composite(x); })) {
        var text = "[" + v.map(function (x) { return x === null ? "nulo" : String(x); }).join(", ") + "]";
        return text.length > 80 ? text.slice(0, 80) + "…]" : text;
      }
      return "[" + v.length + " × {" + Object.keys(v[0] || {}).slice(0, 6).join(", ") + "}]";
    }
    var keys = Object.keys(v);
    return keys.length ? "{" + keys.slice(0, 8).join(", ") + (keys.length > 8 ? ", …" : "") + "}" : "{}";
  }
  function sameShape(list) {
    if (!Array.isArray(list) || list.length < 2 || !list.every(function (x) { return jsonKind(x) === "obj"; })) return false;
    var keys = Object.keys(list[0]).join("|");
    return list.every(function (x) { return Object.keys(x).join("|") === keys; });
  }
  function childPath(parent, key, isArray) {
    if (isArray) return parent + "[" + key + "]";
    return parent ? parent + "." + key : String(key);
  }
  function valueAt(root, path) {
    var parts = path.match(/[^.[\]]+|\[\d+\]/g) || [];
    // la primera parte es la clave de arriba (puede llevar puntos: se busca tal cual)
    if (Object.prototype.hasOwnProperty.call(root, path)) return root[path];
    var v = root;
    for (var i = 0; i < parts.length && v !== undefined; i++) {
      var p = parts[i];
      v = /^\[\d+\]$/.test(p) ? v[parseInt(p.slice(1), 10)] : v[p];
    }
    return v;
  }
  function objectsTable(list) {
    var cols = Object.keys(list[0]);
    var t = el("table", "sw-dev-nest");
    var tr = el("tr");
    tr.appendChild(el("th", null, "#"));
    cols.forEach(function (c) { tr.appendChild(el("th", null, c)); });
    t.appendChild(tr);
    list.forEach(function (item, i) {
      var row = el("tr");
      row.appendChild(el("td", "sw-dev-idx", String(i)));
      cols.forEach(function (c) {
        var td = el("td");
        td.appendChild(composite(item[c]) ? el("span", "sw-dev-preview", previewText(item[c])) : scalarNode(item[c], c));
        row.appendChild(td);
      });
      t.appendChild(row);
    });
    return t;
  }
  // El valor entero, con sangría y colores (el visor de la derecha)
  function prettyNode(v, indent, key) {
    var frag = document.createDocumentFragment(), pad = new Array(indent + 1).join("  ");
    if (!composite(v)) { frag.appendChild(scalarNode(v, key)); return frag; }
    var arr = Array.isArray(v), keys = arr ? v.map(function (_x, i) { return i; }) : Object.keys(v);
    frag.appendChild(el("span", "sw-dev-v-punct", arr ? "[" : "{"));
    keys.forEach(function (k, i) {
      frag.appendChild(document.createTextNode("\n" + pad + "  "));
      if (!arr) { frag.appendChild(el("span", "sw-dev-v-key", k)); frag.appendChild(el("span", "sw-dev-v-punct", ": ")); }
      frag.appendChild(prettyNode(v[k], indent + 1, arr ? undefined : k));
      if (i < keys.length - 1) frag.appendChild(el("span", "sw-dev-v-punct", ","));
    });
    if (keys.length) frag.appendChild(document.createTextNode("\n" + pad));
    frag.appendChild(el("span", "sw-dev-v-punct", arr ? "]" : "}"));
    return frag;
  }
  function jsonView(root, id) {
    root = root || {};
    var state = jsonStates[id] || (jsonStates[id] = { open: {}, sel: null });
    var box = el("div", "sw-dev-json");
    var keys = Object.keys(root);
    if (!keys.length) { box.appendChild(el("p", "sw-dev-empty", "Nada todavía.")); return box; }
    var anyComposite = false;
    function isOpen(path, v) {
      if (state.open[path] !== undefined) return state.open[path];
      return !Array.isArray(v) && Object.keys(v).length <= 2;      // lo pequeño, ya abierto
    }
    function walkAll(v, path, open) {
      Object.keys(v).forEach(function (k) {
        var p = childPath(path, k, Array.isArray(v));
        if (composite(v[k])) { state.open[p] = open; if (!sameShape(v[k])) walkAll(v[k], p, open); }
      });
    }
    var tbody = el("tbody");
    function rows(obj, depth, prefix) {
      var arr = Array.isArray(obj), list = arr ? obj.map(function (_x, i) { return i; }) : Object.keys(obj);
      list.forEach(function (key) {
        var v = obj[key], path = childPath(prefix, key, arr), many = composite(v);
        if (many) anyComposite = true;
        var opened = many && isOpen(path, v);
        var tr = el("tr", "sw-dev-json-row" + (state.sel === path ? " is-sel" : ""));
        tr.style.setProperty("--depth", depth);
        var k = el("td", "sw-dev-json-k");
        if (many) {
          var tw = el("button", "sw-dev-twisty", opened ? "▾" : "▸");
          tw.type = "button";
          tw.setAttribute("aria-label", (opened ? "Cerrar " : "Abrir ") + path);
          tw.addEventListener("click", function (e) { e.stopPropagation(); state.open[path] = !opened; renderPanel(); });
          k.appendChild(tw);
        } else {
          k.appendChild(el("span", "sw-dev-twisty"));
        }
        k.appendChild(arr ? el("span", "sw-dev-idx", "[" + key + "]") : el("span", null, String(key)));
        tr.appendChild(k);
        var ty = el("td", "sw-dev-json-t");
        ty.appendChild(typeChip(v));
        tr.appendChild(ty);
        var val = el("td", "sw-dev-json-v");
        if (!many && id === "session" && typeof v === "string" && /^•+$/.test(v)) val.appendChild(maskedNode("session", path));
        else if (!many) val.appendChild(scalarNode(v, arr ? undefined : key));
        else if (!opened) val.appendChild(el("span", "sw-dev-preview", previewText(v)));
        else if (sameShape(v)) val.appendChild(objectsTable(v));
        tr.appendChild(val);
        var c = el("td", "sw-dev-copy-col");
        var cp = el("button", "sw-dev-row-copy", "⧉");
        cp.type = "button";
        cp.title = "Copiar el valor";
        cp.addEventListener("click", function (e) { e.stopPropagation(); copyText(many ? JSON.stringify(v, null, 2) : String(v), cp, "✓"); });
        c.appendChild(cp);
        tr.appendChild(c);
        tr.addEventListener("click", function () {
          if (state.sel === null) state.reveal = true;            // se abre el visor: que la fila siga a la vista
          state.sel = state.sel === path ? null : path;
          state.dscroll = 0;
          state.hit = 0;
          renderPanel();
        });
        tbody.appendChild(tr);
        if (opened && !sameShape(v)) rows(v, depth + 1, path);
      });
    }
    rows(root, 0, "");
    if (anyComposite) {
      var bar = el("div", "sw-dev-bar");
      bar.appendChild(button("Abrir todo", function () { walkAll(root, "", true); renderPanel(); }));
      bar.appendChild(button("Cerrar todo", function () { walkAll(root, "", false); renderPanel(); }));
      bar.appendChild(el("span", "sw-dev-note", "Pulsa una fila para verla entera a la derecha"));
      box.appendChild(bar);
    }
    var grid = el("div", "sw-dev-json-grid" + (state.sel !== null ? " has-detail" : ""));
    var t = el("table", "sw-dev-table sw-dev-json-table");
    var head = el("tr");
    ["clave", "tipo", "valor", ""].forEach(function (h) { head.appendChild(el("th", h ? null : "sw-dev-copy-col", h)); });
    t.appendChild(el("thead")).appendChild(head);
    t.appendChild(tbody);
    var left = el("div", "sw-dev-json-list");
    left.appendChild(t);
    grid.appendChild(left);
    if (state.sel !== null) {
      left._scrollTo = state.reveal ? undefined : (state.scroll || 0);
      left._reveal = !!state.reveal;
      state.reveal = false;
      left.addEventListener("scroll", function () { state.scroll = left.scrollTop; });
    }
    if (state.sel !== null) {
      var chosen = valueAt(root, state.sel);
      var detail = el("div", "sw-dev-json-detail");
      var dh = el("div", "sw-dev-bar");
      var name = el("button", "sw-dev-json-path", state.sel);
      name.type = "button";
      name.title = "Copiar la ruta";
      name.addEventListener("click", function () {
        copyText(state.sel, null);
        name.classList.add("is-done");
        setTimeout(function () { name.classList.remove("is-done"); }, 1200);
      });
      dh.appendChild(name);
      dh.appendChild(typeChip(chosen));
      var copyJson = iconButton("copy", "Copiar JSON", function () { copyFromIcon(JSON.stringify(chosen, null, 2), copyJson); });
      dh.appendChild(copyJson);
      var close = iconButton("x", "Cerrar el visor", function () { state.sel = null; renderPanel(); }, "sw-dev-close-view");
      close.title = "Cerrar el visor";
      dh.appendChild(close);
      detail.appendChild(dh);
      var pre = el("pre", "sw-dev-pre sw-dev-json-pre");
      pre.appendChild(prettyNode(chosen, 0, String(state.sel).split(/[.[]/).pop()));
      pre._scrollTo = state.dscroll || 0;
      pre.addEventListener("scroll", function () { state.dscroll = pre.scrollTop; });
      dh.insertBefore(finderOf(state, id, pre, chosen), dh.children[2]);
      detail.appendChild(pre);
      grid.appendChild(detail);
    }
    box.appendChild(grid);
    return box;
  }
  // Buscar en el valor del visor: resalta lo que coincide (sin distinguir mayúsculas), cuenta, y ↑ ↓ / Enter /
  // Mayús+Enter van de una a otra; Esc lo vacía. Lo buscado se queda al repintar el panel
  function markHits(pre, query) {
    var hits = [];
    if (!query) return hits;
    var needle = query.toLowerCase(), nodes = [];
    var walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
    for (var n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
    nodes.forEach(function (node) {
      var text = node.data, low = text.toLowerCase(), at = low.indexOf(needle);
      if (at < 0) return;
      var frag = document.createDocumentFragment(), last = 0;
      while (at >= 0) {
        frag.appendChild(document.createTextNode(text.slice(last, at)));
        var mark = el("mark", "sw-dev-hit", text.slice(at, at + needle.length));
        hits.push(mark);
        frag.appendChild(mark);
        last = at + needle.length;
        at = low.indexOf(needle, last);
      }
      frag.appendChild(document.createTextNode(text.slice(last)));
      node.parentNode.replaceChild(frag, node);
    });
    return hits;
  }
  function finderOf(state, id, pre, chosen) {
    var bar = el("span", "sw-dev-json-find");
    var lupa = iconButton("search", state.findOpen ? "Cerrar la búsqueda" : "Buscar en el valor", function () {
      state.findOpen = !state.findOpen;
      if (!state.findOpen) state.query = "";
      else state.focusFind = true;
      renderPanel();
    }, state.findOpen ? "is-on sw-dev-lupa" : "sw-dev-lupa");
    bar.appendChild(lupa);
    if (!state.findOpen) return bar;
    var input = el("input");
    input.type = "search";
    input.placeholder = "Buscar en el valor…";
    input.setAttribute("aria-label", "Buscar en el valor");
    input.dataset.focusKey = "json-find:" + id;
    input.value = state.query || "";
    var count = el("span", "sw-dev-note");
    var hits = [];
    function current(scroll) {
      hits.forEach(function (h, i) { h.classList.toggle("is-current", i === state.hit); });
      count.textContent = !state.query ? "" : hits.length ? (state.hit + 1) + "/" + hits.length : "sin coincidencias";
      count.classList.toggle("is-warn", !!state.query && !hits.length);
      var h = hits[state.hit];
      if (!scroll || !h) return;
      var r = h.getBoundingClientRect(), c = pre.getBoundingClientRect();
      if (r.top < c.top + 8 || r.bottom > c.bottom - 8) pre.scrollTop += r.top - c.top - pre.clientHeight / 3;
      state.dscroll = pre.scrollTop;
    }
    function search(scroll) {
      pre.textContent = "";
      pre.appendChild(prettyNode(chosen, 0, String(state.sel).split(/[.[]/).pop()));
      hits = markHits(pre, state.query);
      if (state.hit >= hits.length) state.hit = 0;
      current(scroll);
    }
    function step(by) {
      if (!hits.length) return;
      state.hit = (state.hit + by + hits.length) % hits.length;
      current(true);
    }
    input.addEventListener("input", function () { state.query = input.value; state.hit = 0; search(true); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); step(e.shiftKey ? -1 : 1); }
      else if (e.key === "ArrowDown") { e.preventDefault(); step(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); step(-1); }
      else if (e.key === "Escape") {
        e.preventDefault();
        if (input.value) { input.value = ""; state.query = ""; search(false); }
        else { state.findOpen = false; renderPanel(); }               // vacío: Esc la cierra
      }
    });
    bar.appendChild(input);
    var up = button("↑", function () { step(-1); }, "is-mini");
    up.title = "Anterior (Mayús+Enter)";
    var down = button("↓", function () { step(1); }, "is-mini");
    down.title = "Siguiente (Enter)";
    bar.appendChild(up);
    bar.appendChild(down);
    bar.appendChild(count);
    state.hit = state.hit || 0;
    if (state.query) search(false);          // repintado: lo buscado, sin mover el scroll (se recupera solo)
    if (state.focusFind) {                   // recién abierta: el cursor, en el cuadro
      state.focusFind = false;
      Promise.resolve().then(function () { input.focus(); });
    }
    return bar;
  }

  // ------------------------------------------------------------------ ver lo tapado (con el código de la terminal)
  // Un «••••» de la sesión o de un ajuste se muestra al pulsarlo, si este navegador está desbloqueado (el código que
  // escribe serve --dev en la terminal al arrancar, 15 min). El valor se pide al servidor en ese momento: no va en la
  // página, ni en «Copiar todo»
  var revealed = {}, unlockAsk = null, unlockError = "";
  function unmaskedUntil() { return (devState().unmasked_until || 0) * 1000; }
  function revealKey(source, path) { return source + "|" + path; }
  function askReveal(source, path) {
    if (unmaskedUntil() <= Date.now()) { unlockAsk = { source: source, path: path }; unlockError = ""; renderPanel(); return; }
    devPost("/_dev/reveal", { source: source, path: path }).then(function (d) {
      if (d.locked) { info.server.dev.unmasked_until = 0; unlockAsk = { source: source, path: path }; }
      else if (d.error) revealed[revealKey(source, path)] = { error: d.error };
      else revealed[revealKey(source, path)] = { value: d.value };
      renderPanel();
    });
  }
  function maskedNode(source, path) {
    var got = revealed[revealKey(source, path)];
    if (got && !got.error) {
      var box = el("span", "sw-dev-revealed");
      var v = got.value;
      box.appendChild(composite(v) ? el("span", "sw-dev-v-str", JSON.stringify(v)) : scalarNode(v));
      var hide = el("button", "sw-dev-mask-btn", "ocultar");
      hide.type = "button";
      hide.addEventListener("click", function (e) { e.stopPropagation(); delete revealed[revealKey(source, path)]; renderPanel(); });
      box.appendChild(hide);
      return box;
    }
    var b = el("button", "sw-dev-mask-btn is-masked", "•••• mostrar");
    b.type = "button";
    b.title = got && got.error ? got.error : "Mostrar el valor (pide el código de la terminal la primera vez)";
    b.addEventListener("click", function (e) { e.stopPropagation(); askReveal(source, path); });
    return b;
  }
  function unlockBar() {
    var bar = el("div", "sw-dev-bar sw-dev-unlock");
    bar.appendChild(el("span", "sw-dev-note", "Para ver lo tapado, escribe el «Debugger PIN» que salió en la terminal al arrancar serve --dev:"));
    var input = el("input");
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.placeholder = "123-456-789";
    input.setAttribute("aria-label", "Código de la terminal");
    input.dataset.focusKey = "unlock";
    function send() {
      devPost("/_dev/unlock", { code: input.value }).then(function (d) {
        if (d.error) { unlockError = d.error; renderPanel(); return; }
        info.server.dev = info.server.dev || {};
        info.server.dev.unmasked_until = d.until;
        var ask = unlockAsk;
        unlockAsk = null;
        unlockError = "";
        if (ask) askReveal(ask.source, ask.path); else renderPanel();
      });
    }
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); send(); }
      else if (e.key === "Escape") { unlockAsk = null; renderPanel(); }
    });
    bar.appendChild(input);
    bar.appendChild(button("Desbloquear 15 min", send, "is-on"));
    bar.appendChild(button("Cancelar", function () { unlockAsk = null; renderPanel(); }));
    if (unlockError) bar.appendChild(el("span", "sw-dev-note is-bad", unlockError));
    Promise.resolve().then(function () { if (document.activeElement !== input) input.focus(); });
    return bar;
  }
  function unmaskedBar() {
    var left = Math.round((unmaskedUntil() - Date.now()) / 60000);
    var bar = el("div", "sw-dev-bar sw-dev-unlock is-open");
    bar.appendChild(el("span", "sw-dev-note is-warn", "Se puede ver lo tapado en este navegador (" + Math.max(1, left) + " min más). Pulsa un «••••» para verlo."));
    bar.appendChild(button("Bloquear ya", function () {
      devPost("/_dev/lock").then(function () { info.server.dev.unmasked_until = 0; revealed = {}; renderPanel(); });
    }));
    return bar;
  }

  // Lo que guarda la aplicación en localStorage: si es JSON, con su forma
  function storeValues() {
    var raw = storeKeys(), out = {};
    Object.keys(raw).forEach(function (k) {
      var v = raw[k];
      try { out[k] = /^[[{]/.test(v) || /^(true|false|null|-?\d)/.test(v) ? JSON.parse(v) : v; } catch (e) { out[k] = v; }
    });
    return out;
  }

  // ------------------------------------------------------------------ las páginas al día (static/js/live.js)
  // Lo que vigila esta página, cada pregunta y lo que contestó el servidor, lo que sabe el contador del servidor de
  // cada cosa vigilada (/_dev/live) y botones para probarlo: preguntar ya, simular un cambio, mirar el disco ya
  var liveServer = null, liveLoading = false;
  function liveIds() { var st = SW.live && SW.live.state(); return st ? st.ids : []; }
  function liveQuery(ids) { return ids.map(function (i) { return "w=" + encodeURIComponent(i); }).join("&"); }
  function loadLiveServer() {
    var ids = liveIds();
    if (!ids.length || liveLoading) return;
    liveLoading = true;
    devGet("/_dev/live?" + liveQuery(ids)).then(function (d) { liveServer = d; })
      .catch(function () { liveServer = { error: true }; })
      .then(function () { liveLoading = false; renderPanel(); });
  }
  function seqOf(v) { return v ? String(v).split("-").pop() : "—"; }
  function secondsAgo(when) { return Math.max(0, Math.round((Date.now() - when) / 1000)); }
  function liveResult(e) {
    if (!e) return "";
    if (e.result === "error") return "error: " + (e.error || "");
    return e.result + (e.busy ? " (a medias: " + e.busy + ")" : "");
  }
  function liveTab() {
    var box = el("div"), st = SW.live && SW.live.state();
    var log = SW.live ? SW.live.log() : [];
    if (!st) {
      box.appendChild(el("p", "sw-dev-empty", "Esta página no se pone al día sola: solo la carpeta del explorador, " +
                          "Recientes y la papelera, y solo si storage.live_seconds no es 0."));
      section(box, "Lo que pasó en las páginas de antes", log.map(liveRow));
      return box;
    }
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Preguntar ya", function () { SW.live.ask(); }, "is-on"));
    bar.appendChild(button("Simular un cambio aquí", function () {
      devPost("/_dev/live/bump", { ids: st.ids }).then(function (d) { liveServer = d; SW.live.ask(); });
    }));
    if (st.scan) {
      bar.appendChild(button("Mirar el disco ya", function () {
        devPost("/_dev/live/rescan", { ids: st.ids }).then(function (d) { liveServer = d; SW.live.ask(); });
      }));
    }
    bar.appendChild(el("span", "sw-dev-note", "«Simular un cambio»: la próxima pregunta la pone al día (o avisa, si estás a medias)."));
    box.appendChild(bar);
    var last = st.last;
    box.appendChild(kv({
      "Vigila": st.ids.length + " (" + st.ids.join(", ") + ")",
      "Versión de la página": seqOf(st.version) + "  (" + st.version + ")",
      "Pregunta cada": st.every + " s" + (st.hidden ? " · la pestaña no está a la vista: espera a que vuelva" : ""),
      "Mira el disco por fuera": st.scan ? st.scan.root + ":/" + st.scan.p : "no (no es una carpeta)",
      "Última pregunta": last ? "hace " + secondsAgo(last.at) + " s · " + last.ms + " ms · contestó " + seqOf(last.answer) + " · " + liveResult(last) : "todavía no",
      "Próxima": st.asking ? "preguntando…" : (st.nextAt ? "en " + Math.max(0, Math.round((st.nextAt - Date.now()) / 1000)) + " s" : "—"),
      "¿A medias?": st.busy || "no (si cambia algo, se pone al día sola)",
      "Aviso «Actualizar» a la vista": st.notice ? "sí" : "no",
    }));
    if (!liveServer || (liveServer.ids && Object.keys(liveServer.ids).join() !== st.ids.join())) {
      loadLiveServer();
    } else if (liveServer.ids) {
      box.appendChild(el("p", "sw-dev-note", "En el servidor (arranque " + liveServer.boot + " · último cambio de todos #" +
                          liveServer.seq + " · " + liveServer.tracked + " cosas con cambios)"));
      box.appendChild(table(st.ids.map(function (id) {
        var s = liveServer.ids[id] || {};
        return { vigila: id, "último cambio": s.seq ? "#" + s.seq : "ninguno desde que arrancó",
                 "mirado el disco": s.scanned_ago === null || s.scanned_ago === undefined ? "nunca"
                   : (s.scanned_ago < 0 ? "en la próxima pregunta" : "hace " + Math.round(s.scanned_ago) + " s") };
      })));
    }
    section(box, "Cada pregunta (lo último, arriba)", log.slice().reverse().map(liveRow));
    return box;
  }
  function liveRow(e) {
    return { hora: e.at.toLocaleTimeString(), ms: e.ms, "página": seqOf(e.page), "contestó": seqOf(e.answer),
             resultado: liveResult(e), _warn: e.result === "aviso", _dim: e.result === "sin cambios" };
  }
  // Cada pregunta: con la pestaña abierta, se pinta otra vez (y lo del servidor se vuelve a pedir)
  document.addEventListener("sw:live", function () {
    if (panel && !panel.hidden && active === "live") { liveServer = null; renderPanel(); }
    else if (pillNode) pill();
  });

  var TABS = {
    summary: ["Resumen", function () { return summaryTab(); }],
    page: ["Página", function () {
      var server = info.server || {};
      var box = el("div");
      box.appendChild(kv({ "Vista": info.endpoint, "Dirección": info.method + " " + location.pathname + location.search,
                           "Plantillas": templatesText(server.templates), "Servidor": ms(info.server_ms),
                           "Consultas SQL": server.sql_count || 0, "Persona": info.user ? info.user.username + " (" + info.user.role + ")" : "—",
                           "Idioma · tema": info.locale + " · " + info.theme, "Versión": info.version + " · Python " + info.python + " · Flask " + info.flask,
                           "Servidor (id)": info.server_id || "—" }));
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
      var cmp = compared();
      if (cmp) box.appendChild(el("p", "sw-dev-note" + (cmp.sql >= 5 || cmp.ms >= 200 ? " is-warn" : ""),
                                  "Respecto a la carga anterior de esta página (" + cmp.ago + "): " + cmp.text));
      if (server.error) { box.appendChild(el("p", "sw-dev-note is-bad", "Esta página salió de un error del servidor:")); box.appendChild(traceNode(server.error)); }
      box.appendChild(el("p", "sw-dev-note", "El tiempo del servidor, partido"));
      box.appendChild(kv(breakdown()));
      var t = timings();
      if (t) box.appendChild(kv(t));
      Object.keys(server.contexts || {}).forEach(function (name) { box.appendChild(contextNode(name, false)); });
      return box;
    }],
    sql: ["SQL", sqlTab],
    console: ["Consola SQL", consoleTab],
    profile: ["Perfil", profileTab],
    server: ["Servidor", serverTab],
    session: ["Sesión", function () {
      var box = el("div");
      // Probar lo que pasa cuando la sesión se cierra con la página abierta (cuenta desactivada, la cierra un
      // administrador, caduca): la cierra de verdad y hace una petición de la página, que recibe el 401 «signed_out»
      var end = button("Cerrar esta sesión (probar el aviso de «sesión terminada»)", function () {
        end.disabled = true;
        SW.fetch("/_dev/end-session", { method: "POST" }).then(function () { return SW.fetch("/jobs"); })
          .catch(function () { end.disabled = false; });
      });
      box.appendChild(el("p", "sw-dev-note", "Cierra la sesión de esta pestaña de verdad (su fila en la base de datos) y hace una petición: sale el aviso de la aplicación y, al aceptarlo, la entrada (luego vuelve aquí)."));
      box.appendChild(end);
      box.appendChild(jsonView(server().session, "session"));
      return box;
    }],
    settings: ["Ajustes", settingsTab],
    requests: ["Peticiones", function () { return table(requests, true); }],
    nav: ["Navegación", function () { return table(navigations, true); }],
    live: ["Al día", liveTab],
    errors: ["Errores", function () {
      var box = el("div");
      var fromServer = serverErrors();
      if (fromServer.length) {
        box.appendChild(el("p", "sw-dev-note", "Del servidor (errores sin capturar, con su traza; la línea marcada es la última de StorageWeb)"));
        fromServer.slice().reverse().forEach(function (e, i) {
          var d = el("details", "sw-dev-req");
          if (i === 0) d.open = true;
          d.appendChild(el("summary", "is-bad", e.at + "  " + e.method + " " + e.path + "  ·  " + e.error.type));
          d.appendChild(traceNode(e.error));
          box.appendChild(d);
        });
        box.appendChild(el("p", "sw-dev-note", "Del navegador"));
      }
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
    proxy: ["Proxy inverso", proxyTab],
    background: ["Segundo plano", backgroundTab],
    caches: ["Cachés", cachesTab],
    data: ["Datos", function () { return jsonView(pageData(), "data"); }],
    store: ["Almacenamiento", function () { return jsonView(storeValues(), "store"); }],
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
    summary: function () {
      return GROUPS.slice(1).reduce(function (rows, g) {
        return rows.concat(g.tabs.map(function (key) { var st = status(key); return { grupo: g.label, herramienta: TABS[key][0], valor: st.value, detalle: st.sub }; }));
      }, []);
    },
    page: function () { var r = fullReport(); return [{ clave: "servidor", valor: r.servidor }, { clave: "tiempos", valor: r.tiempos }]; },
    console: function () {
      var r = consoleResult;
      if (!r || !r.rows) return [];
      return r.rows.map(function (row) { var o = {}; r.columns.forEach(function (c, i) { o[c] = row[i]; }); return o; });
    },
    profile: function () { return profileData ? profileData.profile || [] : []; },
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
    proxy: function () { return proxyState ? (proxyState.proxies || []).map(function (p, i) { return { orden: i + 1, nombre: p.name, ip: p.ip }; }) : []; },
    background: function () { return bg ? bg.tasks : []; },
    caches: function () { return caches || []; },
    requests: function () { return requests; },
    live: function () { return (SW.live ? SW.live.log() : []).map(liveRow); },
    nav: function () { return navigations; },
    errors: function () { return errors; },
    data: function () { var d = pageData(); return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    store: function () { var d = storeKeys(); return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    sw: helpers,
  };

  // ------------------------------------------------------------------ copiar con contexto, y para una IA
  // «Copiar» pone delante de dónde sale (la página y la pestaña); «Copiar para IA» escribe un informe en Markdown con
  // lo que hace falta para encontrar el fallo en el código: la vista y su fichero, las plantillas, y en cada fila lo
  // que la sitúa (el selector del elemento, la plantilla que lo pinta, las reglas CSS que le dan lo que falla, de
  // dónde sale una consulta, la traza de un error)
  function tabPath(key) {
    var g = groupOf(key);
    return g.key === "summary" ? "Resumen" : g.label + " › " + TABS[key][0];
  }
  function repoPath(file) {
    return String(file || "").replace(/\\/g, "/").replace(/^.*?\/(src\/storageweb\/)/, "$1");
  }
  function contextLine() {
    return "StorageWeb (desarrollo) · " + info.method + " " + location.pathname + location.search + " · " + tabPath(active) +
           " · " + new Date().toLocaleString();
  }
  // El camino CSS de un elemento hasta <body>, con los ids y las dos primeras clases
  function cssPath(n) {
    var parts = [];
    for (var x = n; x && x.nodeType === 1 && x !== document.body && parts.length < 8; x = x.parentElement) {
      var part = x.tagName.toLowerCase();
      if (x.id) { parts.unshift(part + "#" + x.id); break; }
      var classes = Array.prototype.slice.call(x.classList, 0, 2);
      if (classes.length) part += "." + classes.join(".");
      var same = x.parentElement ? Array.prototype.filter.call(x.parentElement.children, function (c) { return c.tagName === x.tagName; }) : [];
      if (same.length > 1 && !classes.length) part += ":nth-of-type(" + (same.indexOf(x) + 1) + ")";
      parts.unshift(part);
    }
    return parts.join(" > ");
  }
  function chainText(chain) {
    var files = server().template_files || {};
    return chain.map(function (name) {
      var file = files[name.split("#")[0]];
      return name + (file ? " (" + repoPath(file) + ")" : "");
    }).join(" › ");
  }
  // Las reglas que le dan al elemento estas propiedades (la que gana, la última), con su fichero
  function rulesFor(n, props) {
    var out = [];
    matchingRules(n).forEach(function (r) {
      var mine = r.props.filter(function (p) { return props.indexOf(p.name) >= 0 && !p.overridden; });
      if (mine.length) {
        out.push("`" + r.file + (r.where ? " " + r.where : "") + "` → `" + r.selector + " { " +
                 mine.map(function (p) { return p.name + ": " + p.value; }).join("; ") + " }`");
      }
    });
    return out;
  }
  function elementLines(n, props) {
    if (!n || !n.isConnected) return ["   - (el elemento ya no está en la página)"];
    var lines = ["   - Selector: `" + cssPath(n) + "`"];
    var chain = templatesOf(n);
    lines.push("   - Plantilla: " + (chain.length ? chainText(chain) : "ninguna marca (lo pintó JavaScript)"));
    var html = n.outerHTML.replace(/\s+/g, " ");
    lines.push("   - HTML: `" + (html.length > 220 ? html.slice(0, 220) + "…" : html) + "`");
    if (props) rulesFor(n, props).forEach(function (r) { lines.push("   - Regla: " + r); });
    return lines;
  }
  function mdCell(v) {
    var text = v && v.nodeType ? v.textContent : typeof v === "object" && v !== null ? JSON.stringify(v) : String(v === undefined ? "" : v);
    return text.replace(/\|/g, "\\|").replace(/\n/g, " ");
  }
  function mdTable(rows) {
    if (!rows || !rows.length) return ["(nada)"];
    var cols = Object.keys(rows[0]).filter(function (c) { return c.charAt(0) !== "_"; });
    return ["| " + cols.join(" | ") + " |", "|" + cols.map(function () { return "---"; }).join("|") + "|"]
      .concat(rows.map(function (r) { return "| " + cols.map(function (c) { return mdCell(r[c]); }).join(" | ") + " |"; }));
  }
  function traceLines(err) {
    return ["   - " + err.type + ": " + err.message].concat((err.frames || []).map(function (f) {
      return "     - " + (f.ours ? "**" : "") + f.at + " " + f.fn + "()" + (f.ours ? "**" : "") + (f.code ? " → `" + f.code + "`" : "");
    }));
  }
  // Lo de cada pestaña que sitúa el fallo; las demás, su tabla
  var AI_DETAILS = {
    a11y: function () {
      var issues = a11yIssues();
      if (!issues.length) return ["Nada que avisar."];
      var lines = [];
      issues.forEach(function (i, k) {
        lines.push((k + 1) + ". **" + i.problema + "** — " + i.elemento);
        if (i.colors) lines.push("   - Colores: texto " + i.colors.fg + " sobre " + i.colors.bg + " (tamaño " + i.colors.size + ")");
        lines = lines.concat(elementLines(i._el, i.colors ? ["color", "background-color", "background", "opacity"] : null));
      });
      return lines;
    },
    sql: function () {
      var s = server(), lines = [s.sql_count + " consultas · " + s.sql_ms + " ms"];
      (s.repeated || []).forEach(function (r) {
        lines.push("- **Repetida " + r.times + " veces**: `" + r.sql + "`");
        (r.origins || [{ times: r.times, where: r.where }]).forEach(function (o) {
          lines.push("  - " + o.times + "× desde " + (o.where || []).map(function (w) { return w.at + " " + w.fn + "()"; }).join(" ← "));
        });
      });
      (s.sql || []).forEach(function (q, i) {
        var plan = plans[q.sql];
        lines.push((i + 1) + ". " + q.ms + " ms · `" + q.sql + "` · parámetros `" + q.params + "`" +
                   (plan && !plan.error ? " · " + (plan.full_scans ? "RECORRE LA TABLA (" + plan.plan.map(function (p) { return p.detail; }).join("; ") + ")" : "usa índice") : ""));
        if (q.where && q.where.length) lines.push("   - desde " + q.where.map(function (w) { return w.at + " " + w.fn + "()"; }).join(" ← "));
      });
      return lines;
    },
    errors: function () {
      var lines = [];
      serverErrors().forEach(function (e) {
        lines.push("- **Servidor** " + e.method + " " + e.path + " (" + e.at + ")");
        lines = lines.concat(traceLines(e.error));
      });
      realErrors().forEach(function (e) {
        lines.push("- **Navegador** " + e.tipo + ": " + e.mensaje + (e["dónde"] ? " — " + e["dónde"] : "") + " (" + e.hora + ")");
      });
      return lines.length ? lines : ["Ningún error."];
    },
    styles: function () {
      if (!picked) return ["Ningún elemento elegido."];
      var lines = ["Elemento: " + describe(picked)].concat(elementLines(picked, null));
      var m = measures(picked);
      Object.keys(m).forEach(function (k) { lines.push("   - " + k + ": " + m[k]); });
      matchingRules(picked).forEach(function (r) {
        lines.push("   - `" + r.file + (r.where ? " " + r.where : "") + "` `" + r.selector + "` (" + r.sp.join(",") + "): " +
                   r.props.map(function (p) { return (p.overridden ? "~~" : "") + p.name + ": " + p.value + (p.overridden ? "~~" : ""); }).join("; "));
      });
      return lines;
    },
    texts: function () {
      var list = untranslated();
      if (!list.length) return ["Todo traducido."];
      return list.map(function (t, i) {
        var where = textTargets(String(t.texto || t).split("%(")[0].trim())[0];
        return (i + 1) + ". `" + (t.texto || t) + "`" + (t["dónde"] ? " (" + t["dónde"] + ")" : "") +
               (where ? "\n" + elementLines(where, null).join("\n") : "");
      });
    },
    components: function () {
      var pending = SW.component && SW.component.pending ? SW.component.pending() : [];
      return pending.length ? pending.map(function (p) { return "- Sin preparar: " + (p.selector || p) + (p.el ? "\n" + elementLines(p.el, null).join("\n") : ""); })
        : mdTable(TAB_ROWS.components());
    },
  };
  function aiReport() {
    var s = server(), src = s.view_source, seen = {};
    var lines = ["## Panel DEV de StorageWeb · " + tabPath(active), "",
                 "- Página: " + info.method + " " + location.pathname + location.search + " · vista `" + info.endpoint + "`" +
                 (src ? " (`" + repoPath(src.file) + ":" + src.line + "`)" : ""),
                 "- Plantillas: " + (s.templates || []).filter(function (t) { if (seen[t.name]) return false; seen[t.name] = true; return true; })
                   .map(function (t) { return t.name; }).join(", "),
                 "- Persona: " + (info.user ? info.user.username + " (" + info.user.role + ")" : "—") + " · idioma " + info.locale +
                 " · tema " + (document.documentElement.getAttribute("data-theme") || info.theme) + " · ventana " + window.innerWidth + "×" + window.innerHeight,
                 "- Servidor: " + ms(info.server_ms) + " · " + (s.sql_count || 0) + " consultas · StorageWeb " + info.version + " · id " + (info.server_id || "—"),
                 "", "### " + TABS[active][0], ""];
    var detail = AI_DETAILS[active];
    return lines.concat(detail ? detail() : mdTable(TAB_ROWS[active]())).join("\n");
  }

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

  // ------------------------------------------------------------------ grupos, resumen y buscador
  // Las pestañas, en cuatro grupos (más el Resumen): una fila con los grupos y sus avisos, debajo las del grupo abierto
  var GROUPS = [
    { key: "summary", label: "Resumen", tabs: ["summary"] },
    { key: "page", label: "Esta página", tabs: ["page", "styles", "components", "texts", "a11y", "data"] },
    { key: "server", label: "Servidor", tabs: ["sql", "console", "profile", "server", "session", "settings", "background", "caches"] },
    { key: "browser", label: "Navegador", tabs: ["requests", "nav", "errors", "live", "store", "sw"] },
    { key: "test", label: "Probar", tabs: ["view", "simulate", "proxy", "outbox"] },
  ];
  function groupOf(tab) {
    for (var i = 0; i < GROUPS.length; i++) if (GROUPS[i].tabs.indexOf(tab) >= 0) return GROUPS[i];
    return GROUPS[0];
  }
  // Palabras con las que el buscador también encuentra cada herramienta
  var WORDS = {
    summary: "resumen avisos estado todo", page: "vista plantilla tiempo versión vscode abrir",
    styles: "elemento css estilo regla plantilla inspector especificidad medir margen relleno distancia rejilla contexto variables", components: "componente preparar sw.component",
    texts: "traducir traducción idioma i18n", a11y: "accesibilidad alt etiqueta aria nombre contraste color wcag", data: "json datos bloque",
    sql: "consulta base de datos repetida lenta sqlite plan índice explain",
    console: "consola sql select base de datos tabla consultar", profile: "perfil profile lento tiempo función cprofile", server: "petición log auditoría notificación curl recientes",
    session: "sesión cookie csrf cerrar terminada caducada probar aviso", settings: "ajuste configuración origen bloqueado", background: "programador tarea trabajo mantenimiento ejecutar",
    caches: "caché vaciar memoria", requests: "fetch petición curl red", nav: "navegación softnav historial",
    errors: "error fallo csp promesa excepción",
    live: "al día tiempo real vivo actualizar solo cambios changes vigilar recargar sondeo", store: "localstorage almacenamiento", sw: "ayudas sw funciones",
    view: "persona rol idioma tema ancho móvil pseudo traducción", simulate: "lento lentitud error fallo reloj fecha días caducar cve vulnerabilidad vulnerabilidades seguridad osv pam sistema linux cuentas inicio sesión",
    proxy: "proxy inverso reverse nginx cdn balanceador traefik x-forwarded-for ip real saltos cabeceras behind_proxy",
    outbox: "correo email notificación telegram teams webhook prueba ejemplo aviso",
  };
  function plain(text) { return String(text).normalize("NFD").replace(/\p{M}/gu, "").toLowerCase(); }

  // Lo que dice cada herramienta de un vistazo: el número de su pestaña y la ficha del Resumen (tone: warn, bad, ok)
  function status(key) {
    var s = server(), dev = s.dev || {}, n;
    switch (key) {
      case "page":
        var cmp = compared();
        return { value: ms(info.server_ms), sub: cmp ? cmp.text + " (antes)" : info.endpoint,
                 tone: (info.server_ms || 0) > 500 || (cmp && (cmp.sql >= 5 || cmp.ms >= 200)) ? "warn" : null };
      case "sql":
        n = (s.repeated || []).length;
        var scans = fullScans().length;
        return { count: s.sql_count || 0, value: (s.sql_count || 0) + " consultas",
                 sub: (n ? n + (n === 1 ? " repetida" : " repetidas") + " · " : "") + (scans ? scans + " sin índice · " : "") + (s.sql_ms || 0) + " ms",
                 tone: n || scans || (s.sql_count || 0) > 40 ? "warn" : null };
      case "console": return { value: consoleResult && consoleResult.rows ? consoleResult.rows.length + " filas" : "—", sub: "solo lectura" };
      case "profile": return { value: s.profiling ? "Perfilada" : "—", sub: s.profiling ? "esta carga" : "?_profile=1" };
      case "server": return { value: serverRequests.length ? serverRequests.length + " peticiones" : "—", sub: "las últimas al servidor" };
      case "session": n = Object.keys(s.session || {}).length; return { value: n + " claves", sub: "secretos tapados" };
      case "settings": n = (s.settings || []).length; return { value: n ? n + " campos" : "—", sub: n ? "de esta página de ajustes" : "no es una página de ajustes" };
      case "background": return { value: bg ? ((bg.scheduler || {}).running ? "En marcha" : "Parado") : "—", sub: bg ? (bg.jobs || []).length + " trabajos" : "programador, trabajos, tareas" };
      case "caches": return { value: caches ? caches.length + " cachés" : "—", sub: "vaciar sin reiniciar" };
      case "requests": return { count: requests.length, value: requests.length + " fetch", sub: "desde que se abrió la página" };
      case "live":
        var ls = SW.live && SW.live.state(), lastLive = ls && ls.last;
        if (!ls) return { value: "—", sub: "esta página no se pone al día sola" };
        return { value: "cada " + ls.every + " s",
                 sub: lastLive ? "hace " + secondsAgo(lastLive.at) + " s · " + liveResult(lastLive) : "todavía no ha preguntado",
                 tone: lastLive && lastLive.result === "error" ? "bad" : (ls.notice ? "warn" : null) };
      case "nav": return { value: navigations.length + " navegaciones", sub: "sin recargar" };
      case "errors":
        n = badCount();
        return { count: n || null, value: String(n), sub: s.error ? "error del servidor: " + s.error.type : (n ? "de JavaScript, CSP o red" : (errors.length ? errors.length + " de extensiones, no cuentan" : "ninguno")),
                 tone: n ? "bad" : "ok" };
      case "texts":
        n = info.locale !== "en" ? untranslated().length : 0;
        return { count: n || null, value: n ? n + " sin traducir" : "Traducido", sub: "idioma " + info.locale, tone: n ? "warn" : "ok" };
      case "components":
        n = SW.component && SW.component.pending ? SW.component.pending().length : 0;
        return { count: n || null, value: (SW.component ? SW.component.list().length : 0) + " componentes", sub: n ? n + " sin preparar" : "todo preparado",
                 tone: n ? "warn" : "ok" };
      case "a11y":
        n = a11yIssues().length;
        return { count: n || null, value: n ? n + " avisos" : "Bien", sub: "lo básico", tone: n ? "warn" : "ok" };
      case "styles": return { value: picked ? describe(picked) : "Elegir…", sub: "plantilla y estilos de un elemento" };
      case "data": return { value: Object.keys(pageData()).length + " bloques", sub: "JSON de la página" };
      case "store": return { value: Object.keys(storeKeys()).length + " claves", sub: "localStorage" };
      case "sw": return { value: helpers().length + " ayudas", sub: "SW.*" };
      case "view":
        return { count: s.view_as ? "•" : null, value: s.view_as ? s.view_as.label : (info.user ? info.user.username : "—"),
                 sub: s.view_as ? "en vez de " + s.view_as.real : (info.locale + " · " + info.theme), tone: s.view_as ? "warn" : null };
      case "simulate":
        var advOn = dev.advisories && (dev.advisories.on || dev.advisories.applied);
        var on = (dev.simulate && dev.simulate.times) || dev.clock_days || advOn || dev.pam;
        return { count: on ? "•" : null, value: on ? "Activo" : "Nada",
                 sub: (dev.simulate && dev.simulate.times ? dev.simulate.times + " peticiones · " : "") + (dev.clock_days ? "reloj +" + dev.clock_days + " d" : "hora real") +
                      (advOn ? " · CVE simuladas" : "") + (dev.pam ? " · PAM simulado" : ""),
                 tone: on ? "warn" : null };
      case "proxy":
        var px = dev.proxy || {};
        return { count: px.on ? px.count : null, value: px.on ? px.count + " proxy(s)" : "Sin simular",
                 sub: px.on ? (px.behind ? "como si behind_proxy" : "cabeceras X-Forwarded-*") : "las peticiones llegan tal cual", tone: px.on ? "warn" : null };
      case "outbox": return { count: dev.outbox || null, value: (dev.outbox || 0) + " mensajes", sub: dev.capture === false ? "se envían de verdad" : "sin enviar" };
      default: return { value: "", sub: "" };
    }
  }
  function worst(tones) { return tones.indexOf("bad") >= 0 ? "bad" : (tones.indexOf("warn") >= 0 ? "warn" : null); }
  function badge(text, tone) {
    var b = el("span", "sw-dev-badge" + (tone ? " is-" + tone : ""), String(text));
    return b;
  }

  function summaryTab() {
    var box = el("div", "sw-dev-summary");
    GROUPS.slice(1).forEach(function (g) {
      var row = el("div", "sw-dev-sumrow");
      row.appendChild(el("p", "sw-dev-note", g.label));
      var grid = el("div", "sw-dev-tiles");
      g.tabs.forEach(function (key) {
        var st = status(key);
        var tile = el("button", "sw-dev-tile" + (st.tone ? " is-" + st.tone : ""));
        tile.type = "button";
        tile.dataset.tab = key;
        tile.appendChild(el("span", "sw-dev-tile-k", TABS[key][0]));
        tile.appendChild(el("span", "sw-dev-tile-v", st.value || "—"));
        tile.appendChild(el("span", "sw-dev-tile-s", st.sub || ""));
        tile.addEventListener("click", function () {
          open(key);
          if (key === "styles" && !picked) startPick(true);
        });
        grid.appendChild(tile);
      });
      row.appendChild(grid);
      box.appendChild(row);
    });
    return box;
  }

  // Abrir una herramienta: lo que tiene que pedir al servidor, lo pide al abrirla
  var TAB_KEY = "sw.dev-tab";
  function open(key) {
    if (!TABS[key]) key = "summary";
    active = key;
    groupOf(key).remembered = key;
    try { sessionStorage.setItem(TAB_KEY, key); } catch (e) { /* nada */ }
    if (key === "server") loadServer();
    if (key === "outbox") loadOutbox();
    if (key === "background") loadBackground();
    if (key === "caches") caches = null;
    if (key === "errors") loadServer();
    if (!panel) buildPanel();
    panel.hidden = false;
    renderPanel();
  }
  try { active = sessionStorage.getItem(TAB_KEY) || "summary"; } catch (e) { active = "summary"; }
  if (!TABS[active]) active = "summary";

  // El buscador (Ctrl+Mayús+F). Busca en los nombres, los grupos y las palabras de cada herramienta
  function finder() {
    var wrap = el("div", "sw-dev-find");
    var input = el("input");
    input.type = "search";
    input.placeholder = "Ir a…  (Ctrl+Mayús+F)";
    input.setAttribute("aria-label", "Ir a una herramienta");
    var list = el("div", "sw-dev-find-list");
    list.hidden = true;
    wrap.appendChild(input);
    wrap.appendChild(list);
    var found = [], at = 0;
    function paint() {
      var q = plain(input.value.trim());
      list.textContent = "";
      found = [];
      if (!q) { list.hidden = true; return; }
      GROUPS.forEach(function (g) {
        var hits = g.tabs.filter(function (key) {
          return plain(TABS[key][0] + " " + g.label + " " + (WORDS[key] || "")).indexOf(q) >= 0;
        });
        if (!hits.length) return;
        list.appendChild(el("div", "sw-dev-find-group", g.label));
        hits.forEach(function (key) {
          var st = status(key);
          var item = el("button", "sw-dev-find-item");
          item.type = "button";
          item.appendChild(el("span", null, TABS[key][0]));
          item.appendChild(el("span", "sw-dev-find-sub", st.value || ""));
          item.addEventListener("mousedown", function (e) { e.preventDefault(); go(key); });
          found.push({ key: key, node: item });
          list.appendChild(item);
        });
      });
      if (!found.length) list.appendChild(el("div", "sw-dev-find-group", "Nada con «" + input.value.trim() + "»"));
      at = 0;
      mark();
      list.hidden = false;
    }
    function mark() { found.forEach(function (f, i) { f.node.classList.toggle("is-on", i === at); }); }
    function go(key) { input.value = ""; list.hidden = true; input.blur(); open(key); }
    input.addEventListener("input", paint);
    input.addEventListener("focus", paint);
    input.addEventListener("blur", function () { list.hidden = true; });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!found.length) return;
        at = (at + (e.key === "ArrowDown" ? 1 : found.length - 1)) % found.length;
        mark();
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (found[at]) go(found[at].key);
      } else if (e.key === "Escape") {
        input.value = "";
        list.hidden = true;
        input.blur();
      }
    });
    return wrap;
  }

  function renderPanel() {
    if (!panel || panel.hidden) return;
    var pickHead = panel.querySelector(".sw-dev-pick");
    pickHead.classList.toggle("is-on", picking);
    pickHead.textContent = picking ? "Pulsa un elemento… (Esc)" : "⌖ Elegir elemento";
    var body = panel.querySelector(".sw-dev-body");
    var typing = document.activeElement, focusKey = null, caret = null;
    if (typing && body.contains(typing) && typing.dataset.focusKey) {
      focusKey = typing.dataset.focusKey;
      try { caret = [typing.selectionStart, typing.selectionEnd]; } catch (e) { caret = null; }
    }
    body.textContent = "";
    var why = whyNode(active);
    if (why) body.appendChild(why);
    if (unlockAsk) body.appendChild(unlockBar());
    else if ((active === "session" || active === "settings") && unmaskedUntil() > Date.now()) body.appendChild(unmaskedBar());
    body.appendChild(TABS[active][1]());
    var again = focusKey && body.querySelector('[data-focus-key="' + focusKey + '"]');
    if (again) {
      again.focus();
      if (caret && caret[0] !== null) { try { again.setSelectionRange(caret[0], caret[1]); } catch (e) { /* nada */ } }
    }
    bodyHeight();
    var current = groupOf(active);
    Array.prototype.forEach.call(panel.querySelectorAll(".sw-dev-group"), function (b) {
      var g = GROUPS.filter(function (x) { return x.key === b.dataset.group; })[0];
      b.classList.toggle("is-on", g === current);
      b.textContent = g.label;
      if (g.key === "summary") return;
      var tones = g.tabs.map(function (key) { return status(key).tone; }).filter(function (t) { return t === "warn" || t === "bad"; });
      if (tones.length) b.appendChild(badge(tones.length, worst(tones)));
    });
    var sub = panel.querySelector(".sw-dev-sub");
    sub.textContent = "";
    sub.hidden = current.key === "summary";
    if (!sub.hidden) {
      current.tabs.forEach(function (key) {
        var st = status(key);
        var b = el("button", "sw-dev-tab" + (key === active ? " is-on" : ""), TABS[key][0]);
        b.type = "button";
        b.dataset.tab = key;
        if (st.count) b.appendChild(badge(st.count, st.tone === "ok" ? null : st.tone));
        else if (st.tone === "warn" || st.tone === "bad") b.appendChild(badge("!", st.tone));
        b.addEventListener("click", function () { open(key); });
        sub.appendChild(b);
      });
    }
  }

  // La altura del panel: la de serie o la que se eligió arrastrando su borde de arriba (se recuerda en este navegador)
  var HEIGHT_KEY = "sw.dev-height";
  function setHeight(px) {
    if (!panel) return;
    if (px) panel.style.height = Math.round(Math.max(160, Math.min(window.innerHeight - 70, px))) + "px";
    else panel.style.height = "";
    bodyHeight();
  }
  // Lo que se ve del cuerpo del panel (--sw-dev-body-h): el visor de la derecha mide eso y se desplaza por dentro
  function bodyHeight() {
    var body = panel && panel.querySelector(".sw-dev-body");
    if (!body) return;
    body.style.setProperty("--sw-dev-body-h", body.clientHeight + "px");
    var b = body.getBoundingClientRect();
    Array.prototype.forEach.call(body.querySelectorAll(".sw-dev-json-grid.has-detail"), function (grid) {
      var top = grid.getBoundingClientRect().top - b.top + body.scrollTop;
      grid.style.height = Math.max(200, body.clientHeight - top - 8) + "px";
    });
    Array.prototype.forEach.call(body.querySelectorAll(".sw-dev-json-list, .sw-dev-json-pre"), function (n) {
      if (n._scrollTo !== undefined) { n.scrollTop = n._scrollTo; delete n._scrollTo; }
      if (n._reveal) {
        delete n._reveal;
        var row = n.querySelector("tr.is-sel"), head = n.querySelector("thead");
        if (row) {
          var r = row.getBoundingClientRect(), c = n.getBoundingClientRect(), top = c.top + (head ? head.offsetHeight : 0);
          if (r.top < top) n.scrollTop -= top - r.top;
          else if (r.bottom > c.bottom) n.scrollTop += r.bottom - c.bottom + 24;
        }
      }
    });
  }
  window.addEventListener("resize", bodyHeight);
  function resizer() {
    var handle = el("div", "sw-dev-resize");
    handle.title = "Arrastra para cambiar la altura (doble clic: la de serie)";
    var start = null;
    handle.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      start = { y: e.clientY, h: panel.getBoundingClientRect().height };
      handle.setPointerCapture(e.pointerId);
      handle.classList.add("is-dragging");
    });
    handle.addEventListener("pointermove", function (e) {
      if (start) setHeight(start.h + (start.y - e.clientY));       // hacia arriba, más alto
    });
    handle.addEventListener("pointerup", function () {
      if (!start) return;
      start = null;
      handle.classList.remove("is-dragging");
      try { localStorage.setItem(HEIGHT_KEY, String(Math.round(panel.getBoundingClientRect().height))); } catch (e) { /* nada */ }
    });
    handle.addEventListener("dblclick", function () {
      setHeight(null);
      try { localStorage.removeItem(HEIGHT_KEY); } catch (e) { /* nada */ }
    });
    return handle;
  }

  function buildPanel() {
    panel = el("section", "sw-dev-panel");
    panel.hidden = true;
    panel.setAttribute("aria-label", "Herramientas de desarrollo");
    var head = el("div", "sw-dev-head");
    head.appendChild(el("strong", null, "StorageWeb · desarrollo"));
    var groups = el("div", "sw-dev-groups");
    groups.setAttribute("role", "tablist");
    GROUPS.forEach(function (g) {
      var b = el("button", "sw-dev-group", g.label);
      b.type = "button";
      b.dataset.group = g.key;
      b.addEventListener("click", function () {
        // El grupo se abre en la que tenías abierta de él (o en la primera)
        open(groupOf(active) === g ? active : (g.remembered || g.tabs[0]));
      });
      groups.appendChild(b);
    });
    head.appendChild(groups);
    head.appendChild(finder());
    var spacer = el("span", "sw-dev-spacer");
    head.appendChild(spacer);
    var pickHead = el("button", "sw-dev-close sw-dev-pick", "⌖ Elegir elemento");
    pickHead.type = "button";
    pickHead.title = "Elegir un elemento de la página: de qué plantilla sale y de dónde su estilo (Esc para dejarlo)";
    pickHead.addEventListener("click", function () { startPick(!picking); });
    head.appendChild(pickHead);
    var css = el("button", "sw-dev-close", "Recargar CSS");
    css.type = "button";
    css.title = "Recargar las hojas de estilo sin recargar la página (Ctrl+Mayús+S)";
    css.addEventListener("click", reloadCss);
    head.appendChild(css);
    var live = el("label", "sw-dev-live");
    var liveBox = el("input");
    liveBox.type = "checkbox";
    liveBox.checked = liveCss();
    liveBox.addEventListener("change", function () { setLiveCss(liveBox.checked); });
    live.appendChild(liveBox);
    live.appendChild(document.createTextNode(" en vivo"));
    live.title = "Recargar el CSS solo al guardar un fichero de static/css";
    head.appendChild(live);
    var copyTab = el("button", "sw-dev-close", "Copiar");
    copyTab.type = "button";
    copyTab.title = "Copiar esta pestaña (texto con tabuladores, con la página y la pestaña delante)";
    copyTab.addEventListener("click", function () { copyText(contextLine() + "\n\n" + asText(TAB_ROWS[active]()), copyTab); });
    head.appendChild(copyTab);
    var copyAi = el("button", "sw-dev-close", "Copiar para IA");
    copyAi.type = "button";
    copyAi.title = "Copiar esta pestaña en Markdown con lo que hace falta para encontrar el fallo en el código " +
                   "(vista, plantillas, selectores, reglas CSS, de dónde sale cada consulta, trazas)";
    copyAi.addEventListener("click", function () { copyText(aiReport(), copyAi); });
    head.appendChild(copyAi);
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
    panel.appendChild(resizer());
    panel.appendChild(head);
    panel.appendChild(el("div", "sw-dev-sub"));
    panel.appendChild(el("div", "sw-dev-body"));
    document.body.appendChild(panel);
    try { setHeight(parseInt(localStorage.getItem(HEIGHT_KEY), 10) || null); } catch (e) { /* la de serie */ }
  }

  function toggle() {
    if (!panel) buildPanel();
    panel.hidden = !panel.hidden;
    renderPanel();
  }
  function showTab(key) { open(key); }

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
        if (badCount()) open("errors");
        else if (warningItems().length) open("summary");
        else toggle();
      });
      document.body.appendChild(pillNode);
      draggable(pillNode);
    }
    var s = server(), warns = warnings(), dev = s.dev || {}, onNow = [];
    if (s.view_as) onNow.push("como " + s.view_as.label);
    if (dev.simulate && dev.simulate.times) onNow.push("simulando");
    if (dev.proxy && dev.proxy.on) onNow.push("proxy ×" + dev.proxy.count);
    if (dev.clock_days) onNow.push("reloj " + (dev.clock_days > 0 ? "+" : "") + dev.clock_days + " d");
    var bad = badCount();
    if (s.view_as_lang === "pseudo") onNow.push("pseudo-idioma");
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
    // El buscador del panel (abriéndolo si hace falta). No «/» ni Ctrl+K: son del buscador de la aplicación
    if (e.ctrlKey && e.shiftKey && (e.key === "F" || e.key === "f")) {
      e.preventDefault();
      if (!panel || panel.hidden) toggle();
      panel.querySelector(".sw-dev-find input").focus();
    }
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
        "  .tab('sql')      abrir una herramienta del panel (.tabs(): todas); Ctrl+Mayús+F, el buscador\n" +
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
    pick: function () { startPick(true); return "pulsa un elemento de la página"; },
    css: reloadCss,
    liveCss: function (on) { setLiveCss(on !== false); return liveCss(); },
    unlock: function (code) { return devPost("/_dev/unlock", { code: code }); },
    ai: function () { var r = aiReport(); console.log(r); return r; },
    explain: function (sql) { return devPost("/_dev/explain", { sql: sql }).then(function (d) { console.table(d.plan); return d; }); },
    query: function (sql) { return devPost("/_dev/sql", { sql: sql }).then(function (d) { if (d.rows) console.table(d.rows); return d; }); },
    contrast: function () { var c = contrastNow(); console.table(c.map(function (i) { return { problema: i.problema, elemento: i.elemento }; })); return c; },
    tab: function (key) { open(key); return active; },
    tabs: function () { return GROUPS.reduce(function (all, g) { return all.concat(g.tabs); }, []); },
    as: viewAs,
    clock: function (days) { return devPost("/_dev/clock", { days: days || 0 }); },
    simulate: function (body) { return devPost("/_dev/simulate", body || {}); },
    advisories: function (body) { return devPost("/_dev/advisories", body || {}); },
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
