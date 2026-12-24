// Seguridad → Vulnerabilidades, la vista Diagrama: todas las dependencias desde StorageWeb, con zoom, recolocar,
// plegar, esconder orígenes, ampliar y los filtros. Va después de admin/advisories/graph.js: lo compartido, por
// window.SW.advisories (A).
(function () {
  "use strict";
  var A = window.SW.advisories;

  // ------------------------------------------------------------------ 4 · El diagrama completo (vista Diagrama)
  // Todas desde StorageWeb (y las herramientas de desarrollo, y las que nadie pide): cada biblioteca en la columna de
  // su camino más largo desde su origen (las flechas siempre van hacia la derecha), ordenadas para cruzar poco. Las
  // ramas que llevan a una con versión nueva o vulnerabilidades, de su color; al pasar por una, solo sus flechas;
  // al pulsarla, su diagrama
  // Separaciones: en horizontal, entre columnas (COL) y cajas (GAP); en vertical, entre filas (ROW) y cajas (SIDE)
  var FULL_W = 150, FULL_H = 40, FULL_COL_GAP = 90, FULL_GAP = 16, FULL_ROW_GAP = 80, FULL_SIDE_GAP = 22;
  var FOLD_W = 24;         // el botón de plegar, a la derecha de la caja
  // Lo peor que cuelga, para el color de las flechas: lista (verde) < esperando o sin saberlo (ámbar) < vulnerabilidades
  var WORSE = { ok: 0, ready: 1, wait: 2, behind: 2, bad: 3 };
  var WORST_NAMES = ["ok", "ready", "wait", "bad"];
  // De qué origen cuelga directamente una biblioteca: StorageWeb, las herramientas, «nadie» (no la pide ninguna) o
  // ninguno (la pide otra)
  function rootOf(data, key) {
    var n = data.nodes[key];
    return A.ROOTS[n.group] || (!(n.parents || []).filter(function (p) { return data.nodes[p]; }).length ? "@nobody" : null);
  }

  // ``only``: las que se dibujan (las filtradas y lo que lleva a ellas); sin él, todas. ``hidden``: los orígenes que
  // no se dibujan (lo suyo, si se llega por otro lado, sí). ``vertical``: de arriba abajo
  // El zoom del diagrama completo (CSS ``zoom``: el lienzo ocupa lo que se ve, así que se desplaza bien): de un
  // paso a otro con − y +, con Ctrl + rueda, «100 %» o que quepa entero. Se recuerda en el navegador
  var ZOOM_KEY = "sw.advisories.diagram.zoom";
  // El sitio vacío alrededor del diagrama, en puntos del lienzo, para poder arrastrarlo hacia cualquier lado aunque quepa
  // entero (y centrarlo): como poco STAGE y, alejado, lo que se ve entero (stageFor)
  var STAGE = 600;
  function marginOf(wrap) { return parseFloat(wrap.style.marginLeft) || STAGE; }
  function stageFor(scroll, z) {
    return Math.max(STAGE, Math.ceil(Math.max(scroll.clientWidth, scroll.clientHeight) / z));
  }
  // Lo que ocupan las cajas (puede haber alguna en el sitio de alrededor), en puntos del lienzo
  function drawnBounds(wrap) {
    var b = null;
    wrap.querySelectorAll(".adv-gnode").forEach(function (n) {
      var x = parseFloat(n.style.left) || 0, y = parseFloat(n.style.top) || 0;
      var w = parseFloat(n.style.width) || 0, h = parseFloat(n.style.height) || 0;
      if (!b) b = { x1: x, y1: y, x2: x + w, y2: y + h };
      else { b.x1 = Math.min(b.x1, x); b.y1 = Math.min(b.y1, y); b.x2 = Math.max(b.x2, x + w); b.y2 = Math.max(b.y2, y + h); }
    });
    return b || { x1: 0, y1: 0, x2: 0, y2: 0 };
  }
  // El dibujo, en el centro de lo que se ve (sin cambiar el zoom)
  function centerView(box) {
    var scroll = box.querySelector(".adv-full-scroll");
    var wrap = scroll && scroll.querySelector(".adv-full-canvas");
    if (!wrap) return;
    var z = parseFloat(wrap.style.zoom) || 1, m = marginOf(wrap), b = drawnBounds(wrap);
    scroll.scrollLeft = (m + (b.x1 + b.x2) / 2) * z - scroll.clientWidth / 2;
    scroll.scrollTop = (m + (b.y1 + b.y2) / 2) * z - scroll.clientHeight / 2;
  }
  var ZOOMS = [0.25, 0.33, 0.5, 0.67, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 2];
  function zoomOf() {
    var z = parseFloat(window.SW.store(ZOOM_KEY));
    return z >= ZOOMS[0] && z <= ZOOMS[ZOOMS.length - 1] ? z : 1;
  }
  function zoomText(z) {
    try { return new Intl.NumberFormat(document.documentElement.lang || undefined, { style: "percent" }).format(z); }
    catch (err) { return Math.round(z * 100) + " %"; }
  }
  // Pone el zoom ``z`` y deja quieto el punto ``at`` ({x, y} en la caja que se desplaza; de serie, el centro)
  function setZoom(box, z, at) {
    z = Math.min(ZOOMS[ZOOMS.length - 1], Math.max(ZOOMS[0], Math.round(z * 100) / 100));
    window.SW.store(ZOOM_KEY, z === 1 ? null : String(z));
    var label = box.querySelector("[data-adv-zoom=reset]");
    if (label) label.textContent = zoomText(z);
    var scroll = box.querySelector(".adv-full-scroll");
    var wrap = scroll && scroll.querySelector(".adv-full-canvas");
    if (!wrap) return;
    var old = parseFloat(wrap.style.zoom) || 1, oldM = marginOf(wrap);
    at = at || { x: scroll.clientWidth / 2, y: scroll.clientHeight / 2 };
    // El punto del dibujo bajo ``at`` (sin el sitio de alrededor, que cambia con el zoom)
    var px = (scroll.scrollLeft + at.x) / old - oldM, py = (scroll.scrollTop + at.y) / old - oldM;
    var m = stageFor(scroll, z);
    wrap.style.zoom = String(z);
    wrap.style.margin = m + "px";
    scroll.scrollLeft = (px + m) * z - at.x;
    scroll.scrollTop = (py + m) * z - at.y;
  }
  function stepZoom(box, dir, at) {
    var z = zoomOf();
    var next = dir > 0 ? ZOOMS.filter(function (s) { return s > z + 0.001; })[0]
                       : ZOOMS.filter(function (s) { return s < z - 0.001; }).pop();
    if (next) setZoom(box, next, at);
  }
  function zoomScrollOf(box) { return box.querySelector(".adv-full-scroll"); }
  // Que quepa entero en lo que se ve (sin agrandarlo más de ``most``: de serie, 100 %), en el centro
  function fitZoom(box, most) {
    var scroll = box.querySelector(".adv-full-scroll");
    var wrap = scroll && scroll.querySelector(".adv-full-canvas");
    if (!wrap) return;
    var b = drawnBounds(wrap);
    var z = Math.min(most || 1, (scroll.clientWidth - 32) / Math.max(1, b.x2 - b.x1), (scroll.clientHeight - 32) / Math.max(1, b.y2 - b.y1));
    setZoom(box, Math.max(ZOOMS[0], Math.floor(z * 100) / 100));
    centerView(box);
  }
  // Recolocar: cada caja en su sitio de serie, separando columnas y cajas para llenar lo que se ve ahora con el zoom
  // que hay (ampliado, la ventana entera; al 50 %, el doble de lienzo), sin cambiar el zoom, y en el centro. Primero
  // se dibuja junto para medir; luego, lo que falta para llenar la zona se reparte entre los huecos de los dos
  // sentidos (si junto ya no cabe, se queda junto: para verlo entero, «Encajar»)
  var SPREAD_MAX = { x: 1200, y: 400 };
  var RELAYOUT_FILL = 0.94;   // lo que se llena de la zona (un poco de margen alrededor)
  function relayout(box) {
    var vert = vertical();
    window.SW.store(POS_KEY + (vert ? "v" : "h"), null);
    window.SW.store(SPREAD_KEY + (vert ? "v" : "h"), null);
    box.removeAttribute("data-drawn");
    A.applyFilters();                                     // junto, como de serie
    var scroll = box.querySelector(".adv-full-scroll");
    var wrap = scroll && scroll.querySelector(".adv-full-canvas");
    if (!wrap) return;
    var b = drawnBounds(wrap), w = b.x2 - b.x1, h = b.y2 - b.y1;
    var area = { w: scroll.clientWidth - 40, h: scroll.clientHeight - 40 };
    if (w <= 0 || h <= 0 || area.w <= 0 || area.h <= 0) return;
    // Cuántos huecos hay a lo ancho y a lo alto: niveles (columnas; en vertical, filas) y cajas del nivel más lleno
    var xs = {}, ys = {};
    wrap.querySelectorAll(".adv-gnode").forEach(function (n) {
      xs[n.style.left] = (xs[n.style.left] || 0) + 1;
      ys[n.style.top] = (ys[n.style.top] || 0) + 1;
    });
    function most(o) { return Math.max.apply(null, Object.keys(o).map(function (k) { return o[k]; }).concat([1])); }
    var gapsX = vert ? most(ys) - 1 : Object.keys(xs).length - 1;
    var gapsY = vert ? Object.keys(ys).length - 1 : most(xs) - 1;
    // La zona, en puntos del lienzo con el zoom que hay
    var z = parseFloat(wrap.style.zoom) || zoomOf();
    var target = { w: area.w / z * RELAYOUT_FILL, h: area.h / z * RELAYOUT_FILL };
    var extra = { x: gapsX > 0 ? Math.max(0, Math.min(SPREAD_MAX.x, (target.w - w) / gapsX)) : 0,
                  y: gapsY > 0 ? Math.max(0, Math.min(SPREAD_MAX.y, (target.h - h) / gapsY)) : 0 };
    window.SW.store(SPREAD_KEY + (vert ? "v" : "h"), JSON.stringify({ x: Math.round(extra.x), y: Math.round(extra.y) }));
    box.removeAttribute("data-drawn");
    A.applyFilters();
    centerView(box);
  }

  // Lo que se ve, con el dibujo arriba a la izquierda (como al llegar). Si la caja aún no se ve (se está montando la
  // página), en cuanto tenga tamaño
  function toOrigin(scroll, tries) {
    var wrap = scroll.querySelector(".adv-full-canvas");
    if (!wrap) return;
    var z = parseFloat(wrap.style.zoom) || 1;
    // Desde la caja de más arriba y más a la izquierda (alguna puede estar en el sitio de alrededor)
    var minX = 0, minY = 0;
    wrap.querySelectorAll(".adv-gnode").forEach(function (n) {
      minX = Math.min(minX, parseFloat(n.style.left) || 0);
      minY = Math.min(minY, parseFloat(n.style.top) || 0);
    });
    // Con sitio arriba para los controles que flotan encima (no tapan la primera caja)
    var m = marginOf(wrap);
    var x = Math.max(0, (m + minX) * z - 16), y = Math.max(0, (m + minY) * z - 56);
    scroll.scrollLeft = x;
    scroll.scrollTop = y;
    var off = Math.abs(scroll.scrollLeft - x) > 2 || Math.abs(scroll.scrollTop - y) > 2;
    if ((!scroll.clientWidth || off) && (tries || 0) < 30) {
      window.requestAnimationFrame(function () { if (scroll.isConnected) toOrigin(scroll, (tries || 0) + 1); });
    }
  }

  // Lo que se separan de más columnas y cajas (``x`` a lo ancho, ``y`` a lo alto) para llenar lo que se ve:
  // «Recolocar» lo calcula (relayout); se recuerda por orientación
  var SPREAD_KEY = "sw.advisories.diagram.spread.";
  var spread = { x: 0, y: 0 };
  function loadSpread(vert) {
    try {
      var got = JSON.parse(window.SW.store(SPREAD_KEY + (vert ? "v" : "h")) || "{}") || {};
      spread = { x: Math.max(0, +got.x || 0), y: Math.max(0, +got.y || 0) };
    } catch (err) { spread = { x: 0, y: 0 }; }
  }

  function renderFull(data, onPick, only, hidden, vertical) {
    loadSpread(vertical);
    hidden = hidden || [];
    var saved = savedPositions(vertical);
    var t = window.SW.t;
    var nodes = {}, keys = Object.keys(data.nodes).filter(function (k) { return !only || only[k]; });
    keys.forEach(function (k) { nodes[k] = data.nodes[k]; });
    var depth = {}, edges = [], roots = {};
    keys.forEach(function (k) {
      var n = nodes[k];
      var root = rootOf(data, k);
      if (root && hidden.indexOf(root) < 0) { roots[root] = true; edges.push([root, k]); depth[k] = 1; }
      (n.parents || []).forEach(function (p) { if (nodes[p]) edges.push([p, k]); });
    });
    for (var round = 0; round < keys.length; round++) {         // el camino más largo (sin dar vueltas: como mucho n)
      var changed = false;
      edges.forEach(function (e) {
        if (!nodes[e[0]] || depth[e[0]] === undefined) return;
        var d = depth[e[0]] + 1;
        if ((depth[e[1]] === undefined || depth[e[1]] < d) && d <= keys.length) { depth[e[1]] = d; changed = true; }
      });
      if (!changed) break;
    }
    var cols = [Object.keys(roots).sort()];
    keys.forEach(function (k) { var d = depth[k] || 1; (cols[d] = cols[d] || []).push(k); });
    for (var c = 0; c < cols.length; c++) cols[c] = cols[c] || [];
    function name(k) { return nodes[k] ? nodes[k].name.toLowerCase() : k; }
    cols.forEach(function (col) { col.sort(function (a, b) { return name(a) < name(b) ? -1 : 1; }); });
    // Ordenar cada columna por la altura media de quien la pide (unas pasadas): menos cruces
    var parentsOf = {};
    edges.forEach(function (e) { (parentsOf[e[1]] = parentsOf[e[1]] || []).push(e[0]); });
    for (var pass = 0; pass < 4; pass++) {
      var index = {};
      cols.forEach(function (col) { col.forEach(function (k, i) { index[k] = i; }); });
      for (var ci = 1; ci < cols.length; ci++) {
        var mean = {};
        cols[ci].forEach(function (k) {
          var ps = (parentsOf[k] || []).filter(function (p) { return index[p] !== undefined; });
          mean[k] = ps.length ? ps.reduce(function (sum, p) { return sum + index[p]; }, 0) / ps.length : index[k];
        });
        cols[ci].sort(function (a, b) { return mean[a] - mean[b] || (name(a) < name(b) ? -1 : 1); });
        cols[ci].forEach(function (k, i) { index[k] = i; });
      }
    }
    // Lo peor que cuelga de cada una (ella incluida): el color de las flechas que llevan a ella
    var worst = {};
    function worstOf(k, seen) {
      if (worst[k] !== undefined) return worst[k];
      if (seen[k]) return 0;
      seen[k] = true;
      var w = WORSE[A.markOf(nodes[k])] || 0;
      (nodes[k].children || []).forEach(function (c) { if (nodes[c]) w = Math.max(w, worstOf(c, seen)); });   // de las dibujadas
      worst[k] = w;
      return w;
    }
    keys.forEach(function (k) { worstOf(k, {}); });
    var wrap = window.SW.el("div", "adv-graph-canvas adv-full-canvas");
    var svg = document.createElementNS(A.SVG_NS, "svg");
    svg.setAttribute("class", "adv-graph-edges");
    wrap.appendChild(svg);
    var geo = {};
    var labels = { "@storageweb": "StorageWeb", "@tools": t("To develop"), "@nobody": t("Nobody asks for them") };
    var x = 0, y = 0;
    // Cada nivel (columna; en vertical, fila), centrado respecto al más largo: StorageWeb, en medio y no en una
    // esquina con todo lo demás colgando hacia un lado
    var allWidths = cols.map(function (col) {
      return col.map(function (k) { return A.nodeWidth(data, k, labels[k], FULL_W) + FOLD_W; });
    });
    var lengths = cols.map(function (col, ci) {
      if (!vertical) return col.length * (FULL_H + FULL_GAP + spread.y) - (FULL_GAP + spread.y);
      return allWidths[ci].reduce(function (sum, w) { return sum + w; }, 0) + (col.length - 1) * (FULL_SIDE_GAP + spread.x);
    });
    var longest = Math.max.apply(null, lengths.concat([0]));
    cols.forEach(function (col, ci) {
      var widths = allWidths[ci];
      var colW = Math.max.apply(null, widths.concat([FULL_W]));
      var shift = Math.round((longest - lengths[ci]) / 2);
      var along = shift;                                // en vertical, lo que lleva ocupado la fila
      col.forEach(function (k, i) {
        geo[k] = vertical ? { x: along, y: y, w: widths[i], h: FULL_H }
                          : { x: x, y: shift + i * (FULL_H + FULL_GAP + spread.y), w: colW, h: FULL_H };
        along += widths[i] + FULL_SIDE_GAP + spread.x;
        if (saved[k]) { geo[k].x = saved[k][0]; geo[k].y = saved[k][1]; }   // donde se dejó
        var box = A.graphNode(data, k, geo[k], { onPick: onPick, label: labels[k] });
        // Plegar lo que cuelga (lo dibujado); si el filtro deja fuera todo lo suyo, «…»: hay más que no se ve
        var all = nodes[k] ? (nodes[k].children || []).filter(function (c) { return data.nodes[c]; }).length : 0;
        var drawn = nodes[k] ? (nodes[k].children || []).filter(function (c) { return nodes[c]; }).length : 0;
        if (all && (drawn || collapsed[k])) {
          var fold = window.SW.el("span", "adv-gnode-fold" + (collapsed[k] ? " is-folded" : ""), collapsed[k] ? "+" + all : "−");
          fold.setAttribute("data-adv-fold", k);
          fold.setAttribute("role", "button");
          fold.tabIndex = 0;
          fold.title = collapsed[k] ? t("Expand its dependencies (%(num)s)", { num: all }) : t("Collapse its dependencies");
          fold.setAttribute("aria-label", fold.title);
          box.appendChild(fold);
        } else if (all) {
          var more = window.SW.el("span", "adv-gnode-more", "…");
          more.title = t("%(num)s more dependencies, not shown with this filter", { num: all });
          box.appendChild(more);
        }
        if (nodes[k]) {
          box.setAttribute("data-fold", window.SW.fold(nodes[k].name));
          box.setAttribute("data-state", nodes[k].state);
          box.setAttribute("data-worst", WORST_NAMES[worst[k]]);
        }
        wrap.appendChild(box);
      });
      x += colW + FULL_COL_GAP + spread.x;
      y += FULL_H + FULL_ROW_GAP + spread.y;
    });
    A.fitCanvas(wrap, svg, geo);
    edges.forEach(function (e) {
      var w = worst[e[1]];
      A.graphEdge(svg, data, e, geo, w ? "is-" + WORST_NAMES[w] : "", vertical);
    });
    A.movable(wrap, svg, geo, vertical, function (key, g) {
      var all = savedPositions(vertical);
      all[key] = [Math.round(g.x), Math.round(g.y)];
      window.SW.store(POS_KEY + (vertical ? "v" : "h"), JSON.stringify(all));
    });
    // Al pasar por una: sus flechas y las de quien la pide y lo que pide, el resto apagado
    wrap.addEventListener("mouseover", function (e) {
      var box = e.target.closest(".adv-gnode");
      wrap.classList.toggle("is-tracing", !!box);
      svg.querySelectorAll("path.is-traced").forEach(function (p) { p.classList.remove("is-traced"); });
      if (!box) return;
      var key = box.getAttribute("data-key");
      svg.querySelectorAll('path[data-from="' + key + '"], path[data-to="' + key + '"]').forEach(function (p) {
        p.classList.add("is-traced");
      });
    });
    wrap.addEventListener("mouseleave", function () { wrap.classList.remove("is-tracing"); });
    wrap.style.zoom = String(zoomOf());                 // el zoom elegido (se recuerda)
    wrap.style.margin = STAGE + "px";                   // sitio alrededor (stageFor lo ajusta a lo que se ve)
    return wrap;
  }

  // Lo que se esconde del diagrama completo: lo de StorageWeb, lo de desarrollar (@tools) o lo que nadie pide (@nobody);
  // se recuerda
  var HIDE_KEY = "sw.advisories.diagram.hide";
  var HIDEABLE = ["@storageweb", "@tools", "@nobody"];
  var DIR_KEY = "sw.advisories.diagram.dir";         // «v»: de arriba abajo; si no, de izquierda a derecha
  // Dónde se dejó cada caja al moverla (por orientación: ``…pos.h`` / ``…pos.v``); «Recolocar» lo olvida
  var POS_KEY = "sw.advisories.diagram.pos.";
  function savedPositions(vert) {
    try { return JSON.parse(window.SW.store(POS_KEY + (vert ? "v" : "h")) || "{}") || {}; } catch (err) { return {}; }
  }
  function vertical() { return window.SW.store(DIR_KEY) === "v"; }
  // El diagrama ocupa lo que queda de ventana hacia abajo (con sitio para su leyenda)
  // Debajo: ampliado, su leyenda (dentro de la caja) y el margen de la ventana; si no, la nota del pie de la página (con
  // la leyenda) y su separación. En una pestaña escondida no se mide (se vuelve a medir al abrirla)
  function fillHeight(box) {
    var scroll = box.querySelector(".adv-full-scroll");
    if (!scroll || box.classList.contains("is-empty") || !scroll.getClientRects().length) return;
    var below;
    if (box.classList.contains("is-max")) {
      var inside = box.querySelector(":scope > .adv-graph-legend");
      below = (inside ? inside.offsetHeight + 12 : 0) + 18;
    } else {
      var slot = document.querySelector("[data-adv-legend-slot]");
      var note = slot && slot.closest(".foot-note");
      below = (note ? note.offsetHeight + 16 : 0) + 16;
    }
    scroll.style.height = Math.max(320, window.innerHeight - scroll.getBoundingClientRect().top - below) + "px";
  }
  // Ampliado: el diagrama ocupa toda la ventana, por encima de los menús y del resto (sin pantalla completa del
  // navegador); el mismo botón o Esc lo devuelven
  function setMax(box, on) {
    var t = window.SW.t;
    box.classList.toggle("is-max", on);
    document.documentElement.classList.toggle("adv-max-open", on);
    // La leyenda: ampliado, dentro (la nota del pie de la página no se ve); al reducir, de vuelta a la nota
    var slot = document.querySelector("[data-adv-legend-slot]");
    var legend = (slot && slot.querySelector(".adv-graph-legend")) || box.querySelector(":scope > .adv-graph-legend");
    if (legend && slot) (on ? box : slot).appendChild(legend);
    var b = box.querySelector("[data-adv-max]");
    if (b) {
      b.textContent = "";
      b.appendChild(window.SW.icon(on ? "minimize" : "maximize", "icon-sm"));
      b.appendChild(document.createTextNode(on ? t("Reduce") : t("Enlarge")));
      b.setAttribute("aria-pressed", on ? "true" : "false");
    }
    fillHeight(box);
    setZoom(box, zoomOf());                             // el sitio de alrededor, a la medida nueva
  }
  var collapsed = {};      // las cajas plegadas del diagrama completo (mientras dura la página)
  function hiddenRoots() {
    return String(window.SW.store(HIDE_KEY) || "").split(",").filter(function (r) { return HIDEABLE.indexOf(r) >= 0; });
  }

  // Los filtros en el diagrama completo: con «Todas», todas; si no, solo las que tienen lo filtrado (versión nueva,
  // vulnerabilidades) y lo que lleva a ellas desde StorageWeb, dibujado de nuevo. El buscador marca la buscada (y la
  // pone a la vista) y apaga las demás. Devuelve cuántas de lo filtrado se ven
  function filterFull(box, on) {
    var data = A.graphData();
    var scroll = box.querySelector(".adv-full-scroll");
    var find = document.querySelector("[data-adv-find]");
    var q = find ? window.SW.fold(find.value.trim()) : "";
    var wanted = A.withUnknown(on);
    function wantedNode(n) { return wanted.some(function (f) { return A.hasFilter(n, f); }); }
    // Lo que cuelga de los orígenes que se enseñan (sin las de desarrollar o las que nadie pide, si se esconden)
    var hidden = hiddenRoots();
    var folded = Object.keys(collapsed).filter(function (k) { return data.nodes[k]; }).sort();
    var reach = null;
    if (hidden.length || folded.length) {
      reach = {};
      var down = Object.keys(data.nodes).filter(function (k) {
        var root = rootOf(data, k);
        return root && hidden.indexOf(root) < 0;
      });
      while (down.length) {
        var d = down.pop();
        if (reach[d]) continue;
        reach[d] = true;
        if (collapsed[d]) continue;                     // plegada: lo suyo no (si no se llega por otro lado)
        (data.nodes[d].children || []).forEach(function (c) { if (data.nodes[c] && !reach[c]) down.push(c); });
      }
    }
    var only = reach;
    if (wanted.length) {
      only = {};
      var climb = Object.keys(data.nodes).filter(function (k) {
        return wantedNode(data.nodes[k]) && (!reach || reach[k]);
      });
      while (climb.length) {
        var k = climb.pop();
        if (only[k]) continue;
        only[k] = true;
        (data.nodes[k].parents || []).forEach(function (p) {
          if (data.nodes[p] && !only[p] && (!reach || reach[p])) climb.push(p);
        });
      }
    }
    var drawn = wanted.slice().sort().join(",") + "|" + hidden.sort().join(",") + "|" + folded.join(",") + "|" + vertical();
    if (box.getAttribute("data-drawn") !== drawn) {      // otro filtro: otro dibujo (el buscador no lo cambia)
      var left = scroll.scrollLeft, top = scroll.scrollTop;
      var before = !!scroll.querySelector(".adv-full-canvas");
      var oldM = before ? marginOf(scroll.querySelector(".adv-full-canvas")) : 0;
      scroll.textContent = "";
      if (!only || Object.keys(only).length) {
        var drawnWrap = renderFull(data, function (key) { A.openDiagram(key); }, only, hidden, vertical());
        drawnWrap.style.margin = (before ? oldM : stageFor(scroll, zoomOf())) + "px";   // el mismo sitio alrededor
        scroll.appendChild(drawnWrap);
      }
      if (before) {
        scroll.scrollLeft = left;
        scroll.scrollTop = top;
      } else {
        box.setAttribute("data-origin", "");              // la primera vez: el dibujo arriba a la izquierda (abajo,
      }                                                    // con la altura ya puesta)
      box.setAttribute("data-drawn", drawn);
    }
    var shown = 0, first = null;
    box.querySelectorAll(".adv-gnode[data-fold]").forEach(function (node) {
      var found = !!q && node.getAttribute("data-fold").indexOf(q) >= 0;
      node.classList.toggle("is-found", found);
      node.classList.toggle("is-dim", !!q && !found);
      var n = data.nodes[node.getAttribute("data-key")];
      var mine = !wanted.length || (!!n && wantedNode(n));
      if (mine && (!q || found)) shown += 1;
      if (found && !first) first = node;
    });
    box.querySelectorAll("path[data-to]").forEach(function (p) {
      var to = box.querySelector('.adv-gnode[data-key="' + p.getAttribute("data-to") + '"]');
      p.classList.toggle("is-dim", !!q && !(to && to.classList.contains("is-found")));
    });
    if (first) first.scrollIntoView({ block: "nearest", inline: "center" });
    // Sin nada que dibujar: sin el dibujo (los controles se quedan). Si es por «Mostrar», lo dice aquí y no el aviso
    // de los filtros
    var byShow = !!reach && !Object.keys(reach).length;
    box.classList.toggle("is-empty", !shown);
    box.classList.toggle("is-empty-show", byShow);
    // Sin nada por los filtros: fuera, el aviso de la página ocupa su sitio (la caja se esconde); ampliado, aquí
    var none = box.querySelector(".adv-full-none");
    if (none) none.hidden = !!shown || byShow;
    fillHeight(box);
    if (box.hasAttribute("data-origin")) {
      box.removeAttribute("data-origin");
      toOrigin(scroll);
    }
    return byShow ? 1 : shown;
  }

  // Lo de aquí que usan los otros archivos (por A, al llamarlo): antes del componente, que se prepara al registrarse
  // y filtra (applyFilters → A.filterFull); son funciones, ya existen aquí
  Object.assign(A, { filterFull, marginOf });

  // (Al final: al prepararse dibuja, y usa todo lo de arriba)
  // La vista Diagrama: se dibuja al llegar (applyFilters → filterFull, con los filtros de ahora); «Mostrar:» esconde
  // las de desarrollar o las que nadie pide
  window.SW.component("[data-adv-full]", function (box, scope) {
    if (!A.graphData() || !box.querySelector(".adv-full-scroll")) return;
    function paintOptions() {
      var hidden = hiddenRoots();
      box.querySelectorAll("[data-adv-show]").forEach(function (b) {
        b.setAttribute("aria-pressed", hidden.indexOf(b.getAttribute("data-adv-show")) < 0 ? "true" : "false");
      });
      // El resumen del desplegable: lo que se enseña
      var sum = box.querySelector("[data-adv-show-sum]");
      if (sum) {
        var names = Array.prototype.filter.call(box.querySelectorAll("[data-adv-show]"), function (b) {
          return hidden.indexOf(b.getAttribute("data-adv-show")) < 0;
        }).map(function (b) { return b.textContent.trim(); });
        sum.textContent = !names.length ? "—" : !hidden.length ? window.SW.t("everything") : names.join(", ");
      }
      box.querySelectorAll("[data-adv-dir]").forEach(function (b) {
        var on = (b.getAttribute("data-adv-dir") === "v") === vertical();
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }
    paintOptions();
    scope.on(box, "click", function (e) {
      var show = e.target.closest("[data-adv-show]");
      var dir = e.target.closest("[data-adv-dir]");
      if (e.target.closest("[data-adv-max]")) { setMax(box, !box.classList.contains("is-max")); return; }
      var zoom = e.target.closest("[data-adv-zoom]");
      if (zoom) {
        var how = zoom.getAttribute("data-adv-zoom");
        if (how === "in" || how === "out") stepZoom(box, how === "in" ? 1 : -1);
        else if (how === "fit") fitZoom(box);
        else setZoom(box, 1);
        return;
      }
      if (e.target.closest("[data-adv-reset-pos]")) { relayout(box); return; }
      if (e.target.closest("[data-adv-center]")) { centerView(box); return; }
      if (show) {
        var key = show.getAttribute("data-adv-show");
        var off = hiddenRoots().filter(function (r) { return r !== key; });
        if (show.getAttribute("aria-pressed") === "true") off.push(key);
        window.SW.store(HIDE_KEY, off.length ? off.join(",") : null);
      } else if (dir) {
        window.SW.store(DIR_KEY, dir.getAttribute("data-adv-dir") === "v" ? "v" : null);
      } else {
        return;
      }
      paintOptions();
      A.applyFilters();
    });
    scope.on(window, "resize", function () { fillHeight(box); setZoom(box, zoomOf()); });
    // Al abrir su pestaña (Bibliotecas) o volver a la página: medir otra vez, con lo de arriba ya en su sitio
    scope.on(document, "click", function (e) {
      if (e.target.closest(".js-tabs > .tabs .tab")) window.requestAnimationFrame(function () { fillHeight(box); });
    });
    window.requestAnimationFrame(function () { fillHeight(box); });
    // Arrastrar el sitio vacío de alrededor (fuera del lienzo, que ya lo hace él: movable) mueve el dibujo
    var pan = null;
    scope.on(zoomScrollOf(box), "pointerdown", function (e) {
      if (e.button !== 0 || e.target !== e.currentTarget) return;
      pan = { x: e.clientX, y: e.clientY, left: e.currentTarget.scrollLeft, top: e.currentTarget.scrollTop };
      try { e.currentTarget.setPointerCapture(e.pointerId); } catch (err) { /* sin captura */ }
      e.currentTarget.classList.add("is-panning");
    });
    scope.on(zoomScrollOf(box), "pointermove", function (e) {
      if (!pan) return;
      e.currentTarget.scrollLeft = pan.left - (e.clientX - pan.x);
      e.currentTarget.scrollTop = pan.top - (e.clientY - pan.y);
    });
    ["pointerup", "pointercancel"].forEach(function (type) {
      scope.on(zoomScrollOf(box), type, function (e) { pan = null; e.currentTarget.classList.remove("is-panning"); });
    });
    // Ctrl + rueda: acercar o alejar alrededor del ratón (sin Ctrl, la rueda desplaza como siempre)
    var zoomScroll = box.querySelector(".adv-full-scroll");
    var zoomLabel = box.querySelector("[data-adv-zoom=reset]");
    if (zoomLabel) zoomLabel.textContent = zoomText(zoomOf());
    scope.on(zoomScroll, "wheel", function (e) {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      var r = zoomScroll.getBoundingClientRect();
      stepZoom(box, e.deltaY < 0 ? 1 : -1, { x: e.clientX - r.left, y: e.clientY - r.top });
    }, { passive: false });
    scope.on(document, "keydown", function (e) {
      if (e.key === "Escape" && box.classList.contains("is-max") && !document.querySelector("dialog[open]")) setMax(box, false);
    });
    scope.later(function () { document.documentElement.classList.remove("adv-max-open"); });
    // Plegar o desplegar una caja (su botón, dentro de ella: antes de que la caja lo tome por un clic) y todas
    scope.on(box, "click", function (e) {
      var toggle = e.target.closest("[data-adv-fold]");
      var all = e.target.closest("[data-adv-fold-all]");
      if (!toggle && !all) return;
      e.preventDefault();
      e.stopPropagation();
      if (toggle) {
        var key = toggle.getAttribute("data-adv-fold");
        if (collapsed[key]) delete collapsed[key]; else collapsed[key] = true;
      } else if (all.getAttribute("data-adv-fold-all") === "expand") {
        collapsed = {};
      } else {
        var data = A.graphData();
        collapsed = {};
        Object.keys(data.nodes).forEach(function (k) {
          if ((data.nodes[k].children || []).some(function (c) { return data.nodes[c]; })) collapsed[k] = true;
        });
      }
      A.applyFilters();
    }, true);
    scope.on(box, "keydown", function (e) {
      if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-adv-fold]")) { e.preventDefault(); e.target.click(); }
    });
    // Vacío por «Mostrar» (todo apagado): lo dice en medio del dibujo, con «Mostrar» a mano para volver a encender algo
    var stage = box.querySelector(".adv-full-stage") || box;
    stage.appendChild(window.SW.el("p", "adv-full-empty", window.SW.t("Nothing to show: turn something on in «Show».")));
    // La leyenda, en la nota del pie de la página (con lo demás que hay que saber); si no está, debajo del dibujo
    var slot = document.querySelector("[data-adv-legend-slot]");
    (slot || box).appendChild(A.graphLegend(window.SW.t("Click one to see its diagram")));
    box.setAttribute("data-adv-ready", "");            // preparado: applyFilters ya puede dibujarlo
    A.applyFilters();
  });

})();
