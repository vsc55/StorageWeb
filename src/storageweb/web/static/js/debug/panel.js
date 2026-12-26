// Panel de desarrollo: sus piezas (tablas, filas clave-valor, botones, enlaces a VS Code), lo del servidor, SQL,
// ajustes y componentes, resaltar elementos, la píldora con sus avisos y las peticiones a /_dev/.
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ el panel
  D.panel = null;
  D.active = "page";
  D.pillNode = null;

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
        var out = r._copy !== undefined ? String(r._copy)
          : cols.map(function (c) { return c + ": " + text(r[c]); }).join("\n");
        D.copyText(out, b, "✓");
      });
      cell.appendChild(b);
      if (r._curl) {
        var cb = el("button", "sw-dev-row-copy", "curl");
        cb.type = "button";
        cb.title = "Copiar como curl (la cookie de sesión, en $SESSION)";
        cb.addEventListener("click", function () { D.copyText(r._curl, cb, "✓"); });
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

  // ------------------------------------------------------------------ lo del servidor (web/devtools/)
  function server() { return D.info.server || {}; }
  function templatesText(list) {
    return (list || []).map(function (t) { return t.name + (t.ms === null || t.ms === undefined ? " (pintándose)" : " " + t.ms + " ms"); }).join(", ");
  }
  // El tiempo del servidor, partido: SQL, plantillas (las que ya acabaron) y el resto (la vista y lo demás)
  function breakdown() {
    var s = server();
    var total = D.info.server_ms || 0, sql = s.sql_ms || 0, render = s.render_ms || 0;
    return { "Total (hasta pintar)": D.ms(total), "SQL": D.ms(sql) + " · " + (s.sql_count || 0) + " consultas",
             "Plantillas acabadas": D.ms(render), "Vista y lo demás": D.ms(Math.max(0, total - sql - render)) };
  }

  // Las peticiones que ha atendido el servidor (también las de detrás y los envíos que redirigen), con lo que dejaron
  var serverRequests = [], lastServerId = 0, serverLoading = false;
  function loadServer() {
    if (serverLoading || !window.fetch) return;
    serverLoading = true;
    (D.realFetch || window.fetch)("/_dev/requests?after=" + lastServerId, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : { requests: [] }; })
      .then(function (data) {
        (data.requests || []).forEach(function (r) { serverRequests.push(r); lastServerId = Math.max(lastServerId, r.id); });
        if (serverRequests.length > 60) serverRequests.splice(0, serverRequests.length - 60);
        D.renderPanel();
        if (D.pillNode) D.pill();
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
      if (r.error) inner.appendChild(D.traceNode(r.error));
      if (r.profile) inner.appendChild(el("p", "sw-dev-note", "Perfilada: ábrela con ?_profile=1 para ver el perfil en su pestaña."));
      inner.appendChild(kv({ "Vista": r.endpoint, "Plantillas": templatesText(r.templates) || "—", "Pintar": D.ms(r.render_ms) }));
      section(inner, "Auditoría", r.audit.map(function (a) { return { "acción": a.action, nivel: a.level, persona: a.username || "", objeto: a.target || "", detalle: a.detail || "" }; }));
      section(inner, "Notificaciones puestas en cola", r.notify.map(function (n) { return { aviso: n.event, canal: n.channel, para: n.audience + (n.user_id ? " #" + n.user_id : "") }; }));
      section(inner, "Log", r.logs.map(function (l) { return { nivel: l.level, origen: l.logger, mensaje: l.message, _warn: l.level !== "INFO" }; }));
      section(inner, "Consultas repetidas", r.repeated.map(function (q) { return { veces: q.times, consulta: q.sql, "de dónde": originsNode(q), _copy: q.sql }; }));
      var curl = el("div", "sw-dev-bar");
      curl.appendChild(button("Copiar como curl", function (e) { D.copyText(D.curlOf(r.method, r.path, {}, null) + (r.method !== "GET" ? "   # sin el cuerpo" : ""), e.target); }));
      inner.appendChild(curl);
      section(inner, "Consultas lentas", r.slow.map(function (q) { return { ms: q.ms, consulta: q.sql, _copy: q.sql }; }));
      section(inner, "Textos sin traducir", r.untranslated.map(function (t) { return { texto: t }; }));
      d.appendChild(inner);
      box.appendChild(d);
    });
    return box;
  }

  function sqlTab() {
    var s = server(), box = el("div");
    section(box, "Repetidas: la misma consulta varias veces (¿una por fila? se puede pedir todo de una vez)",
            (s.repeated || []).map(function (r) { return { veces: r.times, consulta: r.sql, "de dónde": originsNode(r), _copy: r.sql }; }));
    var bar = el("div", "sw-dev-bar");
    bar.appendChild(button("Comprobar el plan de todas", D.checkAllPlans));
    var scans = D.fullScans().length;
    bar.appendChild(el("span", "sw-dev-note" + (scans ? " is-warn" : ""), (s.sql_count || 0) + " consultas · " + (s.sql_ms || 0) +
                       " ms (hasta la primera fila; en ámbar, las de 20 ms o más)" +
                       (Object.keys(D.plans).length ? " · " + (scans ? scans + " recorren una tabla entera" : "todas usan índice") : "")));
    box.appendChild(bar);
    if (D.planShown && D.plans[D.planShown]) box.appendChild(D.planNode(D.planShown, D.plans[D.planShown]));
    box.appendChild(table((s.sql || []).map(function (q, i) {
      return { "#": i + 1, ms: q.ms, consulta: q.sql, "parámetros": q.params, "de dónde": whereNode(q.where), plan: D.planCell(q.sql), _copy: q.sql,
               _warn: q.ms >= 20 || (D.plans[q.sql] && D.plans[q.sql].full_scans) };
    })));
    return box;
  }

  function settingsTab() {
    var rows = server().settings || [];
    if (!rows.length) return el("p", "sw-dev-empty", "No es una página de ajustes.");
    return table(rows.map(function (r) {
      return { campo: r.label, ruta: r.path, valor: r.value === "••••" ? D.maskedNode("settings", r.path) : r.value,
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

  // ------------------------------------------------------------------ la píldora: los avisos sin abrir el panel
  // Los avisos de la píldora (ámbar), cada uno con la pestaña donde se ve el porqué
  function warningItems() {
    var s = server(), out = [];
    if ((s.repeated || []).length) out.push({ text: s.repeated.length + (s.repeated.length === 1 ? " consulta repetida" : " consultas repetidas") + " (la misma varias veces: ¿una por fila?)", tab: "sql" });
    if ((s.sql_count || 0) > 40) out.push({ text: s.sql_count + " consultas (más de 40)", tab: "sql" });
    if ((D.info.server_ms || 0) > 500) out.push({ text: "respuesta lenta: " + D.ms(D.info.server_ms) + " (avisa a partir de 500 ms)", tab: "page" });
    var texts = D.untranslated().length;
    if (texts && D.info.locale !== "en") out.push({ text: texts + " textos sin traducir", tab: "texts" });
    if (SW.component && SW.component.pending && SW.component.pending().length) out.push({ text: SW.component.pending().length + " elementos sin preparar", tab: "components" });
    var old = D.statics ? D.statics.old.length : 0;
    if (old) out.push({ text: old + (old === 1 ? " estático antiguo" : " estáticos antiguos") + " cargado" + (old === 1 ? "" : "s") + " (recarga la web)", tab: "statics" });
    return out;
  }
  function warnings() { return warningItems().map(function (w) { return w.text; }); }
  // Por qué avisa una pestaña (lo que cuenta su marca): sus avisos de la píldora o, si no tiene, su estado
  function whyNode(key) {
    if (key === "summary") return null;
    var st = D.status(key);
    if (st.tone !== "warn" && st.tone !== "bad") return null;
    var mine = warningItems().filter(function (w) { return w.tab === key; }).map(function (w) { return w.text; });
    if (!mine.length) mine = [st.value + (st.sub ? " · " + st.sub : "")];
    var box = el("div", "sw-dev-why" + (st.tone === "bad" ? " is-bad" : ""));
    mine.forEach(function (text) { box.appendChild(el("div", null, "⚠ " + text.charAt(0).toUpperCase() + text.slice(1))); });
    return box;
  }

  // ------------------------------------------------------------------ peticiones al panel del servidor (/_dev/)
  function devGet(url) {
    return (D.realFetch || window.fetch)(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); });
  }
  function devPost(url, body) {
    return (D.realFetch || window.fetch)(url, {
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
  // Un bloque de una pestaña de herramientas (Simular, Ver como, Proxy, Frenos, Correo, Al día), en la rejilla
  // .sw-dev-blocks: su título y, a la derecha, cómo está ahora (resaltado si hay algo activo); debajo, para qué sirve, y
  // sus controles en grupos (cada grupo, una fila: botones, campos o lo que sea)
  function block(title, state, active, desc, groups) {
    var box = el("section", "sw-dev-block" + (active ? " is-active" : ""));
    var head = el("div", "sw-dev-block-head");
    head.appendChild(el("strong", "sw-dev-block-title", title));
    if (state) head.appendChild(el("span", "sw-dev-state" + (active ? " is-on" : ""), state));
    box.appendChild(head);
    if (desc) box.appendChild(el("p", "sw-dev-block-desc", desc));
    (groups || []).forEach(function (nodes) {
      var bar = el("div", "sw-dev-bar sw-dev-block-bar");
      nodes.forEach(function (n) { if (n) bar.appendChild(n); });
      box.appendChild(bar);
    });
    return box;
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
    D.copyText(text, null);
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
      box.appendChild(vscode(w.file, w.line, w.place + " " + w.fn + "()"));
    });
    return box;
  }

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { block, breakdown, button, componentsTab, copyFromIcon, describe, devGet, devPost, devState, el,
    iconButton, kv, loadServer, outline, section, server, serverRequests, serverTab, settingsTab, sqlTab, table,
    templateLink, templatesText, unoutline, vscode, warningItems, warnings, whyNode });
})();
