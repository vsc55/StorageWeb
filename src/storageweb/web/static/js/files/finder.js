// La página Buscar (search.html; web/views/finder.py). Con una consulta, empieza la búsqueda en segundo plano
// (POST /search/runs) y pregunta cada poco qué lleva: los resultados van llegando, con el progreso y «Detener». Además:
// el panel de filtros (S2: cuántos hay de cada tipo, extensión, tamaño, fecha y carpeta entre lo encontrado; pulsar uno
// lo añade a la consulta), las condiciones (S5: añadir y quitar filas) y el panel del resultado elegido (S4: sus líneas
// con lo buscado). Todo lo que cambia la búsqueda escribe la consulta (q) y navega: la dirección es la búsqueda.
(function () {
  "use strict";
  const t = SW.t;
  const POLL_MS = 400;
  const FACETS_KEY = "sw.finder-facets";
  const KB = 1024, MB = 1024 * 1024, GB = 1024 * MB;
  // En el orden de los de la página (SIZE_PRESETS, DATE_PRESETS): qué entra en cada uno
  const SIZE_TEST = [(b) => b < 100 * KB, (b) => b >= 100 * KB && b <= MB, (b) => b > MB, (b) => b > 100 * MB, (b) => b > GB];
  const DAY = 86400;
  const DATE_TEST = [
    (age, ts) => new Date(ts * 1000).toDateString() === new Date().toDateString(),
    (age) => age < 7 * DAY, (age) => age < 30 * DAY, (age) => age < 365 * DAY, (age) => age > 365 * DAY];

  // --- el desplegable del historial bajo la caja de Buscar (diseño H8; _search_macros.history_menu) -----------------
  // Se abre al pulsar en la caja, al escribir o con ↓ (no al llegar a la página con el foco ya en ella), enseña las que contienen lo escrito (sin tildes ni mayúsculas: data-
  // fold) y se maneja con el teclado: ↑ ↓ eligen, Intro va a la elegida (sin elegir, busca lo escrito), Supr la quita
  // del historial y Esc cierra. Un clic en una va a su búsqueda; su X la quita.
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
      if (opt.dataset.inside) body.append("inside", "1");
      SW.fetch(menu.dataset.forget, { method: "POST", body }).then((r) => {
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
      if (e.target.closest("[data-forget]")) forget(opt);
      else go(opt.dataset.url);
    });
    on(input, "blur", close);
  });

  // --- Historial: filtrar lo que hay en la página al escribir (sin ir al servidor; sin JavaScript, ?q=) -------------
  // Se vuelve a aplicar cuando la lista se renueva (fijar, quitar, borrar: data-quiet-swap)
  function filterHistory() {
    const input = document.querySelector("[data-history-filter]");
    const list = document.getElementById("finder-history-list");
    if (!input || !list) return;
    const text = SW.fold(input.value.trim());
    let any = false;
    list.querySelectorAll("[data-fold]").forEach((item) => {
      item.hidden = !!text && !item.dataset.fold.includes(text);
      any = any || !item.hidden;
    });
    list.querySelectorAll("[data-history-group]").forEach((g) => { g.hidden = !g.querySelector("[data-fold]:not([hidden])"); });
    const none = list.querySelector("[data-history-none]");
    if (none) none.hidden = any || !text || !list.querySelector("[data-fold]");
  }
  SW.component("[data-history-filter]", function (input, { on }) {
    on(input, "input", filterHistory);
    on(input.form, "submit", (e) => { e.preventDefault(); filterHistory(); });
  });
  SW.component("#finder-history-list", function () { filterHistory(); });

  SW.component("#finder", function (root, { on, later }) {
    const cfg = JSON.parse(document.getElementById("finder-config").textContent);
    const table = root.querySelector("#finder-table");
    const tbody = table && table.tBodies[0];
    const status = root.querySelector("[data-finder-status]");
    const empty = root.querySelector("[data-finder-empty]");
    const facetsPanel = root.querySelector("[data-finder-facets-panel]");
    const facetsButton = root.querySelector("[data-finder-facets]");
    const peekEl = () => root.querySelector("[data-finder-peek]");   // SW.swap lo cambia entero al cargarse
    const advanced = root.querySelector("#finder-advanced");
    const advButton = root.querySelector("[data-finder-advanced]");
    let runId = null, timer = null, stopped = false, count = tbody ? tbody.rows.length : 0;

    // --- la búsqueda en segundo plano --------------------------------------------------------------------------------
    function progressBar(state) {
      if (!status) return;
      status.textContent = "";
      if (state.state === "running") {
        const box = SW.el("div", "finder-progress");
        box.appendChild(SW.el("span", "finder-spinner"));
        const text = SW.el("span", "finder-progress-text");
        text.appendChild(SW.el("b", null, t("Searching… %(num)s found", { num: state.count })));
        text.appendChild(document.createTextNode(" · " + t("%(folders)s folders and %(files)s files looked at",
          { folders: state.folders, files: state.files }) + (state.read ? " · " + t("%(num)s read inside", { num: state.read }) : "")
          + (state.current ? " · " + t("now in %(where)s", { where: state.current }) : "")));
        box.appendChild(text);
        const stop = SW.el("button", "btn btn-small", t("Stop"));
        stop.type = "button";
        stop.prepend(SW.icon("x", "icon-sm"));
        stop.addEventListener("click", cancel);
        box.appendChild(stop);
        status.appendChild(box);
        return;
      }
      const line = SW.el("div", "finder-done");
      line.appendChild(SW.el("span", "finder-dot" + (state.state === "failed" ? " is-bad" : state.truncated ? " is-warn" : "")));
      if (state.state === "failed") {
        line.appendChild(SW.el("b", null, t("The search failed.")));
      } else {
        line.appendChild(SW.el("b", null, t(state.count === 1 ? "%(num)s result" : "%(num)s results", { num: state.count })));
        line.appendChild(document.createTextNode(" · " + t("%(folders)s folders and %(files)s files looked at in %(seconds)s s",
          { folders: state.folders, files: state.files, seconds: state.seconds })));
        const why = { limit: t("Only the first ones are shown: refine the search."),
                      time: t("It stopped because it was taking too long: refine it or search in one folder."),
                      folders: t("It stopped after too many folders: refine it or search in one folder."),
                      stopped: t("Stopped.") }[state.reason];
        if (state.truncated && why) line.appendChild(SW.el("strong", "finder-why", " " + why));
      }
      status.appendChild(line);
    }

    function appendRows(html) {
      if (!html || !tbody) return;
      const box = document.createElement("tbody");
      box.innerHTML = html;
      Array.from(box.rows).forEach((row) => {
        tbody.appendChild(row);
        SW.wire(row);
      });
    }

    function poll() {
      if (!runId) return;
      SW.fetch(cfg.runs + "/" + encodeURIComponent(runId) + "?after=" + count).then((r) => r.json()).then((state) => {
        appendRows(state.html);
        count = state.count;
        progressBar(state);
        const going = state.state === "running";
        if (!going) runId = null;
        if (state.html || !going) facets();
        if (empty) empty.hidden = !(!going && count === 0);
        if (going && !stopped) timer = setTimeout(poll, POLL_MS);
      }).catch(() => { timer = setTimeout(poll, POLL_MS * 3); });
    }

    function start() {
      SW.fetch(cfg.runs, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ q: cfg.q, match: cfg.match, inside: cfg.inside ? "1" : "" }) })
        .then((r) => r.json().then((data) => ({ ok: r.ok, data })))
        .then(({ ok, data }) => {
          if (!ok) { SW.notify(data.error || t("The search failed."), "error"); return; }
          runId = data.id;
          progressBar({ state: "running", count: 0, folders: 0, files: 0, read: 0, current: "" });
          poll();
        });
    }

    function cancel() {
      if (!runId) return;
      stopped = true;
      const id = runId;
      SW.fetch(cfg.runs + "/" + encodeURIComponent(id) + "/cancel", { method: "POST" }).then(() => {
        stopped = false;
        poll();
      });
    }

    // --- el panel de filtros (S2) ----------------------------------------------------------------------------------
    function rows() { return tbody ? Array.from(tbody.rows) : []; }

    // Lo marcado en el panel: grupo → los valores elegidos. Filtra lo encontrado en el momento (sin volver a buscar):
    // dentro de un grupo vale cualquiera de los marcados; entre grupos, se tienen que cumplir todos
    const picked = new Map();

    function facetGroups(all) {
      const now = Date.now() / 1000;
      const by = (fn) => all.reduce((acc, r) => { const k = fn(r); if (k) acc[k] = (acc[k] || 0) + 1; return acc; }, {});
      const top = (obj, n) => Object.entries(obj).sort((a, b) => b[1] - a[1]).slice(0, n);
      const kinds = by((r) => r.dataset.kind), exts = by((r) => r.dataset.kind !== "folder" && r.dataset.ext);
      const places = by((r) => r.dataset.place);
      const count = (test) => all.filter(test).length;
      const isFile = (r) => r.dataset.kind !== "folder";
      return [
        { key: "kind", title: t("Type"), entries: Object.entries(cfg.kinds).map(([k, v]) =>
          ({ value: k, label: v.label, test: (r) => r.dataset.kind === k })) },
        { key: "ext", title: t("Extension"), entries: top(exts, 10).map(([ext]) =>
          ({ value: ext, label: "." + ext, test: (r) => isFile(r) && r.dataset.ext === ext })) },
        { key: "size", title: t("Size"), entries: cfg.sizes.map((s, i) =>
          ({ value: String(i), label: s.label, test: (r) => isFile(r) && SIZE_TEST[i](Number(r.dataset.bytes || 0)) })) },
        { key: "date", title: t("Modified"), entries: cfg.dates.map((d, i) =>
          ({ value: String(i), label: d.label, test: (r) => !!r.dataset.ts && DATE_TEST[i](now - Number(r.dataset.ts), Number(r.dataset.ts)) })) },
        { key: "place", title: t("Where"), entries: top(places, 8).map(([p]) =>
          ({ value: p, label: p, test: (r) => r.dataset.place === p })) },
        { key: "trash", title: t("Trash"), entries: [
          { value: "0", label: t("Not in the trash"), test: (r) => r.dataset.trash === "0" },
          { value: "1", label: t("In the trash"), test: (r) => r.dataset.trash === "1" }] },
      ].map((g) => ({ ...g, entries: g.entries.map((e) => ({ ...e, count: count(e.test) }))
        .filter((e) => e.count > 0 || (picked.get(g.key) || new Set()).has(e.value)) }));
    }

    function applyFacets() {
      const all = rows();
      const groups = facetGroups(all);
      let shown = 0;
      all.forEach((row) => {
        const ok = groups.every((g) => {
          const chosen = picked.get(g.key);
          return !chosen || !chosen.size || g.entries.some((e) => chosen.has(e.value) && e.test(row));
        });
        row.hidden = !ok;
        if (ok) shown += 1;
      });
      const note = facetsPanel && facetsPanel.querySelector("[data-facets-shown]");
      if (note) note.textContent = shown === all.length ? t("among what was found")
        : t("%(shown)s of %(total)s shown", { shown, total: all.length });
      const clear = facetsPanel && facetsPanel.querySelector("[data-facets-clear]");
      if (clear) clear.hidden = !Array.from(picked.values()).some((s) => s.size);
    }

    function facets() {
      if (!facetsPanel || facetsPanel.hidden) { applyFacets(); return; }
      const groups = facetGroups(rows());
      facetsPanel.textContent = "";
      const head = SW.el("div", "finder-facets-head");
      head.appendChild(SW.el("b", null, t("Filters")));
      const note = SW.el("span", "muted small");
      note.setAttribute("data-facets-shown", "");
      head.appendChild(note);
      facetsPanel.appendChild(head);
      const clear = SW.el("button", "btn btn-ghost btn-small finder-facets-clear", t("Clear the marks"));
      clear.type = "button";
      clear.setAttribute("data-facets-clear", "");
      clear.addEventListener("click", () => { picked.clear(); facets(); });
      facetsPanel.appendChild(clear);
      if (!rows().length) {                       // sin resultados (aún, o ninguno): nada que marcar, y se dice
        facetsPanel.appendChild(SW.el("p", "muted small finder-facets-empty",
          runId ? t("The filters appear as results come in.") : t("Nothing to filter: nothing was found.")));
      }
      groups.forEach((g) => {
        if (!g.entries.length) return;
        const box = SW.el("fieldset", "finder-facet");
        box.appendChild(SW.el("legend", null, g.title));
        g.entries.forEach((e) => {
          const label = SW.el("label", "finder-facet-item");
          const box2 = document.createElement("input");
          box2.type = "checkbox";
          box2.checked = (picked.get(g.key) || new Set()).has(e.value);
          box2.addEventListener("change", () => {
            if (!picked.has(g.key)) picked.set(g.key, new Set());
            picked.get(g.key)[box2.checked ? "add" : "delete"](e.value);
            applyFacets();
          });
          label.appendChild(box2);
          label.appendChild(SW.el("span", "finder-facet-label", e.label));
          label.appendChild(SW.el("span", "finder-facet-count", String(e.count)));
          box.appendChild(label);
        });
        facetsPanel.appendChild(box);
      });
      applyFacets();
    }

    function showFacets(on) {
      if (!facetsPanel || !facetsButton) return;
      facetsPanel.hidden = !on;
      facetsButton.setAttribute("aria-pressed", on ? "true" : "false");
      root.querySelector("[data-finder-layout]").classList.toggle("has-facets", on);
      SW.store(FACETS_KEY, on ? "1" : null);
      if (!on) picked.clear();
      facets();
    }

    if (facetsButton && facetsPanel) {
      on(facetsButton, "click", () => showFacets(facetsPanel.hidden));
      if (SW.store(FACETS_KEY) === "1") showFacets(true);
    }

    // --- las condiciones (S5) --------------------------------------------------------------------------------------
    const PLACEHOLDERS = { name: t("part of the name"), content: t("a word or a phrase"), ext: "pdf, docx",
                           kind: t("document, image…"), size: ">1MB, 1-5MB", modified: "<7d, 2026-11", in: t("Folder/subfolder") };
    function wireConditions() {
      if (!advanced) return;
      const list = advanced.querySelector("[data-finder-conds]");
      const refresh = () => {
        const all = list.querySelectorAll(".finder-cond");
        all.forEach((row) => {
          row.querySelector("[data-finder-remove]").hidden = all.length < 2;
          const field = row.querySelector("select[name=c_field]").value;
          row.querySelector("input[name=c_value]").placeholder = PLACEHOLDERS[field] || "";
        });
      };
      const addButton = advanced.querySelector("[data-finder-add-cond]");
      addButton.hidden = false;
      on(addButton, "click", () => {
        const rowsNow = list.querySelectorAll(".finder-cond");
        const copy = rowsNow[rowsNow.length - 1].cloneNode(true);
        copy.querySelector("input[name=c_value]").value = "";
        copy.querySelector("select[name=c_not]").value = "0";
        list.appendChild(copy);
        refresh();
        copy.querySelector("input[name=c_value]").focus();
      });
      on(list, "click", (e) => {
        const remove = e.target.closest("[data-finder-remove]");
        if (!remove) return;
        remove.closest(".finder-cond").remove();
        refresh();
      });
      on(list, "change", (e) => { if (e.target.name === "c_field") refresh(); });
      refresh();
    }
    wireConditions();
    if (advButton && advanced) {
      on(advButton, "click", () => {
        advanced.hidden = !advanced.hidden;
        advButton.setAttribute("aria-expanded", advanced.hidden ? "false" : "true");
        if (!advanced.hidden) advanced.querySelector("input[name=c_value]").focus();
      });
    }

    // --- el panel del resultado (S4) -------------------------------------------------------------------------------
    let peekSeq = 0;
    function select(row) {
      const peek = peekEl();
      if (!peek || !row) return;
      rows().forEach((r) => r.classList.toggle("is-selected", r === row));
      const args = new URLSearchParams({ q: cfg.q });
      if (cfg.match === "any") args.set("match", "any");
      if (cfg.inside) args.set("inside", "1");
      if (row.dataset.uid) args.set("uid", row.dataset.uid);
      else { args.set("root", row.dataset.root); args.set("path", row.dataset.path); }
      const mine = ++peekSeq;
      root.querySelector("[data-finder-layout]").classList.add("has-peek");
      peek.hidden = false;
      peek.setAttribute("aria-busy", "true");
      SW.fetch(cfg.peek + "?" + args.toString(), { headers: { Accept: "text/html" } }).then((r) => r.text()).then((html) => {
        if (mine !== peekSeq) return;
        const current = peekEl();
        const fresh = current.cloneNode(false);
        fresh.innerHTML = html;
        fresh.hidden = false;
        fresh.removeAttribute("aria-busy");
        SW.swap(current, fresh);
      });
    }
    function closePeek() {
      const panel = peekEl();
      if (!panel) return;
      panel.hidden = true;
      root.querySelector("[data-finder-layout]").classList.remove("has-peek");
      rows().forEach((r) => r.classList.remove("is-selected"));
    }
    if (tbody) {
      on(tbody, "click", (e) => {
        if (e.target.closest("a, button")) return;           // los enlaces llevan a su sitio
        const row = e.target.closest("tr.finder-row");
        if (row) select(row);
      });
      on(tbody, "keydown", (e) => {
        const row = e.target.closest("tr.finder-row");
        if (!row) return;
        if (e.key === "Enter") { e.preventDefault(); select(row); }
        else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const next = e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
          if (next) { next.focus(); if (root.querySelector("[data-finder-layout]").classList.contains("has-peek")) select(next); }
        }
      });
    }
    on(root, "click", (e) => { if (e.target.closest("[data-finder-peek-close]")) closePeek(); });

    // --- empezar -----------------------------------------------------------------------------------------------------
    if (!cfg.empty && !cfg.duplicates && tbody && !tbody.rows.length && status && !status.textContent.trim()) start();
    else if (tbody && tbody.rows.length) facets();
    later(() => {                     // al salir de la página, la búsqueda que siga en marcha se para
      clearTimeout(timer);
      if (runId) SW.fetch(cfg.runs + "/" + encodeURIComponent(runId) + "/cancel", { method: "POST" });
    });
  });
})();
