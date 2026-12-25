// Grupos (y App Roles de Entra ID) en una sola tabla, con «Puede entrar» y «Rol»: la de cada método de inicio de sesión que trae
// grupos (Seguridad → Inicio de sesión → Entra ID → Usuarios y roles; PAM, con los grupos del sistema). Una por
// [data-group-roles="<id de su configuración>"], con sus campos dentro: el de los grupos permitidos
// (input[data-group-allowed]), la tabla del mapeo ([data-gp-map], filas con «…mapping_group» y «…mapping_role») y su
// «Añadir» ([data-add-row], admin/forms.js). Su configuración (<script type="application/json" id=…>): ``search``
// (groups.directory_search del método), ``plain`` (grupos por nombre, sin App Roles ni Object IDs: PAM), ``known_groups``
// (lo que se sabe de los grupos ya puestos: name, kind y, si se sabe, count = cuántas cuentas), ``details``
// (groups.directory_details: los nombres de los Object IDs ya puestos, pedidos después de pintar la página, que nunca
// espera al directorio; también los de [data-group-ref] de la página, como «Quién entra») y ``text`` (los textos
// propios del método; sin ellos, los de Entra ID).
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
// cual». Con el teclado: ↑ ↓, Intro y Esc. Los datos llegan en <script type="application/json" id="group-picker-config-<clave>">.
// El buscador de grupos ([data-group-roles]) es un componente (SW.component, common.js): se prepara también si llega sin recargar, y lo que engancha
// fuera de él (document, window) se va con él.
(function () {
  "use strict";
  // Los ids de lo que se crea (el menú, «Quién puede entrar»): uno para todas las tablas de la página (la de cada
  // proveedor: OIDC, Entra ID, SAML); por tabla se repetían
  var menuSeq = 0;
  window.SW.component("[data-group-roles]", function (box, scope) {
  var config = document.getElementById(box.getAttribute("data-group-roles"));
  if (!config) return;
  var cfg = JSON.parse(config.textContent);
  var t = window.SW.t;
  var plain = Boolean(cfg.plain);       // grupos por nombre (PAM): sin App Roles ni Object IDs
  // Los textos propios del método (cfg.text, ya traducidos por la página); si no, los de Entra ID
  function tx(key, fallback) { return (cfg.text && cfg.text[key]) || fallback; }
  function accounts(n) { return n === 1 ? t("1 account") : t("%(num)s accounts", { num: n }); }
  var el = window.SW.el;
  var KINDS = { security: t("Security group"), m365: t("Microsoft 365"), group: t("Group") };
  var known = {};                       // id en minúsculas → {label, kind}
  Object.keys(cfg.known_groups || {}).forEach(function (k) { known[k.toLowerCase()] = cfg.known_groups[k]; });
  // Los App Roles que se ofrecen siempre: su valor o, si se sabe ya (SAML de Entra ID: los de StorageWeb, sin poder
  // leer la aplicación), {value, description}
  var roles = (cfg.suggest || []).map(function (v) {
    return typeof v === "string" ? { value: v, label: v, description: "" }
      : { value: v.value, label: v.label || v.value, description: v.description || "" };
  });
  var searches = {};                    // texto → promesa con {groups, readable}
  // Los nombres de los grupos ya puestos aún no han llegado (``details_url``): hasta entonces, un Object ID sin nombre es
  // eso, no «no está en el directorio»
  var detailsDone = !cfg.details_url;

  var keyOf = window.SW.key;

  // Los App Roles que tiene la aplicación (nombre y descripción), una vez al abrir la página
  var rolesLoaded = !cfg.roles_url ? Promise.resolve() : window.SW.getJSON(cfg.roles_url).then(function (data) {
    (data.roles || []).forEach(function (r) {
      var same = roles.filter(function (x) { return keyOf(x.value) === keyOf(r.value); })[0];
      if (same) { same.label = r.label || r.value; same.description = r.description || ""; }
      else roles.push({ value: r.value, label: r.label || r.value, description: r.description || "" });
    });
  }).catch(function () { /* sin poder leerlos: quedan los de StorageWeb */ });

  function search(text) {
    var key = keyOf(text);
    if (!searches[key]) {
      // Lo buscado en el cuerpo de un POST, nunca en la URL (quedaría en los registros del proxy y del servidor)
      searches[key] = window.SW.getJSON(cfg.search_url, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: text.trim() })
      }).then(function (data) {
        (data.groups || []).forEach(function (g) {
          known[keyOf(g.external_id)] = { label: g.label, kind: g.kind || "group", count: g.count };
        });
        return { groups: data.groups || [], readable: data.readable !== false };
      }).catch(function () { return { groups: [], readable: false }; });
    }
    return searches[key];
  }

  // Cómo se enseña un valor: {title, detail, kind: role | group | unknown | id, type (la columna Tipo)}
  function describe(value) {
    var v = String(value || "").trim();
    var info = known[keyOf(v)];
    if (plain) {
      // Por nombre: el que no esté en el sistema se avisa (si se pudo leer)
      if (info) return { title: v, detail: info.count != null ? accounts(info.count) : "", kind: "group", type: tx("type", t("Group")) };
      return cfg.directory ? { title: v, detail: tx("missing", t("Not on this server")), kind: "unknown", type: tx("type", t("Group")) }
        : { title: v, detail: "", kind: "group", type: tx("type", t("Group")) };
    }
    if (info) return { title: info.label, detail: v, kind: "group", type: KINDS[info.kind] || KINDS.group };
    if (!window.SW.isGuid(v)) {
      var role = roles.filter(function (r) { return keyOf(r.value) === keyOf(v); })[0];
      return { title: v, detail: role && role.description ? role.description : role && role.label !== role.value ? role.label : "",
               kind: "role", type: t("App Role") };
    }
    if (cfg.directory && detailsDone) return { title: v, detail: t("Not in the directory (deleted?)"), kind: "unknown", type: t("Unknown") };
    return { title: v, detail: "", kind: "id", type: t("Object ID") };
  }

  function iconOf(kind) { return kind === "role" ? "shield" : kind === "unknown" ? "alert" : "users"; }
  function kindIcon(kind) { return window.SW.icon(iconOf(kind), "icon-sm"); }

  function changed(target) {
    target.dispatchEvent(new Event("input", { bubbles: true }));     // la barra de guardar
    target.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // --------------------------------------------------------------------- el desplegable (admin/combo.js)

  // Lo que ofrece el buscador para lo escrito: los App Roles que coinciden, los grupos del directorio que empiezan
  // por ello (``found``, cuando llegan) y «usar lo escrito tal cual»
  function renderMenu(query, found, ui) {
    var q = query.trim();
    var offered = [];
    var option = function (value, title, detail, kind, mark) {
      offered.push(keyOf(value));
      ui.option(value, title, detail, iconOf(kind), mark);
    };
    if (plain) {
      if (searchable(query)) {
        ui.section(tx("groups", t("Directory groups")));
        if (!found) ui.note(t("Searching…"));
        else if (!found.readable) ui.note(tx("unreadable", t("The directory cannot be read: type the Object ID.")));
        else if (!found.groups.length) ui.note(t("No group starts with «%(text)s».", { text: q }));
        else found.groups.forEach(function (g) {
          option(g.external_id, g.label, g.count != null ? accounts(g.count) : "", "group", q);
        });
      }
      if (q && offered.indexOf(keyOf(q)) < 0) {
        ui.section(t("Other"));
        option(q, t("Use «%(text)s» as it is", { text: q }), tx("use_as", t("A group that is not on this server (yet)")), "unknown", "");
      }
      return;
    }
    var matching = roles.filter(function (r) {
      return !q || keyOf(r.value).indexOf(keyOf(q)) >= 0 || keyOf(r.label).indexOf(keyOf(q)) >= 0;
    });
    if (matching.length) {
      ui.section(t("App Roles of the application"));
      matching.forEach(function (r) {
        option(r.value, r.value, r.description || (r.label !== r.value ? r.label : t("App Role")), "role", q);
      });
    }
    if (searchable(query)) {
      ui.section(t("Directory groups"));
      if (!found) ui.note(t("Searching…"));
      else if (!found.readable) ui.note(t("The directory cannot be read: type the Object ID."));
      else if (!found.groups.length) ui.note(t("No group starts with «%(text)s».", { text: q }));
      else found.groups.forEach(function (g) {
        option(g.external_id, g.label, (KINDS[g.kind] || KINDS.group) + " · " + g.external_id, "group", q);
      });
    } else if (window.SW.isGuid(q) && known[keyOf(q)]) {
      ui.section(t("Directory groups"));
      option(q, known[keyOf(q)].label, (KINDS[known[keyOf(q)].kind] || KINDS.group) + " · " + q, "group", "");
    }
    if (q && offered.indexOf(keyOf(q)) < 0) {
      ui.section(t("Other"));
      option(q, t("Use «%(text)s» as it is", { text: q }),
             t("An App Role, or an Object ID that is not in the directory yet"), "unknown", "");
    }
  }
  function searchable(query) {
    var q = query.trim();
    if (plain) return Boolean(cfg.search_url);           // los del sistema son pocos: también sin escribir nada
    return Boolean(cfg.search_url) && q.length >= 2 && !window.SW.isGuid(q);
  }

  // --------------------------------------------------------------------- la tabla

  var allowed = box.querySelector("input[data-group-allowed]");
  var mapTable = box.querySelector("[data-gp-map]");
  var addMapping = box.querySelector("[data-add-row]");
  var template = addMapping && document.getElementById(addMapping.getAttribute("data-row-template"));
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
      .filter(function (s, i, all) { return s && all.map(keyOf).indexOf(keyOf(s)) === i; });
  }
  function mappings() {
    return Array.prototype.filter.call(mapTable.querySelectorAll("tbody tr"), function (row) { return !row.hidden; })
      .map(function (row) {
        return { row: row, input: row.querySelector("input[name$=mapping_group]"),
                 select: row.querySelector("select[name$=mapping_role]") };
      }).filter(function (m) { return m.input && m.select && m.input.value.trim(); });
  }
  // Las filas: las del mapeo, en su orden; luego las de los grupos permitidos que no tengan rol; luego las pendientes
  function model() {
    var rows = [];
    var find = function (key) { return rows.filter(function (r) { return keyOf(r.key) === keyOf(key); })[0]; };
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
    rows.forEach(function (r) { if (order.indexOf(keyOf(r.key)) < 0) order.push(keyOf(r.key)); });
    rows.sort(function (a, b) { return order.indexOf(keyOf(a.key)) - order.indexOf(keyOf(b.key)); });
    rows.forEach(function (r) {
      r.role = r.map ? r.map.select.value : "";
      var before = saved && saved[keyOf(r.key)];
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
      var list = allowedList().filter(function (v) { return keyOf(v) !== keyOf(key); });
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
        added.querySelector("input[name$=mapping_group]").value = row.key;
        added.querySelector("select[name$=mapping_role]").value = role;
        changed(added.querySelector("input[name$=mapping_group]"));
        changed(added.querySelector("select[name$=mapping_role]"));
      }
      if (!role && !row.allowed && pending.indexOf(row.key) < 0) pending.push(row.key);
    });
  }
  function removeRow(row) {
    write(function () {
      pending = pending.filter(function (k) { return keyOf(k) !== keyOf(row.key); });
      if (row.allowed && !allowLocked) {
        allowed.value = allowedList().filter(function (v) { return keyOf(v) !== keyOf(row.key); }).join(", ");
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
  [tx("column", t("Group or App Role")), t("Type"), t("Can sign in"), t("Role"), ""].forEach(function (title) {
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
  finder.placeholder = tx("add", t("Add a group or App Role…"));
  finder.setAttribute("aria-label", tx("add", t("Add a group or App Role")));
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
  var modeButtons = [["any", tx("any", t("Any user of the tenant"))], ["only", t("Only the checked ones")]]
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
                   tx("unfinished", t("Tick «Can sign in» in at least one row: with none, any user of the tenant would get in.")));
  warning.setAttribute("role", "alert");
  var fields = box.querySelector(".gp-fields");
  fields.after(who);
  var scroller = el("div", "table-scroll");   // en una pantalla estrecha se desplaza dentro de su caja
  scroller.appendChild(table);
  who.after(scroller);
  scroller.after(warning);
  // Debajo: el buscador y, a la derecha, «modificado» y Restablecer del mapeo (abajo, moveOrigin)
  var foot = el("div", "gp-foot");
  warning.after(foot);
  foot.appendChild(adder);
  foot.after(note);
  box.classList.add("is-joined");
  if (plain) box.classList.add("is-plain");            // por nombre: sin la columna Tipo (css/admin/16-grupos-y-roles.css)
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
  else window.SW.combo(adder, finder, {
    render: renderMenu, searches: searchable, search: search, ready: rolesLoaded,
    taken: function (value) { return model().some(function (r) { return keyOf(r.key) === keyOf(value); }); },
    choose: chosen
  });
  function chosen(value) {
    finder.value = "";
    addRow(value);
    // A lo siguiente que hay que decidir de esa fila: «Puede entrar» si se ve, si no su rol
    var next = body.querySelector("tr[data-key='" + CSS.escape(keyOf(value)) + "'] [data-col='" +
                                  (mode === "only" && !allowLocked ? "allowed" : "role") + "']");
    if (next && !next.disabled) next.focus();
    else quietFocus();
  }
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
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-pressed", String(on));
    });
    table.classList.toggle("is-any", mode === "any");
    warning.hidden = !unfinished();
    if (!rows.length) {
      var empty = el("tr", "row-empty");
      var cell = el("td", null, mode === "any"
        ? tx("empty_any", t("No groups or App Roles: any user of the tenant gets in, with the default role."))
        : tx("empty_only", t("Add the groups or App Roles whose users can sign in.")));
      cell.colSpan = 5;
      empty.appendChild(cell);
      body.appendChild(empty);
    }
    rows.forEach(function (row) {
      var d = describe(row.key);
      var tr = el("tr", "gp-" + d.kind + (row.pending ? " is-pending" : "") + (row.changed ? " is-changed" : ""));
      tr.setAttribute("data-key", keyOf(row.key));
      var cellWho = el("td");
      var two = el("div", "gp-who");
      two.title = row.key;
      two.appendChild(kindIcon(d.kind));
      var text = el("div", "gp-two");
      text.appendChild(el("b", null, d.title));
      if (row.pending) {
        text.appendChild(el("span", "gp-sub gp-warn", mode === "any" ? t("No effect yet: choose a role.")
          : t("No effect yet: tick «Can sign in» or choose a role.")));
      }
      else if (d.detail) text.appendChild(el("span", "gp-sub", d.detail));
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
      : tx("note_any", t("Any user of the tenant gets in."));
    if (keep) {
      var again = body.querySelector("tr[data-key='" + CSS.escape(keep[0]) + "'] [data-col='" + keep[1] + "']");
      if (again) again.focus();
    }
  }
  saved = {};
  model().forEach(function (r) { saved[keyOf(r.key)] = { allowed: r.allowed, role: r.role }; });
  mode = allowedList().length ? "only" : "any";
  render();
  rolesLoaded.then(render);             // las descripciones de los App Roles

  // Los nombres de los grupos ya puestos (Object IDs), después de pintar: en la tabla y en los [data-group-ref] de la
  // página. Si no se pueden leer, se quedan como Object IDs (nunca «¿borrado?»: no se sabe)
  function showNames() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-group-ref]"), function (node) {
      var info = known[keyOf(node.getAttribute("data-group-ref"))];
      if (info && info.label) { node.textContent = info.label; node.title = node.getAttribute("data-group-ref"); }
    });
  }
  if (cfg.details_url) {
    var ids = model().map(function (r) { return r.key; }).filter(function (k) { return window.SW.isGuid(k) && !known[keyOf(k)]; });
    var refs = document.querySelectorAll("[data-group-ref]");
    Array.prototype.forEach.call(refs, function (node) {
      var id = node.getAttribute("data-group-ref");
      if (window.SW.isGuid(id) && ids.map(keyOf).indexOf(keyOf(id)) < 0) ids.push(id);
    });
    if (!ids.length) detailsDone = true;
    else window.SW.getJSON(cfg.details_url, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ external_ids: ids })
    }).then(function (data) {
      Object.keys(data.known_groups || {}).forEach(function (k) { known[keyOf(k)] = data.known_groups[k]; });
      detailsDone = true;
      showNames();
      render();
    }).catch(function () { /* sin poder leerlos: quedan los Object IDs */ });
  }

  // Lo que cambia los campos desde fuera de la tabla (Descartar, Restablecer, un borrador): se vuelve a pintar
  function renderSoon() {
    if (writing) return;
    setTimeout(function () {
      mode = allowedList().length ? "only" : "any";        // lo que diga el campo (Descartar, Restablecer…)
      render();
    }, 0);
  }
  var observer = new MutationObserver(renderSoon);
  observer.observe(mapTable.querySelector("tbody"), { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  scope.later(function () { observer.disconnect(); });
  ["input", "change", "sw:restore"].forEach(function (type) {
    scope.on(box, type, function (e) {
      if (e.target === allowed || mapTable.contains(e.target)) renderSoon();
    });
  });
  scope.on(document, "reset", function () { pending = []; before = []; renderSoon(); }, true);
  // Guardar con «solo los marcados» y ninguno marcado: no se envía; se abre la pestaña y se dice por qué. Antes que
  // forms.js y softnav.js (en la captura del documento)
  scope.on(document, "submit", function (e) {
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
  allowed.swRenderTags = renderSoon;         // forms.js la llama tras Descartar, Restablecer o un borrador
  // Restablecer de forms.js cambia el valor sin avisar al campo: se repinta tras el clic
  scope.on(box, "click", function (e) { if (e.target.closest(".js-reset-field")) renderSoon(); });
  });
})();
