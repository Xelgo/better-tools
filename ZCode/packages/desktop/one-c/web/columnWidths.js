// Bind to the actual cells: detached panels move to a different document.
window.columnWidths = (() => {
  const saved = new WeakMap();
  const width = cell => cell.getBoundingClientRect().width;
  const sum = sizes => sizes.reduce((a, b) => a + b, 0);

  function grip(cell, start) {
    const handle = cell.ownerDocument.createElement("i");
    handle.className = "columnGrip";
    handle.setAttribute("aria-hidden", "true");
    cell.classList.add("columnLabel");
    cell.append(handle);
    handle.onclick = e => {
      e.preventDefault();
      e.stopPropagation();
    };
    handle.onpointerdown = e => {
      if (e.button !== 0 || !e.isPrimary) return;
      e.preventDefault();
      e.stopPropagation();
      const resize = start();
      handle.setPointerCapture(e.pointerId);
      handle.onpointermove = move => {
        if (move.pointerId === e.pointerId) resize(move.clientX - e.clientX);
      };
      handle.onlostpointercapture = () => { handle.onpointermove = null; };
    };
  }

  // Preserve automatic layout until the first drag. A colgroup also works
  // with grouped headings and rows that contain cells spanning several columns.
  function table(host, owner = host, keys) {
    const node = host.querySelector("table");
    const row = node?.tHead?.rows;
    if (!row?.length) return;
    const cells = Array.from(row[row.length - 1].cells);
    // Use the field name for dynamic collection columns, not the ordinal:
    // later pages can insert the value and type before an existing field.
    const fixed = cells.length - (owner.columns?.length || 0);
    const names = keys || cells.map((cell, i) => i >= fixed ? owner.columns[i - fixed] :
      (cell.getAttribute("aria-label") || i));
    let cols;
    function apply(sizes, changed) {
      if (!cols) {
        changed = undefined;
        node.classList.add("sizedTable");
        const group = node.ownerDocument.createElement("colgroup");
        node.prepend(group);
        cols = cells.map(() => group.appendChild(node.ownerDocument.createElement("col")));
      }
      node.style.width = sum(sizes) + "px";
      if (changed === undefined) sizes.forEach((size, i) => { cols[i].style.width = size + "px"; });
      else cols[changed].style.width = sizes[changed] + "px";
    }
    const previous = saved.get(owner);
    if (previous) apply(names.map(name => previous.get(name) ?? 120));
    cells.forEach((cell, i) => {
      if (!cell.hasChildNodes()) return; // action buttons have no heading
      grip(cell, () => {
        const sizes = cells.map(width);
        const initial = sizes[i];
        const widths = new Map(names.map((name, j) => [name, sizes[j]]));
        saved.set(owner, widths);
        return delta => {
          sizes[i] = Math.max(Math.min(48, initial), initial + delta);
          widths.set(names[i], sizes[i]);
          apply(sizes, i);
        };
      });
    });
  }

  // The virtual problem list and some editors scroll separately from their heading.
  function grid(head, rows, owner = rows || head.parentElement) {
    const cells = Array.from(head.children);
    const host = head.parentElement;
    const key = JSON.stringify(cells.map(cell => cell.textContent));
    if (!saved.has(owner)) saved.set(owner, new Map());
    const layouts = saved.get(owner);
    const apply = sizes => {
      for (const target of rows ? [head, rows] : [host]) {
        target.style.setProperty("--column-tracks", sizes.map(n => n + "px").join(" "));
        target.style.setProperty("--column-sum", sum(sizes) + "px");
        if (rows) sizes.forEach((size, i) => target.style.setProperty("--track-" + i, size + "px"));
      }
    };
    if (rows) rows.addEventListener("scroll", () => { head.scrollLeft = rows.scrollLeft; });
    if (layouts.has(key)) apply(layouts.get(key));
    else if (!rows) {
      host.style.removeProperty("--column-tracks");
      host.style.removeProperty("--column-sum");
    }
    cells.forEach((cell, i) => grip(cell, () => {
      const sizes = cells.map((item, j) => width(item) || layouts.get(key)?.[j] || 120);
      const initial = sizes[i];
      return delta => {
        sizes[i] = Math.max(48, initial + delta);
        layouts.set(key, sizes);
        apply(sizes);
      };
    }));
  }

  function property(row, palette) {
    const label = row.firstElementChild;
    grip(label, () => {
      const initial = width(label);
      return delta => {
        const ratio = Math.max(20, Math.min(80, 100 * (initial + delta) / width(row)));
        palette.style.setProperty("--property-label", ratio + "%");
      };
    });
  }

  const find = selector => document.querySelector(selector);
  grid(find(".problemColumns"), find("#problemList"));
  grid(find(".processHead"));
  grid(find(".eventColumns"));
  grid(find(".preHead"));
  grid(find(".supportHead"), find("#supportRows"));
  return { table, grid, property };
})();
