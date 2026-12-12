// @ts-check
"use strict";
/**
 * Las plantillas de directivas de Windows (ADMX + un ADML por idioma) de la extensión, para la directiva de grupo
 * o Intune, un ejemplo del archivo de macOS y Linux (`policies/vscode-policy.example.json`) y su página de referencia en la documentación (`docs/referencia/vscode-directivas.md`). Se generan, no
 * se escriben a mano: cada directiva sale de `src/policy.js` (`POLICIES`: las de cada ajuste, con su forma del
 * package.json), los textos de los ajustes de `package.nls*.json` y los propios de las directivas (títulos, las que
 * no son un ajuste) de `policies/policies.nls*.json`.
 *
 *   node tools/policy-templates.js           escribe las plantillas (policies/) y la página de referencia
 *   node tools/policy-templates.js --check   falla si no están al día (lo comprueba también test/policy.test.js)
 */

const fs = require("fs");
const path = require("path");
const { POLICIES, POLICY_FILES, REGISTRY_KEY, SECTION } = require("../src/policy");

const ROOT = path.join(__dirname, "..");
/** La página de referencia, relativa a la extensión (está en la documentación del repositorio). */
const DOC = "../../docs/referencia/vscode-directivas.md";
const OUT = path.join(ROOT, "policies");
/** La primera versión de la extensión que lee las directivas. */
const SUPPORTED_SINCE = "0.8.0";
/** Idioma de la plantilla → el sufijo de sus textos («» = package.nls.json, el inglés). */
const LANGUAGES = { "en-US": "", "es-ES": ".es" };
const MAX_DECIMAL = 2147483647;
const NAMESPACE = "StorageWeb.Policies.VSCode";

/** @param {string} file @returns {Record<string, string>} */
function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

/** @param {string} text */
function xml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

/** Markdown de los ajustes → texto (la consola de directivas no lo pinta). @param {string} text */
function plain(text) {
  // Lo de entre `…` se deja tal cual (`dist/**` no es negrita); fuera, enlaces, negritas y cursivas pasan a texto
  return text.split(/(`[^`]*`)/).map((part) => (part.startsWith("`") ? part.slice(1, -1)
    : part.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/\*\*([^*]+)\*\*/g, "$1").replace(/\*([^*]+)\*/g, "$1")))
    .join("");
}

/** @param {string} text @param {...unknown} args */
function format(text, ...args) {
  return text.replace(/\{(\d+)\}/g, (_m, i) => String(args[Number(i)]));
}

/** «%cfg.logLevel%» → su texto. @param {Record<string, string>} nls @param {string | undefined} ref */
function nlsText(nls, ref) {
  if (!ref) return "";
  const key = ref.replace(/^%|%$/g, "");
  if (!(key in nls)) throw new Error(`missing text ${key}`);
  return nls[key];
}

/** Qué se escribe en el registro y cómo se presenta. @param {import("../src/policy").PolicyDef} def */
function kindOf(def) {
  const s = def.schema;
  if (s.type === "boolean") return "boolean";
  if (s.type === "number" || s.type === "integer") return "decimal";
  if (s.type === "string" && s.enum) return "enum";
  if (s.type === "string") return "text";
  if (s.type === "array") return "list";
  throw new Error(`${def.name}: no template for type ${s.type}`);
}

/**
 * La categoría de una directiva en las plantillas (su tema): la de su ajuste en el package.json (`%cfg.group.sync%` →
 * `group_sync`) o, las que no son un ajuste, la de servidores e inicio de sesión.
 * @param {import("../src/policy").PolicyDef} def
 */
function categoryOf(def) {
  return def.group ? `group_${def.group.replace(/^%cfg\.group\.|%$/g, "").replace(/[^A-Za-z0-9]/g, "_")}` : "servers";
}

/** Las categorías de las plantillas, en el orden de las directivas: [id, texto (%clave% del package.json o null)]. */
function categories() {
  /** @type {Map<string, string | null>} */
  const found = new Map();
  for (const def of POLICIES) if (!found.has(categoryOf(def))) found.set(categoryOf(def), def.group || null);
  return [...found];
}

