// Read-only BslEdit views. The frame owns its renderer, selection and scroll
// state. Neither side consults the active editor or a file in the working tree.
window.gitObjectDiff = (() => {
  const shell = `<!doctype html><html lang="ru"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data: blob:; font-src data:">
    <link rel="stylesheet" href="formCore/core.min.css">
    <link rel="stylesheet" href="gitObjectDiff.css">
    <script src="formCore/core.min.js"></script>
    <script src="formCore/diff.min.js"></script>
    </head><body><main></main></body></html>`;

  function kind(xml) {
    if (!xml || xml.includes("<!DOCTYPE")) return;
    const root = xml.match(/^\s*(?:(?:<\?[^>]*\?>|<!--(?:[^-]|-(?!->))*-->)\s*)*<(?:[\w.-]+:)?(\w+)\b([^>]*)>/);
    if (root?.[1] === "document" && root[2].includes("v8.1c.ru/8.2/data/spreadsheet")) return "sheet";
    if (root?.[1] === "Form" && (root[2].includes("xcf/logform") || /<(ChildItems|AutoCommandBar|Attributes)\b/.test(xml)))
      return "form";
  }

  function kindOf({ left, right }) {
    if (left === null || right === null) return kind(left ?? right);
    const first = kind(left);
    return first && kind(right) === first ? first : null;
  }

  // Guard sparse XML before the renderer expands repeated rows and column
  // sizes. The sheet editor uses the same upper bounds on dimensions and area.
  function checkSheet(xml) {
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    if (doc.querySelector("parsererror")) throw Error();
    let height = 1, width = 1, repeated = 0;
    for (const node of doc.documentElement.children) {
      const read = name => Number.parseInt(Array.from(node.children).find(child => child.localName === name)?.textContent || "0", 10);
      if (node.localName === "columns") {
        width = Math.max(width, read("size"));
        for (const index of node.querySelectorAll("columnsItem > index")) width = Math.max(width, Number.parseInt(index.textContent, 10) + 1);
      } else if (node.localName === "height") height = Math.max(height, Number.parseInt(node.textContent, 10));
      else if (node.localName === "rowsItem") {
        const start = read("index"), end = Math.max(start, read("indexTo"));
        height = Math.max(height, end + 1);
        repeated += end - start + 1;
        if (start < 0) throw Error();
      } else if (node.localName === "merge") {
        if (read("r") < -1 || read("c") < -1 || read("h") < 0 || read("w") < 0) throw Error();
        width = Math.max(width, read("c") + read("w") + 1);
        height = Math.max(height, read("r") + read("h") + 1);
      }
    }
    if (![width, height, repeated].every(Number.isSafeInteger) || width > 16384 || height > 100000 ||
        repeated > 100000 || width * height > 180000)
      throw Error(tr("Макет слишком большой для визуального сравнения. Откройте «Тексты»."));
  }

  function sheetDiff(api, before, after, missing) {
    if (missing) {
      // A placeholder sheet has one empty cell. Do not match it against a
      // real row or column of a new or deleted document.
      const added = missing === "left";
      const rows = (added ? after : before).rows.map((_, index) =>
        added ? { kind: "added", right: index } : { kind: "removed", left: index });
      return { rows, columns: [], meta: [] };
    }
    const diff = api.TemplateDiff.compare(before, after);
    const filled = (model, y, x) => {
      const info = api.TemplatePreview.cellInfo(model, y, x);
      return !!(info.text || info.parameter || info.detail || info.cell?.note || info.cell?.translations);
    };
    // A filled, cleared and edited cell can all belong to the same row.
    // Keep them separately selectable, even under the change type filter.
    diff.rows = diff.rows.flatMap(row => {
      if (!row.cells.length) return row;
      const groups = { added: [], changed: [], removed: [] };
      for (const cell of row.cells) {
        const was = filled(before, row.left, cell.leftCol);
        const now = filled(after, row.right, cell.rightCol);
        groups[was === now ? "changed" : now ? "added" : "removed"].push(cell);
      }
      return Object.entries(groups).flatMap(([cellKind, cells]) => {
        const changes = cellKind === "changed" ? row.changes : [];
        return cells.length || changes.length ? [{ ...row, cellKind, cells, changes }] : [];
      });
    });
    return diff;
  }

  // The designer also shows fields that have not been bound to data yet.
  // Only the visual model gets a placeholder. FormDiff uses the source XML.
  function showUnbound(items) {
    for (const item of items || []) {
      if (item.tag.endsWith("Field") && !item.properties.DataPath && !item.childItems?.length)
        item.properties.DataPath = item.name;
      showUnbound(item.childItems);
    }
  }

  // FormDiffView focuses one card at a time. Keep all visible changes marked
  // as well, including after a page switch or a new layout of the controls.
  function markControls(doc, entries) {
    for (const side of ["left", "right"]) {
      const pane = doc.querySelector(".fpd-preview-" + side);
      const marks = new Map();
      for (const entry of entries) {
        if (entry.base) continue;
        if (entry.type === "order") {
          for (const item of entry.moved) marks.set(side === "left" ? item.beforeId : item.afterId, "changed");
        } else if (entry.type === "element") {
          const item = side === "left" ? entry.before : entry.after;
          if (item) marks.set(item.id || item.name, entry.kind);
        }
      }
      function apply() {
        for (const node of pane.querySelectorAll("[data-id], [data-page-source-name]")) {
          const change = marks.get(node.dataset.id) || marks.get(node.dataset.pageSourceName);
          if (change) node.dataset.change = change;
        }
      }
      apply();
      new MutationObserver(apply).observe(pane, { subtree: true, childList: true });
    }
  }

  function render(frame, type, pair, current, base, currentFirst) {
    const doc = frame.contentDocument, api = frame.contentWindow, main = doc.querySelector("main");
    const sheet = type === "sheet";
    function side(xml, label) {
      if (!sheet && xml === null) return { label };
      if (sheet && xml !== null) checkSheet(xml);
      const parser = sheet ? api.TemplatePreview : api.FormPreview;
      const { model, error } = parser.parse(xml ?? "<document/>");
      if (error || !model) throw Error(error);
      if (!sheet) showUnbound(model.childItemsRoot);
      return { label, model };
    }
    doc.body.insertAdjacentHTML("afterbegin", api.formIcons);
    // BslEdit calls the older side "left". Keep before → after for the
    // change cards, and use the IDE's current-on-left ordering for the panes.
    const left = side(pair.right, base), right = side(pair.left, current);
    const missing = pair.left === null ? "right" : pair.right === null ? "left" : null;
    const diff = sheet ? sheetDiff(api, left.model, right.model, missing) : api.FormDiff.compareXml(pair.right, pair.left);
    if (diff.error) throw Error(diff.error);
    doc.body.classList.toggle("currentFirst", currentFirst);
    const view = (sheet ? api.TemplateDiffView : api.FormDiffView).render(doc, main, { left, right, diff });
    const empty = main.querySelector(sheet ? ".tpd-empty" : ".fpd-empty");
    if (empty && pair.left !== pair.right && !missing)
      empty.textContent = tr('XML отличается. Откройте "Тексты".');
    if (!sheet) markControls(doc, diff.entries);
    else if (missing) doc.querySelector(".tpd-pane-" + missing + " .tp-root").hidden = true;
    return view;
  }

  function create(host, currentFirst) {
    let view, theme;

    function show(type, pair, current, base) {
      const frame = document.createElement("iframe");
      frame.title = tr("Сравнение объектов");
      frame.onload = () => {
        if (!frame.isConnected) return;
        try {
          const sync = () => {
            const dark = document.body.classList.contains("dark");
            frame.contentDocument.documentElement.classList.toggle("theme-dark", dark);
            frame.contentDocument.body.classList.toggle("dark", dark);
          };
          sync();
          theme = new MutationObserver(sync);
          theme.observe(document.body, { attributes: true, attributeFilter: ["class"] });
          view = render(frame, type, pair, current, base, currentFirst);
        } catch (error) {
          clear();
          host.textContent = tr("Не удалось сравнить объекты. Откройте «Тексты» для просмотра XML.") + "\n" + error.message;
        }
      };
      frame.srcdoc = shell;
      host.replaceChildren(frame);
    }

    function clear() {
      theme?.disconnect();
      view?.destroy();
      view = theme = null;
      host.replaceChildren();
    }
    return { show, clear };
  }
  return { kindOf, create };
})();
