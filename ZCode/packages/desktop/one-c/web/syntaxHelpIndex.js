// Shared by the desktop and stdio. Names and search over the contents rows of the local reader.
globalThis.syntaxHelpIndex = (() => {
  function build({ rows, version }) {
    const items = [], roots = [], names = new Map(), types = new Map();
    for (const [parentId, title, english, page] of rows) {
      const parent = items[parentId];
      // Concrete metadata types share one help page, e.g. DocumentObject.<Document name>.
      const keys = [...new Set([title, english].filter(Boolean).map(s => s.toLowerCase())
        .flatMap(key => [key, key.split(".<")[0]]))];
      const node = { id: items.length, title, english, page, parent, keys, children: [] };
      node.root = parent?.root ?? node.id;
      (parent ? parent.children : roots).push(node);
      items.push(node);
      for (const key of keys) {
        if (page === "type") types.set(key, node);
        if (!names.has(key)) names.set(key, []);
        names.get(key).push(node);
      }
    }
    return { items, roots, names, types, version };
  }

  function ancestors(node) {
    const list = [];
    for (let p = node.parent; p; p = p.parent) list.unshift(p);
    return list;
  }

  // Exact names come first in hits. A dotted query also names the owners of the topic.
  function find({ items }, text, root = "") {
    const parts = text.trim().toLowerCase().replace(/\.<[^<>]*>/g, "").split(".").map(s => s.trim());
    const term = parts.pop();
    const exact = [], prefix = [], other = [];
    for (const n of items) {
      if (root && n.root !== Number(root)) continue;
      if (!n.keys.some(k => k.includes(term))) continue;
      if (parts.length && !parts.every(s => ancestors(n).some(p => p.keys.includes(s)))) continue;
      if (n.keys.includes(term)) exact.push(n);
      else if (n.keys.some(k => k.startsWith(term))) prefix.push(n);
      else other.push(n);
    }
    return { exact, hits: [...exact, ...prefix, ...other] };
  }

  // The reader lists installed versions from the newest one.
  const installed = (versions, requested) =>
    versions.find(v => !requested || v === requested || v.startsWith(requested + "."));

  return { build, ancestors, find, installed };
})();
