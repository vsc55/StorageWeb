// Servidores que piden usarse solos (src/exclusive.js): quién queda desactivado y a quién no se deja añadir.
"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");

const { disabled, refusal } = require("../src/exclusive");
const { Policies } = require("../src/policy");

const none = new Policies();
const srv = (url, id, exclusive = false, allowedIds = []) => ({ url, id, exclusive, allowedIds, label: url });

test("el que pide estar solo, desactivado mientras haya otros que no permite (por su identificador)", () => {
  const a = srv("https://a.es", "srv-a-0001", true), b = srv("https://b.es", "srv-b-0002");
  assert.deepEqual([...disabled(none, [a, b]).keys()], ["https://a.es"]);
  assert.equal(disabled(none, [a]).size, 0, "solo: nada");
  assert.equal(disabled(none, [{ ...a, allowedIds: ["srv-b-0002"] }, b]).size, 0, "lo permite");
  // La misma dirección o el mismo identificador es el mismo servidor (aunque haya cambiado de dirección)
  assert.equal(disabled(none, [a, srv("https://a-nueva.es", "srv-a-0001")]).size, 0);
  // Uno del que no se sabe el identificador no está entre los permitidos
  assert.equal(disabled(none, [{ ...a, allowedIds: ["srv-b-0002"] }, srv("https://c.es", "")]).size, 1);
  // Los dos lo piden: los dos
  assert.deepEqual([...disabled(none, [a, { ...b, exclusive: true }]).keys()].sort(), ["https://a.es", "https://b.es"]);
});

test("al añadir: ni uno que pide estar solo con otros, ni otro junto a uno que no lo permite; la directiva manda", () => {
  const a = srv("https://a.es", "srv-a-0001", true), b = srv("https://b.es", "srv-b-0002");
  assert.equal(refusal(none, [a], b).by, a, "a no deja añadir a b");
  assert.equal(refusal(none, [b], a).by.url, "https://a.es", "a pide estar solo y ya está b");
  assert.equal(refusal(none, [{ ...a, allowedIds: ["srv-b-0002"] }], b), null);
  assert.equal(refusal(none, [], a), null, "el primero, siempre");
  assert.equal(refusal(none, [a], srv("https://a.es", "srv-a-0001", true)), null, "el mismo otra vez");
  for (const values of [{ AllowedServers: ["*.es"] }, { Servers: ["https://a.es", "https://b.es"] }]) {
    const org = Policies.from([{ source: "test", values }]);
    assert.equal(refusal(org, [a], b), null);
    assert.equal(disabled(org, [a, b]).size, 0);
  }
});
