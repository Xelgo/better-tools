// The Git index and the list of measurements both select ranges in visible order.
window.selectListRows = (selected, keys, additive, range) => {
  if (!additive) selected.clear();
  const remove = additive && !range && keys.every((key) => selected.has(key));
  for (const key of keys) {
    if (remove) selected.delete(key);
    else selected.add(key);
  }
};

// The same file can have both a working copy and a staged version. Selection belongs to one side.
window.createGitIndex = ({ change, inspect }) => {
  let tree = false, ready = false, currentProject, activeSide, anchor;
  let selected = new Set();
  const height = 25;
  const ctrl = (event) => event.ctrlKey || event.metaKey;
  const fileName = (path) => path.slice(path.lastIndexOf("/") + 1);
  const byName = new Intl.Collator("ru", { numeric: true, sensitivity: "base" });
  const button = (id, title, glyph) =>
    '<button id="' + id + '" title="' + title + '" aria-label="' + title + '">' + glyph + "</button>";

  function section(staged) {
    const id = staged ? "gitStaged" : "gitWorking";
    const command = staged ? "gitUnstage" : "gitStage";
    const title = staged ? tr("В индексе") : tr("Вне индекса");
    const action = (which) => staged ? tr("Убрать {which} из индекса", { which: (which) + "" }) : tr("Добавить {which} в индекс", { which: (which) + "" });
    const sign = staged ? "−" : "+";
    const pane = document.createElement("section");
    pane.className = "gitSection";
    pane.innerHTML = '<div class="gitSectionBar"><strong>' + title + '</strong><span></span>' +
      button(command, action(tr("выделенные файлы")), sign) +
      button(command + "All", action(tr("все файлы проекта")), sign + sign) +
      button(id + "Expand", tr("Развернуть все папки"), icon("unfold-vertical")) +
      button(id + "Collapse", tr("Свернуть все папки"), icon("fold-vertical")) +
      '</div><div class="gitEntries" tabindex="0" role="group" aria-label="' + title + '" id="' + id + '"></div>';
    $("gitFiles").append(pane);
    const side = {
      id, staged, command, list: $(id), count: pane.querySelector(".gitSectionBar span"),
      entries: new Map(), closed: new Set(), rows: [], cursor: -1, folders: new Map(),
    };
    $(command).onclick = () => submit(side, false);
    $(command + "All").onclick = () => submit(side, true);
    $(id + "Expand").onclick = () => {
      side.closed.clear();
      layout(side);
    };
    $(id + "Collapse").onclick = () => {
      side.closed = new Set(side.folders.keys());
      layout(side);
    };
    side.list.onclick = (e) => {
      const button = e.target.closest("[data-row]");
      if (!button || !ready) return;
      const index = Number(button.dataset.row);
      const row = side.rows[index];
      if (row.children && e.target.closest(".gitTwisty")) toggle(side, index);
      else choose(side, index, e.shiftKey, ctrl(e));
    };
    side.list.ondblclick = (e) => {
      const folder = e.target.closest("[data-folder]");
      if (ready && folder && !e.target.closest(".gitTwisty")) toggle(side, Number(folder.dataset.row));
    };
    side.list.onkeydown = (e) => keyboard(side, e);
    side.list.onscroll = () => {
      if (side.rows.length > 300) draw(side);
    };
    return side;
  }
  const working = section(false), staged = section(true);
  const sides = [working, staged];

  function directories(side) {
    const root = { children: [], path: "" };
    side.folders.clear();
    for (const path of side.entries.keys()) {
      let parent = root;
      const parts = path.split("/");
      for (const part of parts.slice(0, -1)) {
        const key = parent.path ? parent.path + "/" + part : part;
        if (!side.folders.has(key)) {
          const folder = { path: key, children: [] };
          parent.children.push(folder);
          side.folders.set(key, folder);
        }
        parent = side.folders.get(key);
      }
      parent.children.push({ path });
    }
    function sort(folder) {
      folder.children.sort((a, b) => Number(!!b.children) - Number(!!a.children) ||
        byName.compare(fileName(a.path), fileName(b.path)));
      for (const child of folder.children) if (child.children) sort(child);
    }
    sort(root);
    return root;
  }

  function layout(side) {
    const previous = side.rows[side.cursor]?.path;
    side.rows = [];
    function append(folder, depth) {
      for (const item of folder.children) {
        side.rows.push({ ...item, depth });
        if (item.children && !side.closed.has(item.path)) append(item, depth + 1);
      }
    }
    if (tree) append(side.root ??= directories(side), 0);
    else for (const path of side.entries.keys()) side.rows.push({ path, depth: 0 });
    side.cursor = side.rows.findIndex((row) => row.path === previous);
    side.start = -1;
    side.list.scrollTop = 0;
    draw(side);
  }

  function toggle(side, index) {
    const path = side.rows[index].path;
    if (side.closed.has(path)) side.closed.delete(path);
    else side.closed.add(path);
    const offset = side.list.scrollTop;
    side.cursor = index;
    layout(side);
    side.list.scrollTop = offset;
    focusRow(side, index);
  }

  function rowHTML(side, row, index) {
    const path = esc(row.path);
    const common = '<button tabindex="-1" data-row="' + index + '" style="--depth:' + row.depth +
      '" title="' + path + '" aria-label="' + path + '" ';
    if (row.children) {
      const open = !side.closed.has(row.path);
      return common + 'data-folder="' + path + '" aria-expanded="' + open + '">' +
        '<span class="gitTwisty">' + icon(open ? "chevron-down" : "chevron-right") + "</span>" +
        icon(open ? "folder-open" : "folder", "gitFolderIcon") +
        '<span class="gitFileName">' + esc(fileName(row.path)) + "</span></button>";
    }
    const c = side.entries.get(row.path);
    const mark = c.isConflicted ? "!" : c.isUntracked ? "?" : side.staged ? c.x : c.y;
    return common + 'data-path="' + path + '" data-staged="' + side.staged + '">' +
      '<code>' + esc(mark || "·") + "</code>" + (tree ? icon("file-code-2") : "") +
      '<span class="gitFileName">' + (tree ? esc(fileName(row.path)) : path) +
      '</span><small>+' + c.added + " −" + c.removed + "</small></button>";
  }

  function draw(side) {
    const list = side.list, length = side.rows.length;
    const start = length > 300 ? Math.max(0, Math.floor(list.scrollTop / height) - 25) : 0;
    const end = length > 300 ? Math.min(length, start + Math.ceil(list.clientHeight / height) + 55) : length;
    if (start === side.start && end === side.end) return;
    side.start = start;
    side.end = end;
    if (list.contains(document.activeElement)) list.focus({ preventScroll: true });
    list.innerHTML = '<div style="height:' + start * height + 'px"></div>' +
      side.rows.slice(start, end).map((r, i) => rowHTML(side, r, start + i)).join("") +
      '<div style="height:' + (length - end) * height + 'px"></div>';
    markRows(side);
  }

  function markRows(side) {
    for (const row of side.list.querySelectorAll("[data-path]"))
      row.setAttribute("aria-pressed", String(side === activeSide && selected.has(row.dataset.path)));
  }

  function controls(enabled = ready) {
    ready = enabled;
    for (const side of sides) {
      const n = side === activeSide && side.entries.size ? selected.size : 0;
      side.count.textContent = n ? n + " / " + side.entries.size : String(side.entries.size);
      side.count.title = tr("Выделено {n} из {size}", { n: (n) + "", size: (side.entries.size) + "" });
      $(side.command).disabled = !ready || !n;
      $(side.command + "All").disabled = !ready || !side.entries.size;
      for (const key of ["Expand", "Collapse"]) {
        $(side.id + key).hidden = !tree;
        $(side.id + key).disabled = !ready || !side.folders.size;
      }
      markRows(side);
    }
  }

  function focusRow(side, index) {
    const list = side.list;
    side.cursor = index;
    if (index * height < list.scrollTop) list.scrollTop = index * height;
    else if ((index + 1) * height > list.scrollTop + list.clientHeight)
      list.scrollTop = (index + 1) * height - list.clientHeight;
    draw(side);
    list.querySelector('[data-row="' + index + '"]')?.focus({ preventScroll: true });
  }

  function choose(side, index, range, additive) {
    const row = side.rows[index];
    const first = range && side === activeSide ? side.rows.findIndex((item) => item.path === anchor) : -1;
    if (activeSide !== side) selected.clear();
    activeSide = side;
    if (first < 0) anchor = row.path;
    const paths = row.children && first < 0
      ? [...side.entries.keys()].filter((key) => key.startsWith(row.path + "/"))
      : first < 0 ? [row.path] : side.rows.slice(Math.min(first, index), Math.max(first, index) + 1)
        .filter((r) => !r.children).map((r) => r.path);
    window.selectListRows(selected, paths, additive, range);
    focusRow(side, index);
    controls();
    if (!row.children && !range && !additive) inspect(row.path, side.staged);
  }

  function keyboard(side, e) {
    if (!ready || !side.rows.length || e.altKey) return;
    const index = Math.max(0, side.cursor);
    const row = side.rows[index];
    if (ctrl(e) && e.code === "KeyA") {
      activeSide = side;
      selected = new Set(side.entries.keys());
      anchor = row.path;
      controls();
    } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      const offset = e.key === "ArrowDown" ? 1 : -1;
      const next = Math.max(0, Math.min(side.rows.length - 1, side.cursor + offset));
      if (ctrl(e) && !e.shiftKey) focusRow(side, next);
      else choose(side, next, e.shiftKey, ctrl(e));
    } else if (row.children && ["ArrowRight", "ArrowLeft", "Enter"].includes(e.key)) {
      if (e.key === "Enter" || side.closed.has(row.path) === (e.key === "ArrowRight")) toggle(side, index);
    } else if (e.key === " " || e.key === "Enter") {
      choose(side, index, e.shiftKey, ctrl(e));
    } else return;
    e.preventDefault();
    e.stopPropagation();
  }

  function setTree(value) {
    tree = value;
    $("gitListView").setAttribute("aria-pressed", String(!tree));
    $("gitTreeView").setAttribute("aria-pressed", String(tree));
    for (const side of sides) layout(side);
    controls();
  }
  $("gitListView").onclick = () => setTree(false);
  $("gitTreeView").onclick = () => setTree(true);

  function render(snapshot, project) {
    if (project !== currentProject) {
      currentProject = project;
      selected.clear();
      anchor = activeSide = null;
      for (const side of sides) side.closed.clear();
    }
    for (const side of sides) {
      const changes = side.staged ? snapshot?.stagedChanges : snapshot?.unstagedChanges;
      side.entries = new Map((changes || []).map((c) => [c.workspaceRelativePath, c]));
      side.root = null;
      side.folders.clear();
      side.list.parentElement.classList.toggle("gitEmpty", !side.entries.size);
      layout(side);
    }
    if (snapshot && activeSide) {
      for (const path of selected) if (!activeSide.entries.has(path)) selected.delete(path);
    }
    controls(false);
  }

  function submit(side, all, question) {
    if (!ready || (!all && side !== activeSide)) return;
    const paths = all ? [...side.entries.keys()] : [...selected];
    if (!paths.length) return;
    const whole = all || (side.staged && selected.size === side.entries.size);
    return change((side.staged ? "unstage" : "stage") + (whole ? "Project" : ""), { paths }, question, () => {
      activeSide = side.staged ? working : staged;
      selected = all ? new Set() : new Set(paths);
      anchor = paths[0];
    });
  }

  for (const side of sides) new ResizeObserver(() => draw(side)).observe(side.list);
  return { render, controls, stageProject: (question) => submit(working, true, question) };
};
