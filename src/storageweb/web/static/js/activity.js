// «Mi actividad»: el gráfico de los últimos 7 días (templates/_activity_macros.html week_bars: la altura de cada barra
// viene en data-height, la CSP no deja «style=» en el HTML), en Mi perfil y en el widget del Inicio; y en Mi perfil
// (templates/_profile_activity.html) el detalle de cada entrada en un diálogo (los datos van en #activity-data: la
// frase, cuándo, dónde, desde dónde, la IP y, si toca, abrir la carpeta o verlo en la papelera). Componentes: también
// si la sección llega sin recargar (al ponerse al día sola, live.js)
(function () {
  "use strict";

  window.SW.component(".act-bar-fill[data-height]", function (bar) {
    var h = Math.max(0, Math.min(100, parseFloat(bar.getAttribute("data-height")) || 0));
    bar.style.height = (h ? Math.max(h, 4) : 0) + "%";
  });

  // La línea de tiempo, sin páginas: «Mostrar más» trae el trozo siguiente (?part=1&offset=N) al verlo (al bajar) o al
  // pulsarlo. Un día que sigue en el trozo nuevo se une al de antes (data-day); data-loaded-more en la línea hace que
  // live.js avise con «Actualizar» en vez de volver al primer trozo sin preguntar
  window.SW.component("#act-timeline", function (line, scope) {
    function load(button) {
      if (!button || button.dataset.loading) return;
      button.dataset.loading = "1";
      button.disabled = true;
      SW.fetch(button.getAttribute("data-more"), { headers: { "Accept": "text/html" } })
        .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
        .then(function (html) {
          var holder = document.createElement("div");
          holder.innerHTML = html;
          var more = button.closest(".act-more");
          var lastDay = line.querySelectorAll(".act-day");
          lastDay = lastDay[lastDay.length - 1];
          Array.prototype.slice.call(holder.children).forEach(function (child) {
            if (lastDay && child.matches(".act-day") && child.getAttribute("data-day") === lastDay.getAttribute("data-day")) {
              var into = lastDay.querySelector(".act-items");
              Array.prototype.slice.call(child.querySelectorAll(".act-items > .act-item")).forEach(function (li) {
                into.appendChild(li);
              });
              SW.wire(into);
              return;
            }
            more.before(child);
            if (child.matches(".act-day")) lastDay = child;
            SW.wire(child);
          });
          more.remove();
          line.setAttribute("data-loaded-more", "1");
        })
        .catch(function () {
          delete button.dataset.loading;
          button.disabled = false;
          SW.error(SW.t("Network error."));
        });
    }
    var seen = "IntersectionObserver" in window ? new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        seen.unobserve(en.target);
        load(en.target);
      });
    }, { rootMargin: "300px" }) : null;
    function watch() {
      var button = line.querySelector("[data-more]");
      if (button && seen && !button.dataset.watched) { button.dataset.watched = "1"; seen.observe(button); }
    }
    watch();
    var observer = new MutationObserver(watch);
    observer.observe(line, { childList: true });
    scope.on(line, "click", function (ev) {
      var button = ev.target.closest && ev.target.closest("[data-more]");
      if (button) load(button);
    });
    return function () { observer.disconnect(); if (seen) seen.disconnect(); };
  });

  window.SW.component("#activity", function (box, scope) {
    // Los datos se leen al abrir: al pasar de página de la tabla solo cambian las filas y #activity-data
    // (data-reload-part); en la línea de tiempo cada trozo trae su <script class="act-data">
    function entryData(id) {
      var found = null;
      Array.prototype.some.call(box.querySelectorAll("script.act-data"), function (source) {
        try { found = JSON.parse(source.textContent)[id] || null; } catch (e) { found = null; }
        return !!found;
      });
      return found;
    }
    var dialog = box.querySelector("#activity-detail");
    if (!dialog) return;
    var field = function (name) { return dialog.querySelector('[data-field="' + name + '"]'); };
    var when = function (iso) {
      try { return new Date(iso).toLocaleString(document.documentElement.lang || undefined, { dateStyle: "full", timeStyle: "medium" }); }
      catch (e) { return iso; }
    };

    function show(name, text) {
      var el = field(name);
      el.textContent = text || "";
      el.hidden = !text;
    }
    function row(name, text) {
      var line = dialog.querySelector('[data-row="' + name + '"]');
      field(name).textContent = text || "";
      line.hidden = !text;
    }
    function link(name, href) {
      var el = field(name);
      el.hidden = !href;
      if (href) el.setAttribute("href", href); else el.removeAttribute("href");
    }

    function open(id) {
      var e = entryData(id);
      if (!e) return;
      var icon = field("icon");
      icon.className = "act-icon is-" + (e.tone || "acct");
      icon.querySelector("use").setAttribute("href", "#i-" + (e.icon || "doc"));
      field("text").textContent = e.text;
      show("note", e.note);
      field("when").textContent = when(e.ts);
      // Dónde: un enlace a la carpeta cuando se puede abrir; si no, el texto (o una raya)
      var where = field("where_link");
      where.textContent = e.where || "";
      link("where_link", e.folder_url && e.where ? e.folder_url : "");
      field("where").textContent = e.folder_url && e.where ? "" : (e.where || "—");
      field("via").textContent = e.via || "—";
      row("ip", e.ip);
      row("size", e.size);
      field("hint").hidden = e.hint !== "failed";
      link("folder_url", e.folder_url);
      link("trash_url", e.trash_url);
      if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
    }

    // Cerrar: un botón (no un <form method="dialog">, que la navegación suave tomaría por un envío)
    scope.on(dialog, "click", function (ev) {
      if (ev.target === dialog || (ev.target.closest && ev.target.closest("[data-close]"))) dialog.close();
    });

    scope.on(box, "click", function (ev) {
      var button = ev.target.closest && ev.target.closest("[data-entry]");
      if (button) { ev.preventDefault(); open(button.getAttribute("data-entry")); }
    });
  });
})();
