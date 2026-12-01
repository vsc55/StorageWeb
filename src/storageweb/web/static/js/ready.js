// El último script de base.html: los anteriores ya se ejecutaron (y esperaron a las hojas de estilo), así que la
// página está montada; se enseña (guards.NO_FLASH_STYLE la oculta mientras tanto, como mucho 2 s).
//
// Salvo que una hoja de estilos no llegara (el servidor de desarrollo reiniciándose tras un cambio, un corte de red):
// el navegador pinta sin ella y se verían la página sin estilos y los iconos enormes. Entonces sigue oculta, también
// pasados esos 2 s, y la hoja se vuelve a pedir cada segundo; cuando llega, se enseña. A los 15 s, como esté.
(function () {
  "use strict";
  var root = document.documentElement;
  function show() {
    if (root.classList.contains("sw-ready")) return;
    root.style.animation = "";
    root.classList.add("sw-ready");
    if (window.performance && performance.mark) performance.mark("sw-ready");   // cuándo se vio (depurar, tests)
  }
  // Cuando se ejecuta este script, cada hoja del <head> ya cargó o falló. Una que falló puede tener .sheet igualmente
  // (Chrome/Edge), pero sin reglas que leer (SecurityError): las nuestras son del mismo origen y nunca están vacías
  function loaded(link) {
    try { return Boolean(link.sheet && link.sheet.cssRules.length); } catch (e) { return false; }
  }
  // Las que añade un script después (data-sw-late: la de debug.js) aún pueden estar llegando: las espera él
  var failed = Array.prototype.filter.call(document.querySelectorAll('link[rel="stylesheet"]:not([data-sw-late])'),
                                           function (link) { return !loaded(link); });
  if (!failed.length) { show(); return; }
  root.style.animation = "none";        // sin el tope de 2 s de NO_FLASH_STYLE (CSSOM: lo permite la CSP)
  var pending = failed.length;
  var deadline = Date.now() + 15000;
  // Otra igual al lado (la original se queda: quien escuche sus avisos los sigue recibiendo); si también falla, se
  // quita y se prueba otra
  function retry(link) {
    var fresh = link.cloneNode();
    fresh.setAttribute("data-sw-late", "");
    fresh.addEventListener("load", function () { if (--pending === 0) show(); });
    fresh.addEventListener("error", function () {
      fresh.remove();
      if (Date.now() > deadline) show();
      else setTimeout(function () { retry(link); }, 1000);
    });
    link.after(fresh);
  }
  failed.forEach(retry);
  setTimeout(show, 15000);
})();
