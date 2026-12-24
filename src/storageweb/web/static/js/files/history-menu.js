// El desplegable del historial de búsquedas bajo una caja de buscar (_search_macros.history_menu): la de la página
// Buscar (diseño H8) y la del Inicio. Va dentro del formulario de la caja (su campo «q»); sin JavaScript no sale.
(function () {
  "use strict";
  // Se abre al pulsar en la caja, al escribir o con ↓ (no al llegar a la página con el foco ya en ella), enseña las
  // que contienen lo escrito (sin tildes ni mayúsculas: data-fold) y se maneja con el teclado: ↑ ↓ eligen, Intro va a
  // la elegida (sin elegir, busca lo escrito), Supr la quita del historial y Esc cierra. Un clic en una va a su
  // búsqueda (no hay botón de quitar en la línea: Supr, o la pestaña Historial). Es un componente: se prepara también
  // en lo que llega sin recargar.
  SW.component("[data-finder-history-menu]", function (menu, { on }) {
    const form = menu.closest("form");
    const input = form && form.elements.q;
    if (!input) return;
    let active = -1, typed = false;
    const options = () => Array.from(menu.querySelectorAll(".finder-history-opt"));
    const shown = () => options().filter((o) => !o.hidden);
    function mark(i) {
      const list = shown();
      active = list.length ? Math.max(-1, Math.min(i, list.length - 1)) : -1;
      options().forEach((o) => o.setAttribute("aria-selected", "false"));
      if (active >= 0) {
        list[active].setAttribute("aria-selected", "true");
        list[active].scrollIntoView({ block: "nearest" });
        input.setAttribute("aria-activedescendant", list[active].id);
      } else input.removeAttribute("aria-activedescendant");
    }
    function filter() {
      // Con la consulta de la página escrita tal cual (al llegar), todas; al escribir, las que la contienen
      const text = typed ? SW.fold(input.value.trim()) : "";
      options().forEach((o) => { o.hidden = !!text && !o.dataset.fold.includes(text); });
      mark(-1);
    }
    function open() {
      filter();
      const any = shown().length > 0;
      menu.hidden = !any;
      input.setAttribute("aria-expanded", any ? "true" : "false");
    }
    function close() {
      menu.hidden = true;
      input.setAttribute("aria-expanded", "false");
      mark(-1);
    }
    function forget(opt) {
      const body = new FormData();
      body.append("q", opt.dataset.q);
      body.append("match", opt.dataset.match);
      if (opt.dataset.searchContent) body.append("search_content", "1");
      SW.fetch(menu.dataset.forgetUrl, { method: "POST", body }).then((r) => {
        if (!r.ok) return;
        opt.remove();
        if (!options().length) { close(); input.removeAttribute("role"); menu.remove(); return; }
        if (!shown().length) close(); else mark(Math.min(active, shown().length - 1));
      });
    }
    const go = (url) => (SW.nav ? SW.nav.go(url) : location.assign(url));
    on(input, "click", () => { if (menu.hidden) open(); });
    on(input, "input", () => { typed = true; open(); });
    on(input, "keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (menu.hidden) { open(); if (menu.hidden) return; }
        e.preventDefault();
        mark(active + (e.key === "ArrowDown" ? 1 : -1));
      } else if (e.key === "Enter" && !menu.hidden && active >= 0) {
        e.preventDefault();
        go(shown()[active].dataset.url);
      } else if (e.key === "Delete" && !menu.hidden && active >= 0) {
        e.preventDefault();
        forget(shown()[active]);
      } else if (e.key === "Escape" && !menu.hidden) {
        e.preventDefault();
        close();
      }
    });
    on(menu, "mousedown", (e) => e.preventDefault());       // la caja no pierde el foco al pulsar dentro
    on(menu, "click", (e) => {
      const opt = e.target.closest(".finder-history-opt");
      if (!opt) return;
      e.preventDefault();
      go(opt.dataset.url);
    });
    on(input, "blur", close);
  });
})();
