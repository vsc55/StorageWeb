// Seguridad → Contraseñas, pestaña Probar. A la izquierda, la contraseña (y el usuario, si lo hay); a la derecha, «Las
// reglas de ahora», siempre a la vista: el servidor (settings.password_check, con el formulario de ajustes entero,
// from_page=1: las reglas guardadas o no) contesta cada regla con su estado (ok, bad, wait = sin comprobar aún, off =
// apagada), su pestaña y su campo, y aquí se pintan (las mismas filas que _password_rule.html), con el veredicto y la
// barra de fortaleza (SW.paintStrength, password-meter.js). Sin contraseña, las reglas esperan en gris (también al
// cambiarlas). Cada regla dice «sin guardar» si su campo del formulario ha cambiado. No guarda nada, y no es un <form>
// ni un type="password" para que el navegador no ofrezca guardar la contraseña. «Generar» pide una que cumpla esas
// reglas. Se prueba sola mientras se escribe (y al cambiar las reglas), salvo las filtraciones conocidas, que van a
// internet: esas, con el botón «Probar».
(function () {
  "use strict";

  var t = window.SW.t;
  var ICONS = { ok: "check-circle", bad: "x", off: "minus", wait: "clock" };
  // Un componente: el probador de la página (y el que llegue después sin recargar)
  window.SW.component(".password-test-form", function (form, scope) {
  var card = document.querySelector(".password-rules-card");
  var box = card.querySelector(".password-test-result");
  var summary = card.querySelector(".password-test-summary");
  var list = card.querySelector(".password-checks");
  var strength = box.querySelector(".password-strength");
  var password = form.querySelector('input[name="test_password"]');
  var settingsForm = document.querySelector("form.settings-form");
  // El campo del usuario solo tiene sentido con la regla del nombre de usuario (la casilla de la página)
  var nameRule = settingsForm && settingsForm.querySelector('input[name="security_password_reject_username"]');
  var nameField = form.querySelector(".js-test-username");
  if (nameRule && nameField) {
    scope.on(nameRule, "change", function () { nameField.hidden = !nameRule.checked; });
  }
  var button = form.querySelector(".js-try");

  // Se ve con puntos (CSS) salvo que se pida verla: nunca type="password", que el navegador ofrecería guardar
  var show = form.querySelector(".js-pw-show");
  function showing(on) {
    password.classList.toggle("is-masked", !on);
    show.setAttribute("aria-pressed", on ? "true" : "false");
  }
  scope.on(show, "click", function () { showing(show.getAttribute("aria-pressed") !== "true"); });

  // Si el campo ``name`` del formulario de ajustes no está como llegó (sin guardar)
  function changed(name) {
    if (!settingsForm) return false;
    return Array.prototype.some.call(settingsForm.elements, function (el) {
      if (el.name !== name) return false;
      if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
      return el.value !== el.defaultValue;
    });
  }
  function markUnsaved() {
    Array.prototype.forEach.call(list.children, function (li) {
      var badge = li.querySelector(".password-unsaved");
      if (badge) badge.hidden = !changed(li.dataset.field);
    });
  }

  // Una regla, como la pinta _password_rule.html
  function row(r) {
    var li = window.SW.el("li", "is-" + r.state);
    li.dataset.field = r.field || "";
    li.appendChild(window.SW.icon(ICONS[r.state] || "clock", "icon-sm"));
    var text = window.SW.el("span", "password-rule-text");
    var head = window.SW.el("span", "", r.label + " ");
    var badge = window.SW.el("span", "badge password-unsaved", t("unsaved"));
    badge.hidden = true;
    head.appendChild(badge);
    text.appendChild(head);
    if (r.message) text.appendChild(window.SW.el("small", "muted", r.message));
    li.appendChild(text);
    if (r.anchor) {
      var link = window.SW.el("a", "small nowrap", r.tab + " →");
      link.href = "#" + r.anchor;
      li.appendChild(link);
    }
    return li;
  }

  function paint(data) {
    list.textContent = "";
    (data.checks || []).forEach(function (r) { list.appendChild(row(r)); });
    markUnsaved();
    if (data.pending) {                     // sin contraseña: las reglas, esperando; ni veredicto ni barra
      summary.textContent = "";
      summary.className = "password-test-summary";
      box.hidden = true;
      card.classList.remove("has-result");
      return;
    }
    window.SW.paintStrength(strength, data.checks && data.checks.length ? data : null);
    summary.textContent = data.summary;
    summary.className = "password-test-summary " + (data.ok ? "is-ok" : "is-bad");
    box.hidden = false;
    card.classList.add("has-result");
  }

  function body(live) {
    var data = settingsForm ? new FormData(settingsForm) : new FormData();
    if (live) data.append("typing", "1");      // mientras se escribe: sin ir a internet (filtraciones)
    form.querySelectorAll("input[name]").forEach(function (input) { data.append(input.name, input.value); });
    if (settingsForm) data.append("use_form_rules", "1");
    return data;
  }

  // ``quiet``: la comprobación mientras se escribe (sin mover el foco ni desactivar el botón). Una respuesta que llega
  // tarde (de lo que se escribía antes) se descarta. Sin contraseña, el botón lleva al campo; lo demás pide las reglas
  // de ahora, esperando
  var seq = 0;
  var timer = null;
  function run(quiet) {
    if (!password.value && !quiet) { password.focus(); return; }
    var mine = ++seq;
    if (!quiet) button.disabled = true;
    window.SW.getJSON(form.dataset.testUrl, { method: "POST", body: body(quiet) })
      .then(function (data) { if (mine === seq) paint(data); })
      .catch(function () {
        if (mine !== seq) return;
        summary.textContent = t("Network error.");
        summary.className = "password-test-summary is-bad";
      })
      .finally(function () { button.disabled = false; });
  }
  function askSoon() {
    clearTimeout(timer);
    timer = setTimeout(function () { run(true); }, 250);
  }

  scope.on(button, "click", function () { run(false); });
  // En tiempo real: al escribir la contraseña o el usuario, y al cambiar las reglas de las otras pestañas (también
  // «Descartar», que las devuelve como estaban)
  scope.on(password, "input", askSoon);
  if (nameField) scope.on(nameField.querySelector("input"), "input", function () { if (password.value) askSoon(); });
  if (settingsForm) {
    ["input", "change"].forEach(function (type) {
      scope.on(settingsForm, type, function (e) { if (!form.contains(e.target)) { markUnsaved(); askSoon(); } });
    });
    scope.on(settingsForm, "reset", function () { setTimeout(function () { markUnsaved(); askSoon(); }, 0); });
  }
  // Generar: una aleatoria con las reglas que hay en la página (guardadas o no), a la vista y ya probada
  scope.on(form.querySelector(".js-pw-generate"), "click", function () {
    window.SW.getJSON(form.dataset.generateUrl, { method: "POST", body: body() })
      .then(function (data) {
        password.value = data.password;
        showing(true);
        run(false);
      })
      .catch(function () { window.SW.error(t("No password could be generated with the current rules.")); });
  });
  scope.on(form, "keydown", function (event) {
    if (event.key === "Enter" && event.target.tagName === "INPUT" && event.target.type === "text") {
      event.preventDefault();
      run(false);
    }
  });
  markUnsaved();
  scope.later(function () { clearTimeout(timer); });
  });
})();
