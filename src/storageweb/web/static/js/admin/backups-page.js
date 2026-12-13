// Sistema → Copias de seguridad:
// - Lo que ocupa cada copia (.bk-sizes): la altura de cada barra sale de su data-height (la CSP no deja style=).
// - Copias ([data-bk-list]): filtros por origen, buscador, marcar copias y la barra de las marcadas (Descargar: una tras
//   otra); ⓘ de una copia ([data-bk-info]): una ventana con todo sobre ella.
// - Restaurar en paneles ([data-bk-panel]): del alto de la zona libre, con su buscador ([data-bk-search]).
// - Restaurar en una fila de Copias y elegir otra copia o pestaña en Restaurar (los dos, [data-bk-restore]):
//   se trae solo la parte #bk-restore con esa copia elegida (?restore=), el formulario de confirmar (#bk-restore-form)
//   pasa a enviar a esa copia y se abre su pestaña, sin recargar.
(function () {
  "use strict";
  var ANCHOR = "f-backup-restore";

  window.SW.component(".bk-sizes", function (box) {
    box.querySelectorAll("[data-height]").forEach(function (bar) { bar.style.height = bar.dataset.height + "%"; });
  });

  // La pestaña que contiene un elemento, abierta (el botón de su pestaña, como si se pulsara)
  function openTab(el) {
    var panel = el && el.closest("fieldset.tab-panel");
    var box = panel && panel.closest(".js-tabs");
    if (!box) return;
    var panels = Array.prototype.filter.call(box.querySelectorAll("fieldset.tab-panel"), function (p) {
      return p.closest(".js-tabs") === box;
    });
    var button = box.querySelectorAll("button.tab")[panels.indexOf(panel)];
    if (button) button.click();
    window.SW.reveal(el);
  }
  // Solo la parte de Restaurar (la ruta backups_restore_part, data-bk-restore; sin ella, la página): no se calcula el
  // resto de la página para cambiar de copia o de pestaña
  function chooseBackup(url, page) {
    return window.SW.swapParts("#bk-restore", url).then(function (found) {
      if (!found) { location.href = page; return; }
      // El formulario de confirmar está fuera (no se anidan en el de los ajustes): ahora envía a la copia elegida
      var part = document.getElementById("bk-restore");
      var form = document.getElementById("bk-restore-form");
      if (part && form && part.dataset.restoreAction) form.action = part.dataset.restoreAction;
      openTab(document.getElementById(ANCHOR));
    });
  }

  // Restaurar, en paneles: del alto de la zona libre (hasta abajo de la ventana; la lista y la ficha se desplazan por su
  // cuenta). Solo se mide con la pestaña a la vista (escondida no tiene sitio): al abrirla y al cambiar la ventana
  window.SW.component("[data-bk-panel]", function (panel, scope) {
    function fit() {
      if (!panel.offsetParent) return;
      var top = panel.getBoundingClientRect().top + window.scrollY;
      panel.style.height = Math.max(480, window.innerHeight - top - 20) + "px";
    }
    scope.on(window, "resize", fit);
    scope.on(document, "click", function (e) { if (e.target.closest("button.tab")) setTimeout(fit, 0); });
    window.requestAnimationFrame(fit);
  });

  // Copias: filtrar por origen y buscar (sin recargar; un día sin copias a la vista se esconde) y marcar copias (la
  // barra de las marcadas, con cuántas y lo que ocupan; «Seleccionar todas» marca las que se ven)
  window.SW.component("[data-bk-list]", function (card, scope) {
    var kind = "";
    var search = card.querySelector("[data-bk-list-search]");
    var all = card.querySelector("[data-bk-all]");
    var bar = card.querySelector("[data-bk-selection]");
    function rows() { return Array.prototype.slice.call(card.querySelectorAll("[data-bk-row]")); }
    function boxes(onlyShown) {
      return rows().filter(function (r) { return !onlyShown || !r.hidden; })
        .map(function (r) { return r.querySelector("input[type=checkbox]"); });
    }
    function refresh() {
      var chosen = rows().filter(function (r) { return r.querySelector("input[type=checkbox]").checked; });
      var bytes = chosen.reduce(function (n, r) { return n + Number(r.dataset.size || 0); }, 0);
      bar.hidden = !chosen.length;
      bar.querySelector("[data-bk-selected]").textContent = window.SW.t("%(num)s selected", { num: chosen.length });
      bar.querySelector("[data-bk-selected-size]").textContent = window.SW.formatSize(bytes);
      var shown = boxes(true);
      if (all) {
        all.checked = shown.length > 0 && shown.every(function (b) { return b.checked; });
        all.indeterminate = !all.checked && shown.some(function (b) { return b.checked; });
      }
    }
    function filter() {
      var q = window.SW.fold((search && search.value || "").trim());
      var any = false;
      rows().forEach(function (r) {
        var show = (!kind || r.dataset.bkKind === kind) && (!q || window.SW.fold(r.dataset.bkText).indexOf(q) >= 0);
        r.hidden = !show;
        if (!show) r.querySelector("input[type=checkbox]").checked = false;
        any = any || show;
      });
      card.querySelectorAll("[data-bk-day]").forEach(function (day) {
        var next = day.nextElementSibling, visible = false;
        while (next && next.hasAttribute("data-bk-row")) { visible = visible || !next.hidden; next = next.nextElementSibling; }
        day.hidden = !visible;
      });
      var none = card.querySelector("[data-bk-none]");
      if (none) none.hidden = any || !rows().length;
      refresh();
    }
    scope.on(card, "click", function (e) {
      var button = e.target.closest("[data-bk-kind]");
      if (!button || button.tagName !== "BUTTON") return;
      kind = button.dataset.bkKind;
      card.querySelectorAll("button[data-bk-kind]").forEach(function (b) {
        b.classList.toggle("is-on", b === button);
        b.setAttribute("aria-pressed", b === button ? "true" : "false");
      });
      filter();
    });
    if (search) scope.on(search, "input", filter);
    if (all) scope.on(all, "change", function () { boxes(true).forEach(function (b) { b.checked = all.checked; }); refresh(); });
    scope.on(card, "change", function (e) { if (e.target.matches("[data-bk-row] input[type=checkbox]")) refresh(); });
    // Descargar las marcadas: una tras otra (cada una por su ruta: se audita igual que la de su fila)
    scope.on(card, "click", function (e) {
      if (!e.target.closest("[data-bk-download-selected]")) return;
      rows().filter(function (r) { return !r.hidden && r.querySelector("input[type=checkbox]").checked; })
        .forEach(function (r, i) {
          setTimeout(function () {
            var a = window.SW.el("a");
            a.href = r.dataset.download;
            a.setAttribute("download", "");
            a.hidden = true;
            document.body.appendChild(a);
            a.click();
            a.remove();
          }, i * 800);
        });
    });
    refresh();
  });

  // Buscar en la lista de copias (lo escrito, sin tildes ni mayúsculas, en su fecha, su nombre, su origen o quién)
  window.SW.component("[data-bk-search]", function (input, scope) {
    var list = input.closest(".bk-panel-list");
    scope.on(input, "input", function () {
      var q = window.SW.fold(input.value.trim());
      list.querySelectorAll("[data-bk-text]").forEach(function (li) {
        li.hidden = Boolean(q) && window.SW.fold(li.dataset.bkText).indexOf(q) < 0;
      });
    });
  });

  // ⓘ de una copia (Copias): una ventana con todo lo que se sabe de ella (settings.backup_info); su «Restaurar» la
  // abre en la pestaña Restaurar sin recargar
  window.SW.component("#backups", function (card, scope) {
    scope.on(card, "click", function (e) {
      var button = e.target.closest("[data-bk-info]");
      if (!button) return;
      button.disabled = true;
      window.SW.page(button.dataset.bkInfo).then(window.SW.text).then(function (html) {
        var modal = window.SW.dialog({ cls: "is-wide bk-info-modal", label: "bk-info-title", html: html, focus: button });
        modal.dialog.addEventListener("click", function (ev) {
          var link = ev.target.closest("[data-bk-restore]");
          if (!link) return;
          ev.preventDefault();
          modal.close();
          chooseBackup(link.getAttribute("data-bk-restore"), link.href);
        });
      }).catch(function () { window.SW.error(window.SW.t("Network error.")); })
        .then(function () { button.disabled = false; });
    });
  });

  window.SW.component("#backups, #bk-restore", function (card, scope) {
    scope.on(card, "click", function (e) {
      var link = e.target.closest("[data-bk-restore]");
      if (!link) return;
      e.preventDefault();
      chooseBackup(link.getAttribute("data-bk-restore") || link.href, link.href);
    });
  });

})();
