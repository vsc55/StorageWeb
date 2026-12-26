// Panel de desarrollo: las páginas al día (static/js/live.js), la pestaña «Al día».
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ las páginas al día (static/js/live.js)
  // Lo que vigila esta página, cada pregunta y lo que contestó el servidor, lo que sabe el contador del servidor de
  // cada cosa vigilada (/_dev/live) y botones para probarlo: preguntar ya, simular un cambio, mirar el disco ya
  var liveServer = null, liveLoading = false;
  function liveIds() { var st = SW.live && SW.live.state(); return st ? st.ids : []; }
  function liveQuery(ids) { return ids.map(function (i) { return "id=" + encodeURIComponent(i); }).join("&"); }
  function loadLiveServer() {
    var ids = liveIds();
    if (!ids.length || liveLoading) return;
    liveLoading = true;
    D.devGet("/_dev/live?" + liveQuery(ids)).then(function (d) { liveServer = d; })
      .catch(function () { liveServer = { error: true }; })
      .then(function () { liveLoading = false; D.renderPanel(); });
  }
  function seqOf(v) { return v ? String(v).split("-").pop() : "—"; }
  function secondsAgo(when) { return Math.max(0, Math.round((Date.now() - when) / 1000)); }
  var RESULT_LABELS = { unchanged: "sin cambios", merged: "mezclada", updated: "actualizada", notice: "aviso" };
  function liveResult(e) {
    if (!e) return "";
    if (e.result === "error") return "error: " + (e.error || "");
    return RESULT_LABELS[e.result] + (e.busy ? " (a medias: " + e.busy + ")" : "");
  }
  function liveTab() {
    var box = D.el("div"), st = SW.live && SW.live.state();
    var log = SW.live ? SW.live.log() : [];
    if (!st) {
      box.appendChild(D.el("p", "sw-dev-empty", "Esta página no se pone al día sola: solo la carpeta del explorador, " +
                          "Recientes y la papelera, y solo si storage.live_seconds no es 0."));
      D.section(box, "Lo que pasó en las páginas de antes", log.map(liveRow));
      return box;
    }
    var grid = D.el("div", "sw-dev-blocks");
    grid.appendChild(D.block("Esta página se pone al día sola", st.busy ? "A medias: " + st.busy : "Cada " + st.interval_seconds + " s", !!st.busy,
      "«Simular un cambio»: la próxima pregunta la pone al día (o avisa con «Actualizar», si estás a medias).", [
        [D.button("Preguntar ya", function () { SW.live.ask(); }, "is-on"),
         D.button("Simular un cambio aquí", function () {
           D.devPost("/_dev/live/bump", { ids: st.ids }).then(function (d) { liveServer = d; SW.live.ask(); });
         }),
         st.scan ? D.button("Mirar el disco ya", function () {
           D.devPost("/_dev/live/rescan", { ids: st.ids }).then(function (d) { liveServer = d; SW.live.ask(); });
         }) : null]]));
    box.appendChild(grid);
    var last = st.last;
    box.appendChild(D.kv({
      "Vigila": st.ids.length + " (" + st.ids.join(", ") + ")",
      "Versión de la página": seqOf(st.version) + "  (" + st.version + ")",
      "Pregunta cada": st.interval_seconds + " s" + (st.hidden ? " · la pestaña no está a la vista: espera a que vuelva" : ""),
      "Mira el disco por fuera": st.scan ? st.scan.address + ":/" + st.scan.path : "no (no es una carpeta)",
      "Última pregunta": last ? "hace " + secondsAgo(last.at) + " s · " + last.ms + " ms · contestó " + seqOf(last.answer) + " · " + liveResult(last) : "todavía no",
      "Próxima": st.asking ? "preguntando…" : (st.nextAt ? "en " + Math.max(0, Math.round((st.nextAt - Date.now()) / 1000)) + " s" : "—"),
      "¿A medias?": st.busy || "no (si cambia algo, se pone al día sola)",
      "Aviso «Actualizar» a la vista": st.notice ? "sí" : "no",
    }));
    if (!liveServer || (liveServer.ids && Object.keys(liveServer.ids).join() !== st.ids.join())) {
      loadLiveServer();
    } else if (liveServer.ids) {
      box.appendChild(D.el("p", "sw-dev-note", "En el servidor (arranque " + liveServer.boot + " · último cambio de todos #" +
                          liveServer.seq + " · " + liveServer.tracked + " cosas con cambios)"));
      box.appendChild(D.table(st.ids.map(function (id) {
        var s = liveServer.ids[id] || {};
        return { vigila: id, "último cambio": s.seq ? "#" + s.seq : "ninguno desde que arrancó",
                 "mirado el disco": s.scanned_ago === null || s.scanned_ago === undefined ? "nunca"
                   : (s.scanned_ago < 0 ? "en la próxima pregunta" : "hace " + Math.round(s.scanned_ago) + " s") };
      })));
    }
    D.section(box, "Cada pregunta (lo último, arriba)", log.slice().reverse().map(liveRow));
    return box;
  }
  function liveRow(e) {
    return { hora: e.at.toLocaleTimeString(), ms: e.ms, "página": seqOf(e.page), "contestó": seqOf(e.answer),
             resultado: liveResult(e), _warn: e.result === "notice", _dim: e.result === "unchanged" };
  }
  // Cada pregunta: con la pestaña abierta, se pinta otra vez (y lo del servidor se vuelve a pedir)
  document.addEventListener("sw:live", function () {
    if (D.panel && !D.panel.hidden && D.active === "live") { liveServer = null; D.renderPanel(); }
    else if (D.pillNode) D.pill();
  });

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { liveResult, liveRow, liveTab, secondsAgo });
})();
