// @ts-check
// «Añadir» en los miembros de un grupo (admin/groups/_macros.html, member_list): busca personas mientras se escribe
// (nombre, usuario o correo; POST a data-member-add con lo buscado en el cuerpo, nunca en la URL) con su avatar, y la
// elegida se añade sin recargar: su uid va en «user» y el formulario (data-quiet, common.js) renueva la lista y su
// número. Las que ya son miembros salen marcadas y no se eligen. Sin JavaScript, se escribe el usuario y se envía.
(function () {
  "use strict";
  if (!window.fetch || !window.SW.combo) return;
  var t = window.SW.t;

  window.SW.component("form[data-member-add]", function (form) {
    var input = /** @type {HTMLInputElement} */ (form.querySelector('input[name="username"]'));
    var chosen = /** @type {HTMLInputElement} */ (form.querySelector('input[name="user"]'));
    if (!input || !chosen) return;
    var found = {};

    function search(query) {
      return window.SW.fetch(form.dataset.memberAdd, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: query.trim() })
      }).then(function (res) { return res.ok ? res.json() : { people: [], more: 0 }; })
        .catch(function () { return { people: [], more: 0 }; });
    }

    window.SW.combo(/** @type {HTMLElement} */ (input.parentNode), input, {
      searches: function () { return true; },
      search: search,
      render: function (query, result, ui) {
        var q = query.trim();
        if (!result) { ui.note(t("Searching…")); return; }
        if (!result.people.length) { ui.note(t("Nobody matches «%(text)s».", { text: q })); return; }
        result.people.forEach(function (p) {
          found[p.uid] = p;
          var side = p.member ? t("already a member") : (p.enabled ? "" : t("disabled"));
          ui.option(p.uid, p.label, p.sub, null, q, {
            avatar: { text: p.initials, off: !p.enabled }, disabled: p.member, side: side
          });
        });
        if (result.more) ui.note(t("And %(num)s more: write more of the name.", { num: result.more }));
      },
      choose: function (uid) {
        var p = found[uid];
        if (!p || p.member) return;
        chosen.value = uid;
        input.value = p.label;
        form.requestSubmit();
      }
    });

    // Lo escrito a mano después de elegir ya no es la persona elegida: se envía por su usuario
    function typed() { chosen.value = ""; }
    input.addEventListener("input", typed);
    return function () { input.removeEventListener("input", typed); };
  });
})();
