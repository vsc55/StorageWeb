// El final de «Probar SSO» en su ventana (admin/settings/auth/sso_test_done.html): dice si salió bien, avisa a la
// página de StorageWeb que la abrió (admin/signin.js pide el resultado y lo pone en su pestaña) y se cierra a los pocos
// segundos (o con «Cerrar»). Sin ella (se abrió en la misma pestaña, o se cerró), va a la pestaña con el resultado.
(function () {
  "use strict";
  var box = document.getElementById("sso-test-done");
  if (!box) return;
  var opener = null;
  try { opener = window.opener && window.opener.location.origin === location.origin ? window.opener : null; }
  catch (e) { opener = null; }      // de otro sitio: no se le avisa
  if (!opener) { location.replace(box.dataset.full); return; }
  opener.postMessage({ swSsoTest: box.dataset.testId }, location.origin);
  var close = box.querySelector("[data-close]");
  var see = box.querySelector("[data-see]");
  close.hidden = false;
  if (see) see.hidden = true;                 // el resultado ya está en la página que la abrió
  box.querySelector("[data-closing]").hidden = false;
  close.addEventListener("click", function () { window.close(); });
  setTimeout(function () { window.close(); }, 4000);
})();
