// Almacenamiento externo → la pestaña Conexión, cómo se ve (de prueba, para comparar diseños): el selector
// (.loc-conn-views, botones: no es un campo del formulario) cambia data-view de .loc-conn y se recuerda en el
// navegador. Los mismos campos en las dos; cada parte del formulario es un [data-conn-part]:
// - e (de serie, también sin JavaScript): el formulario y el esquema de la conexión al lado (location-page.js);
// - d, asistente: una fila de pasos (una por parte, también «Cómo se usa», y «Probar»), cada uno con lo que tiene puesto
//   y ✓ si está completo; uno abierto cada vez, con su explicación y los botones al anterior y al siguiente por su
//   nombre; el último paso, el esquema con la prueba.
// Una parte con un campo que falta se abre sola al probar (el evento invalid).
(function () {
  "use strict";
  var KEY = "sw.loc-conn-view";
  var VIEWS = ["e", "d"];
  var t = function (text) { return window.SW.t(text); };

  window.SW.component(".loc-conn", function (box, scope) {
    var form = document.getElementById("loc-form");
    var panel = box.closest(".tab-panel");
    var switcher = panel && panel.querySelector(".loc-conn-views");
    var parts = Array.prototype.slice.call(box.querySelectorAll("[data-conn-part]"));
    var diag = box.querySelector(".loc-diag");
    if (!form || !switcher || !parts.length) return;
    switcher.hidden = false;
    var stepParts = parts;               // d: un paso por parte (también «Cómo se usa») y, el último, «Probar»
    var current = 0;                     // d: el paso abierto (stepParts.length = «Probar»)

    // Lo que tiene puesto una parte, en una línea, con lo que dice cada campo en la plantilla: data-sum-on / -off (un
    // interruptor, marcado o no), data-sum-label (un secreto: «contraseña guardada» o «escrita», nunca su texto),
    // data-sum-glue (pegado al anterior: «nas:445»), data-sum-empty (vacío: «sin descripción»), data-sum-skip
    var summary = function (part) {
      var out = [];
      part.querySelectorAll("input, textarea, select").forEach(function (el) {
        // Lo que no se usa (lo escrito aquí con una credencial guardada elegida, o al revés: su fieldset desactivado)
        if (!el.name || el.type === "hidden" || el.type === "radio" || el.hasAttribute("data-sum-skip") ||
            el.matches(":disabled")) return;
        if (el.type === "checkbox") {
          var said = el.getAttribute(el.checked ? "data-sum-on" : "data-sum-off");
          if (said) out.push(said);
          return;
        }
        if (el.type === "password" || el.tagName === "TEXTAREA") {
          var label = el.getAttribute("data-sum-label") || "";
          if (el.value) out.push((label + " " + t("written")).trim());
          else if (el.hasAttribute("data-saved")) out.push((label + " " + t("stored")).trim());
          return;
        }
        // Una lista (la credencial guardada): lo que dice la opción elegida, no su valor (un uid)
        var value = el.tagName === "SELECT" ? (el.selectedIndex >= 0 ? el.options[el.selectedIndex].text : "")
          : String(el.value || "");
        value = value.trim();
        if (!value) {
          if (el.getAttribute("data-sum-empty")) out.push(el.getAttribute("data-sum-empty"));
          return;
        }
        var glue = el.getAttribute("data-sum-glue");
        if (glue && out.length) out[out.length - 1] += glue + value; else out.push(value);
      });
      if (out.length) return out.join(" · ");
      return part.querySelector('input:not([type="checkbox"]):not([type="hidden"]), textarea, select') ? t("not written yet") : "—";
    };
    var complete = function (part) {
      return Array.prototype.every.call(part.querySelectorAll("[required]"), function (el) {
        return el.matches(":disabled") || !!String(el.value || "").trim();
      });
    };

    // Cada título: su nombre en un span (con lo que tiene puesto debajo) y «editando» (b). En b y d, el nombre de la
    // parte es el de las propuestas (data-conn-title: «Dónde está», «Con qué entra»), si lo tiene
    var labels = [];
    var titles = parts.map(function (part) {
      var head = part.querySelector(".card-title");
      var ttl = document.createElement("span");
      ttl.className = "loc-conn-ttl";
      var label = document.createElement("span");
      label.className = "loc-conn-label";
      Array.prototype.slice.call(head.childNodes).forEach(function (n) {
        if (!(n.classList && n.classList.contains("loc-conn-ico"))) label.appendChild(n);
      });
      ttl.appendChild(label);
      labels.push({ el: label, plain: label.textContent.trim(), alt: part.getAttribute("data-conn-title") });
      var name = part.getAttribute("data-conn-title") || label.textContent.trim();
      var sum = document.createElement("small");
      sum.className = "loc-conn-sum";
      ttl.appendChild(sum);
      head.appendChild(ttl);
      return name;
    });
    var titleOf = function (part) { return titles[parts.indexOf(part)]; };

    // d: la fila de pasos, y en cada parte los botones al anterior y al siguiente, por su nombre
    var bar = document.createElement("nav");
    bar.className = "loc-conn-steps";
    var steps = stepParts.concat([null]).map(function (part, i) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "loc-conn-step";
      b.innerHTML = '<span class="loc-conn-num"></span><span><strong></strong><small></small></span>';
      b.querySelector("strong").textContent = part ? titleOf(part) : t("Test it");
      b.querySelector(".loc-conn-num").textContent = String(i + 1);
      bar.appendChild(b);
      return b;
    });
    box.insertBefore(bar, box.firstChild);
    var navFor = function (index) {
      var nav = document.createElement("div");
      nav.className = "loc-conn-stepnav span2";
      var prev = index > 0 ? (stepParts[index - 1] ? titleOf(stepParts[index - 1]) : "") : "";
      var next = index < stepParts.length - 1 ? titleOf(stepParts[index + 1]) : (index === stepParts.length - 1 ? t("Test it") : "");
      nav.innerHTML = '<span></span><span></span>';
      if (prev) {
        var p = document.createElement("button");
        p.type = "button"; p.className = "btn btn-small"; p.setAttribute("data-go", String(index - 1));
        p.textContent = "← " + prev;
        nav.firstChild.appendChild(p);
      }
      if (next) {
        var n = document.createElement("button");
        n.type = "button"; n.className = "btn btn-small btn-primary"; n.setAttribute("data-go", String(index + 1));
        n.textContent = next + " →";
        nav.lastChild.appendChild(n);
      }
      return nav;
    };
    stepParts.forEach(function (part, i) { part.appendChild(navFor(i)); });
    if (diag) diag.appendChild(navFor(stepParts.length));

    var render = function () {
      var view = box.getAttribute("data-view");
      labels.forEach(function (l) { l.el.textContent = view !== "e" && l.alt ? l.alt : l.plain; });
      parts.forEach(function (part) {
        var text = summary(part);
        part.querySelector(".loc-conn-sum").textContent = text;
        var i = stepParts.indexOf(part);
        if (i >= 0) {
          steps[i].querySelector("small").textContent = text;
          steps[i].classList.toggle("is-done", complete(part));
        }
        part.classList.toggle("is-current", view === "d" && i === current);
      });
      steps.forEach(function (step, i) { step.classList.toggle("is-current", i === current); });
      steps[stepParts.length].querySelector("small").textContent = t("with what is written");
      box.classList.toggle("is-test-step", view === "d" && current === stepParts.length);
      switcher.querySelectorAll("[data-conn-view]").forEach(function (b) {
        var on = b.getAttribute("data-conn-view") === view;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    };
    var setView = function (view) {
      if (VIEWS.indexOf(view) < 0) view = "e";
      box.setAttribute("data-view", view);
      render();
    };
    var openPart = function (part) {
      var view = box.getAttribute("data-view");
      if (view === "d" && stepParts.indexOf(part) >= 0) current = stepParts.indexOf(part);
      render();
    };

    scope.on(switcher, "click", function (e) {
      var b = e.target.closest && e.target.closest("[data-conn-view]");
      if (!b) return;
      window.SW.store(KEY, b.getAttribute("data-conn-view"));
      setView(b.getAttribute("data-conn-view"));
    });
    scope.on(box, "click", function (e) {
      var step = e.target.closest && e.target.closest(".loc-conn-step");
      if (step) { current = steps.indexOf(step); render(); return; }
      var go = e.target.closest && e.target.closest("[data-go]");
      if (go) { current = Math.max(0, Math.min(stepParts.length, Number(go.getAttribute("data-go")))); render(); }
    });
    scope.on(form, "input", render);
    scope.on(form, "change", render);
    scope.on(form, "reset", function () { setTimeout(render, 0); });
    form.addEventListener("invalid", function (e) {
      var part = e.target.closest && e.target.closest("[data-conn-part]");
      if (part) openPart(part);
    }, true);
    setView(window.SW.store(KEY) || "e");
  });
})();
