// Grupos y App Roles de Entra ID en una sola tabla (Seguridad → Inicio de sesión → Entra ID → Usuarios y roles).
//
// Los ajustes siguen siendo dos y sus campos siguen en el formulario (ocultos con .gp-raw): el texto de los grupos
// permitidos (input[data-group-allowed], separado por comas) y las filas del mapeo (#mapping-table). Esta tabla solo
// los enseña juntos y los rellena: una fila por grupo o App Role con su tipo, «Puede entrar» (está en los grupos
// permitidos) y «Rol» (su fila del mapeo, o «sin rol propio»). Así los borradores, Descartar y Restablecer de forms.js
// siguen funcionando sobre los campos de verdad, y la tabla se vuelve a pintar cuando cambian.
//
// Encima, «Quién puede entrar»: cualquier usuario del tenant (los grupos permitidos vacíos; la columna no se ve) o
// solo los de las filas marcadas. Elegir lo segundo sin marcar ninguna no se puede guardar: vacío volvería a ser
// «cualquiera». Es un selector de botones, sin name: no se envía ni cuenta como cambio; lo que cambia es el campo.
//
// Debajo, un buscador con secciones para añadir filas: los App Roles de la aplicación (los de StorageWeb siempre,
// más los que tenga y se puedan leer), los grupos del directorio que empiezan por lo escrito y «usar lo escrito tal
// cual». Con el teclado: ↑ ↓, Intro y Esc. Los datos llegan en <script type="application/json" id="group-picker-config">.
(function () {
  "use strict";
  var config = document.getElementById("group-picker-config");
  var box = document.querySelector("[data-entra-groups]");
  if (!config || !box) return;
  var cfg = JSON.parse(config.textContent);
  var t = window.SW.t;
  var el = window.SW.el;
  var GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  var KINDS = { security: t("Security group"), m365: t("Microsoft 365"), group: t("Group") };
  var known = {};                       // id en minúsculas → {name, kind}
  Object.keys(cfg.known || {}).forEach(function (k) { known[k.toLowerCase()] = cfg.known[k]; });
  var roles = (cfg.suggest || []).map(function (v) { return { value: v, name: v, description: "" }; });
  var searches = {};                    // texto → promesa con {groups, readable}
  var menuSeq = 0;

  function low(s) { return String(s || "").trim().toLowerCase(); }

  // Los App Roles que tiene la aplicación (nombre y descripción), una vez al abrir la página
  var rolesLoaded = !cfg.roles ? Promise.resolve() : window.SW.getJSON(cfg.roles).then(function (data) {
    (data.roles || []).forEach(function (r) {
      var same = roles.filter(function (x) { return low(x.value) === low(r.value); })[0];
      if (same) { same.name = r.name || r.value; same.description = r.description || ""; }
      else roles.push({ value: r.value, name: r.name || r.value, description: r.description || "" });
    });
  }).catch(function () { /* sin poder leerlos: quedan los de StorageWeb */ });

  function search(text) {
    var key = low(text);
    if (!searches[key]) {
      searches[key] = window.SW.getJSON(cfg.search + "?q=" + encodeURIComponent(text.trim())).then(function (data) {
        (data.groups || []).forEach(function (g) { known[low(g.id)] = { name: g.name, kind: g.kind || "group" }; });
        return { groups: data.groups || [], readable: data.readable !== false };
      }).catch(function () { return { groups: [], readable: false }; });
    }
    return searches[key];
  }

  // Cómo se enseña un valor: {title, sub, kind: role | group | unknown | id, type (la columna Tipo)}
  function describe(value) {
    var v = String(value || "").trim();
    var info = known[low(v)];
    if (info) return { title: info.name, sub: v, kind: "group", type: KINDS[info.kind] || KINDS.group };
    if (!GUID.test(v)) {
      var role = roles.filter(function (r) { return low(r.value) === low(v); })[0];
      return { title: v, sub: role && role.description ? role.description : role && role.name !== role.value ? role.name : "",
               kind: "role", type: t("App Role") };
    }
    if (cfg.directory) return { title: v, sub: t("Not in the directory (deleted?)"), kind: "unknown", type: t("Unknown") };
    return { title: v, sub: "", kind: "id", type: t("Object ID") };
  }

  function icon(kind) {
    return window.SW.icon(kind === "role" ? "shield" : kind === "unknown" ? "alert" : "users", "icon-sm");
  }

  // El texto con lo buscado resaltado (sin HTML: nodos de texto y <mark>)
  function highlight(node, text, query) {
    var i = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1;
    if (i < 0) { node.appendChild(document.createTextNode(text)); return node; }
    node.appendChild(document.createTextNode(text.slice(0, i)));
    node.appendChild(el("mark", null, text.slice(i, i + query.length)));
    node.appendChild(document.createTextNode(text.slice(i + query.length)));
    return node;
  }

  function changed(target) {
    target.dispatchEvent(new Event("input", { bubbles: true }));     // la barra de guardar
    target.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // --------------------------------------------------------------------- el desplegable

  // Abre el desplegable bajo ``holder`` para lo escrito en ``input``. ``taken(value)``: si ya está (se marca y no se
  // elige); ``choose(value)``: al elegir.
  function Menu(holder, input, taken, choose) {
    var menu = el("div", "gp-menu");
    menu.id = "gp-menu-" + (++menuSeq);
    menu.setAttribute("role", "listbox");
    menu.hidden = true;
    holder.appendChild(menu);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", menu.id);
    var options = [];
    var active = -1;
    var timer = null;
    var seq = 0;

    function setActive(i) {
      options.forEach(function (o, n) { o.node.classList.toggle("is-active", n === i); });
      active = i;
      if (options[i]) {
        input.setAttribute("aria-activedescendant", options[i].node.id);
        options[i].node.scrollIntoView({ block: "nearest" });
      } else input.removeAttribute("aria-activedescendant");
    }
    function section(title) { menu.appendChild(el("div", "gp-sec", title)); }
    function note(text) { menu.appendChild(el("div", "gp-note", text)); }
    function option(value, title, sub, kind, query) {
      var done = taken(value);
      var node = el("div", "gp-opt" + (done ? " is-done" : ""));
      node.id = menu.id + "-" + menu.children.length;
      node.setAttribute("role", "option");
      if (done) node.setAttribute("aria-disabled", "true");
      node.appendChild(icon(kind));
      node.appendChild(highlight(el("span", "gp-name"), title, query));
      node.appendChild(el("span", "gp-side", done ? t("already added") : ""));
      node.appendChild(el("span", "gp-sub", sub));
      node.addEventListener("mousedown", function (e) { e.preventDefault(); });   // sin perder el foco
      node.addEventListener("click", function () { if (!done) pick(value); });
      menu.appendChild(node);
      if (!done) options.push({ node: node, value: value });
    }
    function pick(value) {
      close();
      choose(value);
    }
    function render(query, found) {
      menu.textContent = "";
      options = [];
      var q = query.trim();
      var matching = roles.filter(function (r) {
        return !q || low(r.value).indexOf(low(q)) >= 0 || low(r.name).indexOf(low(q)) >= 0;
      });
      if (matching.length) {
        section(t("App Roles of the application"));
        matching.forEach(function (r) {
          option(r.value, r.value, r.description || (r.name !== r.value ? r.name : t("App Role")), "role", q);
        });
      }
      if (cfg.search && q.length >= 2 && !GUID.test(q)) {
        section(t("Directory groups"));
        if (!found) note(t("Searching…"));
        else if (!found.readable) note(t("The directory cannot be read: type the Object ID."));
        else if (!found.groups.length) note(t("No group starts with «%(text)s».", { text: q }));
        else found.groups.forEach(function (g) {
          option(g.id, g.name, (KINDS[g.kind] || KINDS.group) + " · " + g.id, "group", q);
        });
      } else if (GUID.test(q) && known[low(q)]) {
        section(t("Directory groups"));
        option(q, known[low(q)].name, (KINDS[known[low(q)].kind] || KINDS.group) + " · " + q, "group", "");
      }
      var exists = options.some(function (o) { return low(o.value) === low(q); });
      if (q && !exists && !taken(q)) {
        section(t("Other"));
        option(q, t("Use «%(text)s» as it is", { text: q }),
               t("An App Role, or an Object ID that is not in the directory yet"), "unknown", "");
      }
      menu.hidden = !menu.children.length;
      input.setAttribute("aria-expanded", String(!menu.hidden));
      place();
      setActive(options.length ? 0 : -1);
    }
    // Que no se salga de la ventana (haría crecer la página): debajo si cabe; si no, donde haya más sitio, con su
    // propia barra de desplazamiento
    function place() {
      if (menu.hidden) return;
      var room = holder.getBoundingClientRect();
      var below = window.innerHeight - room.bottom - 12;
      var above = room.top - 12;
      menu.style.maxHeight = "";
      var wanted = Math.min(menu.scrollHeight, 340);
      var up = below < wanted && above > below;
      menu.classList.toggle("is-up", up);
      menu.style.maxHeight = Math.max(120, Math.min(340, up ? above : below)) + "px";
    }
    function refresh() {
      var query = input.value;
      var mine = ++seq;
      render(query, null);
      clearTimeout(timer);
      if (!cfg.search || query.trim().length < 2 || GUID.test(query.trim())) return;
      timer = setTimeout(function () {
        search(query).then(function (found) { if (mine === seq && !menu.hidden) render(query, found); });
      }, 250);
    }
    function open() {
      refresh();
      rolesLoaded.then(function () { if (document.activeElement === input && !menu.hidden) refresh(); });
    }
    function close() {
      clearTimeout(timer);
      seq++;
      menu.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    window.SW.pageOn(window, "resize", place);
    window.SW.pageOn(window, "scroll", place, true);
    input.addEventListener("focus", function () { if (!input.swQuiet) open(); });
    input.addEventListener("input", refresh);
    // Se cierra si el foco se va a otro sitio de la página; no si lo pierde la ventana entera (Alt+Tab, otra
    // ventana delante: el campo sigue teniendo el foco y el desplegable sigue ahí al volver)
    input.addEventListener("blur", function () {
      setTimeout(function () { if (document.activeElement !== input) close(); }, 120);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (menu.hidden) { open(); return; }
        if (!options.length) return;
        setActive((active + (e.key === "ArrowDown" ? 1 : options.length - 1)) % options.length);
      } else if (e.key === "Enter") {
        e.preventDefault();                                // nunca envía el formulario desde aquí
        if (!menu.hidden && options[active]) pick(options[active].value);
      } else if (e.key === "Escape" && !menu.hidden) {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    });
  }

  // --------------------------------------------------------------------- la tabla

  var allowed = box.querySelector("input[data-group-allowed]");
  var mapTable = document.getElementById("mapping-table");
  var addMapping = document.getElementById("add-mapping");
  var template = document.getElementById("mapping-row-template");
  if (!allowed || !mapTable || !addMapping || !template) return;
  var allowLocked = allowed.disabled;
  var mapLocked = addMapping.disabled;
  var roleOptions = Array.prototype.map.call(template.content.querySelectorAll("select option"), function (o) {
    return [o.value, o.textContent];
  });
  var pending = [];                     // filas añadidas sin «Puede entrar» ni rol (aún no se guardan en ningún sitio)
  var order = [];                       // las claves en el orden en que salieron: una fila no salta al cambiarla
  var saved = null;                     // lo guardado (al abrir la página): las filas que difieren se marcan
  var writing = false;                  // mientras la tabla escribe en los campos, no se repinta por sus eventos
  var mode = "any";                     // quién puede entrar: "any" (cualquiera del tenant) u "only" (los marcados)
  var before = [];                      // los marcados antes de pasar a «cualquiera», por si se vuelve

  function allowedList() {
    return allowed.value.split(",").map(function (s) { return s.trim(); })
      .filter(function (s, i, all) { return s && all.map(low).indexOf(low(s)) === i; });
  }
  function mappings() {
    return Array.prototype.filter.call(mapTable.querySelectorAll("tbody tr"), function (row) { return !row.hidden; })
      .map(function (row) {
        return { row: row, input: row.querySelector("input[name=mapping_group]"),
                 select: row.querySelector("select[name=mapping_role]") };
      }).filter(function (m) { return m.input && m.select && m.input.value.trim(); });
  }
  // Las filas: las del mapeo, en su orden; luego las de los grupos permitidos que no tengan rol; luego las pendientes
  function model() {
    var rows = [];
    var find = function (key) { return rows.filter(function (r) { return low(r.key) === low(key); })[0]; };
    mappings().forEach(function (m) {
      if (!find(m.input.value)) rows.push({ key: m.input.value.trim(), map: m, allowed: false });
    });
    allowedList().forEach(function (key) {
      var row = find(key);
      if (row) row.allowed = true;
      else rows.push({ key: key, map: null, allowed: true });
    });
    pending = pending.filter(function (key) { return !find(key); });
    pending.forEach(function (key) { rows.push({ key: key, map: null, allowed: false, pending: true }); });
    rows.forEach(function (r) { if (order.indexOf(low(r.key)) < 0) order.push(low(r.key)); });
    rows.sort(function (a, b) { return order.indexOf(low(a.key)) - order.indexOf(low(b.key)); });
    rows.forEach(function (r) {
      r.role = r.map ? r.map.select.value : "";
      var before = saved && saved[low(r.key)];
      r.changed = Boolean(saved) && (!before ? r.allowed || Boolean(r.role) : before.allowed !== r.allowed || before.role !== r.role);
    });
    return rows;
  }

  function write(fn) {
    writing = true;
    try { fn(); } finally { writing = false; }
    render();
  }
  function setAllowed(key, on) {
    write(function () {
      var list = allowedList().filter(function (v) { return low(v) !== low(key); });
      if (on) list.push(key);
      allowed.value = list.join(", ");
      changed(allowed);
    });
  }
  function setRole(row, role) {
    write(function () {
      if (row.map && !role) row.map.row.querySelector(".js-remove-row").click();     // forms.js: Descartar la devuelve
      else if (row.map) { row.map.select.value = role; changed(row.map.select); }
      else if (role) {
        addMapping.click();                                                          // forms.js: una fila nueva
        var rows = mapTable.querySelectorAll("tbody tr");
        var added = rows[rows.length - 1];
        added.querySelector("input[name=mapping_group]").value = row.key;
        added.querySelector("select[name=mapping_role]").value = role;
        changed(added.querySelector("input[name=mapping_group]"));
        changed(added.querySelector("select[name=mapping_role]"));
      }
      if (!role && !row.allowed && pending.indexOf(row.key) < 0) pending.push(row.key);
    });
  }
  function removeRow(row) {
    write(function () {
      pending = pending.filter(function (k) { return low(k) !== low(row.key); });
      if (row.allowed && !allowLocked) {
        allowed.value = allowedList().filter(function (v) { return low(v) !== low(row.key); }).join(", ");
        changed(allowed);
      }
      if (row.map && !mapLocked) row.map.row.querySelector(".js-remove-row").click();
    });
  }
  function setMode(next) {
    if (next === mode || allowLocked) return;
    write(function () {
      mode = next;
      if (mode === "any") { before = allowedList(); allowed.value = ""; }
      else allowed.value = before.join(", ");               // los de antes, si se había cambiado de idea
      changed(allowed);
    });
  }
  // Solo los marcados, sin ninguno marcado: no se puede guardar así
  function unfinished() { return mode === "only" && !allowedList().length; }
  function addRow(key) {
    write(function () {
      // Entra cualquiera: un grupo nuevo no lo cambia (solo se le puede poner un rol)
      if (mode === "only" && !allowLocked) {
        allowed.value = allowedList().concat([key]).join(", ");
        changed(allowed);
      } else pending.push(key);
    });
  }

  // La tabla, el buscador y la nota, después de los campos
  var table = el("table", "files gp-table");
  table.setAttribute("data-plain", "");
  table.setAttribute("data-no-columns", "");
  var head = el("thead");
  var headRow = el("tr");
  [t("Group or App Role"), t("Type"), t("Can sign in"), t("Role"), ""].forEach(function (title) {
    headRow.appendChild(el("th", null, title));
  });
  head.appendChild(headRow);
  table.appendChild(head);
  var body = el("tbody");
  table.appendChild(body);
  var adder = el("div", "gp-combo gp-adder");
  var finder = el("input");
  finder.type = "text";
  finder.autocomplete = "off";
  finder.placeholder = t("Add a group or App Role…");
  finder.setAttribute("aria-label", t("Add a group or App Role"));
  adder.appendChild(window.SW.icon("search", "icon-sm"));
  adder.appendChild(finder);
  var note = el("p", "small muted gp-note-line");
  var who = el("div", "gp-mode");
  var whoLabel = el("span", "gp-mode-label", t("Who can sign in"));
  whoLabel.id = "gp-mode-" + (++menuSeq);
  who.appendChild(whoLabel);
  var modes = el("div", "segmented");
  modes.setAttribute("role", "group");
  modes.setAttribute("aria-labelledby", whoLabel.id);
  var modeButtons = [["any", t("Any user of the tenant")], ["only", t("Only the checked ones")]]
    .map(function (m) {
      var b = el("button", "segment", m[1]);
      b.type = "button";
      b.setAttribute("data-mode", m[0]);
      b.disabled = allowLocked;
      b.addEventListener("click", function () { setMode(m[0]); });
      modes.appendChild(b);
      return b;
    });
  who.appendChild(modes);
  var warning = el("p", "field-error gp-unfinished",
                   t("Tick «Can sign in» in at least one row: with none, any user of the tenant would get in."));
  warning.setAttribute("role", "alert");
  var fields = box.querySelector(".gp-fields");
  fields.after(who);
  who.after(table);
  table.after(warning);
  // Debajo: el buscador y, a la derecha, «modificado» y Restablecer del mapeo (abajo, moveOrigin)
  var foot = el("div", "gp-foot");
  warning.after(foot);
  foot.appendChild(adder);
  foot.after(note);
  box.classList.add("is-joined");
  // Los títulos de los dos campos sobran (los dicen «Quién puede entrar» y las columnas), pero no lo que llevan: el
  // ancla del buscador (#f-…), «modificado» o el candado de config.json, y su Restablecer (forms.js busca la etiqueta
  // justo antes del botón: van juntos, en su orden). Los de los grupos permitidos, junto a «Quién puede entrar»; los
  // del mapeo, bajo la tabla a la derecha, tras «Rol:» (en la cabecera quedaban apretados)
  function moveOrigin(labelRow, into, title) {
    if (!labelRow) return;
    var holder = el("span", "gp-origin");
    if (title) holder.appendChild(el("span", "gp-origin-title", title));
    Array.prototype.slice.call(labelRow.children).forEach(function (child) { holder.appendChild(child); });
    // Sin «modificado» ni candado (el valor de serie), solo el ancla: no se ve
    if (!holder.querySelector(".origin")) holder.classList.add("is-plain");
    into.appendChild(holder);
  }
  moveOrigin(allowed.closest("label") && allowed.closest("label").querySelector(".label-row"), who);
  moveOrigin(box.querySelector(".gp-fields .mapping > .label-row"), foot, t("Role") + ":");
  if (allowLocked && mapLocked) adder.hidden = true;
  else Menu(adder, finder, function (value) {
    return model().some(function (r) { return low(r.key) === low(value); });
  }, function (value) {
    finder.value = "";
    addRow(value);
    // A lo siguiente que hay que decidir de esa fila: «Puede entrar» si se ve, si no su rol
    var next = body.querySelector("tr[data-key='" + CSS.escape(low(value)) + "'] [data-col='" +
                                  (mode === "only" && !allowLocked ? "allowed" : "role") + "']");
    if (next && !next.disabled) next.focus();
    else quietFocus();
  });
  // El foco en el buscador sin abrir su desplegable (abrirlo es para quien entra en él)
  function quietFocus() {
    finder.swQuiet = true;
    finder.focus();
    finder.swQuiet = false;
  }

  function render() {
    var focused = document.activeElement;
    var keep = focused && body.contains(focused) ? [focused.closest("tr").getAttribute("data-key"), focused.getAttribute("data-col")] : null;
    var rows = model();
    body.textContent = "";
    modeButtons.forEach(function (b) {
      var on = b.getAttribute("data-mode") === mode;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", String(on));
    });
    table.classList.toggle("is-any", mode === "any");
    warning.hidden = !unfinished();
    if (!rows.length) {
      var empty = el("tr", "row-empty");
      var cell = el("td", null, mode === "any"
        ? t("No groups or App Roles: any user of the tenant gets in, with the default role.")
        : t("Add the groups or App Roles whose users can sign in."));
      cell.colSpan = 5;
      empty.appendChild(cell);
      body.appendChild(empty);
    }
    rows.forEach(function (row) {
      var d = describe(row.key);
      var tr = el("tr", "gp-" + d.kind + (row.pending ? " is-pending" : "") + (row.changed ? " is-changed" : ""));
      tr.setAttribute("data-key", low(row.key));
      var cellWho = el("td");
      var two = el("div", "gp-who");
      two.title = row.key;
      two.appendChild(icon(d.kind));
      var text = el("div", "gp-two");
      text.appendChild(el("b", null, d.title));
      if (row.pending) {
        text.appendChild(el("span", "gp-sub gp-warn", mode === "any" ? t("No effect yet: choose a role.")
          : t("No effect yet: tick «Can sign in» or choose a role.")));
      }
      else if (d.sub) text.appendChild(el("span", "gp-sub", d.sub));
      two.appendChild(text);
      cellWho.appendChild(two);
      tr.appendChild(cellWho);
      var kind = el("td");
      kind.appendChild(el("span", "gp-kind gp-kind-" + d.kind, d.type));
      tr.appendChild(kind);
      var can = el("td");
      var check = el("input");
      check.type = "checkbox";
      check.checked = row.allowed;
      check.disabled = allowLocked;
      check.setAttribute("data-col", "allowed");
      check.setAttribute("aria-label", t("Can sign in") + ": " + d.title);
      check.addEventListener("change", function () { setAllowed(row.key, check.checked); });
      can.appendChild(check);
      tr.appendChild(can);
      var roleCell = el("td");
      var select = el("select");
      select.setAttribute("data-col", "role");
      select.setAttribute("aria-label", t("Role") + ": " + d.title);
      select.appendChild(new Option(t("— no role of its own —"), ""));
      roleOptions.forEach(function (o) { select.appendChild(new Option(o[1], o[0])); });
      select.value = row.role;
      select.disabled = mapLocked;
      select.addEventListener("change", function () { setRole(row, select.value); });
      roleCell.appendChild(select);
      tr.appendChild(roleCell);
      var actions = el("td");
      var x = el("button", "btn btn-small btn-ghost", "×");
      x.type = "button";
      x.setAttribute("data-col", "remove");
      x.setAttribute("aria-label", t("Remove %(name)s", { name: d.title }));
      x.disabled = (row.allowed && allowLocked) || (Boolean(row.map) && mapLocked);
      x.addEventListener("click", function () {
        // El foco, a la × de la fila que queda en su sitio (la siguiente o, si era la última, la anterior); sin
        // filas, al buscador, sin desplegarlo
        var near = tr.nextElementSibling || tr.previousElementSibling;
        var nearKey = near && near.getAttribute("data-key");
        removeRow(row);
        var target = nearKey && body.querySelector("tr[data-key='" + CSS.escape(nearKey) + "'] [data-col='remove']");
        if (target && !target.disabled) target.focus();
        else quietFocus();
      });
      actions.appendChild(x);
      tr.appendChild(actions);
      body.appendChild(tr);
    });
    note.textContent = mode === "only"
      ? t("Only users in the rows with «Can sign in» get in.")
      : t("Any user of the tenant gets in.");
    if (keep) {
      var again = body.querySelector("tr[data-key='" + CSS.escape(keep[0]) + "'] [data-col='" + keep[1] + "']");
      if (again) again.focus();
    }
  }
  saved = {};
  model().forEach(function (r) { saved[low(r.key)] = { allowed: r.allowed, role: r.role }; });
  mode = allowedList().length ? "only" : "any";
  render();
  rolesLoaded.then(render);             // las descripciones de los App Roles

  // Lo que cambia los campos desde fuera de la tabla (Descartar, Restablecer, un borrador): se vuelve a pintar
  function later() {
    if (writing) return;
    setTimeout(function () {
      mode = allowedList().length ? "only" : "any";        // lo que diga el campo (Descartar, Restablecer…)
      render();
    }, 0);
  }
  var observer = new MutationObserver(later);
  observer.observe(mapTable.querySelector("tbody"), { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  window.SW.onLeave(function () { observer.disconnect(); });
  ["input", "change", "swrestore"].forEach(function (type) {
    window.SW.pageOn(box, type, function (e) {
      if (e.target === allowed || mapTable.contains(e.target)) later();
    });
  });
  window.SW.pageOn(document, "reset", function () { pending = []; before = []; later(); }, true);
  // Guardar con «solo los marcados» y ninguno marcado: no se envía; se abre la pestaña y se dice por qué. Antes que
  // forms.js y softnav.js (en la captura del documento)
  window.SW.pageOn(document, "submit", function (e) {
    if (e.target !== allowed.form || !unfinished()) return;
    e.preventDefault();
    e.stopPropagation();
    reveal(who);
    warning.hidden = false;
    who.scrollIntoView({ block: "center" });
    modeButtons[1].focus();
    window.SW.notify(warning.textContent, "error");
  }, true);
  // Abre las pestañas (forms.js) que esconden ``node``: el botón de cada una está en el mismo orden que su panel
  function reveal(node) {
    for (var panel = node.closest(".tab-panel"); panel; panel = panel.parentNode.closest(".tab-panel")) {
      var group = panel.parentNode;
      var panels = Array.prototype.filter.call(group.children, function (c) { return c.classList.contains("tab-panel"); });
      var nav = group.querySelector(":scope > .tabs");
      var button = nav && nav.querySelectorAll("button.tab")[panels.indexOf(panel)];
      if (panel.hidden && button) button.click();
    }
  }
  allowed.swRenderTags = later;         // forms.js la llama tras Descartar, Restablecer o un borrador
  // Restablecer de forms.js cambia el valor sin avisar al campo: se repinta tras el clic
  window.SW.pageOn(box, "click", function (e) { if (e.target.closest(".js-reset-field")) later(); });
})();
