// @ts-check
"use strict";
/**
 * Servidores que piden usarse solos (*Seguridad → VS Code → Servidores* de su administración:
 * `vscode.exclusive`, con los que sí permite por su identificador, `vscode.allowed_server_ids`). Sin VS Code: se prueba
 * con Node.
 *
 * - Si una directiva de la organización dice qué servidores se usan (`Servers` o `AllowedServers`), manda ella: lo que
 *   pidan los servidores no cuenta.
 * - No se deja añadir un servidor que pide estar solo si hay otros que no permite, ni añadir otro mientras haya uno
 *   que no lo permite (`refusal`).
 * - Si llegan de otra forma (los ajustes de un proyecto, la lista guardada), el que pide estar solo queda desactivado
 *   hasta que se quede solo o solo con los que permite; si dos lo piden, los dos (`disabled`).
 *
 * Un servidor es el mismo si tiene el mismo identificador (el de `X-StorageWeb-Server`, aunque cambie su dirección);
 * sin él, si tiene la misma dirección. Uno del que no se sabe el identificador no está entre los permitidos de nadie.
 * @typedef {{url: string, id: string, exclusive: boolean, allowedIds: string[], label?: string}} KnownServer
 */

/** ¿Dice la directiva qué servidores se usan? Entonces manda ella. @param {import("./policy").Policies} policies */
function decidedByPolicy(policies) {
  const allowed = /** @type {string[] | undefined} */ (policies.get("AllowedServers"));
  return policies.servers().length > 0 || Boolean(allowed && allowed.length);
}

/** @param {KnownServer} a @param {KnownServer} b */
function same(a, b) {
  return a.id && b.id ? a.id === b.id : a.url === b.url;
}

/** Con quién choca uno que pide estar solo: los otros que no permite. @param {KnownServer} server @param {KnownServer[]} others */
function clashes(server, others) {
  if (!server.exclusive) return [];
  return others.filter((o) => !same(o, server) && !(o.id && server.allowedIds.includes(o.id)));
}

/**
 * Los servidores desactivados por pedir estar solos: dirección → con quién chocan (vacío: ninguno).
 * @param {import("./policy").Policies} policies @param {KnownServer[]} known @returns {Map<string, KnownServer[]>}
 */
function disabled(policies, known) {
  /** @type {Map<string, KnownServer[]>} */
  const out = new Map();
  if (decidedByPolicy(policies)) return out;
  for (const server of known) {
    const found = clashes(server, known);
    if (found.length) out.set(server.url, found);
  }
  return out;
}

/**
 * Si se puede añadir `candidate` a los que hay: `null` o por qué no (`by`: el que no lo permite, el nuevo si es él quien
 * pide estar solo; `clashes`: con quién choca).
 * @param {import("./policy").Policies} policies @param {KnownServer[]} known @param {KnownServer} candidate
 * @returns {{by: KnownServer, clashes: KnownServer[]} | null}
 */
function refusal(policies, known, candidate) {
  if (decidedByPolicy(policies)) return null;
  const others = known.filter((k) => !same(k, candidate));
  const mine = clashes(candidate, others);
  if (mine.length) return { by: candidate, clashes: mine };
  const blocker = others.find((k) => clashes(k, [candidate]).length > 0);
  return blocker ? { by: blocker, clashes: [candidate] } : null;
}

module.exports = { decidedByPolicy, disabled, refusal };
