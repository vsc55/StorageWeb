// El Inicio (templates/home.html, web/views/home.py): «Personalizar» para quitar, añadir y mover piezas (con las
// flechas o arrastrando) y «Restablecer» las de serie; «Listo» guarda el orden (POST /home/widgets). Todas las piezas
// que la persona puede tener vienen en la página: las que no ha elegido, ocultas. Sin JavaScript, las elegidas.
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
  function trayButton(key) { return page.querySelector('.home-add[data-add="' + key + '"]'); }

  function refreshTray() {
    var any = false;
    widgets().forEach(function (w) {
      var button = trayButton(w.dataset.key);
      if (button) { button.hidden = !w.hidden; any = any || w.hidden; }
    });
    page.querySelector(".home-tray-empty").hidden = any;
  }

  function touched() { changed = true; reset = false; }

  function setEditing(on) {
    editing = on;
    page.classList.toggle("is-editing", on);
    toggle.setAttribute("aria-pressed", on ? "true" : "false");
    toggle.querySelector("span").textContent = toggle.dataset[on ? "editing" : "normal"];
    toggle.classList.toggle("btn-primary", on);
    hint.textContent = hint.dataset[on ? "editing" : "normal"];
    widgets().forEach(function (w) { w.draggable = on; });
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
    if (target === toggle) {
      setEditing(!editing);
    } else if (target.dataset.home === "reset") {
      var defaults = (grid.dataset.defaults || "").split(",").filter(Boolean);
      widgets().forEach(function (x) { x.hidden = defaults.indexOf(x.dataset.key) < 0; });
      defaults.forEach(function (key) {
        var x = document.getElementById("w-" + key);
        if (x) grid.appendChild(x);
      });
      refreshTray();
      changed = true;
      reset = true;
    } else if (target.dataset.add) {
      var added = document.getElementById("w-" + target.dataset.add);
      if (!added) return;
      grid.appendChild(added);
      added.hidden = false;
      added.draggable = editing;
      refreshTray();
      touched();
      added.scrollIntoView({ block: "nearest", behavior: "smooth" });
    } else if (w && target.hasAttribute("data-remove")) {
      w.hidden = true;
      refreshTray();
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
  toggle.hidden = false;
  });
})();
