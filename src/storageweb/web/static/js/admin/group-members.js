// @ts-check
// «Añadir miembro» de un grupo (admin/groups/_macros.html): busca personas mientras se escribe (nombre, usuario o
// correo; POST a data-member-add con lo buscado en el cuerpo, nunca en la URL) con su avatar. Dos usos:
// - En la pestaña Miembros (form[data-member-add], member_list): la elegida se añade sin recargar: su uid va en «user_uid»
//   y el formulario (data-quiet, common.js) renueva la lista y su número. Las que ya son miembros salen marcadas.
// - En el alta (data-member-pick, member_picker): el grupo aún no existe, así que la elegida va a la lista de debajo
//   ([data-picked]: una fila con su uid en «user_uids» y «Quitar») y se añade al crearlo; las de la lista salen
//   marcadas.
// Sin JavaScript, en Miembros se escribe el usuario y se envía; en el alta, los usuarios separados por comas.
(function () {
  "use strict";
  if (!window.fetch || !window.SW.combo) return;
  var t = window.SW.t;
  var el = window.SW.el;

  window.SW.component("[data-member-add]", function (box, scope) {
    var pick = box.hasAttribute("data-member-pick");
    var input = /** @type {HTMLInputElement} */ (box.querySelector('input[type="text"]'));
    var chosen = /** @type {HTMLInputElement | null} */ (box.querySelector('input[name="user_uid"]'));
    var holder = box.closest("fieldset") || box.parentNode;
    var list = /** @type {HTMLElement | null} */ (pick && holder ? holder.querySelector("[data-picked]") : null);
    if (!input || (pick ? !list : !chosen)) return;
    // En el alta, lo escrito es solo para buscar (sin JavaScript sí se envía: los usuarios separados por comas)
    if (pick) input.removeAttribute("name");
    var found = {};

    function picked(uid) {
      return Boolean(list && list.querySelector('input[name="user_uids"][value="' + uid + '"]'));
    }

    function search(query) {
      return window.SW.fetch(box.getAttribute("data-member-add"), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: query.trim() })
      }).then(function (res) { return res.ok ? res.json() : { people: [], more_count: 0 }; })
        .catch(function () { return { people: [], more_count: 0 }; });
    }

    // Una fila de la lista del alta (como el macro picked_member): la persona, su estado y «Quitar»
    function addRow(p) {
      var row = el("tr", "picked-member" + (p.enabled ? "" : " row-off"));
      var who = el("td", "name");
      var cell = el("span", "user-cell");
      var face = el("span", "avatar avatar-user" + (p.enabled ? "" : " avatar-off"), p.initials || "");
      face.setAttribute("aria-hidden", "true");
      cell.appendChild(face);
      var text = el("span");
      text.appendChild(el("strong", null, p.label));
      text.appendChild(el("span", "muted small", p.detail || ""));
      cell.appendChild(text);
      who.appendChild(cell);
      var keep = el("input");
      keep.type = "hidden";
      keep.name = "user_uids";
      keep.value = p.uid;
      who.appendChild(keep);
      row.appendChild(who);
      var state = el("td");
      state.appendChild(el("span", "status " + (p.enabled ? "enabled-on" : "enabled-off"), p.enabled ? t("Active") : t("Disabled")));
      row.appendChild(state);
      var actions = el("td", "actions");
      var drop = el("button", "btn btn-small btn-danger");
      drop.type = "button";
      drop.setAttribute("data-unpick", "");
      drop.setAttribute("aria-label", t("Remove %(name)s", { name: p.label }));
      drop.appendChild(window.SW.icon("x", "icon-sm"));
      drop.appendChild(document.createTextNode(t("Remove")));
      actions.appendChild(drop);
      row.appendChild(actions);
      list.appendChild(row);
      keep.dispatchEvent(new Event("input", { bubbles: true }));
    }

    window.SW.combo(/** @type {HTMLElement} */ (input.parentNode), input, {
      searches: function () { return true; },
      search: search,
      taken: function (uid) { return pick && picked(uid); },
      render: function (query, result, ui) {
        var q = query.trim();
        if (!result) { ui.note(t("Searching…")); return; }
        if (!result.people.length) { ui.note(t("Nobody matches «%(text)s».", { text: q })); return; }
        result.people.forEach(function (p) {
          found[p.uid] = p;
          var side = p.member ? t("already a member") : (p.enabled ? "" : t("disabled"));
          ui.option(p.uid, p.label, p.detail, null, q, {
            avatar: { text: p.initials, off: !p.enabled }, disabled: p.member, side: side
          });
        });
        if (result.more_count) ui.note(t("And %(num)s more: write more of the name.", { num: result.more_count }));
      },
      choose: function (uid) {
        var p = found[uid];
        if (!p || p.member) return;
        if (pick) {
          if (!picked(uid)) addRow(p);
          input.value = "";
          input.focus();
          return;
        }
        chosen.value = uid;
        input.value = p.label;
        /** @type {HTMLFormElement} */ (box).requestSubmit();
      }
    });

    if (pick) {
      // ✕ quita a la persona de la lista (también las que pintó el servidor al volver con un error)
      scope.on(list, "click", function (ev) {
        var target = /** @type {HTMLElement} */ (ev.target);
        var drop = target.closest ? target.closest("[data-unpick]") : null;
        if (!drop) return;
        var row = drop.closest("tr");
        var form = input.form;
        if (row) row.remove();
        if (form) form.dispatchEvent(new Event("input", { bubbles: true }));
        input.focus();
      });
    } else {
      // Lo escrito a mano después de elegir ya no es la persona elegida: se envía por su usuario
      scope.on(input, "input", function () { chosen.value = ""; });
    }
  });
})();
