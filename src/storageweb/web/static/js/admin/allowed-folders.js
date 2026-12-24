// Sistema → Almacenamiento → Disco del servidor → Permitidas: la lista de carpetas permitidas
// (storage.allowed_folders), vista de dos maneras que se eligen arriba y se recuerdan en el navegador:
//   · Tabla: una fila por carpeta (lo que tiene dentro, su espacio, ×), las sugeridas y las que quedan fuera como
//     filas aparte con «Permitir», y la fila de añadir al final.
//   · Árbol: cada disco con las carpetas en uso y las permitidas, cada nivel con un interruptor que permite lo que
//     cuelga de él (y quita las permitidas que quedan debajo, que ya sobran); lo permitido, teñido.
// Lo que se sabe viene de #allowed-info: ``allowed`` (cada permitida guardada: su ruta real, si existe, su espacio),
// ``used`` (las carpetas de StorageWeb en el disco), ``suggested`` y ``disks``. Qué queda dentro y fuera se calcula
// aquí, con la lista tal como está escrita (también la de un borrador).
//
// El campo de verdad sigue siendo el <textarea> (oculto): es lo que se envía y lo que ven los borradores, Descartar
// y Restablecer de admin/forms.js, que repinta con textarea.swRenderTags(). Sin JavaScript, se ve y se edita el
// <textarea>. [data-allow-all] (el aviso «sin restricción») pone las sugeridas; [data-allow-one] (en las vistas)
// añade una.
(function () {
  "use strict";
  var SW = window.SW;
  var t = SW.t;
  var ABSOLUTE = /^([a-zA-Z]:[\\/]|\/|\\\\)/;
  var VIEW_KEY = "sw.allowed-view";
  var VIEWS = ["table", "tree"];
  var SHOWN_INSIDE = 4;              // carpetas en uso que se nombran en una fila; el resto, «y N más»

  // ---------------------------------------------------------------- rutas (Windows o POSIX, por su forma)
  function windows(path) { return /^[a-zA-Z]:/.test(path) || path.indexOf("\\\\") === 0 || path.indexOf("\\") >= 0; }
  function sepOf(path) { return windows(path) ? "\\" : "/"; }
  // La ruta para comparar: un solo separador, sin el del final y, en Windows, en minúsculas
  function norm(path) {
    var sep = sepOf(path);
    var out = path.replace(/[\\/]+/g, sep);
    if (path.indexOf("\\\\") === 0) out = "\\" + out;                       // \\equipo\recurso
    out = out.replace(/[\\/]+$/, "");
    return windows(path) ? out.toLowerCase() : out;
  }
  function inside(path, base) {
    var a = norm(path), b = norm(base);
    return a === b || a.indexOf(b + sepOf(path)) === 0 || (b === "" && a.indexOf("/") === 0);
  }
  // Las partes de una ruta: la raíz (D:\, /, \\equipo\recurso) y las carpetas
  function parts(path) {
    var sep = sepOf(path), m;
    if (path.indexOf("\\\\") === 0) {
      var bits = path.slice(2).split(/[\\/]+/).filter(Boolean);
      return { root: "\\\\" + bits.slice(0, 2).join("\\") + "\\", segs: bits.slice(2), sep: sep };
    }
    if ((m = /^([a-zA-Z]:)[\\/]*(.*)$/.exec(path))) {
      return { root: m[1].toUpperCase() + "\\", segs: m[2].split(/[\\/]+/).filter(Boolean), sep: sep };
    }
    return { root: "/", segs: path.split("/").filter(Boolean), sep: sep };
  }

  SW.component("[data-allowed-folders]", function (box, scope) {
    var field = box.querySelector("textarea[name=storage_allowed_folders]");
    var holder = box.querySelector(".allowed-view");
    var adder = box.querySelector(".allowed-add");
    var input = adder && adder.querySelector("input");
    var switcher = box.querySelector(".allowed-views");
    if (!field || !holder) return;
    var locked = field.disabled;
    var info = {};
    try { info = JSON.parse((document.getElementById("allowed-info") || {}).textContent || "{}"); } catch (e) { info = {}; }
    var known = info.allowed || {};
    var used = info.used || [];
    var view = VIEWS.indexOf(SW.store(VIEW_KEY)) >= 0 ? SW.store(VIEW_KEY) : "table";

    var lines = function () {
      return field.value.split(/\r?\n/).map(function (x) { return x.trim(); }).filter(Boolean);
    };
    var real = function (line) { return (known[line] && known[line].shown) || line; };
    var has = function (path) { return lines().some(function (x) { return norm(real(x)) === norm(path); }); };

    // Lo que resulta de la lista escrita: cada permitida con las carpetas en uso que tiene dentro, las que quedan
    // fuera (solo con lista) y las sugeridas que aún no están cubiertas (sin lista)
    function state() {
      var items = lines();
      var allowed = items.map(function (line) {
        return { line: line, path: real(line), info: known[line] || null,
                 rows: used.filter(function (r) { return inside(r.path, real(line)); }) };
      });
      var covered = function (path) { return allowed.some(function (a) { return inside(path, a.path); }); };
      var outside = items.length ? used.filter(function (r) { return !covered(r.path); }) : [];
      var suggested = items.length ? [] : (info.suggested || []).map(function (path) {
        return { path: path, rows: used.filter(function (r) { return inside(r.path, path); }) };
      });
      return { allowed: allowed, outside: outside, suggested: suggested, covered: covered };
    }

    function el(tag, cls, text) { return SW.el(tag, cls || "", text); }
    function icon(name) { return SW.icon(name, "icon-sm"); }
    function kindIcon(row) { return row.kind === "share" ? "share" : row.kind === "user" ? "user" : "home"; }
    function badgeOf(a) {
      var k = a.info;
      if (!k) return el("span", "badge", t("new: checked when saving"));
      if (k.network) return el("span", "badge", t("network: not checked"));
      if (k.exists === false) return el("span", "badge badge-err", t("does not exist"));
      if (a.rows.length) return el("span", "badge allowed-used", t("In use: %(num)s", { num: a.rows.length }));
      return el("span", "badge", t("unused"));
    }
    function button(label, data, cls) {
      var b = el("button", cls || "btn btn-small", "");
      b.type = "button";
      Object.keys(data).forEach(function (k) { b.dataset[k] = data[k]; });
      if (data.allowOne !== undefined) b.appendChild(icon("check"));
      b.appendChild(document.createTextNode(label));
      return b;
    }
    function removeButton(line) {
      var b = el("button", "btn btn-small btn-icon");
      b.type = "button";
      b.setAttribute("aria-label", t("Remove %(path)s", { path: line }));
      b.title = b.getAttribute("aria-label");
      b.dataset.allowRemove = line;
      b.appendChild(icon("x"));
      return b;
    }
    // «Compartido, Proyectos y 2 más»
    function namesOf(rows) {
      if (!rows.length) return t("nothing of StorageWeb inside");
      var names = rows.slice(0, SHOWN_INSIDE).map(function (r) { return r.label; }).join(", ");
      return rows.length > SHOWN_INSIDE ? t("%(names)s and %(num)s more", { names: names, num: rows.length - SHOWN_INSIDE }) : names;
    }
    function freeOf(a) { return a.info && a.info.free ? t("%(size)s free", { size: a.info.free }) : ""; }

    // ---------------------------------------------------------------- Tabla
    function table(s) {
      var wrap = el("div", "table-scroll");
      var tbl = el("table", "files allowed-table");
      tbl.dataset.plain = "";
      var head = el("tr");
      [t("Folder"), t("What is inside"), t("Space"), ""].forEach(function (h) { head.appendChild(el("th", "", h)); });
      tbl.appendChild(el("thead")).appendChild(head);
      var body = tbl.appendChild(el("tbody"));
      function row(cls, iconName, path, mark, what, space, action) {
        var tr = body.appendChild(el("tr", cls));
        var first = tr.appendChild(el("td")).appendChild(el("span", "allowed-path"));
        first.appendChild(icon(iconName));
        first.appendChild(el("code", "", path));
        if (mark) first.appendChild(mark);
        tr.appendChild(el("td", "muted small", what));
        tr.appendChild(el("td", "muted small", space));
        var last = tr.appendChild(el("td", "allowed-actions"));
        if (action) last.appendChild(action);
      }
      s.allowed.forEach(function (a) {
        row("", "folder", a.line, badgeOf(a), namesOf(a.rows), freeOf(a), locked ? null : removeButton(a.line));
      });
      s.suggested.forEach(function (g) {
        row("is-suggested", "folder", g.path, el("span", "badge badge-warn", t("suggested")), namesOf(g.rows), "",
            locked ? null : button(t("Allow"), { allowOne: g.path }));
      });
      s.outside.forEach(function (r) {
        row("is-outside", kindIcon(r), r.path, el("span", "badge badge-err", t("outside")), r.label, "",
            locked ? null : button(t("Allow"), { allowOne: r.path }));
      });
      if (!s.allowed.length && !s.suggested.length) {
        var empty = body.appendChild(el("tr", "row-empty"));
        empty.appendChild(el("td", "muted small", t("No allowed folders: any folder of the server is valid."))).colSpan = 4;
      }
      if (adder) {
        var last = body.appendChild(el("tr", "allowed-add-row"));
        var cell = last.appendChild(el("td"));
        cell.colSpan = 4;
        cell.appendChild(adder);
      }
      wrap.appendChild(tbl);
      return wrap;
    }

    // ---------------------------------------------------------------- Árbol
    function tree(s) {
      var nodes = {};           // por ruta normalizada
      var tops = [];
      function node(path, name, depth) {
        var key = norm(path);
        if (!nodes[key]) {
          nodes[key] = { key: key, path: path, name: name, depth: depth, kids: [], rows: [], line: null };
          return { n: nodes[key], fresh: true };
        }
        return { n: nodes[key], fresh: false };
      }
      function place(path) {
        var p = parts(path);
        var got = node(p.root, p.root, 0);
        if (got.fresh) tops.push(got.n);
        var current = got.n, full = p.root;
        p.segs.forEach(function (seg, i) {
          full = full.replace(/[\\/]$/, "") + p.sep + seg;
          var next = node(full, seg, i + 1);
          if (next.fresh) current.kids.push(next.n);
          current = next.n;
        });
        return current;
      }
      used.forEach(function (r) { place(r.path).rows.push(r); });
      s.allowed.forEach(function (a) { place(a.path).line = a.line; });
      (info.suggested || []).forEach(function (path) { place(path); });

      // Sin lista, las sugeridas (las que bastaría permitir) se marcan
      var suggested = {};
      s.suggested.forEach(function (g) { suggested[norm(g.path)] = true; });
      var list = el("ul", "allowed-tree");
      var disks = info.disks || [];
      function draw(n, level, label, ancestorAllowed) {
        // Una cadena de carpetas sin nada propio se junta en una línea: «Source\StorageWeb»
        while (!n.rows.length && n.line === null && n.kids.length === 1 && level > 0) {
          var kid = n.kids[0];
          label = label + sepOf(n.path) + kid.name;
          n = kid;
        }
        var isRoot = level === 0;
        var allowedHere = n.line !== null;
        var inAllowed = ancestorAllowed || allowedHere;
        var li = list.appendChild(el("li", "allowed-node"));
        li.style.setProperty("--level", level);
        if (allowedHere) li.classList.add("is-allowed");
        else if (ancestorAllowed) li.classList.add("is-inside");
        else if (n.rows.length && s.allowed.length) li.classList.add("is-outside");
        li.appendChild(icon(isRoot ? "server" : n.rows.length ? kindIcon(n.rows[0]) : "folder"));
        li.appendChild(el(isRoot ? "strong" : "code", "allowed-node-name", label));
        if (isRoot) {
          var disk = disks.filter(function (d) { return norm(d.name) === norm(n.path); })[0];
          if (disk && disk.free) li.appendChild(el("span", "muted small", t("%(size)s free", { size: disk.free })));
        }
        n.rows.forEach(function (r) { li.appendChild(el("span", "allowed-node-use", r.label)); });
        if (!ancestorAllowed && n.rows.length && s.allowed.length) li.appendChild(el("span", "badge badge-err", t("outside")));
        if (suggested[n.key]) li.appendChild(el("span", "badge badge-warn", t("suggested")));
        if (ancestorAllowed && !allowedHere && !n.rows.length) li.appendChild(el("span", "muted small", t("inside an allowed one")));
        if (!ancestorAllowed || allowedHere) {
          var sw = el("button", "allowed-switch");
          sw.type = "button";
          sw.setAttribute("role", "switch");
          sw.setAttribute("aria-checked", allowedHere ? "true" : "false");
          sw.setAttribute("aria-label", allowedHere ? t("Remove %(path)s", { path: n.path }) : t("Allow %(path)s", { path: n.path }));
          sw.title = sw.getAttribute("aria-label");
          sw.disabled = locked;
          sw.dataset.allowToggle = allowedHere ? n.line : n.path;
          sw.dataset.allowed = allowedHere ? "1" : "";
          li.appendChild(sw);
        }
        n.kids.slice().sort(function (a, b) { return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1; })
          .forEach(function (k) { draw(k, level + 1, k.name, inAllowed); });
      }
      tops.forEach(function (n) { draw(n, 0, n.name, false); });
      var wrap = el("div", "allowed-tree-box");
      if (!tops.length) wrap.appendChild(el("p", "muted small", t("No allowed folders: any folder of the server is valid.")));
      wrap.appendChild(list);
      if (adder) wrap.appendChild(adder);
      return wrap;
    }

    function render() {
      if (adder) adder.remove();               // cada vista lo pone en su sitio
      var s = state();
      holder.textContent = "";
      holder.appendChild(view === "tree" ? tree(s) : table(s));
      if (adder) adder.hidden = false;
      if (switcher) {
        switcher.querySelectorAll("[data-allowed-view]").forEach(function (b) {
          var on = b.dataset.allowedView === view;
          b.classList.toggle("is-active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
      }
    }

    // Cambia la lista como si se hubiera escrito: la barra de guardar y los borradores lo ven
    function set(items) {
      field.value = items.join("\n");
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
      render();
    }
    function add(path, quiet) {
      path = String(path || "").trim();
      if (!path) return false;
      if (!ABSOLUTE.test(path)) {
        SW.notify(t("Write an absolute path (it starts with / or a drive letter)."), "error");
        return false;
      }
      if (has(path)) {
        if (!quiet) SW.notify(t("It is already in the list."), "info");
        return false;
      }
      set(lines().concat([path]));
      return true;
    }

    box.querySelector(".allowed-raw").hidden = true;
    holder.hidden = false;
    // Lo que ya enseñan las vistas: la lista de sugeridas del aviso y la de las que quedan fuera
    box.querySelectorAll(".allowed-suggested, .allowed-outside").forEach(function (x) { x.hidden = true; });
    if (switcher) switcher.hidden = false;
    field.swRenderTags = render;           // forms.js: tras recuperar un borrador, Descartar o Restablecer
    render();

    scope.on(box, "click", function (e) {
      var pick = e.target.closest("[data-allowed-view]");
      if (pick) {
        view = pick.dataset.allowedView;
        SW.store(VIEW_KEY, view);
        render();
        return;
      }
      var remove = e.target.closest("[data-allow-remove]");
      if (remove) {
        var gone = remove.dataset.allowRemove;
        set(lines().filter(function (x) { return x !== gone; }));
        return;
      }
      var toggle = e.target.closest("[data-allow-toggle]");
      if (toggle) {
        var path = toggle.dataset.allowToggle;
        if (toggle.dataset.allowed) {
          set(lines().filter(function (x) { return x !== path; }));
        } else {
          // Permitir una carpeta deja de lado las permitidas que quedan dentro: ya sobran
          set(lines().filter(function (x) { return !inside(real(x), path); }).concat([path]));
          SW.notify(t("Added: save to keep it"), "info");
        }
        return;
      }
      if (e.target.closest("[data-allow-add]") && add(input.value)) input.value = "";
    });
    // «Permitir» de las vistas, del aviso y de la pestaña En uso (fuera de esta tarjeta, en la misma página)
    scope.on(document, "click", function (e) {
      var all = e.target.closest("[data-allow-all]");
      if (all) {
        var wanted = [];
        try { wanted = JSON.parse(all.dataset.allowAll); } catch (err) { wanted = []; }
        set(wanted);
        all.disabled = true;
        SW.notify(t("Added: save to keep it"), "info");
        return;
      }
      var one = e.target.closest("[data-allow-one]");
      if (one) {
        if (add(one.dataset.allowOne, true)) SW.notify(t("Added: save to keep it"), "info");
      }
    });
    if (input) {
      scope.on(input, "keydown", function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();                    // no envía el formulario: añade
        if (add(input.value)) input.value = "";
      });
    }
  });
})();
