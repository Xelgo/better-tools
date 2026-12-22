importScripts("treeSearch.js");

function jsIndex() {
  const rows = [];
  return {
    put(id, label, tip, kind) {
      rows[id] = [label, tip, kind];
    },
    search(kind, term, hints) {
      const hits = new Uint8Array(rows.length);
      for (let i = 0; i < rows.length; i++) {
        const [label, tip, type] = rows[i];
        if ((kind && type !== kind) || (hints && !type)) continue;
        if (hints) {
          hits[i] = label === term ? 3 : label.startsWith(term) ? 2 : label.includes(term) ? 1 : 0;
        } else if (label.includes(term)) hits[i] = kind && label === term ? EXACT_HIT : LABEL_HIT;
        else if (!kind && tip.includes(term)) hits[i] = TIP_HIT;
      }
      return hits;
    },
  };
}

async function loadIndex() {
  const response = await fetch("tree_search.wasm");
  if (response.status === 204) return jsIndex();
  const { instance } = await WebAssembly.instantiate(await response.arrayBuffer());
  const wasm = instance.exports;
  const kinds = new Map();
  let length = 0;
  function type(kind) {
    if (!kind) return 0;
    if (!kinds.has(kind)) kinds.set(kind, kinds.size + 1);
    return kinds.get(kind);
  }
  function write(value) {
    const ptr = wasm.reserve(value.length);
    const input = new Uint16Array(wasm.memory.buffer, ptr, value.length);
    for (let i = 0; i < value.length; i++) input[i] = value.charCodeAt(i);
  }
  return {
    put(id, label, tip, kind) {
      write(label + tip);
      wasm.put(id, type(kind), label.length);
      length = Math.max(length, id + 1);
    },
    search(kind, term, hints) {
      write(term);
      const ptr = wasm.search(type(kind), hints);
      return new Uint8Array(wasm.memory.buffer, ptr, length).slice();
    },
  };
}

// Await the same initialization promise in message order, including the first link.
const ready = loadIndex().catch(() => jsIndex());
self.onmessage = async ({ data }) => {
  const index = await ready;
  if (data.entries) {
    for (const [id, label, tip, kind] of data.entries)
      index.put(id, normalized(label), normalized(tip), kind);
    return;
  }
  const { revision, query, kind, term, hint } = data;
  const hits = index.search(kind, term, hint !== undefined);
  self.postMessage({ revision, query, term, hint, hits }, [hits.buffer]);
};
