// Panel de desarrollo: copiar con contexto y «Copiar para IA» (un informe en Markdown para encontrar el fallo).
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ copiar con contexto, y para una IA
  // «Copiar» pone delante de dónde sale (la página y la pestaña); «Copiar para IA» escribe un informe en Markdown con
  // lo que hace falta para encontrar el fallo en el código: la vista y su fichero, las plantillas, y en cada fila lo
  // que la sitúa (el selector del elemento, la plantilla que lo pinta, las reglas CSS que le dan lo que falla, de
  // dónde sale una consulta, la traza de un error)
  function tabPath(key) {
    var g = D.groupOf(key);
    return g.key === "summary" ? "Resumen" : g.label + " › " + D.TABS[key][0];
  }
  function repoPath(file) {
    return String(file || "").replace(/\\/g, "/").replace(/^.*?\/(src\/storageweb\/)/, "$1");
  }
  function contextLine() {
    return "StorageWeb (desarrollo) · " + D.info.method + " " + location.pathname + location.search + " · " + tabPath(D.active) +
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
    var files = D.server().template_files || {};
    return chain.map(function (name) {
      var file = files[name.split("#")[0]];
      return name + (file ? " (" + repoPath(file) + ")" : "");
    }).join(" › ");
  }
  // Las reglas que le dan al elemento estas propiedades (la que gana, la última), con su fichero
  function rulesFor(n, props) {
    var out = [];
    D.matchingRules(n).forEach(function (r) {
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
    var chain = D.templatesOf(n);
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
      return "     - " + (f.ours ? "**" : "") + f.place + " " + f.fn + "()" + (f.ours ? "**" : "") + (f.code ? " → `" + f.code + "`" : "");
    }));
  }
  // Lo de cada pestaña que sitúa el fallo; las demás, su tabla
  var AI_DETAILS = {
    a11y: function () {
      var issues = D.a11yIssues();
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
      var s = D.server(), lines = [s.sql_count + " consultas · " + s.sql_ms + " ms"];
      (s.repeated || []).forEach(function (r) {
        lines.push("- **Repetida " + r.times + " veces**: `" + r.sql + "`");
        (r.origins || [{ times: r.times, where: r.where }]).forEach(function (o) {
          lines.push("  - " + o.times + "× desde " + (o.where || []).map(function (w) { return w.place + " " + w.fn + "()"; }).join(" ← "));
        });
      });
      (s.sql || []).forEach(function (q, i) {
        var plan = D.plans[q.sql];
        lines.push((i + 1) + ". " + q.ms + " ms · `" + q.sql + "` · parámetros `" + q.params + "`" +
                   (plan && !plan.error ? " · " + (plan.full_scans ? "RECORRE LA TABLA (" + plan.plan.map(function (p) { return p.detail; }).join("; ") + ")" : "usa índice") : ""));
        if (q.where && q.where.length) lines.push("   - desde " + q.where.map(function (w) { return w.place + " " + w.fn + "()"; }).join(" ← "));
      });
      return lines;
    },
    errors: function () {
      var lines = [];
      D.serverErrors().forEach(function (e) {
        lines.push("- **Servidor** " + e.method + " " + e.path + " (" + e.at + ")");
        lines = lines.concat(traceLines(e.error));
      });
      D.realErrors().forEach(function (e) {
        lines.push("- **Navegador** " + e.tipo + ": " + e.mensaje + (e["dónde"] ? " — " + e["dónde"] : "") + " (" + e.hora + ")");
      });
      return lines.length ? lines : ["Ningún error."];
    },
    styles: function () {
      if (!D.picked) return ["Ningún elemento elegido."];
      var lines = ["Elemento: " + D.describe(D.picked)].concat(elementLines(D.picked, null));
      var m = D.measures(D.picked);
      Object.keys(m).forEach(function (k) { lines.push("   - " + k + ": " + m[k]); });
      D.matchingRules(D.picked).forEach(function (r) {
        lines.push("   - `" + r.file + (r.where ? " " + r.where : "") + "` `" + r.selector + "` (" + r.sp.join(",") + "): " +
                   r.props.map(function (p) { return (p.overridden ? "~~" : "") + p.name + ": " + p.value + (p.overridden ? "~~" : ""); }).join("; "));
      });
      return lines;
    },
    texts: function () {
      var list = D.untranslated();
      if (!list.length) return ["Todo traducido."];
      return list.map(function (t, i) {
        var where = D.textTargets(String(t.texto || t).split("%(")[0].trim())[0];
        return (i + 1) + ". `" + (t.texto || t) + "`" + (t["dónde"] ? " (" + t["dónde"] + ")" : "") +
               (where ? "\n" + elementLines(where, null).join("\n") : "");
      });
    },
    components: function () {
      var pending = SW.component && SW.component.pending ? SW.component.pending() : [];
      return pending.length ? pending.map(function (p) { return "- Sin preparar: " + (p.selector || p) + (p.el ? "\n" + elementLines(p.el, null).join("\n") : ""); })
        : mdTable(D.TAB_ROWS.components());
    },
  };
  function aiReport() {
    var s = D.server(), src = s.view_source, seen = {};
    var lines = ["## Panel DEV de StorageWeb · " + tabPath(D.active), "",
                 "- Página: " + D.info.method + " " + location.pathname + location.search + " · vista `" + D.info.endpoint + "`" +
                 (src ? " (`" + repoPath(src.file) + ":" + src.line + "`)" : ""),
                 "- Plantillas: " + (s.templates || []).filter(function (t) { if (seen[t.name]) return false; seen[t.name] = true; return true; })
                   .map(function (t) { return t.name; }).join(", "),
                 "- Persona: " + (D.info.user ? D.info.user.username + " (" + D.info.user.role + ")" : "—") + " · idioma " + D.info.locale +
                 " · tema " + (document.documentElement.getAttribute("data-theme") || D.info.theme) + " · ventana " + window.innerWidth + "×" + window.innerHeight,
                 "- Servidor: " + D.ms(D.info.server_ms) + " · " + (s.sql_count || 0) + " consultas · StorageWeb " + D.info.version + " · id " + (D.info.server_id || "—"),
                 "", "### " + D.TABS[D.active][0], ""];
    var detail = AI_DETAILS[D.active];
    return lines.concat(detail ? detail() : mdTable(D.TAB_ROWS[D.active]())).join("\n");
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

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { aiReport, contextLine, copyText });
})();
