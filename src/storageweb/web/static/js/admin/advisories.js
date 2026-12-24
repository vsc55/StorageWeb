// Seguridad → Vulnerabilidades: los filtros por estado (la tabla, el árbol y el diagrama a la vez), el árbol de
// dependencias con su buscador, «¿Por qué está instalada?» y el botón que abre el diagrama de una biblioteca. El resto
// de la página va aparte y se carga después (vulnerabilities.html): advisories/graph.js (las piezas del dibujo y el
// diagrama de una biblioteca), advisories/full.js (la vista Diagrama), advisories/check.js (la comprobación con su
// barra) y advisories/events.js. Comparten window.SW.advisories (A): cada uno publica ahí lo que usan los demás.
(function () {
  "use strict";
  var A = window.SW.advisories = window.SW.advisories || {};

  // Qué se ve en la tabla (por estados, cada uno con su fila de título): «Listas para actualizar», «Esperando» (la
  // versión nueva aún no cumple el plazo) y «Con vulnerabilidades» se encienden por separado (con varias, las que
  // tienen una cosa u otra); «Todas» las apaga (y si se apagan todas, es «Todas»). De serie, las tres; lo elegido se
  // recuerda en este navegador («all» o «ready,wait,vulns»…)
  var FILTER_KEY = "sw.advisories.view";
  // Lo que usan los otros scripts de la página (advisories/check.js: al acabar, la tabla con solo lo encontrado)
  A.FILTER_KEY = FILTER_KEY;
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
    if (full && full.hasAttribute("data-adv-ready")) shown += A.filterFull(full, on);   // ya preparado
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
    var q = find ? window.SW.fold(find.value.trim()) : "";
    var shown = 0;
    on = withUnknown(on);
    tree.querySelectorAll("li").forEach(function (li) {
      var byState = !on.length || on.some(function (f) {
        return li.hasAttribute("data-" + f) || li.hasAttribute("data-sub-" + f);
      });
      var own = (li.getAttribute("data-fold") || "").indexOf(q) >= 0;
      var byName = !q || own || Array.prototype.some.call(li.querySelectorAll("li[data-fold]"), function (c) {
        return c.getAttribute("data-fold").indexOf(q) >= 0;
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
      A.openDiagram(b.getAttribute("data-adv-diagram"));
    });
    scope.on(card, "keydown", function (e) {           // el nombre en el árbol, como un botón
      var b = e.target.closest(".adv-tn-name[data-adv-diagram]");
      if (!b || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      A.openDiagram(b.getAttribute("data-adv-diagram"));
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

  // Lo de aquí que usan los otros archivos de la página (por A, al llamarlo)
  Object.assign(A, { SEVERITIES, applyFilters, hasFilter, withUnknown });
})();
