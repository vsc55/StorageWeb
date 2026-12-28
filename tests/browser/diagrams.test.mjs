// Los diagramas Mermaid de la documentación, los del README y las guías se dibujan sin errores: MkDocs no los mira, y
// uno mal escrito sale en la página como un cuadro de error.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

import { openBrowser } from "./common.mjs";

const ROOT = new URL("../../", import.meta.url);
const read = (path) => readFileSync(new URL(path, ROOT), "utf8").replaceAll("\r\n", "\n");

/** Cada bloque ```mermaid de ``text``: su línea y su contenido, sin la sangría que lleve. */
function diagrams(text) {
  return [...text.matchAll(/^( *)```mermaid\n([\s\S]*?)^\1```/gm)].map((found) => ({
    line: text.slice(0, found.index).split("\n").length,
    source: found[2].split("\n").map((line) => line.slice(found[1].length)).join("\n"),
  }));
}

test("los diagramas de la documentación se dibujan", async () => {
  const pages = [...readdirSync(new URL("docs/", ROOT), { recursive: true }).map((name) => `docs/${name.replaceAll("\\", "/")}`),
    ...readdirSync(new URL("agents/", ROOT)).map((name) => `agents/${name}`), ...readdirSync(ROOT)]
    .filter((name) => name.endsWith(".md"));
  const page = await openBrowser();
  try {
    await page.evaluate(read("src/storageweb/web/static/vendor/mermaid/mermaid.min.js") + ";1");
    const draw = (source) => page.evaluate(`(async () => {
      try {
        const { svg } = await mermaid.render("diagram", ${JSON.stringify(source)});
        return svg.includes("Syntax error") ? "Syntax error" : "";
      } catch (error) { return String(error.message).slice(0, 300) || "error"; }
    })()`);
    assert.notEqual(await draw("flowchart LR\n  a -->"), "", "la prueba ya no ve un diagrama mal escrito");
    let count = 0;
    const wrong = [];
    for (const name of pages) {
      for (const { line, source } of diagrams(read(name))) {
        count += 1;
        const error = await draw(source);
        if (error) wrong.push(`${name}:${line}: ${error}`);
      }
    }
    assert.ok(count > 25, `solo se han encontrado ${count} diagramas`);
    assert.deepEqual(wrong, []);
  } finally {
    await page.close();
  }
});
