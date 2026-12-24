// Panel de desarrollo: las pestañas (TABS) y sus filas para copiar, los grupos, el resumen, el buscador, abrir una
// pestaña y dibujar el panel.
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  var TABS = {
    summary: ["Resumen", function () { return summaryTab(); }],
    page: ["Página", function () {
      var server = D.info.server || {};
      var box = D.el("div");
      box.appendChild(D.kv({ "Vista": D.info.endpoint, "Dirección": D.info.method + " " + location.pathname + location.search,
                           "Plantillas": D.templatesText(server.templates), "Servidor": D.ms(D.info.server_ms),
                           "Consultas SQL": server.sql_count || 0, "Persona": D.info.user ? D.info.user.username + " (" + D.info.user.role + ")" : "—",
                           "Idioma · tema": D.info.locale + " · " + D.info.theme, "Versión": D.info.version + " · Python " + D.info.python + " · Flask " + D.info.flask,
                           "Servidor (id)": D.info.server_id || "—" }));
      var src = server.view_source;
      if (src) {
        var open = D.el("p", "sw-dev-note", "Abrir en VS Code: ");
        open.appendChild(D.vscode(src.file, src.line, src.name));
        var seen = {};
        (server.templates || []).forEach(function (t) {
          if (seen[t.name]) return;
          seen[t.name] = true;
          open.appendChild(document.createTextNode(" · "));
          open.appendChild(D.templateLink(t.name));
        });
        box.appendChild(open);
      }
      var cmp = D.compared();
      if (cmp) box.appendChild(D.el("p", "sw-dev-note" + (cmp.sql >= 5 || cmp.ms >= 200 ? " is-warn" : ""),
                                  "Respecto a la carga anterior de esta página (" + cmp.ago + "): " + cmp.text));
      if (server.error) { box.appendChild(D.el("p", "sw-dev-note is-bad", "Esta página salió de un error del servidor:")); box.appendChild(D.traceNode(server.error)); }
      box.appendChild(D.el("p", "sw-dev-note", "El tiempo del servidor, partido"));
      box.appendChild(D.kv(D.breakdown()));
      var t = D.timings();
      if (t) box.appendChild(D.kv(t));
      Object.keys(server.contexts || {}).forEach(function (name) { box.appendChild(D.contextNode(name, false)); });
      return box;
    }],
    sql: ["SQL", D.sqlTab],
    console: ["Consola SQL", D.consoleTab],
    profile: ["Perfil", D.profileTab],
    server: ["Servidor", D.serverTab],
    session: ["Sesión", function () {
      var box = D.el("div");
      // Probar lo que pasa cuando la sesión se cierra con la página abierta (cuenta desactivada, la cierra un
      // administrador, caduca): la cierra de verdad y hace una petición de la página, que recibe el 401 «signed_out»
      var end = D.button("Cerrar esta sesión (probar el aviso de «sesión terminada»)", function () {
        end.disabled = true;
        SW.fetch("/_dev/end-session", { method: "POST" }).then(function () { return SW.fetch("/jobs"); })
          .catch(function () { end.disabled = false; });
      });
      box.appendChild(D.el("p", "sw-dev-note", "Cierra la sesión de esta pestaña de verdad (su fila en la base de datos) y hace una petición: sale el aviso de la aplicación y, al aceptarlo, la entrada (luego vuelve aquí)."));
      box.appendChild(end);
      box.appendChild(D.jsonView(D.server().session, "session"));
      return box;
    }],
    settings: ["Ajustes", D.settingsTab],
    requests: ["Peticiones", function () { return D.table(D.requests, true); }],
    nav: ["Navegación", function () { return D.table(D.navigations, true); }],
    live: ["Al día", D.liveTab],
    errors: ["Errores", function () {
      var box = D.el("div");
      var fromServer = D.serverErrors();
      if (fromServer.length) {
        box.appendChild(D.el("p", "sw-dev-note", "Del servidor (errores sin capturar, con su traza; la línea marcada es la última de StorageWeb)"));
        fromServer.slice().reverse().forEach(function (e, i) {
          var d = D.el("details", "sw-dev-req");
          if (i === 0) d.open = true;
          d.appendChild(D.el("summary", "is-bad", e.at + "  " + e.method + " " + e.path + "  ·  " + e.error.type));
          d.appendChild(D.traceNode(e.error));
          box.appendChild(d);
        });
        box.appendChild(D.el("p", "sw-dev-note", "Del navegador"));
      }
      if (D.errors.length && !D.realErrors().length) {
        box.appendChild(D.el("p", "sw-dev-note", "Ningún error de StorageWeb. Los de abajo (en gris) son de una extensión del navegador: no cuentan."));
      }
      box.appendChild(D.table(D.errors.map(function (x) {
        return { hora: x.hora, tipo: x.tipo, mensaje: x.mensaje, "dónde": x["dónde"], _dim: x.extension };
      })));
      return box;
    }],
    components: ["Componentes", D.componentsTab],
    styles: ["Elemento", D.stylesTab],
    texts: ["Textos", D.textsTab],
    a11y: ["Accesibilidad", D.a11yTab],
    view: ["Ver como", D.viewTab],
    outbox: ["Correo de prueba", D.outboxTab],
    simulate: ["Simular", D.simulateTab],
    proxy: ["Proxy inverso", D.proxyTab],
    throttle: ["Frenos", D.throttleTab],
    background: ["Segundo plano", D.backgroundTab],
    caches: ["Cachés", D.cachesTab],
    statics: ["Estáticos", D.staticsTab],
    data: ["Datos", function () { return D.jsonView(D.pageData(), "data"); }],
    store: ["Almacenamiento", function () { return D.jsonView(D.storeValues(), "store"); }],
    sw: ["SW", function () { return D.table(D.helpers()); }],
  };

  // Todo lo de esta página, para pegarlo en un mensaje o una incidencia
  function fullReport() {
    return { "página": location.href, hora: new Date().toISOString(), navegador: navigator.userAgent,
             ventana: window.innerWidth + "×" + window.innerHeight, servidor: D.info, tiempos: D.timings(),
             recursos: D.resources(), peticiones: D.requests, errores: D.errors, navegaciones: D.navigations, datos: D.pageData(),
             almacenamiento: D.storeKeys(), avisos: D.warnings(), "peticiones del servidor": D.serverRequests,
             "sin traducir": D.untranslated(), accesibilidad: D.a11yIssues().map(function (i) { return { problema: i.problema, elemento: i.elemento }; }) };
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
      var r = D.consoleResult;
      if (!r || !r.rows) return [];
      return r.rows.map(function (row) { var o = {}; r.columns.forEach(function (c, i) { o[c] = row[i]; }); return o; });
    },
    profile: function () { return D.profileData ? D.profileData.profile || [] : []; },
    sql: function () { return (D.server().sql || []).map(function (q, i) { return { "#": i + 1, ms: q.ms, consulta: q.sql, "parámetros": q.params }; }); },
    server: function () {
      return D.serverRequests.map(function (r) {
        return { hora: r.at, "petición": r.method + " " + r.path, estado: r.status, ms: r.ms, sql: r.sql_count, repetidas: r.repeated.length,
                 "auditoría": r.audit.map(function (a) { return a.action; }).join(" "), notificaciones: r.notify.length, log: r.logs.length };
      });
    },
    session: function () { var d = D.server().session || {}; return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    settings: function () { return D.server().settings || []; },
    components: function () { return (SW.component ? SW.component.list() : []).map(function (c) { return { componente: c }; }); },
    styles: function () { return D.picked ? D.matchingRules(D.picked).map(function (r) { return { fichero: r.file, selector: r.selector, especificidad: r.sp.join(","), propiedades: r.props.map(function (p) { return (p.overridden ? "~" : "") + p.name + ": " + p.value; }).join("; ") }; }) : []; },
    texts: D.untranslated,
    a11y: function () { return D.a11yIssues().map(function (i) { return { problema: i.problema, elemento: i.elemento }; }); },
    view: function () { return []; },
    outbox: function () { return D.outbox.messages.map(function (m) { return { hora: m.at, canal: m.channel, para: (m.to || []).join(", "), asunto: m.subject || "" }; }); },
    simulate: function () { return [D.devState()]; },
    proxy: function () { return D.proxyState ? (D.proxyState.proxies || []).map(function (p, i) { return { orden: i + 1, nombre: p.name, ip: p.ip }; }) : []; },
    throttle: function () {
      var t = D.throttleState || {};
      return (t.addresses || []).map(function (f) { return { "dirección": f.ip, entrada: f.scope || "web", fallos: f.failures, segundos: f.wait_seconds }; })
        .concat((t.accounts || []).map(function (w) { return { cuenta: w.username, bloqueada: w.blocked, segundos: w.wait_seconds }; }));
    },
    background: function () { return D.bg ? D.bg.tasks : []; },
    caches: function () { return D.caches || []; },
    statics: function () {
      return (D.statics ? D.statics.rows : []).map(function (r) {
        return { archivo: r.file, "cargado en": r.where, cargada: r.loaded, servidor: r.server, estado: r.state };
      });
    },
    requests: function () { return D.requests; },
    live: function () { return (SW.live ? SW.live.log() : []).map(D.liveRow); },
    nav: function () { return D.navigations; },
    errors: function () { return D.errors; },
    data: function () { var d = D.pageData(); return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    store: function () { var d = D.storeKeys(); return Object.keys(d).map(function (k) { return { clave: k, valor: d[k] }; }); },
    sw: D.helpers,
  };

  // ------------------------------------------------------------------ grupos, resumen y buscador
  // Las pestañas, en cuatro grupos (más el Resumen): una fila con los grupos y sus avisos, debajo las del grupo abierto
  var GROUPS = [
    { key: "summary", label: "Resumen", tabs: ["summary"] },
    { key: "page", label: "Esta página", tabs: ["page", "styles", "components", "texts", "a11y", "data"] },
    { key: "server", label: "Servidor", tabs: ["sql", "console", "profile", "server", "session", "settings", "background", "caches"] },
    { key: "browser", label: "Navegador", tabs: ["requests", "nav", "errors", "live", "statics", "store", "sw"] },
    { key: "test", label: "Probar", tabs: ["view", "simulate", "proxy", "throttle", "outbox"] },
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
    statics: "estáticos versión versiones js css script hoja estilo caché antiguo viejo cargado recargar f5 ctrl+f5",
    view: "persona rol idioma tema ancho móvil pseudo traducción", simulate: "lento lentitud error fallo reloj fecha días caducar cve vulnerabilidad vulnerabilidades seguridad osv pam sistema linux cuentas inicio sesión",
    proxy: "proxy inverso reverse nginx cdn balanceador traefik x-forwarded-for ip real saltos cabeceras behind_proxy",
    outbox: "correo email notificación telegram teams webhook prueba ejemplo aviso",
    throttle: "frenos frenado frenada bloqueo bloqueada bloqueos cuenta dirección ip intentos fallidos demasiados throttle esperar espera",
  };
  function plain(text) { return String(text).normalize("NFD").replace(/\p{M}/gu, "").toLowerCase(); }

  // Lo que dice cada herramienta de un vistazo: el número de su pestaña y la ficha del Resumen (tone: warn, bad, ok)
  function status(key) {
    var s = D.server(), dev = s.dev || {}, n;
    switch (key) {
      case "page":
        var cmp = D.compared();
        return { value: D.ms(D.info.server_ms), sub: cmp ? cmp.text + " (antes)" : D.info.endpoint,
                 tone: (D.info.server_ms || 0) > 500 || (cmp && (cmp.sql >= 5 || cmp.ms >= 200)) ? "warn" : null };
      case "sql":
        n = (s.repeated || []).length;
        var scans = D.fullScans().length;
        return { count: s.sql_count || 0, value: (s.sql_count || 0) + " consultas",
                 sub: (n ? n + (n === 1 ? " repetida" : " repetidas") + " · " : "") + (scans ? scans + " sin índice · " : "") + (s.sql_ms || 0) + " ms",
                 tone: n || scans || (s.sql_count || 0) > 40 ? "warn" : null };
      case "console": return { value: D.consoleResult && D.consoleResult.rows ? D.consoleResult.rows.length + " filas" : "—", sub: "solo lectura" };
      case "profile": return { value: s.profiling ? "Perfilada" : "—", sub: s.profiling ? "esta carga" : "?_profile=1" };
      case "server": return { value: D.serverRequests.length ? D.serverRequests.length + " peticiones" : "—", sub: "las últimas al servidor" };
      case "session": n = Object.keys(s.session || {}).length; return { value: n + " claves", sub: "secretos tapados" };
      case "settings": n = (s.settings || []).length; return { value: n ? n + " campos" : "—", sub: n ? "de esta página de ajustes" : "no es una página de ajustes" };
      case "background": return { value: D.bg ? ((D.bg.scheduler || {}).running ? "En marcha" : "Parado") : "—", sub: D.bg ? (D.bg.jobs || []).length + " trabajos" : "programador, trabajos, tareas" };
      case "caches": return { value: D.caches ? D.caches.length + " cachés" : "—", sub: "vaciar sin reiniciar" };
      case "requests": return { count: D.requests.length, value: D.requests.length + " fetch", sub: "desde que se abrió la página" };
      case "live":
        var ls = SW.live && SW.live.state(), lastLive = ls && ls.last;
        if (!ls) return { value: "—", sub: "esta página no se pone al día sola" };
        return { value: "cada " + ls.interval_seconds + " s",
                 sub: lastLive ? "hace " + D.secondsAgo(lastLive.at) + " s · " + D.liveResult(lastLive) : "todavía no ha preguntado",
                 tone: lastLive && lastLive.result === "error" ? "bad" : (ls.notice ? "warn" : null) };
      case "nav": return { value: D.navigations.length + " navegaciones", sub: "sin recargar" };
      case "statics":
        if (!D.statics) return { value: "—", sub: "comparando…" };
        if (D.statics.error) return { value: "—", sub: "no se pudo comparar", tone: "warn" };
        n = D.statics.old.length;
        return { count: n || null, value: n ? n + (n === 1 ? " antiguo" : " antiguos") : "Al día",
                 sub: D.statics.rows.length + " js y css cargados", tone: n ? "warn" : "ok" };
      case "errors":
        n = D.badCount();
        return { count: n || null, value: String(n), sub: s.error ? "error del servidor: " + s.error.type : (n ? "de JavaScript, CSP o red" : (D.errors.length ? D.errors.length + " de extensiones, no cuentan" : "ninguno")),
                 tone: n ? "bad" : "ok" };
      case "texts":
        n = D.info.locale !== "en" ? D.untranslated().length : 0;
        return { count: n || null, value: n ? n + " sin traducir" : "Traducido", sub: "idioma " + D.info.locale, tone: n ? "warn" : "ok" };
      case "components":
        n = SW.component && SW.component.pending ? SW.component.pending().length : 0;
        return { count: n || null, value: (SW.component ? SW.component.list().length : 0) + " componentes", sub: n ? n + " sin preparar" : "todo preparado",
                 tone: n ? "warn" : "ok" };
      case "a11y":
        n = D.a11yIssues().length;
        return { count: n || null, value: n ? n + " avisos" : "Bien", sub: "lo básico", tone: n ? "warn" : "ok" };
      case "styles": return { value: D.picked ? D.describe(D.picked) : "Elegir…", sub: "plantilla y estilos de un elemento" };
      case "data": return { value: Object.keys(D.pageData()).length + " bloques", sub: "JSON de la página" };
      case "store": return { value: Object.keys(D.storeKeys()).length + " claves", sub: "localStorage" };
      case "sw": return { value: D.helpers().length + " ayudas", sub: "SW.*" };
      case "view":
        return { count: s.view_as ? "•" : null, value: s.view_as ? s.view_as.label : (D.info.user ? D.info.user.username : "—"),
                 sub: s.view_as ? "en vez de " + s.view_as.real : (D.info.locale + " · " + D.info.theme), tone: s.view_as ? "warn" : null };
      case "simulate":
        var advOn = dev.advisories && (dev.advisories.on || dev.advisories.applied);
        var on = (dev.simulate && dev.simulate.times) || dev.clock_days || advOn || dev.pam;
        return { count: on ? "•" : null, value: on ? "Activo" : "Nada",
                 sub: (dev.simulate && dev.simulate.times ? dev.simulate.times + " peticiones · " : "") + (dev.clock_days ? "reloj +" + dev.clock_days + " d" : "hora real") +
                      (advOn ? " · CVE simuladas" : "") + (dev.pam ? " · PAM simulado" : ""),
                 tone: on ? "warn" : null };
      case "throttle":
        var th = dev.throttle || {}, held = (th.addresses || 0) + (th.accounts || 0);
        return { count: held || null, value: held ? held + (held === 1 ? " frenada" : " frenadas") : "Nada",
                 sub: held ? (th.addresses || 0) + " direcciones · " + (th.accounts || 0) + " cuentas" : "nadie frenado", tone: held ? "warn" : null };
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
    var b = D.el("span", "sw-dev-badge" + (tone ? " is-" + tone : ""), String(text));
    return b;
  }

  function summaryTab() {
    var box = D.el("div", "sw-dev-summary");
    GROUPS.slice(1).forEach(function (g) {
      var row = D.el("div", "sw-dev-sumrow");
      row.appendChild(D.el("p", "sw-dev-note", g.label));
      var grid = D.el("div", "sw-dev-tiles");
      g.tabs.forEach(function (key) {
        var st = status(key);
        var tile = D.el("button", "sw-dev-tile" + (st.tone ? " is-" + st.tone : ""));
        tile.type = "button";
        tile.dataset.tab = key;
        tile.appendChild(D.el("span", "sw-dev-tile-k", TABS[key][0]));
        tile.appendChild(D.el("span", "sw-dev-tile-v", st.value || "—"));
        tile.appendChild(D.el("span", "sw-dev-tile-s", st.sub || ""));
        tile.addEventListener("click", function () {
          open(key);
          if (key === "styles" && !D.picked) D.startPick(true);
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
    D.active = key;
    groupOf(key).remembered = key;
    try { sessionStorage.setItem(TAB_KEY, key); } catch (e) { /* nada */ }
    if (key === "server") D.loadServer();
    if (key === "outbox") D.loadOutbox();
    if (key === "background") D.loadBackground();
    if (key === "caches") D.caches = null;
    if (key === "statics") D.checkStatics(true);
    if (key === "errors") D.loadServer();
    if (!D.panel) buildPanel();
    D.panel.hidden = false;
    renderPanel();
  }
  try { D.active = sessionStorage.getItem(TAB_KEY) || "summary"; } catch (e) { D.active = "summary"; }
  if (!TABS[D.active]) D.active = "summary";

  // El buscador (Ctrl+Mayús+F). Busca en los nombres, los grupos y las palabras de cada herramienta
  function finder() {
    var wrap = D.el("div", "sw-dev-find");
    var input = D.el("input");
    input.type = "search";
    input.placeholder = "Ir a…  (Ctrl+Mayús+F)";
    input.setAttribute("aria-label", "Ir a una herramienta");
    var list = D.el("div", "sw-dev-find-list");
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
        list.appendChild(D.el("div", "sw-dev-find-group", g.label));
        hits.forEach(function (key) {
          var st = status(key);
          var item = D.el("button", "sw-dev-find-item");
          item.type = "button";
          item.appendChild(D.el("span", null, TABS[key][0]));
          item.appendChild(D.el("span", "sw-dev-find-sub", st.value || ""));
          item.addEventListener("mousedown", function (e) { e.preventDefault(); go(key); });
          found.push({ key: key, node: item });
          list.appendChild(item);
        });
      });
      if (!found.length) list.appendChild(D.el("div", "sw-dev-find-group", "Nada con «" + input.value.trim() + "»"));
      at = 0;
      mark();
      list.hidden = false;
    }
    function mark() { found.forEach(function (f, i) { f.node.classList.toggle("is-active", i === at); }); }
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
    if (!D.panel || D.panel.hidden) return;
    var pickHead = D.panel.querySelector(".sw-dev-pick");
    pickHead.classList.toggle("is-on", D.picking);
    pickHead.textContent = D.picking ? "Pulsa un elemento… (Esc)" : "⌖ Elegir elemento";
    var body = D.panel.querySelector(".sw-dev-body");
    var typing = document.activeElement, focusKey = null, caret = null;
    if (typing && body.contains(typing) && typing.dataset.focusKey) {
      focusKey = typing.dataset.focusKey;
      try { caret = [typing.selectionStart, typing.selectionEnd]; } catch (e) { caret = null; }
    }
    body.textContent = "";
    var why = D.whyNode(D.active);
    if (why) body.appendChild(why);
    if (D.unlockAsk) body.appendChild(D.unlockBar());
    else if ((D.active === "session" || D.active === "settings") && D.unmaskedUntil() > Date.now()) body.appendChild(D.unmaskedBar());
    body.appendChild(TABS[D.active][1]());
    var again = focusKey && body.querySelector('[data-focus-key="' + focusKey + '"]');
    if (again) {
      again.focus();
      if (caret && caret[0] !== null) { try { again.setSelectionRange(caret[0], caret[1]); } catch (e) { /* nada */ } }
    }
    bodyHeight();
    var current = groupOf(D.active);
    Array.prototype.forEach.call(D.panel.querySelectorAll(".sw-dev-group"), function (b) {
      var g = GROUPS.filter(function (x) { return x.key === b.dataset.group; })[0];
      b.classList.toggle("is-active", g === current);
      b.textContent = g.label;
      if (g.key === "summary") return;
      var tones = g.tabs.map(function (key) { return status(key).tone; }).filter(function (t) { return t === "warn" || t === "bad"; });
      if (tones.length) b.appendChild(badge(tones.length, worst(tones)));
    });
    var sub = D.panel.querySelector(".sw-dev-sub");
    sub.textContent = "";
    sub.hidden = current.key === "summary";
    if (!sub.hidden) {
      current.tabs.forEach(function (key) {
        var st = status(key);
        var b = D.el("button", "sw-dev-tab" + (key === D.active ? " is-active" : ""), TABS[key][0]);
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
    if (!D.panel) return;
    if (px) D.panel.style.height = Math.round(Math.max(160, Math.min(window.innerHeight - 70, px))) + "px";
    else D.panel.style.height = "";
    bodyHeight();
  }
  // Lo que se ve del cuerpo del panel (--sw-dev-body-h): el visor de la derecha mide eso y se desplaza por dentro
  function bodyHeight() {
    var body = D.panel && D.panel.querySelector(".sw-dev-body");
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
        var row = n.querySelector("tr.is-selected"), head = n.querySelector("thead");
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
    var handle = D.el("div", "sw-dev-resize");
    handle.title = "Arrastra para cambiar la altura (doble clic: la de serie)";
    var start = null;
    handle.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      start = { y: e.clientY, h: D.panel.getBoundingClientRect().height };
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
      try { localStorage.setItem(HEIGHT_KEY, String(Math.round(D.panel.getBoundingClientRect().height))); } catch (e) { /* nada */ }
    });
    handle.addEventListener("dblclick", function () {
      setHeight(null);
      try { localStorage.removeItem(HEIGHT_KEY); } catch (e) { /* nada */ }
    });
    return handle;
  }

  function buildPanel() {
    D.panel = D.el("section", "sw-dev-panel");
    D.panel.hidden = true;
    D.panel.setAttribute("aria-label", "Herramientas de desarrollo");
    var head = D.el("div", "sw-dev-head");
    head.appendChild(D.el("strong", null, "StorageWeb · desarrollo"));
    var groups = D.el("div", "sw-dev-groups");
    groups.setAttribute("role", "tablist");
    GROUPS.forEach(function (g) {
      var b = D.el("button", "sw-dev-group", g.label);
      b.type = "button";
      b.dataset.group = g.key;
      b.addEventListener("click", function () {
        // El grupo se abre en la que tenías abierta de él (o en la primera)
        open(groupOf(D.active) === g ? D.active : (g.remembered || g.tabs[0]));
      });
      groups.appendChild(b);
    });
    head.appendChild(groups);
    head.appendChild(finder());
    var spacer = D.el("span", "sw-dev-spacer");
    head.appendChild(spacer);
    var pickHead = D.el("button", "sw-dev-close sw-dev-pick", "⌖ Elegir elemento");
    pickHead.type = "button";
    pickHead.title = "Elegir un elemento de la página: de qué plantilla sale y de dónde su estilo (Esc para dejarlo)";
    pickHead.addEventListener("click", function () { D.startPick(!D.picking); });
    head.appendChild(pickHead);
    var css = D.el("button", "sw-dev-close", "Recargar CSS");
    css.type = "button";
    css.title = "Recargar las hojas de estilo sin recargar la página (Ctrl+Mayús+S)";
    css.addEventListener("click", D.reloadCss);
    head.appendChild(css);
    var live = D.el("label", "sw-dev-live");
    var liveBox = D.el("input");
    liveBox.type = "checkbox";
    liveBox.checked = D.liveCss();
    liveBox.addEventListener("change", function () { D.setLiveCss(liveBox.checked); });
    live.appendChild(liveBox);
    live.appendChild(document.createTextNode(" en vivo"));
    live.title = "Recargar el CSS solo al guardar un fichero de static/css";
    head.appendChild(live);
    var copyTab = D.el("button", "sw-dev-close", "Copiar");
    copyTab.type = "button";
    copyTab.title = "Copiar esta pestaña (texto con tabuladores, con la página y la pestaña delante)";
    copyTab.addEventListener("click", function () { D.copyText(D.contextLine() + "\n\n" + asText(TAB_ROWS[D.active]()), copyTab); });
    head.appendChild(copyTab);
    var copyAi = D.el("button", "sw-dev-close", "Copiar para IA");
    copyAi.type = "button";
    copyAi.title = "Copiar esta pestaña en Markdown con lo que hace falta para encontrar el fallo en el código " +
                   "(vista, plantillas, selectores, reglas CSS, de dónde sale cada consulta, trazas)";
    copyAi.addEventListener("click", function () { D.copyText(D.aiReport(), copyAi); });
    head.appendChild(copyAi);
    var copyAll = D.el("button", "sw-dev-close", "Copiar todo");
    copyAll.type = "button";
    copyAll.title = "Copiar todo lo de esta página (JSON): para una incidencia";
    copyAll.addEventListener("click", function () { D.copyText(JSON.stringify(fullReport(), null, 2), copyAll); });
    head.appendChild(copyAll);
    var close = D.el("button", "sw-dev-close", "×");
    close.type = "button";
    close.title = "Cerrar (Ctrl+Mayús+D)";
    close.addEventListener("click", toggle);
    head.appendChild(close);
    D.panel.appendChild(resizer());
    D.panel.appendChild(head);
    D.panel.appendChild(D.el("div", "sw-dev-sub"));
    D.panel.appendChild(D.el("div", "sw-dev-body"));
    document.body.appendChild(D.panel);
    try { setHeight(parseInt(localStorage.getItem(HEIGHT_KEY), 10) || null); } catch (e) { /* la de serie */ }
  }

  function toggle() {
    if (!D.panel) buildPanel();
    D.panel.hidden = !D.panel.hidden;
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
  D.styled.then(function () { stylesReady = true; });

  function pill() {
    if (!stylesReady) { D.styled.then(pill); return; }        // sin sus estilos, todavía no
    if (!D.pillNode) {
      D.pillNode = D.el("button", "sw-dev-pill");
      D.pillNode.type = "button";
      D.pillNode.title = "Herramientas de desarrollo (Ctrl+Mayús+D)";
      D.pillNode.addEventListener("click", function () {
        if (moved) return;
        if (D.panel && !D.panel.hidden) { toggle(); return; }
        // Con errores o avisos, el panel se abre donde se ve el porqué
        if (D.badCount()) open("errors");
        else if (D.warningItems().length) open("summary");
        else toggle();
      });
      document.body.appendChild(D.pillNode);
      draggable(D.pillNode);
    }
    var s = D.server(), warns = D.warnings(), dev = s.dev || {}, onNow = [];
    if (s.view_as) onNow.push("como " + s.view_as.label);
    if (dev.simulate && dev.simulate.times) onNow.push("simulando");
    if (dev.throttle && (dev.throttle.addresses || dev.throttle.accounts)) onNow.push("frenos");
    if (dev.proxy && dev.proxy.on) onNow.push("proxy ×" + dev.proxy.count);
    if (dev.clock_days) onNow.push("reloj " + (dev.clock_days > 0 ? "+" : "") + dev.clock_days + " d");
    var bad = D.badCount();
    if (s.view_as_lang === "pseudo") onNow.push("pseudo-idioma");
    D.pillNode.textContent = "DEV · " + D.info.endpoint + " · " + D.ms(D.info.server_ms) + " · " + (s.sql_count || 0) + " SQL" +
      ((s.repeated || []).length ? " (" + s.repeated.length + " rep.)" : "") +
      (onNow.length ? " · " + onNow.join(" · ") : "") +
      (bad ? " · ⚠ " + bad + (bad === 1 ? " error" : " errores")
           : (warns.length ? " · ⚠ " + warns.length + (warns.length === 1 ? " aviso" : " avisos") : ""));
    D.pillNode.classList.toggle("has-errors", bad > 0);
    D.pillNode.classList.toggle("has-warn", !bad && (warns.length > 0 || onNow.length > 0));
    var why = (bad ? [bad + (bad === 1 ? " error" : " errores") + " (pestaña Errores)"] : []).concat(warns, onNow);
    D.pillNode.title = "Herramientas de desarrollo (Ctrl+Mayús+D)" +
      (why.length ? "\n· " + why.join("\n· ") + "\nPulsa para ver el porqué" : "");
  }

  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey && e.shiftKey && (e.key === "D" || e.key === "d")) { e.preventDefault(); toggle(); }
    if (e.ctrlKey && e.shiftKey && (e.key === "S" || e.key === "s")) { e.preventDefault(); D.reloadCss(); }
    // El buscador del panel (abriéndolo si hace falta). No «/» ni Ctrl+K: son del buscador de la aplicación
    if (e.ctrlKey && e.shiftKey && (e.key === "F" || e.key === "f")) {
      e.preventDefault();
      if (!D.panel || D.panel.hidden) toggle();
      D.panel.querySelector(".sw-dev-find input").focus();
    }
  });

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { GROUPS, TABS, TAB_ROWS, fullReport, groupOf, open, pill, renderPanel, status, toggle });
})();
