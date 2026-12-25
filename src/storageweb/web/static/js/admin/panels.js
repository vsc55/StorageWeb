// Vista Paneles (usuarios, grupos, roles): la lista a la izquierda y la ficha del elegido a la derecha.
//
// * Al abrir la página, la lista (que en pantallas grandes se desplaza por su cuenta, css/admin/15-paneles.css) enseña el elegido
//   aunque esté abajo.
// * Con data-partial en .master-detail (los tres), elegir otro, cambiar de pestaña y los formularios de la ficha y de
//   la lista (guardar, la estrella, borrar) no recargan la página: se piden por detrás y se cambia solo .page,
//   con la dirección al día (Atrás y Adelante también van por aquí), la lista donde estaba y los avisos de siempre.
//   Si la respuesta no es este mismo panel (un error al guardar, otra página), se enseña tal cual, como al navegar.
(function () {
  "use strict";

  function reveal(list) {
    var item = list && list.querySelector(".panel-item.is-selected");
    if (!item || list.scrollHeight <= list.clientHeight) return;     // en móvil la lista no se desplaza
    var box = list.getBoundingClientRect();
    var at = item.getBoundingClientRect();
    if (at.top < box.top || at.bottom > box.bottom) {
      list.scrollTop += at.top - box.top - (list.clientHeight - at.height) / 2;
    }
  }

  // La lista enseña el elegido: la de la página y la de cada panel que llega (un componente)
  window.SW.component(".panel-list", reveal);

  var panel = document.querySelector(".page > .master-detail[data-partial]");
  if (!panel || !window.fetch || !window.DOMParser || !history.pushState) return;
  var here = location.pathname;          // la ruta del panel: solo esta se carga sin recargar
  var busy = null;
  // softnav.js deja a este panel sus entradas del historial ({panel: true}) mientras se está en él
  window.SW.panelPath = here;
  window.SW.onLeave(function () { if (busy) busy.abort(); if (window.SW.panelPath === here) window.SW.panelPath = null; });

  function samePanel(url) {
    return url.origin === location.origin && url.pathname === here;
  }

  // La ficha con cambios sin guardar pregunta antes de cambiarla por otra (como al ir a otra página: softnav.js)
  function mayLeave() {
    if (!window.SW.pageDirty()) return Promise.resolve(true);
    return window.SW.confirm(window.SW.t("Leave this page? The changes you made will be lost."), { ok: window.SW.t("Leave"), danger: true });
  }

  // La página entera, como si se hubiera navegado (errores al guardar, otra página)
  function showWhole(html, url) {
    if (url) history.replaceState(null, "", url);
    document.open();
    document.write(html);
    document.close();
  }

  function swap(doc, focusDetail) {
    var page = document.querySelector(".page");
    var fresh = doc.querySelector(".page");
    if (!page || !fresh || !fresh.querySelector(".master-detail[data-partial]")) return false;
    var oldList = page.querySelector(".panel-list");
    var scroll = oldList ? oldList.scrollTop : 0;
    fresh = window.SW.swap(page, fresh);          // preparada (componentes) y anunciada (sw:content)
    document.title = doc.title;
    var list = fresh.querySelector(".panel-list");
    if (list) {
      list.scrollTop = scroll;                    // donde estaba; y el elegido, a la vista
      reveal(list);
    }
    // Los avisos que trae la respuesta («Cambios guardados»…), abajo a la derecha como siempre
    var toasts = doc.querySelector(".toasts");
    if (toasts) {
      var box = window.SW.toastBox();
      Array.prototype.slice.call(toasts.children).forEach(function (toast) {
        box.appendChild(toast);
      });
    }
    if (focusDetail) {
      var title = fresh.querySelector(".panel-detail .panel-detail-title");
      if (title) {
        title.setAttribute("tabindex", "-1");
        title.focus({ preventScroll: true });
      }
    }
    return true;
  }

  function load(url, options, push, focusDetail) {
    if (busy) busy.abort();
    busy = new AbortController();
    var detail = document.querySelector(".panel-detail");
    if (detail) detail.classList.add("is-loading");
    var request = Object.assign({ signal: busy.signal }, options || {});
    return window.SW.page(url, request).then(function (response) {
      return response.text().then(function (html) {
        busy = null;
        var final = new URL(response.url);
        var doc = new DOMParser().parseFromString(html, "text/html");
        if (response.ok && samePanel(final) && swap(doc, focusDetail)) {
          // Marcadas también para softnav.js: si se vuelve aquí con Atrás desde otra página, las sabe cargar
          if (push) history.pushState({ soft: true, panel: true }, "", final.href);
          else history.replaceState({ soft: true, panel: true }, "", final.href);
        } else {
          showWhole(html, final.href);
        }
      });
    }).catch(function (error) {
      if (error && error.name === "AbortError") return;
      // Sin conexión o un fallo de red: como antes, navegando
      if (!options || !options.method || options.method === "GET") location.href = url;
      else window.SW.error(window.SW.t("Could not connect to the server."));
    }).finally(function () {
      var now = document.querySelector(".panel-detail");
      if (now) now.classList.remove("is-loading");
    });
  }

  // Enlaces de la lista y de las pestañas (y cualquier otro a este mismo panel dentro de él)
  window.SW.pageOn(document, "click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var link = e.target.closest && e.target.closest(".master-detail[data-partial] a[href]");
    if (!link || link.target || link.hasAttribute("download")) return;
    var url = new URL(link.href, location.href);
    if (!samePanel(url)) return;
    e.preventDefault();
    mayLeave().then(function (yes) { if (yes) load(url.href, null, true, !!link.closest(".panel-list")); });
  });

  // Formularios POST del panel (guardar, la estrella, borrar…): después de su confirmación (common.js la pide antes
  // y vuelve a enviar el formulario con requestSubmit, que vuelve a pasar por aquí)
  window.SW.pageOn(document, "submit", function (e) {
    if (e.defaultPrevented) return;
    var form = e.target;
    var submitter = e.submitter;
    var inPanel = form.closest(".master-detail[data-partial]") ||
                  (submitter && submitter.closest(".master-detail[data-partial]"));
    if (!inPanel || (form.method || "").toLowerCase() !== "post") return;
    var action = new URL(form.action, location.href);
    if (action.origin !== location.origin) return;
    e.preventDefault();
    var data = new FormData(form);
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    // El formulario de la ficha guarda lo escrito; cualquier otra acción (Desactivar, la estrella…) lo perdería
    (form.hasAttribute("data-record") ? Promise.resolve(true) : mayLeave()).then(function (yes) {
      if (yes) load(action.href, { method: "POST", body: data }, true, false);
    });
  });

  window.SW.pageOn(window, "popstate", function (e) {
    if (e.state && e.state.panel && location.pathname === here) load(location.href, null, false, false);
  });
})();