function admx() {
  const out = [];
  out.push('<?xml version="1.0" encoding="utf-8"?>',
    "<!-- Generado por tools/policy-templates.js: no lo edites a mano. -->",
    '<policyDefinitions xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" revision="1.0" schemaVersion="1.0" xmlns="http://schemas.microsoft.com/GroupPolicy/2006/07/PolicyDefinitions">',
    "  <policyNamespaces>",
    `    <target prefix="storageweb" namespace="${NAMESPACE}" />`,
    "  </policyNamespaces>",
    '  <resources minRequiredRevision="1.0" />',
    "  <supportedOn>",
    "    <definitions>",
    '      <definition name="SUPPORTED_EXTENSION" displayName="$(string.supported)" />',
    "    </definitions>",
    "  </supportedOn>",
    "  <categories>",
    '    <category name="StorageWeb" displayName="$(string.category_storageweb)" />',
    '    <category name="StorageWebVSCode" displayName="$(string.category_vscode)">',
    '      <parentCategory ref="StorageWeb" />',
    "    </category>",
    ...categories().flatMap(([id]) => [
      `    <category name="StorageWebVSCode_${id}" displayName="$(string.category_${id})">`,
      '      <parentCategory ref="StorageWebVSCode" />',
      "    </category>"]),
    "  </categories>",
    "  <policies>");
  for (const def of POLICIES) {
    const kind = kindOf(def);
    const head = `    <policy name="${def.name}" class="Both" displayName="$(string.${def.name})" explainText="$(string.${def.name}_explain)" key="${xml(REGISTRY_KEY)}"`;
    if (kind === "boolean") {
      out.push(`${head} valueName="${def.name}">`,
        `      <parentCategory ref="StorageWebVSCode_${categoryOf(def)}" />`,
        '      <supportedOn ref="SUPPORTED_EXTENSION" />',
        '      <enabledValue><decimal value="1" /></enabledValue>',
        '      <disabledValue><decimal value="0" /></disabledValue>',
        "    </policy>");
      continue;
    }
    out.push(`${head} presentation="$(presentation.${def.name})">`,
      `      <parentCategory ref="StorageWebVSCode_${categoryOf(def)}" />`,
      '      <supportedOn ref="SUPPORTED_EXTENSION" />',
      "      <elements>");
    const s = def.schema;
    if (kind === "decimal") {
      out.push(`        <decimal id="${def.name}" valueName="${def.name}" minValue="${s.minimum || 0}" maxValue="${s.maximum || MAX_DECIMAL}" />`);
    } else if (kind === "enum") {
      out.push(`        <enum id="${def.name}" valueName="${def.name}">`);
      (s.enum || []).forEach((value, i) => out.push(
        `          <item displayName="$(string.${def.name}_${i})"><value><string>${xml(value)}</string></value></item>`));
      out.push("        </enum>");
    } else if (kind === "text") {
      out.push(`        <text id="${def.name}" valueName="${def.name}" expandable="true" />`);
    } else {
      out.push(`        <multiText id="${def.name}" valueName="${def.name}" />`);
    }
    out.push("      </elements>", "    </policy>");
  }
  out.push("  </policies>", "</policyDefinitions>", "");
  return out.join("\n");
}

