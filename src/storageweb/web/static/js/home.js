// El Inicio (templates/home.html, web/views/home.py): «Personalizar» para quitar, añadir y mover piezas (con las
// flechas o arrastrando) y «Restablecer» las de serie; «Listo» guarda el orden (POST /home/widgets). Todas las piezas
// que la persona puede tener vienen en la página: las que no ha elegido, ocultas. Sin JavaScript, las elegidas. Además:
// lo que se enseña fuera de su pieza (data-unless), los modos de una pieza (Mi actividad: completa, solo la gráfica
// o solo la lista; una copia de cada uno) y descartar las subidas a medias.
// El Inicio (#home) es un componente (SW.component, common.js): se prepara también si llega sin recargar, y lo que engancha
// fuera de él (document, window) se va con él.
(function () {
  "use strict";
  window.SW.component("#home", function (page, scope) {
  var grid = page.querySelector(".home-grid");
  var toggle = page.querySelector('[data-home="toggle"]');
  var hint = page.querySelector(".home-hint");
  var editing = false;
  var changed = false;
  var reset = false;          // «Restablecer» sin nada después: se guarda como «las de serie» (cambian solas)
  var dragged = null;

  function widgets() { return Array.prototype.slice.call(grid.querySelectorAll(".home-w")); }
  function shown() { return widgets().filter(function (w) { return !w.hidden; }); }

  // La bandeja: una entrada por pieza, mientras quede alguna copia suya oculta (de una con modos, una por modo)
  function refreshTray() {
    var any = false;
    page.querySelectorAll(".home-add").forEach(function (button) {
      var spare = grid.querySelector('.home-w[data-base="' + button.dataset.add + '"][hidden]');
      button.hidden = !spare;
      any = any || !!spare;
    });
    page.querySelector(".home-tray-empty").hidden = any;
    refreshModes();
  }

  // Los modos de una pieza (Mi actividad: completa, solo la gráfica, solo la lista): una copia por modo, así que en
  // cada copia que se ve, los modos de las otras que se ven no se pueden elegir
  function modeButtons(w) { return Array.prototype.slice.call(w.querySelectorAll("[data-mode-set]")); }

  function usedModes(base, except) {
    return shown().filter(function (x) { return x !== except && x.dataset.base === base; })
      .map(function (x) { return x.dataset.mode; });
  }

  function refreshModes() {
    shown().forEach(function (w) {
      var used = usedModes(w.dataset.base, w);
      modeButtons(w).forEach(function (b) {
        b.disabled = used.indexOf(b.dataset.modeSet) >= 0;
        b.title = b.disabled ? window.SW.t("Another piece already shows this") : "";
      });
    });
  }

  // La clave que se guarda (core/home.key_of): la pieza, su modo si no es el de serie y su ancho si no es el de serie
  function keyFor(w) {
    var buttons = modeButtons(w);
    var key = w.dataset.base;
    if (buttons.length && w.dataset.mode !== buttons[0].dataset.modeSet) key += ":" + w.dataset.mode;
    if (w.dataset.span !== w.dataset.defaultSpan) key += "@" + w.dataset.span;
    return key;
  }

  function press(buttons, on) {
    buttons.forEach(function (b) {
      b.classList.toggle("is-on", b === on);
      b.setAttribute("aria-pressed", b === on ? "true" : "false");
    });
  }

  // El ancho de una pieza (1, 2 o 3 columnas: «Estrecha», «Mediana», «Ancha»)
  function setSize(w, n) {
    w.dataset.span = String(n);
    w.className = w.className.replace(/home-span-\d/, "home-span-" + n);
    var buttons = Array.prototype.slice.call(w.querySelectorAll("[data-size-set]"));
    press(buttons, buttons.filter(function (b) { return b.dataset.sizeSet === String(n); })[0]);
    w.dataset.key = keyFor(w);
  }

  // Cambiar de modo vuelve al ancho de serie de ese modo (solo la gráfica es estrecha)
  function setMode(w, mode) {
    var buttons = modeButtons(w);
    var button = buttons.filter(function (b) { return b.dataset.modeSet === mode; })[0];
    if (!button) return;
    w.dataset.mode = mode;
    w.dataset.defaultSpan = button.dataset.span;
    press(buttons, button);
    setSize(w, Number(button.dataset.span));
  }

  function touched() { changed = true; reset = false; }

  // Lo que se enseña sin su pieza (las fichas de búsquedas, lo que más ocupa en «Mi carpeta», la franja de subidas a
  // medias: data-unless="<pieza>") se quita mientras la pieza está en el Inicio, y vuelve si se quita
  function syncInline() {
    page.querySelectorAll("[data-unless]").forEach(function (el) {
      el.hidden = !!grid.querySelector('.home-w[data-base="' + el.dataset.unless + '"]:not([hidden])');
    });
  }

  function addWidget(key) {
    var added = grid.querySelector('.home-w[data-base="' + key + '"][hidden]');
    if (!added) return null;
    // Otra copia de una pieza con modos: con uno que no tenga ya otra que se ve
    var buttons = modeButtons(added);
    if (buttons.length) {
      var used = usedModes(key, added);
      if (used.indexOf(added.dataset.mode) >= 0) {
        var free = buttons.filter(function (b) { return used.indexOf(b.dataset.modeSet) < 0; })[0];
        if (free) setMode(added, free.dataset.modeSet);
      }
    }
    grid.appendChild(added);
    added.hidden = false;
    added.draggable = editing;
    refreshTray();
    syncInline();
    touched();
    return added;
  }

  // Descartar subidas a medias (DELETE /api/uploads/<id>): la fila se va; sin ninguna, la franja también
  function discard(rows) {
    return Promise.all(rows.map(function (li) {
      return window.SW.fetch(li.dataset.uploadUrl, { method: "DELETE" }).then(function (r) {
        if (r.ok || r.status === 404) li.remove();
      });
    })).then(function () {
      if (page.querySelector("[data-upload-id]")) return;
      page.querySelectorAll(".home-uploads-strip, .home-uploads").forEach(function (el) { el.remove(); });
      var empty = page.querySelector("[data-uploads-empty]");
      if (empty) empty.hidden = false;
    });
  }

  function setEditing(on) {
    editing = on;
    page.classList.toggle("is-editing", on);
    toggle.setAttribute("aria-pressed", on ? "true" : "false");
    toggle.querySelector("span").textContent = toggle.dataset[on ? "editing" : "normal"];
    toggle.classList.toggle("btn-primary", on);
    hint.textContent = hint.dataset[on ? "editing" : "normal"];
    widgets().forEach(function (w) { w.draggable = on; });
    if (on) refreshModes();
    if (!on && changed) save();
  }

  function save() {
    var body = reset ? { reset: true } : { widgets: shown().map(function (w) { return w.dataset.key; }) };
    changed = false;
    window.SW.fetch(page.dataset.save, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }).then(window.SW.json).then(function () {
      window.SW.notify(window.SW.t("Your Home is saved."));
    }).catch(function () {
      changed = true;
      window.SW.notify(window.SW.t("Could not save your Home: try again."), "error");
    });
  }

  // Mover una pieza delante o detrás de la siguiente que se ve
  function move(w, delta) {
    var list = shown();
    var other = list[list.indexOf(w) + delta];
    if (!other) return;
    grid.insertBefore(w, delta < 0 ? other : other.nextSibling);
    touched();
    w.querySelector("[data-move='" + delta + "']").focus();
  }

  page.addEventListener("click", function (e) {
    var target = e.target.closest("button");
    if (!target || !page.contains(target)) return;
    var w = target.closest(".home-w");
    if (target.hasAttribute("data-upload-discard")) {
      discard([target.closest("[data-upload-id]")]);
      return;
    }
    if (target.hasAttribute("data-upload-discard-all")) {
      window.SW.confirm(window.SW.t("Discard the unfinished uploads? What was uploaded so far is lost."),
                        { ok: window.SW.t("Discard"), danger: true }).then(function (ok) {
        if (ok) discard(Array.prototype.slice.call(page.querySelectorAll("[data-upload-id]")));
      });
      return;
    }
    if (w && target.dataset.sizeSet) {
      setSize(w, Number(target.dataset.sizeSet));
      touched();
      return;
    }
    if (w && target.dataset.modeSet) {
      setMode(w, target.dataset.modeSet);
      refreshModes();
      touched();
      return;
    }
    if (target.dataset.showWidget) {          // «Verlas»: la pieza entra en el Inicio y se guarda ya
      var shown = addWidget(target.dataset.showWidget);
      if (shown) { save(); shown.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
      return;
    }
    if (target === toggle) {
      setEditing(!editing);
    } else if (target.dataset.home === "reset") {
      var defaults = (grid.dataset.defaults || "").split(",").filter(Boolean);
      // Las de serie (ninguna con modos), con su ancho de serie, en su orden
      widgets().forEach(function (x) {
        x.hidden = defaults.indexOf(x.dataset.base) < 0;
        if (!x.hidden && x.dataset.span !== x.dataset.defaultSpan) setSize(x, Number(x.dataset.defaultSpan));
      });
      defaults.forEach(function (key) {
        var x = grid.querySelector('.home-w[data-base="' + key + '"]');
        if (x) grid.appendChild(x);
      });
      refreshTray();
      syncInline();
      changed = true;
      reset = true;
    } else if (target.dataset.add) {
      var added = addWidget(target.dataset.add);
      if (added) added.scrollIntoView({ block: "nearest", behavior: "smooth" });
    } else if (w && target.hasAttribute("data-remove")) {
      w.hidden = true;
      refreshTray();
      syncInline();
      touched();
      toggle.focus();
    } else if (w && target.dataset.move) {
      move(w, Number(target.dataset.move));
    }
  });

  // Arrastrar (solo al personalizar): se suelta delante o detrás de la pieza que hay debajo, según la mitad
  grid.addEventListener("dragstart", function (e) {
    var w = e.target.closest && e.target.closest(".home-w");
    if (!editing || !w) return;
    dragged = w;
    w.classList.add("is-dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", w.dataset.key);
  });
  grid.addEventListener("dragover", function (e) {
    if (!dragged) return;
    var over = e.target.closest(".home-w");
    e.preventDefault();
    if (!over || over === dragged) return;
    var box = over.getBoundingClientRect();
    var after = (e.clientY - box.top) > box.height / 2 ||
      ((e.clientY - box.top) > box.height / 4 && (e.clientX - box.left) > box.width / 2);
    grid.insertBefore(dragged, after ? over.nextSibling : over);
  });
  grid.addEventListener("drop", function (e) { if (dragged) e.preventDefault(); });
  grid.addEventListener("dragend", function () {
    if (!dragged) return;
    dragged.classList.remove("is-dragging");
    dragged = null;
    touched();
  });

  // Irse con cambios sin «Listo»: se guardan igual (no hay nada que perder)
  scope.later(function () { if (changed) save(); });
  refreshModes();
  toggle.hidden = false;
  });
})();
