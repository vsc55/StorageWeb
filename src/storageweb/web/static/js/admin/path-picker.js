// Campos de ruta de la administración: un botón «Examinar» al lado (una ventana para ir por las carpetas y elegir)
// y autocompletado mientras se escribe (lo que hay en la carpeta que llevas escrita). Lo que lista lo da el servidor
// (/admin/browse, admin.browse → core/pathpicker). Cada campo dice a dónde mira:
//
//   <input data-browse="/admin/browse?where=root&user_uid=…"  data-root-from="select[name=root_key]" data-files="1">  favoritos
//   <input data-browse="/admin/browse?where=location" data-location-from="select[name=location_uid]" data-start-path="/srv">
//   <input data-browse="/admin/browse?where=location" data-location-uid="nas">        (una ubicación fija)
//
// Sin ubicación (vacía), el disco del servidor: rutas absolutas y solo carpetas. Al elegir, el campo cambia como si
// se hubiera escrito (eventos input y change: la barra de guardar lo ve).
(function () {
  "use strict";

  var t = window.SW.t;
  var counter = 0;

  function scopeOf(input) {
    // Dónde mira ahora: depende del desplegable de al lado, si lo hay
    var form = input.form || document;
    var params = new URLSearchParams();
    var locationUid = input.dataset.locationUid || "";
    if (input.dataset.locationFrom) {
      var select = form.querySelector(input.dataset.locationFrom) || document.querySelector(input.dataset.locationFrom);
      locationUid = select ? select.value : "";
    }
    if (locationUid) params.set("location_uid", locationUid);
    if (input.dataset.rootFrom) {
      var rootSelect = form.querySelector(input.dataset.rootFrom) || document.querySelector(input.dataset.rootFrom);
      if (rootSelect) params.set("root_key", rootSelect.value);
    }
    if (input.dataset.startPath) params.set("start", input.dataset.startPath);
    if (input.dataset.files) params.set("files", "1");
    // El disco del servidor: una carpeta para una ubicación sin ubicación elegida, o una carpeta permitida (rutas
    // absolutas: «D:\Datos», «/srv»; nunca con «/» delante como las de dentro de una carpeta)
    var disk = (input.dataset.browse.indexOf("where=location") !== -1 && !locationUid) ||
      input.dataset.browse.indexOf("where=allowed") !== -1;
    return { params: params, disk: disk };
  }

  function fetchListing(input, path, noStart) {
    var scope = scopeOf(input);
    scope.params.set("path", path);
    if (noStart) scope.params.delete("start");     // el principio (las carpetas permitidas), no el punto de partida
    var url = input.dataset.browse + (input.dataset.browse.indexOf("?") === -1 ? "?" : "&") + scope.params.toString();
    // El token CSRF en la cabecera: el servidor solo contesta al JavaScript de la propia página
    return window.SW.getJSON(url);
  }

  function setValue(input, value) {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // ------------------------------------------------------------------ Examinar
  function openPicker(input) {
    var disk = scopeOf(input).disk;
    var files = !!input.dataset.files;
    var panel = document.createElement("div");
    panel.className = "picker";
    var where = document.createElement("p");
    where.className = "path-picker-where mono small";
    var note = document.createElement("p");
    note.className = "muted small";
    note.hidden = true;
    var list = document.createElement("ul");
    list.className = "path-picker-list";
    panel.appendChild(where);
    panel.appendChild(list);
    panel.appendChild(note);
    var current = "";

    function close() { var d = panel.closest("dialog"); if (d) d.close(); }
    // «Elegir esta carpeta», la acción de la ventana: apagada donde no se elige nada
    function canChoose(yes) {
      var button = panel.closest("dialog").querySelector("button[value=ok]");
      button.disabled = !yes;
    }

    function row(label, icon, onClick, extraClass) {
      var li = document.createElement("li");
      var b = document.createElement("button");
      b.type = "button";
      b.className = "path-picker-item" + (extraClass ? " " + extraClass : "");
      b.appendChild(window.SW.icon(icon, "icon-sm"));
      var span = document.createElement("span");
      span.textContent = label;
      b.appendChild(span);
      b.addEventListener("click", onClick);
      li.appendChild(b);
      list.appendChild(li);
    }

    function go(path, noStart) {
      list.innerHTML = "";
      note.hidden = true;
      where.textContent = t("Loading…");
      fetchListing(input, path, noStart).then(function (data) {
        current = data.path || "";
        // En el disco con varias carpetas permitidas, el principio es la lista de ellas: ahí no se elige nada
        if (!panel.isConnected) return;      // se cerró antes de llegar
        canChoose(!data.top);
        where.textContent = data.top ? t("Allowed server folders") : disk ? (current || "/") : "/" + current;
        if (data.parent !== null && data.parent !== undefined) {
          row(t("Up"), "chevron-left", function () { go(data.parent, data.parent === ""); }, "path-picker-up");
        }
        data.entries.forEach(function (e) {
          if (e.type === "dir") row(e.name, "folder", function () { go(e.path); });
          else if (files) row(e.name, "file", function () { setValue(input, e.path); close(); });
        });
        if (!data.entries.length) {
          note.textContent = data.error || t("Empty folder.");
          note.hidden = false;
        } else if (data.error || data.truncated) {
          note.textContent = data.error || t("Only the first ones are shown: write more of the path.");
          note.hidden = false;
        }
      }).catch(function () {
        where.textContent = t("Network error.");
        if (panel.isConnected) canChoose(false);
      });
    }

    window.SW.confirm(input.dataset.pickTitle || t("Choose a folder"),
                      { content: panel, ok: t("Choose this folder"), icon: "folder", info: true, wide: true }).then(function (ok) {
      if (ok) setValue(input, current);
      input.focus();
    });
    // Empieza donde apunta el campo (o en su carpeta), si hay algo escrito
    var value = input.value.trim();
    go(disk ? value : value.replace(/^\/+|\/+$/g, ""));
  }

  // ------------------------------------------------------------------ autocompletado
  function wireSuggest(input) {
    var list = document.createElement("datalist");
    list.id = "path-suggest-" + (++counter);
    document.body.appendChild(list);
    window.SW.onLeave(function () { list.remove(); });           // al irse sin recargar
    input.setAttribute("list", list.id);
    input.setAttribute("autocomplete", "off");
    var timer = null;
    var seq = 0;
    input.addEventListener("input", function (event) {
      if (!event.isTrusted) return;          // lo que pone el propio selector no pide sugerencias
      clearTimeout(timer);
      timer = setTimeout(function () {
        var value = input.value;
        var disk = scopeOf(input).disk;
        var cut = Math.max(value.lastIndexOf("/"), disk ? value.lastIndexOf("\\") : -1);
        var folder = cut >= 0 ? value.slice(0, cut + 1) : "";
        var prefix = (cut >= 0 ? value.slice(cut + 1) : value).toLowerCase();
        if (disk && !folder) { list.innerHTML = ""; return; }      // en el disco, desde una ruta absoluta
        var mine = ++seq;
        fetchListing(input, disk ? folder : folder.replace(/\/+$/, "")).then(function (data) {
          if (mine !== seq) return;
          list.innerHTML = "";
          data.entries.filter(function (e) { return e.name.toLowerCase().indexOf(prefix) === 0; }).slice(0, 50)
            .forEach(function (e) {
              window.SW.option(list, e.path + (e.type === "dir" && !disk ? "/" : ""));
            });
        }).catch(function () { /* sin sugerencias: se sigue escribiendo */ });
      }, 250);
    });
  }

  // Un componente: cada campo con data-browse, el de la página y los que llegan sin recargar (paneles, tarjetas)
  window.SW.component("input[data-browse]", wireField);

  function wireField(input) {
    if (input.closest(".path-field")) return;              // ya tiene su botón
    var button = document.createElement("button");
    button.type = "button";
    button.className = "btn path-browse";
    button.appendChild(window.SW.icon("folder", "icon-sm"));
    var label = document.createElement("span");
    label.textContent = t("Browse");
    button.appendChild(label);
    button.disabled = input.disabled || input.readOnly;
    button.addEventListener("click", function () { openPicker(input); });
    var wrap = document.createElement("span");
    wrap.className = "path-field";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    wrap.appendChild(button);
    wireSuggest(input);
  }
})();
