// Un buscador con desplegable bajo un campo de texto (combobox): lo usan los grupos y App Roles de Entra ID
// (admin/group-picker.js) y las direcciones de correo de Sistema → Notificaciones (admin/suggest.js).
//
// SW.combo(holder, input, opts): el desplegable va dentro de ``holder`` (position: relative, .combo-holder) y sigue
// a lo que se escribe en ``input``. ``opts``:
//   render(query, found, ui): lo pinta con ui.section(título), ui.note(texto) y ui.option(valor, título, debajo,
//     icono, resaltar, más); ``found`` es null mientras se busca y luego lo que dio ``search``. ``más`` (opcional):
//     {avatar: {text, square, off}} en vez del icono (una persona redonda, un grupo cuadrado), {disabled: true,
//     side: "texto"}: sale atenuada con ese texto y no se elige.
//   searches(query): si con eso se busca (no: muy corto, un identificador…); search(query): la promesa con lo
//     encontrado (250 ms después de dejar de escribir).
//   choose(valor): al elegir una opción (clic o Intro).
//   taken(valor): ya está (sale marcada «ya añadido» y no se elige).
//   ready: una promesa tras la que se vuelve a pintar si está abierto (datos que llegan al abrir la página).
// Se abre al entrar en el campo, al escribir y con un clic si estaba cerrado. Con el teclado: ↑ ↓, Intro y Esc.
// Intro nunca envía el formulario; con una opción marcada la elige y no deja que nadie más lo vea (una lista de
// etiquetas añadiría lo escrito); sin ninguna, sigue su camino. Nunca se sale de la ventana: se abre hacia donde
// quepa, con su propia barra de desplazamiento.
(function () {
  "use strict";
  var t = window.SW.t;
  var el = window.SW.el;
  var seqIds = 0;

  // El texto con lo buscado resaltado (sin HTML: nodos de texto y <mark>)
  function highlight(node, text, query) {
    var i = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1;
    if (i < 0) { node.appendChild(document.createTextNode(text)); return node; }
    node.appendChild(document.createTextNode(text.slice(0, i)));
    node.appendChild(el("mark", null, text.slice(i, i + query.length)));
    node.appendChild(document.createTextNode(text.slice(i + query.length)));
    return node;
  }

  window.SW.combo = function (holder, input, opts) {
    var taken = opts.taken || function () { return false; };
    var menu = el("div", "combo-menu");
    menu.id = "combo-menu-" + (++seqIds);
    menu.setAttribute("role", "listbox");
    menu.hidden = true;
    menu.addEventListener("click", function (e) { e.preventDefault(); });     // dentro de un <label>, pulsaría el campo y se abriría otra vez
    holder.classList.add("combo-holder");
    holder.appendChild(menu);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", menu.id);
    var options = [];
    var active = -1;
    var timer = null;
    var seq = 0;
    var picking = false;                  // lo que hace ``choose`` (escribir en el campo) no lo vuelve a abrir

    function setActive(i) {
      options.forEach(function (o, n) { o.node.classList.toggle("is-active", n === i); });
      active = i;
      if (options[i]) {
        input.setAttribute("aria-activedescendant", options[i].node.id);
        options[i].node.scrollIntoView({ block: "nearest" });
      } else input.removeAttribute("aria-activedescendant");
    }
    var ui = {
      section: function (title) { menu.appendChild(el("div", "combo-sec", title)); },
      note: function (text) { menu.appendChild(el("div", "combo-note", text)); },
      option: function (value, title, detail, iconName, query, more) {
        more = more || {};
        var done = taken(value);
        var off = Boolean(more.disabled);
        var node = el("div", "combo-opt" + (done || off ? " is-done" : "") + (more.avatar ? " has-avatar" : ""));
        node.id = menu.id + "-" + menu.children.length;
        node.setAttribute("role", "option");
        if (done || off) node.setAttribute("aria-disabled", "true");
        if (more.avatar) {
          var face = el("span", "avatar combo-avatar " + (more.avatar.square ? "group-avatar" : "avatar-user") +
                        (more.avatar.off ? " avatar-off" : ""), more.avatar.text || "");
          face.setAttribute("aria-hidden", "true");
          node.appendChild(face);
        } else node.appendChild(window.SW.icon(iconName || "search", "icon-sm"));
        node.appendChild(highlight(el("span", "combo-name"), title, query));
        node.appendChild(el("span", "combo-side", done ? t("already added") : (more.side || "")));
        node.appendChild(highlight(el("span", "combo-sub"), detail || "", query));
        node.addEventListener("mousedown", function (e) { e.preventDefault(); });   // sin perder el foco
        node.addEventListener("click", function () { if (!done && !off) pick(value); });
        menu.appendChild(node);
        if (!done && !off) options.push({ node: node, value: value });
      }
    };
    function pick(value) {
      close();
      picking = true;
      try { opts.choose(value); } finally { picking = false; }
    }
    function render(query, found) {
      menu.textContent = "";
      options = [];
      opts.render(query, found, ui);
      menu.hidden = !menu.children.length;
      input.setAttribute("aria-expanded", String(!menu.hidden));
      place();
      setActive(options.length ? 0 : -1);
    }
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
      if (picking) return;
      var query = input.value;
      var mine = ++seq;
      clearTimeout(timer);
      render(query, null);
      if (!opts.search || (opts.searches && !opts.searches(query))) return;
      timer = setTimeout(function () {
        opts.search(query).then(function (found) { if (mine === seq && !menu.hidden) render(query, found); });
      }, query.trim() ? 250 : 0);                          // sin nada escrito no hay a qué esperar
    }
    function open() { refresh(); }
    // Lo que faltaba por llegar (``ready``) entra en el desplegable si está abierto, se abriera como se abriera: al coger
    // el foco o al escribir (con la ventana detrás de otra, el foco no avisa)
    if (opts.ready) opts.ready.then(function () { if (!menu.hidden) refresh(); });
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
    // Un clic en el campo con el desplegable cerrado lo abre: tras elegir una opción el foco se queda en el campo
    // (p. ej. para añadir otra persona) y sin esto no se volvería a abrir hasta salir y volver a entrar
    input.addEventListener("click", function () { if (menu.hidden && !input.swQuiet) open(); });
    input.addEventListener("input", refresh);
    // Se cierra si el foco se va a otro sitio de la página; no si lo pierde la ventana entera (Alt+Tab, otra
    // ventana delante: el campo sigue teniendo el foco y el desplegable sigue ahí al volver)
    input.addEventListener("blur", function () {
      setTimeout(function () { if (document.activeElement !== input) close(); }, 120);
    });
    // En captura: antes que lo que otros escuchen en el mismo campo (Intro de una lista de etiquetas)
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (menu.hidden) { open(); return; }
        if (!options.length) return;
        setActive((active + (e.key === "ArrowDown" ? 1 : options.length - 1)) % options.length);
      } else if (e.key === "Enter") {
        e.preventDefault();                                // nunca envía el formulario desde aquí
        if (menu.hidden || !options[active]) return;
        e.stopImmediatePropagation();
        pick(options[active].value);
      } else if (e.key === "Escape" && !menu.hidden) {
        e.preventDefault();
        e.stopImmediatePropagation();
        close();
      }
    }, true);
    return { refresh: refresh, open: open, close: close };
  };
})();
