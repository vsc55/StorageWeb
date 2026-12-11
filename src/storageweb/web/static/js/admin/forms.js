// Formularios de la administración (todas sus páginas): filas editables, barra de guardar con borradores,
// Restablecer y pestañas. Las listas de etiquetas (data-list) van aparte, en admin/tag-list.js.
(function () {
  "use strict";
  var t = window.SW.t;

  // Tablas editables (carpetas compartidas, mapeo de roles): añadir y quitar filas. Para que «Descartar» las deje
  // como llegaron, una fila de las que había no se borra: se oculta con sus campos desactivados (no se envían, como
  // si no estuviera) y Descartar la devuelve (restoreRows); las añadidas desde que se cargó la página sí se quitan.
  function removeRow(row) {
    if (row.hasAttribute("data-sw-added")) { row.remove(); return; }
    row.hidden = true;
    row.setAttribute("data-sw-removed", "");
    row.querySelectorAll("input, select, textarea, button").forEach(function (el) {
      if (!el.disabled) { el.disabled = true; el.setAttribute("data-sw-off", ""); }   // no los bloqueados de antes
    });
  }
  function restoreRows(form) {
    form.querySelectorAll("[data-sw-added]").forEach(function (row) { row.remove(); });
    form.querySelectorAll("[data-sw-removed]").forEach(function (row) {
      row.hidden = false;
      row.removeAttribute("data-sw-removed");
      row.querySelectorAll("[data-sw-off]").forEach(function (el) { el.disabled = false; el.removeAttribute("data-sw-off"); });
    });
  }
  function newRow(tpl) {
    var row = tpl.content.firstElementChild.cloneNode(true);
    row.setAttribute("data-sw-added", "");
    return row;
  }
  // Lo que falta o no vale en un formulario, marcado de una vez (no solo el primero con un globo, como hace el
  // navegador): el campo en rojo y, debajo, por qué (obligatorio, o el mensaje del navegador); se quita al escribir
  // algo que valga. Al enviar un formulario de la administración con campos así (el evento «invalid» de cada uno) y
  // cuando una página lo pide antes de hacer algo (SW.markInvalid: «Probar» de una ubicación)
  function markField(el, missingText) {
    var label = el.closest && el.closest("label");
    if (!label) return;
    label.classList.add("has-error", "is-missing");
    var note = label.querySelector(".field-missing");
    if (!note) {
      note = window.SW.el("span", "field-error field-missing");
      label.appendChild(note);
    }
    note.textContent = el.validity.valueMissing ? (missingText || t("Required.")) : el.validationMessage;
  }
  function unmarkField(label) {
    label.classList.remove("has-error", "is-missing");
    var note = label.querySelector(".field-missing");
    if (note) note.remove();
  }
  window.SW.markInvalid = function (form, missingText) {
    form.querySelectorAll("label.is-missing").forEach(unmarkField);
    var bad = Array.prototype.filter.call(form.elements, function (el) { return el.willValidate && !el.checkValidity(); });
    bad.forEach(function (el) { markField(el, missingText); });
    if (bad.length) bad[0].focus();
    return !bad.length;
  };
  var firstBad = null;
  window.SW.pageOn(document, "invalid", function (e) {
    var el = /** @type {HTMLInputElement} */ (e.target);
    if (!el.closest || !el.closest("label")) return;          // sin dónde decirlo: el globo del navegador
    e.preventDefault();
    markField(el);
    if (!firstBad) {                                          // cada campo da su «invalid»: el foco, al primero
      firstBad = el;
      setTimeout(function () { if (firstBad) firstBad.focus(); firstBad = null; }, 0);
    }
  }, true);
  window.SW.pageOn(document, "input", function (e) {
    var label = e.target.closest && e.target.closest("label.is-missing");
    if (label && e.target.checkValidity && e.target.checkValidity()) unmarkField(label);
  });

  // «Añadir» de una tabla de filas (el mapeo de grupos a roles de Entra ID, de PAM…): button[data-add-row="<id de la
  // tabla>"][data-row-template="<id de su plantilla>"]. Un componente (también si la tarjeta llega después sin recargar)
  function rowTemplate(btn) { return btn && document.getElementById(btn.getAttribute("data-row-template")); }
  window.SW.component("[data-add-row]", function (addBtn) {
    addBtn.addEventListener("click", function () {
      var table = document.getElementById(addBtn.getAttribute("data-add-row"));
      var tpl = rowTemplate(addBtn);
      if (!table || !tpl) return;
      var row = newRow(tpl);
      table.querySelector("tbody").appendChild(row);
      row.querySelector("input").focus();
      row.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });
  window.SW.pageOn(document, "click", function (e) {
    var btn = e.target.closest(".js-remove-row");
    if (!btn) return;
    var form = btn.closest("form");
    removeRow(btn.closest("tr, li"));
    if (form) form.dispatchEvent(new Event("change", { bubbles: true }));
  });

  // Barra de guardar única. Los formularios de configuración (form[data-watch]) la muestran al cambiar
  // algo. Lo que no se guarda queda como borrador (localStorage, por sesión) al cambiar de página: al
  // volver se recupera, y la barra de cualquier página dice qué otras tienen cambios y «Guardar» guarda
  // todas. Si una falla, se abre esa página y se reenvía para que el servidor muestre el error.
  // Enviar un formulario de ajustes: sin recargar la web entera si la página está preparada (softnav.js)
  function submitForm(form) {
    if (window.SW.nav && form.closest("[data-soft]")) window.SW.nav.submit(form);
    else form.submit();
  }

  var DRAFTS_KEY = "sw-drafts:" + window.SW.csrf;
  var DRAFT_TTL = 12 * 3600 * 1000;
  // F5 (recargar) enseña lo guardado: el borrador de esta página se descarta (los de otras páginas siguen). Solo la
  // primera vez que corre en esta carga de la web: luego se vuelve a ejecutar al navegar sin recargar (softnav.js),
  // y entonces el borrador sí se recupera
  var reloaded = false;
  if (!window.SW.formsLoaded) {
    window.SW.formsLoaded = true;
    try {
      var nav = performance.getEntriesByType("navigation")[0];
      reloaded = Boolean(nav && nav.type === "reload");
    } catch (e) { /* sin la API: como siempre */ }
  }
  // Ir al ancla de la dirección (#f-…, #audit-log) es para quien llega por un enlace: al recargar (F5, la primera vez;
  // o sin recargar la web, SW.nav.keepingScroll) la página se queda donde estaba
  var revealAfterReload = !reloaded;
  var staying = function () {
    var stay = !revealAfterReload || Boolean(window.SW.nav && window.SW.nav.keepingScroll);
    revealAfterReload = true;
    return stay;
  };
  var watched = [];         // {form, key, dirty, count, hasError}
  var globalBar = null;     // barra de las páginas sin formulario

  var readDrafts = function () {
    try {
      var all = JSON.parse(localStorage.getItem(DRAFTS_KEY) || "{}");
      var now = Date.now();
      Object.keys(all).forEach(function (k) { if (now - all[k].ts > DRAFT_TTL) delete all[k]; });
      return all;
    } catch (e) { return {}; }
  };
  var writeDrafts = function (all) {
    try {
      if (Object.keys(all).length) localStorage.setItem(DRAFTS_KEY, JSON.stringify(all));
      else localStorage.removeItem(DRAFTS_KEY);
    } catch (e) { /* sin almacenamiento: no hay borradores */ }
  };
  // Los controles que pertenecen al formulario (form.elements): también los de fuera con form="id", y nunca uno de
  // dentro que es de otro formulario o de ninguno (form="…" sin formulario: una elección de la página que no se
  // guarda, como las tarjetas del modo cuenta del correo)
  var fieldsOf = function (form) {
    return Array.prototype.filter.call(form.elements, function (el) {
      return el.tagName === "INPUT" || el.tagName === "SELECT" || el.tagName === "TEXTAREA";
    });
  };
  var formKey = function (form) {
    return new URL(form.getAttribute("action") || location.pathname, location.href).pathname;
  };
  var formState = function (form) {
    var out = [];
    fieldsOf(form).forEach(function (el) {
      if (!el.name || el.name === "_csrf" || el.type === "file" || el.disabled) return;
      var checkable = el.type === "checkbox" || el.type === "radio";
      out.push([el.name, checkable ? el.checked : el.value]);
    });
    return out;
  };
  // Lo que tiene escrito un formulario ahora, para saber si cambió (casillas y opciones por si están marcadas, no por
  // su valor): lo usan los formularios con su propia barra de guardar (data-record, la ficha de una ubicación)
  window.SW.formState = function (form) {
    return formState(form).map(function (p) { return encodeURIComponent(p[0]) + "=" + encodeURIComponent(p[1]); }).join("&");
  };

  // Una ficha (una persona, un grupo: form[data-record], oculto, con sus campos repartidos por pestañas con form=; o el
  // de la pestaña abierta en Grupos → Paneles): su barra o su botón de guardar ([data-record-save="<id>"],
  // admin/_page.html record_save_bar; en Paneles, en la cabecera) aparece solo si algo cambió y desaparece
  // si se deja como estaba (o con Descartar). Salir con cambios (otro enlace, o un botón inmediato de la ficha) avisa
  // antes de perderlos. Sin borradores: no es una página de ajustes (form[data-watch]). Un componente: también la
  // ficha que llega sin recargar (los paneles)
  window.SW.component("form[data-record]", function (form, scope) {
    var bar = document.querySelector('[data-record-save="' + form.id + '"]');
    if (!bar) return;
    var state = function () { return window.SW.formState(form); };
    var initial = state();
    var submitting = false;
    var dirty = function () { return state() !== initial; };
    var refresh = function () {
      bar.classList.toggle("is-idle", !dirty());
      var label = bar.querySelector("[data-record-save-status]");
      if (label) label.textContent = t("Unsaved changes");
    };
    scope.on(document, "input", function (e) { if (e.target.form === form) refresh(); });
    scope.on(document, "change", function (e) { if (e.target.form === form) refresh(); });
    form.addEventListener("reset", function () { setTimeout(refresh, 0); });
    form.addEventListener("submit", function () { submitting = true; });
    // Solo mientras esta ficha esté en la página (otra que llegue después trae su propio aviso)
    window.SW.guardUnload(function () { return form.isConnected && !submitting && dirty(); });
    refresh();
  });
  var formEntries = function (form) {
    var out = [];
    new FormData(form).forEach(function (value, name) { if (typeof value === "string") out.push([name, value]); });
    return out;
  };
  var withoutSecrets = function (form, pairs) {
    var secret = {};
    fieldsOf(form).forEach(function (el) { if (el.type === "password" && el.name) secret[el.name] = true; });
    return pairs.filter(function (pair) { return !secret[pair[0]]; });
  };
  var applyState = function (form, state) {
    var wanted = {};
    state.forEach(function (pair) { (wanted[pair[0]] = wanted[pair[0]] || []).push(pair[1]); });
    Object.keys(wanted).forEach(function (name) {
      var find = function () {
        return fieldsOf(form).filter(function (el) { return el.name === name && !el.disabled; });
      };
      var els = find();
      // Filas que falten (las del mapeo de roles): el «Añadir» cuya plantilla tiene un campo con ese nombre
      var adder = Array.prototype.filter.call(form.querySelectorAll("[data-add-row]"), function (b) {
        var tpl = rowTemplate(b);
        return tpl && tpl.content.querySelector('[name="' + name + '"]');
      })[0];
      while (els.length < wanted[name].length && adder) {
        adder.click();
        els = find();
      }
      els.forEach(function (el, i) {
        if (i >= wanted[name].length) return;
        if (el.type === "checkbox" || el.type === "radio") el.checked = Boolean(wanted[name][i]);
        else el.value = wanted[name][i];
        el.dispatchEvent(new Event("swrestore", { bubbles: true }));
      });
    });
  };
  // Lo del borrador que todavía vale: un campo que cambió en el servidor desde que se empezó el borrador (lo guardó
  // otra pestaña, otro administrador o una acción de la página, como registrar una aplicación) se queda con lo
  // guardado; solo se recupera lo escrito sobre el mismo valor que hay ahora. Los borradores sin «base», enteros
  var stillValid = function (draft, now) {
    if (!draft.base) return draft.state;
    var group = function (pairs) {
      var out = {};
      pairs.forEach(function (pair) { (out[pair[0]] = out[pair[0]] || []).push(pair[1]); });
      return out;
    };
    var before = group(draft.base), current = group(now);
    return draft.state.filter(function (pair) {
      return JSON.stringify(before[pair[0]]) === JSON.stringify(current[pair[0]]);
    });
  };
  var pageTitle = function () {
    var h = document.querySelector(".settings-head h1, .page-head h1");
    return h ? h.textContent.trim() : document.title;
  };
  var changesText = function (count) {
    return count === 1 ? t("1 unsaved change") : t("%(count)s unsaved changes", { count: count });
  };
  var otherKeys = function () {
    var mine = watched.map(function (w) { return w.key; });
    return Object.keys(readDrafts()).filter(function (k) { return mine.indexOf(k) < 0; });
  };
  var draftCount = function (k) { return readDrafts()[k].count || 1; };
  // Desglose por página: «aquí (1) · Carpetas personales (1)», con enlaces a las otras páginas
  var alsoNode = function (keys, here) {
    var all = readDrafts();
    var span = document.createElement("span");
    span.className = "save-also";
    var parts = [];
    if (here) parts.push(document.createTextNode(t("here") + " (" + here + ")"));
    keys.forEach(function (k) {
      var a = document.createElement("a");
      a.href = k;
      a.textContent = all[k].title;
      var item = document.createElement("span");
      item.appendChild(a);
      item.appendChild(document.createTextNode(" (" + (all[k].count || 1) + ")"));
      parts.push(item);
    });
    parts.forEach(function (node, i) {
      if (i) span.appendChild(document.createTextNode(" · "));
      span.appendChild(node);
    });
    return span;
  };
  // Submenú: punto en las páginas con cambios sin guardar
  var markSubnav = function () {
    var all = readDrafts();
    document.querySelectorAll(".zone-link").forEach(function (a) {
      var path = new URL(a.href, location.href).pathname;
      var pending = Boolean(all[path]) || watched.some(function (w) { return w.dirty && w.key === path; });
      a.classList.toggle("has-draft", pending);
      if (pending) a.title = t("Unsaved changes");
      else a.removeAttribute("title");
    });
  };

  function renderBars() {
    var others = otherKeys();
    var othersTotal = others.reduce(function (sum, k) { return sum + draftCount(k); }, 0);
    markSubnav();
    watched.forEach(function (w) {
      var bar = w.form.querySelector("[data-save-bar]");
      var status = w.form.querySelector("[data-save-status]");
      if (!bar || !status) return;
      var total = (w.dirty ? w.count : 0) + othersTotal;
      status.textContent = total ? changesText(total) + (others.length ? ":" : "") : w.idleText;
      var old = bar.querySelector(".save-also");
      if (old) old.remove();
      if (others.length) status.after(alsoNode(others, w.dirty ? w.count : 0));
      bar.classList.toggle("is-idle", !w.dirty && !w.hasError && !others.length);
      var save = bar.querySelector('button[type="submit"]');
      if (save) save.textContent = others.length ? t("Save all") : t("Save");
    });
    if (watched.length) return;
    // Páginas sin formulario: la misma barra, solo con lo pendiente de otras páginas
    var host = document.querySelector(".zone-layout > .page, .zone-full > .page");
    if (!host) return;
    if (!globalBar) {
      globalBar = document.createElement("div");
      globalBar.className = "save-bar";
      host.appendChild(globalBar);
    }
    globalBar.hidden = others.length === 0;
    globalBar.textContent = "";
    if (!others.length) return;
    var label = document.createElement("span");
    label.textContent = changesText(othersTotal) + ":";
    globalBar.appendChild(label);
    globalBar.appendChild(alsoNode(others, 0));
    var spacer = document.createElement("span");
    spacer.className = "toolbar-spacer";
    globalBar.appendChild(spacer);
    var discard = document.createElement("button");
    discard.type = "button";
    discard.className = "btn btn-ghost";
    discard.appendChild(window.SW.icon("reset", "icon-sm"));
    discard.appendChild(document.createTextNode(t("Discard")));
    discard.addEventListener("click", function () {
      window.SW.confirm(t("Discard the unsaved changes of the other pages?"), { ok: t("Discard"), danger: true })
        .then(function (ok) {
          if (!ok) return;
          writeDrafts({});
          renderBars();
        });
    });
    var save = document.createElement("button");
    save.type = "button";
    save.className = "btn btn-primary";
    save.appendChild(window.SW.icon("save", "icon-sm"));
    save.appendChild(document.createTextNode(t("Save all")));
    save.addEventListener("click", function () {
      globalBar.classList.add("is-busy");
      saveDrafts(others, function () { if (window.SW.nav) window.SW.nav.reload(); else location.reload(); });
    });
    globalBar.appendChild(discard);
    globalBar.appendChild(save);
  }

  // Guarda en el servidor los borradores indicados, uno tras otro; al acabar llama a done()
  function saveDrafts(keys, done) {
    var all = readDrafts();
    var next = function (i) {
      if (i >= keys.length) { done(); return; }
      var k = keys[i];
      var body = new URLSearchParams();
      all[k].entries.forEach(function (pair) { body.append(pair[0], pair[1]); });
      fetch(k, { method: "POST", body: body, credentials: "same-origin", redirect: "manual",
                 headers: { "Content-Type": "application/x-www-form-urlencoded" } })
        .then(function (res) {
          if (res.type === "opaqueredirect" || (res.status >= 300 && res.status < 400)) {
            var current = readDrafts();
            delete current[k];
            writeDrafts(current);
            next(i + 1);
          } else {
            try { sessionStorage.setItem("sw-resubmit", k); } catch (e) { /* nada */ }
            location.href = k;
          }
        })
        .catch(function () { window.SW.error(t("Network error.")).then(function () { location.reload(); }); });
    };
    next(0);
  }

  // Campos cambiados y sin guardar: se resaltan en el formulario, y las pestañas y los apartados
  // plegados que los contienen llevan un punto (así se encuentran aunque estén ocultos)
  var controlsOf = function (form) {
    return fieldsOf(form).filter(function (el) {
      return el.name && el.name !== "_csrf" && el.type !== "file" && el.type !== "hidden" && !el.disabled;
    });
  };
  var valueOf = function (el) {
    return el.type === "checkbox" || el.type === "radio" ? String(el.checked) : el.value;
  };
  // Lo que se resalta de un control cambiado: su etiqueta (o su fila); en unos botones de opciones (.segmented), el
  // grupo entero, una vez (en cada botón, la marca «sin guardar» taparía su texto)
  var fieldOf = function (el) {
    return (el.type === "radio" && el.closest(".segmented")) || el.closest("label, .entry, td") || el;
  };
  function markSections(root) {
    (root || document).querySelectorAll(".js-tabs").forEach(function (box) {
      var panels = Array.prototype.filter.call(box.children, function (el) { return el.classList.contains("tab-panel"); });
      var buttons = box.querySelectorAll(".tabs .tab");
      panels.forEach(function (panel, i) {
        if (buttons[i]) buttons[i].classList.toggle("has-dirty", Boolean(panel.querySelector(".is-dirty")));
      });
    });
    (root || document).querySelectorAll("details > summary").forEach(function (summary) {
      summary.classList.toggle("has-dirty", Boolean(summary.parentNode.querySelector(".is-dirty")));
    });
  }
  // Devuelve cuántos campos están cambiados respecto a ``initial`` (Map control → valor al cargar)
  var markDirty = function (form, initial) {
    var fields = new Set();
    controlsOf(form).forEach(function (el) {
      var changed = initial.has(el) ? valueOf(el) !== initial.get(el) : valueOf(el) !== "" && el.type !== "checkbox";
      // En un grupo de opciones solo cuenta (y se resalta) la nueva elegida: la que se desmarca no es otro cambio
      if (changed && el.type === "radio" && !el.checked) changed = false;
      if (changed) fields.add(fieldOf(el));
    });
    // Lo que se marcó antes y ya no está cambiado: lo de dentro y lo de fuera que es suyo (form="id": Auditoría, cuyo
    // formulario va detrás de las pestañas; buscar solo dentro dejaba marcados los de fuera)
    var before = new Set(Array.prototype.slice.call(form.querySelectorAll(".is-dirty")).concat(form.swMarked || []));
    before.forEach(function (el) {
      if (!fields.has(el)) { el.classList.remove("is-dirty"); el.removeAttribute("data-dirty-label"); }
    });
    fields.forEach(function (el) {
      el.classList.add("is-dirty");
      el.setAttribute("data-dirty-label", t("unsaved"));
    });
    form.swMarked = Array.from(fields);
    // Las pestañas y los <details> con algo cambiado: los de la página si el formulario tiene campos fuera
    markSections(form.id && document.querySelector('[form="' + form.id + '"]') ? document : form);
    return fields.size;
  };

  // Controles que se pintan solos a partir de su campo (las listas de etiquetas de admin/tag-list.js): tras
  // recuperar un borrador o Descartar, el campo cambió por debajo y hay que repintarlos
  function renderLists(root) {
    (root || document).querySelectorAll("[data-list], [data-group-allowed]").forEach(function (el) {
      if (el.swRenderTags) el.swRenderTags();     // listas de etiquetas (tag-list.js) y grupos de Entra (group-picker.js)
    });
  }

  // Cada formulario vigilado es un componente: el que llegue después sin recargar también tiene su barra y su
  // borrador; al irse, deja de contar
  window.SW.component("form[data-watch]", function (form, scope) {
    var status = form.querySelector("[data-save-status]");
    var w = { form: form, key: formKey(form), dirty: false, count: 0, idleText: status ? status.textContent : "",
              hasError: Boolean(form.querySelector(".has-error")) ||
                Array.prototype.some.call(document.querySelectorAll(".flash-error"), function (el) {
                  return !el.closest(".flashes");  // el aviso del secreto de Entra ID no es un error del formulario
                }) };
    watched.push(w);
    scope.later(function () {
      var at = watched.indexOf(w);
      if (at >= 0) watched.splice(at, 1);
      renderBars();
    });
    // F5: lo que el navegador vuelve a poner en los campos lo quita ya common.js (SW.fromServer), en toda la página
    var snapshot = function () { return formState(form).map(function (p) { return p[0] + "=" + p[1]; }); };
    var initial = snapshot();
    var baseState = formState(form);  // lo guardado al cargar: el borrador recuerda de qué partía cada campo
    var initialValues = new Map();  // valor de cada control al cargar (antes de recuperar un borrador)
    controlsOf(form).forEach(function (el) { initialValues.set(el, valueOf(el)); });
    var submitting = false;
    var refresh = function () {
      var now = snapshot();
      var removed = now.length !== initial.length;  // filas quitadas (mapeo de roles): no tienen campo que marcar
      var count = markDirty(form, initialValues);
      if (!count && removed) count = 1;
      if (!count) {
        for (var i = 0; i < now.length; i++) { if (now[i] !== initial[i]) { count = 1; break; } }
      }
      w.dirty = count > 0;
      w.count = count;
      if (!submitting) {
        var all = readDrafts();
        if (w.dirty) {
          // Las contraseñas y secretos no se guardan en el navegador: al volver hay que escribirlos otra vez
          all[w.key] = { title: pageTitle(), state: withoutSecrets(form, formState(form)),
                         base: withoutSecrets(form, baseState),
                         entries: withoutSecrets(form, formEntries(form)), count: count, ts: Date.now() };
        }
        else delete all[w.key];
        writeDrafts(all);
      }
      renderBars();
    };
    form.addEventListener("input", refresh);
    form.addEventListener("change", refresh);
    // Los campos de fuera que son suyos (form="id": Auditoría, cuyo formulario va detrás de las pestañas): sus eventos
    // no pasan por el formulario
    var outside = function (e) { if (e.target.form === form && !form.contains(e.target)) refresh(); };
    scope.on(document, "input", outside);
    scope.on(document, "change", outside);
    // Una página cambió parte del formulario por otra traída del servidor (sin cambios pendientes; p. ej. otro diseño
    // en Mantenimiento → Programación): lo que hay ahora es lo de partida
    form.addEventListener("sw:rebase", function () {
      initial = snapshot();
      baseState = formState(form);
      initialValues = new Map();
      controlsOf(form).forEach(function (el) { initialValues.set(el, valueOf(el)); });
      refresh();
    });
    var resetConfirmed = false;
    form.addEventListener("reset", function (e) {
      // «Descartar» descarta todo lo pendiente: esta página y las demás (si hay otras, se confirma una vez)
      var others = otherKeys();
      if (others.length && !resetConfirmed) {
        e.preventDefault();
        var total = (w.dirty ? w.count : 0) + others.reduce(function (sum, k) { return sum + draftCount(k); }, 0);
        window.SW.confirm(t("Discard the %(count)s unsaved changes of every page?", { count: total }),
                          { ok: t("Discard"), danger: true }).then(function (ok) {
          if (!ok) return;
          var all = readDrafts();
          others.forEach(function (k) { delete all[k]; });
          writeDrafts(all);
          resetConfirmed = true;
          form.reset();  // vuelve a lanzar este evento, ya confirmado
          resetConfirmed = false;
        });
        return;
      }
      setTimeout(function () {  // el formulario vuelve a sus valores al terminar el evento
        restoreRows(form);   // las filas quitadas vuelven y las añadidas se van
        // Los Restablecer pendientes también se deshacen: vuelven su botón y la raya de «cambiado» (CSS)
        form.querySelectorAll("[data-sw-reset-pending]").forEach(function (b) {
          b.hidden = false;
          b.removeAttribute("data-sw-reset-pending");
        });
        renderLists(form);
        refresh();
      }, 0);
    });
    form.addEventListener("submit", function (e) {
      var others = otherKeys();
      if (others.length && !submitting) {
        // Primero las otras páginas; luego esta, de forma normal (el servidor muestra el resultado)
        e.preventDefault();
        submitting = true;
        var bar = form.querySelector("[data-save-bar]");
        if (bar) bar.classList.add("is-busy");
        saveDrafts(others, function () { submitForm(form); });
      }
      submitting = true;
      var all = readDrafts();
      delete all[w.key];
      writeDrafts(all);
    });
    var draft = readDrafts()[w.key];
    if (draft && reloaded && !w.hasError) {         // F5: lo guardado, sin el borrador
      var kept = readDrafts();
      delete kept[w.key];
      writeDrafts(kept);
      draft = null;
    }
    if (draft && !w.hasError) { applyState(form, stillValid(draft, baseState)); renderLists(form); }
    refresh();
    try {
      if (sessionStorage.getItem("sw-resubmit") === w.key) {
        sessionStorage.removeItem("sw-resubmit");
        if (draft) { submitting = true; submitForm(form); }
      }
    } catch (e) { /* nada */ }
  });
  renderBars();

  // Un <label> sin «for» se asocia con su primer control, y ⓘ y ↺ (la macro origin, en la línea del título) van antes
  // que el campo: el label sería de ese botón (pulsar el nombre lo dispararía y el campo se quedaría sin nombre).
  // Se le dice cuál es su campo y el campo toma de nombre el título, sin los botones
  var labelSeq = 0;
  window.SW.component("label .mod-actions", function (actions) {
    var label = actions.closest("label");
    if (!label || label.htmlFor) return;
    // Un sí/no (fila con interruptor, css/admin/06-ajustes.css): las plantillas lo escriben con el texto suelto o en un
    // <span> con la ayuda dentro; se deja siempre igual —el texto y la ayuda en un bloque y ⓘ ↺ en su hueco, antes del
    // interruptor— para que no queden a media fila ni bajen de línea
    if (label.matches("label.check") && label.querySelector(":scope > input[type=checkbox]:is([data-field], [data-mirror])")) {
      var text = label.querySelector(":scope > span:not(.mod-actions):not(.mod-bar):not(.sr-only):not(.field-anchor)");
      if (!text) {
        text = window.SW.el("span");
        Array.prototype.slice.call(label.childNodes).forEach(function (node) {
          if (node.nodeType === 1 && node.matches("input, .mod-actions, .mod-bar, .sr-only, .field-anchor")) return;
          text.appendChild(node);
        });
        label.appendChild(text);
      }
      text.classList.add("check-text");
      label.appendChild(actions);
    }
    var control = Array.prototype.filter.call(label.querySelectorAll("input, select, textarea"), function (el) {
      return !el.closest(".mod-actions") && el.type !== "hidden";
    })[0];
    if (!control) return;
    if (!control.id) control.id = "sw-field-" + (++labelSeq);
    label.htmlFor = control.id;
    var row = actions.closest(".label-row") || actions.parentNode;
    if (!control.hasAttribute("aria-label") && !control.hasAttribute("aria-labelledby")) {
      var copy = row.cloneNode(true);
      copy.querySelectorAll(".mod-actions, .sr-only, small").forEach(function (el) { el.remove(); });
      var name = copy.textContent.replace(/\s+/g, " ").trim();
      if (name) control.setAttribute("aria-label", name);
    }
  });

  // Un sí/no que depende de otro (data-needs="<name de la casilla de la que depende>"): con la otra apagada, su fila se
  // atenúa, dice por qué y no se puede cambiar. No se desactiva (disabled): una casilla desactivada no se envía y al
  // guardar se apagaría sin querer
  // Subir un fichero soltándolo o eligiéndolo ([data-dropzone]: un <label> con su <input type=file form="…">; el logo y
  // las fotos de Apariencia, la lista de contraseñas comunes): se envía su formulario en cuanto hay fichero, así que
  // el botón de enviar de ese formulario ([data-dropzone-submit], el de sin JavaScript) se esconde
  window.SW.component("[data-dropzone]", function (zone, scope) {
    var input = zone.querySelector("input[type=file]");
    if (!input || input.disabled) return;
    var formId = input.getAttribute("form");
    if (formId) {
      document.querySelectorAll("[data-dropzone-submit]").forEach(function (b) {
        if (b.getAttribute("form") === formId) b.hidden = true;
      });
    }
    function send() {
      if (input.files && input.files.length && input.form) input.form.requestSubmit();
    }
    scope.on(input, "change", send);
    scope.on(zone, "dragover", function (e) { e.preventDefault(); zone.classList.add("is-over"); });
    scope.on(zone, "dragleave", function () { zone.classList.remove("is-over"); });
    scope.on(zone, "drop", function (e) {
      e.preventDefault();
      zone.classList.remove("is-over");
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      input.files = e.dataTransfer.files;
      send();
    });
  });

  window.SW.component("input[type=checkbox][data-needs]", function (box, scope) {
    var form = box.form || box.closest("form");
    var main = form && form.querySelector('input[type=checkbox][name="' + box.getAttribute("data-needs") + '"]');
    var row = box.closest("label");
    if (!main || !row) return;
    var note = null;
    var mainName = function () {
      var label = main.closest("label");
      var copy = label ? label.cloneNode(true) : null;
      if (!copy) return "";
      copy.querySelectorAll(".mod-actions, .sr-only, small, .muted, .needs-note").forEach(function (el) { el.remove(); });
      return copy.textContent.replace(/\s+/g, " ").trim();
    };
    function update() {
      var off = !main.checked;
      row.classList.toggle("is-needs-off", off);
      box.setAttribute("aria-disabled", off ? "true" : "false");
      if (off && !note) {
        note = window.SW.el("span", "needs-note");
        note.textContent = t("Needs «%(name)s».", { name: mainName() });
        (row.querySelector(":scope > span") || row).appendChild(note);
      } else if (!off && note) { note.remove(); note = null; }
    }
    // Sin cambiar mientras la otra está apagada (ratón y teclado)
    scope.on(box, "click", function (e) { if (row.classList.contains("is-needs-off")) e.preventDefault(); });
    scope.on(main, "change", update);
    scope.on(form, "reset", function () { setTimeout(update, 0); });
    scope.on(form, "change", update);      // también ↺ y los borradores, que avisan desde el formulario
    update();
  });

  // Restablecer un campo: pone su valor predeterminado en el formulario (se aplica al guardar). Si no
  // encuentra los controles (logo) o es un secreto, el botón envía el formulario de restablecer del servidor.
  window.SW.pageOn(document, "click", function (e) {
    var btn = e.target.closest(".js-reset-field");
    if (!btn) return;
    var path = btn.value;
    var controls = Array.prototype.slice.call(document.querySelectorAll("[data-field]")).filter(function (el) {
      return el.getAttribute("data-field") === path && !el.closest("template");
    });
    if (!controls.length || controls.some(function (el) { return el.type === "password"; })) {
      // Lo restablece el servidor (form#reset-field-form, data-quiet), sin recargar: se renueva solo su campo. Un
      // secreto no vuelve a la página, así que antes se pregunta: no se puede deshacer
      var server = document.getElementById("reset-field-form");
      if (!server || !server.requestSubmit) return;
      e.preventDefault();
      server.dataset.quietSwap = ":is(label, .field):has(#f-" + path.replace(/\./g, "-") + ")";
      var secret = controls.some(function (el) { return el.type === "password"; });
      var ask = secret ? window.SW.confirm(t("Delete «%(name)s»? The saved secret is deleted now and it cannot be undone.",
        { name: labelOf(btn, path) }), { ok: t("Delete"), danger: true }) : Promise.resolve(true);
      ask.then(function (ok) { if (ok) server.requestSubmit(btn); });
      return;
    }
    e.preventDefault();
    var value = JSON.parse(btn.getAttribute("data-default"));
    var form = controls[0].form || controls[0].closest("form");
    // Un control puede pedir confirmación antes (una lista de etiquetas, admin/tag-list.js: qué se añade y qué se
    // quita); su swConfirmReset devuelve una promesa
    if (controls.length === 1 && typeof controls[0].swConfirmReset === "function") {
      controls[0].swConfirmReset(value).then(function (ok) { if (ok) resetTo(btn, controls, form, value); });
      return;
    }
    resetTo(btn, controls, form, value);
  });

  function resetTo(btn, controls, form, value) {
    if (value !== null && typeof value === "object") {
      // Listas de filas (mapeo de roles): se quitan todas (Descartar las devuelve) y quedan las del valor
      // predeterminado (para añadir más, su botón «Añadir»)
      var rows = controls.map(function (el) { return el.closest("tr"); }).filter(Boolean)
        .filter(function (row, i, all) { return all.indexOf(row) === i && !row.hidden; });
      var tbody = rows.length ? rows[0].parentNode : null;
      rows.forEach(removeRow);
      // Su plantilla: la del «Añadir» de su tabla (en la página puede haber más de una tabla así)
      var table = tbody && tbody.closest("table");
      var btn = table && table.id && form && form.querySelector('[data-add-row="' + table.id + '"]');
      var tpl = rowTemplate(btn) || (form && form.querySelector("template"));
      if (tbody && tpl) {
        var pairs = Object.keys(value).map(function (k) { return [k, value[k]]; });
        pairs.forEach(function (pair) {
          var row = newRow(tpl);
          var text = row.querySelector("input[type=text]"), select = row.querySelector("select");
          if (text) text.value = pair[0];
          if (select && pair[1] !== null) select.value = pair[1];
          tbody.appendChild(row);
        });
      }
    } else if (controls.length > 1 && controls.every(function (el) { return el.type === "checkbox"; })) {
      // Un grupo de casillas de un mismo ajuste (una lista: los tipos de carácter, los avisos que se ofrecen): cada una
      // según esté en el valor de serie (llega como texto «a, b»); data-item-in="unchecked" = estar en la lista es
      // estar desmarcada (lo que no se ofrece)
      var items = Array.isArray(value) ? value.map(String)
        : String(value || "").split(",").map(function (v) { return v.trim(); }).filter(Boolean);
      controls.forEach(function (el) {
        var inList = items.indexOf(el.value) >= 0;
        el.checked = el.getAttribute("data-item-in") === "unchecked" ? !inList : inList;
      });
    } else if (controls.every(function (el) { return el.type === "radio"; })) {
      // Un grupo de opciones (el tema, el color, la imagen de la entrada): se marca la del valor de serie
      controls.forEach(function (el) { el.checked = el.value === String(value === null ? "" : value); });
    } else {
      controls.forEach(function (el) {
        if (el.type === "checkbox") el.checked = Boolean(value);
        else if (el.type === "color") { if (value) el.value = value; }
        else el.value = value === null ? "" : String(value);
        if (el.swRenderTags) el.swRenderTags();   // una lista de etiquetas: se vuelve a pintar
      });
    }
    // Ya tiene el de serie (se aplica al guardar, como cualquier cambio): sin ↺ y sin la raya de «cambiado» (el CSS la
    // quita al ver data-sw-reset-pending); Descartar los devuelve
    btn.hidden = true;
    btn.setAttribute("data-sw-reset-pending", "");
    if (form) form.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Un contador: − y + alrededor de un campo numérico (<span class="stepper js-stepper"><input type="number" min max>),
  // dentro de sus límites; cambia el campo como si se hubiera escrito (la barra de guardar lo ve). Bloqueado, sin botones
  window.SW.component(".js-stepper", function (box, scope) {
    var input = box.querySelector("input[type=number]");
    if (!input) return;
    var make = function (delta, icon, label) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "stepper-btn";
      b.setAttribute("aria-label", label);
      b.disabled = input.disabled;
      b.appendChild(window.SW.icon(icon, "icon-sm"));
      scope.on(b, "click", function () {
        var min = input.min === "" ? -Infinity : Number(input.min);
        var max = input.max === "" ? Infinity : Number(input.max);
        var next = Math.min(max, Math.max(min, (Number(input.value) || 0) + delta));
        if (String(next) === input.value) return;
        input.value = String(next);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
      return b;
    };
    box.insertBefore(make(-1, "minus", t("One less")), input);
    box.appendChild(make(1, "plus", t("One more")));
    return function () { box.querySelectorAll(".stepper-btn").forEach(function (b) { b.remove(); }); };
  });

  // Un botón que pone un valor en un campo del mismo formulario, como si se hubiera escrito (la barra de guardar lo
  // ve; se aplica al guardar): <button type="button" data-set-field="nombre" data-set-value="2"> (Red y HTTPS → Comprobar:
  // «Usar 2» en los proxies encadenados). Un campo bloqueado (config.json o el entorno) no se toca
  window.SW.component("[data-set-field]", function (button, scope) {
    scope.on(button, "click", function () {
      var form = button.closest("form");
      var field = form && form.elements[button.dataset.setField];
      if (!field || field.disabled) return;
      // Una casilla (un sí/no de un proveedor: su ↺ al de serie): «true»/«false»
      if (field.type === "checkbox") field.checked = button.dataset.setValue === "true";
      else field.value = button.dataset.setValue;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
      button.disabled = true;
      window.SW.notify(t("Changed: save to keep it"), "info");
    });
  });

  // Pestañas a partir de fieldsets: <div class="js-tabs"><fieldset class="tab-panel"><legend>… Un componente: también
  // las que lleguen después sin recargar
  window.SW.component(".js-tabs", function (box, scope) {
    var panels = Array.prototype.slice.call(box.children).filter(function (el) {
      return el.classList.contains("tab-panel");
    });
    if (panels.length < 2) return;
    // El punto de cómo está lo de una pestaña (data-tab-state del panel); se vuelve a pintar si cambia sin recargar
    var paintState = function (b, panel) {
      var old = b.querySelector(".tab-state");
      if (old) old.remove();
      var state = panel.getAttribute("data-tab-state");
      if (!state) return;
      var dot = document.createElement("span");
      dot.className = "tab-state is-" + state;
      var said = panel.getAttribute("data-tab-state-text");
      if (said) {
        dot.title = said;
        var hidden = document.createElement("span");
        hidden.className = "sr-only";
        hidden.textContent = said;
        dot.appendChild(hidden);
      } else {
        dot.setAttribute("aria-hidden", "true");
      }
      var note = b.querySelector(".tab-note");
      b.insertBefore(dot, note || null);
    };
    var nav = document.createElement("div");
    nav.className = "tabs";
    nav.setAttribute("role", "tablist");
    // data-choice-label: la pregunta de un grupo de pestañas en fila (la pinta el CSS delante, en su columna)
    if (box.dataset.choiceLabel) nav.setAttribute("aria-label", box.dataset.choiceLabel);
    // La pestaña abierta se recuerda (por página y grupo de pestañas) para que F5 vuelva a ella
    var boxes = document.querySelectorAll(".js-tabs");
    var memoryKey = "sw-tab:" + location.pathname + ":" + Array.prototype.indexOf.call(boxes, box);
    var remembered = function () {
      try { return parseInt(window.sessionStorage.getItem(memoryKey), 10); } catch (e) { return NaN; }
    };
    // Lo que una pestaña trae al abrirla (data-tab-load="url" con su id: la parte con ese id de esa página, SW.swapParts):
    // lo que cuesta calcular y casi nunca se mira (el Resumen de la Auditoría) no retrasa la página
    var loadLazy = function (panel) {
      if (!panel) return;
      panel.querySelectorAll("[data-tab-load][id]").forEach(function (el) {
        if (el.dataset.tabLoading) return;
        el.dataset.tabLoading = "1";
        window.SW.swapParts("#" + el.id, el.dataset.tabLoad).catch(function () { delete el.dataset.tabLoading; });
      });
    };
    var show = function (index) {
      panels.forEach(function (p, i) { p.hidden = i !== index; });
      loadLazy(panels[index]);
      nav.querySelectorAll("button.tab").forEach(function (b, i) {
        b.classList.toggle("active", i === index);
        b.setAttribute("aria-selected", i === index ? "true" : "false");
      });
      try { window.sessionStorage.setItem(memoryKey, String(index)); } catch (e) { /* sin almacenamiento: no pasa nada */ }
    };
    var lastGroup = "";
    panels.forEach(function (panel, i) {
      var legend = panel.querySelector("legend");
      // Pestañas agrupadas (data-tab-group: el nombre del grupo, encima de la primera; con data-tab-sub, con sangría):
      // las formas de entrar de Seguridad → Inicio de sesión, que crecen con cada método
      var group = panel.getAttribute("data-tab-group") || "";
      // data-tab-separate: una raya antes (la pestaña no es de lo de encima: Probar una cuenta, tras las formas)
      if (panel.hasAttribute("data-tab-separate")) {
        var rule = document.createElement("span");
        rule.className = "tabs-sep";
        rule.setAttribute("role", "presentation");
        nav.appendChild(rule);
      }
      if (group && group !== lastGroup) {
        var head = document.createElement("span");
        head.className = "tabs-group";
        head.setAttribute("role", "presentation");
        head.textContent = group;
        nav.appendChild(head);
      }
      lastGroup = group;
      var b = document.createElement("button");
      b.type = "button";
      // data-tab-sub: un nivel más dentro del grupo (las de cada forma de entrar, debajo de «Todas»)
      b.className = "tab" + (group ? " is-grouped" : "") + (panel.hasAttribute("data-tab-sub") ? " is-sub" : "");
      b.setAttribute("role", "tab");
      // data-tab-label: un nombre más corto en la pestaña que el de su leyenda («Todas», bajo su grupo)
      b.textContent = panel.getAttribute("data-tab-label") || (legend ? legend.textContent : String(i + 1));
      // Su texto, también aparte: la CSS reserva con él el ancho que tiene en negrita (la activa), para que la columna de
      // las pestañas no cambie de ancho al elegir una
      b.dataset.label = b.textContent;
      // Cómo está lo de la pestaña (data-tab-state: ok|warn|err|info, con su texto para el lector de pantalla) y un
      // resumen de una línea (data-tab-note), para ver qué mirar sin abrirla (Sistema → Información)
      paintState(b, panel);
      // Un icono delante (data-tab-icon: un id de _icons.html), en las pestañas con aspecto de tarjeta
      var tabIcon = panel.getAttribute("data-tab-icon");
      if (tabIcon) {
        b.classList.add("has-icon");
        b.insertBefore(window.SW.icon(tabIcon, "icon"), b.firstChild);
      }
      var note = panel.getAttribute("data-tab-note");
      if (note) {
        var line = document.createElement("span");
        line.className = "tab-note";
        line.textContent = note;
        line.title = note;              // si no cabe, se corta con «…»: entero al pasar el ratón
        b.appendChild(line);
      }
      // Lo que no se puede usar en este servidor (un método de inicio de sesión: data-tab-unavailable, con el
      // porqué): un icono pequeño de prohibido y el porqué al pasar el ratón
      // Lo que llegará (data-tab-soon, con el texto de «Próximamente»): atenuada, sin icono
      var soon = panel.getAttribute("data-tab-soon");
      if (soon) {
        b.classList.add("is-unavailable");
        b.title = soon;
      }
      var unavailable = panel.getAttribute("data-tab-unavailable");
      if (unavailable) {
        b.classList.add("is-unavailable");
        b.title = unavailable;
        b.appendChild(window.SW.icon("ban", "icon-xs tab-unavailable"));
      }
      // Cuántos de los ajustes cambiados de la página (el número del menú) están en esta pestaña: los que tienen su
      // «Restablecer» (solo los guardados desde la web; los bloqueados, no), contando las pestañas de dentro
      var changed = new Set();
      panel.querySelectorAll(".js-reset-field").forEach(function (r) { changed.add(r.value); });
      // (lo pinta css/admin/05-pestanas.css desde el atributo: el texto de la pestaña sigue siendo solo su nombre)
      if (changed.size) {
        b.setAttribute("data-changed", String(changed.size));
        b.title = t("Settings that do not have their default value: %(num)s", { num: changed.size });
      }
      b.addEventListener("click", function () {
        show(i);
        // Un ancla (#f-…) de otra pestaña se quita de la dirección: si no, F5 volvería a abrir aquella y no esta
        var target = location.hash.length > 1 ? document.getElementById(location.hash.slice(1)) : null;
        if (target && !panel.contains(target)) history.replaceState(history.state, "", location.pathname + location.search);
      });
      nav.appendChild(b);
      panel.classList.add("is-tab");
    });
    box.insertBefore(nav, box.firstChild);
    // En columna a la izquierda (css/admin/05-pestanas.css); con data-tabs-row, en fila como un selector (los ejemplos
    // de Red y HTTPS, dentro de una tarjeta). Sin JS, los fieldsets uno tras otro
    if (!box.hasAttribute("data-tabs-row")) box.classList.add("tabs-side");
    // La barra de guardar del formulario, en la columna de los ajustes (no debajo de la de las pestañas): dentro de la
    // rejilla, en su segunda fila (css/admin/05-pestanas.css). También la de una ficha (data-record-save: persona, grupo)
    var bar = box.parentNode && box.parentNode.querySelector(":scope > [data-save-bar], :scope > [data-record-save]");
    if (bar) box.appendChild(bar);
    var withError = panels.findIndex(function (p) { return p.querySelector(".has-error, .field-error"); });
    // El buscador lleva a un campo (#f-…): se abre la pestaña que lo contiene
    var byHash = function () {
      var target = location.hash.length > 1 ? document.getElementById(location.hash.slice(1)) : null;
      return target ? panels.findIndex(function (p) { return p.contains(target); }) : -1;
    };
    // Primero la que tiene un error; luego la del campo al que lleva el buscador; luego la que estaba abierta
    var hashed = byHash();
    var start = withError >= 0 ? withError : hashed;
    if (start < 0) {
      var kept = remembered();
      // Sin nada recordado, la marcada como de serie (data-tab-default: Vulnerabilidades abre en «Bibliotecas») o la primera
      var preset = panels.findIndex(function (p) { return p.hasAttribute("data-tab-default"); });
      start = kept >= 0 && kept < panels.length ? kept : Math.max(0, preset);
    }
    show(start);
    // Al llegar con un ancla de una pestaña que estaba escondida, el navegador no pudo ir a ella: ahora sí
    var stay = staying();
    if (start === hashed && hashed >= 0 && !stay) window.SW.reveal(document.getElementById(location.hash.slice(1)), true);
    // Una parte renovada sin recargar (data-quiet-swap, un trabajo que acaba) que dice cómo está su pestaña
    // (data-tab-state-part, vacío = nada que señalar, + data-tab-state-text): el punto de la pestaña, al día
    scope.on(document, "sw:content", function (e) {
      var part = e.detail;
      if (!part || !part.hasAttribute || !part.hasAttribute("data-tab-state-part")) return;
      var i = panels.findIndex(function (p) { return p.contains(part); });
      if (i < 0) return;
      var state = part.getAttribute("data-tab-state-part");
      if (state) {
        panels[i].setAttribute("data-tab-state", state);
        panels[i].setAttribute("data-tab-state-text", part.getAttribute("data-tab-state-text") || "");
      } else {
        panels[i].removeAttribute("data-tab-state");
        panels[i].removeAttribute("data-tab-state-text");
      }
      paintState(nav.querySelectorAll("button.tab")[i], panels[i]);
    });
    scope.on(window, "hashchange", function () {
      var i = byHash();
      if (i >= 0) {
        show(i);
        window.SW.reveal(document.getElementById(location.hash.slice(1)));
      }
    });
    markSections(box);
  });

  // El nombre que se ve de un campo (el texto de su .label-row), para los avisos; si no, su ruta
  function labelOf(el, path) {
    var row = el.closest(".label-row");
    return row && row.firstChild && row.firstChild.textContent.trim() ? row.firstChild.textContent.trim() : path;
  }

  // Modales de la página: [data-open-dialog="id"] abre el <dialog> con ese id; [data-close-dialog], el suyo
  window.SW.pageOn(document, "click", function (e) {
    var opener = e.target.closest && e.target.closest("[data-open-dialog]");
    var dialog = opener && document.getElementById(opener.dataset.openDialog);
    if (dialog && dialog.showModal) {
      e.preventDefault();
      // data-dialog-choose="nombre=valor": esa opción del diálogo, marcada al abrirlo (p. ej. el estado de ahora)
      var choose = opener.dataset.dialogChoose || "", cut = choose.indexOf("=");
      if (cut > 0) {
        var option = dialog.querySelector('input[name="' + choose.slice(0, cut) + '"][value="' + choose.slice(cut + 1) + '"]');
        if (option) option.checked = true;
      }
      var menu = opener.closest("details.popover");                // abierto desde un menú: se cierra
      if (menu) menu.open = false;
      dialog.showModal();
      return;
    }
    var closer = e.target.closest && e.target.closest("[data-close-dialog]");
    if (closer && closer.closest("dialog")) { e.preventDefault(); closer.closest("dialog").close(); }
  });
})();
