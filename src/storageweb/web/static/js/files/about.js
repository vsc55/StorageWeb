// El explorador: al elegir un archivo, el panel de detalles pide lo que el índice sabe de él (H3: sus copias idénticas,
// su historia y su huella; files.search_about) y lo pone debajo de sus datos. app.js avisa con «sw:details» cada vez
// que cambia lo elegido. Lo pedido se recuerda solo unos segundos (FRESH_MS) y se olvida cuando la carpeta cambia
// (sw:merged, de files/live-merge.js): una copia recién hecha cambia las copias de su original.
(function () {
  "use strict";

  var FRESH_MS = 5000;

  window.SW.component("#details-about", function (box, ctx) {
    var cache = {};                                     // ruta → {html, at}
    var timer = null;
    var wanted = "";

    function show(html) {
      var tpl = document.createElement("template");
      tpl.innerHTML = html;
      box.replaceChildren(tpl.content);
      box.hidden = !box.firstElementChild;
      window.SW.wire(box);
    }
    ctx.on(document, "sw:details", function (e) {
      var row = e.detail && e.detail.row;
      clearTimeout(timer);
      // (una carpeta no tiene; uno en cuarentena por Integridad, tampoco, salvo a quien puede analizarlo)
      if (!row || row.dataset.dir === "1" || (row.dataset.blocked === "1" && row.dataset.analyse !== "1")) { wanted = ""; box.hidden = true; box.replaceChildren(); return; }
      var rel = row.dataset.rel;
      wanted = rel;
      var known = cache[rel];
      if (known && Date.now() - known.at < FRESH_MS) { show(known.html); return; }
      box.hidden = true;
      timer = setTimeout(function () {
        window.SW.page(box.dataset.about + "&path=" + encodeURIComponent(rel))
          .then(function (r) { return r.ok ? r.text() : ""; })
          .then(function (html) {
            cache[rel] = { html: html, at: Date.now() };
            if (wanted === rel) show(html);
          }, function () { /* sin red: el panel sigue con lo demás */ });
      }, 150);
    });
    ctx.on(document, "sw:merged", function () { cache = {}; });   // algo cambió en la carpeta
    // «Calcular la huella» (grande o de una ubicación externa): sin recargar; el botón espera mientras tanto
    ctx.on(box, "submit", function (e) {
      var form = e.target.closest("form[data-fingerprint]");
      if (!form) return;
      e.preventDefault();
      var button = form.querySelector("button");
      button.disabled = true;
      button.textContent = window.SW.t("Computing…");
      var rel = wanted;
      window.SW.fetch(form.action, { method: "POST", body: new FormData(form), headers: { Accept: "text/html" } })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function (html) {
          cache[rel] = { html: html, at: Date.now() };
          if (wanted === rel) show(html);
        }, function () { button.disabled = false; window.SW.error(window.SW.t("Network error.")); });
    });
    ctx.later(function () { clearTimeout(timer); });
  });
})();
