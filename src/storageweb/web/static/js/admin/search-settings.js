// Sistema → Buscador (admin/settings/search.html):
// - «Detalles» despliega la tabla del índice por carpeta. Sin JavaScript la tabla se ve siempre; con él, empieza
//   plegada y el botón la abre y la cierra (y lo recuerda en este navegador).
// - El bloque del índice (#search-index-state) se renueva solo (SW.swapParts: el resto de la página, con lo que se
//   esté escribiendo, no se toca): cada 2 s mientras indexa (data-index-poll="fast"), cada 15 s con el motor de índice
//   para enterarse de cuándo empieza la tarea programada (slow); solo con la pestaña a la vista. «Actualizar ahora»
//   se desactiva al pulsarlo y la vuelta siguiente llega enseguida. Con él se renuevan las cifras de «Huellas y
//   duplicados» y la tabla de lo que da cada carpeta (PARTS); su tarjeta de ajustes no, que lleva lo que se escribe.
// Componentes: lo renovado se vuelve a preparar solo.
(function () {
  "use strict";
  var KEY = "sw.search-index-details";
  var EVERY = { fast: 2000, slow: 15000 };
  var PARTS = "#search-index-state, #search-fp-tiles, #search-fp-caps";
  var BUTTONS = "button[form=search-index-run], button[form=search-index-clear]";

  SW.component("[data-search-details]", function (button, { on }) {
    var table = document.getElementById(button.getAttribute("aria-controls"));
    if (!table) return;
    function show(open) {
      table.hidden = !open;
      button.setAttribute("aria-expanded", open ? "true" : "false");
      button.classList.toggle("is-open", open);
    }
    button.hidden = false;
    show(SW.store(KEY) === "1");
    on(button, "click", function () {
      var open = table.hidden;
      show(open);
      SW.store(KEY, open ? "1" : null);
    });
  });

  SW.component("#search-index-state[data-index-poll]", function (box, { later }) {
    var timer = null;
    function tick() {
      if (!box.isConnected) return;
      if (document.hidden) { timer = setTimeout(tick, EVERY.slow); return; }
      SW.swapParts(PARTS).catch(function () { timer = setTimeout(tick, EVERY.slow); });
    }
    timer = setTimeout(tick, EVERY[box.getAttribute("data-index-poll")] || EVERY.slow);
    later(function () { clearTimeout(timer); });
  });

  // «Actualizar ahora» (envía el formulario oculto #search-index-run, que jobs.js lleva a /jobs): el botón espera y
  // el bloque se renueva en seguida, ya con la tarea en marcha
  SW.component("#search-index-run", function (form, { on }) {
    on(form, "submit", function () {
      document.querySelectorAll("button[form=search-index-run]").forEach(function (b) { b.disabled = true; });
      setTimeout(function () { if (document.getElementById("search-index-state")) SW.swapParts(PARTS); }, 600);
    });
  });

  // «Vaciar», ya confirmado (el modal propio lo vuelve a enviar con data-confirmed; jobs.js lo lleva a /jobs): los
  // dos botones esperan y el bloque se renueva en seguida, ya con «Vaciando…» (la ventana del trabajo dice el %)
  SW.pageOn(window, "submit", function (e) {
    var form = e.target;
    if (!form || form.id !== "search-index-clear" || form.dataset.confirmed !== "1") return;
    document.querySelectorAll(BUTTONS).forEach(function (b) { b.disabled = true; });
    setTimeout(function () { if (document.getElementById("search-index-state")) SW.swapParts(PARTS); }, 600);
  }, true);
})();
