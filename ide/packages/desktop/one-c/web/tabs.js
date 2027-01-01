function ownerTab(t) {
  return t?.formTab || t?.objectTab || t;
}

// Keep the original title for the session, history and search.
function tabCaption(t) {
  const { n, title } = t;
  if (!n.parent || document.documentElement.lang !== "en") return title;
  if (n.kind === "bsl" && n.label !== "Модуль") return tr(n.label) + " · " + n.parent.label;
  if (dataEditors[t.mode]) return n.parent.label + " · " + tr(n.label);
  if (n.kind === "xml") return tr(n.label) + ".xml";
  return title;
}

window.createTabBar = function createTabBar(closeOwners) {
  const strip = $("tabs"),
    fixed = $("pinnedTabs"),
    normal = $("looseTabs");
  const menu = $("tabMenu"),
    list = $("tabList"),
    search = $("tabSearch"),
    results = $("tabResults");
  const gitTab = $("gitDiffTab");
  const actions = $("tabActions"),
    listButton = $("tabListButton");
  const recent = [];
  const documents = () => tabs.filter((t) => ownerTab(t) === t);
  const dirty = (t) => tabs.some((v) => v.dirty && ownerTab(v) === t);
  const replaced = (t) => tabs.some((v) => v.replacedDraft && ownerTab(v) === t);
  const saving = (t) => tabs.some((v) => v.saving && ownerTab(v) === t);
  const current = () => ownerTab(active);
  function tabNode(t, project) {
    const path = t.n.path;
    const node = project?.byPath?.get(path);
    // On restore the owner can already be available while its files are still deferred.
    const ext = path.lastIndexOf("/Ext/");
    const parent = node?.parent || (ext < 0 ? null : project?.byPath?.get(path.slice(0, ext) + ".xml"));
    if (!parent) return node || t.n;
    if (t.mode === "bsl") return parent.kind === "group" ? project.cfg : parent;
    if (node?.inline || ["Template", "CommonTemplate"].includes(parent.kind)) return parent;
    // A data editor has its own glyph but inherits its owner's support and origin.
    return node || { ...parent, kind: t.n.kind };
  }
  function signs(el, project = projects.forPath(el.doc.n.path)) {
    const t = el.doc;
    const n = project?.cfg && tabNode(t, project);
    const extension = project?.project.kind === "extension";
    const support = n && projects.isConfiguration(n) ? n.support : undefined;
    const origin = extension && n && !n.deferred && n.extensionOrigin !== "unknown" &&
      (projects.adopted(n) ? tr("Заимствовано из основной конфигурации") : tr("Свой объект расширения"));
    const owner = extension && projects.ownerLabel(project);
    const lines = [tabCaption(t), projects.displayPath(t.path), project && projects.projectTitle(project),
      extension && (owner ? tr("Основная конфигурация {owner}", { owner: (owner) + "" }) : tr("Без привязки к конфигурации")),
      supportEditor.label(support), origin].filter(Boolean);
    const title = lines.join("\n");
    if (el.title !== title) {
      el.title = title;
      el.setAttribute("aria-label", lines.join(", ") + (el.changed ? tr(", есть изменения") : "") +
        (t.pinned ? tr(", закреплена") : ""));
    }
    const image = n ? projects.metadataIcon(n, n, "tabType") : "";
    const badge = extension && n ? icon("puzzle", "tabExtension", "tree-purple") : supportEditor.badge(support);
    const pending = n?.deferred && projects.isConfiguration(n) ? " pendingSupport" : "";
    return '<i class="tabSigns' + pending + '" aria-hidden="true">' + image + badge + "</i>";
  }
  function refreshSigns(project) {
    if (!tabs.length && list.hidden) return;
    for (const el of [...strip.querySelectorAll(".tab"), ...results.querySelectorAll("button")]) {
      if (el.doc.n.workspaceId !== project.workspaceId) continue;
      const html = signs(el, project);
      if (el.signs !== html) {
        el.signs = html;
        el.querySelector(".tabSigns").outerHTML = html;
      }
    }
  }
  // 快速切换模块时 Monaco 释放尚未执行的单词高亮任务，该任务取消并非文件加载失败。
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    if (
      reason?.name === "Canceled" &&
      reason.message === "Canceled" &&
      reason.stack?.includes("/vendor/monaco-editor/") &&
      // Returning to a tab cancels the task as well.
      /\.(dispose|restoreViewState) \(/.test(reason.stack)
    ) event.preventDefault();
  });
  const buttonAt = (t) => [...strip.querySelectorAll(".tab")].find((b) => b.doc === t);
  let timer, writing, selection, stamp = 0;
  let drag = null, pendingDraw = false;
  let lastFocus;
  function persist(target = current() || selection) {
    selection = target;
    clearTimeout(timer);
    timer = setTimeout(() => flush(), 120);
  }
  async function flush(leaving = false) {
    if (writing && !leaving) await writing;
    if (!timer) return writing;
    clearTimeout(timer);
    timer = null;
    const docs = documents().filter(t => projects.forPath(t.path));
    const records = docs.map(t => ({
      path: t.n.path, mode: t.mode, title: t.title,
      // Keep the displayed kind even when the child file belongs to a collapsed branch.
      kind: tabNode(t, projects.forPath(t.n.path)).kind,
      pinned: t.pinned || undefined,
      module: t.n.deferred?.module || (t.lastView && t.lastView !== t ? t.lastView.path : undefined),
    }));
    stamp = Math.max(stamp + 1, Date.now());
    const body = JSON.stringify({ tabs: records, active: docs.indexOf(selection), stamp });
    const sent = apiFetch("session", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body,
      keepalive: new Blob([body]).size < 32768,
    }).then(async r => {
      await r.text();
      if (!r.ok) throw Error();
    }).catch(() => status(tr("Не удалось сохранить вкладки"), true));
    writing = sent;
    await sent;
    if (writing !== sent) return writing;
    writing = null;
    if (timer) await flush();
  }
  window.addEventListener("beforeunload", () => void flush(true));
  window.addEventListener("pagehide", () => void flush(true));
  // The window waits for this before it closes.
  window.flushTabs = () => Promise.all([flush(), buttonBar.flush(), debugTools.flushed()]);

  async function restoreSession(session) {
    let target, distance = Infinity;
    session.tabs?.forEach((record, index) => {
      if (!record) return;
      const { path, mode, kind, pinned } = record;
      const project = projects.forPath(path);
      if (!project?.cfg) return;
      // Keep only the label and locator until the user asks for the metadata branch.
      const t = getDraft({ path, kind, workspaceId: project.workspaceId, deferred: record }, mode);
      if (!t) return;
      t.pinned = !session.pins && pinned;
      const delta = Math.abs(index - session.active);
      if (delta < distance) {
        target = t;
        distance = delta;
      }
    });
    if (session.pins) await restorePins(session.pins);
    target ??= documents()[0];
    if (!target) return false;
    draw();
    if (!active) {
      selection = target;
      await activate(target.lastView || target, true, { restoring: true });
    }
    return true;
  }
  async function resolve({ path, module, mode }, stale) {
    // Loading a restored tab must not expand collapsed branches in the navigator.
    const n = await resolveFileNode(path, false);
    if (!n) return;
    if ((mode === "form" || mode === "object") && n.kind !== "Configuration") await bslContext.expandMetadata(n);
    // Two clicks can share the same branch request. Only the last may bind the tab.
    if (stale?.()) return;
    if (mode === "form" && !n.children?.some(c => c.kind === "xml")) return;
    if (module) {
      const code = n.children?.find(c => c.kind === "bsl" && c.path === module);
      if (code && (isObjectModule(code) || isForm(n))) return getDraft(code, "bsl");
    }
    return getDraft(n, mode);
  }
  function discard(t) {
    const docs = documents(), i = docs.indexOf(t);
    if (i < 0) return;
    const next = docs[i + 1] || docs[i - 1];
    closeOwners([t], next);
  }
  async function restorePins(pins) {
    let index = 0;
    for (const pin of pins) {
      try {
        const draft = tabs.find(t => t.key === pin.mode + ":" + pin.path) || await resolve(pin);
        if (draft) {
          const owner = ownerTab(draft);
          if (owner.pinned) continue;
          if (draft.objectTab) owner.lastView = draft;
          owner.pinned = true;
          move(owner, index++);
        }
      } catch (e) {
        if (e.status !== 404) status(e.message, true);
      }
    }
  }
  function dismiss(restoreFocus = false) {
    menu.hidden = list.hidden = true;
    actions.setAttribute("aria-expanded", "false");
    listButton.setAttribute("aria-expanded", "false");
    menu.replaceChildren();
    results.replaceChildren();
    if (restoreFocus && lastFocus?.isConnected) lastFocus.focus({ preventScroll: true });
    lastFocus = null;
  }
  function place(p, x, y) {
    p.hidden = false;
    p.style.left = Math.max(6, Math.min(x, innerWidth - p.offsetWidth - 6)) + "px";
    p.style.top = Math.max(6, Math.min(y, innerHeight - p.offsetHeight - 6)) + "px";
  }
  function draw() {
    // Replacing the strip during a drag removes the source and the marked drop edge.
    if (drag) {
      pendingDraw = true;
      return;
    }
    const focused = document.activeElement.closest(".tab")?.doc;
    const a = fixed.scrollLeft,
      b = normal.scrollLeft;
    const pinned = [], loose = [], docs = documents();
    const changes = new Set(tabs.filter(t => t.dirty).map(ownerTab));
    const titles = new Map(), repeated = new Set();
    for (const { title, n } of docs) {
      if (titles.has(title) && titles.get(title) !== n.workspaceId) repeated.add(title);
      titles.set(title, n.workspaceId);
    }
    docs.forEach((t, i) => {
      const el = document.createElement("div"),
        pin = t.pinned,
        selected = current() === t && $("gitDiff").hidden;
      el.doc = t;
      el.changed = changes.has(t);
      el.className =
        "tab" + (pin ? " pinned" : "") + (selected ? " active" : "") + (el.changed ? " dirty" : "");
      el.signs = signs(el);
      el.draggable = true;
      el.dataset.index = i;
      el.tabIndex = current() === t ? 0 : -1;
      el.setAttribute("role", "tab");
      el.setAttribute("aria-selected", String(selected));
      const label = pin ? tr("Открепить") : tr("Закрепить");
      el.innerHTML =
        '<button class="tabPin" tabindex="-1" title="' +
        label +
        '" aria-label="' +
        label +
        '">' +
        icon(pin ? "pin-off" : "pin", "pinAction") +
        (pin ? icon("pin", "pinMark") : "") +
        "</button>" + el.signs + "<span>" +
        esc(tabCaption(t) + (repeated.has(t.title) ? " · " + (projects.forPath(t.path)?.label || tr("Проект отключён")) : "")) +
        "</span>" +
        (pin
          ? ""
          : `<button class="tabClose" tabindex="-1" title="${esc(tr("Закрыть"))}" aria-label="${esc(tr("Закрыть"))}">` +
            icon("x") +
            "</button>");
      (pin ? pinned : loose).push(el);
    });
    fixed.replaceChildren(...pinned);
    normal.replaceChildren(...loose);
    fixed.hidden = !fixed.childElementCount;
    normal.hidden = !normal.childElementCount;
    fixed.scrollLeft = a;
    normal.scrollLeft = b;
    listButton.disabled = !tabs.length && !recent.length;
    actions.disabled = listButton.disabled && $("gitDiff").hidden;
    const el = buttonAt(current());
    if (focused) el?.focus({ preventScroll: true });
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (!list.hidden) listResults();
  }
  function move(t, index) {
    const other = documents().filter((n) => n !== t);
    const boundary = other.filter((n) => n.pinned).length;
    const pos = t.pinned ? Math.min(index, boundary) : Math.max(index, boundary);
    tabs.splice(tabs.indexOf(t), 1);
    tabs.splice(other[pos] ? tabs.indexOf(other[pos]) : tabs.length, 0, t);
  }
  function pinTab(t) {
    t.pinned = !t.pinned;
    move(t, documents().filter((n) => n !== t && n.pinned).length);
    draw();
    persist();
    buttonAt(t)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function nextAfterClose(group, docs = documents()) {
    const index = docs.indexOf(current());
    const keep = (t) => !group.includes(t);
    return docs.slice(index + 1).find(keep) || docs.slice(0, index).reverse().find(keep);
  }
  async function close(group, preferred) {
    if (!group.length || group.some((t) => !tabs.includes(t))) return;
    if (group.some(saving)) {
      status(tr("Дождитесь завершения сохранения"), true);
      return;
    }
    const pending = group.filter((t) => dirty(t) || replaced(t));
    if (pending.length) {
      const question =
        tr(
          "Закрыть без сохранения изменений?\n\n{value}{value2}", { value: (pending
          .slice(0, 5)
          .map((t) => "«" + tabCaption(t) + "»" + (dirty(t) ? "" : tr(" · черновик заменён MCP")))
          .join("\n")) + "", value2: (pending.length > 5 ? tr("\nЕщё вкладок: {value}", { value: (pending.length - 5) + "" }) : "") + "" }
        );
      if (!await ask(question, { title: tr("Несохранённые изменения"), yes: tr("Закрыть без сохранения"), danger: true }))
        return;
      // Tabs may have changed while the question was open: close only what it named.
      if (group.some((t) => !tabs.includes(t) || saving(t) || ((dirty(t) || replaced(t)) && !pending.includes(t)))) {
        status(tr("Вкладки изменились. Повторите закрытие."), true);
        return;
      }
    }
    const docs = documents();
    const next = preferred || nextAfterClose(group, docs);
    // History stores the file locator and view only. Discarded text is never recovered.
    for (const t of group) {
      const view = t.lastView || t;
      recent.push({
        n: t.n, title: t.title, path: t.path,
        view: view.n, mode: view.mode,
        idx: docs.indexOf(t),
        pinned: t.pinned,
        key: t.key,
      });
    }
    if (recent.length > 30) recent.splice(0, recent.length - 30);
    closeOwners(group, next);
  }
  function restore(index = recent.length - 1) {
    const [prev] = recent.splice(index, 1);
    if (!prev) return;
    const existing = documents().find((t) => t.key === prev.key);
    if (existing) {
      void openView(existing.lastView || existing);
      return;
    }
    const view = getDraft(prev.view, prev.mode);
    if (!view) return;
    const t = ownerTab(view);
    t.pinned = prev.pinned;
    move(t, prev.idx);
    void openView(view);
  }
  /** The cursor returns to its place in the text. Cards and forms have no text and leave the focus as it is. */
  async function openView(view, keepFocus = false) {
    const opening = activate(view, true),
      focused = document.activeElement;
    view = await opening;
    if (!view || keepFocus || active !== view || !view.ready || !view.model) return;
    // While the module was read the user may have gone on to another field. The strip is drawn again meanwhile.
    const now = document.activeElement;
    if (now === focused || now === document.body || now.closest(".tab")) editor.focus();
  }
  function switchTo(t, keepFocus) {
    if (!t || !tabs.includes(t)) return;
    dismiss();
    return openView(t.lastView || t, keepFocus);
  }
  function openMenu(t, x, y, trigger) {
    dismiss();
    lastFocus = trigger;
    const docs = documents(),
      i = docs.indexOf(t);
    const available = docs.filter((n) => !n.pinned);
    const title = document.createElement("div");
    title.className = "tabMenuTitle";
    const comparison = trigger === gitTab || (!t && !$("gitDiff").hidden);
    title.textContent = comparison ? tr("Сравнение Git") : (t && tabCaption(t)) || tr("Вкладки");
    title.title = t?.path || "";
    menu.append(title);
    function add(id, name, glyph, run, disabled = false, key = "") {
      const b = document.createElement("button");
      b.type = "button";
      b.disabled = disabled;
      b.dataset.command = id;
      b.setAttribute("role", "menuitem");
      b.innerHTML =
        icon(glyph) + "<span>" + name + "</span>" + (key ? "<kbd>" + key + "</kbd>" : "");
      b.onclick = () => {
        dismiss();
        run();
      };
      menu.append(b);
    }
    if (t) {
      add("pin", t.pinned ? tr("Открепить") : tr("Закрепить"), t.pinned ? "pin-off" : "pin", () =>
        pinTab(t),
      );
    }
    if (t || comparison) {
      const zoomed = panelDock.editorZoomed();
      add("editorZoom", zoomed ? tr("Восстановить панели") : tr("Развернуть редактор"),
        zoomed ? "minimize-2" : "maximize-2", panelDock.toggleEditor, false, ideSettings.hint("editorZoom"));
    }
    if (t) {
      add("locate", tr("Показать в дереве"), "locate-fixed", async () => {
        showInTree(t.n.deferred ? await resolveFileNode(t.n.path).catch(() => null) : t.n);
      }, t.n === configuration);
      const project = t.path && projects.forPath(t.path)?.project;
      if (project?.gitRoot)
        add("history", tr("Показать историю"), "history", () => gitTools.showHistory(project.id, t.path.slice(project.prefix.length)));
      menu.append(document.createElement("hr"));
      add("close", tr("Закрыть вкладку"), "x", () => close([t]), saving(t), ideSettings.commandKey("Ctrl+W"));
      function group(id, name, glyph, targets) {
        add(
          id,
          name,
          glyph,
          () => close(targets, id === "saved" || targets.includes(t) ? null : t),
          !targets.length || targets.some(saving),
        );
      }
      group(
        "others",
        tr("Закрыть другие"),
        "layers-2",
        available.filter((n) => n !== t),
      );
      group(
        "left",
        tr("Закрыть слева"),
        "arrow-left-to-line",
        docs.slice(0, i).filter((n) => !n.pinned),
      );
      group(
        "right",
        tr("Закрыть справа"),
        "arrow-right-to-line",
        docs.slice(i + 1).filter((n) => !n.pinned),
      );
      group(
        "saved",
        tr("Закрыть сохранённые"),
        "check-check",
        available.filter((n) => !dirty(n)),
      );
      group(
        "all",
        available.length === docs.length ? tr("Закрыть все") : tr("Закрыть все незакреплённые"),
        "list-x",
        available,
      );
      menu.append(document.createElement("hr"));
    }
    add(
      "restore",
      tr("Вернуть закрытую вкладку"),
      "rotate-ccw",
      restore,
      !recent.length,
      ideSettings.commandKey("Ctrl+Shift+T"),
    );
    actions.setAttribute("aria-expanded", "true");
    place(menu, x, y);
    menu.querySelector("button:enabled")?.focus({ preventScroll: true });
  }
  function listResults() {
    const q = normalized(search.value);
    results.replaceChildren();
    const seen = new Set();
    const changes = new Set(tabs.filter(t => t.dirty).map(ownerTab));
    let heading = false;
    function add(t, index) {
      if (seen.has(t.key) || !normalized(t.title + " " + t.path).includes(q)) return;
      seen.add(t.key);
      const closed = index !== undefined;
      if (closed && !heading) {
        results.insertAdjacentHTML("beforeend", `<div class="tabMenuTitle">${esc(tr("Недавно закрытые"))}</div>`);
        heading = true;
      }
      const b = document.createElement("button");
      b.doc = t;
      b.changed = changes.has(t);
      b.signs = signs(b);
      b.classList.toggle("current", t === current());
      b.innerHTML =
        b.signs +
        "<span>" +
        esc(tabCaption(t)) +
        "</span>" +
        (t.pinned ? icon("pin") : "") +
        (b.changed ? icon("circle-dot", "changed") : "") +
        (t === current() ? icon("check") : "");
      b.onclick = () => {
        if (!closed) return switchTo(t);
        dismiss();
        restore(index);
      };
      results.append(b);
    }
    for (const t of documents()) add(t);
    for (let i = recent.length - 1; i >= 0; i--) add(recent[i], i);
    if (!results.children.length) results.textContent = tr("Вкладки не найдены");
  }

  actions.onclick = () => {
    if (!menu.hidden) {
      dismiss();
      return;
    }
    const r = actions.getBoundingClientRect();
    openMenu(current(), r.right - 326, r.bottom + 5, actions);
  };
  listButton.onclick = () => {
    if (!list.hidden) {
      dismiss();
      return;
    }
    dismiss();
    lastFocus = listButton;
    listButton.setAttribute("aria-expanded", "true");
    search.value = "";
    listResults();
    const r = listButton.getBoundingClientRect();
    place(list, r.right - 380, r.bottom + 5);
    search.focus();
  };
  search.oninput = listResults;
  gitTab.ondblclick = () => panelDock.toggleEditor();
  gitTab.oncontextmenu = e => {
    e.preventDefault();
    openMenu(null, e.clientX, e.clientY, gitTab);
  };
  strip.oncontextmenu = (e) => {
    e.preventDefault();
    const el = e.target.closest(".tab");
    if (el || current() || recent.length) openMenu(el?.doc || current(), e.clientX, e.clientY, el);
  };
  // Activation redraws the strip. Match the document across the two clicks, not its DOM node.
  let clickedKey;
  strip.onclick = (e) => {
    const el = e.target.closest(".tab");
    const previous = clickedKey;
    clickedKey = el && !e.target.closest("button") ? el.doc.key : null;
    if (!el) return;
    if (e.detail === 2 && clickedKey && clickedKey === previous) panelDock.toggleEditor();
    else if (e.target.closest(".tabPin")) pinTab(el.doc);
    else if (e.target.closest(".tabClose")) void close([el.doc]);
    else void switchTo(el.doc);
  };
  strip.onmousedown = (e) => {
    if (e.button === 1) e.preventDefault();
  };
  strip.onauxclick = (e) => {
    const el = e.target.closest(".tab");
    if (e.button === 1 && el) {
      e.preventDefault();
      void close([el.doc]);
    }
  };
  strip.onwheel = (e) => {
    const lane = e.target.closest(".tabLane");
    if (!lane || lane.scrollWidth <= lane.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY))
      return;
    e.preventDefault();
    lane.scrollLeft += e.deltaY;
  };
  function clearDrop() {
    strip.querySelectorAll("[data-edge]").forEach((el) => delete el.dataset.edge);
  }
  strip.ondragstart = (e) => {
    const el = e.target.closest(".tab");
    if (!el) return;
    drag = el.doc;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-zcode-tab", el.dataset.index);
  };
  strip.ondragover = (e) => {
    const el = e.target.closest(".tab");
    clearDrop();
    if (!drag || !el || !!drag.pinned !== !!el.doc.pinned) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const rect = el.getBoundingClientRect();
    el.dataset.edge = e.clientX < rect.left + rect.width / 2 ? "left" : "right";
  };
  function finishDrag() {
    drag = null;
    clearDrop();
    if (pendingDraw) {
      pendingDraw = false;
      draw();
    }
  }
  strip.ondrop = (e) => {
    const el = e.target.closest("[data-edge]");
    if (!el || !drag) return;
    e.preventDefault();
    const docs = documents();
    if (drag !== el.doc && docs.includes(drag) && docs.includes(el.doc) && !!drag.pinned === !!el.doc.pinned) {
      const idx = docs.filter((t) => t !== drag).indexOf(el.doc);
      move(drag, idx + Number(el.dataset.edge === "right"));
      persist();
      pendingDraw = true;
    }
    finishDrag();
  };
  strip.ondragend = finishDrag;
  document.addEventListener(
    "pointerdown",
    (e) => {
      if (!e.target.closest(".tabPopup,#tabListButton,#tabActions")) dismiss();
    },
    true,
  );
  window.addEventListener("blur", () => dismiss());
  window.addEventListener("resize", () => dismiss());
  document.addEventListener(
    "keydown",
    (e) => {
      if (document.querySelector("dialog[open]")) return;
      const shortcut = e.ctrlKey || e.metaKey;
      const docs = documents(),
        idx = docs.indexOf(current());
      let run;
      if (!list.hidden || !menu.hidden) {
        const popup = list.hidden ? menu : list;
        const items = [...popup.querySelectorAll("button:enabled")];
        const start = items.indexOf(document.activeElement);
        if (e.key === "Escape") run = () => dismiss(true);
        else if (["ArrowUp", "ArrowDown"].includes(e.key))
          run = () => {
            const n = e.key === "ArrowDown" ? start + 1 : start < 0 ? items.length - 1 : start - 1;
            items[(n + items.length) % items.length]?.focus();
          };
        else if (e.key === "Enter" && e.target === search) run = () => items[0]?.click();
        else if (e.key === "Tab") dismiss();
        else if (!shortcut) return;
      }
      if (shortcut && !e.altKey) {
        if (!e.shiftKey && ["KeyW", "F4"].includes(e.code))
          run = () => {
            dismiss();
            if (!$("gitDiff").hidden) {
              if (current()) void switchTo(current());
            } else if (current()) void close([current()]);
          };
        if (e.shiftKey && e.code === "KeyT")
          run = () => {
            dismiss();
            restore();
          };
        if (e.code === "Tab" && docs.length)
          run = () => switchTo(docs[(idx + (e.shiftKey ? -1 : 1) + docs.length) % docs.length]);
      }
      if (e.target.matches(".tab")) {
        if (e.key === "ArrowLeft" || e.key === "ArrowRight")
          run = () =>
            switchTo(docs[(idx + (e.key === "ArrowLeft" ? -1 : 1) + docs.length) % docs.length], true);
        if (e.key === "Home" || e.key === "End")
          run = () => switchTo(e.key === "Home" ? docs[0] : docs.at(-1), true);
        if (e.key === "Delete") run = () => close([e.target.doc]);
        if (e.key === "Enter" || e.key === " ") run = () => switchTo(e.target.doc, true);
      }
      if (run) {
        e.preventDefault();
        e.stopImmediatePropagation();
        run();
      }
    },
    true,
  );
  function forgetProject(id, reopening = false) {
    for (let i = recent.length - 1; i >= 0; i--)
      if (recent[i].n.workspaceId === id) recent.splice(i, 1);
    // 另一个窗口可能已断开项目。保留整个编辑组及被 MCP 替换的草稿，直到用户确认关闭。
    const group = documents().filter(t => t.n.workspaceId === id &&
      (reopening || !(dirty(t) || replaced(t) || saving(t))));
    if (group.length) {
      // 原地重读期间保留固定标签，不要把暂时关闭的状态写回工作区。
      closeOwners(group, reopening ? null : documents().find(t => !group.includes(t)), { reopening });
    } else draw();
  }
  // Восстановление сеанса может сменить активную вкладку. Принимаем файлы после него.
  let opening = Promise.resolve();
  function openDocument(project, path) {
    opening = opening.then(async () => {
      const root = projects.nodes.find(n => n.project.path === project);
      // На Mac имя в Configuration.xml и на диске может отличаться формой Unicode.
      const spelling = /Mac/.test(navigator.platform) ? p => p?.normalize("NFC") : undefined;
      const node = root?.cfg && await resolveFileNode(root.project.prefix + path, true, spelling);
      if (!node) return status(tr("Откройте папку выгрузки или рабочую область с этим проектом."), true);
      await showInTree(node, true);
    }).catch(error => status(error.message, true));
  }
  return { openDocument, draw, refreshSigns, dismiss, persist, restoreSession, resolve, discard, forgetProject, nextAfterClose };
};
