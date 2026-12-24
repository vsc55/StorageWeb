// Sistema → General (diseño G3): las muestras siguen a lo escrito antes de guardar. El nombre, en la pestaña, la barra
// lateral y el asunto de los avisos; la zona horaria, en el reloj y en cómo se ven las fechas (Intl, en el idioma de la
// página); con la zona vacía, la hora de la del sistema que trajo la página. Una zona que no existe no cambia nada: el
// servidor la rechazará al guardar.
(function () {
  "use strict";

  SW.component("#general-cards", function (root, { on, later }) {
    const name = root.querySelector("input[name=app_name]");
    const zone = root.querySelector("input[name=timezone]");
    const lang = document.documentElement.lang || undefined;

    function showName() {
      const text = (name && name.value.trim()) || root.dataset.defaultName || "";
      root.querySelectorAll("[data-app-name]").forEach((el) => { el.textContent = text; });
    }

    function offset(now, timeZone) {
      // «GMT+01:00» → «UTC+01:00» (y «GMT» solo, en UTC, → «UTC+00:00»), como lo escribe el servidor
      const part = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "longOffset" })
        .formatToParts(now).find((p) => p.type === "timeZoneName");
      const value = part ? part.value.replace("GMT", "") : "";
      return "UTC" + (value || "+00:00");
    }

    // Con el campo vacío, la del sistema: la hora que trajo la página para ella (el navegador no sabe cuál es)
    const dataNode = document.getElementById("timezone-data");
    const data = dataNode ? JSON.parse(dataNode.textContent) : null;

    function paint(parts) {
      for (const [key, value] of Object.entries(parts)) {
        const el = root.querySelector(`[data-tz-${key}]`);
        if (el) el.textContent = value;
      }
    }

    function showClock() {
      const timeZone = zone && zone.value.trim();
      if (!timeZone) {
        if (data) paint(data.system_clock);
        return;
      }
      const now = new Date();
      let parts;
      try {
        parts = {
          time: new Intl.DateTimeFormat(lang, { timeStyle: "short", timeZone }).format(now),
          date: new Intl.DateTimeFormat(lang, { dateStyle: "full", timeZone }).format(now),
          sample: new Intl.DateTimeFormat(lang, { dateStyle: "short", timeStyle: "short", timeZone }).format(now),
          offset: offset(now, timeZone),
        };
      } catch (err) {
        return;                       // aún a medio escribir: se queda lo de antes
      }
      paint(parts);
    }

    // El buscador de la zona horaria (admin/combo.js): por ciudad, país, nombre o diferencia con UTC («+01», «utc-5»),
    // cada una con su diferencia y la hora de allí ahora; sin escribir nada, sugerencias (la elegida, la del sistema,
    // UTC y las del mismo país). Elegir una escribe su nombre en el campo, como si se hubiera tecleado
    const holder = root.querySelector("[data-tz-holder]");
    if (zone && holder && data && SW.combo && !zone.disabled) {
      const texts = data.texts;
      const searchable = (s) => SW.fold(s).replace(/_/g, " ");       // «America/New_York» se busca «new york»
      // La diferencia con UTC de cada zona la calcula el navegador (Intl), y solo cuando hace falta: al enseñarla o al
      // buscar por diferencia («+01»). Calcularlas todas en el servidor cargaba las ~490 zonas en cada arranque
      const started = new Date();
      const minutesOf = (timeZone) => {
        try {
          const part = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "longOffset" })
            .formatToParts(started).find((p) => p.type === "timeZoneName");
          const m = /([+-])(\d{2}):?(\d{2})?/.exec(part ? part.value : "");
          return m ? (m[1] === "-" ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3] || 0)) : 0;
        } catch (err) {
          return null;                  // una zona que este navegador no conoce
        }
      };
      const zones = data.zones.map(([value, city, country]) => ({
        value, city, country, keys: [searchable(city), searchable(country), searchable(value)],
        get minutes() {
          if (this._minutes === undefined) this._minutes = minutesOf(value);
          return this._minutes;
        },
      }));
      const byName = new Map(zones.map((z) => [z.value, z]));
      const clockOf = new Intl.DateTimeFormat(lang, { timeStyle: "short", timeZone: "UTC" });
      const offsetText = (minutes) => {
        const abs = Math.abs(minutes);
        return "UTC" + (minutes < 0 ? "-" : "+") + String(Math.floor(abs / 60)).padStart(2, "0") + ":" + String(abs % 60).padStart(2, "0");
      };
      const side = (z) => z.minutes === null ? ""
        : offsetText(z.minutes) + " · " + clockOf.format(new Date(Date.now() + z.minutes * 60000));
      const asOffset = (query) => {
        const m = /^(?:utc|gmt)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$/i.exec(query.trim());
        return m ? (m[1] === "-" ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3] || 0)) : null;
      };
      const option = (ui, z, query) => ui.option(z.value, z.city, z.country ? z.country + " · " + z.value : z.value, "clock", query, { side: side(z) });

      SW.combo(holder, zone, {
        render(query, found, ui) {
          const q = searchable(query.trim());
          const current = byName.get(zone.value.trim());
          if (!q || current) {
            ui.section(texts.suggested);
            if (current) option(ui, current, "");
            ui.option("", texts.system, texts.system_sub, "server", "", { side: data.system });
            if (!current || current.value !== "UTC") option(ui, byName.get("UTC"), "");
            const near = current && current.country ? zones.filter((z) => z.country === current.country && z !== current) : [];
            if (near.length) {
              ui.section(texts.country);
              near.slice(0, 8).forEach((z) => option(ui, z, ""));
            }
            ui.note(texts.hint);
            return;
          }
          const offset = asOffset(query);
          const hits = [];
          for (const z of zones) {
            let score = -1;
            if (offset !== null) score = z.minutes === offset ? 0 : -1;
            else if (z.keys[0].startsWith(q)) score = 0;
            else if (z.keys[0].includes(q)) score = 1;
            else if (z.keys[1].includes(q)) score = 2;
            else if (z.keys[2].includes(q)) score = 3;
            if (score >= 0) hits.push([score, z]);
          }
          hits.sort((a, b) => a[0] - b[0] || a[1].city.localeCompare(b[1].city, lang));
          if (!hits.length) { ui.note(texts.none); return; }
          ui.section(texts.results);
          hits.slice(0, 40).forEach(([, z]) => option(ui, z, query.trim()));
          if (hits.length > 40) ui.note(texts.more.replace("%(num)s", String(hits.length - 40)));
        },
        choose(value) {
          zone.value = value;
          zone.dispatchEvent(new Event("input", { bubbles: true }));
          zone.dispatchEvent(new Event("change", { bubbles: true }));
        },
      });
    }

    if (name) on(name, "input", showName);
    if (zone) {
      on(zone, "input", showClock);
      on(zone, "change", showClock);
    }
    // Descartar o Restablecer cambian los campos sin teclear: se repinta tras el reset del formulario
    const form = root.closest("form");
    if (form) on(form, "reset", () => setTimeout(() => { showName(); showClock(); }, 0));
    on(root, "click", (event) => {
      if (event.target.closest(".js-reset-field")) setTimeout(() => { showName(); showClock(); }, 0);
    });
    const timer = setInterval(showClock, 30000);
    later(() => clearInterval(timer));
    showClock();
  });
})();
