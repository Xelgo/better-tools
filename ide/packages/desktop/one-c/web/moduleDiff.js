// Line coordinates are zero-based, end exclusive. Match equal lines in order.
// Bound the number of candidate pairs for generated modules with repeated lines.
function changes(center, side, column) {
  let start = 0,
    a = center.length,
    b = side.length;
  while (start < a && start < b && center[start] === side[start]) start++;
  while (a > start && b > start && center[a - 1] === side[b - 1]) {
    a--;
    b--;
  }
  const positions = new Map(),
    counts = new Map();
  for (let i = start; i < b; i++) {
    if (!positions.has(side[i])) positions.set(side[i], []);
    positions.get(side[i]).push(i);
  }
  for (let i = start; i < a; i++) counts.set(center[i], (counts.get(center[i]) || 0) + 1);
  let budget = Math.max(500000, a + b);
  for (const [line, n] of [...counts].sort((x, y) => x[1] - y[1])) {
    const cost = n * (positions.get(line)?.length || 0);
    if (cost > budget) positions.delete(line);
    else budget -= cost;
  }
  // The shortest ending position for each length of common subsequence.
  const tails = [];
  for (let i = start; i < a; i++) {
    const matches = positions.get(center[i]);
    if (!matches) continue;
    for (let k = matches.length - 1; k >= 0; k--) {
      const j = matches[k];
      let lo = 0,
        hi = tails.length;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (tails[mid].j < j) lo = mid + 1;
        else hi = mid;
      }
      if (tails[lo]?.j !== j) tails[lo] = { i, j, prev: tails[lo - 1] };
    }
  }
  const result = [];
  function gap(from, other) {
    if (from === a && other === b) return;
    const delta = b - other - (a - from);
    if (column === undefined) result.push({ from, to: a, delta, part: side.slice(other, b) });
    else result.push({ from, to: a, column, delta });
  }
  for (let item = tails.at(-1); item; item = item.prev) {
    gap(item.i + 1, item.j + 1);
    a = item.i;
    b = item.j;
  }
  gap(start, start);
  return result;
}

// Both alignments share the result's line numbers. Only overlapping edits
// share a block, so an adjacent insertion can be transferred independently.
function align(left, center, right) {
  const edits = changes(center, left, 0)
    .concat(changes(center, right, 2))
    .sort((x, y) => x.from - y.from || x.to - y.to);
  const blocks = [],
    offset = [0, 0, 0];
  let visual = 0,
    end = 0;
  for (let i = 0; i < edits.length; ) {
    let { from, to } = edits[i];
    const delta = [0, 0, 0],
      changed = [false, true, false];
    do {
      const e = edits[i++];
      changed[e.column] = true;
      delta[e.column] += e.delta;
      to = Math.max(to, e.to);
    } while (
      i < edits.length &&
      (edits[i].from < to || (to === from && edits[i].from === from && edits[i].to === to))
    );
    const starts = offset.map((n) => from + n);
    const counts = delta.map((n) => to - from + n);
    for (let j = 0; j < 3; j++) offset[j] += delta[j];
    visual += from - end;
    const height = Math.max(...counts);
    blocks.push({ starts, counts, changed, visual, height });
    visual += height;
    end = to;
  }
  return blocks;
}

let leftLines, rightLines;
if (typeof window !== "undefined") window.moduleLineChanges = changes;
else self.onmessage = ({ data }) => {
  if (data.base) {
    // A common EndProcedure at EOF may belong to a newly appended routine.
    // Anchor it to the declaration so the preceding edit stays a separate hunk.
    function anchors(lines) {
      let name = "";
      return lines.map(line => {
        const declaration = /^\s*(?:(?:Асинх|Async)\s+)?(?:Процедура|Функция|Procedure|Function)\s+([\p{L}\d_]+)/iu.exec(line);
        if (declaration) name = declaration[1].toLowerCase();
        if (name && /^\s*(?:КонецПроцедуры|EndProcedure|КонецФункции|EndFunction)\s*;?\s*(?:\/\/.*)?$/i.test(line)) {
          const anchored = line + "\0" + name;
          name = "";
          return anchored;
        }
        return line;
      });
    }
    const blocks = align(anchors(data.left), anchors(data.base), anchors(data.right));
    for (const b of blocks) {
      const same = b.counts[0] === b.counts[2] &&
        data.left.slice(b.starts[0], b.starts[0] + b.counts[0]).every((line, i) => line === data.right[b.starts[2] + i]);
      b.conflict = b.changed[0] && b.changed[2] && !same;
      b.choice = b.conflict ? null : b.changed[0] ? 0 : 2;
    }
    self.postMessage({ blocks });
    return;
  }
  if (data.left) {
    leftLines = data.left;
    rightLines = data.right;
  }
  self.postMessage({ version: data.version, blocks: align(leftLines, data.center, rightLines) });
};
