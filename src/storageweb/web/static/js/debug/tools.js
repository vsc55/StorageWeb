// Panel de desarrollo: las herramientas del servidor — ver como, recargar el CSS, copiar como curl, el correo de
// prueba, simular, proxies inversos, lo que corre por detrás, cachés, planes de las consultas, la consola SQL, el
// perfil de una carga, comparar con la anterior y los errores del servidor.
(function () {
  "use strict";
  var SW = window.SW || (window.SW = {});
  var D = SW.debugParts;
  if (!D || !D.info) return;                         // sin el núcleo (debug.js) preparado: nada

  // ------------------------------------------------------------------ ver como
  function viewTab() {
    var box = D.el("div", "sw-dev-blocks");
    function buttons(list) { return list.map(function (b) { return D.button(b.label, b.go, b.on ? "is-on" : null); }); }
    var theme = document.documentElement.getAttribute("data-theme");
    var THEMES = { light: "Claro", dark: "Oscuro", system: "Del sistema" };
    box.appendChild(D.block("Tema", THEMES[theme] || theme, false, "Solo esta página, sin guardar.", [buttons(["light", "dark", "system"].map(function (code) {
      return { label: THEMES[code], on: theme === code, go: function () { document.documentElement.setAttribute("data-theme", code); D.renderPanel(); } };
    }))]));
    function lang(code) {
      var url = new URL(location.href);
      url.searchParams.set("_lang", code);
      location.href = url.toString();
    }
    var forced = D.server().view_as_lang;
    var LANGS = { es: "Español", en: "English", pseudo: "Pseudo-idioma" };
    box.appendChild(D.block("Idioma", forced ? LANGS[forced] || forced : "El de siempre", !!forced,
      "Se recuerda hasta quitarlo. El pseudo-idioma alarga los textos y marca los que no están traducidos.", [buttons([
        { label: "Español", on: forced === "es", go: function () { lang("es"); } },
        { label: "English", on: forced === "en", go: function () { lang("en"); } },
        { label: "Pseudo-idioma", on: forced === "pseudo", go: function () { lang("pseudo"); } },
        { label: "El de siempre", on: !forced, go: function () { lang("off"); } },
      ])]));
    box.appendChild(peopleBox());
    function sized(w, h) { return function () { window.open(location.href, "sw-dev-" + w, "width=" + w + ",height=" + h); }; }
    box.appendChild(D.block("Ancho", "", false, "Esta página en una ventana aparte, de ese tamaño.", [buttons([
      { label: "Móvil 390×844", go: sized(390, 844) }, { label: "Tablet 820×1180", go: sized(820, 1180) },
      { label: "Portátil 1280×800", go: sized(1280, 800) },
    ])]));
    return box;
  }

  // ------------------------------------------------------------------ recargar el CSS sin recargar la página
  // Cada hoja se cambia por una nueva (con «?_v=»); la vieja se quita cuando llega la nueva, sin parpadeo. Si se pide
  // otra vez antes de que lleguen (a mano y «en vivo» a la vez), se cambia la última pedida de cada una, no las dos
  function reloadCss() {
    var n = 0;
    Array.prototype.forEach.call(document.querySelectorAll('link[rel="stylesheet"]:not([data-sw-old])'), function (link) {
      var url;
      try { url = new URL(link.href); } catch (e) { return; }
      if (url.origin !== location.origin) return;
      url.searchParams.set("_v", String(Date.now()));
      var fresh = link.cloneNode();
      fresh.removeAttribute("data-sw-old");
      fresh.href = url.toString();
      link.setAttribute("data-sw-old", "");
      var old = link;
      fresh.onload = fresh.onerror = function () {
        // se va la vieja y, si llegó otra antes que esta, también las que esta vino a cambiar
        old.remove();
        var prev = fresh.previousElementSibling;
        while (prev && prev.matches && prev.matches("link[data-sw-old]") && prev.href.split("?")[0] === fresh.href.split("?")[0]) {
          var gone = prev;
          prev = prev.previousElementSibling;
          gone.remove();
        }
      };
      link.after(fresh);
      n += 1;
    });
    console.log("%c↻ CSS%c " + n + " hojas recargadas", "color:#12b76a;" + D.BOLD, "");
    return n;
  }

  // ------------------------------------------------------------------ copiar como curl
  function shell(text) { return "'" + String(text).replace(/'/g, "'\\''") + "'"; }
  function curlOf(method, url, headers, body) {
    var parts = ["curl", "-X", (method || "GET").toUpperCase(), shell(location.origin + url)];
    // La sesión es una cookie HttpOnly: no la ve el JavaScript. Cópiala de las herramientas del navegador
    parts.push("-b", shell("session=$SESSION"));
    Object.keys(headers || {}).forEach(function (k) { parts.push("-H", shell(k + ": " + headers[k])); });
    if (body instanceof FormData) {
      body.forEach(function (v, k) { parts.push("-F", shell(k + "=" + (typeof v === "string" ? v : "@" + (v.name || "archivo")))); });
    } else if (body !== undefined && body !== null && body !== "") {
      parts.push("--data-raw", shell(String(body)));
    }
    return parts.join(" ");
  }
  function headersOf(init) {
    var out = {};
    var h = init && init.headers;
    if (!h) return out;
    if (typeof h.forEach === "function" && !(h instanceof Array)) h.forEach(function (v, k) { out[k] = v; });
    else Object.keys(h).forEach(function (k) { out[k] = h[k]; });
    return out;
  }

  // ------------------------------------------------------------------ correo de prueba (lo que se habría enviado)
  D.outbox = { capture: true, messages: [] };
  function loadOutbox() {
    D.devGet("/_dev/outbox").then(function (data) { D.outbox = data; D.renderPanel(); }).catch(function () { /* nada */ });
  }
  function outboxTab() {
    var box = D.el("div");
    var grid = D.el("div", "sw-dev-blocks");
    grid.appendChild(D.block("Correo de prueba", D.outbox.capture ? "Activado: no sale nada" : "Apagado: se envía de verdad", !D.outbox.capture,
      "Con él, las notificaciones no salen del equipo: aquí se ve cómo quedaría cada una (correo, Microsoft 365, Teams, Telegram, webhook).", [
        [D.button(D.outbox.capture ? "Apagar (enviar de verdad)" : "Activar", function () {
          D.devPost("/_dev/outbox/capture", { on: !D.outbox.capture }).then(loadOutbox);
        }, D.outbox.capture ? "is-on" : null),
         D.button("Actualizar", loadOutbox),
         D.button("Vaciar", function () { D.devPost("/_dev/outbox/clear").then(loadOutbox); })],
        [D.sampleBar()]]));
    box.appendChild(grid);
    if (!D.outbox.messages.length) { box.appendChild(D.el("p", "sw-dev-empty", "Nada todavía.")); return box; }
    D.outbox.messages.slice().reverse().forEach(function (m) {
      var d = D.el("details", "sw-dev-req");
      d.appendChild(D.el("summary", null, m.at + "  " + m.channel + "  " + ((m.to || []).join(", ") || "—") + (m.subject ? "  ·  " + m.subject : "")));
      var inner = D.el("div", "sw-dev-req-body");
      if (m.has_html) inner.appendChild(D.button("Ver el correo", function () { window.open("/_dev/outbox/" + m.id, "sw-dev-mail-" + m.id); }));
      if (m.text) inner.appendChild(D.el("pre", "sw-dev-pre", m.text));
      (m.texts || []).forEach(function (t) { inner.appendChild(D.el("pre", "sw-dev-pre", t)); });
      if (m.silent !== undefined) inner.appendChild(D.el("p", "sw-dev-note", (m.silent ? "sin sonido" : "con sonido") + (m.thread ? " · tema " + m.thread : "")));
      if (m.card) inner.appendChild(D.el("pre", "sw-dev-pre", JSON.stringify(m.card, null, 2)));
      if (m.payload) inner.appendChild(D.el("pre", "sw-dev-pre", JSON.stringify(m.payload, null, 2)));
      d.appendChild(inner);
      box.appendChild(d);
    });
    return box;
  }

  // ------------------------------------------------------------------ simular: lentitud, fallos y el reloj
  // Un bloque por simulación (D.block, en la rejilla .sw-dev-blocks)
  var simBlock = function () { return D.block.apply(null, arguments); };
  function simulateTab() {
    var box = D.el("div", "sw-dev-blocks"), dev = D.devState(), sim = dev.simulate || {};
    function arm(body) { D.devPost("/_dev/simulate", body).then(function (d) { D.info.server.dev.simulate = d.simulate; D.pill(); D.renderPanel(); }); }
    // Peticiones lentas o que fallan (/_dev/simulate): las siguientes del servidor, no las del panel
    box.appendChild(simBlock("Peticiones lentas o con error",
      sim.times ? "Pendiente: " + sim.times + (sim.delay_ms ? " · +" + sim.delay_ms + " ms" : "") + (sim.status ? " · error " + sim.status : "") : "Nada simulado",
      !!sim.times, "Las siguientes peticiones al servidor (no las de este panel) tardan más o contestan con un error.", [
        [D.button("+3 s a la siguiente", function () { arm({ delay_ms: 3000, times: 1 }); }),
         D.button("+3 s a las 5 siguientes", function () { arm({ delay_ms: 3000, times: 5 }); })],
        [500, 503, 404, 403, 409].map(function (status) {
          return D.button(status + " en la siguiente", function () { arm({ status: status, times: 1 }); });
        }).concat([D.button("Quitar", function () { arm({ times: 0 }); })])]));
    // El reloj de la aplicación (/_dev/clock: clock.set_offset)
    function clock(days) {
      D.devPost("/_dev/clock", { days: days }).then(function (d) { D.info.server.dev.clock_days = d.days; D.pill(); D.renderPanel(); });
    }
    box.appendChild(simBlock("Reloj de la aplicación", dev.clock_days ? "Adelantado " + dev.clock_days + " días" : "Hora real",
      !!dev.clock_days, "Adelántalo para ver lo que caduca (sesiones, enlaces, códigos). Solo este servidor de desarrollo; recarga la página para verlo.", [
        [1, 7, 30, 90, 365].map(function (days) {
          return D.button("+" + days + " d", function () { clock((dev.clock_days || 0) + days); });
        }).concat([D.button("Hora real", function () { clock(0); }, !dev.clock_days ? "is-on" : null)])]));
    // Vulnerabilidades (CVE) inventadas en varias bibliotecas (/_dev/advisories): en las comprobaciones siguientes y,
    // al momento, en el último resultado (Seguridad → Vulnerabilidades, el Resumen, el modal al acabar)
    var adv = dev.advisories || {};
    function advSim(body) {
      D.devPost("/_dev/advisories", body).then(function (d) { D.info.server.dev.advisories = d.advisories; D.pill(); D.renderPanel(); });
    }
    box.appendChild(simBlock("Vulnerabilidades y versiones nuevas",
      adv.on && adv.applied ? "En las comprobaciones y en el último resultado" : adv.on ? "En las comprobaciones" : adv.applied ? "En el último resultado" : "Nada simulado",
      !!(adv.on || adv.applied), "Una crítica, dos altas, una moderada y una baja (con su CVE) y versiones nuevas en otras cuatro bibliotecas. Recarga Seguridad → Vulnerabilidades para verlas.", [
        [D.button("En las comprobaciones", function () { advSim({ on: !adv.on }); }, adv.on ? "is-on" : null),
         D.button("Ya, en el último resultado", function () { advSim({ apply: true }); }, adv.applied ? "is-on" : null),
         D.button("Quitarlas", function () { advSim({ on: false, apply: false }); })]]));
    // PAM simulado (/_dev/pam, providers/pam.simulate): disponible aunque el servidor sea Windows, con cuentas de
    // ejemplo, para ver su pestaña, «Probar una cuenta» y entrar con ellas. Sigue al reiniciar; al apagarlo, PAM se apaga
    box.appendChild(simBlock("PAM (cuentas del sistema)", dev.pam ? "Simulado" : "Apagado", !!dev.pam,
      "Cuentas de ejemplo, contraseña «demo»: juan (users, developers), admin (users, wheel, sudo) e invitado (guests). Sigue tras reiniciar; la página se recarga sola al cambiarlo.", [
        [D.button(dev.pam ? "Apagar" : "Simular", function () {
          D.devPost("/_dev/pam", { on: !dev.pam }).then(function (d) {
            if (d.error) { console.warn("[dev] PAM: " + d.error); return; }
            D.info.server.dev.pam = d.on; D.pill(); D.renderPanel();
            // La página se pone al día sola (lo de PAM cambia en Inicio de sesión, la entrada, las alertas): recarga
            // suave si la página la tiene (softnav), y si no, normal
            if (SW.nav && SW.nav.reload && document.querySelector(".app-main[data-soft]")) SW.nav.reload(); else location.reload();
          });
        }, dev.pam ? "is-on" : null)]]));
    return box;
  }

  // ------------------------------------------------------------------ proxies inversos simulados (/_dev/proxy)
  // Cada petición del propio equipo llega como si pasara por estos proxies (devtools._ProxySim): para probar Red y
  // HTTPS → Comprobar, la IP real del usuario y los bloqueos sin montar un nginx. «proxyDraft» es lo que se edita;
  // se manda con «Aplicar»
  D.proxyState = null;
  var proxyDraft = null;
  var proxyError = "";
  var PROXY_PRESETS = [
    { label: "nginx en este equipo", proxies: [{ name: "nginx", ip: "127.0.0.1" }] },
    { label: "CDN + nginx", proxies: [{ name: "CDN", ip: "198.51.100.20" }, { name: "nginx", ip: "127.0.0.1" }] },
    { label: "Docker + Traefik", proxies: [{ name: "Traefik", ip: "172.18.0.2" }] },
    { label: "Balanceador + nginx", proxies: [{ name: "balanceador", ip: "10.0.0.5" }, { name: "nginx", ip: "127.0.0.1" }] },
    { label: "Proxy en otra red (no es de confianza)", proxies: [{ name: "proxy externo", ip: "192.0.2.10" }] },
  ];
  function proxyCopy(state) {
    return { on: !!state.on, client: state.client, spoof: state.spoof || "", https: !!state.https, behind: !!state.behind,
             proxies: (state.proxies || []).map(function (p) { return { name: p.name, ip: p.ip }; }) };
  }
  function proxyApply(body) {
    D.devPost("/_dev/proxy", body).then(function (d) {
      D.proxyState = d;
      proxyError = d.error || "";
      if (!d.error) proxyDraft = proxyCopy(d);
      if (D.info.server.dev) D.info.server.dev.proxy = { on: d.on, count: (d.proxies || []).length, behind: d.behind };
      D.pill();
      D.renderPanel();
      // La página, con la simulación nueva (o sin ella), sin pulsar F5: navegación suave si la página la tiene (el
      // panel sigue abierto); si no, una recarga normal. Con un error (una IP que no vale), no: se queda y lo dice
      if (d.error) return;
      if (SW.nav && SW.nav.reload && document.querySelector(".app-main[data-soft]")) SW.nav.reload();
      else location.reload();
    });
  }
  // Lo que llevará cada petición con el borrador (como _proxy_headers en el servidor)
  function proxyPreview(d) {
    var hops = d.proxies.length;
    if (!hops) return {};
    var forwarded = (d.spoof ? [d.spoof] : []).concat([d.client]).concat(d.proxies.slice(0, -1).map(function (p) { return p.ip; }));
    var repeat = function (value) { return new Array(hops).fill(value).join(", "); };
    return { "Conecta (REMOTE_ADDR)": d.proxies[hops - 1].ip, "X-Forwarded-For": forwarded.join(", "),
             "X-Forwarded-Proto": repeat(d.https ? "https" : location.protocol.replace(":", "")), "X-Forwarded-Host": repeat(location.host) };
  }
  function proxyField(value, key, onInput, placeholder) {
    var input = D.el("input", "sw-dev-input");
    input.value = value || "";
    input.placeholder = placeholder || "";
    input.dataset.focusKey = "proxy:" + key;
    input.addEventListener("input", function () { onInput(input.value.trim()); });
    return input;
  }
  function proxyCheck(label, checked, onChange, title) {
    var box = D.el("label", "sw-dev-check");
    var input = D.el("input");
    input.type = "checkbox";
    input.checked = !!checked;
    input.addEventListener("change", function () { onChange(input.checked); D.renderPanel(); });
    box.appendChild(input);
    box.appendChild(document.createTextNode(" " + label));
    if (title) box.title = title;
    return box;
  }
  function proxyTab() {
    var box = D.el("div");
    if (!D.proxyState) {
      D.devGet("/_dev/proxy").then(function (d) { D.proxyState = d; proxyDraft = proxyCopy(d); D.renderPanel(); });
      box.appendChild(D.el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    var s = D.proxyState, d = proxyDraft;
    box.className = "sw-dev-blocks";
    // La simulación: si está puesta, aplicar o quitarla
    box.appendChild(D.block("Simulación", s.on ? "Simulando " + s.proxies.length + " proxy(s)" + (s.behind ? " · behind_proxy" : "") : "Sin simular", !!s.on,
      "Cada petición de esta pestaña del navegador (no las del panel ni los ficheros) llega como si pasara por estos proxies. " +
      "La aplicación tiene ahora " + s.hops + " proxy(s) encadenado(s) y " + (s.trusted || []).length + " red(es) de confianza (Red y HTTPS → Proxy y HTTPS)." +
      (s.on ? " Recarga la página para verlo; con la IP de usuario que pongas pueden saltar los bloqueos por intentos fallidos." : ""), [
        [D.button(s.on ? "Aplicar los cambios" : "Simular", function () { d.on = true; proxyApply(d); }, "is-on"),
         s.on ? D.button("Quitar la simulación", function () { var off = proxyCopy(d); off.on = false; proxyApply(off); }) : null,
         D.button("Ver Red y HTTPS → Comprobar", function () { location.href = "/admin/settings/network"; })],
        proxyError ? [D.el("span", "sw-dev-note sw-dev-warn", proxyError)] : null].filter(Boolean)));
    // Un punto de partida
    box.appendChild(D.block("Escenario", "", false, "Un punto de partida; luego cambia lo que quieras abajo.", [PROXY_PRESETS.map(function (preset) {
      return D.button(preset.label, function () {
        d.proxies = preset.proxies.map(function (p) { return { name: p.name, ip: p.ip }; });
        d.on = true;
        D.renderPanel();
      });
    })]));
    // La cadena: el usuario y los proxies, de fuera hacia dentro (el último conecta con StorageWeb)
    var chain = [[D.el("span", "sw-dev-label", "Usuario (su IP)"), proxyField(d.client, "client", function (v) { d.client = v; }, "203.0.113.50")]];
    d.proxies.forEach(function (p, i) {
      chain.push([D.el("span", "sw-dev-label", (i + 1) + (i === d.proxies.length - 1 ? " · conecta" : "")),
                  proxyField(p.name, "name" + i, function (v) { p.name = v; }, "nombre"),
                  proxyField(p.ip, "ip" + i, function (v) { p.ip = v; }, "IP"),
                  i > 0 ? D.button("↑", function () { d.proxies.splice(i - 1, 0, d.proxies.splice(i, 1)[0]); D.renderPanel(); }) : null,
                  D.button("Quitar", function () { d.proxies.splice(i, 1); D.renderPanel(); })]);
    });
    chain.push([D.button("+ Añadir un proxy delante", function () { d.proxies.unshift({ name: "proxy " + (d.proxies.length + 1), ip: "10.0.0." + (d.proxies.length + 5) }); D.renderPanel(); }),
                D.button("+ Añadir uno detrás", function () { d.proxies.push({ name: "proxy " + (d.proxies.length + 1), ip: "127.0.0.1" }); D.renderPanel(); })]);
    box.appendChild(D.block("Cadena", d.proxies.length + " proxy(s)", false, "De fuera hacia dentro: el último es el que conecta con StorageWeb.", chain));
    // Opciones: cabeceras falsas, HTTPS, behind_proxy
    var options = [[proxyCheck("El navegador manda una X-Forwarded-For falsa", !!d.spoof,
      function (on) { d.spoof = on ? "1.2.3.4" : ""; }, "Lo que haría alguien que intenta hacerse pasar por otra IP: va delante de todo"),
      d.spoof ? proxyField(d.spoof, "spoof", function (v) { d.spoof = v; }, "1.2.3.4") : null],
      [proxyCheck("Llegan como HTTPS", d.https, function (on) { d.https = on; },
        "X-Forwarded-Proto: https. Ojo: las direcciones que genere la aplicación irán a https:// y este servidor de desarrollo es http")]];
    if (!s.real_behind) {
      options.push([proxyCheck("Como si server.behind_proxy estuviera activado", d.behind, function (on) { d.behind = on; },
        "Solo en este proceso: se quita al reiniciar. Sin esto, la aplicación ignora las cabeceras (es lo que hace sin proxy)")]);
      if (!d.behind) options.push([D.el("span", "sw-dev-note sw-dev-warn", "Este servidor arrancó sin server.behind_proxy: sin la casilla de arriba " +
        "la aplicación ignora las cabeceras (como haría de verdad) y Red y HTTPS sigue diciendo «Sin proxy».")]);
    }
    box.appendChild(D.block("Opciones", "", false, "", options));
    // Lo que verá la aplicación con lo de arriba
    var preview = proxyPreview(d);
    var seen = D.block("Lo que verá la aplicación", "", false, d.proxies.length > 1 ? "Un proxy de delante con IP pública (una CDN) no se distingue de un usuario: " +
      "Comprobar solo reconoce como proxies los de las redes de confianza, así que ahí no puede avisar de los saltos (se ponen a mano)." : "", []);
    seen.appendChild(Object.keys(preview).length ? D.kv(preview) : D.el("p", "sw-dev-empty", "Sin proxies: las peticiones llegan tal cual."));
    box.appendChild(seen);
    return box;
  }

  // ------------------------------------------------------------------ ver como otra persona o un rol
  var people = null;
  function viewAs(spec) {
    var url = new URL(location.href);
    url.searchParams.set("_as", spec);
    location.href = url.toString();
  }
  function peopleBox() {
    var current = D.server().view_as;
    var desc = "Solo si entraste como administrador: lo que hagas, lo haces como esa persona" + (current ? " (tú eres " + current.real + ")." : ".");
    var back = current ? [D.button("Volver a " + current.real, function () { viewAs("off"); }, "is-on")] : null;
    if (!people) {
      D.devGet("/_dev/people").then(function (d) { people = d; D.renderPanel(); }).catch(function () { people = { people: [], roles: [] }; });
      return D.block("Persona o rol", current ? "Viendo como " + current.label : "Tú", !!current, desc,
                     [back, [D.el("span", "sw-dev-empty", "Cargando…")]].filter(Boolean));
    }
    var roles = [D.el("span", "sw-dev-label", "Rol")].concat(people.roles.map(function (r) {
      return D.button(r.label, function () { viewAs("role:" + r.key); }, current && current.spec === "role:" + r.key ? "is-on" : null);
    }));
    var who = [D.el("span", "sw-dev-label", "Persona")].concat(people.people.map(function (p) {
      return D.button(p.username + " (" + p.role + ")" + (p.enabled ? "" : " ✗"), function () { viewAs("user:" + p.uid); },
                      current && current.spec === "user:" + p.uid ? "is-on" : null);
    }));
    return D.block("Persona o rol", current ? "Viendo como " + current.label : "Tú", !!current, desc, [back, roles, who].filter(Boolean));
  }

  // ------------------------------------------------------------------ lo que corre por detrás
  D.bg = null;
  function loadBackground() { D.devGet("/_dev/background").then(function (d) { D.bg = d; D.renderPanel(); }).catch(function () { /* nada */ }); }
  function backgroundTab() {
    var box = D.el("div");
    var bar = D.el("div", "sw-dev-bar");
    bar.appendChild(D.button("Actualizar", loadBackground));
    box.appendChild(bar);
    if (!D.bg) { loadBackground(); box.appendChild(D.el("p", "sw-dev-empty", "Cargando…")); return box; }
    var s = D.bg.scheduler || {};
    box.appendChild(D.kv({ "Programador": s.running ? "en marcha" : "parado", "Desde": s.started_at || "—", "Última vuelta": s.last || "—",
                         "Siguiente": s.next || "—", "Cada": (s.interval_seconds || "—") + " s", "Hilos": (D.bg.threads || []).join(", ") }));
    D.section(box, "Trabajos", (D.bg.jobs || []).map(function (j) {
      return { trabajo: j.title || j.action || j.id, estado: j.state || (j.done ? "terminado" : "en marcha"),
               "%": j.percent === null || j.percent === undefined ? "—" : j.percent, persona: j.username || "" };
    }));
    box.appendChild(D.el("p", "sw-dev-note", "Tareas de mantenimiento (Ejecutar = como «Ejecutar ahora», con su barra)"));
    box.appendChild(D.table((D.bg.tasks || []).map(function (t) {
      return { tarea: t.label, nombre: t.name, "cada (min)": t.minutes === null ? "—" : t.minutes,
               "": D.button("Ejecutar", function () { if (SW.jobs) SW.jobs.start({ action: "maintenance", task: t.name }); }) };
    })));
    return box;
  }

  // ------------------------------------------------------------------ cachés del proceso
  D.caches = null;
  function cachesTab() {
    var box = D.el("div");
    var bar = D.el("div", "sw-dev-bar");
    bar.appendChild(D.button("Vaciar todas", function () { D.devPost("/_dev/caches/clear").then(function (d) { D.caches = d.caches; D.renderPanel(); console.log("%c🧹 cachés vaciadas", "color:#12b76a;" + D.BOLD); }); }));
    bar.appendChild(D.button("Actualizar", function () { D.caches = null; D.renderPanel(); }));
    box.appendChild(bar);
    if (!D.caches) {
      D.devGet("/_dev/caches").then(function (d) { D.caches = d.caches; D.renderPanel(); }).catch(function () { D.caches = []; });
      box.appendChild(D.el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    box.appendChild(D.table(D.caches.map(function (c) { return { "caché": c.name, "qué guarda": c.what, "tamaño": c.size }; })));
    return box;
  }

  // ------------------------------------------------------------------ estáticos: ¿tiene la página los de ahora?
  // Los .js y .css de /static/…?v=… cargados, comparados con la versión de ahora (/_dev/static-versions, la misma del
  // ?v= de url_for). Los de base.html (fuera de #page-scripts) y las hojas de estilo se cargan al abrir la web: la
  // navegación suave no los cambia, uno viejo sigue hasta recargar (F5). Los de la página (#page-scripts) se vuelven a
  // pedir en cada página (aunque lo que ya preparó uno de antes, sus componentes, siga en memoria).
  D.statics = null;
  var staticsKey = "";
  function loadedStatics() {
    var out = [], seen = {};
    function add(url, kind, where) {
      var u;
      try { u = new URL(url, location.href); } catch (e) { return; }
      var at = u.pathname.indexOf("/static/");
      if (u.origin !== location.origin || at < 0) return;
      var file = u.pathname.slice(at + "/static/".length);
      if (seen[file]) return;
      seen[file] = 1;
      out.push({ file: file, loaded: u.searchParams.get("v") || "", kind: kind, where: where });
    }
    Array.prototype.forEach.call(document.scripts, function (s) {
      if (s.src) add(s.src, "js", s.closest("#page-scripts") ? "página" : "base");
    });
    Array.prototype.forEach.call(document.querySelectorAll('link[rel="stylesheet"][href]'), function (l) { add(l.href, "css", "base"); });
    return out;
  }
  // Compara (al abrir la web y tras cada navegación parcial que cambie lo cargado; ``force``: siempre)
  function checkStatics(force) {
    var loaded = loadedStatics();
    var key = loaded.map(function (r) { return r.file + "?" + r.loaded; }).join(" ");
    if (!force && key === staticsKey && D.statics) return Promise.resolve(D.statics);
    staticsKey = key;
    return D.devGet("/_dev/static-versions").then(function (d) {
      var now = d.versions || {};
      var rows = loaded.map(function (r) {
        var server = Object.prototype.hasOwnProperty.call(now, r.file) ? now[r.file] : null;
        r.server = server;
        r.state = server === null ? "missing" : (!r.loaded ? "sin versión" : (r.loaded === server ? "ok" : "old"));
        return r;
      });
      D.statics = { rows: rows, at: new Date(),
                    old: rows.filter(function (r) { return r.state === "old"; }),
                    missing: rows.filter(function (r) { return r.state === "missing"; }) };
      if (D.statics.old.length) console.log("%c⚠ estáticos antiguos%c " + D.statics.old.map(function (r) { return r.file; }).join(", "),
                                            "color:#f79009;" + D.BOLD, "");
      if (D.pillNode) D.pill();
      if (D.panel && !D.panel.hidden) D.renderPanel();
      return D.statics;
    }).catch(function () { D.statics = { rows: [], old: [], missing: [], error: true }; return D.statics; });
  }
  var STATE_TEXT = { ok: "al día", old: "ANTIGUA", missing: "no está en el servidor", "sin versión": "sin versión" };
  function staticsTab() {
    var box = D.el("div");
    var bar = D.el("div", "sw-dev-bar");
    bar.appendChild(D.button("Volver a comparar", function () { checkStatics(true); }));
    bar.appendChild(D.button("Recargar sin caché", function () {
      // Lo que se pueda vaciar desde aquí (Cache Storage); la caché HTTP del navegador no: la recarga pide de nuevo
      // los estáticos con la versión de ahora (una dirección nueva, que no está guardada)
      var done = window.caches && caches.keys ? caches.keys().then(function (keys) {
        return Promise.all(keys.map(function (k) { return caches.delete(k); }));
      }) : Promise.resolve();
      done.catch(function () { /* nada */ }).then(function () { location.reload(); });
    }));
    box.appendChild(bar);
    if (!D.statics) {
      checkStatics(true);
      box.appendChild(D.el("p", "sw-dev-empty", "Comparando…"));
      return box;
    }
    if (D.statics.error) { box.appendChild(D.el("p", "sw-dev-empty", "No se pudo preguntar al servidor (/_dev/static-versions).")); return box; }
    var rows = D.statics.rows, ok = rows.filter(function (r) { return r.state === "ok"; }).length;
    var old = D.statics.old.length, missing = D.statics.missing.length;
    box.appendChild(D.el("p", "sw-dev-note" + (old ? " is-warn" : ""),
      ok + " al día · " + old + (old === 1 ? " antiguo" : " antiguos") + (missing ? " · " + missing + " no están en el servidor" : "") +
      " · comparado a las " + D.statics.at.toLocaleTimeString()));
    if (old) {
      var base = D.statics.old.some(function (r) { return r.where === "base"; });
      box.appendChild(D.el("p", "sw-dev-note is-warn", base
        ? "Hay estáticos de base.html (o estilos) antiguos: la navegación suave no los cambia. Recarga la web (F5, o Ctrl+F5 si sigue)."
        : "Hay scripts de la página antiguos: vuelve a entrar en la página o recárgala."));
    }
    // Primero lo que no está al día
    var order = { old: 0, missing: 1, "sin versión": 2, ok: 3 };
    box.appendChild(D.table(rows.slice().sort(function (a, b) { return order[a.state] - order[b.state] || (a.file < b.file ? -1 : 1); })
      .map(function (r) {
        return { archivo: r.file, tipo: r.kind, "cargado en": r.where === "base" ? "base (al abrir la web)" : "esta página",
                 cargada: r.loaded || "—", servidor: r.server || "—", estado: STATE_TEXT[r.state] || r.state,
                 _warn: r.state === "old" || r.state === "missing", _dim: r.state === "ok" };
      })));
    return box;
  }

  // ------------------------------------------------------------------ el plan de las consultas (¿usa un índice?)
  var plans = {};
  D.planShown = null;
  function explainQuery(sql) {
    return D.devPost("/_dev/explain", { sql: sql })
      .then(function (d) { plans[sql] = d; return d; })
      .catch(function () { plans[sql] = { error: "sin respuesta" }; });
  }
  function fullScans() {
    return Object.keys(plans).filter(function (k) { return plans[k] && plans[k].full_scans; });
  }
  function explainable(sql) { return /^\s*(SELECT|WITH|UPDATE|DELETE|INSERT|REPLACE)\b/i.test(sql); }
  function planCell(sql) {
    if (!explainable(sql)) return "—";
    var p = plans[sql];
    if (!p) return D.button("plan", function () { D.planShown = sql; explainQuery(sql).then(D.renderPanel); });
    if (p.error) return D.button("error", function () { D.planShown = sql; D.renderPanel(); }, "is-bad");
    return D.button(p.full_scans ? "⚠ recorre la tabla" : "índice ✓", function () {
      D.planShown = D.planShown === sql ? null : sql;
      D.renderPanel();
    }, p.full_scans ? "is-warn" : "is-ok");
  }
  function planNode(sql, p) {
    var wrap = D.el("div", "sw-dev-plan");
    wrap.appendChild(D.el("p", "sw-dev-note", "Plan de la consulta: " + sql));
    if (p.error) { wrap.appendChild(D.el("pre", "sw-dev-pre is-bad", p.error)); return wrap; }
    var depth = {};
    (p.plan || []).forEach(function (row) {
      depth[row.id] = row.parent && depth[row.parent] !== undefined ? depth[row.parent] + 1 : 0;
      var line = D.el("div", "sw-dev-plan-row" + (row.full_scan ? " is-warn" : (row.temp ? " is-temp" : "")),
                    new Array(depth[row.id] + 1).join("   ") + row.detail);
      wrap.appendChild(line);
    });
    wrap.appendChild(D.el("p", "sw-dev-note", "SEARCH … USING INDEX: va directo por un índice · SCAN tabla: la recorre entera (en ámbar) · " +
                        "SCAN … USING INDEX: recorre el índice entero · USE TEMP B-TREE: ordena o agrupa aparte."));
    return wrap;
  }
  function checkAllPlans() {
    var todo = [];
    (D.server().sql || []).forEach(function (q) { if (explainable(q.sql) && !plans[q.sql] && todo.indexOf(q.sql) < 0) todo.push(q.sql); });
    return todo.reduce(function (chain, sql) { return chain.then(function () { return explainQuery(sql); }); }, Promise.resolve())
      .then(D.renderPanel);
  }

  // ------------------------------------------------------------------ consola SQL (solo lectura)
  var CONSOLE_KEY = "sw.dev-sql";
  D.consoleResult = null;
  var consoleText = null;
  function consoleHistory() {
    try { return JSON.parse(localStorage.getItem(CONSOLE_KEY) || "[]"); } catch (e) { return []; }
  }
  function consoleTab() {
    var box = D.el("div");
    var area = D.el("textarea", "sw-dev-sql");
    area.dataset.focusKey = "console";
    area.rows = 4;
    area.spellcheck = false;
    area.setAttribute("aria-label", "Consulta SQL");
    area.value = consoleText !== null ? consoleText : (consoleHistory()[0] || "SELECT name, type FROM sqlite_master ORDER BY type, name");
    area.addEventListener("input", function () { consoleText = area.value; });
    function remember(sql) {
      var hist = consoleHistory().filter(function (h) { return h !== sql; });
      hist.unshift(sql);
      try { localStorage.setItem(CONSOLE_KEY, JSON.stringify(hist.slice(0, 15))); } catch (e) { /* nada */ }
    }
    function run() {
      var sql = area.value.trim();
      if (!sql) return;
      consoleText = area.value;
      remember(sql);
      D.devPost("/_dev/sql", { sql: sql }).then(function (d) { D.consoleResult = d; D.renderPanel(); });
    }
    function plan() {
      var sql = area.value.trim();
      if (!sql) return;
      consoleText = area.value;
      D.devPost("/_dev/explain", { sql: sql }).then(function (d) { D.consoleResult = { plan: d, sql: sql }; D.renderPanel(); });
    }
    area.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); run(); }
    });
    box.appendChild(area);
    var bar = D.el("div", "sw-dev-bar");
    bar.appendChild(D.button("Ejecutar (Ctrl+Enter)", run, "is-on"));
    bar.appendChild(D.button("Ver el plan", plan));
    var hist = consoleHistory();
    if (hist.length) {
      var sel = D.el("select", "sw-dev-select");
      sel.setAttribute("aria-label", "Consultas anteriores");
      sel.appendChild(D.el("option", null, "Anteriores…"));
      hist.forEach(function (h) { var o = D.el("option", null, h.length > 90 ? h.slice(0, 90) + "…" : h); o.value = h; sel.appendChild(o); });
      sel.addEventListener("change", function () { if (sel.selectedIndex > 0) { consoleText = sel.value; D.renderPanel(); } });
      bar.appendChild(sel);
    }
    bar.appendChild(D.el("span", "sw-dev-note", "Solo lectura, la base de datos de este servidor: las primeras 200 filas, 3 s como mucho."));
    box.appendChild(bar);
    var r = D.consoleResult;
    if (!r) return box;
    if (r.error) { box.appendChild(D.el("pre", "sw-dev-pre is-bad", r.error)); return box; }
    if (r.plan) { box.appendChild(planNode(r.sql, r.plan)); return box; }
    box.appendChild(D.el("p", "sw-dev-note", r.rows.length + (r.has_more ? "+ filas (hay más)" : " filas") + " · " + r.ms + " ms"));
    if (!r.rows.length) return box;
    box.appendChild(D.table(r.rows.map(function (row) {
      var o = {};
      r.columns.forEach(function (c, i) { o[c.charAt(0) === "_" ? " " + c : c] = row[i] === null ? "NULL" : row[i]; });
      return o;
    })));
    return box;
  }

  // ------------------------------------------------------------------ el perfil de una carga (?_profile=1)
  D.profileData = null;
  function profileTab() {
    var s = D.server(), box = D.el("div");
    var bar = D.el("div", "sw-dev-bar");
    bar.appendChild(D.button(s.profiling ? "Perfilar otra vez" : "Perfilar esta página", function () {
      var url = new URL(location.href);
      url.searchParams.set("_profile", "1");
      location.href = url.toString();
    }, s.profiling ? null : "is-on"));
    bar.appendChild(D.el("span", "sw-dev-note", "Vuelve a cargar la página con el perfilador de Python: qué funciones se llevan el tiempo (la vista, las consultas, la plantilla)."));
    box.appendChild(bar);
    if (!s.profiling) { box.appendChild(D.el("p", "sw-dev-empty", "Esta carga no se perfiló.")); return box; }
    if (!D.profileData) {
      D.devGet("/_dev/requests/" + s.request_id).then(function (d) { D.profileData = d; D.renderPanel(); })
        .catch(function () { D.profileData = { profile: [] }; D.renderPanel(); });
      box.appendChild(D.el("p", "sw-dev-empty", "Cargando…"));
      return box;
    }
    function row(p) {
      return { "función": p.file ? D.vscode(p.file, p.line, p.place + " " + p.fn + "()") : p.place + " " + p.fn + "()", llamadas: p.calls,
               "propio ms": p.own_ms, "total ms": p.total_ms, _warn: p.total_ms >= 50 && p.ours };
    }
    var rows = D.profileData.profile || [];
    box.appendChild(D.el("p", "sw-dev-note", "Petición " + D.profileData.method + " " + D.profileData.path + " · " + D.profileData.ms + " ms (con el perfilador, más lenta)"));
    D.section(box, "De StorageWeb, por tiempo total (con todo lo que llaman)", rows.filter(function (p) { return p.ours; }).map(row));
    D.section(box, "Lo demás (Flask, Jinja, SQLite…), por tiempo propio", rows.filter(function (p) { return !p.ours; }).map(row));
    return box;
  }

  // ------------------------------------------------------------------ comparar con la carga anterior de la misma página
  var PREV_KEY = "sw.dev-prev:", previous = null;
  (function comparePrevious() {
    var key = PREV_KEY + D.info.endpoint + " " + location.pathname;
    var now = { sql: D.server().sql_count || 0, ms: D.info.server_ms || 0, at: Date.now() };
    try {
      previous = JSON.parse(localStorage.getItem(key) || "null");
      localStorage.setItem(key, JSON.stringify(now));
    } catch (e) { previous = null; }
  })();
  function compared() {
    if (!previous) return null;
    var sql = (D.server().sql_count || 0) - previous.sql, took = Math.round((D.info.server_ms || 0) - previous.ms);
    var mins = Math.max(0, Math.round((Date.now() - previous.at) / 60000));
    return { sql: sql, ms: took, ago: mins < 1 ? "hace un momento" : (mins < 120 ? "hace " + mins + " min" : "hace " + Math.round(mins / 60) + " h"),
             text: (sql > 0 ? "+" : "") + sql + " consultas · " + (took > 0 ? "+" : "") + took + " ms" };
  }

  // ------------------------------------------------------------------ errores del servidor (500) con su traza
  function serverErrors() {
    var out = [], here = D.server();
    if (here.error) out.push({ at: "esta página", method: D.info.method, path: location.pathname + location.search, error: here.error });
    D.serverRequests.forEach(function (r) {
      if (r.error && r.id > (here.request_id || 0)) out.push({ at: r.at, method: r.method, path: r.path, error: r.error });
    });
    return out;
  }
  // Los errores que cuentan: los del navegador y los del servidor desde que se cargó esta página (y el suyo)
  function badCount() { return D.realErrors().length + serverErrors().length; }
  function traceNode(err) {
    var box = D.el("div", "sw-dev-trace");
    box.appendChild(D.el("p", "sw-dev-trace-head", err.type + ": " + err.message));
    var frames = err.frames || [], last = -1;
    frames.forEach(function (f, i) { if (f.ours) last = i; });
    frames.forEach(function (f, i) {
      var line = D.el("div", "sw-dev-frame" + (f.ours ? "" : " is-dim") + (i === last ? " is-here" : ""));
      line.appendChild(f.ours ? D.vscode(f.file, f.line, f.place + " " + f.fn + "()") : D.el("span", null, f.place + " " + f.fn + "()"));
      if (f.code) line.appendChild(D.el("code", null, f.code));
      box.appendChild(line);
    });
    return box;
  }

  // Frenos (/_dev/throttle, devtools/throttle_sim.py): direcciones y cuentas frenadas por el límite de intentos sin
  // fallar de verdad, para probar Seguridad → Bloqueos → Ahora y el «Demasiados intentos fallidos» de los clientes.
  // Lo escrito se guarda aquí (el panel se vuelve a pintar a menudo)
  var throttleDraft = null;
  var THROTTLE_SCOPES = [["", "la web"], ["webdav", "la unidad de red"], ["links", "los enlaces"]];
  function loadThrottle() {
    return D.devGet("/_dev/throttle").then(function (d) { D.throttleState = d; noteThrottle(d); D.renderPanel(); })
      .catch(function () { D.throttleState = { error: true }; });
  }
  function noteThrottle(d) {        // la píldora avisa mientras haya algo frenado
    if (D.info.server && D.info.server.dev) D.info.server.dev.throttle = { addresses: d.addresses.length, accounts: d.accounts.length };
    D.pill();
  }
  function throttleTab() {
    var box = D.el("div"), st = D.throttleState;
    if (!throttleDraft) throttleDraft = { ip: "127.0.0.1", username: D.info.user ? D.info.user.username : "", scope: "webdav" };
    if (!st) { loadThrottle(); box.appendChild(D.el("p", "sw-dev-empty", "Cargando…")); return box; }
    if (st.error) { box.appendChild(D.el("p", "sw-dev-empty", "No se pudo preguntar al servidor (/_dev/throttle).")); return box; }
    function field(key, placeholder, label) {
      var input = D.el("input", "sw-dev-input");
      input.value = throttleDraft[key] || "";
      input.placeholder = placeholder;
      input.setAttribute("aria-label", label);
      input.dataset.focusKey = "throttle:" + key;
      input.addEventListener("input", function () { throttleDraft[key] = input.value.trim(); });
      return input;
    }
    function act(action, body) {
      D.devPost("/_dev/throttle", Object.assign({ action: action, scope: throttleDraft.scope }, body)).then(function (d) {
        if (d.error) { SW.notify(d.error, "error"); return; }
        D.throttleState = d;
        noteThrottle(d);
        D.renderPanel();
        // Seguridad → Bloqueos: se pone al día (lo frenado está en «Ahora»)
        if (location.pathname.indexOf("/admin/settings/security") === 0 && SW.nav && SW.nav.reload) SW.nav.reload();
      });
    }
    var lim = st.limits || {};
    var sel = D.el("select", "sw-dev-select");
    sel.setAttribute("aria-label", "Entrada");
    THROTTLE_SCOPES.forEach(function (s) {
      var o = D.el("option", null, s[1]); o.value = s[0]; o.selected = throttleDraft.scope === s[0]; sel.appendChild(o);
    });
    sel.addEventListener("change", function () { throttleDraft.scope = sel.value; });
    var held = st.addresses.length + st.accounts.length;
    var grid = D.el("div", "sw-dev-blocks");
    grid.appendChild(D.block("Frenar a mano", held ? st.addresses.length + " direcciones · " + st.accounts.length + " cuentas" : "Nada frenado", !!held,
      "Con los límites de ahora: la dirección, " + lim.ip_max_failures + " fallos y frenada " + Math.round((lim.block_seconds || 0) / 60) +
      " min (con cualquier cuenta); la cuenta espera hasta " + lim.account_max_wait_seconds + " s y se bloquea con " + lim.account_max_failures +
      ". Como un fallo de verdad (en la base de datos) y sin auditoría; sale en Seguridad → Bloqueos → Direcciones y Cuentas.", [
        [D.el("span", "sw-dev-label", "Dirección"), field("ip", "127.0.0.1", "Dirección"),
         D.el("span", "sw-dev-label", "Cuenta"), field("username", "ana", "Cuenta"),
         D.el("span", "sw-dev-label", "Entrada"), sel],
        [D.button("Frenar la dirección", function () { act("throttle_ip", { ip: throttleDraft.ip }); }),
         D.button("Cuenta esperando", function () { act("throttle_account", { username: throttleDraft.username }); }),
         D.button("Cuenta bloqueada", function () { act("block_account", { username: throttleDraft.username }); })],
        [D.button("Quitar", function () { act("remove", { ip: throttleDraft.ip, username: throttleDraft.username }); }),
         D.button("Quitar todos", function () { act("clear", {}); }),
         D.button("Volver a mirar", loadThrottle)]]));
    box.appendChild(grid);
    function left(s) { return s >= 60 ? Math.ceil(s / 60) + " min" : s + " s"; }
    var scopeName = {}; THROTTLE_SCOPES.forEach(function (s) { scopeName[s[0]] = s[1]; });
    box.appendChild(D.el("h4", null, "Direcciones frenadas ahora"));
    box.appendChild(D.table(st.addresses.map(function (f) {
      return { "dirección": f.ip, entrada: scopeName[f.scope] || f.scope, fallos: f.failures, queda: left(f.wait_seconds) };
    })));
    box.appendChild(D.el("h4", null, "Cuentas frenadas ahora"));
    box.appendChild(D.table(st.accounts.map(function (w) {
      return { cuenta: w.username, estado: w.blocked ? "bloqueada" : "esperando", queda: left(w.wait_seconds) };
    })));
    return box;
  }

  // Lo de aquí que usan los otros archivos (por D, al llamarlo)
  Object.assign(D, { backgroundTab, badCount, cachesTab, checkAllPlans, checkStatics, compared, consoleTab, curlOf, fullScans,
    headersOf, loadBackground, loadOutbox, outboxTab, planCell, planNode, plans, profileTab, proxyTab, reloadCss,
    loadThrottle, serverErrors, simulateTab, staticsTab, throttleTab, traceNode, viewAs, viewTab });
})();
