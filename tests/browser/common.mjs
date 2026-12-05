// Lo que comparten los tests de navegador (tests/browser/*.test.mjs): abrir el navegador y comprobar que la
// consola no tiene errores. No es un test (no acaba en .test.mjs): no lo lanza tests/integration/test_browser.py.
import assert from "node:assert/strict";

import { findBrowser, launch } from "../../tools/cdp.mjs";

/** Edge o Chrome sin ventana (``STORAGEWEB_BROWSER`` o las rutas de siempre, ver ``findBrowser``). */
export const openBrowser = (options) => launch(findBrowser(), options);

/** Errores de la máquina, no de la página: en los runners de Windows, a veces, un recurso de 127.0.0.1 no carga
 * porque el sistema se queda sin búferes de socket (``ERR_NO_BUFFER_SPACE``). Si faltara algo de verdad, las
 * comprobaciones del propio test fallarían igual. */
const MACHINE = /^network: .*net::ERR_NO_BUFFER_SPACE/;

/** Falla si la página tuvo errores en la consola (JavaScript o la CSP) desde la última vez; los vacía. */
export function noErrors(page) {
  const found = page.errors.splice(0).filter((text) => !MACHINE.test(text));
  assert.deepEqual(found, [], "errores en la consola del navegador");
}
