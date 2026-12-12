// Panel de desarrollo: mirar la página — de dónde sale un estilo, textos sin traducir, accesibilidad, de qué
// plantilla sale un elemento, medir y el contraste (WCAG).
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ ¿de dónde sale este estilo?
  D.picking = false;
  D.picked = null;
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
    var box = D.el("div");
    var bar = D.el("div", "sw-dev-bar");
    var pick = D.el("button", "sw-dev-btn" + (D.picking ? " is-on" : ""), D.picking ? "Pulsa un elemento… (Esc para dejarlo)" : "Elegir un elemento");
    pick.type = "button";
    pick.addEventListener("click", function () { startPick(!D.picking); });
    bar.appendChild(pick);
    if (D.picked) bar.appendChild(D.el("span", "sw-dev-note", D.describe(D.picked)));
    box.appendChild(bar);
    if (!D.picked) {
      box.appendChild(D.el("p", "sw-dev-empty", "Elige un elemento de la página: de qué plantilla sale (con enlace para abrirla) y las reglas de estilo que le aplican, de qué fichero y en qué orden ganan (las de abajo ganan; tachado, lo que pisa otra)."));
      return box;
    }
    var chain = templatesOf(D.picked);
    var tpl = D.el("p", "sw-dev-note", "Plantillas (de fuera a dentro): ");
    if (!chain.length) tpl.appendChild(document.createTextNode("ninguna marca (la pintó JavaScript, o es el documento)"));
    chain.forEach(function (name, i) { if (i) tpl.appendChild(document.createTextNode(" › ")); tpl.appendChild(D.templateLink(name)); });
    box.appendChild(tpl);
    var shownCtx = {};
    chain.forEach(function (name) {
      var base = name.split("#")[0];
      if (shownCtx[base]) return;
      shownCtx[base] = true;
      var ctx = D.contextNode(base, false);
      if (ctx) box.appendChild(ctx);
    });
    var mbar = D.el("div", "sw-dev-bar");
    mbar.appendChild(D.button(measuring ? "Ocultar las medidas" : "Ver las medidas en la página", function () { measuring = !measuring; drawMeasures(); D.renderPanel(); }, measuring ? "is-on" : null));
    mbar.appendChild(D.button(gridOn ? "Quitar la rejilla" : "Rejilla de 8 px", function () { gridOn = !gridOn; drawMeasures(); D.renderPanel(); }, gridOn ? "is-on" : null));
    mbar.appendChild(D.el("span", "sw-dev-note", "Naranja: margen · verde: relleno · azul: contenido · las líneas, la distancia a sus vecinos"));
    box.appendChild(mbar);
    box.appendChild(D.kv(measures(D.picked)));
    var rules = matchingRules(D.picked);
    if (!rules.length) { box.appendChild(D.el("p", "sw-dev-empty", "Ninguna regla de las hojas de la aplicación.")); return box; }
    var list = D.el("div", "sw-dev-rules");
    rules.forEach(function (r) {
      var item = D.el("div", "sw-dev-rule");
      item.appendChild(D.el("div", "sw-dev-rule-head", r.file + (r.where ? "  " + r.where : "") + "   (" + r.sp.join(",") + ")"));
      item.appendChild(D.el("div", "sw-dev-rule-sel", r.selector));
      r.props.forEach(function (p) {
        item.appendChild(D.el("div", "sw-dev-prop" + (p.overridden ? " is-over" : ""), p.name + ": " + p.value + (p.important ? " !important" : "")));
      });
      list.appendChild(item);
    });
    box.appendChild(list);
    return box;
  }
  function startPick(on) {
    D.picking = on !== false;
    if (!D.picking) D.unoutline();
    D.renderPanel();
  }
  document.addEventListener("mouseover", function (e) {
    if (!D.picking || (D.panel && D.panel.contains(e.target)) || e.target === D.pillNode) return;
    D.outline([e.target]);
  }, true);
  document.addEventListener("click", function (e) {
    if (!D.picking || (D.panel && D.panel.contains(e.target)) || e.target === D.pillNode) return;
    e.preventDefault();
    e.stopPropagation();
    D.picking = false;
    D.picked = e.target;
    D.unoutline();
    drawMeasures();
    D.groupOf("styles").remembered = "styles";
    D.active = "styles";
    if (D.panel && D.panel.hidden) D.toggle(); else D.renderPanel();
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && D.picking) { D.picking = false; D.unoutline(); D.renderPanel(); }
  });

  // ------------------------------------------------------------------ textos sin traducir
  function textTargets(text) {
    var out = [];
    var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (var n = walker.nextNode(); n && out.length < 20; n = walker.nextNode()) {
      if (n.nodeValue.indexOf(text) >= 0 && n.parentElement && !(D.panel && D.panel.contains(n))) out.push(n.parentElement);
    }
    return out;
  }
  function untranslated() {
    var rows = (D.server().untranslated || []).map(function (t) { return { texto: t, "dónde": "servidor" }; });
    (SW.tMissing ? SW.tMissing() : []).forEach(function (t) { rows.push({ texto: t, "dónde": "JavaScript (SW.t)" }); });
    return rows;
  }
  function textsTab() {
    if ((D.info.locale || "en") === "en") return D.el("p", "sw-dev-empty", "La página está en inglés, el idioma de los textos: no hay nada que traducir. Prueba con «Ver como» en otro idioma.");
    var rows = untranslated().map(function (r) {
      return { texto: r.texto, "dónde": r["dónde"], _targets: function () { return textTargets(r.texto.split("%(")[0].trim()); } };
    });
    var box = D.el("div");
    box.appendChild(D.el("p", "sw-dev-note", rows.length ? "Sin traducción al " + D.info.locale + " (tools/i18n.py update y su msgstr en el .po; los de JavaScript, además, en web/js_messages.py) · pasa el ratón para verlos en la página" : "Todo traducido."));
    if (rows.length) box.appendChild(D.table(rows));
    return box;
  }

  // ------------------------------------------------------------------ accesibilidad básica
  function visible(n) { return !!(n.offsetWidth || n.offsetHeight || n.getClientRects().length) && !(D.panel && D.panel.contains(n)); }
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
      if (visible(n) && !nameOf(n)) out.push({ problema: "Botón o enlace sin nombre", elemento: D.describe(n), _el: n });
    });
    Array.prototype.forEach.call(document.querySelectorAll("img"), function (n) {
      if (visible(n) && !n.hasAttribute("alt")) out.push({ problema: "Imagen sin alt", elemento: D.describe(n), _el: n });
    });
    Array.prototype.forEach.call(document.querySelectorAll("input, select, textarea"), function (n) {
      if (!visible(n) || /^(hidden|submit|button|reset|image)$/.test(n.type)) return;
      var labelled = n.getAttribute("aria-label") || n.getAttribute("aria-labelledby") || n.closest("label") ||
                     (n.id && document.querySelector('label[for="' + n.id + '"]')) || n.getAttribute("title");
      if (!labelled) out.push({ problema: n.placeholder ? "Campo con solo placeholder" : "Campo sin etiqueta", elemento: D.describe(n) + (n.name ? " [name=" + n.name + "]" : ""), _el: n });
    });
    var ids = {};
    Array.prototype.forEach.call(document.querySelectorAll("[id]"), function (n) {
      if (D.panel && D.panel.contains(n)) return;
      if (ids[n.id]) out.push({ problema: "id repetido", elemento: "#" + n.id, _el: n });
      ids[n.id] = true;
    });
    return out.concat(contrastIssues());
  }
  function a11yTab() {
    var issues = a11yIssues();
    var box = D.el("div");
    box.appendChild(D.el("p", "sw-dev-note", issues.length ? issues.length + " avisos (lo básico; no sustituye a una revisión) · pasa el ratón para verlos, pulsa para ir" : "Nada que avisar en lo básico (nombres de botones y enlaces, alt de las imágenes, etiquetas de los campos, ids repetidos, contraste)."));
    var bar = D.el("div", "sw-dev-bar");
    bar.appendChild(D.button("Contraste en claro y en oscuro", checkBothThemes));
    bar.appendChild(D.el("span", "sw-dev-note", "El contraste de cada texto con su fondo (WCAG AA: 4.5:1, o 3:1 en letra grande); con fondo de imagen o degradado no se mide."));
    box.appendChild(bar);
    if (contrastBoth) {
      D.section(box, "Contraste en los dos temas (" + contrastBoth.length + ")", contrastBoth.map(function (i) {
        return { tema: i.tema, problema: i.problema, elemento: i.elemento, _warn: true };
      }));
    }
    if (issues.length) box.appendChild(D.table(issues.map(function (i) {
      return { problema: i.problema, elemento: i.elemento, _warn: true, _targets: function () { return [i._el]; } };
    })));
    return box;
  }

  // ------------------------------------------------------------------ ¿de qué plantilla sale este elemento?
  // Las marcas que deja el servidor en desarrollo (web/devtools/): <!--sw-tpl nombre--> … <!--/sw-tpl nombre-->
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
    if (prev) out["Hasta el anterior (" + D.describe(prev) + ")"] = gapTo(r, prev).text;
    if (next) out["Hasta el siguiente (" + D.describe(next) + ")"] = gapTo(r, next).text;
    var parent = n.parentElement;
    if (parent && parent !== document.body) {
      var pcs = getComputedStyle(parent), pr = parent.getBoundingClientRect();
      var pp = sides(pcs, "padding"), pb = sides(pcs, "border", "Width");
      var inner = { top: pr.top + pb[0] + pp[0], right: pr.right - pb[1] - pp[1], bottom: pr.bottom - pb[2] - pp[2], left: pr.left + pb[3] + pp[3] };
      out["Dentro de su padre (" + D.describe(parent) + ")"] = "arriba " + px(r.top - inner.top) + " · derecha " + px(inner.right - r.right) +
        " · abajo " + px(inner.bottom - r.bottom) + " · izquierda " + px(r.left - inner.left);
    }
    return out;
  }
  function box(cls, left, top, width, height, text) {
    var d = D.el("div", cls, text || "");
    d.style.left = left + "px";
    d.style.top = top + "px";
    d.style.width = Math.max(0, width) + "px";
    d.style.height = Math.max(0, height) + "px";
    return d;
  }
  function drawMeasures() {
    if (measureLayer) measureLayer.remove();
    measureLayer = null;
    if (!(measuring && D.picked && D.picked.isConnected) && !gridOn) return;
    measureLayer = D.el("div", "sw-dev-measure");
    if (gridOn) measureLayer.appendChild(D.el("div", "sw-dev-grid"));
    if (measuring && D.picked && D.picked.isConnected) {
      var n = D.picked, cs = getComputedStyle(n), r = n.getBoundingClientRect();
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
                   elemento: D.describe(n) + " «" + (text.length > 40 ? text.slice(0, 40) + "…" : text) + "»", _el: n,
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
    D.renderPanel();
  }

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { a11yIssues, a11yTab, contrastNow, matchingRules, measures, startPick, stylesTab, templatesOf,
    textTargets, textsTab, untranslated });
})();
