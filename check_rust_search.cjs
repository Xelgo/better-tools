// Compare the actual worker engines, including incremental renames and typed hints.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { performance } = require("node:perf_hooks");

async function run() {
  const wasm = fs.readFileSync(process.argv[2]);
  const worker = fs.readFileSync("ZCode/packages/desktop/one-c/web/treeSearchWorker.js", "utf8");
  const context = vm.createContext({
    self: {}, importScripts() {}, fetch: async () => ({ status: 200, arrayBuffer: () => wasm }),
    EXACT_HIT: 3, LABEL_HIT: 1, TIP_HIT: 2,
  });
  vm.runInContext(worker, context);
  const js = vm.runInContext("jsIndex()", context);
  // Deliberately do not use the fallback on instantiation failure.
  const rust = await vm.runInContext("loadIndex()", context);
  const count = 50000;
  for (let i = 0; i < count; i++) {
    const row = [i, "документ" + i, "реквизит" + (count - i), ["Document", "Catalog", undefined][i % 3]];
    js.put(...row);
    rust.put(...row);
  }
  for (const row of [[0, "ё🌲", "", "Document"], [15, "документ", "номер", "Catalog"], [36, "", "номер", undefined]]) {
    js.put(...row);
    rust.put(...row);
  }
  const queries = [
    [undefined, "д"], [undefined, "документ"], [undefined, "🌲"], [undefined, "номер"],
    ["Catalog", "документ"], ["Catalog", "документ", true], [undefined, "1", true],
    ["Document", "", true], ["Other", ""], [undefined, "нетсовпадений"],
    [undefined, "документ49999"], ["Catalog", "ент472", true],
  ];
  for (const args of queries) assert.deepEqual(rust.search(...args), js.search(...args));
  for (const [name, engine] of [["JS", js], ["Rust/Wasm", rust]]) {
    const samples = [];
    for (let i = 0; i < 21; i++) {
      const start = performance.now();
      for (const args of queries) engine.search(...args);
      samples.push(performance.now() - start);
    }
    console.log(name, count, "rows,", queries.length, "queries,", samples.sort((a, b) => a - b)[10].toFixed(2), "ms");
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
