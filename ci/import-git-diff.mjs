// node ci/import-git-diff.mjs <checkout>/packages/1c-preview-core
// BslEdit b7b2c63, MIT. Reuse the IDE's existing renderer, XML helpers and stylesheet.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { transformSync } from "esbuild";

const read = name => readFileSync(join(process.argv[2], "browser", name + ".js"), "utf8").replaceAll("\r\n", "\n");
const output = new URL("../ZCode/packages/desktop/one-c/web/formCore/diff.min.js", import.meta.url);
const scanner = read("form-edit").match(/function decode\(s\)[\s\S]+?(?=function kid\()/)?.[0];
if (!scanner) throw Error("Check the form XML scanner");

// Keep equally sized replacement runs at the same coordinates paired. In
// particular, editing the only cell must not remove and add its column.
const compare = read("template-diff").replace("if (sim < PAIR_THRESHOLD && !oneCellEdit)",
  "if (sim < PAIR_THRESHOLD && !oneCellEdit && (removed.length !== added.length || removed[k].left !== added[k].right))");

// In read-only mode the cells stay in the DOM. Index them once per sheet
// instead of walking every td for each highlight or navigation step.
function gridIndex(host) {
  if (host.gridIndex) return host.gridIndex;
  const rows = [], cols = [], numbers = [];
  for (const td of host.querySelectorAll("td[data-row][data-col]")) {
    const y = Number(td.dataset.row), x = Number(td.dataset.col);
    for (let r = y; r < y + td.rowSpan; r++) (rows[r] ??= []).push(td);
    for (let c = x; c < x + td.colSpan; c++) (cols[c] ??= []).push(td);
  }
  for (const node of host.querySelectorAll(".tp-row-num")) (numbers[node.dataset.row] ??= []).push(node);
  return host.gridIndex = { rows, cols, numbers };
}

// The IDE groups edits of an existing row by kind. Keep the individual
// added/removed cells in sync with their filters and the highlighted side.
const sheets = read("template-diff-view")
  .replace("function markCell(", gridIndex.toString() + "\nfunction markCell(")
  .replace(/(function (?:markCell|markRow|reveal)\(host, row[^{]*\{[^{}]+?var cells = )nodesOf\(host, 'td'\)/g,
    "$1gridIndex(host).rows[row] || []")
  .replace("var nums = nodesOf(host, '.tp-row-num');", "var nums = gridIndex(host).numbers[row] || [];")
  .replace("function markColumn(host, col, cls) {\n    var cells = nodesOf(host, 'td');",
    "function markColumn(host, col, cls) {\n    var cells = gridIndex(host).cols[col] || [];")
  .replace("var rowEntry = rowChangeEntry(row, leftModel, rightModel);", `
    var rowEntry = rowChangeEntry(row, leftModel, rightModel);
    rowEntry.kind = row.cellKind || 'changed';`)
  .replace("if (previous && previous.details", "if (previous && previous.kind === rowEntry.kind && previous.details")
  .replace("markCell(left, row.left, cell.leftCol, cls);",
    "if (row.cellKind !== 'added') markCell(left, row.left, cell.leftCol, row.cellKind === 'removed' ? REMOVED : cls);")
  .replace("markCell(right, row.right, cell.rightCol, cls);",
    "if (row.cellKind !== 'removed') markCell(right, row.right, cell.rightCol, row.cellKind === 'added' ? ADDED : cls);");
if (!compare.includes("removed.length !== added.length") || sheets.match(/row\.cellKind/g)?.length !== 5 ||
    sheets.match(/gridIndex\(host\)\.rows/g)?.length !== 3 ||
    !sheets.includes("previous.kind === rowEntry.kind")) throw Error("Check the sheet diff hooks");

const preview = read("template-preview").replace("if (tag === 'f') cell.formatIndex",
  "if (tag === 'v' || tag === 'pictureParameter') cell.text = rawText(c); else if (tag === 'f') cell.formatIndex");
// Always keep both versions visible, even for property-only changes or
// XML edits which leave the form semantically identical.
const forms = read("form-diff-view").replace("var previewState = hasVisual ? previews(doc, options) : null;",
  "var previewState = previews(doc, options);");
if (!forms.includes("var previewState = previews(doc, options);") || !preview.includes("cell.text = rawText(c)"))
  throw Error("Check the read-only preview hooks");
const modules = [
  `window.FormEdit = (() => { ${scanner} return { _scan: scan }; })();`,
  read("diff-nav"), read("form-diff"), forms, preview, compare, sheets,
];
const result = transformSync(modules.join("\n;\n"), { minify: true, target: "es2022", charset: "utf8" });
writeFileSync(output, "/*! 1c-preview-core b7b2c63, MIT. See ../dcs/LICENSE-preview-core.txt. */\n" + result.code);
