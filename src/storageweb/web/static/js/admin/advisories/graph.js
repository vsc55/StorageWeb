// Seguridad → Vulnerabilidades: las piezas del dibujo de dependencias (cajas, flechas, mover, la leyenda) y el
// diagrama de una biblioteca en su modal, con sus vulnerabilidades encima. Va después de admin/advisories.js: lo
// compartido, por window.SW.advisories (A).
(function () {
  "use strict";
  var A = window.SW.advisories;

  // El diagrama de una biblioteca: a la izquierda quién la pide, hasta StorageWeb (o las herramientas de desarrollo);
  // en el centro, ella; a la derecha, lo que pide. Pulsar una caja centra el diagrama en esa
  var ROOTS = { required: "@storageweb", optional: "@storageweb", javascript: "@storageweb", tools: "@tools" };
  var COL_GAP = 44, NODE_W = 170, NODE_H = 48, GAP = 14, MAX_CHILDREN = 15;
  function canonical(name) { return String(name || "").toLowerCase().replace(/[-_.]+/g, "-"); }
  function graphData() {
    var el = document.getElementById("adv-graph");
    try { return el ? JSON.parse(el.textContent) : null; } catch (err) { return null; }
  }
  // ``key``: la de la biblioteca (ecosistema y nombre, «pypi-flask»: core/advisories/dependencies.py.node_key)
  function openDiagram(key) {
    var data = graphData();
    if (!data || !data.nodes[key]) return;
    var t = window.SW.t;
    var nodes = data.nodes;
    // El buscador va por nombre (el que se enseña: con el ecosistema si hay dos iguales) → su clave
    var byName = {};
    Object.keys(nodes).forEach(function (k) { byName[canonical(nodes[k].name)] = k; });
    // Una ventana propia (como el diseño): cabecera con el título, cómo está y el buscador; el diagrama; la leyenda
    var dialog = window.SW.el("dialog", "sw-modal adv-graph-modal");
    dialog.setAttribute("aria-labelledby", "adv-graph-title");
    var head = window.SW.el("div", "adv-graph-head");
    head.appendChild(window.SW.icon("diagram", "icon"));
    var title = window.SW.el("h2", "adv-graph-title");
    title.id = "adv-graph-title";
    var sub = window.SW.el("span", "adv-graph-sub");
    var find = window.SW.el("label", "filter adv-graph-find");
    find.appendChild(window.SW.icon("search", "icon-sm"));
    var input = window.SW.el("input");
    input.type = "search";
    input.placeholder = t("Center on another library…");
    input.setAttribute("aria-label", t("Center on another library"));
    var list = window.SW.el("datalist");
    list.id = "adv-graph-names";
    Object.keys(nodes).map(function (k) { return nodes[k].name; }).sort(function (a, b) {
      return a.toLowerCase() < b.toLowerCase() ? -1 : 1;
    }).forEach(function (n) {
      var o = document.createElement("option");
      o.value = n;
      list.appendChild(o);
    });
    input.setAttribute("list", list.id);
    find.appendChild(input);
    find.appendChild(list);
    var close = window.SW.el("button", "btn btn-ghost btn-icon adv-graph-close");
    close.type = "button";
    close.setAttribute("aria-label", t("Close"));
    close.appendChild(window.SW.icon("x", "icon-sm"));
    var grow = window.SW.el("span", "adv-graph-grow");
    [title, sub, grow, find, close].forEach(function (el) { head.appendChild(el); });
    var scroll = window.SW.el("div", "adv-graph-scroll");
    var legend = graphLegend(t("Click one to center on it"));
    var body = window.SW.el("div", "adv-graph-body");
    var vulns = window.SW.el("section", "adv-graph-vulns");
    body.appendChild(vulns);
    body.appendChild(scroll);
    body.appendChild(legend);
    dialog.appendChild(head);
    dialog.appendChild(body);
    document.body.appendChild(dialog);

    function describe(key) {
      var n = nodes[key];
      var parts = [n.installed];
      if (n.state === "behind") {
        var by = (n.blocked || []).filter(function (b) { return nodes[b]; }).map(function (b) { return nodes[b].name; });
        parts.push(by.length ? t("there is a newer one: %(version)s, %(names)s holds it back", { version: n.latest, names: by.join(", ") })
                             : t("there is a newer one: %(version)s", { version: n.latest }));
        if (n.ready_on_text) parts.push(t("%(version)s ready on %(day)s", { version: n.later_version || n.to, day: n.ready_on_text }));
      } else if (n.state === "bad") {
        parts.push(t("%(num)s vulnerabilities", { num: n.vuln_count }));
      } else if (n.state === "unknown") {
        parts.push(t("Newest version not known"));
      }
      if (n.paths) parts.push(n.paths === 1 ? t("1 path to it") : t("%(num)s paths to it", { num: n.paths }));
      return parts.join(" · ");
    }
    function draw(key) {
      title.textContent = t("Dependencies of %(name)s", { name: nodes[key].name });
      sub.textContent = describe(key);
      showAdvisories(vulns, nodes[key]);
      input.value = "";
      scroll.textContent = "";
      scroll.appendChild(render(data, key, draw));
      scroll.scrollLeft = 0;
    }
    input.addEventListener("change", function () {
      var wanted = byName[canonical(input.value)];
      if (wanted) draw(wanted);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      e.preventDefault();
      var wanted = byName[canonical(input.value)];
      if (wanted) draw(wanted);
    });
    close.addEventListener("click", function () { dialog.close(); });
    dialog.addEventListener("close", function () { dialog.remove(); });
    dialog.showModal();
    draw(key);
    close.focus();
  }

  var SVG_NS = "http://www.w3.org/2000/svg";

  // Lo que dice cada caja: el título (su nombre o el del origen) y la línea de debajo (versión → la nueva, el extra
  // que la pide, sus vulnerabilidades; la versión de StorageWeb)
  function nodeSub(data, key) {
    var t = window.SW.t;
    var n = data.nodes[key];
    if (key === "@storageweb") return data.version;
    if (key === "@tools") return t("tests and documentation");
    if (!n) return "";
    var parts = [n.latest ? n.installed + " → " + (n.to || n.latest) : n.installed];
    if (n.group === "optional" && n.feature) parts.push(t("Optional: %(feature)s", { feature: n.feature }));
    if (n.vuln_count) parts.push(t("%(num)s vulnerabilities", { num: n.vuln_count }));
    return parts.join(" · ");
  }
  // El ancho que necesita una caja para que quepa su texto (medido con la letra de la página)
  var measurer = null;
  function nodeWidth(data, key, label, min) {
    measurer = measurer || document.createElement("canvas").getContext("2d");
    var family = window.getComputedStyle(document.body).fontFamily;
    measurer.font = "600 13px " + family;
    var title = measurer.measureText(label || (data.nodes[key] ? data.nodes[key].name : key)).width + (data.nodes[key] ? 14 : 0);
    measurer.font = "11.5px " + family;
    var sub = measurer.measureText(nodeSub(data, key)).width;
    return Math.min(NODE_MAX_W, Math.max(min, Math.ceil(Math.max(title, sub)) + 26));
  }
  var NODE_MAX_W = 340;

  // La marca del estado de una biblioteca (las cajas y la leyenda): al día, un punto verde; con versión nueva, una
  // flecha verde si ya se puede poner (``ready``) o un reloj ámbar si espera al plazo (``wait``; ``behind``, sin saberlo);
  // con vulnerabilidades, la alerta roja (y la caja, mucho más marcada: CSS .is-state-bad)
  function markOf(n) { return n.state === "behind" && n.ripe ? n.ripe : n.state; }
  function stateMark(state) {
    if (state === "bad") return window.SW.icon("alert", "icon-sm adv-mark is-bad");
    if (state === "ready") return window.SW.icon("trend", "icon-sm adv-mark is-ready");
    if (state === "wait") return window.SW.icon("clock", "icon-sm adv-mark is-wait");
    if (state === "behind") return window.SW.icon("trend", "icon-sm adv-mark is-behind");
    if (state === "unknown") return window.SW.el("span", "adv-dot is-unknown");
    return window.SW.el("span", "adv-dot is-ok");
  }

  // Una caja del diagrama: una biblioteca (su punto de estado y su línea) o un origen (StorageWeb, las herramientas de
  // desarrollo, nadie). ``g``: dónde y de qué tamaño ({x, y, w, h}); ``opts``: ``focus`` (la del centro: no se
  // pulsa), ``onPick`` (al pulsar otra), ``label``
  function graphNode(data, key, g, opts) {
    var t = window.SW.t;
    var n = data.nodes[key];
    var pick = n && key !== opts.focus && opts.onPick;
    var el = window.SW.el(pick ? "button" : "div", "adv-gnode");
    if (pick) {
      el.type = "button";
      el.addEventListener("click", function () { opts.onPick(key); });
    }
    el.setAttribute("data-key", key);
    el.style.left = g.x + "px";
    el.style.top = g.y + "px";
    el.style.width = g.w + "px";
    el.style.height = g.h + "px";
    var title = window.SW.el("strong");
    if (n) {
      title.appendChild(stateMark(markOf(n)));
      el.classList.add("is-state-" + n.state);
      if (n.ripe) el.classList.add("is-ripe-" + n.ripe);
      // La que espera al plazo: en la esquina, el día en que estará lista (la que se pondría, si no es la misma)
      if (n.ready_on_text) {
        var badge = window.SW.el("span", "adv-gbadge");
        badge.appendChild(window.SW.icon("clock", "icon-sm"));
        badge.appendChild(document.createTextNode((n.later_version ? n.later_version + " · " : "") + n.ready_on_text));
        el.appendChild(badge);
        el.classList.add("has-badge");
      }
    }
    title.appendChild(document.createTextNode(opts.label || (n ? n.name : key)));
    el.appendChild(title);
    var sub = nodeSub(data, key);
    if (sub) el.appendChild(window.SW.el("small", "", sub));
    if (key === "@storageweb") el.classList.add("is-root");
    else if (key === "@tools") el.classList.add("is-root", "is-dev");
    else if (!n) el.classList.add("is-none");
    else {
      el.title = n.name + " · " + sub + (n.ready_on_text ? "\n" + t("%(version)s ready on %(day)s", { version: n.later_version || n.to, day: n.ready_on_text }) : "") + (n.advisories || []).map(function (v) {
        return "\n" + v.id + (v.cve && v.cve !== v.id ? " / " + v.cve : "") + (v.severity ? " (" + severityText(v) + ")" : "") + (v.summary ? ": " + v.summary : "");
      }).join("") + (pick ? "\n" + t("Center on %(name)s", { name: n.name }) : "");
      if (n.group === "tools") el.classList.add("is-dev");
    }
    if (key === opts.focus) el.classList.add("is-me", "is-" + markOf(n));
    return el;
  }

  // Una flecha de ``e[0]`` a ``e[1]`` (``geo``: dónde está cada una); discontinua si sale de las herramientas de
  // desarrollo o de «nadie». Sale por el lado de la caja que da a la otra (de serie, de la derecha a la izquierda; si
  // se movió una caja a la izquierda, por la izquierda; justo encima o debajo, por arriba o por abajo) y, a lo largo
  // de ese lado, hacia donde va: las que salen de una caja se reparten en vez de salir todas de un punto.
  // ``vertical``: el diagrama de arriba abajo (de serie, de abajo de una a arriba de la otra)
  var EDGE_GAP = 12;
  var EDGE_SPREAD = 260;      // a cuánta distancia una línea sale ya casi de la punta del lado          // lo que tienen que separarse dos cajas para unirlas por el lado (si no, arriba o abajo)
  function edgeSide(a, b, vertical) {
    var acx = a.x + a.w / 2, acy = a.y + a.h / 2, bcx = b.x + b.w / 2, bcy = b.y + b.h / 2;
    if (vertical) {
      if (b.y >= a.y + a.h + EDGE_GAP) return "down";
      if (b.y + b.h + EDGE_GAP <= a.y) return "up";
      return bcx >= acx ? "right" : "left";
    }
    if (b.x >= a.x + a.w + EDGE_GAP) return "right";
    if (b.x + b.w + EDGE_GAP <= a.x) return "left";
    return bcy >= acy ? "down" : "up";
  }
  function edgePath(geo, from, to, vertical) {
    var a = geo[from], b = geo[to];
    var acx = a.x + a.w / 2, acy = a.y + a.h / 2, bcx = b.x + b.w / 2, bcy = b.y + b.h / 2;
    // El punto del lado, según lo lejos que está la otra (``d``): cerca, casi al centro; lejos, hacia la punta del
    // lado (sin llegar). Gradual: las líneas a sitios distintos salen de puntos distintos
    function along(start, size, d, room) { return start + size / 2 + (size / 2 - room) * Math.tanh(d / EDGE_SPREAD); }
    var side = edgeSide(a, b, vertical);
    var x1, y1, x2, y2;
    if (side === "right" || side === "left") {
      var right = side === "right";
      x1 = right ? a.x + a.w : a.x;
      x2 = right ? b.x : b.x + b.w;
      y1 = along(a.y, a.h, bcy - acy, 8);               // a lo largo del lado, hacia la otra
      y2 = along(b.y, b.h, acy - bcy, 8);
      var mid = (x1 + x2) / 2;
      return "M" + x1 + " " + y1 + " C" + mid + " " + y1 + ", " + mid + " " + y2 + ", " + x2 + " " + y2;
    }
    var down = side === "down";
    y1 = down ? a.y + a.h : a.y;
    y2 = down ? b.y : b.y + b.h;
    x1 = along(a.x, a.w, bcx - acx, 12);
    x2 = along(b.x, b.w, acx - bcx, 12);
    var vmid = (y1 + y2) / 2;
    return "M" + x1 + " " + y1 + " C" + x1 + " " + vmid + ", " + x2 + " " + vmid + ", " + x2 + " " + y2;
  }
  function graphEdge(svg, data, e, geo, cls, vertical) {
    if (!geo[e[0]] || !geo[e[1]]) return null;
    var path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", edgePath(geo, e[0], e[1], vertical));
    var from = data.nodes[e[0]];
    if (e[0] === "@tools" || e[0] === "@nobody" || (from && from.group === "tools")) cls = (cls || "") + " is-dev";
    path.setAttribute("class", cls || "");
    path.setAttribute("data-from", e[0]);
    path.setAttribute("data-to", e[1]);
    svg.appendChild(path);
    return path;
  }
  // El lienzo de un diagrama: del tamaño de lo que tiene (más un margen), también al mover una caja
  function fitCanvas(wrap, svg, geo) {
    var w = 0, h = 0;
    Object.keys(geo).forEach(function (k) { w = Math.max(w, geo[k].x + geo[k].w); h = Math.max(h, geo[k].y + geo[k].h); });
    w += 24;
    h += 16;
    wrap.style.width = w + "px";
    wrap.style.height = h + "px";
    svg.setAttribute("width", w);
    svg.setAttribute("height", h);
  }

  // Mover el diagrama: arrastrar una caja la cambia de sitio (y sus flechas la siguen; un clic sin arrastrar sigue
  // siendo un clic) y arrastrar el fondo lo desplaza
  var DRAG_PX = 4;
  function movable(wrap, svg, geo, vertical, onMoved) {
    var drag = null, dragged = false;
    wrap.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      var box = e.target.closest(".adv-gnode");
      var scroller = wrap.parentElement;
      drag = { box: box, key: box && box.getAttribute("data-key"), x: e.clientX, y: e.clientY, moved: false,
               left: scroller.scrollLeft, top: scroller.scrollTop, scroller: scroller,
               gx: box ? geo[box.getAttribute("data-key")].x : 0, gy: box ? geo[box.getAttribute("data-key")].y : 0 };
      dragged = false;
    });
    wrap.addEventListener("pointermove", function (e) {
      if (!drag) return;
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.abs(dx) + Math.abs(dy) < DRAG_PX) return;
      if (!drag.moved) {
        drag.moved = true;
        try { wrap.setPointerCapture(e.pointerId); } catch (err) { /* un puntero que ya no está: sin captura */ }
        wrap.classList.add(drag.box ? "is-moving" : "is-panning");
      }
      if (!drag.box) {
        drag.scroller.scrollLeft = drag.left - dx;
        drag.scroller.scrollTop = drag.top - dy;
        return;
      }
      var g = geo[drag.key];
      var z = parseFloat(wrap.style.zoom) || 1;           // con zoom, lo movido en pantalla es otro tanto en el lienzo
      // En el diagrama completo, también por el sitio vacío de alrededor (arriba y a la izquierda del dibujo)
      var least = wrap.classList.contains("adv-full-canvas") ? 8 - A.marginOf(wrap) : 0;
      g.x = Math.max(least, drag.gx + dx / z);
      g.y = Math.max(least, drag.gy + dy / z);
      drag.box.style.left = g.x + "px";
      drag.box.style.top = g.y + "px";
      svg.querySelectorAll('path[data-from="' + drag.key + '"], path[data-to="' + drag.key + '"]').forEach(function (p) {
        p.setAttribute("d", edgePath(geo, p.getAttribute("data-from"), p.getAttribute("data-to"), vertical));
      });
      fitCanvas(wrap, svg, geo);
    });
    function end() {
      if (drag && drag.moved) {
        dragged = true;
        if (drag.box && onMoved) onMoved(drag.key, geo[drag.key]);
      }
      drag = null;
      wrap.classList.remove("is-moving", "is-panning");
    }
    wrap.addEventListener("pointerup", end);
    wrap.addEventListener("pointercancel", end);
    // Lo que fue arrastrar no es pulsar (ni abre su diagrama ni lo centra)
    wrap.addEventListener("click", function (e) {
      if (!dragged) return;
      dragged = false;
      e.stopPropagation();
      e.preventDefault();
    }, true);
  }

  // La leyenda: los colores de estado, la raya discontinua y lo que se puede hacer
  function graphLegend(hint) {
    var t = window.SW.t;
    var legend = window.SW.el("div", "adv-graph-legend");
    [["ok", t("Up to date")], ["ready", t("Ready to update")], ["wait", t("Waiting")], ["bad", t("With vulnerabilities")],
     ["unknown", t("Newest version not known")]].forEach(function (l) {
      var item = window.SW.el("span");
      item.appendChild(stateMark(l[0]));
      item.appendChild(document.createTextNode(l[1]));
      legend.appendChild(item);
    });
    legend.appendChild(window.SW.el("span", "adv-graph-dev", t("to develop")));
    legend.appendChild(window.SW.el("span", "adv-graph-grow"));
    legend.appendChild(window.SW.el("span", "", hint));
    return legend;
  }

  // Las vulnerabilidades de una biblioteca (encima de su diagrama): cada aviso con su gravedad, su identificador
  // (enlazado a la base de vulnerabilidades) y lo que dice; y la versión que lo arregla, si hay una más nueva
  function severityText(v) {
    var t = window.SW.t;
    var name = A.SEVERITIES[v.severity] ? t(A.SEVERITIES[v.severity]) : v.severity;
    return name + (v.score !== null && v.score !== undefined ? " " + v.score : "");
  }
  // Un enlace a otra web (en otra pestaña, sin decirle de dónde se viene)
  function externalLink(href, cls, title, content) {
    var a = window.SW.el("a", cls);
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    if (title) { a.title = title; a.setAttribute("aria-label", title); }
    a.appendChild(content);
    return a;
  }
  function showAdvisories(box, n) {
    var t = window.SW.t;
    var list = n.advisories || [];
    box.textContent = "";
    box.hidden = !list.length;
    if (!list.length) return;
    var head = window.SW.el("p", "adv-graph-vulns-title");
    head.appendChild(window.SW.icon("alert", "icon-sm"));
    head.appendChild(window.SW.el("strong", "", list.length === 1 ? t("1 known vulnerability") : t("%(num)s known vulnerabilities", { num: list.length })));
    if (n.latest) {
      var fix = window.SW.el("span", "adv-graph-vulns-fix", t("there is a newer one: %(version)s", { version: n.latest }));
      if (n.release_url) fix.appendChild(externalLink(n.release_url, "adv-release",
        t("What is new in %(version)s", { version: n.latest }), window.SW.icon("open", "icon-sm")));
      head.appendChild(fix);
    }
    box.appendChild(head);
    var ul = window.SW.el("ul");
    list.forEach(function (v) {
      var li = window.SW.el("li");
      if (v.severity) li.appendChild(window.SW.el("span", "badge" + (v.severity === "high" || v.severity === "critical" ? " badge-err" : ""), severityText(v)));
      var code = window.SW.el("code");
      code.appendChild(v.url ? externalLink(v.url, "", "", document.createTextNode(v.id)) : document.createTextNode(v.id));
      li.appendChild(code);
      if (v.cve && v.cve !== v.id && v.cve_url) {
        var cve = window.SW.el("code", "adv-cve");
        cve.appendChild(externalLink(v.cve_url, "", t("The CVE record"), document.createTextNode(v.cve)));
        li.appendChild(cve);
      }
      if (v.summary) li.appendChild(window.SW.el("span", "adv-graph-vulns-text", v.summary));
      ul.appendChild(li);
    });
    box.appendChild(ul);
  }

  // Las columnas: cada antepasado tan a la izquierda como su camino más largo hasta ella; los orígenes (StorageWeb,
  // desarrollar) en la primera; ella, después; lo que pide, al final
  function render(data, focus, onPick) {
    var t = window.SW.t;
    var nodes = data.nodes;
    var dist = {};
    dist[focus] = 0;
    var ancestors = [];
    var queue = [focus];
    while (queue.length) {
      var k = queue.shift();
      (nodes[k].parents || []).forEach(function (p) {
        if (p !== focus && ancestors.indexOf(p) < 0 && nodes[p]) { ancestors.push(p); queue.push(p); }
      });
    }
    var members = [focus].concat(ancestors);
    for (var round = 0; round < members.length; round++) {      // el camino más largo (sin vueltas: como mucho n)
      var changed = false;
      members.forEach(function (k) {
        if (dist[k] === undefined) return;
        (nodes[k].parents || []).forEach(function (p) {
          if (members.indexOf(p) >= 0 && p !== focus && (dist[p] === undefined || dist[p] < dist[k] + 1) && dist[k] + 1 < members.length) {
            dist[p] = dist[k] + 1;
            changed = true;
          }
        });
      });
      if (!changed) break;
    }
    var far = 0;
    members.forEach(function (k) { far = Math.max(far, dist[k] || 0); });
    var cols = {};
    function put(col, key) { (cols[col] = cols[col] || []).push(key); }
    var edges = [];
    var roots = {};
    members.forEach(function (k) {
      put(far + 1 - (dist[k] || 0), k);
      (nodes[k].parents || []).forEach(function (p) { if (members.indexOf(p) >= 0 && p !== focus) edges.push([p, k]); });
      var root = ROOTS[nodes[k].group];
      if (root) { roots[root] = true; edges.push([root, k]); }
    });
    Object.keys(roots).sort().forEach(function (r) { put(0, r); });
    var kids = (nodes[focus].children || []).filter(function (c) { return nodes[c]; });
    var more = Math.max(0, kids.length - MAX_CHILDREN);
    kids.slice(0, MAX_CHILDREN).forEach(function (c) { put(far + 2, c); edges.push([focus, c]); });
    if (!kids.length) put(far + 2, "@none");
    if (more) put(far + 2, "@more");
    var tallest = 0;
    Object.keys(cols).forEach(function (c) {
      cols[c].sort(function (a, b) { return label(a).toLowerCase() < label(b).toLowerCase() ? -1 : 1; });
      tallest = Math.max(tallest, cols[c].length);
    });
    function label(key) {
      if (key === "@storageweb") return "StorageWeb";
      if (key === "@tools") return t("To develop");
      if (key === "@none") return t("Asks for nothing");
      if (key === "@more") return t("%(num)s more…", { num: more });
      return nodes[key].name;
    }
    var height = tallest * (NODE_H + GAP) - GAP + 8;
    var wrap = window.SW.el("div", "adv-graph-canvas");
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "adv-graph-edges");
    wrap.appendChild(svg);
    // Cada columna, del ancho de su caja más ancha (las cajas, del de su texto)
    var geo = {}, colX = {}, x = 0;
    Object.keys(cols).map(Number).sort(function (a, b) { return a - b; }).forEach(function (c) {
      var list = cols[c];
      var colW = Math.max.apply(null, list.map(function (key) { return nodeWidth(data, key, label(key), NODE_W); }));
      var top = 28 + (height - (list.length * (NODE_H + GAP) - GAP)) / 2;
      colX[c] = x;
      list.forEach(function (key, i) {
        geo[key] = { x: x, y: top + i * (NODE_H + GAP), w: colW, h: NODE_H };
        wrap.appendChild(graphNode(data, key, geo[key], { focus: focus, onPick: onPick, label: label(key) }));
      });
      x += colW + COL_GAP;
    });
    var lanes = [[0, roots["@tools"] ? t("Origin") : "StorageWeb"], [1, far ? t("Asked for by") : ""], [far + 1, t("This one")],
                 [far + 2, t("What it asks for")]];
    lanes.forEach(function (l) {
      if (!l[1] || colX[l[0]] === undefined) return;
      var lane = window.SW.el("span", "adv-graph-lane");
      lane.textContent = l[1];
      lane.style.left = colX[l[0]] + "px";
      wrap.appendChild(lane);
    });
    fitCanvas(wrap, svg, geo);
    // El camino que marca su versión (quien la frena, hasta su origen), en el color de su estado
    var hot = {};
    var marked = (nodes[focus].blocked || []).filter(function (b) { return members.indexOf(b) >= 0; });
    if (nodes[focus].state !== "ok") {
      var climb = marked.slice();
      marked.forEach(function (b) { hot[b + ">" + focus] = true; });
      while (climb.length) {
        var k = climb.shift();
        (nodes[k].parents || []).forEach(function (p) {
          if (members.indexOf(p) >= 0 && !hot[p + ">" + k]) { hot[p + ">" + k] = true; climb.push(p); }
        });
        var r = ROOTS[nodes[k].group];
        if (r) hot[r + ">" + k] = true;
      }
      if (!marked.length) edges.forEach(function (e) { if (e[1] === focus) hot[e[0] + ">" + focus] = true; });
    }
    edges.forEach(function (e) {
      graphEdge(svg, data, e, geo, hot[e[0] + ">" + e[1]] ? "is-" + markOf(nodes[focus]) : "");
    });
    movable(wrap, svg, geo);
    return wrap;
  }

  // Lo de aquí que usan los otros archivos de la página (por A, al llamarlo)
  Object.assign(A, { ROOTS, SVG_NS, fitCanvas, graphData, graphEdge, graphLegend, graphNode, markOf, movable, nodeWidth, openDiagram });
})();