/** @param {string} suffix «» (inglés) o «.es» */
function adml(suffix) {
  const settings = readJson(path.join(ROOT, `package.nls${suffix}.json`));
  const own = readJson(path.join(OUT, `policies.nls${suffix}.json`));
  /** @param {string} key */
  const say = (key) => {
    if (!(key in own)) throw new Error(`missing text ${key} in policies.nls${suffix}.json`);
    return own[key];
  };
  /** @type {[string, string][]} */
  const strings = [
    ["supported", format(say("supported"), SUPPORTED_SINCE)],
    ["category_storageweb", say("category.storageweb")],
    ["category_vscode", say("category.vscode")],
    ...categories().map(([id, group]) => /** @type {[string, string]} */ (
      [`category_${id}`, group ? plain(nlsText(settings, group)) : say("category.servers")])),
  ];
  const presentations = [];
  for (const def of POLICIES) {
    const s = def.schema;
    const kind = kindOf(def);
    const title = say(def.name);
    strings.push([def.name, title]);
    const enumTexts = s.enum ? (s.markdownEnumDescriptions || s.enumDescriptions || []).map((ref) => plain(nlsText(settings, ref))) : [];
    let explain = def.setting ? plain(nlsText(settings, s.markdownDescription || s.description)) : say(`${def.name}.description`);
    if (s.enum) {
      explain += `\n\n${say("values")}\n${s.enum.map((v, i) => `${v}: ${enumTexts[i] || ""}`.trim()).join("\n")}`;
      s.enum.forEach((v, i) => strings.push([`${def.name}_${i}`, enumTexts[i] ? `${v}: ${enumTexts[i]}` : v]));
    }
    if (def.setting) {
      explain += `\n\n${format(say(kind === "list" ? "settingList" : "setting"), `${SECTION}.${def.setting}`)}`;
    }
    strings.push([`${def.name}_explain`, explain]);
    if (kind === "boolean") continue;
    let element;
    if (kind === "decimal") {
      const value = typeof s.default === "number" ? ` defaultValue="${s.default}"` : "";
      element = `<decimalTextBox refId="${def.name}"${value}>${xml(title)}</decimalTextBox>`;
    } else if (kind === "enum") {
      const index = (s.enum || []).indexOf(String(s.default));
      element = `<dropdownList refId="${def.name}" noSort="true"${index >= 0 ? ` defaultItem="${index}"` : ""}>${xml(title)}</dropdownList>`;
    } else if (kind === "text") {
      element = `<textBox refId="${def.name}"><label>${xml(title)}</label></textBox>`;
    } else {
      element = `<multiTextBox refId="${def.name}">${xml(title)}</multiTextBox>`;
    }
    presentations.push(`      <presentation id="${def.name}">`, `        ${element}`, "      </presentation>");
  }
  return ['<?xml version="1.0" encoding="utf-8"?>',
    "<!-- Generado por tools/policy-templates.js: no lo edites a mano. -->",
    '<policyDefinitionResources xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" revision="1.0" schemaVersion="1.0" xmlns="http://schemas.microsoft.com/GroupPolicy/2006/07/PolicyDefinitions">',
    "  <displayName>StorageWeb</displayName>",
    `  <description>${xml(say("templates.description"))}</description>`,
    "  <resources>",
    "    <stringTable>",
    ...strings.map(([id, text]) => `      <string id="${id}">${xml(text)}</string>`),
    "    </stringTable>",
    "    <presentationTable>",
    ...presentations,
    "    </presentationTable>",
    "  </resources>",
    "</policyDefinitionResources>",
    ""].join("\n");
}

/** Una celda de una tabla de Markdown. @param {string} text */
function cell(text) {
  return text.replace(/\|/g, "\\|").replace(/\r?\n/g, " ");
}

/** Qué se escribe, en el registro y en el JSON. @param {import("../src/policy").PolicyDef} def @returns {[string, string]} */
function valueText(def) {
  const s = def.schema;
  const kind = kindOf(def);
  if (kind === "boolean") return ["`REG_DWORD`: `1` sí, `0` no", "`true` o `false`"];
  if (kind === "decimal") {
    const limits = [s.minimum !== undefined ? `mínimo ${s.minimum}` : "", s.maximum !== undefined ? `máximo ${s.maximum}` : ""]
      .filter(Boolean).join(", ");
    return [`\`REG_DWORD\`${limits ? ` (${limits})` : ""}`, "un número"];
  }
  if (kind === "enum") {
    const values = (s.enum || []).map((v) => `\`${v}\``).join(", ");
    return [`\`REG_SZ\`: ${values}`, `un texto: ${values}`];
  }
  if (kind === "text") return ["`REG_SZ` o `REG_EXPAND_SZ` (admite `%VARIABLE%`)", "un texto"];
  return ["`REG_MULTI_SZ`, una entrada por línea (o una lista JSON en `REG_SZ`)", "una lista de textos"];
}

