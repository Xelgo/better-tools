// Run with node bundle-dcs.cjs <path to the CDT 41 git checkout>.
// Read committed blobs only. No extension installation or upstream build is required.
const { execFileSync } = require("node:child_process");
const { mkdirSync, writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { transformSync } = require("esbuild");

const revision = "c92d2273659edcbb82081199a8330bed5b113faf";
const out = join(__dirname, "web", "dcs");
const read = (name) => execFileSync("git", ["show", revision + ":" + name], {
  cwd: process.argv[2], encoding: "utf8",
});
// 1C has other defaults than the core: a link without <required> is required, a comparison of a filter without <viewMode>
// is in quick access. The default of the other settings is not known, so the window does not name it. #155
const changes = {
  "dcs-preview.js": [
    ["required: isTrue(firstChild(el, 'required'))", "required: textOf(firstChild(el, 'required')) !== 'false'"],
    ["required: 'bool:false'", "required: 'bool:true'"],
    // 1C writes the condition of a link before its start value.
    ["'startExpression', 'linkConditionExpression', 'required']", "'linkConditionExpression', 'startExpression', 'required']"],
    ["viewMode: textOf(firstChild(el, 'viewMode')) || 'Auto'",
      "viewMode: textOf(firstChild(el, 'viewMode')) || (xsiType(el) === 'FilterItemComparison' ? 'QuickAccess' : '')"],
    ["us.viewMode || '') ? us.viewMode : 'Auto'", "us.viewMode || '') ? us.viewMode : ''"],
    ["if (mode !== 'Auto') lines.push", "if (mode === now.viewMode ? el && firstChild(el, 'viewMode') : mode) lines.push"],
    ["Object.keys(VIEW_MODES).forEach(function (k) {", "(us.viewMode ? [] : ['']).concat(Object.keys(VIEW_MODES)).forEach(function (k) {"],
    ["el('option', '', VIEW_MODES[k])", "el('option', '', VIEW_MODES[k] || 'По умолчанию')"],
  ],
};
const core = (name) => (changes[name] || []).reduce((text, [from, to]) => {
  const parts = text.split(from);
  if (parts.length !== 2) throw Error("Cannot change the source, expected once: " + from);
  return parts.join(to);
}, read("resources/preview-core/" + name));
mkdirSync(out, { recursive: true });
writeFileSync(join(out, "LICENSE-CDT.txt"), read("LICENSE"));
writeFileSync(join(out, "LICENSE-preview-core.txt"), core("LICENSE"));
function bundle(loader, names) {
  const source = names.map(core).join(loader === "js" ? "\n;\n" : "\n");
  const { code } = transformSync(source, { loader, minify: true, charset: "utf8", legalComments: "inline" });
  const notice = "/*! CDT 41 + 1c-form-viewer, MIT. See LICENSE-CDT.txt and LICENSE-preview-core.txt. */\n";
  writeFileSync(join(out, "core.min." + loader), notice + code);
}
bundle("js", ["host/pictures.js", "xml-util.js", "host/query-core.js", "dcs-preview.js"]);
bundle("css", ["dcs.css", "dcs-edit.css", "host/host.css"]);
