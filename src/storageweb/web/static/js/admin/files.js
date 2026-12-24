// Sistema → Archivos. En la pestaña Ocultos:
// - «Añadir de un clic» ([data-files-suggest]): cada botón añade su patrón a la lista (la de etiquetas de
//   admin/tag-list.js, como si se escribiera y se pulsara Intro) y desaparece; los que ya están en la lista no salen,
//   también tras quitar o añadir uno a mano o tras «Descartar».
// - «Probar una ruta» ([data-files-probe]): al escribir, pregunta a settings.files_hidden_check con los patrones que hay
//   en la lista (aunque no estén guardados) si la ruta queda oculta y por qué; Intro la deja en la lista de probadas
//   (como mucho PROBED, mientras se está en la página) y se vuelven a probar todas al cambiar los patrones.
(function () {
  "use strict";
  var t = window.SW.t;
  var PROBED = 5;

  // Los patrones que hay ahora en la lista (la textarea de origen: tag-list.js la mantiene, una línea cada uno)
  function lines(source) {
    return source ? source.value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean) : [];
  }

  window.SW.component("[data-files-suggest]", function (box, scope) {
    var source = document.getElementById("files-hidden");
    if (!source) return;
    function refresh() {
      var have = lines(source).map(function (x) { return x.toLowerCase(); });
      var shown = 0;
      box.querySelectorAll("button[data-pattern]").forEach(function (b) {
        b.hidden = have.indexOf(b.dataset.pattern.toLowerCase()) >= 0;
        if (!b.hidden) shown += 1;
      });
      box.hidden = !shown;
    }
    scope.on(box, "click", function (e) {
      var button = e.target.closest("button[data-pattern]");
      if (!button) return;
      var tags = source.nextElementSibling;
      var input = tags && tags.querySelector(".tags-input");
      if (input && input.swAdd) input.swAdd(button.dataset.pattern);
      refresh();
    });
    scope.on(source, "input", refresh);
    refresh();
  });

  window.SW.component("[data-files-probe]", function (card, scope) {
    var source = document.getElementById("files-hidden");
    var input = card.querySelector("[data-files-probe-input]");
    var list = card.querySelector("[data-files-probe-results]");
    var error = card.querySelector("[data-files-probe-error]");
    var probed = [];
    var timer = null;
    var seq = 0;

    function paint(results) {
      list.textContent = "";
      results.forEach(function (r) {
        var li = window.SW.el("li", r.hidden ? "is-hidden" : "is-shown");
        li.appendChild(window.SW.el("span", "badge " + (r.hidden ? "badge-err" : "badge-ok"), r.hidden ? t("hidden") : t("visible")));
        var what = window.SW.el("div");
        what.appendChild(window.SW.el("code", "", r.path));
        var why;
        if (!r.hidden) why = t("no pattern hides it");
        else if (r.inside) why = t("inside %(folder)s, hidden by %(pattern)s", { folder: r.folder, pattern: r.pattern });
        else why = t("by %(pattern)s", { pattern: r.pattern });
        what.appendChild(window.SW.el("span", "muted small", why));
        li.appendChild(what);
        list.appendChild(li);
      });
    }
    // Una respuesta que llega tarde (de lo que se escribía antes) se descarta
    function ask() {
      var paths = [];
      if (input.value.trim()) paths.push(input.value.trim());
      probed.forEach(function (p) { if (paths.indexOf(p) < 0) paths.push(p); });
      if (!paths.length) { paint([]); error.hidden = true; return; }
      var mine = ++seq;
      var body = new FormData();
      lines(source).forEach(function (p) { body.append("pattern", p); });
      paths.forEach(function (p) { body.append("path", p); });
      window.SW.getJSON(card.dataset.filesProbe, { method: "POST", body: body }).then(function (data) {
        if (mine !== seq) return;
        error.hidden = data.ok;
        error.textContent = data.message || "";
        paint(data.results || []);
      }).catch(function () { /* sin red: sin respuesta; se vuelve a probar al escribir */ });
    }
    function askSoon() { clearTimeout(timer); timer = setTimeout(ask, 250); }

    scope.on(input, "input", askSoon);
    scope.on(input, "keydown", function (e) {
      if (e.key !== "Enter") return;
      e.preventDefault();                 // Intro no envía el formulario de los ajustes: deja la ruta en la lista
      var path = input.value.trim();
      if (!path) return;
      probed = [path].concat(probed.filter(function (p) { return p !== path; })).slice(0, PROBED);
      input.value = "";
      ask();
    });
    if (source) scope.on(source, "input", askSoon);
    scope.later(function () { clearTimeout(timer); });
  });
})();
