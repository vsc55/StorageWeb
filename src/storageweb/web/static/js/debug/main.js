// Panel de desarrollo: SW.debug (lo que se usa desde la consola: SW.debug.help()) y el arranque. Va el último:
// SW.debug toma funciones de todas las piezas.
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ SW.debug
  SW.debug = {
    info: D.info,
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
        "  .statics()       ¿tiene la página los .js y .css de ahora? (antiguos primero)\n" +
        "  .tab('sql')      abrir una herramienta del panel (.tabs(): todas); Ctrl+Mayús+F, el buscador\n" +
        "  .as('role:user') ver como un rol (o 'user:<uid>'); .as('off') para volver\n" +
        "  .clock(7)        adelantar el reloj 7 días (0: la hora real) · .simulate({delay_ms, status, times})\n" +
        "  .outbox()        lo que se habría enviado (correo de prueba)\n" +
        "  .trace(true)     registrar cada fetch y tarea larga (false para parar)\n" +
        "  .copy()          copiar todo (JSON) al portapapeles; .report() lo devuelve\n" +
        "  .panel()         abrir o cerrar el panel (Ctrl+Mayús+D)", D.BLUE + ";" + D.BOLD, "font-family:monospace");
    },
    requests: function () { console.table(D.requests); return D.requests; },
    errors: function () { console.table(D.errors); return D.errors; },
    navigations: function () { console.table(D.navigations); return D.navigations; },
    statics: function () {
      return D.checkStatics(true).then(function (s) { console.table(s.rows); return s; });
    },
    data: function () { var d = D.pageData(); console.log(d); return d; },
    store: function () { var s = D.storeKeys(); console.table(s); return s; },
    sql: function () { var q = D.server().sql || []; console.table(q); return q; },
    repeated: function () { var q = D.server().repeated || []; console.table(q); return q; },
    server: function () { D.loadServer(); console.table(D.serverRequests); return D.serverRequests; },
    untranslated: function () { var u = D.untranslated(); console.table(u); return u; },
    a11y: function () { var a = D.a11yIssues(); console.table(a.map(function (i) { return { problema: i.problema, elemento: i.elemento }; })); return a; },
    pick: function () { D.startPick(true); return "pulsa un elemento de la página"; },
    css: D.reloadCss,
    liveCss: function (on) { D.setLiveCss(on !== false); return D.liveCss(); },
    unlock: function (code) { return D.devPost("/_dev/unlock", { code: code }); },
    ai: function () { var r = D.aiReport(); console.log(r); return r; },
    explain: function (sql) { return D.devPost("/_dev/explain", { sql: sql }).then(function (d) { console.table(d.plan); return d; }); },
    query: function (sql) { return D.devPost("/_dev/sql", { sql: sql }).then(function (d) { if (d.rows) console.table(d.rows); return d; }); },
    contrast: function () { var c = D.contrastNow(); console.table(c.map(function (i) { return { problema: i.problema, elemento: i.elemento }; })); return c; },
    tab: function (key) { D.open(key); return D.active; },
    tabs: function () { return D.GROUPS.reduce(function (all, g) { return all.concat(g.tabs); }, []); },
    as: D.viewAs,
    clock: function (days) { return D.devPost("/_dev/clock", { days: days || 0 }); },
    simulate: function (body) { return D.devPost("/_dev/simulate", body || {}); },
    advisories: function (body) { return D.devPost("/_dev/advisories", body || {}); },
    outbox: function () { return D.devGet("/_dev/outbox").then(function (d) { console.table(d.messages); return d; }); },
    trace: function (on) { D.tracing = on !== false; console.log("Registro detallado", D.tracing ? "activado" : "desactivado"); },
    panel: D.toggle,
    report: D.fullReport,
    copy: function () { D.copyText(JSON.stringify(D.fullReport(), null, 2)); return "copiado"; },
  };

  // Tras una navegación parcial, lo del servidor es el de la página nueva (softnav.js trae su #sw-debug)
  document.addEventListener("sw:content", function () {
    var fresh = document.getElementById("sw-debug");
    try { if (fresh) { D.info = JSON.parse(fresh.textContent); SW.debug.info = D.info; } } catch (e) { /* el de antes */ }
    D.pill();
    D.checkStatics();        // solo si cambió lo cargado (otros scripts de la página)
  });

  function start() {
    D.report();
    D.pill();
    D.checkStatics(true);    // ¿tiene la página los estáticos de ahora? (pestaña Estáticos)
  }
  if (document.readyState === "complete") setTimeout(start, 0);
  else window.addEventListener("load", function () { setTimeout(start, 0); });
})();
