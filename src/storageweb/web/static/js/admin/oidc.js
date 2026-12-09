// Seguridad → Inicio de sesión: los proveedores OAuth2 / OIDC (auth/oidc.html, auth/oidc_add.html).
//   · «Probar la conexión» / «Probar el descubrimiento» ([data-oidc-check]): manda lo escrito (sin guardar) a
//     settings.oidc_check y pinta el resultado en el [data-oidc-result] de su pestaña, sin recargar.
//   · Dar de alta ([data-oidc-add]): elegir una plantilla cambia su ayuda y propone su emisor y su nombre; la dirección
//     de vuelta sigue al nombre (la clave sale de él, como en el servidor: web/views/settings/oidc.new_id).
(function () {
  "use strict";
  var SW = window.SW;

  SW.component("[data-oidc-check]", function (button, scope) {
    scope.on(button, "click", function () {
      var box = button.closest("[data-oidc-add], .oidc-page");
      if (!box) return;
      var value = function (selector) {
        var el = box.querySelector(selector);
        return el ? el.value.trim() : "";
      };
      var out = box.querySelector("[data-oidc-result]");
      var issuer = value("[data-oidc-issuer]");
      if (!issuer) {
        SW.notify(SW.t("Write the issuer first."), "error");
        return;
      }
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      SW.fetch(button.getAttribute("data-oidc-check"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ issuer: issuer, groups_claim: value('[name$="_groups_claim"]'),
                               scopes: value('[name$="_scopes"]'), jwks_url: value('[name$="_jwks_url"]') })
      }).then(function (r) { return r.json(); }).then(function (data) {
        if (data.html && out) {
          var fresh = document.createElement("div");
          fresh.innerHTML = data.html;
          out.replaceChildren.apply(out, Array.prototype.slice.call(fresh.childNodes));
          SW.wire(out);
        } else if (data.message) {
          SW.notify(data.message, "error");
        }
      }).catch(function () {
        SW.notify(SW.t("Could not connect to the server."), "error");
      }).finally(function () {
        button.disabled = false;
        button.removeAttribute("aria-busy");
      });
    });
  });

  // Subir unos metadatos SAML (saml.html): elegir el fichero ya los envía (su formulario, fuera del de la página)
  SW.component("input[type=file][data-autosubmit]", function (input, scope) {
    scope.on(input, "change", function () {
      if (input.files && input.files.length && input.form) SW.submit(input.form);
    });
  });

  // Como text.slug del servidor: minúsculas sin tildes, lo demás guiones, 30 como mucho
  var slug = function (text) {
    return (text || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase()
      .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 30).replace(/-+$/, "");
  };

  // «Añadir SSO» (auth/oidc_add.html): la plantilla elegida dice sus protocolos; con los dos, se elige (OIDC de
  // serie). Cada parte con data-protocol sale solo con el suyo, y además: data-for-kind, solo con esa clase (Entra ID);
  // data-discovery, solo si tiene emisor que descubrir (ni Entra ID ni GitHub); data-preset-help, la de su plantilla;
  // data-way, con cuál de los caminos: Entra ID (con OIDC o SAML), «register» o «own» (entra_way); otro, «other»
  SW.component("[data-oidc-add]", function (box, scope) {
    var label = box.querySelector("[data-oidc-label]");
    var issuer = box.querySelector("[data-oidc-issuer]");
    var metadata = box.querySelector("[data-saml-metadata]");
    var choice = box.querySelector("[data-protocol-choice]");
    var step = box.querySelector("[data-step-number]");
    var file = box.querySelector("[data-saml-file]");
    var taken = (box.dataset.taken || "").split(",").filter(Boolean);
    var preset = function () { return box.querySelector('input[name="preset"]:checked'); };
    var protocols = function (input) { return (input && input.dataset.protocols || "oidc").split(" ").filter(Boolean); };
    var protocol = function () {
      var list = protocols(preset());
      if (list.length < 2) return list[0] || "oidc";
      var radio = box.querySelector('input[name="protocol"]:checked');
      return radio ? radio.value : "oidc";
    };
    var keyFor = function (prefix) {
      var chosen = preset();
      var base = slug(label && label.value) || slug(chosen ? chosen.value : "") || prefix.replace("-", "");
      var id = base, n = 2;
      while (taken.indexOf(prefix + id) >= 0) {
        var suffix = "-" + n++;
        id = base.slice(0, 30 - suffix.length).replace(/-+$/, "") + suffix;
      }
      return id;
    };
    var follow = function () {
      var oidc = keyFor("oidc-"), saml = keyFor("saml-");
      var set = function (selector, pattern, id) {
        var el = box.querySelector(selector);
        if (el) el.value = (pattern || "").replace("{id}", id);
      };
      set("#oidc-new-redirect-uri", box.dataset.callback, oidc);
      set("#saml-new-entity", box.dataset.samlEntity, saml);
      set("#saml-new-acs", box.dataset.samlAcs, saml);
    };
    var show = function () {
      var input = preset();
      if (!input) return;
      var list = protocols(input), proto = protocol();
      if (choice) choice.hidden = list.length < 2;
      if (step) step.textContent = list.length < 2 ? "2" : "3";
      var way = "other";
      if (input.dataset.kind === "entraid") {
        var picked = box.querySelector('input[name="entra_way"]:checked');
        way = picked ? picked.value : "register";
      }
      // El de la plantilla, si solo tiene uno (y que el valor enviado sea ese)
      if (list.length < 2) {
        var only = box.querySelector('input[name="protocol"][value="' + (list[0] === "saml" ? "saml" : "oidc") + '"]');
        if (only) only.checked = true;
      }
      var kind = input.dataset.kind || "";
      var discovery = !kind && !input.hasAttribute("data-oauth2");
      box.querySelectorAll("[data-protocol], [data-way], [data-for-kind]").forEach(function (el) {
        var visible = !el.dataset.protocol || el.dataset.protocol === proto;
        if (visible && el.hasAttribute("data-for-kind")) visible = el.dataset.forKind === kind;
        if (visible && el.hasAttribute("data-discovery")) visible = discovery;
        if (visible && el.hasAttribute("data-preset-help")) visible = el.dataset.presetHelp === input.value;
        if (visible && el.hasAttribute("data-way")) visible = el.dataset.way.split(" ").indexOf(way) >= 0;
        el.hidden = !visible;
      });
      if (metadata) metadata.placeholder = input.dataset.samlHint || "https://idp.example.com/metadata.xml";
      follow();
    };
    var choose = function (input) {
      if (issuer) {
        issuer.placeholder = input.dataset.hint || input.dataset.issuer || issuer.placeholder;
        if (input.dataset.issuer && !issuer.value) issuer.value = input.dataset.issuer;
        else if (!input.dataset.issuer && issuer.dataset.filled === issuer.value) issuer.value = "";
        issuer.dataset.filled = input.dataset.issuer || "";
      }
      if (label && (!label.value || label.dataset.filled === label.value) && input.value !== "generic") {
        label.value = input.dataset.label || "";
        label.dataset.filled = label.value;
      } else if (label && input.value === "generic" && label.dataset.filled === label.value) {
        label.value = "";
      }
      show();
    };
    scope.on(box, "change", function (e) {
      if (e.target.name === "preset") choose(e.target);
      else if (e.target.name === "protocol" || e.target.name === "entra_way") show();
    });
    if (label) scope.on(label, "input", follow);
    // Los metadatos en un fichero: su nombre a la vista (elegido o soltado en la franja)
    if (file) {
      var picker = file.querySelector("input[type=file]");
      var name = file.querySelector("[data-file-name]");
      var empty = name ? name.textContent : "";
      var named = function () {
        var f = picker.files && picker.files[0];
        if (name) name.textContent = f ? f.name : empty;
        file.classList.toggle("has-file", !!f);
      };
      scope.on(picker, "change", named);
      scope.on(file, "dragover", function (e) { e.preventDefault(); file.classList.add("is-over"); });
      scope.on(file, "dragleave", function () { file.classList.remove("is-over"); });
      scope.on(file, "drop", function (e) {
        e.preventDefault();
        file.classList.remove("is-over");
        if (e.dataTransfer && e.dataTransfer.files.length) { picker.files = e.dataTransfer.files; named(); }
      });
    }
    show();
  });
})();