/** La página de referencia de la documentación (en español, como toda la documentación). */
function referencePage() {
  const settings = readJson(path.join(ROOT, "package.nls.es.json"));
  const own = readJson(path.join(OUT, "policies.nls.es.json"));
  const out = [
    "<!-- Generado por clients/vscode/tools/policy-templates.js: no editar a mano -->",
    "",
    "# Directivas de la extensión de VS Code",
    "",
    "Lo que una organización fija en la extensión de Visual Studio Code de cada equipo (desde la versión " +
      `${SUPPORTED_SINCE}). Cómo se reparten y cómo se comportan, en la [guía de la extensión](../uso/vscode.md#directivas-de-la-organizacion).`,
    "",
    "## Dónde se leen",
    "",
    "| Sistema | Dónde |",
    "|---|---|",
    `| Windows | \`HKEY_LOCAL_MACHINE\\${REGISTRY_KEY}\` (el equipo: manda) y \`HKEY_CURRENT_USER\\${REGISTRY_KEY}\` (la persona). Plantillas: \`clients/vscode/policies/\` |`,
    ...Object.entries(POLICY_FILES).map(([os, file]) => `| ${os === "darwin" ? "macOS" : "Linux"} | \`${file}\`: un objeto JSON con los nombres de abajo |`),
    "",
    "Las plantillas de Windows y un ejemplo del archivo de macOS y Linux se descargan juntos desde *Seguridad → " +
      "Extensión de VS Code → Conexión* (*Descargar las plantillas*). El ejemplo solo lleva `Servers` y " +
      "`AllowedServers`: cada nombre que se ponga es una directiva que manda, así que se añaden solo los que se quieran fijar.",
    "",
    "```json",
    EXAMPLE.trimEnd(),
    "```",
    "",
    "## Directivas",
    "",
    "Los nombres no distinguen mayúsculas. Un valor que no vale se ignora (y la extensión lo apunta en su registro).",
    "",
    "| Directiva | Tema | En el registro | En el JSON | Ajuste | Qué hace |",
    "|---|---|---|---|---|---|",
  ];
  for (const def of POLICIES) {
    const s = def.schema;
    const [registry, json] = valueText(def);
    const text = def.setting ? nlsText(settings, s.markdownDescription || s.description) : own[`${def.name}.description`];
    const setting = def.setting ? `\`${SECTION}.${def.setting}\`${kindOf(def) === "list" ? " (se suma)" : ""}` : "—";
    const topic = def.group ? nlsText(settings, def.group) : own["category.servers"];
    out.push(`| \`${def.name}\` | ${cell(topic)} | ${cell(registry)} | ${cell(json)} | ${setting} | **${cell(own[def.name])}.** ${cell(text)} |`);
  }
  out.push("");
  return out.join("\n");
}

/** El ejemplo del archivo de macOS y Linux: solo los servidores (cada nombre que lleva es una directiva que manda) */
const EXAMPLE = JSON.stringify({
  Servers: ["https://archivos.empresa.es Archivos de la empresa"],
  AllowedServers: ["*.empresa.es"],
}, null, 2) + "\n";

/** Lo generado: ruta (relativa a la extensión) → contenido. @returns {Record<string, string>} */
function render() {
  /** @type {Record<string, string>} */
  const files = { "policies/storageweb.admx": admx(), "policies/vscode-policy.example.json": EXAMPLE };
  for (const [lang, suffix] of Object.entries(LANGUAGES)) files[`policies/${lang}/storageweb.adml`] = adml(suffix);
  files[DOC] = referencePage();
  return files;
}

/** Las que no coinciden con lo generado. @returns {string[]} */
function stale() {
  return Object.entries(render()).filter(([rel, text]) => {
    try {
      return fs.readFileSync(path.join(ROOT, rel), "utf8").replace(/\r\n/g, "\n") !== text;
    } catch {
      return true;
    }
  }).map(([rel]) => rel);
}

if (require.main === module) {
  if (process.argv.includes("--check")) {
    const old = stale();
    if (old.length) {
      console.error(`Plantillas de directivas sin regenerar (node tools/policy-templates.js): ${old.join(", ")}`);
      process.exit(1);
    }
  } else {
    for (const [rel, text] of Object.entries(render())) {
      fs.mkdirSync(path.dirname(path.join(ROOT, rel)), { recursive: true });
      fs.writeFileSync(path.join(ROOT, rel), text, "utf8");
      console.log(rel);
    }
  }
}

module.exports = { render, stale, LANGUAGES };
