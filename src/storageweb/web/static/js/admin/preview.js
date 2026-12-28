// Sistema → Vista previa:
// - «+ Añadir» ([data-pv-add], en Ahora y en Qué archivos): pone esa extensión en la lista de las que se abren (la de
//   etiquetas de admin/tag-list.js, como si se escribiera y se pulsara Intro; queda sin guardar) y sus botones
//   desaparecen; tampoco salen las que ya están en la lista, también tras quitarla o tras «Descartar».
// - «Las que se abren · N» ([data-pv-count]): cuántas hay en la lista, al día.
// - «¿Se abre este archivo?» ([data-pv-probe]): al escribir, pregunta a settings.preview_check con lo que hay en la
//   página (el visor encendido, las dos listas y los tipos de medios, aunque no estén guardados) qué pasa con el nombre
//   y por qué; Intro lo deja en la lista de probados (como mucho PROBED; empieza con unos ejemplos, data-probed) y se
//   vuelven a probar todos al cambiar algo.
(function () {
  "use strict";
  var t = window.SW.t;
  var PROBED = 5;

  function field(name) { return document.querySelector('[name="' + name + '"]'); }
  // Las de una lista de etiquetas (la textarea de origen: comas o líneas), en minúsculas y sin el punto
  function items(source) {
    return source ? source.value.split(/[,\n]/).map(function (x) { return x.trim().replace(/^\./, "").toLowerCase(); }).filter(Boolean) : [];
  }

  window.SW.component("[data-pv-offers]", function (box, scope) {
    var source = document.getElementById("pv-extensions");
    if (!source) return;
    function refresh() {
      var have = items(source);
      box.querySelectorAll("[data-pv-add]").forEach(function (b) {
        var gone = have.indexOf(b.dataset.pvAdd) >= 0;
        b.hidden = gone;
        var row = b.closest("li");
        if (row) row.hidden = gone;
      });
    }
    scope.on(box, "click", function (e) {
      var button = e.target.closest("[data-pv-add]");
      if (!button) return;
      var tags = source.nextElementSibling;
      var input = tags && tags.querySelector(".tags-input");
      if (input && input.swAdd) input.swAdd(button.dataset.pvAdd);
      refresh();
    });
    scope.on(source, "input", refresh);
    refresh();
  });

  // «Las que se abren · N»: cuántas hay, al día con lo escrito (sin guardar, Descartar, «De serie»)
  window.SW.component("[data-pv-count]", function (count, scope) {
    var source = document.getElementById("pv-extensions");
    if (!source) return;
    function refresh() { count.textContent = "· " + items(source).length; }
    scope.on(source, "input", refresh);
    scope.on(source, "change", refresh);
    refresh();
  });

  window.SW.component("[data-pv-probe]", function (card, scope) {
    var input = card.querySelector("[data-pv-probe-input]");
    var list = card.querySelector("[data-pv-probe-results]");
    var kinds = {};
    try { kinds = JSON.parse(card.dataset.kinds || "{}"); } catch (err) { kinds = {}; }
    var probed = [];
    try { probed = JSON.parse(card.dataset.probed || "[]").slice(0, PROBED); } catch (err) { probed = []; }
    var timer = null;
    var seq = 0;

    function why(r) {
      var kind = kinds[r.kind] || r.kind;
      if (kind !== kind.toUpperCase()) kind = kind.toLowerCase();   // dentro de la frase (menos una sigla: PDF)
      if (r.state === "open") return r.name_rule ? t("as %(kind)s: names like this always open", { kind: kind }) : t("as %(kind)s", { kind: kind });
      if (r.state === "blocked") return t("%(ext)s is in the blocked ones", { ext: "." + r.ext });
      if (r.reason === "off") return t("the viewer is off");
      if (r.reason === "media_off") return t("its kind is off in the Viewer tab");
      return t("%(ext)s is not in the list", { ext: "." + r.ext });
    }
    function paint(results) {
      list.textContent = "";
      results.forEach(function (r) {
        var li = window.SW.el("li");
        var badge = { open: ["badge-ok", t("opens")], download: ["badge-warn", t("is downloaded")], blocked: ["badge-err", t("blocked")] }[r.state];
        li.appendChild(window.SW.el("span", "badge " + badge[0], badge[1]));
        var what = window.SW.el("div");
        what.appendChild(window.SW.el("code", "", r.name));
        var line = window.SW.el("span", "muted small", why(r));
        if (r.offer && r.state === "download" && r.reason !== "off") {
          var add = window.SW.el("button", "btn btn-small btn-ghost", t("Add it"));
          add.type = "button";
          add.setAttribute("data-pv-add", r.ext);
          line.appendChild(document.createTextNode(" · "));
          line.appendChild(add);
        }
        what.appendChild(line);
        li.appendChild(what);
        list.appendChild(li);
      });
    }
    // Una respuesta que llega tarde (de lo que se escribía antes) se descarta
    function ask() {
      var names = [];
      if (input.value.trim()) names.push(input.value.trim());
      probed.forEach(function (n) { if (names.indexOf(n) < 0) names.push(n); });
      if (!names.length) { paint([]); return; }
      var mine = ++seq;
      var body = new FormData();
      var on = function (name) { var el = field(name); return el && el.checked ? "1" : "0"; };
      body.append("preview_enabled", on("preview_enabled"));
      ["images", "pdf", "video", "audio"].forEach(function (k) { body.append("preview_" + k, on("preview_" + k)); });
      body.append("preview_extensions", (field("preview_extensions") || {}).value || "");
      body.append("preview_blocked_extensions", (field("preview_blocked_extensions") || {}).value || "");
      names.forEach(function (n) { body.append("name", n); });
      window.SW.getJSON(card.dataset.pvProbe, { method: "POST", body: body }).then(function (data) {
        if (mine === seq) paint(data.results || []);
      }).catch(function () { /* sin red: sin respuesta; se vuelve a probar al escribir */ });
    }
    function askSoon() { clearTimeout(timer); timer = setTimeout(ask, 250); }

    // «Añadirla» (delegado: las filas se vuelven a pintar): a la lista de las que se abren, y se vuelve a probar
    scope.on(card, "click", function (e) {
      var button = e.target.closest("[data-pv-add]");
      if (!button) return;
      var source = document.getElementById("pv-extensions");
      var tags = source && source.nextElementSibling;
      var box = tags && tags.querySelector(".tags-input");
      if (box && box.swAdd) box.swAdd(button.dataset.pvAdd);
      askSoon();
    });
    scope.on(input, "input", askSoon);
    scope.on(input, "keydown", function (e) {
      if (e.key !== "Enter") return;
      e.preventDefault();                 // Intro no envía el formulario de los ajustes: deja el nombre en la lista
      var name = input.value.trim();
      if (!name) return;
      probed = [name].concat(probed.filter(function (n) { return n !== name; })).slice(0, PROBED);
      input.value = "";
      ask();
    });
    // Lo escrito en la página cambia lo que pasa: se vuelve a probar
    ["preview_enabled", "preview_images", "preview_pdf", "preview_video", "preview_audio", "preview_extensions", "preview_blocked_extensions"]
      .forEach(function (name) { var el = field(name); if (el) { scope.on(el, "input", askSoon); scope.on(el, "change", askSoon); } });
    scope.later(function () { clearTimeout(timer); });
    ask();                                // los ejemplos, ya probados con lo que hay en la página
  });
})();
