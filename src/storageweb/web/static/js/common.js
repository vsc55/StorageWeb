// Común a todas las páginas: marca que hay JavaScript, traducciones (SW.t), modal propio
// (SW.confirm, SW.prompt, SW.alert), confirmaciones de formularios y copiar al portapapeles.
(function () {
  "use strict";
  document.documentElement.classList.add("js");

  // Traducciones: el servidor entrega {texto_fuente: traducción} en <script id="i18n-messages">
  var MESSAGES = {};
  try { MESSAGES = JSON.parse(document.getElementById("i18n-messages").textContent); } catch (e) { MESSAGES = {}; }
  // Los que no están en el catálogo (sin traducir o sin registrar en web/js_messages.py), en otro idioma que el
  // inglés: los enseña el panel de desarrollo (debug.js, pestaña Textos)
  var MISSING = {};
  var SOURCE = (document.documentElement.lang || "en").slice(0, 2) === "en";
  function t(message, params) {
    if (!SOURCE && !(message in MESSAGES)) MISSING[message] = true;
    var text = MESSAGES[message] || message;
    return text.replace(/%\((\w+)\)s/g, function (m, key) {
      return params && params[key] !== undefined ? params[key] : m;
    });
  }

  // Modal propio en lugar de confirm/prompt/alert del navegador. Devuelve una promesa:
  //   SW.confirm(texto, {ok, icon, danger | warn, content, wide}) → true/false     SW.prompt(texto, valor, {ok, icon}) → texto o null
  //   SW.alert(texto, {warn, icon, ok}) → cuando se cierra                  SW.show(título, elemento) → al cerrar
  // ``content``: un elemento que va debajo del texto (el texto pasa a ser el título, en la cabecera común); ``sub``: una línea
  // debajo de ese título; ``wide``: más ancho; ``focus``: el campo de ``content`` donde empieza el cursor; ``foot``: un elemento a
  // la izquierda de los botones; ``icon``: el de _icons.html que va delante, del color de la raya (sin él, el de su tono).
  // Usa <dialog>: el foco queda dentro, Esc cancela y el fondo no se puede tocar.
  var modals = 0;
  var fieldErrors = 0;         // para dar un id a cada error de un campo
  function modal(opts) {
    return new Promise(function (resolve) {
      var dialog = document.createElement("dialog");
      // is-danger: rojo (también en los avisos de error, ``opts.error``, que no destruyen nada); is-warn: naranja (lo que no
      // destruye nada pero conviene pensarlo, como desbloquear una dirección); sin ninguno, azul
      var alarm = opts.danger || opts.error || opts.warn;
      dialog.className = "sw-modal" + (opts.danger || opts.error ? " is-danger" : "") + (opts.warn ? " is-warn" : "") +
        (opts.large ? " is-large" : opts.wide ? " is-wide" : "");
      dialog.setAttribute("role", opts.cancel === false && !opts.look ? "alertdialog" : "dialog");
      var form = document.createElement("form");
      form.method = "dialog";
      var id = "sw-modal-title-" + (modals += 1);   // único: una pregunta puede abrirse encima de otra ventana
      var icon = opts.icon || (alarm ? "alert" : "info");
      if (opts.content || opts.input !== undefined) {
        form.appendChild(window.SW.modalHead({ icon: icon, title: opts.message, id: id, sub: opts.sub }));
      } else {
        var message = window.SW.el("p", "sw-modal-message");
        message.id = id;
        message.appendChild(modalIcon(icon));
        message.appendChild(window.SW.el("span", null, opts.message));
        form.appendChild(message);
      }
      dialog.setAttribute("aria-labelledby", id);
      if (opts.content) form.appendChild(opts.content);
      var input = null;
      if (opts.input !== undefined) {
        input = document.createElement("input");
        input.type = "text";
        input.className = "sw-modal-input";
        input.value = opts.input || "";
        input.setAttribute("aria-label", opts.message);
        form.appendChild(input);
      }
      var actions = document.createElement("div");
      actions.className = "sw-modal-actions";
      if (opts.foot) {
        opts.foot.classList.add("is-start");
        actions.appendChild(opts.foot);
      }
      var cancel = null;
      if (opts.cancel !== false) {
        cancel = document.createElement("button");
        cancel.value = "cancel";
        cancel.className = "btn";
        cancel.textContent = opts.cancel || t("Cancel");
        actions.appendChild(cancel);
      }
      // Un tercer botón (``opts.extra`` = {label, value}): la promesa da ``value`` (p. ej. «Eliminar para siempre»
      // junto a «Mover a la papelera»)
      if (opts.extra) {
        var extra = document.createElement("button");
        extra.value = "extra";
        extra.className = "btn btn-danger";
        extra.textContent = opts.extra.label;
        actions.appendChild(extra);
      }
      var ok = document.createElement("button");
      ok.value = "ok";
      // Solo para mirar (``opts.look``): cerrar no es la acción principal de nada, un botón normal
      ok.className = "btn" + (opts.look ? "" : opts.danger ? " btn-danger-solid" : " btn-primary");
      ok.textContent = opts.ok || t("Accept");
      actions.appendChild(ok);
      if (opts.action) actions.appendChild(opts.action);
      form.appendChild(actions);
      dialog.appendChild(form);
      document.body.appendChild(dialog);

      // Se resuelve al pulsar un botón, Enter o Esc (sin depender del evento «close»); una sola vez
      var done = false;
      var finish = function (accepted) {
        if (done) return;
        done = true;
        if (dialog.open) dialog.close();
        dialog.remove();
        if (input) resolve(accepted ? input.value : null);
        else resolve(accepted);
      };
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        if (opts.extra && e.submitter && e.submitter.value === "extra") { finish(opts.extra.value); return; }
        finish(e.submitter ? e.submitter.value === "ok" : true);  // Enter en el campo = aceptar
      });
      dialog.addEventListener("cancel", function (e) { e.preventDefault(); finish(false); });  // Esc
      dialog.addEventListener("close", function () { finish(dialog.returnValue === "ok"); });
      dialog.showModal();
      if (input) { input.focus(); input.select(); }
      else if (opts.focus) opts.focus.focus();
      else if (opts.danger && opts.cancel !== false) { cancel.focus(); }  // lo destructivo no por defecto
      else ok.focus();
    });
  }

  window.SW = {
    tMissing: function () { return Object.keys(MISSING); },   // los textos de SW.t sin traducción
    t: t,
    confirm: function (message, opts) {
      return modal({ message: message, ok: opts && opts.ok, danger: opts && opts.danger, warn: opts && opts.warn,
                     sub: opts && opts.sub, content: opts && opts.content, wide: opts && opts.wide, focus: opts && opts.focus, foot: opts && opts.foot,
                     extra: opts && opts.extra,
                     icon: opts && opts.icon });
    },
    prompt: function (message, value, opts) {
      return modal({ message: message, input: value || "", ok: opts && opts.ok, icon: (opts && opts.icon) || "rename" });
    },
    alert: function (message, opts) {
      return modal({ message: message, cancel: false, ok: (opts && opts.ok) || t("OK"), warn: opts && opts.warn,
                     icon: opts && opts.icon });
    },
    // Algo que no salió (error de red, no se pudo subir…): el mismo modal con la raya roja de los avisos de peligro
    error: function (message) { return modal({ message: message, cancel: false, ok: t("OK"), error: true, icon: "alert" }); },
    // Un modal solo para mirar: ``title`` arriba, el elemento ``content`` debajo y un botón de cerrar (``opts.ok``:
    // otro texto para él; ``opts.large``: más ancho, para cifras y gráficos; ``opts.icon``: el suyo; ``opts.sub``: una línea bajo
    // el título; ``opts.foot``: algo a la izquierda del pie; ``opts.action``: un botón propio, después de cerrar). Para
    // cerrarlo desde fuera: ``content.closest("dialog").close()``
    show: function (title, content, opts) {
      return modal({ message: title, content: content, cancel: false, ok: (opts && opts.ok) || t("Close"), wide: true,
                     look: true, large: opts && opts.large, icon: opts && opts.icon, sub: opts && opts.sub,
                     foot: opts && opts.foot, action: opts && opts.action, focus: opts && opts.focus });
    }
  };

  // La cabecera de una ventana, la misma en todas (la de plantilla es la macro modal_head de _ui.html): ``icon`` (de
  // _icons.html), ``title``, su ``id`` (para aria-labelledby), ``sub`` (una línea debajo) y ``tools`` (elementos a la derecha)
  function modalIcon(name) {
    var box = window.SW.el("span", "sw-modal-icon");
    box.setAttribute("aria-hidden", "true");
    box.appendChild(window.SW.icon(name));
    return box;
  }
  window.SW.modalHead = function (opts) {
    var head = window.SW.el("div", "sw-modal-head");
    head.appendChild(modalIcon(opts.icon));
    var words = window.SW.el("div", "sw-modal-heading");
    var title = window.SW.el("h2", "sw-modal-title", opts.title);
    if (opts.id) title.id = opts.id;
    words.appendChild(title);
    if (opts.sub) words.appendChild(window.SW.el("p", "sw-modal-sub", opts.sub));
    head.appendChild(words);
    if (opts.tools) {
      var tools = window.SW.el("div", "sw-modal-tools");
      opts.tools.forEach(function (tool) { tools.appendChild(tool); });
      head.appendChild(tools);
    }
    return head;
  };

  // Una ventana propia (<dialog class="sw-modal …">) para lo que no cabe en SW.confirm / SW.show: un formulario que
  // llega del servidor, una lista con sus botones… ``opts``: ``cls`` (clases de más), ``label`` (el id de su título,
  // para aria-labelledby), ``html`` (HTML de la propia app) o ``content`` (un elemento), ``focus`` (a dónde vuelve el
  // foco al cerrarla), ``onClose(valor)`` y ``open: false`` (no abrirla aún). Se añade a la página, se prepara
  // (SW.wire) y se quita sola al irse sin recargar; Esc y los botones [data-close] (más abajo) la cierran. Devuelve
  // ``{dialog, close}``: close(valor) la cierra y la quita (una vez) y avisa a ``onClose``.
  window.SW.dialog = function (opts) {
    var dialog = window.SW.el("dialog", "sw-modal" + (opts.cls ? " " + opts.cls : ""));
    if (opts.label) dialog.setAttribute("aria-labelledby", opts.label);
    if (opts.html != null) {
      var tpl = document.createElement("template");
      tpl.innerHTML = opts.html;
      dialog.appendChild(tpl.content);
    } else if (opts.content) dialog.appendChild(opts.content);
    document.body.appendChild(dialog);
    var closed = false;
    function close(value) {
      if (closed) return;
      closed = true;
      if (dialog.open) dialog.close();
      dialog.remove();
      if (opts.focus && opts.focus.isConnected) opts.focus.focus();
      if (opts.onClose) opts.onClose(value);
    }
    dialog.addEventListener("cancel", function (e) { e.preventDefault(); close(); });   // Esc
    dialog.swClose = function () { close(); };       // la que usan sus botones [data-close]
    window.SW.onLeave(function () { close(); });     // al irse sin recargar
    window.SW.wire(dialog);
    if (opts.open !== false) dialog.showModal();
    return { dialog: dialog, close: close };
  };

  // El botón que cierra su ventana, en cualquier <dialog>: [data-close]. Las de SW.dialog además se quitan (swClose)
  document.addEventListener("click", function (e) {
    var button = e.target.closest && e.target.closest("[data-close]");
    var dialog = button && button.closest("dialog");
    if (!dialog) return;
    e.preventDefault();
    if (dialog.swClose) dialog.swClose(); else dialog.close();
  });

  // El token CSRF de la página (<meta name="csrf-token">) y fetch a la propia aplicación: con la sesión, el token en
  // la cabecera (el servidor solo contesta a ciertas peticiones del JavaScript de la propia página) y pidiendo JSON.
  // ``options.headers`` se suman a esas (y las cambian: p. ej. otro Accept)
  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  window.SW.csrf = csrfMeta ? csrfMeta.getAttribute("content") : "";
  // La sesión se cerró con la página abierta (cuenta desactivada, sesión cerrada por un admin, contraseña cambiada,
  // caducada): el servidor contesta 401 con «signed_out» (guards.needs_login). Se avisa una sola vez y se va a la
  // entrada, volviendo luego a esta página; quien hizo la petición no recibe nada (la promesa se queda sin resolver)
  // para que no enseñe además un «Error de red» ni pegue la página de inicio de sesión en la suya.
  var signingOut = false;
  function watchSession(resp) {
    if (resp.status !== 401 || resp.headers.get("X-StorageWeb-Reason") !== "signed_out") return resp;
    if (!signingOut) {
      signingOut = true;
      resp.json().catch(function () { return {}; }).then(function (data) {
        var target = (data.login || "/login") + "?next=" + encodeURIComponent(location.pathname + location.search);
        // Nuestro modal, como un aviso: la raya naranja, un candado y el botón dice lo que pasa al pulsarlo
        window.SW.alert(data.error || t("Your session has ended. Sign in again."),
                        { warn: true, icon: "lock", ok: t("Sign in") }).then(function () {
          location.href = target;
        });
      });
    }
    return new Promise(function () {});
  }
  window.SW.fetch = function (url, options) {
    options = options || {};
    var headers = Object.assign({ "Accept": "application/json", "X-CSRF-Token": window.SW.csrf }, options.headers || {});
    return fetch(url, Object.assign({ credentials: "same-origin" }, options, { headers: headers })).then(watchSession);
  };
  // Un trozo de página (HTML) que pide el JavaScript (paneles, cargar más, resultados de importar…): con la sesión y
  // la marca X-Requested-With, para que una sesión cerrada sea el aviso de arriba y no la página de inicio de sesión
  window.SW.page = function (url, options) {
    options = options || {};
    var headers = Object.assign({ "Accept": "text/html", "X-Requested-With": "fetch" }, options.headers || {});
    return fetch(url, Object.assign({ credentials: "same-origin" }, options, { headers: headers })).then(watchSession);
  };

  // Un elemento con su clase y su texto: SW.el("li", "muted", t("Nothing"))
  window.SW.el = function (tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  };

  // localStorage puede no estar disponible (modo privado, políticas…): SW.store(clave) lee, SW.store(clave, valor)
  // guarda y SW.store(clave, null) borra; nunca lanza
  window.SW.store = function (key, value) {
    try {
      if (value === undefined) return window.localStorage.getItem(key);
      if (value === null) window.localStorage.removeItem(key); else window.localStorage.setItem(key, value);
    } catch (e) { return null; }
    return undefined;
  };

  // Copiar al portapapeles → promesa (true si se copió). Sin contexto seguro (http fuera de localhost) no hay
  // portapapeles asíncrono, y con él el navegador puede negarlo (permiso, foco): en los dos casos, la forma antigua
  window.SW.copy = function (text) {
    var fallback = function () {
      var area = document.createElement("textarea");
      area.value = text;
      area.className = "sr-only";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { /* no se pudo */ }
      area.remove();
      return ok;
    };
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, fallback);
    }
    return Promise.resolve(fallback());
  };

  // Un <option> nuevo al final de un <select> o un <datalist>
  window.SW.option = function (select, value, text, selected) {
    var o = document.createElement("option");
    o.value = value;
    if (text !== undefined && text !== null) o.textContent = text;
    o.selected = !!selected;
    select.appendChild(o);
    return o;
  };

  var charsLefts = 0;
  // Un campo oculto por valor (``name`` repetido), quitando antes los que hubiera: la selección de varios archivos
  window.SW.setHidden = function (form, name, values) {
    form.querySelectorAll('input[name="' + name + '"]').forEach(function (i) { i.remove(); });
    values.forEach(function (value) {
      var i = document.createElement("input");
      i.type = "hidden"; i.name = name; i.value = value;
      form.appendChild(i);
    });
  };

  // Cuántos caracteres quedan hasta el ``maxlength`` de un campo, para ponerlo cerca: avisa en la última décima parte
  window.SW.charsLeft = function (control) {
    var line = window.SW.el("div", "chars-left");
    line.id = "chars-left-" + (charsLefts += 1);
    control.setAttribute("aria-describedby", line.id);
    function show() {
      var left = Math.max(0, control.maxLength - control.value.length);
      line.textContent = left === 1 ? t("1 character left") : t("%(num)s characters left", { num: left });
      line.classList.toggle("is-low", left <= control.maxLength / 10);
    }
    control.addEventListener("input", show);
    show();
    return line;
  };

  // Enviar un formulario pasando por sus «submit» (confirmaciones, validación); en navegadores viejos, directo
  window.SW.submit = function (form, submitter) {
    if (form.requestSubmit) form.requestSubmit(submitter); else form.submit();
  };

  // Avisar al salir de la página si hay cambios sin guardar (``isDirty()`` → true)
  // Lo de cada página que se quita al irse sin recargar (softnav.js): escuchas en document/window, observadores…
  // Los scripts de una página lo registran aquí (SW.pageOn, SW.onLeave) para poder ejecutarse otra vez sin duplicar
  var leaving = [];
  var guards = [];
  window.SW.pageOn = function (target, type, fn, opts) {
    target.addEventListener(type, fn, opts);
    leaving.push(function () { target.removeEventListener(type, fn, opts); });
  };
  window.SW.onLeave = function (fn) { leaving.push(fn); };
  window.SW.leavePage = function () {
    leaving.splice(0).forEach(function (fn) { try { fn(); } catch (e) { /* lo que falle al limpiar no para nada */ } });
    guards.length = 0;
  };
  // ¿Hay cambios sin guardar? (SW.guardUnload; también una subida en marcha: upload.js pone onbeforeunload)
  window.SW.pageDirty = function () {
    return typeof window.onbeforeunload === "function" ||
      guards.some(function (g) { try { return g(); } catch (e) { return false; } });
  };

  window.SW.guardUnload = function (isDirty) {
    guards.push(isDirty);
    window.SW.pageOn(window, "beforeunload", function (e) {
      if (!isDirty()) return;
      e.preventDefault();
      e.returnValue = "";   // el navegador muestra su propio aviso
    });
  };

  // La respuesta JSON de una petición, o un error si no fue bien (para .catch): fetch(...).then(SW.json)
  window.SW.json = function (r) {
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  };
  window.SW.text = function (r) {     // lo mismo para una respuesta con HTML (una parte de una página)
    if (!r.ok) throw new Error(String(r.status));
    return r.text();
  };
  window.SW.getJSON = function (url, options) { return window.SW.fetch(url, options).then(window.SW.json); };

  // Un tamaño para leerlo, como el filtro «filesize» del servidor: «96,1 MB» (los decimales, en el idioma de la página)
  window.SW.formatSize = function (bytes) {
    var units = ["B", "KB", "MB", "GB", "TB"], i = 0, n = Number(bytes) || 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    var digits = i ? 1 : 0;
    return n.toLocaleString(document.documentElement.lang || undefined,
      { minimumFractionDigits: digits, maximumFractionDigits: digits }) + " " + units[i];
  };
  // Sin mayúsculas ni tildes, como text.fold del servidor: «Informe Año» → «informe ano» (para comparar lo escrito
  // con un data-fold que pinta la página)
  window.SW.fold = function (text) {
    return String(text == null ? "" : text).normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/ß/g, "ss");
  };
  // Como text.slug del servidor: «Diseño gráfico» → «diseno-grafico», hasta ``limit`` letras
  window.SW.slug = function (text, limit) {
    return window.SW.fold(text).replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, limit).replace(/-+$/, "");
  };

  // Una referencia escrita (un uid, un correo, el nombre de un grupo) para compararla con otra: sin mayúsculas ni
  // espacios alrededor. Las tildes sí cuentan: para buscar, SW.fold
  window.SW.key = function (text) { return String(text == null ? "" : text).trim().toLowerCase(); };

  // Si el texto es un GUID (el Object ID de un grupo de Entra ID…), con mayúsculas o sin ellas, como uids.is_uuid
  var GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  window.SW.isGuid = function (text) { return GUID.test(String(text == null ? "" : text)); };

  // Un icono del sprite de la página (_icons.html) como elemento: SW.icon("folder", "icon-sm")
  window.SW.icon = function (name, cls) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "icon" + (cls ? " " + cls : ""));
    svg.setAttribute("aria-hidden", "true");
    var use = document.createElementNS(ns, "use");
    use.setAttribute("href", "#i-" + name);
    svg.appendChild(use);
    return svg;
  };

  // Formularios con confirmación (class="js-confirm" data-confirm="…"): el botón de aceptar lleva el
  // texto del botón pulsado («Eliminar», «Revocar»…). Con data-confirm-points (una línea por punto), la pregunta va de
  // título y debajo, en una lista, lo que pasará (más fácil de leer que un párrafo largo). Un botón con su propio data-confirm (form_button de
  // _forms.html: varios botones que envían un mismo formulario oculto) pregunta lo suyo; sin él, no pregunta.
  // El color dice qué se juega (data-confirm-tone, el ``tone`` de post_button y form_button): ``danger`` (de serie),
  // rojo: algo se pierde o se corta (eliminar, revocar, cerrar sesiones); ``warn``, naranja: no se pierde nada pero
  // conviene pensarlo (desactivar una cuenta, dejar de servir algo); ``info``, azul: solo se pregunta
  // Con data-confirm-title (en el formulario o en el botón, como la pregunta), una ficha en vez de una pregunta: ese título,
  // de qué se trata (data-confirm-about: su nombre y, en la línea siguiente, de quién es) y data-confirm, lo que pasará.
  // Con data-confirm-note, además un campo para el motivo, que es optativo: su valor es el ejemplo que enseña vacío, y lo
  // escrito va en el campo ``note``
  // (SW.confirmForm, para los que llegan después: las filas que carga el explorador)
  function confirmForm(f) {
    if (f.swConfirm) return;
    f.swConfirm = true;
    f.addEventListener("submit", function (e) {
      if (f.dataset.confirmed === "1") { delete f.dataset.confirmed; return; }
      var submitter = e.submitter;
      var own = submitter && submitter.form === f && submitter.dataset.confirm;
      if (!own && !f.dataset.confirm && submitter && submitter.hasAttribute("formaction")) return;   // nada que preguntar
      e.preventDefault();
      var label = f.dataset.confirmOk || (submitter && submitter.textContent.trim());   // data-confirm-ok: su texto
      // Y su icono (el del botón pulsado), a la izquierda de la pregunta: «¿Borrar…?» con su papelera
      var use = submitter && submitter.querySelector("svg use");
      var icon = (use && (use.getAttribute("href") || "").replace(/^#i-/, "")) || undefined;
      if (!label || label.length < 3) label = undefined;  // botones de icono («×»): «Aceptar»
      var forever = f.dataset.confirmForever;   // borrar: también «Eliminar para siempre», sin pasar por la papelera
      var points = null;
      if (f.dataset.confirmPoints && !own) {
        points = window.SW.el("ul", "sw-modal-points");
        f.dataset.confirmPoints.split(/\r?\n/).forEach(function (line) {
          if (line.trim()) points.appendChild(window.SW.el("li", null, line.trim()));
        });
      }
      var asker = own ? submitter : f, asked = asker.dataset.confirmNote, note = null, content = points;
      var message = own || f.dataset.confirm || t("Are you sure?");
      if (asker.dataset.confirmTitle) {
        content = window.SW.el("div", "sw-modal-sheet");
        if (asker.dataset.confirmAbout) {
          var about = window.SW.el("p", "sw-modal-about");
          asker.dataset.confirmAbout.split(/\r?\n/).forEach(function (line, i) {
            if (line.trim()) about.appendChild(window.SW.el(i ? "span" : "strong", null, line.trim()));
          });
          content.appendChild(about);
        }
        content.appendChild(window.SW.el("p", "sw-modal-text", message));
        if (points) content.appendChild(points);
        message = asker.dataset.confirmTitle;
      }
      if (asked) {
        var field = window.SW.el("label", "sw-modal-note", t("Reason (optional)"));
        note = window.SW.el("textarea", "text-plain");
        note.rows = 4; note.maxLength = 500; note.placeholder = asked;
        field.appendChild(note);
        if (content) content.appendChild(field); else content = field;
      }
      var tone = asker.dataset.confirmTone || "danger";
      window.SW.confirm(message, { ok: label, icon: icon, content: content, wide: !!note,
        focus: note, foot: note && window.SW.charsLeft(note),      // lo que queda, en la línea de los botones
        danger: tone === "danger", warn: tone === "warn",
        extra: forever ? { label: forever, value: "forever" } : undefined }).then(function (ok) {
        if (!ok) return;
        if (ok === "forever") window.SW.setHidden(f, "forever", ["1"]);
        if (note) window.SW.setHidden(f, "note", note.value.trim() ? [note.value.trim()] : []);
        f.dataset.confirmed = "1";
        if (f.requestSubmit) f.requestSubmit(submitter && submitter.form === f ? submitter : undefined);
        else f.submit();
        if (note) window.SW.setHidden(f, "note", []);      // ya enviado: el mismo formulario sirve a otros botones
      });
    });
  }
  window.SW.confirmForm = confirmForm;

  // Avisos emergentes: cerrar, y los de «hecho» y los neutros se van solos (no mientras el ratón o el foco estén
  // encima); los de cuidado y los de error se quedan hasta cerrarlos.
  // Es un componente («.toast», más abajo): también los que llegan después se preparan solos
  function wireToast(toast) {
    var timer = null;
    function close() {
      toast.classList.add("is-leaving");
      setTimeout(function () { if (toast.parentNode) toast.parentNode.removeChild(toast); }, 220);
    }
    function schedule() {
      if (toast.matches(".toast-error, .toast-warn")) return;
      clearTimeout(timer);
      timer = setTimeout(close, 6000);
    }
    var button = toast.querySelector(".toast-close");
    if (button) button.addEventListener("click", close);
    toast.addEventListener("mouseenter", function () { clearTimeout(timer); });
    toast.addEventListener("focusin", function () { clearTimeout(timer); });
    toast.addEventListener("mouseleave", schedule);
    schedule();
  }


  // La caja de los avisos (abajo a la derecha); se crea si la página no trae ninguno
  window.SW.toastBox = function () {
    var box = document.querySelector(".toasts");
    if (!box) {
      box = window.SW.el("div", "toasts");
      box.setAttribute("aria-live", "polite");
      document.body.appendChild(box);
    }
    return box;
  };
  // Un aviso desde JavaScript, como los del servidor: SW.notify(texto, tipo). El tipo, el mismo en los dos sitios:
  // "ok" (verde: hecho), "info" (azul: algo que saber), "warn" (naranja: cuidado) y "error" (rojo: no se hizo)
  // SW.notify(texto, tipo, puntos): con ``puntos`` ([{label, text, ok}]), el texto es el titular y debajo va una línea
  // por punto (✓ / ✗, la etiqueta en negrita y su texto): p. ej. la prueba de Mi perfil, canal por canal
  var TOAST_ICONS = { ok: "check-circle", info: "info", warn: "alert", error: "alert" };   // los mismos en base.html
  window.SW.notify = function (text, kind, points) {
    kind = kind || "info";
    var toast = window.SW.el("div", "toast toast-" + kind);
    toast.setAttribute("role", kind === "error" ? "alert" : "status");
    toast.appendChild(window.SW.icon(TOAST_ICONS[kind] || "info", "toast-icon"));
    var body = window.SW.el("div", "toast-text");
    if (points && points.length) {
      body.appendChild(window.SW.el("strong", "toast-title", text));
      var list = window.SW.el("ul", "toast-points");
      points.forEach(function (p) {
        var li = window.SW.el("li", p.ok === false ? "is-bad" : "is-ok");
        li.appendChild(window.SW.icon(p.ok === false ? "x" : "check-circle", "icon-sm"));
        var line = window.SW.el("span");
        if (p.label) line.appendChild(window.SW.el("strong", "", p.label));
        line.appendChild(document.createTextNode((p.label ? " " : "") + (p.text || "")));
        li.appendChild(line);
        list.appendChild(li);
      });
      body.appendChild(list);
    } else {
      body.textContent = text;
    }
    toast.appendChild(body);
    var close = window.SW.el("button", "toast-close", "\u00d7");
    close.type = "button";
    close.setAttribute("aria-label", t("Close"));
    close.title = t("Close");
    toast.appendChild(close);
    window.SW.toastBox().appendChild(toast);
  };


  // Menús emergentes (<details class="popover">): se abren hacia el lado donde caben (sin salirse de la pantalla
  // ni crear barras de desplazamiento) y se cierran al pulsar fuera o con Esc
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("popover")) return;
    if (!d.open) { d.classList.remove("is-placed"); return; }
    var body = d.querySelector(".popover-body");
    if (!body) return;
    var width = document.documentElement.clientWidth, height = document.documentElement.clientHeight;
    body.classList.remove("is-fixed");
    body.style.left = body.style.top = "";
    body.classList.add("popover-start");                  // primero, hacia la derecha desde el botón
    if (body.getBoundingClientRect().right > width - 8) {
      body.classList.remove("popover-start");             // no cabe: hacia la izquierda
      if (body.getBoundingClientRect().left < 8) body.classList.add("popover-start");
    }
    // Si no cabe hacia ningún lado (ventana estrecha, botón en medio), se sale por abajo o lo cortaría la caja de una tabla: fijo dentro de la pantalla,
    // debajo del botón o, si ahí no cabe, encima (por CSSOM, no style= en el HTML: la CSP lo permite)
    var box = body.getBoundingClientRect();
    var frame = d.closest(".table-scroll");
    frame = frame && frame.getBoundingClientRect();
    if (box.left < 8 || box.right > width - 8 || box.bottom > height - 8 ||
        (frame && (box.left < frame.left || box.right > frame.right || box.bottom > frame.bottom))) {
      var at = (d.querySelector("summary") || d).getBoundingClientRect();
      body.classList.add("is-fixed");
      body.classList.remove("popover-start");
      var w = body.offsetWidth, h = body.offsetHeight;
      body.style.left = Math.max(8, Math.min(at.left, width - w - 8)) + "px";
      body.style.top = (at.bottom + 6 + h > height - 8 && at.top - 6 - h >= 8 ? at.top - 6 - h : at.bottom + 6) + "px";
    }
    d.classList.add("is-placed");                         // ya en su sitio: se ve (antes, oculto: base.css)
  }, true);                                                // «toggle» no sube: se escucha en la captura
  // (También el menú de la cuenta, abajo en la barra lateral: details.account)
  var MENUS = "details.popover[open], details.account[open]";
  document.addEventListener("click", function (e) {
    document.querySelectorAll(MENUS).forEach(function (d) {
      if (!d.contains(e.target)) d.removeAttribute("open");
    });
  });
  // El fijo no sigue a su botón: al desplazar lo que hay debajo se cierra, para no quedarse al lado de otra fila
  window.addEventListener("scroll", function (e) {
    document.querySelectorAll("details.popover[open] > .popover-body.is-fixed").forEach(function (body) {
      if (e.target.contains(body.parentNode)) body.parentNode.removeAttribute("open");
    });
  }, true);
  // Al cambiar de página sin recargar (softnav.js), los que estuvieran abiertos se cierran: se ha elegido algo
  window.SW.closeMenus = function () {
    document.querySelectorAll(MENUS).forEach(function (d) { d.removeAttribute("open"); });
  };
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    document.querySelectorAll(MENUS).forEach(function (d) {
      d.removeAttribute("open");
      var summary = d.querySelector("summary");
      if (summary && d.contains(document.activeElement)) summary.focus();
    });
  });

  // Lo que se engancha a cada elemento de la página: al cargarla y, con SW.wire(raíz), al contenido que llega después
  // sin recargar (admin/panels.js, que además avisa con el evento «sw:content» para los scripts de cada página)

  // ------------------------------------------------------------------ Componentes
  // La base de todo lo que se engancha a la página. SW.component(selector, init) prepara cada elemento que coincide
  // con ``selector``: los que ya están y los que lleguen después por cualquier vía (navegar sin recargar, recargar
  // solo las filas, paneles, data-quiet-swap, lo que un script inserte): un MutationObserver los ve llegar, y
  // SW.wire(raíz) los prepara al momento. Cada elemento se prepara una sola vez por componente; si ``init`` devuelve
  // una función, se ejecuta cuando el elemento sale del documento (quitar escuchas de document/window, observadores…);
  // más cómodo, el segundo argumento: init(el, { on, later }) — on(document, "click", fn) se quita solo.
  // Los de un script de página se dan de baja al irse de ella (SW.leavePage), con su limpieza; los de los scripts de
  // la base (common.js, tables.js…, que no se vuelven a ejecutar) llevan { global: true }.
  // Así, un script de página no tiene que acordarse de nada: lo que prepara a mano al arrancar (querySelectorAll +
  // addEventListener) se queda sin preparar en lo que llegue después; un componente, no. Escuchas: en el propio
  // elemento (delegadas dentro de él) o, si van en document/window, quitadas en la limpieza.
  var components = [];     // { selector, init }
  var cleanups = [];       // { el, comp, fn }: lo que hay que hacer cuando el elemento se vaya

  function mountIn(root, comp) {
    if (!root || !root.querySelectorAll) return;
    var found = root.nodeType === 1 && root.matches(comp.selector) ? [root] : [];
    Array.prototype.push.apply(found, root.querySelectorAll(comp.selector));
    found.forEach(function (el) {
      var marks = el.swComponents || (el.swComponents = []);
      if (marks.indexOf(comp) >= 0) return;
      marks.push(comp);
      // El segundo argumento de init: on(destino, tipo, fn, opciones) engancha una escucha (también en document o
      // window) que se quita sola cuando el elemento se va; later(fn), algo más que hacer entonces
      var offs = [];
      var scope = {
        on: function (target, type, fn, o) {
          target.addEventListener(type, fn, o);
          offs.push(function () { target.removeEventListener(type, fn, o); });
        },
        later: function (fn) { offs.push(fn); },
      };
      var fn = null;
      try { fn = comp.init(el, scope); }
      catch (err) { setTimeout(function () { throw err; }); }     // que se vea en la consola, sin parar a los demás
      if (typeof fn === "function") offs.push(fn);
      if (offs.length) cleanups.push({ el: el, comp: comp, fn: function () { offs.splice(0).forEach(run); } });
    });
  }

  function run(fn) { try { fn(); } catch (e) { /* lo que falle al limpiar no para nada */ } }

  function unregister(comp) {
    var i = components.indexOf(comp);
    if (i < 0) return;
    components.splice(i, 1);
    for (var j = cleanups.length - 1; j >= 0; j--) {
      if (cleanups[j].comp === comp) run(cleanups.splice(j, 1)[0].fn);
    }
    Array.prototype.forEach.call(document.querySelectorAll(comp.selector), function (el) {
      if (el.swComponents) el.swComponents = el.swComponents.filter(function (c) { return c !== comp; });
    });
  }

  window.SW.component = function (selector, init, opts) {
    var comp = { selector: selector, init: init };
    components.push(comp);
    if (!(opts && opts.global)) leaving.push(function () { unregister(comp); });
    mountIn(document, comp);
    return function () { unregister(comp); };
  };
  // Para las pruebas y la consola: los componentes de ahora y los elementos que coinciden sin preparar (debe ser 0)
  window.SW.component.list = function () { return components.map(function (c) { return c.selector; }); };
  window.SW.component.pending = function () {
    var out = [];
    components.forEach(function (comp) {
      Array.prototype.forEach.call(document.querySelectorAll(comp.selector), function (el) {
        if (!el.swComponents || el.swComponents.indexOf(comp) < 0) out.push(comp.selector);
      });
    });
    return out;
  };

  // Lo que llega y lo que se va, venga de donde venga
  new MutationObserver(function (records) {
    var added = [];
    var removed = false;
    records.forEach(function (r) {
      Array.prototype.forEach.call(r.addedNodes, function (n) { if (n.nodeType === 1) added.push(n); });
      if (r.removedNodes.length) removed = true;
    });
    added.forEach(function (root) {
      if (root.isConnected) components.slice().forEach(function (comp) { mountIn(root, comp); });
    });
    if (removed) {
      for (var j = cleanups.length - 1; j >= 0; j--) {
        if (!cleanups[j].el.isConnected) run(cleanups.splice(j, 1)[0].fn);
      }
    }
  }).observe(document.documentElement, { childList: true, subtree: true });

  // Cambiar una parte de la página por otra (la de una respuesta del servidor): el único camino para hacerlo. La
  // nueva se prepara (SW.wire: los componentes y lo de SW.onWire) y se anuncia con «sw:content» (detail = la nueva)
  window.SW.swap = function (old, fresh) {
    var node = fresh.ownerDocument === document ? fresh : document.importNode(fresh, true);
    old.replaceWith(node);
    wire(node);
    document.dispatchEvent(new CustomEvent("sw:content", { detail: node }));
    return node;
  };

  // Lo que tiene ``el`` por ``content`` (HTML de la propia app, o los hijos de un elemento de otro documento), preparado
  // (SW.wire) y anunciado con «sw:content» (detail = el): una parte que llega por fetch sin cambiar la página
  window.SW.fill = function (el, content) {
    if (typeof content === "string") el.innerHTML = content;
    else el.replaceChildren.apply(el, Array.prototype.slice.call(content.childNodes));
    wire(el);
    el.dispatchEvent(new CustomEvent("sw:content", { bubbles: true, detail: el }));
    return el;
  };

  function wire(root) {
    components.slice().forEach(function (comp) { mountIn(root, comp); });
    wirers.forEach(function (fn) { fn(root); });
  }
  // Los de siempre, componentes de la base
  // Las barras que en una pantalla estrecha se deslizan de lado (la de zonas y el menú de cada una, css/layout.css y
  // admin/11-zones.css): empezaban siempre por el principio y no se veía en qué página se está
  window.SW.showCurrent = function (bar) {
    var item = bar && bar.querySelector("[aria-current], .is-current");
    if (!item || bar.scrollWidth <= bar.clientWidth) return;
    var room = bar.clientWidth - item.offsetWidth;
    bar.scrollLeft += item.getBoundingClientRect().left - bar.getBoundingClientRect().left - room / 2;
  };
  window.SW.component(".rail, .zone-nav ul", function (bar, scope) {
    window.SW.showCurrent(bar);
    scope.on(window, "resize", function () { window.SW.showCurrent(bar); });
  }, { global: true });
  // «Ir al contenido» (base.html): el foco entra en la página sin dejar el ancla en la dirección (forms.js la tomaría por
  // la de un ajuste)
  window.SW.component("[data-skip]", function (link, scope) {
    scope.on(link, "click", function (e) {
      var main = document.getElementById("main-content");
      if (!main) return;
      e.preventDefault();
      main.focus();
    });
  }, { global: true });
  // Formularios con confirmación
  window.SW.component("form.js-confirm", confirmForm, { global: true });
  // Barras de porcentaje (espacio usado…): la anchura no puede ir en un style="" (CSP), se pone aquí
  window.SW.component("[data-percent]", function (bar) {
    var p = Math.max(0, Math.min(100, parseFloat(bar.getAttribute("data-percent")) || 0));
    bar.style.width = p + "%";
  }, { global: true });
  // Partes en proporción (la barra de Estado de la seguridad, las columnas apiladas de Bloqueos → Ahora): cuánto le toca a
  // cada una viene en data-grow (flex-grow; la CSP no deja «style=» en el HTML)
  window.SW.component("[data-grow]", function (part) {
    part.style.flexGrow = String(Math.max(0, parseInt(part.getAttribute("data-grow"), 10) || 0));
  }, { global: true });
  // Columnas y barras de los gráficos pequeños: el alto en % viene en data-height; con algo, al menos data-height-min
  // (3 % si no lo dice) para que se vea; sin nada (0, .is-zero, .is-gap), nada
  window.SW.component("[data-height]", function (bar) {
    var h = Math.max(0, Math.min(100, parseFloat(bar.getAttribute("data-height")) || 0));
    var min = bar.hasAttribute("data-height-min") ? Number(bar.getAttribute("data-height-min")) || 0 : 3;
    var empty = !h || bar.classList.contains("is-zero") || bar.classList.contains("is-gap");
    bar.style.height = (empty ? 0 : Math.max(h, min)) + "%";
  }, { global: true });
  // Textos que se cortan ([data-clip]: nombres largos en una columna estrecha): en una línea y, solo si no caben, un botón
  // «…» al final que enseña el texto entero (y otro para volver a cortarlo). Se vuelve a mirar si cabe al cambiar el
  // ancho de lo que lo contiene (una columna que se ensancha). Lo que tenga dentro (un enlace) sigue igual
  window.SW.component("[data-clip]", function (el, scope) {
    var text = window.SW.el("span", "clip-text");
    while (el.firstChild) text.appendChild(el.firstChild);
    el.appendChild(text);
    var more = window.SW.el("button", "clip-more");
    more.type = "button";
    el.appendChild(more);
    function paint() {
      var open = el.classList.contains("is-open");
      var label = window.SW.t(open ? "Show less" : "Show the whole text");
      more.title = label;
      more.setAttribute("aria-label", label);
      more.setAttribute("aria-expanded", open ? "true" : "false");
      more.textContent = open ? "‹" : "…";
      more.hidden = !open && text.scrollWidth <= text.clientWidth + 1;
    }
    scope.on(more, "click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      el.classList.toggle("is-open");
      paint();
    });
    if (window.ResizeObserver) {
      // En el fotograma siguiente: enseñar u ocultar «…» puede cambiar lo que se vigila (un bucle que el navegador
      // corta con «ResizeObserver loop completed…»)
      var frame = 0;
      var watch = new ResizeObserver(function () {
        if (!frame) frame = window.requestAnimationFrame(function () { frame = 0; paint(); });
      });
      watch.observe(el.parentElement || el);
      scope.later(function () { watch.disconnect(); });
    }
    paint();
  }, { global: true });
  // Controles que envían su formulario al cambiar: un desplegable (registros por página), una casilla, una fecha (con el
  // año completo: al escribirla, «0002» ya vale para el navegador) o un fichero (al elegirlo)
  window.SW.component("[data-autosubmit]:not([data-autosubmit=typing])", function (s) {
    s.addEventListener("change", function () {
      if (s.type === "file" && !(s.files && s.files.length)) return;
      if (s.type === "date" && s.value && s.value < "1900") return;
      if (s.form) window.SW.submit(s.form);
    });
  }, { global: true });
  // Buscar al escribir: input[data-autosubmit=typing] envía su formulario (GET) al dejar de escribir (o con Intro). La
  // página que llega trae otro campo: recupera el foco y el cursor y, si mientras tanto se siguió escribiendo, lo escrito
  // (y se busca otra vez). Todas las búsquedas de una lista van así; el botón, solo sin JavaScript (<noscript>)
  var TYPING_WAIT_MS = 400;
  var typed = null;                       // en qué campo se está escribiendo: { key, value, at }
  window.SW.component("input[data-autosubmit=typing]", function (input, scope) {
    var form = input.form;
    if (!form) return;
    var key = form.getAttribute("action") + "|" + input.name;
    var timer = null;
    // Un formulario puede tener varios (Auditoría: el texto y la IP): cada uno olvida solo lo suyo
    function forget() { if (typed && typed.key === key) typed = null; }
    function note() { typed = { key: key, value: input.value, at: input.selectionStart }; }
    function askSoon() {
      clearTimeout(timer);
      timer = setTimeout(function () {
        if (input.value === input.defaultValue) return;
        note();
        form.swTyped = true;              // softnav.js: sin una entrada del historial por cada parada
        window.SW.submit(form);
      }, TYPING_WAIT_MS);
    }
    if (typed && typed.key === key) {
      var active = document.activeElement;
      if (!active || active === document.body || active.closest(".app-main") === active) {
        var at = typed.at;
        if (input.value !== typed.value) { input.value = typed.value; askSoon(); }
        input.focus({ preventScroll: true });
        if (at !== null && input.setSelectionRange) input.setSelectionRange(at, at);
      }
    }
    scope.on(input, "input", function () { note(); askSoon(); });
    scope.on(form, "submit", function () {
      clearTimeout(timer);
      if (document.activeElement === input) note(); else forget();
    });
    scope.on(document, "pointerdown", function (e) { if (e.target !== input) forget(); });
    scope.on(input, "keydown", function (e) { if (e.key === "Tab") forget(); });
    scope.later(function () { clearTimeout(timer); });
  }, { global: true });
  // Lo que no vale de un campo (.field-error: lo pinta el servidor, forms.js al comprobar o [data-form-error]): su campo
  // lo sabe también para los lectores de pantalla (aria-invalid, y el porqué en aria-describedby) mientras esté
  window.SW.component(".field-error", function (note, scope) {
    var holder = note.hidden ? null : note.closest(".has-error, label, .field");
    var control = holder && holder.querySelector("input:not([type=hidden]), select, textarea");
    if (!control) return;
    if (!note.id) note.id = "field-error-" + (fieldErrors += 1);
    var before = control.getAttribute("aria-describedby");
    control.setAttribute("aria-invalid", "true");
    control.setAttribute("aria-describedby", (before ? before + " " : "") + note.id);
    scope.later(function () {
      control.removeAttribute("aria-invalid");
      if (before) control.setAttribute("aria-describedby", before); else control.removeAttribute("aria-describedby");
    });
  }, { global: true });
  // El aviso de «no se ha guardado» de un formulario (macro form_error de _ui.html) que es de un campo (data-form-error:
  // su ``name``): además, junto a él, como en los ajustes, hasta que se cambia. Su pestaña la abre forms.js
  window.SW.component("[data-form-error]", function (box, scope) {
    var control = Array.prototype.filter.call(document.getElementsByName(box.dataset.formError), function (el) {
      return el.type !== "hidden" && !el.disabled && !el.closest("template");
    })[0];
    var holder = control && (control.closest("label") || control.closest(".field") || control.parentElement);
    if (!holder) return;
    // Donde esté escondido se abre: un desplegable o su ventana (el nombre de una ubicación)
    for (var fold = holder.closest("details"); fold; fold = fold.parentElement.closest("details")) fold.open = true;
    var dialog = holder.closest("dialog");
    if (dialog && !dialog.open) dialog.showModal();
    var note = window.SW.el("span", "field-error", box.dataset.formErrorText);
    holder.classList.add("has-error");
    holder.appendChild(note);
    var clear = function () { holder.classList.remove("has-error"); note.remove(); };
    scope.on(control, "input", clear);
    scope.on(control, "change", clear);
    scope.later(clear);
  }, { global: true });
  // Avisos emergentes: los de la página y los que lleguen después (navegar sin recargar, paneles, SW.notify)
  window.SW.component(".toast", wireToast, { global: true });
  // Copiar al portapapeles
  window.SW.component(".js-copy", function (b) {
    b.addEventListener("click", function () {
      var src = document.querySelector(b.dataset.copy);
      if (!src) return;
      // Un campo (su valor) o un bloque de texto, p. ej. un <pre> de configuración (su texto)
      window.SW.copy(src.value !== undefined ? src.value : src.textContent).then(function (ok) {
        if (!ok) return;
        var text = b.lastChild && b.lastChild.nodeType === 3 ? b.lastChild : null;   // con icono: solo el texto
        var use = !text && b.classList.contains("btn-icon") ? b.querySelector("use") : null;
        if (text) text.textContent = t("Copied");
        else if (use) {
          // Solo un icono: una ✓ un momento (y lo dice su título), y vuelve el de copiar
          var was = use.getAttribute("href"), label = b.getAttribute("title");
          use.setAttribute("href", "#i-check");
          b.setAttribute("title", t("Copied"));
          setTimeout(function () { use.setAttribute("href", was); if (label) b.setAttribute("title", label); }, 1500);
        } else b.textContent = t("Copied");
      });
    });
  }, { global: true });
  // Llevar a la vista un campo al que se llega por un ancla (#f-…: el buscador, un enlace de otra página): lo justo para
  // que se vea, sin centrarlo (con la página desde arriba, si ya se ve, no se mueve y la cabecera sigue a la vista).
  // ``fromTop``: al llegar de otra página, se empieza por arriba
  window.SW.reveal = function (el, fromTop) {
    if (!el) return;
    if (fromTop) window.scrollTo(0, 0);
    var box = el.getBoundingClientRect();
    if (box.top >= 0 && box.bottom <= window.innerHeight) return;
    el.scrollIntoView({ block: "nearest" });
  };
  // Cargar más al bajar, el disparador de todas las listas que siguen solas (la pieza [data-more-list] de abajo, el
  // explorador de archivos, la papelera, importar del directorio): llama a fn() cuando el (botón «Mostrar más») se
  // acerca a la vista (``margin``: cuánto antes); sin IntersectionObserver, nunca (queda el clic del botón). Devuelve
  // {recheck, stop}: recheck() lo vuelve a mirar tras cargar (el observador solo avisa al cambiar de estado: si las
  // filas nuevas no lo apartaron de la vista, en una pantalla alta, nunca volvería a avisar) y stop() deja de mirar.
  // ``root``: la caja con barras dentro de la que está, si no es la página (el margen solo cuenta en esa caja)
  window.SW.nearView = function (el, fn, margin, root) {
    if (!el || !("IntersectionObserver" in window)) return { recheck: function () {}, stop: function () {} };
    var observer = new IntersectionObserver(function (entries) {
      if (entries[entries.length - 1].isIntersecting) fn();
    }, { rootMargin: margin || "300px 0px", root: root || null });
    observer.observe(el);
    return {
      recheck: function () { if (el.isConnected) { observer.unobserve(el); observer.observe(el); } },
      stop: function () { observer.disconnect(); }
    };
  };
  // Listas sin páginas que siguen al bajar (Mi actividad, Recientes): [data-more-list] tiene grupos
  // ([data-more-group="<clave>"], con sus elementos dentro de [data-more-items]) y al final [data-more-row] con un
  // botón [data-more-url="<dirección del trozo siguiente>"]. Al verse el botón (o al pulsarlo) se pide ese trozo (HTML: más
  // grupos y, si queda algo, otro [data-more-row]) y se pone en su sitio; un grupo que sigue en el trozo nuevo (la misma
  // clave: el mismo día, la misma carpeta) se une al de antes. data-loaded-more en la lista hace que live.js avise con
  // «Actualizar» en vez de volver al primer trozo sin preguntar
  window.SW.component("[data-more-list]", function (list, scope) {
    function lastGroup() {
      var groups = list.querySelectorAll("[data-more-group]");
      return groups[groups.length - 1] || null;
    }
    function load(button) {
      if (!button || button.dataset.loading) return;
      button.dataset.loading = "1";
      button.disabled = true;
      window.SW.fetch(button.getAttribute("data-more-url"), { headers: { "Accept": "text/html" } })
        .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
        .then(function (html) {
          var holder = document.createElement("div");
          holder.innerHTML = html;
          var row = button.closest("[data-more-row]");
          var last = lastGroup();
          Array.prototype.slice.call(holder.children).forEach(function (child) {
            var key = child.getAttribute("data-more-group");
            if (last && key !== null && key === last.getAttribute("data-more-group")) {
              var into = last.querySelector("[data-more-items]");
              var from = child.querySelector("[data-more-items]");
              Array.prototype.slice.call(from ? from.children : []).forEach(function (item) { into.appendChild(item); });
              window.SW.wire(into);
              return;
            }
            if (row) row.before(child); else list.appendChild(child);
            if (key !== null) last = child;
            window.SW.wire(child);
          });
          if (row) row.remove();
          list.setAttribute("data-loaded-more", "1");
        })
        .catch(function () {
          delete button.dataset.loading;
          button.disabled = false;
          window.SW.error(t("Network error."));
        });
    }
    // Cada botón, mirado mientras esté: el de cada trozo nuevo llega con él (y el viejo se va)
    var watching = null;
    function watch() {
      var button = list.querySelector("[data-more-url]");
      if (watching && watching.button === button) return;
      if (watching) watching.stop();
      watching = button ? window.SW.nearView(button, function () { load(button); }) : null;
      if (watching) watching.button = button;
    }
    watch();
    var observer = new MutationObserver(watch);
    observer.observe(list, { childList: true });
    scope.on(list, "click", function (ev) {
      var button = ev.target.closest && ev.target.closest("[data-more-url]");
      if (button) load(button);
    });
    return function () { observer.disconnect(); if (watching) watching.stop(); };
  }, { global: true });
  // Lo que un script de una página quiere preparar también en el contenido que llega después (un modal, los
  // paneles): SW.onWire(fn) lo hace ya con la página y luego en cada SW.wire(raíz)
  var wirers = [];
  window.SW.onWire = function (fn) {
    wirers.push(fn);
    fn(document);
  };
  window.SW.wire = wire;
  wire(document);


  // En todas las páginas con sesión (no solo las de administración: también Mi perfil). common.js se ejecuta una
  // vez por carga, así que el oyente es del documento, no de la página
  // Renueva unas partes de la página (selectores separados por comas) con las de la página tal como está ahora en el
  // servidor (o las de ``url``: un enlace data-soft-parts, softnav.js), sin tocar lo demás (lo que se está escribiendo
  // en el formulario se queda). Las nuevas se preparan (SW.wire) y se avisa con «sw:content» (detail = la parte nueva)
  // a los scripts de la página. Las zonas con barra de dentro que llevan id y data-keep-scroll siguen donde estaban
  // Los selectores de una lista separada por comas, sin partir los de dentro de paréntesis (:is(a, b), :has(…))
  function splitSelectors(text) {
    var out = [];
    var depth = 0;
    var start = 0;
    for (var i = 0; i < text.length; i++) {
      var c = text.charAt(i);
      if (c === "(") depth++;
      else if (c === ")") depth--;
      else if (c === "," && depth === 0) { out.push(text.slice(start, i)); start = i + 1; }
    }
    out.push(text.slice(start));
    return out.map(function (s) { return s.trim(); }).filter(Boolean);
  }
  // Una página como documento. Una respuesta que no es una página (un error, otra cosa) queda en uno vacío: nada que
  // cambiar (0 partes; quien llama decide)
  function pageDocument(url) {
    return window.SW.page(url || location.pathname + location.search).then(function (res) {
      return res.ok && (res.headers.get("Content-Type") || "").indexOf("text/html") >= 0 ? res.text() : "";
    }).then(function (html) { return new DOMParser().parseFromString(html, "text/html"); });
  }
  function swapParts(selectors, url) {
    return pageDocument(url).then(function (fresh) {
      var found = 0;
      splitSelectors(selectors).forEach(function (sel) {
        sel = sel.trim();
        var now = sel && document.querySelector(sel);
        var next = sel && fresh.querySelector(sel);
        if (!now || !next) return;
        var scrolls = {};
        now.querySelectorAll("[data-keep-scroll][id]").forEach(function (el) { scrolls[el.id] = el.scrollTop; });
        window.SW.swap(now, next);
        Object.keys(scrolls).forEach(function (id) {
          var el = document.getElementById(id);
          if (el) el.scrollTop = scrolls[id];
        });
        found++;
      });
      return found;
    });
  }
  window.SW.swapParts = swapParts;
  // Tras una acción que ya está hecha: si la petición de la página se corta (un cambio de red), se repite una vez, y si
  // tampoco llega se dice; callarlo dejaría a la vista lo de antes como si la acción no hubiera hecho nada
  var RETRY_MS = 500;
  function swapAfterAction(selectors) {
    swapParts(selectors).catch(function () {
      return new Promise(function (resolve) { setTimeout(resolve, RETRY_MS); }).then(function () { return swapParts(selectors); });
    }).catch(function () { window.SW.notify(t("The page could not be updated. Reload it to see the change."), "error"); });
  }
  window.SW.swapAfterAction = swapAfterAction;
  window.SW.pageDocument = pageDocument;
  window.SW.splitSelectors = splitSelectors;

  // Ordenar arrastrando, una pieza para todas las listas que se ordenan (los grupos de la extensión de VS Code, las
  // métodos de inicio de sesión, las columnas del explorador y su tabla de lo de serie, las piezas de Inicio): ``root`` contiene
  // los elementos que se mueven (``o.items``, un selector). Opciones:
  //   on        el ``on`` del componente (las escuchas se van con él)
  //   handle    el asa (selector): solo desde ahí empieza un arrastre (si ``o.anywhere``, desde toda la pieza menos
  //             campos y otros botones) y, con el foco en ella, ↑ ↓ (o Alt+↑ ↓) la mueve; sin asa, la pieza entera
  //             (la que tenga draggable)
  //   axis      "y" (de serie), "x" o "grid": qué mitad de la de debajo dice delante o detrás
  //   live      true = la pieza se mueve mientras se arrastra; si no, una raya (.is-drop-before/-after, o .is-drop
  //             en una zona vacía) dice dónde caerá y se mueve al soltar
  //   spot(e, dragging)   → {over, after} o {zone} o null (no cae ahí); de serie, otra pieza del mismo padre
  //   place(item, at)     ponerla (de serie, delante o detrás de at.over)
  //   siblings(item)      con el teclado, entre cuáles se mueve (de serie, las del mismo padre)
  //   enabled()           si ahora se puede (Inicio: solo al personalizar)
  //   type, key(item)     el tipo y el dato del arrastre (de serie text/plain y nada)
  //   moved(item)         después de cada cambio (soltar o teclado): escribir su campo, avisar…
  // La pieza que se arrastra lleva .is-dragging
  window.SW.reorder = function (root, o) {
    var on = o.on;
    var dragging = null;
    var dropped = false;
    var marked = [];
    var itemOf = function (el) {
      var item = el && el.closest ? el.closest(o.items) : null;
      return item && root.contains(item) ? item : null;
    };
    var ready = function () { return !o.enabled || o.enabled(); };
    var clear = function () {
      marked.forEach(function (el) { el.classList.remove("is-drop-before", "is-drop-after", "is-drop"); });
      marked = [];
    };
    var mark = function (el, cls) { el.classList.add(cls); marked.push(el); };
    var after = function (el, e) {
      var r = el.getBoundingClientRect();
      if (o.axis === "x") return e.clientX > r.left + r.width / 2;
      if (o.axis === "grid") {
        return (e.clientY - r.top) > r.height / 2 || ((e.clientY - r.top) > r.height / 4 && (e.clientX - r.left) > r.width / 2);
      }
      return e.clientY > r.top + r.height / 2;
    };
    var spot = o.spot || function (e) {
      var over = itemOf(e.target);
      if (!over || over === dragging || over.parentNode !== dragging.parentNode) return null;
      return { over: over, after: after(over, e) };
    };
    var place = o.place || function (item, at) {
      at.over.parentNode.insertBefore(item, at.after ? at.over.nextSibling : at.over);
    };
    var siblings = o.siblings || function (item) {
      return Array.prototype.filter.call(item.parentNode.children, function (el) { return el.matches(o.items); });
    };
    if (o.handle && !o.anywhere) {
      // Solo desde el asa: la pieza se puede arrastrar mientras se pulsa en ella
      on(root, "pointerdown", function (e) {
        var grip = e.target.closest && e.target.closest(o.handle);
        var item = grip && !grip.disabled && itemOf(grip);
        if (item && ready()) item.draggable = true;
      });
      on(document, "pointerup", function () {
        Array.prototype.forEach.call(root.querySelectorAll(o.items), function (el) { if (el !== dragging) el.draggable = false; });
      });
    }
    on(root, "dragstart", function (e) {
      var item = itemOf(e.target);
      if (!item || !item.draggable || !ready()) return;
      if (o.anywhere && e.target.closest("input, select, textarea, button:not(" + o.handle + ")")) { e.preventDefault(); return; }
      dragging = item;
      dropped = false;
      item.classList.add("is-dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData(o.type || "text/plain", o.key ? o.key(item) : "");
    });
    on(root, "dragover", function (e) {
      if (!dragging) return;
      var at = spot(e, dragging);
      clear();
      if (o.live) {
        e.preventDefault();
        if (at && at.over) place(dragging, at);
        return;
      }
      if (!at) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (at.over) mark(at.over, at.after ? "is-drop-after" : "is-drop-before");
      else if (at.zone) mark(at.zone, "is-drop");
    });
    on(root, "drop", function (e) {
      if (!dragging) return;
      e.preventDefault();
      if (o.live) { dropped = true; return; }
      var at = spot(e, dragging);
      clear();
      if (!at) return;
      place(dragging, at);
      dropped = true;
    });
    on(root, "dragend", function () {
      if (!dragging) return;
      var item = dragging;
      item.classList.remove("is-dragging");
      if (o.handle && !o.anywhere) item.draggable = false;
      dragging = null;
      clear();
      if (dropped || o.live) o.moved(item);
    });
    if (o.handle) {
      on(root, "keydown", function (e) {
        var grip = e.target.closest && e.target.closest(o.handle);
        if (!grip || (e.key !== "ArrowUp" && e.key !== "ArrowDown") || !ready()) return;
        var item = itemOf(grip);
        var list = item ? siblings(item) : [];
        var at = list.indexOf(item), to = at + (e.key === "ArrowUp" ? -1 : 1);
        if (at < 0 || to < 0 || to >= list.length) return;
        e.preventDefault();
        place(item, { over: list[to], after: to > at });
        grip.focus();
        o.moved(item);
      });
    }
  };

  // Acciones que no recargan la página (form[data-quiet]: probar, ocultar un resultado, buscar, desconectar…; norma
  // del proyecto: una acción nunca recarga la página): se envían por detrás, su aviso sale como toast y, si fue
  // bien, data-quiet-swap = las partes que se renuevan (swapParts). El botón
  // queda desactivado mientras tanto. En captura, antes que la navegación sin recarga (softnav.js). Si la respuesta
  // no es JSON (o falla la red), el envío de siempre
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form[data-quiet]") || !window.fetch) return;
    var button = e.submitter || null;
    // Con js-confirm, primero la pregunta (confirmForm la hace y vuelve a enviar con data-confirmed); salvo un botón de
    // fuera (form= + formaction, como los de form_button) que no pregunta nada: ese, directamente
    if (form.classList.contains("js-confirm") && form.dataset.confirmed !== "1") {
      var own = button && button.form === form && button.dataset.confirm;
      if (own || form.dataset.confirm || !(button && button.hasAttribute("formaction"))) return;
    }
    delete form.dataset.confirmed;
    e.preventDefault();
    e.stopPropagation();
    // A donde va: la del botón si lleva formaction (un botón de fuera que envía este formulario oculto)
    var url = button && button.hasAttribute("formaction") ? button.formAction : form.action;
    if (button) { if (button.disabled) return; button.disabled = true; button.setAttribute("aria-busy", "true"); }
    var done = function () { if (button) { button.disabled = false; button.removeAttribute("aria-busy"); } };
    var body;
    try { body = new FormData(form, button || undefined); } catch (err) { body = new FormData(form); }   // con el botón
    if (button && button.name && !body.has(button.name)) body.append(button.name, button.value);
    var fallback = function () { form.action = url; form.submit(); };   // el envío de siempre, a la misma dirección
    window.SW.fetch(url, { method: "POST", body: body }).then(function (res) {
      var json = (res.headers.get("content-type") || "").indexOf("json") >= 0;
      return json ? res.json() : null;
    }).then(function (data) {
      done();
      if (!data) { fallback(); return; }
      if (data.message || data.error) window.SW.notify(data.message || data.error, data.ok === false || data.error ? "error" : "ok", data.points);
      if (form.dataset.quietSwap) swapAfterAction(form.dataset.quietSwap);
      // Quien la abrió puede querer saber que fue bien (cerrar su ventana): «sw:quiet-done» en el formulario
      if (data.ok !== false && !data.error) form.dispatchEvent(new CustomEvent("sw:quiet-done", { bubbles: true, detail: data }));
    }).catch(function () { done(); fallback(); });
  }, true);

  // F5 (recargar) enseña lo que manda el servidor, nunca lo que había en la página: Chrome y Firefox vuelven a poner
  // en los controles lo escrito o elegido antes de recargar (sin guardar, y sin que la barra de guardar lo vea). Al
  // recargar, cada control de la página vuelve al valor con el que llegó (defaultValue / defaultChecked /
  // defaultSelected): los de los formularios y los sueltos. Solo en la carga de la web (common.js no se vuelve a
  // ejecutar al navegar sin recargar). Lo usan también admin/forms.js (borradores) y quien lo necesite: SW.reloaded
  function fromServer(root) {
    Array.prototype.forEach.call(root.querySelectorAll("input, select, textarea"), function (el) {
      if (el.type === "file") return;
      if (el.type === "checkbox" || el.type === "radio") el.checked = el.defaultChecked;
      else if (el.tagName === "SELECT") Array.prototype.forEach.call(el.options, function (o) { o.selected = o.defaultSelected; });
      else el.value = el.defaultValue;
    });
  }
  var reloaded = false;
  try {
    var navEntry = performance.getEntriesByType("navigation")[0];
    reloaded = Boolean(navEntry && navEntry.type === "reload");
  } catch (e) { /* sin la API: como siempre */ }
  window.SW.reloaded = reloaded;
  window.SW.fromServer = fromServer;
  if (reloaded) fromServer(document);
})();
