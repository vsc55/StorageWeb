// Panel de desarrollo: el CSS en vivo, una notificación de ejemplo, el contexto de las plantillas, los valores con
// forma (árbol, tablas y detalle) y ver lo tapado con el código de la terminal.
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ el CSS en vivo: se recarga solo al guardar
  var LIVE_KEY = "sw.dev.css-live", cssVersion = null;
  function liveCss() { try { return localStorage.getItem(LIVE_KEY) !== "0"; } catch (e) { return true; } }
  function setLiveCss(on) {
    try { localStorage.setItem(LIVE_KEY, on ? "1" : "0"); } catch (e) { /* nada */ }
    cssVersion = null;
    D.renderPanel();
  }
  function pollCss() {
    if (document.hidden || !liveCss()) return;
    D.devGet("/_dev/css-version").then(function (d) {
      if (cssVersion !== null && d.version > cssVersion) D.reloadCss();
      cssVersion = d.version;
    }).catch(function () { /* nada */ });
  }
  setInterval(pollCss, 1000);

  // ------------------------------------------------------------------ una notificación de ejemplo, al correo de prueba
  var notifyEvents = null, sampleEvent = null, sampleResult = null;
  function sampleBar() {
    var bar = D.el("div", "sw-dev-bar");
    if (!notifyEvents) {
      D.devGet("/_dev/notify").then(function (d) { notifyEvents = d.events; D.renderPanel(); }).catch(function () { notifyEvents = []; });
      return bar;
    }
    var sel = D.el("select", "sw-dev-select");
    sel.setAttribute("aria-label", "Aviso de ejemplo");
    notifyEvents.forEach(function (e) {
      var o = D.el("option", null, e.label + (e.personal ? " (personal)" : ""));
      o.value = e.key;
      if (e.key === sampleEvent) o.selected = true;
      sel.appendChild(o);
    });
    sel.addEventListener("change", function () { sampleEvent = sel.value; });
    bar.appendChild(D.el("span", "sw-dev-note", "Un aviso de ejemplo:"));
    bar.appendChild(sel);
    bar.appendChild(D.button("Escribirlo por todos los canales", function () {
      sampleEvent = sel.value;
      D.devPost("/_dev/notify", { event: sel.value }).then(function (d) { sampleResult = d; D.loadOutbox(); });
    }));
    if (sampleResult) {
      var failed = Object.keys(sampleResult.failed || {});
      bar.appendChild(D.el("span", "sw-dev-note" + (sampleResult.error || failed.length ? " is-warn" : ""),
        sampleResult.error || ("Escrito: " + (sampleResult.done || []).join(", ") +
                               (failed.length ? " · no se pudo: " + failed.map(function (k) { return k + " (" + sampleResult.failed[k] + ")"; }).join(", ") : ""))));
    }
    return bar;
  }

  // ------------------------------------------------------------------ el contexto de las plantillas
  // La página solo trae cuántas variables recibe cada plantilla: las variables se piden al abrirlo
  // (/_dev/contexts/<petición>?name=; el servidor guarda las de las últimas peticiones) y se recuerdan, como si
  // está abierto (el panel se repinta entero)
  var contextVars = {}, contextOpen = {};
  function contextNode(name, open) {
    var server = D.server();
    var count = (server.contexts || {})[name];
    if (count == null) return null;
    var key = server.request_id + ":" + name;
    var d = D.el("details", "sw-dev-ctx");
    d.appendChild(D.el("summary", null, "Lo que recibe " + name + " (" + count + " variables)"));
    function show() {
      var got = contextVars[key];
      if (got === undefined) {
        contextVars[key] = null;
        D.devGet("/_dev/contexts/" + server.request_id + "?name=" + encodeURIComponent(name))
          .then(function (data) { contextVars[key] = data.vars; D.renderPanel(); })
          .catch(function () { contextVars[key] = false; D.renderPanel(); });
      }
      if (got) d.appendChild(jsonView(got, "ctx:" + name));
      else d.appendChild(D.el("p", "sw-dev-note", got === false ? "Ya no está: el servidor guarda las de las últimas peticiones (recarga la página)." : "Cargando…"));
    }
    if (open || contextOpen[key]) { d.open = true; show(); }
    d.addEventListener("toggle", function () {
      contextOpen[key] = d.open;
      if (d.open && d.childNodes.length === 1) show();
    });
    return d;
  }

  // ------------------------------------------------------------------ los valores con forma: árbol, tablas y visor
  // Una tabla clave · tipo · valor donde cada objeto o lista se abre en su sitio (los de una o dos claves, ya
  // abiertos), una lista de objetos con las mismas claves se abre como tabla, y al pulsar una fila su valor entero
  // sale a la derecha con «Copiar JSON» y «Copiar ruta». Lo abierto y lo elegido se recuerdan mientras se repinta
  // el panel (``id``: Datos, Sesión, Almacenamiento, el contexto de cada plantilla).
  var jsonStates = {};
  var ISO_DATE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/;
  function jsonKind(v) {
    if (v === null || v === undefined) return "null";
    if (Array.isArray(v)) return "arr";
    if (typeof v === "object") return "obj";
    if (typeof v === "number") return "num";
    if (typeof v === "boolean") return "bool";
    if (ISO_DATE.test(v) && !isNaN(Date.parse(v))) return "date";
    return "str";
  }
  function composite(v) { var k = jsonKind(v); return k === "obj" || k === "arr"; }
  function typeChip(v) {
    var k = jsonKind(v);
    var label = { null: "nulo", arr: "lista [" + (v && v.length) + "]", obj: "objeto {" + (v && Object.keys(v).length) + "}",
                  num: "número", bool: "sí/no", date: "fecha", str: "texto" }[k];
    return D.el("span", "sw-dev-ty is-" + k, label);
  }
  function agoText(iso) {
    var mins = Math.round((Date.now() - Date.parse(iso)) / 60000), future = mins < 0;
    mins = Math.abs(mins);
    var text = mins < 1 ? "ahora" : mins < 60 ? mins + " min" : mins < 2880 ? Math.round(mins / 60) + " h" : Math.round(mins / 1440) + " d";
    return mins < 1 ? text : (future ? "dentro de " : "hace ") + text;
  }
  // Una hora en segundos (time.time()) en una clave que la nombra: «notify_test_at», «until», «exp»…
  var TIME_KEY = /(^|[_-])(at|until|exp|time|ts|since)$/i;
  function scalarNode(v, key) {
    var k = jsonKind(v);
    if (k === "null") return D.el("span", "sw-dev-v-null", "nulo");
    if (k === "bool") return D.el("span", "sw-dev-v-bool", v ? "sí" : "no");
    // una hora: en una clave que la nombra o, si tiene decimales (time.time()), en cualquiera
    if (k === "num" && v > 1e9 && v < 4e9 && ((key !== undefined && TIME_KEY.test(String(key))) || v % 1 !== 0)) {
      var when = new Date(v * 1000), stamp = D.el("span");
      stamp.appendChild(D.el("span", "sw-dev-v-num", String(v)));
      stamp.appendChild(D.el("span", "sw-dev-v-hint", when.toLocaleString() + " · " + agoText(when.toISOString())));
      return stamp;
    }
    if (k === "num") return D.el("span", "sw-dev-v-num", String(v));
    if (/^•+$/.test(v)) return D.el("span", "sw-dev-v-mask", v);
    if (k === "date") {
      var box = D.el("span");
      box.appendChild(D.el("span", "sw-dev-v-date", v));
      box.appendChild(D.el("span", "sw-dev-v-hint", agoText(v)));
      return box;
    }
    return D.el("span", "sw-dev-v-str", v);
  }
  function previewText(v) {
    if (Array.isArray(v)) {
      if (!v.length) return "[]";
      if (v.every(function (x) { return !composite(x); })) {
        var text = "[" + v.map(function (x) { return x === null ? "nulo" : String(x); }).join(", ") + "]";
        return text.length > 80 ? text.slice(0, 80) + "…]" : text;
      }
      return "[" + v.length + " × {" + Object.keys(v[0] || {}).slice(0, 6).join(", ") + "}]";
    }
    var keys = Object.keys(v);
    return keys.length ? "{" + keys.slice(0, 8).join(", ") + (keys.length > 8 ? ", …" : "") + "}" : "{}";
  }
  function sameShape(list) {
    if (!Array.isArray(list) || list.length < 2 || !list.every(function (x) { return jsonKind(x) === "obj"; })) return false;
    var keys = Object.keys(list[0]).join("|");
    return list.every(function (x) { return Object.keys(x).join("|") === keys; });
  }
  function childPath(parent, key, isArray) {
    if (isArray) return parent + "[" + key + "]";
    return parent ? parent + "." + key : String(key);
  }
  function valueAt(root, path) {
    var parts = path.match(/[^.[\]]+|\[\d+\]/g) || [];
    // la primera parte es la clave de arriba (puede llevar puntos: se busca tal cual)
    if (Object.prototype.hasOwnProperty.call(root, path)) return root[path];
    var v = root;
    for (var i = 0; i < parts.length && v !== undefined; i++) {
      var p = parts[i];
      v = /^\[\d+\]$/.test(p) ? v[parseInt(p.slice(1), 10)] : v[p];
    }
    return v;
  }
  function objectsTable(list) {
    var cols = Object.keys(list[0]);
    var t = D.el("table", "sw-dev-nest");
    var tr = D.el("tr");
    tr.appendChild(D.el("th", null, "#"));
    cols.forEach(function (c) { tr.appendChild(D.el("th", null, c)); });
    t.appendChild(tr);
    list.forEach(function (item, i) {
      var row = D.el("tr");
      row.appendChild(D.el("td", "sw-dev-idx", String(i)));
      cols.forEach(function (c) {
        var td = D.el("td");
        td.appendChild(composite(item[c]) ? D.el("span", "sw-dev-preview", previewText(item[c])) : scalarNode(item[c], c));
        row.appendChild(td);
      });
      t.appendChild(row);
    });
    return t;
  }
  // El valor entero, con sangría y colores (el visor de la derecha)
  function prettyNode(v, indent, key) {
    var frag = document.createDocumentFragment(), pad = new Array(indent + 1).join("  ");
    if (!composite(v)) { frag.appendChild(scalarNode(v, key)); return frag; }
    var arr = Array.isArray(v), keys = arr ? v.map(function (_x, i) { return i; }) : Object.keys(v);
    frag.appendChild(D.el("span", "sw-dev-v-punct", arr ? "[" : "{"));
    keys.forEach(function (k, i) {
      frag.appendChild(document.createTextNode("\n" + pad + "  "));
      if (!arr) { frag.appendChild(D.el("span", "sw-dev-v-key", k)); frag.appendChild(D.el("span", "sw-dev-v-punct", ": ")); }
      frag.appendChild(prettyNode(v[k], indent + 1, arr ? undefined : k));
      if (i < keys.length - 1) frag.appendChild(D.el("span", "sw-dev-v-punct", ","));
    });
    if (keys.length) frag.appendChild(document.createTextNode("\n" + pad));
    frag.appendChild(D.el("span", "sw-dev-v-punct", arr ? "]" : "}"));
    return frag;
  }
  function jsonView(root, id) {
    root = root || {};
    var state = jsonStates[id] || (jsonStates[id] = { open: {}, sel: null });
    var box = D.el("div", "sw-dev-json");
    var keys = Object.keys(root);
    if (!keys.length) { box.appendChild(D.el("p", "sw-dev-empty", "Nada todavía.")); return box; }
    var anyComposite = false;
    function isOpen(path, v) {
      if (state.open[path] !== undefined) return state.open[path];
      return !Array.isArray(v) && Object.keys(v).length <= 2;      // lo pequeño, ya abierto
    }
    function walkAll(v, path, open) {
      Object.keys(v).forEach(function (k) {
        var p = childPath(path, k, Array.isArray(v));
        if (composite(v[k])) { state.open[p] = open; if (!sameShape(v[k])) walkAll(v[k], p, open); }
      });
    }
    var tbody = D.el("tbody");
    function rows(obj, depth, prefix) {
      var arr = Array.isArray(obj), list = arr ? obj.map(function (_x, i) { return i; }) : Object.keys(obj);
      list.forEach(function (key) {
        var v = obj[key], path = childPath(prefix, key, arr), many = composite(v);
        if (many) anyComposite = true;
        var opened = many && isOpen(path, v);
        var tr = D.el("tr", "sw-dev-json-row" + (state.sel === path ? " is-selected" : ""));
        tr.style.setProperty("--depth", depth);
        var k = D.el("td", "sw-dev-json-k");
        if (many) {
          var tw = D.el("button", "sw-dev-twisty", opened ? "▾" : "▸");
          tw.type = "button";
          tw.setAttribute("aria-label", (opened ? "Cerrar " : "Abrir ") + path);
          tw.addEventListener("click", function (e) { e.stopPropagation(); state.open[path] = !opened; D.renderPanel(); });
          k.appendChild(tw);
        } else {
          k.appendChild(D.el("span", "sw-dev-twisty"));
        }
        k.appendChild(arr ? D.el("span", "sw-dev-idx", "[" + key + "]") : D.el("span", null, String(key)));
        tr.appendChild(k);
        var ty = D.el("td", "sw-dev-json-t");
        ty.appendChild(typeChip(v));
        tr.appendChild(ty);
        var val = D.el("td", "sw-dev-json-v");
        if (!many && id === "session" && typeof v === "string" && /^•+$/.test(v)) val.appendChild(maskedNode("session", path));
        else if (!many) val.appendChild(scalarNode(v, arr ? undefined : key));
        else if (!opened) val.appendChild(D.el("span", "sw-dev-preview", previewText(v)));
        else if (sameShape(v)) val.appendChild(objectsTable(v));
        tr.appendChild(val);
        var c = D.el("td", "sw-dev-copy-col");
        var cp = D.el("button", "sw-dev-row-copy", "⧉");
        cp.type = "button";
        cp.title = "Copiar el valor";
        cp.addEventListener("click", function (e) { e.stopPropagation(); D.copyText(many ? JSON.stringify(v, null, 2) : String(v), cp, "✓"); });
        c.appendChild(cp);
        tr.appendChild(c);
        tr.addEventListener("click", function () {
          if (state.sel === null) state.reveal = true;            // se abre el visor: que la fila siga a la vista
          state.sel = state.sel === path ? null : path;
          state.dscroll = 0;
          state.hit = 0;
          D.renderPanel();
        });
        tbody.appendChild(tr);
        if (opened && !sameShape(v)) rows(v, depth + 1, path);
      });
    }
    rows(root, 0, "");
    if (anyComposite) {
      var bar = D.el("div", "sw-dev-bar");
      bar.appendChild(D.button("Abrir todo", function () { walkAll(root, "", true); D.renderPanel(); }));
      bar.appendChild(D.button("Cerrar todo", function () { walkAll(root, "", false); D.renderPanel(); }));
      bar.appendChild(D.el("span", "sw-dev-note", "Pulsa una fila para verla entera a la derecha"));
      box.appendChild(bar);
    }
    var grid = D.el("div", "sw-dev-json-grid" + (state.sel !== null ? " has-detail" : ""));
    var t = D.el("table", "sw-dev-table sw-dev-json-table");
    var head = D.el("tr");
    ["clave", "tipo", "valor", ""].forEach(function (h) { head.appendChild(D.el("th", h ? null : "sw-dev-copy-col", h)); });
    t.appendChild(D.el("thead")).appendChild(head);
    t.appendChild(tbody);
    var left = D.el("div", "sw-dev-json-list");
    left.appendChild(t);
    grid.appendChild(left);
    if (state.sel !== null) {
      left._scrollTo = state.reveal ? undefined : (state.scroll || 0);
      left._reveal = !!state.reveal;
      state.reveal = false;
      left.addEventListener("scroll", function () { state.scroll = left.scrollTop; });
    }
    if (state.sel !== null) {
      var chosen = valueAt(root, state.sel);
      var detail = D.el("div", "sw-dev-json-detail");
      var dh = D.el("div", "sw-dev-bar");
      var name = D.el("button", "sw-dev-json-path", state.sel);
      name.type = "button";
      name.title = "Copiar la ruta";
      name.addEventListener("click", function () {
        D.copyText(state.sel, null);
        name.classList.add("is-done");
        setTimeout(function () { name.classList.remove("is-done"); }, 1200);
      });
      dh.appendChild(name);
      dh.appendChild(typeChip(chosen));
      var copyJson = D.iconButton("copy", "Copiar JSON", function () { D.copyFromIcon(JSON.stringify(chosen, null, 2), copyJson); });
      dh.appendChild(copyJson);
      var close = D.iconButton("x", "Cerrar el visor", function () { state.sel = null; D.renderPanel(); }, "sw-dev-close-view");
      close.title = "Cerrar el visor";
      dh.appendChild(close);
      detail.appendChild(dh);
      var pre = D.el("pre", "sw-dev-pre sw-dev-json-pre");
      pre.appendChild(prettyNode(chosen, 0, String(state.sel).split(/[.[]/).pop()));
      pre._scrollTo = state.dscroll || 0;
      pre.addEventListener("scroll", function () { state.dscroll = pre.scrollTop; });
      dh.insertBefore(finderOf(state, id, pre, chosen), dh.children[2]);
      detail.appendChild(pre);
      grid.appendChild(detail);
    }
    box.appendChild(grid);
    return box;
  }
  // Buscar en el valor del visor: resalta lo que coincide (sin distinguir mayúsculas), cuenta, y ↑ ↓ / Enter /
  // Mayús+Enter van de una a otra; Esc lo vacía. Lo buscado se queda al repintar el panel
  function markHits(pre, query) {
    var hits = [];
    if (!query) return hits;
    var needle = query.toLowerCase(), nodes = [];
    var walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
    for (var n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
    nodes.forEach(function (node) {
      var text = node.data, low = text.toLowerCase(), at = low.indexOf(needle);
      if (at < 0) return;
      var frag = document.createDocumentFragment(), last = 0;
      while (at >= 0) {
        frag.appendChild(document.createTextNode(text.slice(last, at)));
        var mark = D.el("mark", "sw-dev-hit", text.slice(at, at + needle.length));
        hits.push(mark);
        frag.appendChild(mark);
        last = at + needle.length;
        at = low.indexOf(needle, last);
      }
      frag.appendChild(document.createTextNode(text.slice(last)));
      node.parentNode.replaceChild(frag, node);
    });
    return hits;
  }
  function finderOf(state, id, pre, chosen) {
    var bar = D.el("span", "sw-dev-json-find");
    var findButton = D.iconButton("search", state.findOpen ? "Cerrar la búsqueda" : "Buscar en el valor", function () {
      state.findOpen = !state.findOpen;
      if (!state.findOpen) state.query = "";
      else state.focusFind = true;
      D.renderPanel();
    }, state.findOpen ? "is-on sw-dev-magnifier" : "sw-dev-magnifier");
    bar.appendChild(findButton);
    if (!state.findOpen) return bar;
    var input = D.el("input");
    input.type = "search";
    input.placeholder = "Buscar en el valor…";
    input.setAttribute("aria-label", "Buscar en el valor");
    input.dataset.focusKey = "json-find:" + id;
    input.value = state.query || "";
    var count = D.el("span", "sw-dev-note");
    var hits = [];
    function current(scroll) {
      hits.forEach(function (h, i) { h.classList.toggle("is-current", i === state.hit); });
      count.textContent = !state.query ? "" : hits.length ? (state.hit + 1) + "/" + hits.length : "sin coincidencias";
      count.classList.toggle("is-warn", !!state.query && !hits.length);
      var h = hits[state.hit];
      if (!scroll || !h) return;
      var r = h.getBoundingClientRect(), c = pre.getBoundingClientRect();
      if (r.top < c.top + 8 || r.bottom > c.bottom - 8) pre.scrollTop += r.top - c.top - pre.clientHeight / 3;
      state.dscroll = pre.scrollTop;
    }
    function search(scroll) {
      pre.textContent = "";
      pre.appendChild(prettyNode(chosen, 0, String(state.sel).split(/[.[]/).pop()));
      hits = markHits(pre, state.query);
      if (state.hit >= hits.length) state.hit = 0;
      current(scroll);
    }
    function step(by) {
      if (!hits.length) return;
      state.hit = (state.hit + by + hits.length) % hits.length;
      current(true);
    }
    input.addEventListener("input", function () { state.query = input.value; state.hit = 0; search(true); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); step(e.shiftKey ? -1 : 1); }
      else if (e.key === "ArrowDown") { e.preventDefault(); step(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); step(-1); }
      else if (e.key === "Escape") {
        e.preventDefault();
        if (input.value) { input.value = ""; state.query = ""; search(false); }
        else { state.findOpen = false; D.renderPanel(); }               // vacío: Esc la cierra
      }
    });
    bar.appendChild(input);
    var up = D.button("↑", function () { step(-1); }, "is-mini");
    up.title = "Anterior (Mayús+Enter)";
    var down = D.button("↓", function () { step(1); }, "is-mini");
    down.title = "Siguiente (Enter)";
    bar.appendChild(up);
    bar.appendChild(down);
    bar.appendChild(count);
    state.hit = state.hit || 0;
    if (state.query) search(false);          // repintado: lo buscado, sin mover el scroll (se recupera solo)
    if (state.focusFind) {                   // recién abierta: el cursor, en el cuadro
      state.focusFind = false;
      Promise.resolve().then(function () { input.focus(); });
    }
    return bar;
  }

  // ------------------------------------------------------------------ ver lo tapado (con el código de la terminal)
  // Un «••••» de la sesión o de un ajuste se muestra al pulsarlo, si este navegador está desbloqueado (el código que
  // escribe serve --dev en la terminal al arrancar, 15 min). El valor se pide al servidor en ese momento: no va en la
  // página, ni en «Copiar todo»
  var revealed = {};
  D.unlockAsk = null;
  var unlockError = "";
  function unmaskedUntil() { return (D.devState().unmasked_until || 0) * 1000; }
  function revealKey(source, path) { return source + "|" + path; }
  function askReveal(source, path) {
    if (unmaskedUntil() <= Date.now()) { D.unlockAsk = { source: source, path: path }; unlockError = ""; D.renderPanel(); return; }
    D.devPost("/_dev/reveal", { source: source, path: path }).then(function (d) {
      if (d.locked) { D.info.server.dev.unmasked_until = 0; D.unlockAsk = { source: source, path: path }; }
      else if (d.error) revealed[revealKey(source, path)] = { error: d.error };
      else revealed[revealKey(source, path)] = { value: d.value };
      D.renderPanel();
    });
  }
  function maskedNode(source, path) {
    var got = revealed[revealKey(source, path)];
    if (got && !got.error) {
      var box = D.el("span", "sw-dev-revealed");
      var v = got.value;
      box.appendChild(composite(v) ? D.el("span", "sw-dev-v-str", JSON.stringify(v)) : scalarNode(v));
      var hide = D.el("button", "sw-dev-mask-btn", "ocultar");
      hide.type = "button";
      hide.addEventListener("click", function (e) { e.stopPropagation(); delete revealed[revealKey(source, path)]; D.renderPanel(); });
      box.appendChild(hide);
      return box;
    }
    var b = D.el("button", "sw-dev-mask-btn is-masked", "•••• mostrar");
    b.type = "button";
    b.title = got && got.error ? got.error : "Mostrar el valor (pide el código de la terminal la primera vez)";
    b.addEventListener("click", function (e) { e.stopPropagation(); askReveal(source, path); });
    return b;
  }
  function unlockBar() {
    var bar = D.el("div", "sw-dev-bar sw-dev-unlock");
    bar.appendChild(D.el("span", "sw-dev-note", "Para ver lo tapado, escribe el «Debugger PIN» que salió en la terminal al arrancar serve --dev:"));
    var input = D.el("input");
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.placeholder = "123-456-789";
    input.setAttribute("aria-label", "Código de la terminal");
    input.dataset.focusKey = "unlock";
    function send() {
      D.devPost("/_dev/unlock", { code: input.value }).then(function (d) {
        if (d.error) { unlockError = d.error; D.renderPanel(); return; }
        D.info.server.dev = D.info.server.dev || {};
        D.info.server.dev.unmasked_until = d.until;
        var ask = D.unlockAsk;
        D.unlockAsk = null;
        unlockError = "";
        if (ask) askReveal(ask.source, ask.path); else D.renderPanel();
      });
    }
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); send(); }
      else if (e.key === "Escape") { D.unlockAsk = null; D.renderPanel(); }
    });
    bar.appendChild(input);
    bar.appendChild(D.button("Desbloquear 15 min", send, "is-on"));
    bar.appendChild(D.button("Cancelar", function () { D.unlockAsk = null; D.renderPanel(); }));
    if (unlockError) bar.appendChild(D.el("span", "sw-dev-note is-bad", unlockError));
    Promise.resolve().then(function () { if (document.activeElement !== input) input.focus(); });
    return bar;
  }
  function unmaskedBar() {
    var left = Math.round((unmaskedUntil() - Date.now()) / 60000);
    var bar = D.el("div", "sw-dev-bar sw-dev-unlock is-open");
    bar.appendChild(D.el("span", "sw-dev-note is-warn", "Se puede ver lo tapado en este navegador (" + Math.max(1, left) + " min más). Pulsa un «••••» para verlo."));
    bar.appendChild(D.button("Bloquear ya", function () {
      D.devPost("/_dev/lock").then(function () { D.info.server.dev.unmasked_until = 0; revealed = {}; D.renderPanel(); });
    }));
    return bar;
  }

  // Lo que guarda la aplicación en localStorage: si es JSON, con su forma
  function storeValues() {
    var raw = D.storeKeys(), out = {};
    Object.keys(raw).forEach(function (k) {
      var v = raw[k];
      try { out[k] = /^[[{]/.test(v) || /^(true|false|null|-?\d)/.test(v) ? JSON.parse(v) : v; } catch (e) { out[k] = v; }
    });
    return out;
  }

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { contextNode, jsonView, liveCss, maskedNode, sampleBar, setLiveCss, storeValues, unlockBar,
    unmaskedBar, unmaskedUntil });
})();
