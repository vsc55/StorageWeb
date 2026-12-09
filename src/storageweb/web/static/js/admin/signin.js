// Seguridad → Inicio de sesión: la lista de Formas de entrar (su interruptor y el orden) y «Probar una cuenta»
// ([data-account-test], común a los métodos que lo publican): envía el usuario y la contraseña a settings.auth_test
// (JSON) y pone el resultado en su sitio, sin recargar. Sus campos no son del formulario de ajustes (no tienen
// nombre): Intro en ellos prueba, no guarda.
(function () {
  "use strict";
  if (!window.SW) return;
  // Controles espejo ([data-mirror] = el nombre del control de verdad del formulario): el interruptor de cada fila de
  // Formas de entrar (auth/_ways.html), que repite el de la pestaña de su método. No tienen nombre propio: lo que se
  // escribe en ellos va al de verdad (el que se
  // guarda, con sus borradores, Descartar y Restablecer), y siguen a aquel cuando cambia por otro lado (a mano, un
  // borrador recuperado, Descartar, Restablecer). Si aquel está bloqueado (config.json o el entorno), este también
  window.SW.component("[data-mirror]", function (mirror, scope) {
    var form = mirror.closest("form");
    if (!form) return;
    var box = mirror.type === "checkbox";
    var real = function () { return form.querySelector('[name="' + mirror.getAttribute("data-mirror") + '"]'); };
    var pull = function () {
      var r = real();
      if (!r) { mirror.disabled = true; return; }
      if (box) mirror.checked = r.checked;
      else if (mirror.value !== r.value) mirror.value = r.value;     // solo si cambió: no mueve el cursor al escribir
      mirror.disabled = r.disabled;
    };
    var push = function () {
      var r = real();
      if (!r || r.disabled) { pull(); return; }
      if (box) r.checked = mirror.checked;
      else r.value = mirror.value;
      r.dispatchEvent(new Event("input", { bubbles: true }));
      r.dispatchEvent(new Event("change", { bubbles: true }));
    };
    ["input", "change"].forEach(function (type) {
      scope.on(mirror, type, function (e) {
        e.stopPropagation();                       // no es del formulario: lo que cambia es el de verdad
        push();
      });
      scope.on(form, type, function (e) { if (e.target !== mirror) pull(); });
    });
    scope.on(form, "swrestore", pull);
    scope.on(form, "reset", function () { setTimeout(pull, 0); });
    scope.on(document, "click", function (e) {      // Restablecer (↺) cambia el de verdad sin avisarle
      if (e.target.closest && e.target.closest(".js-reset-field")) setTimeout(pull, 0);
    });
    pull();
  });

  // Formas de entrar: el orden (security.login_order, el campo oculto login_order: claves separadas por comas; vacío =
  // el de serie, data-default-order). Cada fila se arrastra por su asa ([data-grip]) dentro de su grupo (su tbody), o
  // con el foco en el asa, Alt+↑/↓. Si el campo cambia por otro lado (Restablecer, Descartar, un borrador), las filas
  // se recolocan (swRenderTags: lo llama admin/forms.js)
  window.SW.component(".signin-methods.is-sortable", function (table, scope) {
    var form = table.closest("form");
    var field = form && form.querySelector('input[name="login_order"]');
    if (!field || field.disabled) return;
    var defaults = (table.dataset.defaultOrder || "").split(",").filter(Boolean);
    var keys = function () {
      return Array.prototype.map.call(table.querySelectorAll("tbody tr[data-key]"), function (r) { return r.dataset.key; });
    };
    var write = function () {
      var now = keys().join(",");
      var value = now === defaults.join(",") ? "" : now;       // el de serie, vacío: así no cuenta como cambiado
      if (field.value === value) return;
      field.value = value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    var place = function () {
      var wanted = field.value.split(",").map(function (k) { return k.trim(); }).filter(Boolean);
      var rank = function (key) {
        var at = wanted.indexOf(key);
        return at >= 0 ? at : wanted.length + defaults.indexOf(key);
      };
      table.querySelectorAll("tbody").forEach(function (body) {
        var rows = Array.prototype.slice.call(body.querySelectorAll("tr[data-key]"));
        rows.sort(function (a, b) { return rank(a.dataset.key) - rank(b.dataset.key); });
        rows.forEach(function (r) { body.appendChild(r); });
      });
    };
    field.swRenderTags = place;
    scope.later(function () { delete field.swRenderTags; });
    scope.on(form, "swrestore", place);
    // Descartar: un campo oculto no vuelve solo con el reset del formulario (su valor es también el de por defecto):
    // se repone el que trajo la página y se avisa, para que la barra de guardar vuelva a reposo
    var saved = field.value;
    scope.on(form, "reset", function () {
      setTimeout(function () {
        field.value = saved;
        place();
        field.dispatchEvent(new Event("change", { bubbles: true }));
      }, 0);
    });

    // Con el teclado: Alt+↑ / Alt+↓ en el asa
    scope.on(table, "keydown", function (e) {
      var grip = e.target.closest && e.target.closest("[data-grip]");
      if (!grip || !e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
      var row = grip.closest("tr");
      var next = e.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
      if (!next || !next.hasAttribute("data-key")) return;   // no sale de su grupo
      e.preventDefault();
      row.parentNode.insertBefore(row, e.key === "ArrowUp" ? next : next.nextSibling);
      write();
      grip.focus();
    });

    // Arrastrando: la fila solo se puede arrastrar desde el asa; cae delante o detrás de otra de su grupo
    var dragging = null;
    var clearMarks = function () {
      table.querySelectorAll(".is-drop-before, .is-drop-after").forEach(function (el) {
        el.classList.remove("is-drop-before", "is-drop-after");
      });
    };
    var spot = function (e) {
      var over = e.target.closest && e.target.closest("tr[data-key]");
      if (!over || !dragging || over === dragging || over.parentNode !== dragging.parentNode) return null;
      var box = over.getBoundingClientRect();
      return { row: over, after: e.clientY > box.top + box.height / 2 };
    };
    scope.on(table, "pointerdown", function (e) {
      var grip = e.target.closest && e.target.closest("[data-grip]");
      if (grip) grip.closest("tr").draggable = true;
    });
    scope.on(table, "dragstart", function (e) {
      var row = e.target.closest && e.target.closest("tr[draggable=true]");
      if (!row) return;
      dragging = row;
      row.classList.add("is-dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", row.dataset.key);
    });
    scope.on(table, "dragover", function (e) {
      if (!dragging) return;
      var at = spot(e);
      clearMarks();
      if (!at) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      at.row.classList.add(at.after ? "is-drop-after" : "is-drop-before");
    });
    scope.on(table, "drop", function (e) {
      if (!dragging) return;
      var at = spot(e);
      clearMarks();
      if (!at) return;
      e.preventDefault();
      at.row.parentNode.insertBefore(dragging, at.after ? at.row.nextSibling : at.row);
      write();
    });
    scope.on(table, "dragend", function () {
      if (dragging) {
        dragging.classList.remove("is-dragging");
        dragging.draggable = false;
      }
      dragging = null;
      clearMarks();
    });
    scope.on(document, "pointerup", function () {
      table.querySelectorAll("tr[draggable=true]").forEach(function (r) { if (r !== dragging) r.draggable = false; });
    });
  });

  // El resultado de una prueba (admin/settings/auth/_test_macros.html): la franja del veredicto lo pliega y lo
  // despliega; sus pestañas (Resumen, Grupos, Claims o Cómo lo decidió) enseñan su panel
  function fold(card, folded) {
    card.classList.toggle("is-folded", folded);
    var head = card.querySelector("[data-result-fold]");
    if (head) head.setAttribute("aria-expanded", folded ? "false" : "true");
  }
  window.SW.component("[data-test-result]", function (card, scope) {
    scope.on(card, "click", function (e) {
      var head = e.target.closest("[data-result-fold]");
      if (head && card.contains(head)) { fold(card, !card.classList.contains("is-folded")); return; }
      var tab = e.target.closest("[data-result-tab]");
      if (!tab || !card.contains(tab)) return;
      Array.prototype.forEach.call(card.querySelectorAll("[data-result-tab]"), function (b) {
        b.setAttribute("aria-selected", b === tab ? "true" : "false");
      });
      Array.prototype.forEach.call(card.querySelectorAll("[data-result-panel]"), function (panel) {
        panel.hidden = panel.dataset.resultPanel !== tab.dataset.resultTab;
      });
    });
  });

  // Probar una cuenta (admin/settings/auth/_test.html): envía «Con», el usuario y la contraseña a settings.auth_test y
  // pone el resultado (ya pintado por el servidor) a la derecha; el anterior baja a «Antes, en esta página». Los enlaces
  // [data-test-method] de la cabecera de cada método abren la pestaña con ese método elegido
  window.SW.component("[data-account-test]", function (box, scope) {
    var select = box.querySelector("[data-test-method-select]");
    var user = box.querySelector("[data-test-user]");
    var password = box.querySelector("[data-test-password]");
    var run = box.querySelector("[data-test-run]");
    var now = box.querySelector("[data-test-now]");
    var before = box.querySelector("[data-test-before]");
    var beforeTitle = box.querySelector("[data-test-before-title]");
    function show(html) {
      var old = now.querySelector(".signin-test-result");
      if (old) {
        fold(old, true);                            // los de antes, plegados
        before.insertBefore(old, before.firstChild);
        beforeTitle.hidden = false;
      }
      var fresh = document.createElement("div");
      fresh.innerHTML = html;
      now.replaceChildren.apply(now, Array.prototype.slice.call(fresh.childNodes));
      window.SW.wire(now);
    }
    function test() {
      if (!user.value.trim() || !password.value) { (user.value.trim() ? password : user).focus(); return; }
      run.disabled = true;
      window.SW.fetch(box.dataset.accountTest, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ method: select.value, username: user.value.trim(), password: password.value }),
      }).then(function (r) { return r.json(); }).then(function (got) {
        if (got.html) show(got.html);
        else window.SW.notify(got.message || window.SW.t("Network error."), "error");
      }).catch(function () {
        window.SW.notify(window.SW.t("Network error."), "error");
      }).then(function () {
        run.disabled = false;
        password.value = "";                      // la contraseña no se queda en la página
      });
    }
    scope.on(run, "click", test);
    scope.on(box, "keydown", function (e) {
      if (e.key === "Enter" && (e.target === user || e.target === password)) { e.preventDefault(); test(); }
    });
    scope.on(document, "click", function (e) {
      var link = e.target.closest && e.target.closest("[data-test-method]");
      if (!link) return;
      select.value = link.dataset.testMethod;
      setTimeout(function () { user.focus(); }, 0);   // tras abrir la pestaña (el ancla #p-test-account)
    });
  });

  // Probar SSO (admin/settings/auth/_test_sso.html): el botón «Probar» de la cabecera de cada proveedor
  // ([data-test-sso]) abre la pestaña (el ancla #p-test-sso) con el suyo elegido. La entrada con el proveedor va en una
  // ventana aparte (si el proveedor falla, esta página sigue): al acabar, su página (js/admin/sso-test-done.js) avisa
  // con postMessage, se cierra, y el resultado se pide (settings.auth_test_sso_result) y se pone a la derecha; el de
  // antes baja a «Antes». Si el navegador no deja abrirla, en esta misma pestaña (vuelve aquí con ?sso_test=)
  window.SW.component("[data-sso-test]", function (box, scope) {
    var select = box.querySelector("[data-test-sso-select]");
    var now = box.querySelector("[data-sso-now]");
    var before = box.querySelector("[data-sso-before]");
    var beforeTitle = box.querySelector("[data-sso-before-title]");
    var form = document.getElementById("sso-test-form");
    if (!select || !form) return;
    scope.on(document, "click", function (e) {
      var link = e.target.closest && e.target.closest("[data-test-sso]");
      if (link) select.value = link.dataset.testSso;
    });
    scope.on(form, "submit", function () {
      var win = null;
      try { win = window.open("about:blank", "sw-sso-test", "popup,width=560,height=720"); } catch (e) { win = null; }
      if (win) form.target = "sw-sso-test";
      else form.removeAttribute("target");       // bloqueada: en esta pestaña
    });
    function show(html) {
      var old = now.querySelector(".signin-test-result");
      if (old) {
        fold(old, true);
        before.insertBefore(old, before.firstChild);
        beforeTitle.hidden = false;
      }
      var fresh = document.createElement("div");
      fresh.innerHTML = html;
      now.replaceChildren.apply(now, Array.prototype.slice.call(fresh.childNodes));
      window.SW.wire(now);
    }
    scope.on(window, "message", function (e) {
      if (e.origin !== location.origin || !e.data || typeof e.data.swSsoTest !== "string") return;
      var id = e.data.swSsoTest;
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(id)) return;
      window.SW.getJSON(form.getAttribute("action") + "/" + id).then(function (got) {
        if (got && got.html) show(got.html);
      }).catch(function () { window.SW.notify(window.SW.t("Network error."), "error"); });
    });
  });

  // El lápiz junto al nombre de un proveedor ([data-rename-field]): su ancla abre Avanzado; además, el campo del nombre,
  // con el foco y seleccionado para escribir el nuevo
  window.SW.component("[data-rename-field]", function (link, scope) {
    scope.on(link, "click", function () {
      setTimeout(function () {
        var input = document.querySelector('input[name="' + link.dataset.renameField + '"]');
        if (input && !input.disabled) { input.focus(); input.select(); }
      }, 50);
    });
  });
})();
