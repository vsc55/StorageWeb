// Visor (files/view.html): texto (numerar y ajustar líneas, que se recuerda en este navegador, copiar todo y, en un archivo
// grande, las partes que se añaden solas al bajar o al subir) y diagramas Mermaid de los .md, que se dibujan cada uno
// en un marco aislado (/diagram-frame, diagram-frame.js).
// El visor (div.viewer) es un componente (SW.component, common.js): se prepara también si llega sin recargar, y lo que engancha
// fuera de él (document, window) se va con él.
(function () {
  "use strict";
  var t = window.SW.t;
  window.SW.component("div.viewer", function (root, scope) {

  // ------------------------------------------------------------------ texto
  var box = document.getElementById("viewer-text");

  /** Un interruptor de la barra que se recuerda en este navegador (``key``): ``apply(on)`` al empezar y al cambiarlo. */
  function remembered(id, key, byDefault, apply) {
    var input = document.getElementById(id);
    if (!input || input.disabled) return;
    var stored = window.SW.store(key);
    input.checked = stored === "1" || stored === "0" ? stored === "1" : byDefault;
    apply(input.checked);
    input.addEventListener("change", function () {
      apply(input.checked);
      window.SW.store(key, input.checked ? "1" : "0");
    });
  }

  if (box) {
    remembered("viewer-wrap", "storageweb.viewer.wrap", false, function (on) { box.classList.toggle("is-wrapped", on); });
    remembered("viewer-numbers", "storageweb.viewer.numbers", true, function (on) { box.classList.toggle("no-numbers", !on); });
    var copy = document.getElementById("viewer-copy");
    if (copy) {
      copy.addEventListener("click", function () {
        var text = Array.prototype.map.call(box.children, function (li) { return li.textContent; }).join("\n");
        window.SW.copy(text).then(function (ok) { if (ok) copy.querySelector("span").textContent = t("Copied"); });
      });
    }
  }

  // ------------------------------------------------------------------ imágenes, PDF, vídeo y audio
  // Una imagen se ve entera en la ventana; pulsarla la pone a su tamaño real (y otra vez, de vuelta)
  var imageButton = document.getElementById("viewer-image");
  if (imageButton) {
    imageButton.addEventListener("click", function () {
      var zoomed = imageButton.classList.toggle("is-zoomed");
      imageButton.setAttribute("aria-pressed", zoomed ? "true" : "false");
    });
  }
  // Si el navegador no sabe abrirlo (un códec que no tiene, una imagen rota), el aviso con la descarga. El error
  // puede llegar antes que este script: se mira también cómo quedó
  var media = document.querySelector(".viewer-media img, .viewer-media video, .viewer-media audio");
  var mediaError = document.getElementById("viewer-media-error");
  if (media && mediaError) {
    var failed = function () {
      media.hidden = true;
      if (imageButton) imageButton.hidden = true;
      mediaError.hidden = false;
    };
    media.addEventListener("error", failed);
    if (media.tagName === "IMG" ? (media.complete && media.naturalWidth === 0) : media.error) failed();
  }

  // Un log grande se abre por el final: se baja hasta la última línea (después de ajustar las líneas)
  if (box && box.hasAttribute("data-scroll-end") && box.lastElementChild) {
    box.lastElementChild.scrollIntoView({ block: "end" });
  }
  if (box && box.hasAttribute("data-part-url")) parts();

  // ------------------------------------------------------------------ archivo grande, por partes
  // Al acercarse al final (o al principio) de lo que se ve, se pide la parte siguiente (o la anterior) con ?fragment=text y se
  // añade: el archivo se lee entero bajando, sin botones. Hasta data-loaded-max bytes en la página (más, el navegador
  // iría muy lento): ahí vuelven Parte anterior / Parte siguiente, que abren otra parte en su lugar
  function parts() {
    var url = box.getAttribute("data-part-url");
    var start = +box.dataset.start, end = +box.dataset.end, size = +box.dataset.size;
    var most = +box.dataset.loadedMax;
    var line = box.dataset.line ? +box.dataset.line : null;
    var label = document.getElementById("viewer-window-label");
    var busy = false, stopped = false;
    root.classList.add("is-continuous");

    function numbers() { if (line !== null) box.style.counterReset = "line " + (line - 1); }
    numbers();

    function sentinel(where) {
      var el = window.SW.el("div", "viewer-more muted small", t("Loading…"));
      box[where](el);
      return el;
    }
    var above = sentinel("before"), below = sentinel("after");
    var watchAbove, watchBelow;

    function sync() {
      above.hidden = stopped || start <= 0;
      below.hidden = stopped || end >= size;
      // Los botones, por si se llega al máximo: siguen desde lo que ya se ve
      root.querySelectorAll("[data-part-step]").forEach(function (a) {
        var back = a.getAttribute("data-part-step") === "back";
        var link = new URL(a.href);   // con lo que ya lleva (?next=, de dónde se vino)
        link.searchParams.delete("from_byte");
        link.searchParams.delete("before_byte");
        link.searchParams.set(back ? "before_byte" : "from_byte", String(back ? start : end));
        a.href = link.pathname + link.search;
        a.classList.toggle("is-disabled", back ? start <= 0 : end >= size);
      });
      // Principio y Final siempre sirven: si ya están en la página, llevan allí (el clic de abajo)
      root.querySelectorAll("[data-part-go]").forEach(function (a) {
        a.classList.remove("is-disabled");
        a.removeAttribute("aria-disabled");
        a.removeAttribute("tabindex");
      });
    }

    function stop() {
      stopped = true;
      root.classList.remove("is-continuous");
      if (watchAbove) watchAbove.stop();
      if (watchBelow) watchBelow.stop();
      sync();
    }

    /** La caja del texto si se desplaza ella sola (con sitio, files.css); si no, null: la página. */
    var own = box.closest(".viewer-scroll");
    function inner() {
      var y = own && window.getComputedStyle(own).overflowY;
      return (y === "auto" || y === "scroll") && own.scrollHeight > own.clientHeight ? own : null;
    }
    /** Lo que se desplaza: donde se corrige la posición al añadir por encima. */
    function scroller() { return inner() || document.scrollingElement || document.documentElement; }

    function load(up) {
      if (busy || stopped || (up ? start <= 0 : end >= size)) return;
      if (end - start >= most) { stop(); return; }
      busy = true;
      var query = (up ? "&before_byte=" + start : "&from_byte=" + end) + "&seen_range=" + start + "-" + end;
      window.SW.getJSON(url + query).then(function (part) {
        var holder = document.createElement("ol");
        holder.innerHTML = part.html;
        var count = holder.children.length;
        var fragment = document.createDocumentFragment();
        while (holder.firstChild) fragment.appendChild(holder.firstChild);
        if (up) {
          var anchor = box.firstElementChild, box0 = scroller(), top0 = anchor ? anchor.getBoundingClientRect().top : 0;
          box.insertBefore(fragment, box.firstChild);
          if (anchor) box0.scrollTop += anchor.getBoundingClientRect().top - top0;   // lo que se leía, en su sitio
          start = part.start;
          line = part.line !== null && part.line !== undefined ? part.line : (line !== null ? line - count : null);
          numbers();
        } else {
          box.appendChild(fragment);
          end = part.end;
        }
        if (label && part.label) label.textContent = part.label;
        busy = false;
        sync();
        if (watchAbove) watchAbove.recheck();
        if (watchBelow) watchBelow.recheck();
      }).catch(function () { busy = false; stop(); });
    }

    // Principio y Final: si ya están en la página, se va allí sin cargarla de nuevo
    scope.on(root, "click", function (e) {
      var go = e.target.closest && e.target.closest("[data-part-go]");
      if (!go) return;
      var first = go.getAttribute("data-part-go") === "start";
      if (first ? start > 0 : end < size) return;
      e.preventDefault();
      var target = first ? box.firstElementChild : box.lastElementChild;
      if (target) target.scrollIntoView({ block: first ? "start" : "end" });
    });

    sync();
    var area = inner();
    watchBelow = window.SW.nearView(below, function () { load(false); }, "800px 0px", area);
    watchAbove = window.SW.nearView(above, function () { load(true); }, "800px 0px", area);
  }

  // ------------------------------------------------------------------ colores del código (highlight.js)
  // Solo si la página lo cargó (preview.highlight). highlight.js escapa el texto y solo añade <span class="hljs-…">

  /** Parte el HTML coloreado en líneas, cerrando al final de cada una los <span> abiertos y abriéndolos en la
   * siguiente (un comentario o una cadena de varias líneas). */
  function splitLines(html) {
    var lines = [], open = [], line = "", last = 0, m;
    var re = /<span[^>]*>|<\/span>|\n/g;
    while ((m = re.exec(html))) {
      line += html.slice(last, m.index);
      last = re.lastIndex;
      if (m[0] === "\n") {
        lines.push(line + "</span>".repeat(open.length));
        line = open.join("");
      } else if (m[0] === "</span>") {
        open.pop();
        line += m[0];
      } else {
        open.push(m[0]);
        line += m[0];
      }
    }
    lines.push(line + html.slice(last));
    return lines;
  }

  function colorize(text, lang) {
    try {
      return window.hljs.highlight(text, { language: lang, ignoreIllegals: true }).value;
    } catch (e) {
      return null;   // un lenguaje raro o un fallo de la biblioteca: se queda sin colores
    }
  }

  var hljs = window.hljs;
  if (hljs && box && box.dataset.lang && hljs.getLanguage(box.dataset.lang)) {
    var items = box.children;
    var source = Array.prototype.map.call(items, function (li) { return li.textContent; }).join("\n");
    var colored = colorize(source, box.dataset.lang);
    var lines = colored === null ? [] : splitLines(colored);
    if (lines.length === items.length) {
      // Cada línea es una rejilla (número | texto): el texto coloreado va en un solo elemento
      for (var i = 0; i < items.length; i++) items[i].innerHTML = '<span class="code-text">' + lines[i] + "</span>";
      box.classList.add("hljs");
    }
  }
  if (hljs) {
    // Los bloques de código de un .md (```python…); los de Mermaid son diagramas y no se tocan
    document.querySelectorAll("article.md pre > code[class*='language-']").forEach(function (code) {
      if (code.closest(".md-diagram")) return;
      var lang = (code.className.match(/language-([\w+#.-]+)/) || [])[1];
      if (!lang || !hljs.getLanguage(lang)) return;
      var html = colorize(code.textContent, lang);
      if (html !== null) {
        code.innerHTML = html;
        code.classList.add("hljs");
      }
    });
  }

  // ------------------------------------------------------------------ diagramas
  var article = document.querySelector("article.md[data-diagram-frame]");
  if (!article) return;

  function dark() {
    var theme = document.documentElement.getAttribute("data-theme");
    if (theme === "dark") return true;
    if (theme === "light") return false;
    return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  }

  var frames = [];
  var url = article.getAttribute("data-diagram-frame") + (dark() ? "?dark=1" : "");
  article.querySelectorAll(".md-diagram").forEach(function (holder) {
    var code = holder.querySelector("code");
    if (!code) return;
    var frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "allow-scripts");   // y la CSP del marco: origen opaco, sin la sesión
    frame.setAttribute("title", t("Diagram"));
    frame.setAttribute("referrerpolicy", "no-referrer");
    frame.className = "md-diagram-frame";
    frame.src = url;
    holder.appendChild(frame);
    frames.push({ holder: holder, frame: frame, code: code.textContent });
  });

  scope.on(window, "message", function (e) {
    var item = null;
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].frame.contentWindow === e.source) { item = frames[i]; break; }
    }
    var data = e.data || {};
    if (!item || data.sw !== "diagram") return;
    if (data.type === "ready") {
      item.frame.contentWindow.postMessage({ sw: "diagram", type: "render", code: item.code }, "*");
    } else if (data.type === "size" && typeof data.height === "number") {
      item.frame.style.height = Math.min(Math.max(Math.round(data.height), 40), 4000) + "px";
      item.holder.classList.add("is-drawn");
    } else if (data.type === "error") {
      item.frame.remove();
      var note = document.createElement("p");
      note.className = "md-diagram-error";
      note.textContent = t("This diagram could not be drawn: %(error)s", { error: String(data.message || "") });
      item.holder.insertBefore(note, item.holder.firstChild);
    }
  });
  });
})();
