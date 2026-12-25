// El avance de una pasada en palabras (src/progress.js): sin VS Code
"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");

const { describeProgress, duration, remaining } = require("../src/progress");

/** Como vscode.l10n.t sin traducción: los {0}, {1} por sus valores. */
const t = (message, ...args) => message.replace(/\{(\d+)\}/g, (_m, i) => String(args[Number(i)]));
const base = { started: 0, phaseStarted: 0 };

test("cada fase, en una línea; el contador solo cuando se sabe el total", () => {
  assert.equal(describeProgress({ ...base, phase: "local", done: 1200, total: 0 }, 5000, t).line,
               `reading this folder: ${(1200).toLocaleString()} files`);
  assert.equal(describeProgress({ ...base, phase: "remote", done: 40, total: 0 }, 5000, t).counter, "");
  const up = describeProgress({ ...base, phase: "apply", done: 120, total: 2000, kind: "upload", path: "docs/a.txt" }, 60000, t);
  assert.equal(up.line, `uploading 120 of ${(2000).toLocaleString()}`);
  assert.equal(up.counter, `120/${(2000).toLocaleString()}`);
  assert.equal(up.details[1], "docs/a.txt");
  assert.match(up.details[2], /^for 1 min · about 16 min left$/);       // 0,5 s cada uno: 1880 que faltan, ~16 min
  assert.equal(describeProgress({ ...base, phase: "apply", done: 1, total: 3, kind: "delete" }, 1000, t).line, "deleting 1 of 3");
});

test("lo que queda solo se estima con algo hecho y algo de tiempo en la fase", () => {
  assert.equal(remaining({ ...base, phase: "apply", done: 2, total: 100 }, 60000), null);        // muy pocos
  assert.equal(remaining({ ...base, phase: "apply", done: 50, total: 100 }, 1000), null);        // muy pronto
  assert.equal(remaining({ ...base, phase: "remote", done: 500, total: 0 }, 60000), null);       // sin total
  assert.equal(remaining({ ...base, phase: "apply", done: 50, total: 100 }, 10000), 10);
  assert.equal(remaining({ ...base, phase: "apply", done: 100, total: 100 }, 10000), null);      // ya acabó
});

test("una duración corta", () => {
  assert.equal(duration(40, t), "40 s");
  assert.equal(duration(185, t), "3 min");
  assert.equal(duration(4800, t), "1 h 20 min");
});
