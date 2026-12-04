// Explorador: ponerse al día sin recargar ni avisar (live.js llama a table.swLiveMerge cuando algo cambió en la
// carpeta). Pide la misma página por detrás y mezcla las filas por su ruta (data-rel): las que cambian se sustituyen
// conservando si estaban elegidas, las nuevas entran en su sitio con una marca que se desvanece (.is-new) y las que
// ya no están se quitan. También renueva lo de alrededor (favoritos, el resumen de la carpeta, el pie de la lista).
// Si la tabla ya no es la misma (otras columnas) o la respuesta no sirve, devuelve false y live.js recarga.
(function () {
  "use strict";
  var SW = window.SW;
  // Lo de alrededor que se renueva por dentro (app.js y listing.js guardan referencias a estos nodos: se quedan)
  var PARTS = ["#fav-block", "#details-empty"];

  // Lo que se ve de una fila y sus datos: si no cambia, la fila se queda tal cual (con su miniatura, su foco…)
  function signature(row) {
    var data = Object.keys(row.dataset).filter(function (k) { return k !== "swRow"; }).sort()
      .map(function (k) { return k + "=" + row.dataset[k]; }).join("|");
    return data + "#" + row.textContent.replace(/\s+/g, " ").trim();
  }

  function columns(table) {
    return Array.prototype.map.call(table.tHead.rows[0].cells, function (th) { return th.dataset.col || ""; }).join(",");
  }

  SW.component("#file-table", function (table, scope) {
    table.swLiveMerge = function () {
      return SW.page(location.pathname + location.search)
        .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
        .then(function (html) { return merge(new DOMParser().parseFromString(html, "text/html")); })
        .catch(function () { return false; });
    };
    scope.later(function () { delete table.swLiveMerge; });

    function merge(doc) {
      var fresh = doc.getElementById("file-table");
      var files = SW.files;
      // Otras columnas u otra disposición (otros anchos, el panel: la cambió la administración o lo de serie): no se
      // mezcla, la página se trae entera (o se avisa si está a medias de algo)
      if (!fresh || !files || !table.isConnected || columns(fresh) !== columns(table)) return false;
      if (fresh.dataset.layoutRev !== table.dataset.layoutRev) return false;
      var body = table.tBodies[0];
      var rows = files.rows;
      var before = rows.length;
      var incoming = Array.prototype.slice.call(fresh.querySelectorAll("tr.file-row"));
      var wanted = {};
      incoming.forEach(function (r) { wanted[r.dataset.rel] = true; });
      var mine = {};
      rows.forEach(function (r) { mine[r.dataset.rel] = r; });
      // Lo que trae la página es su primer trozo: más allá de él (lo cargado al bajar) no se sabe, así que no se quita
      var foot = doc.getElementById("listing-foot");
      var complete = !foot || !foot.dataset.next;
      var covered = -1;
      rows.forEach(function (r, i) { if (wanted[r.dataset.rel]) covered = i; });
      rows.slice().forEach(function (r, i) {
        if (!wanted[r.dataset.rel] && (complete || i < covered)) r.remove();
      });
      var previous = null;
      incoming.forEach(function (r) {
        var old = mine[r.dataset.rel];
        var node;
        if (old && old.isConnected) {
          node = old;
          if (signature(old) !== signature(r)) {
            node = document.importNode(r, true);
            var box = node.querySelector("input.row-check");
            if (box) box.checked = files.checkbox(old).checked;
            old.replaceWith(node);
          }
        } else {
          node = document.importNode(r, true);
          node.classList.add("is-new");
          setTimeout(function () { node.classList.remove("is-new"); }, 4000);
        }
        if (!node.isConnected || node.previousElementSibling !== previous) {
          if (previous) previous.after(node);
          else body.insertBefore(node, body.firstChild);
        }
        if (node !== old) SW.wire(node);
        previous = node;
      });
      // La fila de carpeta vacía: fuera si hay algo; si se ha quedado vacía, la de la página nueva
      var empty = body.querySelector("tr.row-empty");
      if (incoming.length && empty) empty.remove();
      var freshEmpty = fresh.querySelector("tr.row-empty");
      if (!incoming.length && freshEmpty && !body.querySelector("tr.row-empty")) body.appendChild(document.importNode(freshEmpty, true));
      rows.length = 0;
      Array.prototype.push.apply(rows, body.querySelectorAll("tr.file-row"));
      PARTS.forEach(function (sel) {
        var now = document.querySelector(sel), next = doc.querySelector(sel);
        if (!now || !next || now.innerHTML === next.innerHTML) return;
        now.innerHTML = next.innerHTML;
        SW.wire(now);
        now.dispatchEvent(new CustomEvent("sw:content", { bubbles: true, detail: now }));
      });
      // El pie de una carpeta grande: sus cuentas y lo siguiente que cargar (listing.js lo lee de ahí)
      var nowFoot = document.getElementById("listing-foot");
      if (nowFoot && foot) {
        ["next", "total", "filter"].forEach(function (k) { if (foot.dataset[k] !== undefined) nowFoot.dataset[k] = foot.dataset[k]; });
        var status = document.getElementById("listing-status"), freshStatus = doc.getElementById("listing-status");
        if (status && freshStatus) status.textContent = freshStatus.textContent;
      }
      files.update();
      table.dispatchEvent(new CustomEvent("sw:merged", { bubbles: true, detail: { delta: rows.length - before } }));
      return { delta: rows.length - before };
    }
  });
})();
