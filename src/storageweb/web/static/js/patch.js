// Poner al día una parte de la página tocando solo lo que ha cambiado (lo que se renueva solo: live.js, jobs.js): se
// compara la de ahora con la que acaba de llegar del servidor y cambia un texto, una tarjeta, una columna de un gráfico o
// entra una fila; lo que sigue igual ni se toca. Así no parpadea, y se conserva el foco, lo marcado, lo desplegado y lo
// que se está escribiendo.
//
//   SW.patch(ahora, nueva)                  una parte; devuelve true si algo se dejó sin cambiar porque se está usando
//   SW.patchParts("#a, #b", documento)      varias, con las de una página ya traída (SW.pageDocument):
//                                           {found, missing, held}: cuántas, si alguna está solo en una de las dos
//                                           páginas (otra disposición: la página se trae entera) y si se dejó algo
//
// En las plantillas: data-key en lo que tiene identidad (una fila, una tarjeta: así se sabe que es la misma aunque cambie
// de sitio), data-live-keep en lo que rellena un script (los botones de una tabla), que se deja como está, y
// data-live-own="class hidden" en lo que un script cambia: esos atributos son suyos y no se comparan.
(function () {
  "use strict";
  var SW = window.SW;
  // Lo que ponen los scripts, no el servidor: no cuenta como un cambio
  var OWN_ATTRIBUTES = ["style"];
  var OWN_CLASSES = ["has-columns", "is-wide", "is-new"];
  var LIMIT = 250000;                                   // de más nodos × nodos, se emparejan por orden

  function isBlank(node) { return node.nodeType === 3 && !node.nodeValue.trim(); }
  function childrenOf(el) {
    return Array.prototype.filter.call(el.childNodes, function (n) { return n.nodeType === 1 || (n.nodeType === 3 && !isBlank(n)); });
  }
  function ownOf(el) { return (el.getAttribute("data-live-own") || "").split(" "); }
  function classesOf(el) {
    return (el.getAttribute("class") || "").split(/\s+/).filter(function (c) { return c && OWN_CLASSES.indexOf(c) < 0; });
  }
  // De qué nodo se trata, sin mirar lo que dice: su clave o, sin ella, la etiqueta con su primera clase
  function identity(node) {
    if (node.nodeType !== 1) return "#text";
    var key = node.getAttribute("data-key") || node.getAttribute("data-more-group") || node.id;
    return node.nodeName + (key ? "#" + key : "." + (classesOf(node)[0] || ""));
  }
  function words(node) {
    if (node.nodeName === "NOSCRIPT") return "";
    return node.textContent.replace(/\s+/g, " ").trim();
  }
  // Una fila de una tabla ya preparada (tables.js pone las columnas en el orden de cada uno): lo que dice, sin orden
  function rowWords(row) { return Array.prototype.map.call(row.cells, words).sort().join("|"); }

  function attributes(el) {
    var own = ownOf(el);
    return el.getAttributeNames().filter(function (name) {
      return OWN_ATTRIBUTES.indexOf(name) < 0 && own.indexOf(name) < 0 && name !== "class" && !(name === "open" && el.nodeName === "DETAILS");
    });
  }
  function sameAttributes(a, b) {
    var mine = attributes(a);
    return mine.length === attributes(b).length &&
      (ownOf(a).indexOf("class") >= 0 || classesOf(a).join(" ") === classesOf(b).join(" ")) &&
      mine.every(function (name) { return a.getAttribute(name) === b.getAttribute(name); });
  }
  function copyAttributes(a, b) {
    attributes(a).forEach(function (name) { if (!b.hasAttribute(name)) a.removeAttribute(name); });
    attributes(b).forEach(function (name) { if (a.getAttribute(name) !== b.getAttribute(name)) a.setAttribute(name, b.getAttribute(name)); });
    if (ownOf(a).indexOf("class") >= 0) return;
    var own = OWN_CLASSES.filter(function (c) { return a.classList.contains(c); });
    var classes = classesOf(b).concat(own).join(" ");
    if (classes) a.setAttribute("class", classes); else a.removeAttribute("class");
  }

  var FIELD = "input:not([type=hidden]), select, textarea";
  function all(root, selector) {
    var found = Array.prototype.slice.call(root.querySelectorAll(selector));
    return root.matches(selector) ? [root].concat(found) : found;
  }
  function isTick(field) { return field.type === "checkbox" || field.type === "radio"; }
  function isEdited(field) {
    if (field.nodeName === "SELECT") {
      return Array.prototype.some.call(field.options, function (o) { return o.selected !== o.defaultSelected; }) &&
        Array.prototype.some.call(field.options, function (o) { return o.defaultSelected; });
    }
    return isTick(field) ? field.checked !== field.defaultChecked : field.value !== field.defaultValue;
  }
  // ¿Se está usando? Un campo escrito o con el foco, un desplegable o una ventana abiertos: no se cambia debajo
  function inUse(el) {
    if (el.nodeType !== 1) return false;
    if (all(el, "details.popover[open], dialog[open]").length) return true;
    return all(el, FIELD).some(function (field) {
      return !isTick(field) && (field === document.activeElement || isEdited(field));
    });
  }
  // Una fila que se abre (tables.js, data-detail-toggle) o la de detalle que tiene debajo: si estaba abierta, la nueva también
  function keepOpenRow(from, to) {
    if (from.hasAttribute("data-detail")) { to.hidden = from.hidden; return; }
    var was = from.querySelector("[data-detail-toggle]"), button = to.querySelector("[data-detail-toggle]");
    if (!was || !button || was.getAttribute("aria-expanded") !== "true") return;
    button.setAttribute("aria-expanded", "true");
    to.classList.add("is-open");
  }
  // Lo que la persona marcó o desplegó, y el foco, pasan a la pieza que ocupa su sitio
  function carryOver(from, to) {
    var ticks = {};
    all(from, "input[type=checkbox], input[type=radio]").forEach(function (f) {
      if (isEdited(f)) ticks[f.name + "=" + f.value] = f.checked;
    });
    all(to, "input[type=checkbox], input[type=radio]").forEach(function (f) {
      if ((f.name + "=" + f.value) in ticks) f.checked = ticks[f.name + "=" + f.value];
    });
    var opened = all(from, "details"), fresh = all(to, "details");
    if (opened.length === fresh.length) fresh.forEach(function (d, i) { d.open = opened[i].open; });
    if (from.nodeName === "TR") keepOpenRow(from, to);
  }
  function focusables(root) { return all(root, "a[href], button, input, select, textarea, summary, [tabindex]"); }

  // Qué nodo de ahora es cada uno de los nuevos: los que dicen lo mismo, en orden (la secuencia más larga); entre medias,
  // los que son la misma cosa aunque digan otra
  function pair(mine, theirs, wordsOf) {
    var out = new Array(theirs.length).fill(-1);
    var a = mine.map(function (n) { return identity(n) + "|" + wordsOf(n); });
    var b = theirs.map(function (n) { return identity(n) + "|" + wordsOf(n); });
    var start = 0, endA = a.length, endB = b.length;
    while (start < endA && start < endB && a[start] === b[start]) { out[start] = start; start++; }
    while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) out[--endB] = --endA;
    var n = endA - start, m = endB - start;
    if (n && m && n * m <= LIMIT) {
      var longest = [];
      for (var i = n; i >= 0; i--) {
        longest[i] = new Array(m + 1).fill(0);
        for (var j = m - 1; i < n && j >= 0; j--) {
          longest[i][j] = a[start + i] === b[start + j] ? longest[i + 1][j + 1] + 1 : Math.max(longest[i + 1][j], longest[i][j + 1]);
        }
      }
      for (var x = 0, y = 0; x < n && y < m;) {
        if (a[start + x] === b[start + y]) { out[start + y] = start + x; x++; y++; }
        else if (longest[x + 1][y] >= longest[x][y + 1]) x++;
        else y++;
      }
    }
    var used = {};
    out.forEach(function (at) { if (at >= 0) used[at] = true; });
    // Lo que tiene clave se busca en toda la lista (puede haber cambiado de sitio); lo demás, solo entre sus vecinos
    var byKey = {};
    mine.forEach(function (node, at) { if (!used[at] && node.nodeType === 1 && identity(node).indexOf("#") > 0) byKey[identity(node)] = at; });
    var from = 0;
    for (var t = 0; t < theirs.length; t++) {
      if (out[t] >= 0) { from = out[t] + 1; continue; }
      var who = identity(theirs[t]);
      if (who in byKey) { out[t] = byKey[who]; used[byKey[who]] = true; delete byKey[who]; continue; }
      for (var k = from; k < mine.length && !used[k]; k++) {
        if (identity(mine[k]) === who) { out[t] = k; used[k] = true; from = k + 1; break; }
      }
    }
    return out;
  }

  // Ilumina una fila que acaba de llegar sin recargar; se apaga sola (.is-new, css/files/03-listing.css)
  SW.markNew = function (row) {
    row.classList.add("is-new");
    setTimeout(function () { row.classList.remove("is-new"); }, 4000);
    return row;
  };

  SW.patch = function (old, fresh) {
    var now = old, changed = false, held = false;
    var bodies = [];                                    // los <tbody> con filas nuevas: tables.js las coloca y las ordena

    function replace(a, b) {
      if (inUse(a)) { held = true; return a; }
      var node = document.importNode(b, true);
      var focus = a.contains(document.activeElement) ? focusables(a).indexOf(document.activeElement) : -1;
      if (a.nodeType === 1 && b.nodeType === 1) carryOver(a, node);
      a.replaceWith(node);
      if (node.nodeType === 1) SW.wire(node);
      var again = focus >= 0 && focusables(node)[focus];
      if (again) again.focus({ preventScroll: true });
      if (a === old) now = node;
      changed = true;
      return node;
    }
    function compare(a, b) {
      if (a.nodeType !== 1) {
        if (words(a) !== words(b)) { a.nodeValue = b.nodeValue; changed = true; }
        return a;
      }
      // <noscript>: en la página es texto y en la que llega, elementos. Y lo que una pestaña ya ha traído (data-tab-load) no
      // vuelve a su «Cargando…»
      if (a.hasAttribute("data-live-keep") || a.nodeName === "NOSCRIPT") return a;
      if (b.hasAttribute("data-tab-load") && !a.hasAttribute("data-tab-load")) return a;
      if (a.nodeName !== b.nodeName) return replace(a, b);
      if (a.nodeName === "TABLE" && a.dataset.tableReady === "1") return compareTable(a, b);
      if (a.nodeName === "TBODY" && a.parentElement && a.parentElement.dataset.tableReady === "1") { compareChildren(a, b, true); return a; }
      if (a.nodeName === "SCRIPT") {                            // datos (JSON): quien los usa los lee cada vez
        if (a.textContent !== b.textContent) { a.textContent = b.textContent; changed = true; }
        return a;
      }
      // Lo que lleva dentro un campo o una plantilla no son nodos que se puedan cambiar sueltos
      if (/^(TEXTAREA|SELECT|TEMPLATE)$/.test(a.nodeName)) return a.isEqualNode(b) ? a : replace(a, b);
      if (!sameAttributes(a, b)) {
        // Una pieza sin nada dentro (una barra con su altura, un campo) se cambia entera: la prepara su componente
        if (a !== old && !a.firstElementChild) return replace(a, b);
        copyAttributes(a, b);
        changed = true;
      }
      compareChildren(a, b, false);
      return a;
    }
    function compareTable(a, b) {
      var heads = function (table) { return table.tHead && table.tHead.rows[0] ? table.tHead.rows[0].cells.length : 0; };
      if (heads(a) !== heads(b) || a.tBodies.length !== b.tBodies.length) return replace(a, b);
      Array.prototype.forEach.call(a.tBodies, function (body, i) { compareChildren(body, b.tBodies[i], true); });
      return a;
    }
    // Los hijos de un nodo, uno a uno; ``rows``: las filas de una tabla preparada (se cambia la fila entera, y las nuevas se iluminan)
    function compareChildren(a, b, rows) {
      var mine = childrenOf(a), theirs = childrenOf(b);
      var pairs = pair(mine, theirs, rows ? rowWords : words);
      var entered = false;
      mine.forEach(function (node, i) {
        if (pairs.indexOf(i) >= 0 || (node.nodeType === 1 && node.hasAttribute("data-live-keep"))) return;
        if (inUse(node)) { held = true; return; }
        node.remove();
        changed = true;
      });
      var placed = mine.filter(function (node, i) { return pairs.indexOf(i) >= 0; });
      var last = null;
      // ¿Está ya justo detrás de la anterior? (los blancos y lo que se ha dejado, entre medias, no cuentan)
      function inPlace(node) {
        var at = last ? last.nextSibling : a.firstChild;
        while (at && at !== node && placed.indexOf(at) < 0) at = at.nextSibling;
        return at === node;
      }
      function put(node) { a.insertBefore(node, last ? last.nextSibling : a.firstChild); }
      theirs.forEach(function (child, i) {
        var node = pairs[i] >= 0 ? mine[pairs[i]] : null;
        if (!node) {
          node = document.importNode(child, true);
          put(node);
          // El espacio de delante separa dos piezas en la misma línea
          if (!rows && child.previousSibling && isBlank(child.previousSibling)) a.insertBefore(document.createTextNode(" "), node);
          if (rows && child.hasAttribute("data-key")) SW.markNew(node);
          if (node.nodeType === 1) SW.wire(node);
          changed = entered = true;
        } else {
          if (!inPlace(node)) { put(node); changed = true; }
          if (!rows) node = compare(node, child);
          // (la ficha que pide una fila al abrirse no viene con la lista: la pone al día quien la pidió, tables.js)
          else if (!(node.nodeType === 1 && node.hasAttribute("data-detail-load")) && rowWords(node) !== rowWords(child)) {
            var other = replace(node, child);
            entered = entered || other !== node;
            node = other;
          }
        }
        last = node;
      });
      if (rows && entered) bodies.push(a);
    }

    compare(old, fresh);
    bodies.forEach(function (body) { if (body !== now) announce(body); });
    if (changed) announce(now);
    return held;
  };
  function announce(node) { document.dispatchEvent(new CustomEvent("sw:content", { detail: node })); }

  // Avisa además con «sw:patched» (detail = la página nueva): lo que no está en ninguna parte y también cambia (el punto
  // de una pestaña, admin/forms.js)
  SW.patchParts = function (selectors, fresh) {
    var result = { found: 0, missing: false, held: false };
    var pairs = SW.splitSelectors(selectors).map(function (sel) { return [document.querySelector(sel), fresh.querySelector(sel)]; });
    result.missing = pairs.some(function (p) { return !p[0] !== !p[1]; });
    if (result.missing) return result;
    pairs.forEach(function (p) {
      if (!p[0]) return;
      if (SW.patch(p[0], p[1])) result.held = true;
      result.found++;
    });
    document.dispatchEvent(new CustomEvent("sw:patched", { detail: fresh }));
    return result;
  };
})();
