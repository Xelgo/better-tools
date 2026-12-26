// A replacement belongs to one search. Only the rows in that search can supply edits.
window.createModuleReplace = moduleGroup => {
  const toggle = $("toggleReplace"), controls = $("replaceControls"), field = $("replaceText");
  const apply = $("replaceApply"), undo = $("replaceUndo"), report = $("replaceReport");
  const rows = [], binaries = [], groups = new Map(), drafts = new Map();
  let ready = false, decorated = false, previous = [], warning = "";

  function start(includes) {
    ready = decorated = false;
    rows.length = binaries.length = 0;
    groups.clear();
    drafts.clear();
    undo.disabled = true;
    report.hidden = true;
    update();
    if (controls.hidden) return;
    const texts = {};
    for (const t of tabs) {
      if (t.mode !== "bsl" || !t.dirty || !includes(t.path) || t.revision?.startsWith("missing:")) continue;
      drafts.set(t.path, { model: t.model, version: t.model.getVersionId() });
      texts[t.path] = t.model.getValue();
    }
    return texts;
  }

  function draftNotice(includes) {
    const notice = $("searchDraft");
    const missed = tabs.filter(t => t.dirty && includes(t.path) && !drafts.has(t.path));
    notice.hidden = !report.hidden || (!missed.length && !drafts.size);
    notice.textContent = missed.some(t => t.revision?.startsWith("missing:"))
      ? tr("Новые модули не учтены. Сохраните их и повторите поиск")
      : missed.length ? tr("Несохранённые правки не учтены") : tr("Поиск учитывает черновики");
  }

  function show(value) {
    controls.hidden = !value;
    toggle.setAttribute("aria-expanded", String(value));
    $("wsHits").classList.toggle("replacing", value);
    if (value) {
      decorate();
      field.focus();
    }
  }
  toggle.onclick = () => show(controls.hidden);

  function checkbox(label) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.setAttribute("aria-label", label);
    box.checked = true;
    box.onchange = update;
    return box;
  }

  function register(row) {
    const { button } = row;
    const holder = document.createElement("div");
    holder.className = "replaceRow";
    row.box = checkbox(button.title);
    button.before(holder);
    holder.append(row.box, button);
    row.preview = document.createElement("ins");
    button.querySelector("mark").after(row.preview);
    for (let group = holder.parentElement; group !== $("wsHits"); group = group.parentElement) {
      if (!groups.has(group)) {
        const heading = group.firstElementChild;
        const box = checkbox(heading.textContent);
        const members = [];
        box.onchange = () => {
          for (const member of members) member.checked = box.checked;
          update();
        };
        heading.prepend(box);
        groups.set(group, { box, members });
      }
      groups.get(group).members.push(row.box);
    }
  }

  function blocked(group, reason) {
    if (!group || group.classList.contains("replaceBlocked")) return;
    group.classList.add("replaceBlocked");
    const note = document.createElement("span");
    note.className = "replaceReason";
    note.textContent = " — " + reason;
    group.firstElementChild.append(note);
  }

  function decorate() {
    if (!ready || decorated || controls.hidden) return;
    decorated = true;
    for (const path of binaries) blocked(moduleGroup(path), tr("Нет исходного текста"));
    const missed = new Set(tabs.filter(t => t.dirty && !drafts.has(t.path)).map(t => t.path));
    for (const row of rows) {
      const { hit, button } = row;
      if (hit.readOnly) blocked(button.parentElement, tr("Изменения запрещены правилами поддержки"));
      else if (hit.reason) blocked(button.parentElement, hit.reason);
      else if (missed.has(hit.modulePath)) blocked(button.parentElement, tr("Есть черновик. Повторите поиск с заменой"));
      else register(row);
    }
    update();
  }

  function update() {
    let count = 0;
    for (const { box, preview } of rows) {
      if (!box) continue;
      preview.hidden = !box.checked;
      preview.textContent = field.value || tr("(удалить)");
      if (box.checked) count++;
    }
    for (const { box, members } of groups.values()) {
      const selected = members.filter(m => m.checked).length;
      box.checked = selected === members.length;
      box.indeterminate = selected > 0 && !box.checked;
    }
    apply.textContent = tr("Заменить ({count})", { count: (count) + "" });
    apply.disabled = !count || !ready;
  }
  field.oninput = update;

  function selection() {
    const modules = new Map();
    for (const { hit, box } of rows) {
      if (!box?.checked) continue;
      const { modulePath: path, revision, line, column, match } = hit;
      if (!modules.has(path)) modules.set(path, { path, revision, draft: drafts.get(path), edits: [] });
      modules.get(path).edits.push({ line, column, match, text: field.value });
    }
    return [...modules.values()];
  }

  // Ranges are in UTF-16, in the original order. Empty replacements can give adjacent
  // matches the same inverse position, so apply the list from the end.
  function patch(text, edits) {
    const lines = text.split(/\r\n?|\n/), inverse = [];
    let last, shift = 0;
    for (const { line, column, match, text } of edits) {
      if (last !== line) shift = 0;
      inverse.push({ line, column: column + shift, match: text, text: match });
      shift += text.length - match.length;
      last = line;
    }
    for (const { line, column, match, text } of edits.toReversed()) {
      const value = lines[line - 1], start = column - 1;
      if (value?.slice(start, start + match.length) !== match) throw Error(tr("Текст изменился"));
      lines[line - 1] = value.slice(0, start) + text + value.slice(start + match.length);
    }
    return { text: lines.join("\n"), inverse };
  }

  function checkEditor(tab, draft) {
    if (!tab || !tabs.includes(tab)) throw Error(tr("Вкладка модуля закрыта"));
    if (!tab.ready) throw Error(tr("Модуль ещё не загружен"));
    if (tab.saving) throw Error(tr("Модуль сохраняется"));
    if (!tab.support) throw Error(tr("Изменения запрещены правилами поддержки"));
    if (draft && tab.model !== draft.model) throw Error(tr("Модуль открыт заново"));
    if (draft ? tab.model.getVersionId() !== draft.version : tab.dirty)
      throw Error(tr("Текст в редакторе изменился"));
  }

  function inEditor(tab, { draft, edits, path }, revision, reverting) {
    checkEditor(tab, draft);
    const { model } = tab;
    if (tab.revision !== revision) throw Error(tr("Версия файла в редакторе изменилась"));
    if (reverting && draft) {
      if (!model.canUndo()) throw Error(tr("Отмена в редакторе недоступна"));
      return model.undo();
    }
    const changes = edits.map(({ line, column, match, text }) => {
      const range = new monaco.Range(line, column, line, column + match.length);
      if (model.getValueInRange(range) !== match) throw Error(tr("Текст в редакторе изменился"));
      return { range, text };
    });
    model.pushStackElement();
    model.pushEditOperations(null, changes, () => null);
    model.pushStackElement();
    return { path, draft: { model, version: model.getVersionId() } };
  }

  // A restored tab can still hold only a locator, including a form's last module view.
  async function openTab(path) {
    let tab = tabs.find(t => (t.mode === "bsl" && t.path === path) || t.n.deferred?.module === path);
    if (!tab) return;
    if (tab.n.deferred) tab = await tabBar.resolve(tab.n.deferred);
    if (tab?.mode !== "bsl" || tab.path !== path) throw Error(tr("Не удалось открыть вкладку модуля"));
    await ensureLoaded(tab);
    return tab;
  }

  async function change(item, reverting) {
    const { path, draft, edits } = item;
    const project = projects.forPath(path);
    if (!project?.cfg || projects.replacing(project.workspaceId)) throw Error(tr("Проект недоступен"));
    const tab = await openTab(path);
    if (tab?.saving) await tab.saving;
    // Saving an unchanged draft advances the disk revision without changing the model.
    if (draft) checkEditor(tab, draft);
    const revision = draft ? tab.revision : item.revision;
    const doc = await projects.post({ path, revision }, "preview");
    if (tab) return inEditor(tab, item, revision, reverting);
    const result = patch(doc.text, edits);
    const saved = await projects.post({ path, revision, text: result.text }, "save");
    debugTools.replaced(path, saved.text);
    if (saved.build) projects.progress(saved.build);
    return { path, revision: saved.revision, edits: result.inverse };
  }

  async function run(items, reverting) {
    const progress = document.createElement("dialog");
    progress.id = "replaceProgress";
    progress.className = "question";
    progress.setAttribute("closedby", "none");
    progress.innerHTML = `<p></p><div class="wsFoot"><button type="button">${esc(tr("Остановить"))}</button></div>`;
    const message = progress.querySelector("p"), stop = progress.querySelector("button");
    stop.onclick = () => {
      stop.disabled = true;
      stop.textContent = tr("Завершаем текущий модуль…");
    };
    progress.onkeydown = event => {
      event.stopPropagation();
      if (event.key === "Escape" || (event.key === "Enter" && event.repeat)) event.preventDefault();
    };
    progress.oncancel = event => event.preventDefault();
    document.body.append(progress);
    progress.showModal();
    const done = [], failed = [], saved = new Set();
    previous = [];
    try {
      for (const item of items) {
        const name = projects.displayPath(item.path);
        if (stop.disabled) {
          if (reverting) previous.push(item);
          failed.push(tr("Пропущен · {name} — Остановлено пользователем", { name: (name) + "" }));
          continue;
        }
        message.textContent = tr("{value} · {value2} из {length}\n{name}",
          { value: (reverting ? tr("Отмена замены") : tr("Замена")) + "", value2: (done.length + failed.length + 1) + "", length: (items.length) + "", name: (name) + "" });
        try {
          const result = await change(item, reverting);
          if (!reverting) previous.push(result);
          const editor = tabs.some(t => t.mode === "bsl" && t.path === item.path);
          if (!editor) saved.add(item.path);
          done.push((editor ? tr("В редакторе · ") : tr("На диске · ")) + name);
        } catch (error) {
          if (reverting) previous.push(item);
          failed.push(tr("Пропущен · {name} — {message}", { name: (name) + "", message: (error.message) + "" }));
        }
        moduleSearch.changed(item.path);
      }
    } finally {
      progress.remove();
    }
    void window.bslDiagnostics?.filesChanged(saved);
    undo.hidden = !previous.length;
    $("searchDraft").hidden = true;
    report.hidden = false;
    report.open = !!failed.length;
    report.firstElementChild.textContent = tr("{value} · Изменено модулей — {length} · Пропущено — {length2}",
      { value: (reverting ? tr("Отмена замены") : tr("Замена")) + "", length: (done.length) + "", length2: (failed.length) + "" });
    report.lastElementChild.textContent = [...failed, ...done].join("\n");
  }

  apply.onclick = async () => {
    const items = selection();
    const projectsCount = new Set(items.map(m => projects.forPath(m.path)?.workspaceId)).size;
    const count = items.reduce((n, m) => n + m.edits.length, 0);
    const question = tr(
      "{value}\nСовпадений — {count}, модулей — {length}, проектов — {projectsCount}.\n{warning}Открытые модули изменятся в редакторе, закрытые сохранятся на диске.", { value: (field.value ? tr("Заменить отмеченный текст на \"{value}\"?", { value: (field.value) + "" }) : tr("Удалить отмеченный текст?")) + "", count: (count) + "", length: (items.length) + "", projectsCount: (projectsCount) + "", warning: (warning) + "" }
    );
    if (!await ask(question, { title: tr("Замена в модулях"), yes: tr("Заменить"), danger: true })) return;
    ready = false;
    apply.disabled = true;
    for (const box of $("wsHits").querySelectorAll("input")) box.disabled = true;
    await run(items, false);
  };
  undo.onclick = () => run(previous, true);

  return {
    start, show, drafts: draftNotice,
    add(button, hit) { rows.push({ button, hit }); },
    unavailable(paths) { binaries.push(...paths); },
    finish(note) {
      warning = note;
      undo.disabled = false;
      ready = true;
      decorate();
    },
  };
};
