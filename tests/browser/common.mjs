// Lo que comparten los tests de navegador (tests/browser/*.test.mjs): abrir el navegador y comprobar que la
// consola no tiene errores. No es un test (no acaba en .test.mjs): no lo lanza tests/integration/web/test_browser.py.
import assert from "node:assert/strict";
import { after, before } from "node:test";

import { findBrowser, launch } from "../../tools/cdp.mjs";

/** El servidor de prueba y la contraseña de sus cuentas (los pone tests/integration/web/test_browser.py). */
export const BASE = process.env.STORAGEWEB_TEST_URL;
export const PASSWORD = process.env.STORAGEWEB_TEST_PASSWORD;
/** La clave del Entra ID del servidor de prueba: oidc-<su uid> (tests/sso_helpers.ENTRAID_KEY; el uid, P("entraid")). */
export const ENTRAID_KEY = "oidc-98f9234c-db8d-56f2-8be4-35ff3ee1ce9c";

/** Edge o Chrome sin ventana (``STORAGEWEB_BROWSER`` o las rutas de siempre, ver ``findBrowser``). */
export const openBrowser = (options) => launch(findBrowser(), options);

/**
 * La página de un fichero de tests con la sesión de ``username`` abierta: un navegador propio (empieza sin cookies ni
 * nada guardado) que se abre antes de sus tests y se cierra después. Se llama al cargar el fichero:
 * ``const page = signedIn("root");`` y sus tests usan ``page`` como siempre.
 */
export function signedIn(username, options) {
  let real;
  before(async () => {
    real = await openBrowser(options);
    await real.login(BASE, username, PASSWORD);
  });
  after(async () => { await real?.close(); });
  return new Proxy({}, { get: (_target, key) => real[key] });
}

/** Errores de la máquina, no de la página: en los runners de Windows, a veces, un recurso de 127.0.0.1 no carga
 * porque el sistema se queda sin búferes de socket (``ERR_NO_BUFFER_SPACE``). Si faltara algo de verdad, las
 * comprobaciones del propio test fallarían igual. */
const MACHINE = /^network: .*net::ERR_NO_BUFFER_SPACE/;

/** Falla si la página tuvo errores en la consola (JavaScript o la CSP) desde la última vez; los vacía. */
export function noErrors(page) {
  const found = page.errors.splice(0).filter((text) => !MACHINE.test(text));
  assert.deepEqual(found, [], "errores en la consola del navegador");
}

/** Las páginas que recorren los tests que miran toda la web (pantallas estrechas, accesibilidad): una nueva se añade aquí. */
export const PAGES = ["/home", "/f/home/", "/recent", "/search", "/search/duplicates", "/search/history", "/trash?view=list",
  "/profile/security", "/profile/activity?view=table", "/profile/links", "/admin/", "/admin/?view=pending", "/admin/?view=security", "/admin/?view=features",
  ...["list", "forecast", "usage"].map((layout) => `/admin/?view=space&layout=${layout}`),
  ...["one", "each"].map((layout) => `/admin/?view=trends&period=30d&layout=${layout}`),
  "/admin/users/list", "/admin/groups/list", "/admin/access/shares", "/admin/access/roles/list", "/admin/locations/server",
  ...["sessions", "audit", "integrity", "auth", "links", "backups", "files", "homes", "trash", "finder", "maintenance", "network",
    "about"].map((key) => `/admin/settings/${key}`)];
