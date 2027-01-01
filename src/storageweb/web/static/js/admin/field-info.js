// La ⓘ de cada ajuste (la macro origin de admin/settings/_macros.html): pide su ficha al servidor
// (settings.field_info, un trozo de HTML: admin/settings/_field_info.html) y la enseña en un diálogo centrado o en un
// panel fijo a la derecha. El botón de su cabecera (data-fi-mode) pasa de una forma a la otra y la elegida se
// recuerda (localStorage). En el panel, pulsar ⓘ en otro campo lo cambia a ese; el campo que se mira queda marcado.
// Los valores que admite (un desplegable, botones de opción, un número con límites) se leen del propio control del
// formulario (data-field), que es lo que la web deja elegir. Se cierra con ✕, Esc o pulsando fuera (el diálogo), y al
// salir de la página
(function () {
  "use strict";
  var SW = window.SW, t = SW.t;
  var KEY = "sw.field-info.mode";
  var holder = null, opener = null, openField = "", asked = 0, lastHtml = "";

  function mode() { return SW.store(KEY) === "panel" ? "panel" : "pop"; }
  function q(field) { return window.CSS && CSS.escape ? CSS.escape(field) : field; }

  function target(field) {
    var btn = document.querySelector('[data-field-info="' + q(field) + '"]');
    return btn ? (btn.closest("label, fieldset, .card, tr") || btn.parentNode) : null;
  }

  function close(restoreFocus) {
    asked++;                       // lo que estuviera por llegar ya no se enseña: se ha cerrado
    if (!holder) return;
    if (holder.open && holder.close) holder.close();
    holder.remove();
    holder = null;
    document.body.classList.remove("field-info-panel-open");
    document.querySelectorAll(".is-fi-target").forEach(function (el) { el.classList.remove("is-fi-target"); });
    if (restoreFocus && opener && opener.isConnected) opener.focus();
    openField = "";
  }

  // Lo que admite el campo, según su control en la página: filas {value, text, help, now, def} o {min, max}; null si
  // no dice nada. ``def`` = el valor de serie (data-default de la ficha, como lo pone el formulario)
  function textOf(label) {
    if (!label) return { text: "", help: "" };
    var copy = label.cloneNode(true);
    var help = Array.prototype.map.call(copy.querySelectorAll("small"), function (el) { return el.textContent; }).join(" ");
    copy.querySelectorAll("small, .pill, .needs-note, .mod-actions, .sr-only, input").forEach(function (el) { el.remove(); });
    return { text: copy.textContent.replace(/\s+/g, " ").trim(), help: help.replace(/\s+/g, " ").trim() };
  }

  function choices(field, byDefault) {
    var controls = Array.prototype.filter.call(document.querySelectorAll('[data-field="' + q(field) + '"]'), function (el) {
      return !el.closest("template");
    });
    var defaults = String(byDefault || "").split(",").map(function (v) { return v.trim(); });
    var select = controls.filter(function (el) { return el.tagName === "SELECT"; })[0];
    if (select) {
      return Array.prototype.map.call(select.options, function (o) {
        return { value: o.value === "" ? '""' : o.value, text: o.textContent.trim(), help: "", now: o.selected,
                 def: o.value === byDefault };
      });
    }
    var radios = controls.filter(function (el) { return el.type === "radio"; });
    if (radios.length) {
      return radios.map(function (r) {
        var t2 = textOf(r.closest("label"));
        return { value: r.value, text: t2.text, help: t2.help, now: r.checked, def: r.value === byDefault };
      });
    }
    var boxes = controls.filter(function (el) { return el.type === "checkbox"; });
    if (boxes.length > 1) {                  // una lista de casillas: cada valor, y si está ahora en la lista
      return boxes.map(function (b) {
        var t2 = textOf(b.closest("label"));
        var inverted = b.getAttribute("data-item-in") === "unchecked";
        return { value: b.value, text: t2.text, help: t2.help, now: inverted ? !b.checked : b.checked,
                 def: defaults.indexOf(b.value) >= 0, inverted: inverted };
      });
    }
    if (boxes.length === 1) {                // un sí/no
      var yes = /^(true|1|on|yes)$/i.test(String(byDefault));
      return [{ value: "true", text: t("Yes"), help: "", now: boxes[0].checked, def: yes },
              { value: "false", text: t("No"), help: "", now: !boxes[0].checked, def: !yes }];
    }
    var number = controls.filter(function (el) { return el.type === "number"; })[0];
    if (number && (number.min !== "" || number.max !== "")) return { min: number.min, max: number.max };
    return null;
  }

  function fillValues(box) {
    var dd = box.querySelector("dd[data-fi-values]"), dt = box.querySelector("dt[data-fi-values]");
    if (!dd) return;
    var card = box.querySelector(".fi");
    var found = choices(openField, card ? card.getAttribute("data-default") : null);
    if (!found) return;
    var table = dd.querySelector("table"), body = dd.querySelector("tbody");
    if (Array.isArray(found)) {
      if (found.length < 2) return;
      found.forEach(function (c) {
        var tr = SW.el("tr", c.now ? "is-now" : "");
        var code = SW.el("code"); code.textContent = c.value;
        var td1 = SW.el("td"); td1.appendChild(code);
        var td2 = SW.el("td"); td2.textContent = c.text;
        if (c.help) { var small = SW.el("small"); small.textContent = c.help; td2.appendChild(small); }
        var td3 = SW.el("td", "field-info-values-icon");
        if (c.now) { var dot = SW.el("span", "field-info-now"); dot.textContent = "●"; dot.title = t("now"); td3.appendChild(dot); }
        if (c.def) { var d = SW.icon("reset", "icon-sm field-info-default"); d.setAttribute("aria-label", t("by default")); td3.appendChild(d); }
        tr.appendChild(td1); tr.appendChild(td2); tr.appendChild(td3);
        body.appendChild(tr);
      });
      var invert = dd.querySelector("[data-fi-invert]");
      if (invert) invert.hidden = !found.some(function (c) { return c.inverted; });
    } else {
      table.hidden = true;
      dd.querySelectorAll(".field-info-legend").forEach(function (el) { el.hidden = true; });
      var p = SW.el("span");
      p.textContent = found.min !== "" && found.max !== "" ? t("Between %(min)s and %(max)s", { min: found.min, max: found.max })
        : found.min !== "" ? t("From %(min)s", { min: found.min }) : t("Up to %(max)s", { max: found.max });
      dd.insertBefore(p, table);
    }
    dd.hidden = false;
    if (dt) dt.hidden = false;
  }

  function show(html) {
    lastHtml = html;
    if (holder) { if (holder.open && holder.close) holder.close(); holder.remove(); }
    document.querySelectorAll(".is-fi-target").forEach(function (el) { el.classList.remove("is-fi-target"); });
    var panel = mode() === "panel";
    holder = SW.el(panel ? "aside" : "dialog", panel ? "field-info-panel" : "sw-modal is-wide field-info-dialog");
    holder.setAttribute("aria-labelledby", "field-info-title");
    holder.innerHTML = html;                 // HTML de la propia app (plantilla con autoescape)
    document.body.appendChild(holder);
    document.body.classList.toggle("field-info-panel-open", panel);
    var swap = holder.querySelector("[data-fi-mode]");
    if (swap) {
      var text = swap.getAttribute(panel ? "data-label-pop" : "data-label-panel");
      swap.title = text;
      swap.setAttribute("aria-label", text);
    }
    if (panel) { var field = target(openField); if (field) field.classList.add("is-fi-target"); }
    fillValues(holder);
    SW.wire(holder);
    if (!panel && holder.showModal) {
      holder.showModal();
      // Esc del navegador: que pase por aquí (quitar el diálogo y devolver el foco)
      holder.addEventListener("cancel", function (e) { e.preventDefault(); close(true); });
    }
    var first = holder.querySelector(".fi");
    if (first) { first.setAttribute("tabindex", "-1"); first.focus({ preventScroll: true }); }
  }

  function open(btn) {
    var field = btn.getAttribute("data-field-info");
    opener = btn;
    openField = field;
    var mine = ++asked;
    SW.fetch(btn.getAttribute("data-field-info-url"), { headers: { "Accept": "text/html" } })
      .then(window.SW.text)
      .then(function (html) { if (mine === asked) show(html); })
      .catch(function () { if (mine === asked) SW.error(t("Network error.")); });
  }

  SW.pageOn(document, "click", function (e) {
    var btn = e.target.closest && e.target.closest("[data-field-info]");
    if (btn) { e.preventDefault(); open(btn); return; }
    if (!holder) return;
    if (e.target === holder && mode() === "pop") { close(true); return; }   // el fondo del diálogo
    if (!holder.contains(e.target)) return;
    var tab = e.target.closest("[data-fi-tab]");
    if (tab) {
      var key = tab.getAttribute("data-fi-tab");
      holder.querySelectorAll("[data-fi-tab]").forEach(function (b) {
        var on = b === tab;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-selected", on ? "true" : "false");
      });
      holder.querySelectorAll("[data-fi-panel]").forEach(function (p) { p.hidden = p.getAttribute("data-fi-panel") !== key; });
      return;
    }
    if (e.target.closest("[data-close]")) { close(true); return; }
    if (e.target.closest("[data-fi-mode]")) {
      SW.store(KEY, mode() === "panel" ? "pop" : "panel");
      show(lastHtml);
    }
  });
  SW.pageOn(document, "keydown", function (e) {
    if (e.key === "Escape" && holder && mode() === "panel") { e.preventDefault(); close(true); }
  });
  SW.onLeave(function () { close(false); });
})();
