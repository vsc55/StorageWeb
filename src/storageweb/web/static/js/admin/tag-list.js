// Listas como etiquetas (data-list, p. ej. las extensiones del visor en Sistema → Vista previa). Solo en las
// páginas que las tienen ({% block page_scripts %}), detrás de admin/forms.js. data-list="number": números enteros
// de 1 a 1000, siempre de menor a mayor (las opciones de «Por página» en Sistema → Apariencia). data-required:
// no se guarda vacía. data-list="pattern": patrones como los de .gitignore (Ocultos para todos), uno por línea, tal cual
// (mayúsculas, espacios y comas incluidos). data-list="url": direcciones https://, una por línea, en filas (el nombre
// del fichero y el servidor; entera al pasar el ratón): las listas de contraseñas comunes. data-list="word": palabras
// de 4 caracteres o más, una por línea, en minúsculas y con espacios si los llevan: las palabras prohibidas. Las de una
// por línea (pattern, url, word) solo se añaden con Intro. data-list="telegram-chat": chats de Telegram (un
// número o @canal). data-list="network":
// direcciones IP o redes (los proxies de confianza de Red y HTTPS). data-list="group": nombres de grupo del sistema
// (los de PAM, en minúsculas). data-list="server-id": identificadores de servidores de StorageWeb (8 a 64 letras,
// cifras, «.», «_» o «-», tal cual: la regla de server.id, settings/checks.SERVER_ID_RE), uno por línea:
// los que se permiten junto a este en Seguridad → VS Code. data-list="email":
// direcciones de correo; con data-suggest (admin/suggest.js), lo que se
// escribe se busca y elegir una sugerencia la añade (input.swAdd; input.swHas: si ya está). Un <select
// data-options-from="nombre de la lista"> tiene como opciones las de la lista, al día: si se quita la elegida, pasa
// a la anterior (y si no hay, a la siguiente).
//
// Cada elemento es una etiqueta. Se escribe y con Intro (o coma) se añade; la × la quita; con el campo vacío,
// Retroceso quita la última; lo escrito filtra. El campo de texto real sigue en el formulario (oculto): es lo que
// se envía y lo que ven los borradores, Descartar y Restablecer de forms.js. Con forms.js se habla por dos
// propiedades del campo: swRenderTags() (repintar tras recuperar un borrador o Descartar) y swConfirmReset(valor)
// (antes de Restablecer, un modal con qué se añade y qué se quita).
// data-fold-after="N": plegada, se ven las N primeras y «+ X más» (las despliega todas); al escribir o añadir, desplegada
// del todo (lo que se añade nunca queda escondido). Las extensiones de Sistema → Vista previa.
(function () {
  "use strict";
  var t = window.SW.t;

  var LIST_ITEM = /^[a-z0-9_+-]{1,16}$/;
  var GROUP_ITEM = /^[a-z_][a-z0-9_.-]{0,63}$/;              // data-list="group": grupos del sistema (PAM)
  var NUMBER_ITEM = /^0*([1-9][0-9]{0,2}|1000)$/;     // data-list="number": de 1 a 1000
  var EMAIL_ITEM = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;   // data-list="email"
  var TELEGRAM_CHAT = /^(-?\d{1,20}|@[a-z][a-z0-9_]{3,31})$/;  // data-list="telegram-chat" (ya en minúsculas)
  // data-list="network": una IP o una red (10.0.0.1, 10.0.0.0/8, ::1, fc00::/7); el servidor la valida del todo
  var NETWORK_ITEM = /^((\d{1,3}\.){3}\d{1,3}|[0-9a-f.]*:[0-9a-f:.]*)(\/\d{1,3})?$/;
  var URL_ITEM = /^https:\/\/[^\s/]+\S*$/i;
  var SERVER_ID_ITEM = /^[A-Za-z0-9._-]{8,64}$/;          // data-list="server-id" (el servidor la valida igual)                 // data-list="url" (el servidor la valida del todo)
  var LINE_LISTS = ["pattern", "url", "word", "server-id"];               // un elemento por línea, tal cual: solo Intro los añade
  // Los elementos de una lista escrita (separados por comas o espacios), en minúsculas y sin repetir; ``keepDot``:
  // sin quitar el punto del principio (las extensiones se guardan sin él; la comparación del diálogo, tal cual)
  function listItems(text, keepDot) {
    return String(text || "").split(/[\s,;]+/).map(function (x) {
      x = x.trim().toLowerCase();
      return keepDot ? x : x.replace(/^\./, "");
    }).filter(function (x, i, all) { return x && all.indexOf(x) === i; });
  }

  // data-list="pattern": una línea, un elemento, tal cual; sin repetir sin mirar mayúsculas (storageweb/patterns.py
  // compara así en todos los sistemas: «thumbs.db» y «Thumbs.db» son el mismo patrón)
  function patternItems(text) {
    var seen = [];
    return String(text || "").split(/\r?\n/).map(function (x) { return x.trim(); }).filter(function (x) {
      var key = x.toLowerCase();
      if (!x || seen.indexOf(key) >= 0) return false;
      seen.push(key);
      return true;
    });
  }
  function itemsOf(source, text) {
    var kind = source.dataset.list;
    if (kind === "word") return patternItems(String(text || "").toLowerCase());     // se guardan en minúsculas
    return LINE_LISTS.indexOf(kind) >= 0 ? patternItems(text) : listItems(text);
  }
  // Una dirección, para enseñarla: el nombre del fichero (…/Pwdb_top-1000000.txt) y el servidor
  function urlParts(url) {
    try {
      var u = new URL(url);
      var name = decodeURIComponent(u.pathname.replace(/\/+$/, "").split("/").pop() || "");
      return { name: name || u.host, host: u.host };
    } catch (e) { return { name: url, host: "" }; }
  }
  // Las opciones de un desplegable, las de la lista ``items``; si la elegida ya no está, la anterior (la menor más
  // cercana, en una lista de números) o, si no hay, la siguiente; sin ninguna, vacío. Si cambia lo elegido, se avisa
  // («change»: forms.js lo marca sin guardar)
  function follow(select, items, numeric) {
    // La de la página al cargar: a la que vuelven Descartar y el «reset» del formulario (defaultSelected)
    if (select.dataset.initial === undefined) select.dataset.initial = select.value;
    var initial = select.dataset.initial;
    if (!select.dataset.followWired) {
      // Si la persona lo cambia a mano, lo que se cambió solo ya no se recupera
      select.dataset.followWired = "1";
      select.addEventListener("change", function () {
        if (!select.swFollowing) { delete select.dataset.wanted; delete select.dataset.auto; }
      });
    }
    var before = select.value;
    var current = before;
    if (current === "" && items.indexOf(initial) >= 0) current = initial;    // sin opciones un momento (Descartar)
    var chosen = current;
    var wanted = select.dataset.wanted;
    if (wanted !== undefined && items.indexOf(wanted) >= 0 && (current === select.dataset.auto || current === "")) {
      // Vuelve la opción que se quitó (deshacer, Descartar o añadirla otra vez): lo que estaba elegido antes
      chosen = wanted;
      delete select.dataset.wanted;
      delete select.dataset.auto;
    } else if (items.indexOf(current) < 0) {
      chosen = "";
      if (numeric && current !== "") {
        var below = items.filter(function (x) { return Number(x) < Number(current); });
        var above = items.filter(function (x) { return Number(x) > Number(current); });
        chosen = below.length ? below[below.length - 1] : (above.length ? above[0] : "");
      } else if (items.length) chosen = items[0];
      // Se cambia solo: se recuerda lo de antes (la primera vez) para recuperarlo si la opción vuelve
      if (current !== "" && select.dataset.wanted === undefined) select.dataset.wanted = current;
      select.dataset.auto = chosen;
    }
    var same = select.options.length === items.length && items.every(function (x, i) { return select.options[i].value === x; });
    if (!same) {
      select.textContent = "";
      items.forEach(function (x) {
        var option = document.createElement("option");
        option.value = x;
        option.textContent = x;
        option.defaultSelected = x === initial;
        select.appendChild(option);
      });
    }
    select.value = chosen;
    if (chosen !== before) {
      select.swFollowing = true;          // este «change» es nuestro: no cuenta como cambio a mano
      select.dispatchEvent(new Event("change", { bubbles: true }));
      select.swFollowing = false;
    }
  }

  // El nombre del ajuste, para el campo de escribir: el texto de su etiqueta o del título que lo nombra (aria-labelledby)
  function fieldName(source) {
    var label = source.closest("label");
    var row = label && label.querySelector(".label-row");
    var title = row || document.getElementById(source.getAttribute("aria-labelledby") || "");
    return title && title.firstChild ? title.firstChild.textContent.trim() : source.getAttribute("aria-label") || "";
  }

  // ------------------------------------------------------------------ las etiquetas

  // Un componente: cada campo con data-list, el de la página y los que lleguen después (una tarjeta renovada, un panel)
  window.SW.component("[data-list]", function (source) {
    var locked = source.disabled;
    var numeric = source.dataset.list === "number";
    var email = source.dataset.list === "email";
    var telegramChat = source.dataset.list === "telegram-chat";
    var network = source.dataset.list === "network";
    var group = source.dataset.list === "group";
    var pattern = source.dataset.list === "pattern";
    var url = source.dataset.list === "url";
    var word = source.dataset.list === "word";
    var serverId = source.dataset.list === "server-id";
    var lines = LINE_LISTS.indexOf(source.dataset.list) >= 0;     // uno por línea, tal cual: solo Intro los añade
    var readItems = function (text) { return itemsOf(source, text); };
    var box = document.createElement("div");
    box.className = "tags" + (locked ? " is-locked" : "") + (url ? " is-rows" : "");
    var list = document.createElement("div");
    list.className = "tags-list";
    list.setAttribute("role", "list");
    box.appendChild(list);
    var input = null;
    if (!locked) {
      input = document.createElement("input");
      input.type = "text";
      input.className = "tags-input mono";
      input.setAttribute("autocomplete", "off");
      input.setAttribute("spellcheck", "false");
      input.placeholder = source.getAttribute("placeholder") || t("Type to filter, Enter to add");
      var name = fieldName(source);
      if (name) input.setAttribute("aria-label", name);
      if (source.dataset.suggest) input.dataset.suggest = source.dataset.suggest;     // admin/suggest.js
      box.appendChild(input);
    }
    source.classList.add("tags-source");
    source.parentNode.insertBefore(box, source.nextSibling);

    var setItems = function (items) {
      source.value = items.join(lines ? "\n" : ", ");
      source.dispatchEvent(new Event("input", { bubbles: true }));  // «sin guardar», borradores
      render();
    };
    var render = function () {
      var items = readItems(source.value);
      list.textContent = "";
      items.forEach(function (item) {
        var tag = document.createElement("span");
        tag.className = "tag" + (url ? " is-row" : "");
        tag.setAttribute("role", "listitem");
        tag.dataset.value = item;
        var text = document.createElement("span");
        if (url) {                       // en una fila: el fichero y, apagado, el servidor; entera al pasar el ratón
          var parts = urlParts(item);
          text.className = "tag-text";
          text.appendChild(window.SW.el("strong", "", parts.name));
          if (parts.host) text.appendChild(window.SW.el("span", "muted small", parts.host));
          tag.title = item;
        } else {
          text.textContent = item;
        }
        tag.appendChild(text);
        if (url) {                       // copiar la dirección (también con el campo bloqueado)
          var copy = document.createElement("button");
          copy.type = "button";
          copy.className = "tag-remove tag-copy";
          copy.appendChild(window.SW.icon("copy", "icon-sm"));
          copy.title = t("Copy the address");
          copy.setAttribute("aria-label", t("Copy the address"));
          copy.addEventListener("click", function () {
            window.SW.copy(item).then(function (ok) { if (ok) window.SW.notify(t("Copied"), "ok"); });
          });
          tag.appendChild(copy);
        }
        if (!locked) {
          var remove = document.createElement("button");
          remove.type = "button";
          remove.className = "tag-remove";
          remove.textContent = "×";
          remove.setAttribute("aria-label", t("Remove %(name)s", { name: url ? urlParts(item).name : item }));
          remove.addEventListener("click", function () {
            setItems(readItems(source.value).filter(function (x) { return x !== item; }));
            if (input) input.focus();
          });
          tag.appendChild(remove);
        }
        list.appendChild(tag);
      });
      box.classList.toggle("is-empty", !items.length);
      filter();
    };
    // Lo que se escribe filtra las etiquetas: se ve al momento si ya está (y Intro la añade si no)
    var hint = document.createElement("span");
    hint.className = "tags-hint muted small";
    hint.setAttribute("aria-live", "polite");
    hint.hidden = true;
    box.appendChild(hint);
    var fold = parseInt(source.dataset.foldAfter || "0", 10) || 0;
    var unfolded = !fold;
    var more = null;
    if (fold) {
      more = document.createElement("button");
      more.type = "button";
      more.className = "tags-more";
      more.hidden = true;
      more.addEventListener("click", function () { unfolded = true; filter(); if (input) input.focus(); });
    }
    var filter = function () {
      var q = input ? (lines ? input.value.trim() : input.value.trim().toLowerCase().replace(/^\./, "")) : "";
      var shown = 0;
      var exact = false;
      Array.prototype.forEach.call(list.children, function (tag) {
        if (tag === more) return;                     // «+ X más» (data-fold-after) no es una etiqueta
        var text = tag.dataset.value;
        // En una de correos lo escrito es un nombre que se busca (admin/suggest.js), y en una de identificadores de
        // servidores uno nuevo nunca coincide con los que están: en las dos, las demás no se esconden
        var found = lines ? text.toLowerCase().indexOf(q.toLowerCase()) >= 0 : text.indexOf(q) >= 0;
        tag.hidden = !email && !serverId && Boolean(q) && !found;
        var same = lines ? text.toLowerCase() === q.toLowerCase() : text === q;
        tag.classList.toggle("is-match", Boolean(q) && same);
        if (!tag.hidden) shown++;
        if (q && same) exact = true;
      });
      // En una lista de correos, lo que no es una dirección es un nombre que se busca (admin/suggest.js): sin pista
      // Plegada (data-fold-after) y sin nada escrito: solo las primeras, con «+ X más» detrás
      if (more) {
        var tags = Array.prototype.slice.call(list.children).filter(function (el) { return el !== more; });
        var hide = !unfolded && !q && tags.length > fold;
        tags.forEach(function (tag, i) { if (hide && i >= fold) tag.hidden = true; });
        more.hidden = !hide;
        if (hide) more.textContent = t("+ %(num)s more", { num: tags.length - fold });
        list.appendChild(more);
      }
      hint.hidden = !q || (shown > 0 && !exact) || (email && !exact && !EMAIL_ITEM.test(q)) || (serverId && !exact);
      hint.textContent = exact ? t("It is already in the list.") : t("None matches: press Enter to add it.");
    };
    // Los desplegables que toman sus opciones de esta lista
    var followers = source.form ? Array.prototype.filter.call(source.form.querySelectorAll("select[data-options-from]"),
      function (s) { return s.dataset.optionsFrom === source.name; }) : [];
    var syncFollowers = function () {
      var items = readItems(source.value);
      followers.forEach(function (select) { follow(select, items, numeric); });
    };
    var baseRender = render;
    render = function () { baseRender(); syncFollowers(); };
    // Obligatoria: sin ninguna, no se guarda (el formulario no se envía y se dice por qué en el campo)
    if (source.hasAttribute("data-required") && source.form && input) {
      source.form.addEventListener("submit", function (e) {
        if (readItems(source.value).length) { input.setCustomValidity(""); return; }
        e.preventDefault();
        e.stopImmediatePropagation();
        input.setCustomValidity(t("Add at least one option."));
        input.reportValidity();
      }, true);
      input.addEventListener("input", function () { input.setCustomValidity(""); });
    }
    source.swRenderTags = render;
    source.swConfirmReset = function (value) { return confirmReset(source, value); };
    render();
    if (!input) return;

    if (fold) input.addEventListener("focus", function () { if (!unfolded) { unfolded = true; filter(); } });
    var add = function () {
      var typed = lines ? (input.value.trim() ? [word ? input.value.trim().toLowerCase() : input.value.trim()] : [])
        : listItems(input.value);
      if (!typed.length) { input.value = ""; return; }
      var valid = function (x) {
        if (numeric) return NUMBER_ITEM.test(x);
        if (email) return EMAIL_ITEM.test(x);
        if (network) return NETWORK_ITEM.test(x);
        if (group) return GROUP_ITEM.test(x);
        if (pattern) return x.length <= 300;
        if (url) return URL_ITEM.test(x) && x.length <= 2000;
        if (word) return x.length >= 4 && x.length <= 200;
        if (serverId) return SERVER_ID_ITEM.test(x);
        return telegramChat ? TELEGRAM_CHAT.test(x) : LIST_ITEM.test(x);
      };
      var bad = typed.filter(function (x) { return !valid(x); });
      if (bad.length) {
        input.setCustomValidity(numeric ? t("%(value)s is not a whole number from 1 to 1000", { value: bad[0] })
          : email ? t("%(value)s is not an email address", { value: bad[0] })
          : telegramChat ? t("%(value)s is not a chat (a number like -1001234567890 or @channel)", { value: bad[0] })
          : network ? t("%(value)s is not an IP address or network", { value: bad[0] })
          : group ? t("%(value)s is not a group name", { value: bad[0] })
          : url ? t("%(value)s is not an https:// address", { value: bad[0] })
          : word ? t("«%(value)s» is too short: 4 characters at least", { value: bad[0] })
          : serverId ? t("%(value)s is not a server identifier (8 to 64 letters, digits, «.», «_» or «-»)", { value: bad[0] })
          : t("%(value)s is not a file extension", { value: bad[0] }));
        input.reportValidity();
        return;
      }
      input.setCustomValidity("");
      var items = readItems(source.value);
      typed.forEach(function (x) {
        var value = numeric ? String(Number(x)) : x;          // «025» es 25
        var has = lines ? items.some(function (y) { return y.toLowerCase() === value.toLowerCase(); }) : items.indexOf(value) >= 0;
        if (!has) items.push(value);
      });
      if (numeric) items.sort(function (a, b) { return Number(a) - Number(b); });
      input.value = "";
      setItems(items);
    };
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || (e.key === "," && !lines)) { e.preventDefault(); add(); }  // Intro no envía el formulario
      else if (e.key === "Escape" && input.value) { e.preventDefault(); input.value = ""; filter(); }  // borra el filtro
      else if (e.key === "Backspace" && !input.value) {
        var items = readItems(source.value);
        if (items.length) { items.pop(); setItems(items); }
      }
    });
    input.addEventListener("input", function () {
      input.setCustomValidity("");
      // pegar «md, txt log» o escribir un espacio: se añaden (en una de correos, el espacio no: se busca un nombre)
      if (!lines && (email ? /[,;]/ : /[\s,]/).test(input.value)) add();
      else filter();
    });
    // Lo que elige un buscador (admin/suggest.js): se añade como si se hubiera escrito; y si ya está
    input.swAdd = function (value) { input.value = value; add(); input.focus(); };
    input.swHas = function (value) { return readItems(source.value).indexOf(String(value).toLowerCase()) >= 0; };
    box.addEventListener("click", function (e) { if (e.target === box || e.target === list) input.focus(); });
  });

  // ------------------------------------------------------------------ Restablecer: qué cambia

  // Antes de volver a la lista predeterminada, qué se añade y qué se quita. Promesa: true = restablecer
  function confirmReset(source, value) {
    var listOf = function (text) {
      return LINE_LISTS.indexOf(source.dataset.list) >= 0 ? itemsOf(source, text) : listItems(text, true);
    };
    var now = listOf(source.value);
    var wanted = listOf(value);
    var added = wanted.filter(function (x) { return now.indexOf(x) < 0; });
    var removed = now.filter(function (x) { return wanted.indexOf(x) < 0; });
    return window.SW.confirm(t("Back to the default list?"), {
      ok: t("Back to the default"), icon: "reset", wide: true, content: listDiff(fieldName(source), added, removed)
    });
  }

  // Qué cambia al volver a una lista predeterminada: cifras, lo que se quita y lo que se añade (en una zona con
  // desplazamiento y buscador, para que el diálogo quepa aunque sean cientos)
  function listDiff(name, added, removed) {
    var make = window.SW.el;
    var box = make("div", "list-diff");
    box.appendChild(make("p", "muted small list-diff-note",
      (name ? name + ". " : "") + t("The change is applied when you save the page.")));
    if (!added.length && !removed.length) {
      box.appendChild(make("p", "", t("Nothing changes: it already has the default values.")));
      return box;
    }
    var counts = make("div", "list-diff-counts");
    if (added.length) counts.appendChild(make("span", "list-diff-count is-added", "+" + added.length));
    if (removed.length) counts.appendChild(make("span", "list-diff-count is-removed", "−" + removed.length));
    box.appendChild(counts);
    var section = function (title, items, cls, searchable) {
      var part = make("section", "list-diff-part");
      var head = make("div", "list-diff-head");
      head.appendChild(make("h3", "list-diff-title " + cls, title + " (" + items.length + ")"));
      var chips = make("div", "list-diff-chips" + (items.length > 24 ? " is-long" : ""));
      items.forEach(function (x) { chips.appendChild(make("span", "list-diff-chip " + cls, x)); });
      if (searchable && items.length > 24) {
        var search = make("input", "list-diff-search");
        search.type = "search";
        search.placeholder = t("Search");
        search.setAttribute("aria-label", t("Search"));
        search.addEventListener("keydown", function (e) { if (e.key === "Enter") e.preventDefault(); });  // no acepta
        search.addEventListener("input", function () {
          var q = search.value.trim().toLowerCase();
          Array.prototype.forEach.call(chips.children, function (c) {
            c.hidden = q && c.textContent.toLowerCase().indexOf(q) < 0;
          });
        });
        head.appendChild(search);
      }
      part.appendChild(head);
      part.appendChild(chips);
      return part;
    };
    if (removed.length) box.appendChild(section(t("It removes"), removed, "is-removed", true));
    if (added.length) box.appendChild(section(t("It adds"), added, "is-added", true));
    return box;
  }
})();
