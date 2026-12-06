// Seguridad → Vulnerabilidades: la comprobación con su barra de progreso. «Comprobar ahora» la empieza
// en el servidor (un hilo: sigue aunque se cierre la página) y abre un modal con la barra; «Seguir en segundo plano»
// lo cierra y la comprobación sigue; «Ver el progreso» lo vuelve a abrir. Mientras dura, el botón no se puede pulsar
// (tampoco al volver a la página: el servidor dice si hay una en marcha). Al acabar, la página se recarga con el
// resultado. Sin JavaScript, el formulario la empieza igual y se vuelve a la página.
(function () {
  "use strict";

  // Qué se ve en la tabla (por estados, cada uno con su fila de título): «Listas para actualizar», «Esperando» (la
  // versión nueva aún no cumple el plazo) y «Con vulnerabilidades» se encienden por separado (con varias, las que
  // tienen una cosa u otra); «Todas» las apaga (y si se apagan todas, es «Todas»). De serie, las tres; lo elegido se
  // recuerda en este navegador («all» o «ready,wait,vulns»…)
  var FILTER_KEY = "sw.advisories.view";
  // Si una biblioteca del diagrama tiene lo que busca un filtro (``ripe``: advisories.ripeness; arriba: los
  // componentes se preparan al cargar el script, antes de llegar a lo de más abajo)
  function hasFilter(n, f) {
    if (f === "ready" || f === "wait") return n.ripe === f;
    if (f === "vulns") return n.state === "bad";
    return f === "unknown" && n.state === "unknown";
  }
  // Los nombres de la gravedad de un aviso (se traducen al enseñarlos)
  var SEVERITIES = { critical: "critical", high: "high", moderate: "moderate", low: "low", none: "none" };
  var FILTERS = ["ready", "wait", "vulns"];
  // Con un filtro puesto, lo que no se pudo comprobar se enseña siempre: no se sabe si está al día (y si se escondiera,
  // la página diría «todo al día»)
  function withUnknown(on) { return on.length ? on.concat(["unknown"]) : on; }
  function currentOn() {
    var saved = window.SW.store(FILTER_KEY);
    if (saved === null || saved === undefined) return FILTERS.slice();
    if (saved === "all") return [];
    var on = [];
    saved.split(",").forEach(function (f) {
      (f === "newer" ? ["ready", "wait"] : [f]).forEach(function (g) {    // «newer»: lo que se guardaba antes
        if (FILTERS.indexOf(g) >= 0 && on.indexOf(g) < 0) on.push(g);
      });
    });
    return on;
  }
  function applyFilters(on) {
    var boxes = document.querySelectorAll(".adv-filters");     // arriba y, en el diagrama, en su barra: a la vez
    var tables = document.querySelectorAll("[data-adv-table]");
    var tree = document.querySelector("[data-adv-tree]");
    var full = document.querySelector("[data-adv-full]");
    if (!boxes.length || (!tables.length && !tree && !full)) return;
    on = on || currentOn();
    document.querySelectorAll(".adv-filters [data-adv-filter]").forEach(function (b) {
      var key = b.getAttribute("data-adv-filter");
      var active = key === "all" ? !on.length : on.indexOf(key) >= 0;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", active ? "true" : "false");
    });
    var shown = 0;
    var keys = withUnknown(on);
    document.querySelectorAll("[data-adv-table] tbody tr:not(.adv-sep)").forEach(function (row) {
      var keep = !keys.length || keys.some(function (f) { return row.hasAttribute("data-" + f); });
      row.hidden = !keep;
      if (keep) shown += 1;
    });
    // Cada fila de título (con vulnerabilidades, con versión nueva, al día), solo si queda alguna de las suyas
    document.querySelectorAll("[data-adv-table] tr.adv-sep").forEach(function (sep) {
      var key = sep.getAttribute("data-adv-sep");
      sep.hidden = !Array.prototype.some.call(sep.parentNode.querySelectorAll('tr[data-group="' + key + '"]'),
        function (r) { return !r.hidden; });
    });
    // La tabla que se queda sin filas no se enseña: solo el aviso
    tables.forEach(function (tbl) {
      var visible = Array.prototype.some.call(tbl.tBodies[0] ? tbl.tBodies[0].rows : [], function (r) {
        return !r.hidden && !r.classList.contains("adv-sep");
      });
      (tbl.closest(".table-scroll") || tbl).hidden = !visible;
    });
    if (tree) shown += filterTree(tree, on);
    if (full && full.hasAttribute("data-adv-ready")) shown += filterFull(full, on);   // ya preparado
    var none = document.querySelector("[data-adv-none]");
    if (none) {
      none.hidden = shown > 0;
      // Buscando (árbol, diagrama) y sin nada que enseñar: no hay coincidencias, no «todo al día»
      var find = document.querySelector("[data-adv-find]");
      var vulns = on.indexOf("vulns") >= 0, newer = on.indexOf("ready") >= 0 || on.indexOf("wait") >= 0;
      var key = find && find.value.trim() ? "search" : (vulns && newer ? "newer,vulns" : vulns ? "vulns" : newer ? "newer" : "");
      none.querySelectorAll("[data-when]").forEach(function (el) { el.hidden = el.getAttribute("data-when") !== key; });
    }
  }

  // El árbol: con los filtros, solo lo que lleva a lo filtrado (lo suyo, data-ready/-wait/-vulns, o lo de dentro,
  // data-sub-…), abierto; con el buscador, lo que se llama así o lo lleva dentro. Sin nada, como vino (data-open).
  // Devuelve cuántas bibliotecas de lo filtrado se ven (sin contar las «ya arriba»)
  function filterTree(tree, on) {
    var find = document.querySelector("[data-adv-find]");
    var q = find ? find.value.trim().toLowerCase() : "";
    var shown = 0;
    on = withUnknown(on);
    tree.querySelectorAll("li").forEach(function (li) {
      var byState = !on.length || on.some(function (f) {
        return li.hasAttribute("data-" + f) || li.hasAttribute("data-sub-" + f);
      });
      var own = (li.getAttribute("data-name") || "").indexOf(q) >= 0;
      var byName = !q || own || Array.prototype.some.call(li.querySelectorAll("li[data-name]"), function (c) {
        return c.getAttribute("data-name").indexOf(q) >= 0;
      });
      li.hidden = !(byState && byName);
      var details = li.querySelector(":scope > details");
      if (details) details.open = (on.length || q) ? !li.hidden : details.hasAttribute("data-open");
      var mine = !on.length || on.some(function (f) { return li.hasAttribute("data-" + f); });
      if (!li.hidden && li.classList.contains("adv-tnode") && !li.hasAttribute("data-again") && mine && (!q || own)) shown += 1;
    });
    var holder = tree.closest(".adv-tree-box");
    if (holder) holder.hidden = !shown;
    return shown;
  }
  // El grupo, un componente (también si llega sin recargar)
  window.SW.component(".adv-filters", function (box, scope) {
    scope.on(box, "click", function (e) {
      var b = e.target.closest("[data-adv-filter]");
      if (!b) return;
      var key = b.getAttribute("data-adv-filter");
      var on = currentOn();
      if (key === "all") on = [];
      else if (on.indexOf(key) >= 0) on = on.filter(function (f) { return f !== key; });
      else on = on.concat([key]);
      window.SW.store(FILTER_KEY, on.length ? on.join(",") : "all");
      applyFilters(on);
    });
    applyFilters();
    box.setAttribute("data-ready", "");        // ya filtran (los tests lo esperan tras recargar)
  });
  // Las filas nuevas (recargar solo la tabla, softnav.js), filtradas igual
  window.SW.pageOn(document, "sw:content", function () { applyFilters(); });

  // ------------------------------------------------------------------ La pestaña Estado
  // Los gráficos pequeños: la altura de cada columna viene en data-h (la CSP no deja «style=» en el HTML)
  window.SW.component(".adv-chart-bars", function (bars) {
    bars.querySelectorAll("[data-h]").forEach(function (bar) {
      var h = Math.max(0, Math.min(100, parseFloat(bar.getAttribute("data-h")) || 0));
      bar.style.height = (bar.classList.contains("is-zero") || bar.classList.contains("is-gap") ? 0 : Math.max(h, 3)) + "%";
    });
  });
  // «Qué ha pasado»: los botones dejan solo un grupo de hechos (vulnerabilidades, actualizaciones, versiones nuevas)
  window.SW.component(".adv-events", function (box, scope) {
    scope.on(box, "click", function (e) {
      var b = e.target.closest("[data-adv-events]");
      if (!b) return;
      var group = b.getAttribute("data-adv-events");
      box.querySelectorAll("[data-adv-events]").forEach(function (x) {
        var on = x === b;
        x.classList.toggle("active", on);
        x.setAttribute("aria-pressed", on ? "true" : "false");
      });
      var shown = 0;
      box.querySelectorAll(".adv-event").forEach(function (li) {
        li.hidden = !!group && li.getAttribute("data-group") !== group;
        if (!li.hidden) shown += 1;
      });
      var none = box.querySelector(".adv-events-none");
      if (none) none.hidden = shown > 0;
    });
  });

  // ------------------------------------------------------------------ Las dependencias
  // El árbol: el buscador filtra mientras se escribe; «ya arriba» abre las ramas de la primera vez que sale y la
  // señala
  window.SW.component("[data-adv-find]", function (find, scope) {
    scope.on(find, "input", function () { applyFilters(); });
  });
  window.SW.component("[data-adv-tree]", function (tree, scope) {
    scope.on(tree, "click", function (e) {
      var seen = e.target.closest(".adv-seen");
      if (!seen) return;
      e.preventDefault();
      var target = document.getElementById(seen.getAttribute("href").slice(1));
      if (!target) return;
      for (var up = target.parentElement; up && up !== tree; up = up.parentElement) {
        if (up.tagName === "DETAILS") up.open = true;
        if (up.tagName === "LI") up.hidden = false;
      }
      target.hidden = false;
      target.scrollIntoView({ block: "center", behavior: "smooth" });
      target.classList.remove("is-flash");
      void target.offsetWidth;                        // para que el destello vuelva a empezar
      target.classList.add("is-flash");
    });
  });

  // ¿Por qué está instalada?: sin JavaScript se abre debajo del Origen; aquí flota junto a él (por encima del
  // desplazamiento de la tabla, que lo cortaría), con su pico hacia él y la fila resaltada; se cierra al desplazar
  var POINTER = 46;                                    // dónde cae el pico, desde el borde izquierdo del globo
  window.SW.component("#advisories", function (card, scope) {
    card.classList.add("adv-why-js");
    scope.later(function () { card.classList.remove("adv-why-js"); });
    function place(details) {
      var body = details.querySelector(".adv-why-body");
      var anchor = details.querySelector("summary").getBoundingClientRect();
      var page = document.documentElement.clientWidth;
      body.classList.add("is-floating");
      var width = Math.min(440, page - 16);
      body.style.width = width + "px";
      // «fixed» se mide desde la ventana… salvo dentro de un contenedor con transform: dónde cae su 0,0, para restarlo
      body.style.left = "0px";
      body.style.top = "0px";
      var origin = body.getBoundingClientRect();
      var left = Math.max(8, Math.min(anchor.left + 14 - POINTER, page - width - 8));
      body.style.left = (left - origin.left) + "px";
      body.style.setProperty("--pointer", Math.max(14, Math.min(width - 24, anchor.left + 14 - left)) + "px");
      var top = anchor.bottom + 10;
      body.classList.remove("is-above");
      var tall = origin.height;
      if (top + tall > window.innerHeight - 8 && anchor.top - tall - 10 > 8) {
        top = anchor.top - tall - 10;
        body.classList.add("is-above");
      }
      body.style.top = (top - origin.top) + "px";
    }
    scope.on(card, "toggle", function (e) {
      var d = e.target;
      if (!d.classList || !d.classList.contains("adv-why")) return;
      var row = d.closest("tr");
      if (row) row.classList.toggle("is-why", d.open);
      if (d.open) {
        card.querySelectorAll("details.adv-why[open]").forEach(function (o) { if (o !== d) o.open = false; });
        place(d);
      }
    }, true);
    function closeAll() { card.querySelectorAll("details.adv-why[open]").forEach(function (d) { d.open = false; }); }
    scope.on(window, "scroll", closeAll, true);
    scope.on(window, "resize", closeAll);
    scope.on(card, "click", function (e) {
      var b = e.target.closest("[data-adv-diagram]");
      if (!b) return;
      e.preventDefault();                              // dentro de un <summary>: no pliega la rama
      closeAll();
      openDiagram(b.getAttribute("data-adv-diagram"));
    });
    scope.on(card, "keydown", function (e) {           // el nombre en el árbol, como un botón
      var b = e.target.closest(".adv-tn-name[data-adv-diagram]");
      if (!b || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      openDiagram(b.getAttribute("data-adv-diagram"));
    });
  });
  // Lo que abre el diagrama (también lo que llega después: recargar las filas de la tabla). Sin JavaScript no hay
  // diagrama: el enlace del globo llega escondido y el nombre en el árbol es solo texto
  window.SW.component("[data-adv-diagram]", function (b) {
    b.hidden = false;
    if (b.tagName === "SPAN") {
      b.setAttribute("role", "button");
      b.tabIndex = 0;
    }
  });

  // El diagrama de una biblioteca: a la izquierda quién la pide, hasta StorageWeb (o las herramientas de desarrollo);
  // en el centro, ella; a la derecha, lo que pide. Pulsar una caja centra el diagrama en esa
  var ROOTS = { required: "@storageweb", optional: "@storageweb", javascript: "@storageweb", tools: "@tools" };
  var COL_GAP = 44, NODE_W = 170, NODE_H = 48, GAP = 14, MAX_CHILDREN = 15;
  function canonical(name) { return String(name || "").toLowerCase().replace(/[-_.]+/g, "-"); }
  function graphData() {
    var el = document.getElementById("adv-graph");
    try { return el ? JSON.parse(el.textContent) : null; } catch (err) { return null; }
  }
  // ``key``: la de la biblioteca (ecosistema y nombre, «pypi-flask»: core/dependencies.node_key)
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
      if (n.state === "new") {
        var by = (n.blocked || []).filter(function (b) { return nodes[b]; }).map(function (b) { return nodes[b].name; });
        parts.push(by.length ? t("there is a newer one: %(version)s, %(names)s holds it back", { version: n.latest, names: by.join(", ") })
                             : t("there is a newer one: %(version)s", { version: n.latest }));
        if (n.ready_day) parts.push(t("%(version)s ready on %(day)s", { version: n.later || n.to, day: n.ready_day }));
      } else if (n.state === "bad") {
        parts.push(t("%(num)s vulnerabilities", { num: n.vulns }));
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
    if (n.vulns) parts.push(t("%(num)s vulnerabilities", { num: n.vulns }));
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
  // flecha verde si ya se puede poner (``ready``) o un reloj ámbar si espera al plazo (``wait``; ``new``, sin saberlo);
  // con vulnerabilidades, la alerta roja (y la caja, mucho más marcada: CSS .is-state-bad)
  function markOf(n) { return n.state === "new" && n.ripe ? n.ripe : n.state; }
  function stateMark(state) {
    if (state === "bad") return window.SW.icon("alert", "icon-sm adv-mark is-bad");
    if (state === "ready") return window.SW.icon("trend", "icon-sm adv-mark is-ready");
    if (state === "wait") return window.SW.icon("clock", "icon-sm adv-mark is-wait");
    if (state === "new") return window.SW.icon("trend", "icon-sm adv-mark is-new");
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
      if (n.ready_day) {
        var badge = window.SW.el("span", "adv-gbadge");
        badge.appendChild(window.SW.icon("clock", "icon-sm"));
        badge.appendChild(document.createTextNode((n.later ? n.later + " · " : "") + n.ready_day));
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
      el.title = n.name + " · " + sub + (n.ready_day ? "\n" + t("%(version)s ready on %(day)s", { version: n.later || n.to, day: n.ready_day }) : "") + (n.advisories || []).map(function (v) {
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
      var least = wrap.classList.contains("adv-full-canvas") ? 8 - marginOf(wrap) : 0;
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

  // ------------------------------------------------------------------ 4 · El diagrama completo (vista Diagrama)
  // Todas desde StorageWeb (y las herramientas de desarrollo, y las que nadie pide): cada biblioteca en la columna de
  // su camino más largo desde su origen (las flechas siempre van hacia la derecha), ordenadas para cruzar poco. Las
  // ramas que llevan a una con versión nueva o vulnerabilidades, de su color; al pasar por una, solo sus flechas;
  // al pulsarla, su diagrama
  // Separaciones: en horizontal, entre columnas (COL) y cajas (GAP); en vertical, entre filas (ROW) y cajas (SIDE)
  var FULL_W = 150, FULL_H = 40, FULL_COL_GAP = 90, FULL_GAP = 16, FULL_ROW_GAP = 80, FULL_SIDE_GAP = 22;
  var FOLD_W = 24;         // el botón de plegar, a la derecha de la caja
  // Lo peor que cuelga, para el color de las flechas: lista (verde) < esperando o sin saberlo (ámbar) < vulnerabilidades
  var WORSE = { ok: 0, ready: 1, wait: 2, new: 2, bad: 3 };
  var WORST_NAMES = ["ok", "ready", "wait", "bad"];
  // De qué origen cuelga directamente una biblioteca: StorageWeb, las herramientas, «nadie» (no la pide ninguna) o
  // ninguno (la pide otra)
  function rootOf(data, key) {
    var n = data.nodes[key];
    return ROOTS[n.group] || (!(n.parents || []).filter(function (p) { return data.nodes[p]; }).length ? "@nobody" : null);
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
    applyFilters();                                     // junto, como de serie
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
    applyFilters();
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
      var w = WORSE[markOf(nodes[k])] || 0;
      (nodes[k].children || []).forEach(function (c) { if (nodes[c]) w = Math.max(w, worstOf(c, seen)); });   // de las dibujadas
      worst[k] = w;
      return w;
    }
    keys.forEach(function (k) { worstOf(k, {}); });
    var wrap = window.SW.el("div", "adv-graph-canvas adv-full-canvas");
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "adv-graph-edges");
    wrap.appendChild(svg);
    var geo = {};
    var labels = { "@storageweb": "StorageWeb", "@tools": t("To develop"), "@nobody": t("Nobody asks for them") };
    var x = 0, y = 0;
    // Cada nivel (columna; en vertical, fila), centrado respecto al más largo: StorageWeb, en medio y no en una
    // esquina con todo lo demás colgando hacia un lado
    var allWidths = cols.map(function (col) {
      return col.map(function (k) { return nodeWidth(data, k, labels[k], FULL_W) + FOLD_W; });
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
        var box = graphNode(data, k, geo[k], { onPick: onPick, label: labels[k] });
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
          box.setAttribute("data-name", nodes[k].name.toLowerCase());
          box.setAttribute("data-state", nodes[k].state);
          box.setAttribute("data-worst", WORST_NAMES[worst[k]]);
        }
        wrap.appendChild(box);
      });
      x += colW + FULL_COL_GAP + spread.x;
      y += FULL_H + FULL_ROW_GAP + spread.y;
    });
    fitCanvas(wrap, svg, geo);
    edges.forEach(function (e) {
      var w = worst[e[1]];
      graphEdge(svg, data, e, geo, w ? "is-" + WORST_NAMES[w] : "", vertical);
    });
    movable(wrap, svg, geo, vertical, function (key, g) {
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
    var data = graphData();
    var scroll = box.querySelector(".adv-full-scroll");
    var find = document.querySelector("[data-adv-find]");
    var q = find ? find.value.trim().toLowerCase() : "";
    var wanted = withUnknown(on);
    function wantedNode(n) { return wanted.some(function (f) { return hasFilter(n, f); }); }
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
        var drawnWrap = renderFull(data, function (key) { openDiagram(key); }, only, hidden, vertical());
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
    box.querySelectorAll(".adv-gnode[data-name]").forEach(function (node) {
      var found = !!q && node.getAttribute("data-name").indexOf(q) >= 0;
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

  // Las vulnerabilidades de una biblioteca (encima de su diagrama): cada aviso con su gravedad, su identificador
  // (enlazado a la base de vulnerabilidades) y lo que dice; y la versión que lo arregla, si hay una más nueva
  function severityText(v) {
    var t = window.SW.t;
    var name = SEVERITIES[v.severity] ? t(SEVERITIES[v.severity]) : v.severity;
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

  window.SW.component("#advisories-form", function (form, scope) {
  var t = window.SW.t;
  var el = window.SW.el;
  var startBtn = document.getElementById("advisories-start");
  var showBtn = document.getElementById("advisories-show");
  var running = document.getElementById("advisories-running");
  var statusUrl = form.dataset.status;

  var panel = null;        // las piezas del modal mientras está abierto
  var polling = null;
  // Cada comprobación lanzada desde aquí es una vuelta: lo que llega tarde de la anterior (una respuesta de estado que
  // tardó, los pasos del final del modal) ya no toca nada de la nueva
  var round = 0;
  var libraries = 0;       // cuántas se comprueban (el total de la primera fase)

  // Las tres fases, con el ancho de su trozo de barra (las versiones son casi todo el tiempo) y a quién preguntan
  var STEPS = [["versions", 3, "Versions"], ["vulnerabilities", 1.5, "Vulnerabilities"], ["details", 2, "Severity"]];
  var STEP_MS = 650;       // lo que se deja ver cada tramo que acabó demasiado deprisa para verlo (OSV contesta en una)
  var SOURCES = [["pypi.org", "versions"], ["registry.npmjs.org", "versions"], ["api.osv.dev", "osv"]];
  var DOING = {
    versions: "Asking for the newest versions (PyPI and npm)…",
    vulnerabilities: "Asking the vulnerability database (OSV.dev)…",
    details: "Severity of each vulnerability: %(done)s of %(total)s"
  };

  // Mientras dura, la banda pasa a «comprobando» (gris, su icono gira) y en lugar de «Comprobar ahora», «Ver el progreso»
  var bandState = (form.className.match(/is-(ok|updates|bad|severe|idle|running)/) || [])[1] || "idle";
  function setBusy(busy) {
    startBtn.disabled = busy;
    (document.getElementById("advisories-split") || startBtn).hidden = busy;     // con su menú
    showBtn.hidden = !busy;
    running.hidden = !busy;
    form.classList.remove("is-" + bandState, "is-running");
    form.classList.add(busy ? "is-running" : "is-" + (bandState === "running" ? "idle" : bandState));
    var use = form.querySelector(".adv-band-ic use");
    if (busy && use) use.setAttribute("href", "#i-sync");
  }

  function clock(seconds) {
    seconds = Math.max(0, Math.round(seconds));
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }
  function since(iso, until) {
    var from = Date.parse(iso || "");
    return isNaN(from) ? 0 : ((until ? Date.parse(until) : Date.now()) - from) / 1000;
  }
  function names(list) {
    list = list || [];
    return list.slice(0, 3).join(", ") + (list.length > 3 ? " " + t("+%(num)s", { num: list.length - 3 }) : "");
  }

  // El modal (diseño D): a quién se pregunta, una barra partida en las tres fases y el tiempo; al acabar (E), el
  // resultado ahí mismo y, al cerrarlo, la página con él
  function openPanel() {
    if (panel) return;
    var dialog = el("dialog", "sw-modal adv-check-modal");
    dialog.setAttribute("aria-labelledby", "adv-check-title");
    var head = el("div", "adv-check-head");
    var ic = el("span", "adv-check-ic is-running");
    ic.appendChild(window.SW.icon("sync", "icon"));
    var title = el("h2", "adv-check-title");
    title.id = "adv-check-title";
    title.textContent = t("Checking the libraries");
    head.appendChild(ic);
    head.appendChild(title);
    var sub = el("p", "adv-check-sub");
    sub.setAttribute("aria-live", "polite");
    var body = el("div", "adv-check-body");
    var sources = el("div", "adv-check-sources");
    SOURCES.forEach(function (src) {
      var chip = el("span", "adv-check-src");
      chip.setAttribute("data-step", src[1]);
      chip.appendChild(window.SW.icon("check", "icon-sm"));
      chip.appendChild(document.createTextNode(src[0]));
      sources.appendChild(chip);
    });
    var bars = el("div", "adv-check-bars");
    bars.setAttribute("role", "progressbar");
    bars.setAttribute("aria-valuemin", "0");
    bars.setAttribute("aria-valuemax", "100");
    bars.setAttribute("aria-labelledby", "adv-check-title");
    var labels = el("div", "adv-check-labels");
    var segs = [], marks = [];
    STEPS.forEach(function (step) {
      var seg = el("span", "adv-check-seg");
      seg.style.flexGrow = step[1];
      seg.appendChild(el("span"));
      bars.appendChild(seg);
      segs.push(seg);
      var mark = el("span", "adv-check-label");
      mark.style.flexGrow = step[1];
      labels.appendChild(mark);
      marks.push(mark);
    });
    var note = el("p", "adv-check-note");
    note.textContent = t("Only the names and versions of the libraries go out; nothing about this server.");
    [sources, bars, labels, note].forEach(function (n) { body.appendChild(n); });
    var foot = el("div", "adv-check-foot");
    var time = el("span", "adv-check-time");
    time.appendChild(window.SW.icon("clock", "icon-sm"));
    var timeText = el("span");
    time.appendChild(timeText);
    var away = el("button", "btn");
    away.type = "button";
    away.setAttribute("data-adv-background", "");
    away.title = t("It goes on in the server even if you close this or leave the page.");
    away.textContent = t("Continue in the background");
    away.addEventListener("click", function () { dialog.close(); });
    foot.appendChild(time);
    foot.appendChild(el("span", "adv-check-grow"));
    foot.appendChild(away);
    [head, sub, body, foot].forEach(function (n) { dialog.appendChild(n); });
    document.body.appendChild(dialog);
    panel = { dialog: dialog, ic: ic, title: title, sub: sub, body: body, foot: foot, sources: sources, segs: segs,
              marks: marks, bars: bars, time: timeText, done: false, reload: false };
    dialog.addEventListener("close", function () {
      var was = panel;
      panel = null;                                   // cerrado: la comprobación sigue (o ya acabó)
      dialog.remove();
      if (was && was.reload) reloadPage();
    });
    dialog.showModal();
    away.focus();
    refresh();
  }

  function paint(job) {
    if (!panel || panel.done) return;
    var at = STEPS.map(function (s) { return s[0]; }).indexOf(job.phase);
    panel.at = at;
    if (job.phase === "versions" && job.total) libraries = job.total;
    STEPS.forEach(function (step, i) {
      var seg = panel.segs[i], fill = seg.firstChild;
      var busy = i === at && step[0] === "vulnerabilities";
      seg.classList.toggle("is-done", i < at);
      seg.classList.toggle("is-busy", busy);
      fill.style.width = i < at ? "100%" : (i === at && !busy && job.total ? Math.round(100 * job.done / job.total) + "%" : "0");
      var mark = panel.marks[i];
      mark.className = "adv-check-label" + (i < at ? " is-done" : "") + (i === at ? " is-now" : "");
      mark.textContent = step[0] === "versions" && libraries ? t("Versions · %(num)s", { num: libraries }) : t(step[2]);
    });
    panel.bars.setAttribute("aria-valuenow", String(job.percent || 0));
    panel.sources.querySelectorAll("[data-step]").forEach(function (chip) {
      var mine = chip.getAttribute("data-step") === "versions" ? at === 0 : at > 0;
      chip.classList.toggle("is-now", mine);
      chip.classList.toggle("is-done", chip.getAttribute("data-step") === "versions" && at > 0);
    });
    var doing = DOING[job.phase];
    panel.sub.textContent = doing ? t(doing, { done: job.done || 0, total: job.total || 0 }) : t("Starting…");
    panel.time.textContent = clock(since(job.started));
  }

  // Al acabar con el modal abierto (diseño E): el resultado y lo que se puede hacer con él
  function showResult(job) {
    var s = job.summary || {};
    panel.done = true;
    panel.reload = true;                              // al cerrarlo, la página con el resultado
    var failed = !s.vulns_ok;
    var bad = failed || s.vuln_total > 0;
    panel.ic.className = "adv-check-ic " + (bad ? "is-bad" : "is-ok");
    panel.ic.textContent = "";
    panel.ic.appendChild(window.SW.icon(bad ? "alert" : "check-circle", "icon"));
    panel.title.textContent = s.vulns_error === "failed" ? t("The check failed") : (failed ? t("Could not finish") : t("Check finished"));
    panel.sub.textContent = "";
    panel.sub.hidden = true;
    panel.body.textContent = "";
    var result = el("div", "adv-check-result " + (bad ? "is-bad" : "is-ok"));
    var head = el("strong");
    var detail = el("span", "small muted");
    if (s.vulns_error === "failed") {
      head.textContent = t("Something went wrong: the previous result is kept.");
    } else if (failed) {
      head.textContent = t("The vulnerability database did not answer");
      detail.textContent = t("%(error)s. The newest versions were checked.", { error: s.vulns_error || "" });
    } else {
      head.textContent = headline(s);
      detail.textContent = t("%(num)s libraries in %(time)s", { num: s.checked || libraries, time: clock(since(job.started, job.finished)) });
    }
    result.appendChild(head);
    if (detail.textContent) result.appendChild(detail);
    panel.body.appendChild(result);
    if (!failed) {
      var facts = el("dl", "adv-check-facts");
      [[t("With vulnerabilities"), s.vulnerable], [t("With a newer version"), s.newer]].forEach(function (f) {
        if (!f[1] || !f[1].length) return;
        facts.appendChild(el("dt", "", f[0]));
        facts.appendChild(el("dd", "", names(f[1])));
      });
      if (facts.children.length) panel.body.appendChild(facts);
    }
    panel.foot.textContent = "";
    panel.foot.appendChild(el("span", "adv-check-grow"));
    var close = el("button", "btn", t("Close"));
    close.type = "button";
    close.addEventListener("click", function () { panel.dialog.close(); });
    panel.foot.appendChild(close);
    var main = null;
    if (failed) {
      main = el("button", "btn btn-primary", t("Try again"));
      main.addEventListener("click", function () {
        panel.reload = false;
        panel.dialog.close();
        start();
      });
    } else if (s.vuln_total) {
      var only = "vulns";
      main = el("button", "btn btn-primary", t("See the ones with vulnerabilities"));
      main.addEventListener("click", function () {
        window.SW.store(FILTER_KEY, only);            // la tabla, con solo esas
        panel.reload = false;
        panel.dialog.close();
        var url = new URL(window.location.href);
        url.searchParams.set("view", "table");
        url.hash = "advisories";
        if (window.SW.nav) window.SW.nav.go(url.toString()); else window.location.href = url.toString();
      });
    }
    if (main) {
      main.type = "button";
      panel.foot.appendChild(main);
      main.focus();
    } else {
      close.classList.add("btn-primary");
      close.focus();
    }
  }

  // «1 vulnerabilidad conocida · 6 con una versión más nueva», «Todo en orden»…
  function headline(s) {
    var parts = [];
    if (s.vuln_total) parts.push(s.vuln_total === 1 ? t("1 known vulnerability") : t("%(num)s known vulnerabilities", { num: s.vuln_total }));
    else parts.push(s.behind || s.unknown ? t("No known vulnerability") : t("Everything in order"));
    if (s.behind) parts.push(s.behind === 1 ? t("1 with a newer version") : t("%(num)s with newer versions", { num: s.behind }));
    if (s.unknown) parts.push(t("%(num)s without knowing the newest version", { num: s.unknown }));
    return parts.join(" · ");
  }

  function reloadPage() {
    if (window.SW.nav) window.SW.nav.reload(); else window.location.reload();
  }

  // Al acabar: si no hay nada de seguridad (todo al día, o solo versiones nuevas), el modal se cierra solo y la página
  // se pone al día con un aviso; con vulnerabilidades o si no se pudo terminar, se queda abierto con el resultado
  // Lo que acabó entre dos preguntas al servidor (la consulta a OSV y la gravedad suelen durar menos de un segundo) se
  // deja ver un momento, tramo a tramo, y al final todo en verde; luego ``then``
  function catchUp(job, then) {
    var mine = round;
    var steps = [];
    var at = typeof panel.at === "number" ? panel.at : -1;
    if (at < 0) steps.push({ phase: "versions", done: libraries || 1, total: libraries || 1 });
    if (at < 1) steps.push({ phase: "vulnerabilities", done: 0, total: 1 });
    if (at < 2) steps.push({ phase: "details", done: 1, total: 1 });
    var i = 0;
    (function next() {
      if (mine !== round) return;                        // ya se lanzó otra: lo de esta, fuera
      if (!panel || panel.done) { then(); return; }
      if (i < steps.length) {
        paint(Object.assign({}, job, steps[i++]));
        setTimeout(next, STEP_MS);
        return;
      }
      panel.segs.forEach(function (seg) { seg.classList.remove("is-busy"); seg.classList.add("is-done"); });
      panel.marks.forEach(function (mark) { mark.className = "adv-check-label is-done"; });
      panel.sources.querySelectorAll("[data-step]").forEach(function (chip) {
        chip.classList.remove("is-now");
        chip.classList.add("is-done");
      });
      panel.bars.setAttribute("aria-valuenow", "100");
      setTimeout(function () { if (mine === round) then(); }, STEP_MS);
    })();
  }

  function finished(job) {
    round += 1;                    // lo que esté en camino de esta comprobación ya no toca nada (p. ej. «en marcha»)
    clearInterval(polling);
    polling = null;
    setBusy(false);                // ya no corre: «Comprobar ahora» (y «Reintentar», que lo usa) vuelve a funcionar
    if (panel && !panel.done && !panel.closing) {
      panel.closing = true;
      catchUp(job, function () { decide(job); });
      return;
    }
    decide(job);
  }

  function decide(job) {
    var s = job.summary || {};
    if (panel && !panel.done && (!s.vulns_ok || s.vuln_total)) { showResult(job); return; }
    if (panel && !panel.done) {
      window.SW.notify(headline(s) + " · " + t("%(num)s libraries in %(time)s",
        { num: s.checked || libraries, time: clock(since(job.started, job.finished)) }), "info");
      panel.reload = true;
      panel.done = true;
      panel.dialog.close();                            // y al cerrarse, la página con el resultado
      return;
    }
    if (!panel) reloadPage();                          // en segundo plano: la página, con el resultado
  }

  function refresh() {
    var mine = round;
    return window.SW.getJSON(statusUrl)
      .then(function (job) {
        if (mine !== round) return;                     // la pidió la comprobación anterior: ya no cuenta
        if (!job.running) { if (polling || (panel && !panel.done)) finished(job); return; }
        setBusy(true);
        paint(job);
      })
      .catch(function () { /* un fallo de red puntual: el siguiente intento lo dirá */ });
  }

  function follow() {
    setBusy(true);
    if (!polling) {
      polling = setInterval(refresh, 1000);
      scope.later(function () { clearInterval(polling); polling = null; });   // al irse sin recargar
    }
  }

  function start() {
    if (startBtn.disabled) return;
    startBtn.disabled = true;
    round += 1;
    window.SW.fetch(form.action, { method: "POST" }).then(function (r) {
      // 202: empezada; 409: ya había una en marcha (otra pestaña u otro administrador): se sigue esa
      if (r.status !== 202 && r.status !== 409) throw new Error(r.status);
      follow();
      openPanel();
    }).catch(function () {
      startBtn.disabled = false;
      window.SW.error(t("The check could not be started."));
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    start();
  });

  showBtn.addEventListener("click", openPanel);

  // Al llegar a la página con una en marcha (empezada antes, o por otro administrador)
  if (form.hasAttribute("data-running")) follow();
  });

  // (Al final: al prepararse dibuja, y usa todo lo de arriba)
  // La vista Diagrama: se dibuja al llegar (applyFilters → filterFull, con los filtros de ahora); «Mostrar:» esconde
  // las de desarrollar o las que nadie pide
  window.SW.component("[data-adv-full]", function (box, scope) {
    if (!graphData() || !box.querySelector(".adv-full-scroll")) return;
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
        b.classList.toggle("active", on);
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
      applyFilters();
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
        var data = graphData();
        collapsed = {};
        Object.keys(data.nodes).forEach(function (k) {
          if ((data.nodes[k].children || []).some(function (c) { return data.nodes[c]; })) collapsed[k] = true;
        });
      }
      applyFilters();
    }, true);
    scope.on(box, "keydown", function (e) {
      if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-adv-fold]")) { e.preventDefault(); e.target.click(); }
    });
    // Vacío por «Mostrar» (todo apagado): lo dice en medio del dibujo, con «Mostrar» a mano para volver a encender algo
    var stage = box.querySelector(".adv-full-stage") || box;
    stage.appendChild(window.SW.el("p", "adv-full-empty", window.SW.t("Nothing to show: turn something on in «Show».")));
    // La leyenda, en la nota del pie de la página (con lo demás que hay que saber); si no está, debajo del dibujo
    var slot = document.querySelector("[data-adv-legend-slot]");
    (slot || box).appendChild(graphLegend(window.SW.t("Click one to see its diagram")));
    box.setAttribute("data-adv-ready", "");            // preparado: applyFilters ya puede dibujarlo
    applyFilters();
  });
})();
