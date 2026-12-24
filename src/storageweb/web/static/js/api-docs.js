// @ts-check
// El explorador de la API (/api/v1/docs, web/views/api_docs.py): Scalar (static/vendor/scalar) con la especificación
// de este servidor. Nada sale de aquí: sin telemetría, sin fuentes ni proxy de fuera, sin el asistente ni el cliente
// de scalar.com (y la CSP de la página solo deja conectar con este servidor).
//
// «Probar» va a la API de este servidor: con el token que se escriba en Authentication o, sin token, con la propia
// sesión; entonces lo que cambia algo necesita X-CSRF-Token, que se añade aquí (customFetch).
(function () {
  "use strict";
  const box = document.getElementById("api-docs");
  const scalar = /** @type {any} */ (window).Scalar;
  if (!box || !scalar) return;
  const csrf = box.dataset.csrf || "";
  const theme = box.dataset.theme;
  const dark = theme === "dark" ||
    (theme !== "light" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);

  /** fetch de Scalar: a este servidor, con la sesión y su token CSRF si no lleva un token de API. */
  function sameOriginFetch(input, init) {
    const request = new Request(input, init);
    if (new URL(request.url, location.href).origin !== location.origin) return fetch(request);
    const headers = new Headers(request.headers);
    if (!headers.has("Authorization") && csrf) headers.set("X-CSRF-Token", csrf);
    return fetch(new Request(request, { headers, credentials: "same-origin" }));
  }

  scalar.createApiReference(box, {
    url: box.dataset.openapiUrl,
    customFetch: sameOriginFetch,
    darkMode: dark,
    withDefaultFonts: false,
    telemetry: false,
    hideClientButton: true,
    showDeveloperTools: "never",
    agent: { disabled: true },
    documentDownloadType: "yaml",
    defaultHttpClient: { targetKey: "shell", clientKey: "curl" },
    authentication: { preferredSecurityScheme: "bearer" },
    metaData: { title: box.dataset.title || "API" },
    // Las fuentes del sistema: con «Inter» y «JetBrains Mono» el navegador las pediría a fonts.scalar.com (la CSP
    // lo impide, pero cada intento ensucia la consola)
    customCss: ":root, .light-mode, .dark-mode, .scalar-app {" +
      "--scalar-font: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif !important;" +
      "--scalar-font-code: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace !important; }",
  });
})();
