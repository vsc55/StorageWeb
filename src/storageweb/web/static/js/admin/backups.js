// Sistema → Copias de seguridad:
// - Copias ([data-bk-list]): filtros por origen, buscador, marcar copias y la barra de las marcadas (Descargar: una tras
//   otra); ⓘ de una copia ([data-bk-info]): una ventana con todo sobre ella.
// - Restaurar en paneles ([data-bk-panel]): del alto de la zona libre, con su buscador ([data-bk-search]).
// - Restaurar en una fila de Copias y elegir otra copia o pestaña en Restaurar (los dos, [data-bk-restore]):
//   se trae solo la parte #bk-restore con esa copia elegida (?restore=), el formulario de confirmar (#bk-restore-form)
//   pasa a enviar a esa copia y se abre su pestaña, sin recargar.
// - Retención ([data-retention]): aquí o fuera del servidor, las políticas ya hechas, lo que se tendrá con el tiempo con los
//   números escritos y la ventana con las copias que se irían. Los enlaces [data-bk-tab] llevan a otra pestaña.
(function () {
  "use strict";
  var ANCHOR = "f-backup-restore";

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
  // Solo la parte de Restaurar (la ruta backup_restore_part, data-bk-restore; sin ella, la página): no se calcula el
  // resto de la página para cambiar de copia o de pestaña
  function chooseBackup(url, page) {
    return window.SW.swapParts("#bk-restore", url).then(function (found) {
      if (!found) { location.href = page; return; }
      // El formulario de confirmar está fuera (no se anidan en el de los ajustes): ahora envía a la copia elegida
      var part = document.getElementById("bk-restore");
      var form = document.getElementById("bk-restore-form");
      if (part && form && part.dataset.restoreUrl) form.action = part.dataset.restoreUrl;
      openTab(document.getElementById(ANCHOR));
    });
  }

  // Restaurar, en paneles: del alto de la zona libre (hasta abajo de la ventana; la lista y la ficha se desplazan por su
  // cuenta). Solo se mide con la pestaña a la vista (escondida no tiene sitio): al abrirla y al cambiar la ventana. En
  // estrecho la ficha va debajo de la lista: el alto que pidan las dos, y se desplaza la página
  window.SW.component("[data-bk-panel]", function (panel, scope) {
    function fit() {
      if (!panel.offsetParent) return;
      if (window.matchMedia("(max-width: 1000px)").matches) { panel.style.height = ""; return; }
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
        .map(function (r) { return r.querySelector("input[type=checkbox]"); }).filter(Boolean);   // las que faltan, sin casilla
    }
    function checked(r) { return Boolean(r.querySelector("input[type=checkbox]:checked")); }
    function refresh() {
      var chosen = rows().filter(checked);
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
        if (!show && checked(r)) r.querySelector("input[type=checkbox]").checked = false;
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
        b.classList.toggle("is-active", b === button);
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
      rows().filter(function (r) { return !r.hidden && checked(r); })
        .forEach(function (r, i) {
          setTimeout(function () {
            var a = window.SW.el("a");
            a.href = r.dataset.downloadUrl;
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
      list.querySelectorAll("[data-bk-group]").forEach(function (group) {      // un grupo sin ninguna a la vista, fuera
        var next = group.nextElementSibling, visible = false;
        while (next && !next.hasAttribute("data-bk-group")) { visible = visible || !next.hidden; next = next.nextElementSibling; }
        group.hidden = !visible;
      });
    });
  });

  // ⓘ de una copia (Copias): una ventana con todo lo que se sabe de ella (settings.backup_info); su «Restaurar» la
  // abre en la pestaña Restaurar sin recargar. Si falta su archivo, «Subir» ([data-bk-upload]) lo sube en cuanto se elige y
  // renueva la página por partes
  function uploadFrom(modal, input) {
    var file = input.files && input.files[0], label = input.closest("label");
    if (!file) return;
    var body = new FormData();
    body.append("backup", file);
    input.disabled = true;
    label.classList.add("is-busy");
    label.setAttribute("aria-busy", "true");
    window.SW.fetch(input.dataset.bkUpload, { method: "POST", body: body }).then(window.SW.json).then(function (data) {
      window.SW.notify(data.message, data.ok ? "ok" : "error");
      if (!data.ok) return;
      modal.close();
      return window.SW.swapParts("#bk-band, #bk-now, #backups, #bk-restore");
    }).catch(function () { window.SW.error(window.SW.t("Network error.")); }).then(function () {
      input.disabled = false;
      input.value = "";
      label.classList.remove("is-busy");
      label.removeAttribute("aria-busy");
    });
  }
  window.SW.component("#backups", function (card, scope) {
    scope.on(card, "click", function (e) {
      var button = e.target.closest("[data-bk-info]");
      if (!button) return;
      button.disabled = true;
      window.SW.page(button.dataset.bkInfo).then(window.SW.text).then(function (html) {
        var modal = window.SW.dialog({ cls: "is-wide bk-info-modal", open: false, label: "bk-info-title", html: html, focus: button });
        var info = modal.dialog.querySelector(".bk-info");
        modal.dialog.classList.add("is-" + info.dataset.tone);              // el color: si sirve aquí
        modal.dialog.classList.toggle("is-large", !info.matches(".is-missing"));   // dos columnas, salvo si falta su archivo
        modal.dialog.showModal();
        modal.dialog.addEventListener("change", function (ev) {
          if (ev.target.matches("[data-bk-upload]")) uploadFrom(modal, ev.target);
        });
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

  // Un enlace a otra pestaña (data-bk-tab: algo de dentro de ella), sin recargar; data-bk-place, además, qué retención
  window.SW.component(".js-tabs", function (box, scope) {
    scope.on(box, "click", function (e) {
      var link = e.target.closest("[data-bk-tab]");
      if (!link) return;
      e.preventDefault();
      var place = link.dataset.bkPlace && box.querySelector('[data-retention-place="' + link.dataset.bkPlace + '"]');
      if (place) place.click();
      openTab(document.querySelector(link.dataset.bkTab));
    });
  });

  // Retención. La cuenta (cuántas habrá, cuáles se irían) la hace siempre el servidor con lo que hay escrito en el
  // formulario, sin guardarlo
  window.SW.component("[data-retention]", function (root, scope) {
    var form = root.closest("form"), timer = null, asked = 0;
    var preview = root.querySelector("[data-retention-preview]");
    var places = root.querySelector("[data-retention-places]");
    function place() { return places.querySelector("[aria-pressed=true]").dataset.retentionPlace; }
    function panel(name) { return root.querySelector('[data-retention-panel="' + name + '"]'); }
    function numbers(name) { return panel(name).querySelectorAll(".bk-keep-rows input[type=number]"); }

    function choose(name) {
      places.querySelectorAll("[data-retention-place]").forEach(function (b) {
        b.setAttribute("aria-pressed", String(b.dataset.retentionPlace === name));
        panel(b.dataset.retentionPlace).hidden = b.dataset.retentionPlace !== name;
      });
      preview.hidden = preview.dataset.places.split(" ").indexOf(name) < 0;
    }
    // El botón de la política que coincide con los números, pulsado
    function mark() {
      ["backup", "offsite"].forEach(function (name) {
        var now = Array.prototype.map.call(numbers(name), function (i) { return i.value; }).join(",");
        panel(name).querySelectorAll("[data-retention-preset]").forEach(function (b) {
          b.setAttribute("aria-pressed", String(b.dataset.retentionPreset === now));
        });
      });
      var manual = form.elements.maintenance_backup_rotate_manual;
      root.querySelector("[data-retention-manual]").hidden = manual.checked;
    }
    function post(url, name) {
      return window.SW.fetch(url + "?place=" + name, { method: "POST", body: new FormData(form), headers: { Accept: "text/html" } })
        .then(window.SW.text);
    }
    function ask() {
      var turn = ++asked, names = ["backup", "offsite"];
      Promise.all(names.map(function (name) { return post(root.dataset.forecastUrl, name); })).then(function (found) {
        if (turn !== asked) return;                  // ya se ha pedido otra más nueva
        found.forEach(function (html, i) {
          var fresh = new DOMParser().parseFromString(html, "text/html").getElementById("bk-forecast-" + names[i]);
          var now = document.getElementById("bk-forecast-" + names[i]);
          if (fresh && now) window.SW.swap(now, fresh);
        });
      }).catch(function () { /* sin red: se queda la de antes; se vuelve a pedir al cambiar otro número */ });
    }
    function askSoon() { mark(); clearTimeout(timer); timer = setTimeout(ask, 300); }

    places.hidden = false;
    // La de fuera, si es la que tiene un error o a la que lleva la dirección (el buscador: #f-maintenance-offsite_…)
    var target = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    var away = panel("offsite");
    choose(away.querySelector(".has-error") || (target && away.contains(target)) ? "offsite" : "backup");
    scope.on(root, "invalid", function (e) { if (away.contains(e.target)) choose("offsite"); else if (panel("backup").contains(e.target)) choose("backup"); }, true);

    scope.on(root, "click", function (e) {
      var button = e.target.closest("button");
      if (!button) return;
      if (button.dataset.retentionPlace) choose(button.dataset.retentionPlace);
      if (button.dataset.retentionPreset) {
        var steps = button.dataset.retentionPreset.split(",");
        numbers(button.closest("[data-retention-panel]").dataset.retentionPanel).forEach(function (input, i) {
          if (input.disabled) return;                // fijado en config.json o en el entorno
          input.value = steps[i];
          input.dispatchEvent(new Event("input", { bubbles: true }));
        });
      }
    });
    scope.on(root, "input", askSoon);
    scope.on(root, "change", askSoon);
    // Con un borrador sin guardar (admin/forms.js lo pone al llegar), la previsión de la página es la de lo guardado
    setTimeout(function () {
      if (Array.prototype.some.call(root.querySelectorAll("input"), function (i) { return i.type === "checkbox" ? i.checked !== i.defaultChecked : i.value !== i.defaultValue; })) askSoon();
    }, 0);
    scope.on(form, "reset", function () { setTimeout(askSoon, 0); });
    scope.later(function () { clearTimeout(timer); });

    // «Ver qué copias se irían»: la ventana, que se vuelve a pedir al proteger una desde ella
    scope.on(preview, "click", function () {
      var name = place(), modal = null;
      function fill() {
        return post(root.dataset.previewUrl, name).then(function (html) {
          if (modal) {
            modal.dialog.innerHTML = html;
            window.SW.wire(modal.dialog);
          } else {
            modal = window.SW.dialog({ cls: "is-wide bk-leaving-modal", label: "bk-leaving-title", html: html, focus: preview,
              onClose: function () { document.removeEventListener("sw:quiet-done", again); } });
            document.addEventListener("sw:quiet-done", again);
          }
          var tone = modal.dialog.querySelector(".bk-info").dataset.tone;
          ["ok", "warn", "danger"].forEach(function (key) { modal.dialog.classList.toggle("is-" + key, tone === key); });
        });
      }
      function again(e) { if (e.target.id === "bk-protect") fill().catch(function () { window.SW.error(window.SW.t("Network error.")); }); }
      preview.disabled = true;
      fill().catch(function () { window.SW.error(window.SW.t("Network error.")); }).then(function () { preview.disabled = false; });
    });
  });

  window.SW.component("#backups, #bk-restore", function (card, scope) {
    scope.on(card, "click", function (e) {
      var link = e.target.closest("[data-bk-restore]"), item = e.target.closest(".bk-menu a");
      if (item) item.closest("details").open = false;      // elegido Descargar o Restaurar, el menú de la fila se cierra
      if (!link) return;
      e.preventDefault();
      chooseBackup(link.getAttribute("data-bk-restore") || link.href, link.href);
    });
  });

})();
