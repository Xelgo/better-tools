// Project → kind → object → part. Expanded pages survive a background recalculation.
window.createBaseChanges = ({ kinds: words, refresh, retry, done }) => {
  const PAGE = 200, MAX_PAGE = 500;
  const attributes = {
    replaced: tr("Объект заменён. Доступны только файлы и формы."),
    unknown: tr("Список свойств и реквизитов может быть неполным."),
    skipped: tr("Для этого вида доступны только файлы и формы."),
  };
  const time = new Intl.DateTimeFormat(document.documentElement.lang, { timeStyle: "medium" });
  const number = (value) => value.toLocaleString(document.documentElement.lang);

  function make(tag, className, html = "") {
    const element = document.createElement(tag);
    element.className = className;
    element.innerHTML = html;
    return element;
  }
  const symbols = { added: "+", changed: "~", deleted: "−" };
  function counts(values) {
    return '<dl>' + Object.entries(words).map(([key, name]) =>
      '<div data-change="' + key + '" title="' + name + '"' + (values[key] ? "" : " hidden") +
      '><dt aria-label="' + name + '">' + symbols[key] + '</dt><dd>' + number(values[key]) + '</dd></div>'
    ).join("") + '</dl>';
  }
  function forecast(restructure, hint) {
    return '<span class="wsForecast" role="img" aria-label="' + esc(hint) + '" title="' + esc(hint) + '">' +
      (restructure ? icon("lock") : "?") + '</span>';
  }
  const name = (type, title, hint = title) => nodeIcon(type) + '<span class="wsName" title="' + esc(hint) + '">' +
    esc(title) + '</span>';
  function line(row, type) {
    const reasons = row.marks.map(mark => (mark.restructure ? tr("Ожидается реструктуризация") : tr("Оценить не удалось")) +
      ": " + mark.text);
    const rest = row.marksTotal - row.marks.length;
    if (rest) reasons.push(tr("и ещё {value}", { value: (number(rest)) + "" }));
    const hint = row.renamed ? row.title + (row.change === "added" ? tr(" · Прежнее имя ") : tr(" · Новое имя ")) +
      row.renamed : row.title;
    return '<span class="wsRow">' + name(row.type || type, row.title, hint) +
      (reasons.length ? forecast(row.marks.some(mark => mark.restructure), reasons.join("\n")) : "") +
      '<span class="wsChange" data-change="' + row.change + '" aria-label="' + words[row.change] +
      '" title="' + words[row.change] + '">' + symbols[row.change] + '</span></span>';
  }
  const kindLine = kind => '<span class="wsRow">' + name(kind.type, kind.title) +
    (kind.restructure ? forecast(true, tr("Ожидается реструктуризация · {value}", { value: (number(kind.restructure)) + "" })) : "") +
    (kind.unjudged ? forecast(false, tr("Оценить не удалось · {value}", { value: (number(kind.unjudged)) + "" })) : "") +
    '<span class="wsNote">' + number(kind.added + kind.changed + kind.deleted) + '</span></span>';

  const outdated = Error(tr("Изменения пересчитаны"));
  const preview = $("wsSourceDiff"), files = $("wsDiffFile"), message = $("wsDiffMessage");
  let diff, selection, sequence = 0;
  function clearDiff() {
    ++sequence;
    const pair = diff?.getModel();
    if (pair) {
      diff.setModel(null);
      pair.original.dispose();
      pair.modified.dispose();
    }
    $("wsDiffEditor").hidden = $("wsDiffLabels").hidden = true;
  }
  function closeDiff() {
    clearDiff();
    preview.hidden = true;
    selection?.button.removeAttribute("aria-pressed");
    selection = null;
    files.replaceChildren();
  }
  $("wsCloseDiff").onclick = () => {
    const button = selection?.button;
    closeDiff();
    button?.focus();
  };
  $("wsDialog").addEventListener("close", closeDiff);

  async function compare() {
    clearDiff();
    const seq = sequence, file = files.value;
    files.title = file;
    files.hidden = files.length < 2;
    $("wsDiffPath").hidden = !files.hidden;
    $("wsDiffPath").textContent = $("wsDiffPath").title = file;
    message.textContent = tr("Чтение файла…");
    try {
      const params = new URLSearchParams({ ...selection.query, file });
      const response = await apiFetch("base-status/diff?" + params);
      const pair = await response.json();
      if (seq !== sequence) return;
      if (!response.ok) throw Error(pair.error);
      if (pair.outdated) {
        message.textContent = tr("Список изменился. Выберите файл заново.");
        void refresh();
        return;
      }
      if (pair.unavailable) {
        message.textContent = pair.unavailable;
        return;
      }
      await window.editorReady;
      if (seq !== sequence) return;
      const lang = file.toLowerCase().endsWith(".bsl") ? "bsl" : file.toLowerCase().endsWith(".xml") ? "xml" : "plaintext";
      message.textContent = "";
      $("wsDiffEditor").hidden = $("wsDiffLabels").hidden = false;
      if (!diff) {
        diff = window.createReadOnlyDiff($("wsDiffEditor"));
        diff.updateOptions({ diffWordWrap: "on", lineNumbersMinChars: 3, renderOverviewRuler: false,
          useInlineViewWhenSpaceIsLimited: false });
      }
      diff.setModel({
        original: monaco.editor.createModel(pair.left, lang),
        modified: monaco.editor.createModel(pair.right, lang),
      });
    } catch (error) {
      if (seq === sequence) message.textContent = error.message;
    }
  }
  files.onchange = compare;

  function compareButton(row, query) {
    const button = make("button", "wsCompare", icon("file-diff"));
    button.type = "button";
    button.title = tr("Сравнить {value}", { value: (row.files.length === 1 ? row.files[0] : row.title) + "" });
    button.setAttribute("aria-label", button.title);
    button.onclick = () => {
      closeDiff();
      selection = { button, query };
      button.setAttribute("aria-pressed", "true");
      for (const path of row.files) files.add(new Option(path, path));
      files.value = row.files.find(path => path.toLowerCase().endsWith(".bsl")) || row.files[0];
      preview.hidden = false;
      void compare();
    };
    return button;
  }

  async function request(query) {
    const response = await apiFetch("base-status/changes?" + new URLSearchParams(query));
    const data = await response.json();
    if (!response.ok) throw Error(data.error);
    if (data.outdated) throw outdated;
    return data;
  }

  // Branches collects every expandable row of one list by its key.
  function branch(key, html, query, branches, type) {
    const details = make("details", "", "<summary>" + html + "</summary>");
    const list = make("ul", "wsRows"), more = make("button", "wsMore");
    let loaded = 0, total, busy = false;
    details.firstChild.dataset.key = key;
    more.dataset.key = key + "|";
    more.type = "button";
    more.hidden = true;
    details.append(list, more);

    async function append(limit) {
      const page = await request({ ...query, offset: loaded, limit });
      const rows = page.rows.map((row) => child(row, key, query, branches, type));
      if (total === undefined && attributes[page.attributes])
        details.firstChild.querySelector(".wsName").title += "\n" + attributes[page.attributes];
      const focused = document.activeElement === more;
      list.append(...rows);
      loaded += rows.length;
      total = page.total;
      details.dataset.loaded = loaded;
      more.textContent = tr("Показать ещё {value}, осталось {value2}", { value: (number(Math.min(PAGE, total - loaded))) + "", value2: (number(total - loaded)) + "" });
      more.hidden = loaded >= total;
      // Кнопка исчезла вместе с последней страницей: продолжить с первой новой строки.
      if (focused && more.hidden && rows.length) focus(rows[0].querySelector("summary") || rows[0]);
    }
    async function load() {
      if (busy) return;
      busy = true;
      details.setAttribute("aria-busy", "true");
      more.hidden = false;
      more.textContent = tr("Загружаем…");
      try {
        await append(PAGE);
      } catch (error) {
        const section = details.closest("section");
        if (error !== outdated) more.textContent = tr("Не удалось загрузить: {message}. Повторить", { message: (error.message) + "" });
        else if (section) {
          more.textContent = tr("Изменения пересчитаны, обновляем список…");
          // Даже если расчёт вернётся к этой версии, список нужно построить снова.
          section.version = null;
          void refresh();
        }
      } finally {
        busy = false;
        details.removeAttribute("aria-busy");
      }
    }
    more.onclick = load;
    details.addEventListener("toggle", () => {
      if (details.open && total === undefined) void load();
    });
    branches.set(key, {
      details,
      lacks: (count) => total === undefined || loaded < Math.min(count, total),
      fill: (count) => append(Math.min(Math.max(count - loaded, PAGE), MAX_PAGE)),
    });
    return details;
  }
  function child(row, parent, query, branches, type) {
    const item = make("li", "");
    // Части показываем только у изменённого объекта, новый и удалённый - одна строка.
    if (row.id && row.change === "changed")
      item.append(branch(parent + "|" + row.id, line(row, type), { ...query, object: row.id }, branches));
    else {
      item.innerHTML = line(row, type);
      item.dataset.key = parent + "|" + (row.id || row.change + " " + row.title);
      if (row.files?.length) {
        const button = compareButton(row, query);
        item.firstChild.insertBefore(button, item.querySelector(".wsChange"));
        item.querySelector(".wsName").onclick = () => button.click();
      }
    }
    return item;
  }

  function focus(element, scroll = true) {
    if (!element.matches("summary, button")) element.tabIndex = -1;
    element.focus({ preventScroll: true });
    if (scroll) element.scrollIntoView({ block: "nearest" });
  }
  // Replace rows so that what the user looks at stays in its place and the focus stays on the same row.
  function replace(host, change) {
    const area = $("wsFields"), { top, bottom } = area.getBoundingClientRect();
    const active = host.contains(document.activeElement) ? document.activeElement : null;
    const places = [...(active ? [active] : []), ...host.querySelectorAll("[data-key]")]
      .filter((element) => element.checkVisibility())
      .map((element) => ({ element, section: element.closest("section"), box: element.getBoundingClientRect() }))
      .filter(({ box }) => box.bottom > top && box.top < bottom);
    const parents = [];
    for (let node = active?.closest("details"); node; node = node.parentElement.closest("details"))
      parents.push(node.firstChild);
    const section = active?.closest("section");
    const find = (owner, { dataset: { key } }) => key &&
      [...owner.querySelectorAll("[data-key]")].find((row) => row.dataset.key === key && row.checkVisibility());

    change();
    for (const { element, section: owner, box } of places) {
      const same = element.isConnected ? element : find(owner, element);
      if (!same) continue;
      const shift = same.getBoundingClientRect().top - box.top;
      if (shift) area.scrollTop += shift;
      break;
    }
    if (!active || active.isConnected) return;
    const same = find(section, active);
    if (same) return focus(same, false);
    // Строки больше нет. Вместо кнопки фокус получает последняя строка её списка, вместо строки - её объект или вид.
    const above = parents.map((row) => find(section, row)).find(Boolean);
    const last = active.matches(".wsMore") && above?.dataset.key + "|" === active.dataset.key &&
      above.parentElement.querySelector(":scope > .wsRows").lastElementChild;
    focus(last ? last.querySelector("summary") || last : above || section.querySelector("summary") || $("wsCancel"),
      places[0]?.element === active);
  }

  function show(section) {
    const { item, title, hint, type } = section.group;
    const root = section.firstChild, header = root.firstChild;
    const changed = item.state === "changed";
    header.innerHTML = name(type, title, title + "\n" + hint) + (changed ? counts(item.counts) : item.pendingApply ? "" :
      item.state === "unknown" ? forecast(false, hint) : `<span class="wsClean" title="${esc(tr("Нет изменений"))}">` + icon("check") + '</span>');
    if (!changed) root.open = false;
    else if (!root.classList.contains("hasChanges")) root.open = true;
    root.classList.toggle("hasChanges", changed);
    header.tabIndex = changed ? 0 : -1;
  }
  const opened = (tree) => new Map([...tree.querySelectorAll("details[open]")]
    .map((node) => [node.firstChild.dataset.key, +node.dataset.loaded || 0]));

  // Shows the group at once or after its rows are loaded. A section has one pending list, the last one asked for.
  async function draw(section, app, group) {
    const { item } = group, [, notice, tree] = section.firstChild.children;
    section.group = group;
    if (section.version === item.version) {
      section.pending = null;
      return show(section);
    }
    if (section.pending && section.pending.version === item.version) return;
    const pending = section.pending = { version: item.version };
    const branches = new Map();
    const query = { id: app.id, group: item.project, version: item.version };
    const rows = (item.kinds || []).map((kind) => branch(kind.kind, kindLine(kind), { ...query, kind: kind.kind }, branches, kind.type));
    // Прежний список остаётся целым. Пока новый загружается, в прежнем могли раскрыть или загрузить что-то ещё.
    const next = () => [...opened(tree)].find(([key, count]) => branches.get(key)?.lacks(count));
    try {
      for (let row = next(); row; row = next()) {
        await branches.get(row[0]).fill(row[1]);
        if (section.pending !== pending || !section.isConnected) return;
      }
    } catch (error) {
      if (section.pending !== pending || !section.isConnected) return;
      section.pending = null;
      if (error === outdated) void refresh();
      else retry();
      return;
    }
    const open = opened(tree);
    for (const [key, { details }] of branches) details.open = open.has(key);
    replace(section.parentElement, () => {
      // Время отличает повторное сообщение от прежнего, иначе программа чтения с экрана его не произнесёт.
      notice.textContent = tree.firstChild && rows.length ? tr("Изменения пересчитаны, список обновлён в {value}.", { value: (time.format()) + "" }) : "";
      section.version = item.version;
      section.pending = null;
      show(section);
      tree.replaceChildren(...rows);
    });
  }

  function update(host, app, groups) {
    if (selection && !groups.some(({item}) => item.project === selection.query.group &&
        item.version === selection.query.version && selection.query.id === app.id)) closeDiff();
    const sections = new Map([...host.children].map((section) => [section.dataset.project, section]));
    for (const group of groups) {
      const id = group.item.project;
      let section = sections.get(id);
      sections.delete(id);
      if (!section) {
        section = make("section", "", '<details class="wsProject"><summary data-key="project"></summary>' +
          '<div class="wsRecalculated" role="status"></div><div class="wsChanges"></div></details>');
        section.dataset.project = id;
        const header = section.firstChild.firstChild;
        header.id = "wsChanges-" + id;
        header.onclick = event => { if (section.group.item.state !== "changed") event.preventDefault(); };
        section.setAttribute("aria-labelledby", header.id);
        host.append(section);
      }
      void draw(section, app, group).then(done);
    }
    for (const section of sections.values()) {
      const focused = section.contains(document.activeElement);
      section.remove();
      if (focused) focus($("wsCancel"));
    }
  }
  // Пока список одного из проектов прежний, общее число уже относится к новому расчёту.
  const ready = (host) => [...host.children].every((section) => section.version === section.group.item.version);
  return { update, ready };
};
