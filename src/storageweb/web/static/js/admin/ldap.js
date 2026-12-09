// Seguridad → Inicio de sesión → «LDAP / AD» (admin/settings/auth/ldap_add.html): dar de alta un directorio. Al elegir
// una plantilla, sus ejemplos en los campos (servidor, base, cuenta de servicio), su cifrado de serie y su nota; «Probar
// conexión» envía lo escrito (settings.ldap_check_draft, sin guardar nada) y pinta el resultado debajo.
(function () {
  "use strict";
  var t = window.SW.t;

  window.SW.component("[data-ldap-add]", function (box, scope) {
    var form = document.getElementById("ldap-add-form");
    var result = box.querySelector("[data-ldap-result]");
    var check = box.querySelector("[data-ldap-check]");
    if (!form) return;
    function field(sel) { return box.querySelector(sel); }
    function preset() { return box.querySelector('input[name="preset"]:checked'); }
    function applyPreset() {
      var p = preset();
      if (!p) return;
      var hints = { "[data-ldap-server]": p.dataset.serverHint, "[data-ldap-base]": p.dataset.baseHint,
                    "[data-ldap-bind]": p.dataset.bindHint };
      Object.keys(hints).forEach(function (sel) { var el = field(sel); if (el) el.placeholder = hints[sel] || ""; });
      var security = field("[data-ldap-security]");
      if (security && p.dataset.security) security.value = p.dataset.security;
      Array.prototype.forEach.call(box.querySelectorAll("[data-ldap-help]"), function (help) {
        help.hidden = help.dataset.ldapHelp !== p.value;
      });
    }
    scope.on(box, "change", function (e) {
      if (e.target.name === "preset") applyPreset();
    });
    applyPreset();
    scope.on(check, "click", function () {
      var body = {};
      Array.prototype.forEach.call(form.elements, function (el) {
        if (!el.name || el.name === "_csrf" || (el.type === "radio" && !el.checked)) return;
        body[el.name] = el.value;
      });
      check.disabled = true;
      window.SW.fetch(box.dataset.check, { method: "POST", headers: { "Content-Type": "application/json" },
                                           body: JSON.stringify(body) })
        .then(function (r) { return r.json(); })
        .then(function (got) {
          if (got.html) {
            var fresh = document.createElement("div");
            fresh.innerHTML = got.html;
            result.replaceChildren.apply(result, Array.prototype.slice.call(fresh.childNodes));
          } else {
            window.SW.notify(got.message || t("Network error."), "error");
          }
        })
        .catch(function () { window.SW.notify(t("Network error."), "error"); })
        .then(function () { check.disabled = false; });
    });
  });
})();
