// «Mi actividad»: el gráfico de los últimos 7 días (templates/profile/_activity_macros.html week_bars: la altura de cada barra
// viene en data-height, la CSP no deja «style=» en el HTML), en Mi perfil y en el widget del Inicio; y en Mi perfil
// (templates/profile/_activity.html) el detalle de cada entrada en un diálogo (los datos van en #activity-data: la
// frase, cuándo, dónde, desde dónde, la IP y, si toca, abrir la carpeta o verlo en la papelera). Componentes: también
// si la sección llega sin recargar (al ponerse al día sola, live.js). La línea de tiempo sigue al bajar con la pieza
// común [data-more-list] (common.js)
(function () {
  "use strict";

  window.SW.component(".act-bar-fill[data-height]", function (bar) {
    var h = Math.max(0, Math.min(100, parseFloat(bar.getAttribute("data-height")) || 0));
    bar.style.height = (h ? Math.max(h, 4) : 0) + "%";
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
      field("when").textContent = when(e.at);
      // Dónde: un enlace a la carpeta cuando se puede abrir; si no, el texto (o una raya)
      var where = field("where_link");
      where.textContent = e.where || "";
      link("where_link", e.folder_url && e.where ? e.folder_url : "");
      field("where").textContent = e.folder_url && e.where ? "" : (e.where || "—");
      field("via").textContent = e.via || "—";
      row("ip", e.ip);
      row("size", e.size_text);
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
