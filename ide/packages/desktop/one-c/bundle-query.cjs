// Run with node bundle-query.cjs <vendor/cdt41-query-builder/sdbl of BSLEdit commit 9e3cac1b>, esbuild 0.25.12.
// The folder is CDT 41 revision 83048608 with the changes of BSLEdit. Every source is checked before the build.
const { createHash } = require("node:crypto");
const { readFileSync, writeFileSync } = require("node:fs");
const { basename, join, resolve } = require("node:path");
const { build } = require("esbuild");

const sources = {
  "standardAttributesCatalog.ts": "64b09e8881eb8bec130f83d6a25a00e60533ae12c231d42b0589a8f199b59b73",
  "virtualTablesCatalog.ts": "c63e108059533e0c5851cef2a44caf002a3e2773d313a481f3783d83b47f955f",
  "sdblAstEquivalence.ts": "b33e282e58795995218c558010c6c2d7fbcfec06fbd636342a722dc93814fbf0",
  "sdblAstVisitor.ts": "994cc6109ef5cdee72c65e3058919bdeb226d0853036434470e6f92249aff0ea",
  "sdblFormatter.ts": "be5f0fa905a9ffd8bdfb2586d8bace7a9beac85cdf631bca15a7d4bafb880825",
  "sdblParser.ts": "706c9b4afd2306df828b108c9f0d79836e3a3715b2a6c48454df889051fd0921",
  "sdblTokenizer.ts": "374a07d8c0fd22b0397318fa46cd0d5a68c33d31783db6b83db6d1808c189204",
  "sdblTokens.ts": "b6c6dc2d6e18538b43e785f6d195d724077bd7be0bd7f5394b2f7ce39cbe60fd",
};
const only = (text, part) => {
  if (text.split(part).length !== 2) throw Error("Cannot change the source, expected once: " + part);
  return text.indexOf(part);
};
const swap = (text, from, to) => text.slice(0, only(text, from)) + to + text.slice(only(text, from) + from.length);
const cut = (text, from, to) => text.slice(only(text, from), only(text, to));
const changes = {
  // The core turns right joins into left ones and reorders tables. The builder shows the joins as written.
  // ДЛЯ ИЗМЕНЕНИЯ is also read where the 1C developer guide puts it: before ИНДЕКСИРОВАТЬ and ОБЪЕДИНИТЬ.
  "sdblParser.ts": (text) => {
    const lock = "if (this.matchKeyword(SdblKeyword.ForUpdate)) {";
    const place = "    // INDEX BY / ИНДЕКСИРОВАТЬ ПО (canonical";
    const block = cut(text, "    // Trailing FOR UPDATE", "    // Trailing AUTOORDER (if after FOR UPDATE)");
    text = swap(text, lock, lock.replace("(this", "(!forUpdate && this"));
    // The builder keeps comments itself and tells an unexpected error from a syntax error.
    for (const part of ["import { captureComments } from './sdblComments';",
      "  if (typeof input === 'string') captureComments(input, pkg, parser.opaqueRanges);",
      "    if (error instanceof Error && !(error as SdblParseError).sdblParse) parser.fail(error.message);"]) text = swap(text, part, "");
    return swap(swap(text, place, block + place), "return normalizeFromClauses(list);", "return list;");
  },
  // The same guide: ДЛЯ ИЗМЕНЕНИЯ ends the description of a query, ИНДЕКСИРОВАТЬ ends the whole query.
  "sdblFormatter.ts": (text) => {
    const index = cut(text, "  // INDEX BY / ИНДЕКСИРОВАТЬ ПО (after", "  extras('afterIndex');");
    const lock = cut(text, "  // 12. FOR UPDATE", "  extras('end');");
    text = swap(swap(text, lock, index), index + "  extras('afterIndex');", lock + "  extras('afterIndex');");
    text = swap(text, "import { restoreComments } from './sdblComments';", "");
    text = swap(text, "restoreComments(statements.join(`${newline};${newline}${newline}`), pkg, statements)",
      "statements.join(`${newline};${newline}${newline}`)");
    // A deep condition has no negative indent, and a comparison of a comparison keeps its brackets.
    text = swap(text, "=> indent.repeat(level);", "=> indent.repeat(Math.max(0, level));");
    const kept = " || parentPrecedence === 50 && getOperatorPrecedence(expr) === 50 && bracketed(expr)";
    for (const part of ["getOperatorPrecedence(expr) < parentPrecedence", "currentPrecedence < parentPrecedence"])
      text = swap(text, part, part + kept);
    return swap(text, "stmt.from ? normalizeFromClauses(stmt.from) : undefined", "stmt.from");
  },
  // Any blank character separates words, and a number may start with a point.
  "sdblTokenizer.ts": (text) => swap(
    swap(text, "return ch === ' ' || ch === '\\t' || ch === '\\r' || ch === '\\n';", "return /\\s/.test(ch);"),
    "    if (isDigit(ch)) {", "    if (isDigit(ch) || (ch === '.' && isDigit(peek(1)))) {",
  ),
};
const checked = {
  name: "checked-sources",
  setup(builder) {
    builder.onLoad({ filter: /\.ts$/ }, ({ path }) => {
      const name = basename(path), data = readFileSync(path);
      if (createHash("sha256").update(data).digest("hex") !== sources[name]) throw Error("Unexpected source " + name);
      let contents = data.toString("utf8");
      if (changes[name]) contents = changes[name](contents);
      return { contents, loader: "ts" };
    });
  },
};
build({
  stdin: {
    contents: `export { parseSdbl } from "./sdblParser.ts";
      export { formatSdbl, formatExpression } from "./sdblFormatter.ts";
      export { semanticAst } from "./sdblAstEquivalence.ts";
      export { tokenizeSdbl } from "./sdblTokenizer.ts";
      export { getStandardAttributes } from "../metadata/standardAttributesCatalog.ts";
      export { getVirtualTables } from "../metadata/virtualTablesCatalog.ts";`,
    resolveDir: resolve(process.argv[2]),
  },
  bundle: true, format: "iife", globalName: "BslQueryBuilderCore", target: "es2020",
  charset: "utf8", write: false, plugins: [checked],
}).then(({ outputFiles: [{ text }] }) => {
  const notice = "/* CDT 41 query language core with changes from BSLEdit, MIT. See LICENSE-CDT.txt and LICENSE-preview-core.txt.\n" +
    "   Generated by bundle-query.cjs, do not edit. */\n";
  // Paths of the build machine do not belong to the result.
  writeFileSync(join(__dirname, "web", "dcs", "query-core.js"), notice + text.replace(/^ *\/\/ .*?(sdbl\w+\.ts|\w+Catalog\.ts|<stdin>)$/gm, "  // $1"));
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
