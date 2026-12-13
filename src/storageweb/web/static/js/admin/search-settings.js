// Sistema → Buscador (admin/settings/search.html):
// - La banda, el estado del índice (#search-index-state: sus cifras y botones), cada carpeta (#search-places) y las
//   cifras y la tabla de «Huellas y duplicados» se renuevan solos (SW.swapParts: el resto de la página, con lo que se
//   esté escribiendo, no se toca): cada 2 s mientras indexa (data-index-poll="fast"), cada 15 s con el motor de índice
//   para enterarse de cuándo empieza la tarea programada (slow); solo con la pestaña a la vista. «Indexar ahora»
//   se desactiva al pulsarlo y la vuelta siguiente llega enseguida; la tarjeta de ajustes de las huellas no se renueva,
//   lleva lo que se escribe.
// Componentes: lo renovado se vuelve a preparar solo.
(function () {
  "use strict";
  var EVERY = { fast: 2000, slow: 15000 };
  var PARTS = "#search-band, #search-index-state, #search-places, #search-fp-tiles, #search-fp-caps";
  var BUTTONS = "button[form=search-index-run], button[form=search-index-clear]";

  // Renueva las partes; «Ver las demás» de cada carpeta sigue abierto si lo estaba (swapParts trae la página tal cual)
  function renew() {
    var open = !!document.querySelector(".search-places-more[open]");
    return SW.swapParts(PARTS).then(function () {
      var more = document.querySelector(".search-places-more");
      if (open && more) more.open = true;
    });
  }

  SW.component("#search-index-state[data-index-poll]", function (box, { later }) {
    var timer = null;
    function tick() {
      if (!box.isConnected) return;
      if (document.hidden) { timer = setTimeout(tick, EVERY.slow); return; }
      renew().catch(function () { timer = setTimeout(tick, EVERY.slow); });
    }
    timer = setTimeout(tick, EVERY[box.getAttribute("data-index-poll")] || EVERY.slow);
    later(function () { clearTimeout(timer); });
  });

  // «Indexar ahora» (envía el formulario oculto #search-index-run, que jobs.js lleva a /jobs): el botón espera y
  // el bloque se renueva en seguida, ya con la tarea en marcha
  SW.component("#search-index-run", function (form, { on }) {
    on(form, "submit", function () {
      document.querySelectorAll("button[form=search-index-run]").forEach(function (b) { b.disabled = true; });
      setTimeout(function () { if (document.getElementById("search-index-state")) renew(); }, 600);
    });
  });

  // «Vaciar», ya confirmado (el modal propio lo vuelve a enviar con data-confirmed; jobs.js lo lleva a /jobs): los
  // dos botones esperan y el bloque se renueva en seguida, ya con «Vaciando…» (la ventana del trabajo dice el %)
  SW.pageOn(window, "submit", function (e) {
    var form = e.target;
    if (!form || form.id !== "search-index-clear" || form.dataset.confirmed !== "1") return;
    document.querySelectorAll(BUTTONS).forEach(function (b) { b.disabled = true; });
    setTimeout(function () { if (document.getElementById("search-index-state")) renew(); }, 600);
  }, true);
})();
