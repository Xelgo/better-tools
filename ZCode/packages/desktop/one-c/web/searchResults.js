// Each panel keeps its own selection and watches only the projects of its last search.
window.searchResults = (() => {
  const panels = [];
  let last;

  function control(id) {
    // Both panels can be visible in separate docks.
    const panel = last && panelDock.isSelected(last) ? last : panels.find(item => panelDock.isSelected(item));
    return panel?.querySelector(id === "searchNext" ? ".nextHit" : ".previousHit");
  }

  function create(panel, list, prefix, accepts) {
    const next = $(prefix + "Next"), previous = $(prefix + "Previous");
    const stale = $(prefix + "Stale"), draft = $(prefix + "Draft");
    const groups = new Map();
    let scope, current, git = {};
    panels.push(panel);
    const select = () => { last = panel; };
    panel.addEventListener("focusin", select);
    panel.addEventListener("pointerdown", select);

    function reset(addresses) {
      select();
      scope = new Set(addresses);
      current = null;
      groups.clear();
      list.replaceChildren();
      list.scrollTop = 0;
      next.disabled = previous.disabled = stale.hidden = true;
      drafts();
    }

    function includes(path) {
      return scope && accepts(path) && scope.has(projects.forPath(path)?.cfg?.path);
    }
    function drafts() {
      draft.hidden = !tabs.some(t => t.dirty && includes(t.path));
    }
    function changed(path) {
      if (includes(path)) stale.hidden = false;
    }
    function sync(changes) {
      const before = git;
      git = changes.git;
      if (!scope || !stale.hidden) return;
      for (const path of changes.paths) changed(path);
      for (const address of scope) {
        const p = projects.forPath(address);
        const root = p?.project.gitRoot;
        // tree_stamps reports HEAD, index and logs/HEAD. Staging alone does not affect the search.
        const checkout = root && before[root] && git[root] && before[root].split(" ")[0] !== git[root].split(" ")[0];
        if (changes.reset || changes.roots.includes(p?.workspaceId) || checkout) stale.hidden = false;
      }
    }

    function group(parent, key, label, glyph) {
      if (!groups.has(parent)) groups.set(parent, new Map());
      const children = groups.get(parent);
      if (!children.has(key)) {
        const branch = document.createElement("details"), heading = document.createElement("summary");
        branch.open = true;
        branch.dataset.key = key;
        heading.innerHTML = glyph + esc(label);
        heading.title = key;
        branch.append(heading);
        const after = [...parent.children].find(child => child.dataset.key > key);
        parent.insertBefore(branch, after || null);
        children.set(key, branch);
      }
      return children.get(key);
    }

    function projectGroup(p, parent = list) {
      return group(parent, p.workspaceId, p.label, nodeIcon(p.type, "projectIcon"));
    }

    function fileGroup(path, mode = "bsl", parent = list) {
      if (!projects.forPath(path)?.cfg) return;
      const info = moduleInfo.describe(path);
      const project = projectGroup(info.project, parent);
      const object = group(project, info.object, info.objectName, nodeIcon({ kind: info.kind || "Object" }));
      return group(object, path, info.moduleName, nodeIcon(mode));
    }

    function append(hit, html, parent) {
      const path = hit.modulePath;
      const mode = /\.bsl$/i.test(path) ? "bsl" : "xml";
      const file = fileGroup(path, mode, parent);
      if (!file) return;
      const button = document.createElement("button");
      const pos = hit.line + ":" + hit.column;
      button.innerHTML = "<small>" + pos + "</small>" + html;
      button.title = [projects.displayPath(path) + " · " + pos, hit.note, hit.text].filter(Boolean).join("\n");
      button.onclick = () => navigate(button, hit, mode);
      file.append(button);
      next.disabled = previous.disabled = false;
      return button;
    }

    async function navigate(button, hit, mode) {
      current?.removeAttribute("aria-current");
      current = button;
      current.setAttribute("aria-current", "true");
      for (let group = button.closest("details"); group !== list; group = group.parentElement) group.open = true;
      button.scrollIntoView({ block: "nearest" });
      const path = hit.modulePath;
      try {
        const node = await resolveFileNode(path);
        if (current !== button) return;
        const project = projects.forPath(path);
        if (!project?.cfg) return status(tr("Проект отключён"), true);
        const tab = await show(node || { kind: mode, label: path, path, workspaceId: project.workspaceId }, mode);
        if (current !== button || !tab || active !== tab) return;
        if (!tab.ready || tab.revision?.startsWith("missing:")) {
          changed(path);
          return status(mode === "bsl" ? tr("Не удалось открыть файл модуля. Повторите поиск.") :
            tr("Не удалось открыть файл XML. Повторите поиск."), true);
        }
        jumpLine(hit.line, hit.column);
        const range = new monaco.Range(hit.line, hit.column, hit.line, hit.column + hit.match.length);
        if (tab.model.getValueInRange(range) === hit.match) {
          editor.setSelection(range);
          editor.revealRangeInCenter(range);
        } else if (!tab.dirty) changed(path);
      } catch (error) {
        status(error.message, true);
      }
    }
    function move(step) {
      const buttons = [...list.querySelectorAll("details button")];
      const start = current ? buttons.indexOf(current) : step > 0 ? -1 : 0;
      buttons.at((start + step) % buttons.length)?.click();
    }
    next.onclick = () => move(1);
    previous.onclick = () => move(-1);
    list.onkeydown = event => {
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      event.preventDefault();
      const rows = [...list.querySelectorAll("summary, button")].filter(row => row.getClientRects().length);
      rows[rows.indexOf(event.target) + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
    };
    return { reset, projectGroup, fileGroup, append, includes, changed, drafts, sync };
  }
  return { create, control };
})();
