// The diagram of one base: a bar per project and a list of kinds, objects and their parts, loaded in pages.
// Every page belongs to one calculation. After a new one the whole list of the project is built again.
window.createBaseChanges = ({ kinds: words, refresh }) => {
  const PAGE = 200, MAX_PAGE = 500;
  const attributes = {
    unknown: "Полностью сравнить описания не удалось: показаны файлы и формы, список реквизитов может быть неполным.",
    skipped: "Реквизиты объектов этого вида IDE не сравнивает: показаны только файлы и формы.",
  };
  const number = (value) => value.toLocaleString("ru");
  const present = (counts) => Object.keys(words).filter((key) => counts[key]);

  function make(tag, className, html = "") {
    const element = document.createElement(tag);
    element.className = className;
    element.innerHTML = html;
    return element;
  }
  // Полоса только повторяет числа под ней, поэтому программам чтения с экрана она не нужна.
  const bar = (counts) => '<div class="wsShares" aria-hidden="true">' + present(counts).map((key) =>
    '<div data-change="' + key + '" style="flex-grow: ' + counts[key] + '"></div>').join("") + "</div>" +
    "<dl>" + Object.entries(words).map(([key, name]) => '<div><i data-change="' + key + '" aria-hidden="true"></i><dt>' +
      name + "</dt><dd>" + number(counts[key]) + "</dd></div>").join("") + "</dl>";

  const forecast = (restructure, text) => '<span class="wsForecast">' + (restructure ? icon("lock") : "<b>?</b>") +
    "<span>" + esc((restructure ? "Ожидается реструктуризация" : "Оценить не удалось") + text) + "</span></span>";
  function line(row) {
    const rest = row.marksTotal - row.marks.length;
    return '<span class="wsRow"><span class="wsName">' + esc(row.title) + '</span> <span class="wsChange" data-change="' +
      row.change + '">' + words[row.change].toLowerCase() + "</span>" +
      (row.renamed ? ' <span class="wsNote">' + (row.change === "added" ? "Прежнее имя: " : "Новое имя: ") +
        esc(row.renamed) + "</span>" : "") +
      row.marks.map((mark) => " " + forecast(mark.restructure, ": " + mark.text)).join("") +
      (rest ? ' <span class="wsNote">и ещё ' + number(rest) + "</span>" : "") + "</span>";
  }
  const kindLine = (kind) => '<span class="wsRow"><span class="wsName">' + esc(kind.title) + '</span> <span class="wsNote">' +
    present(kind).map((key) => words[key].toLowerCase() + " " + number(kind[key])).join(", ") + "</span>" +
    (kind.restructure ? " " + forecast(true, ": " + number(kind.restructure)) : "") +
    (kind.unjudged ? " " + forecast(false, ": " + number(kind.unjudged)) : "") + "</span>";

  async function request(query) {
    const response = await fetch("/api/base-status/changes?" + new URLSearchParams(query));
    const data = await response.json();
    if (!response.ok) throw Error(data.error);
    return data;
  }

  // Opened holds the keys of expanded rows with the number of rows loaded in each. It is used only for a rebuilt list.
  function branch(key, html, query, opened) {
    const details = make("details", "", "<summary>" + html + "</summary>");
    const list = make("ul", "wsRows"), more = make("button", "wsMore");
    const summary = details.firstChild;
    let loaded = 0, busy = false;
    summary.dataset.key = key;
    more.type = "button";
    more.hidden = true;
    details.append(list, more);

    async function load(limit = PAGE) {
      if (busy) return true;
      busy = true;
      details.setAttribute("aria-busy", "true");
      more.hidden = false;
      more.textContent = "Загружаем…";
      try {
        const page = await request({ ...query, offset: loaded, limit });
        if (page.outdated) {
          more.textContent = "Изменения пересчитаны, обновляем список…";
          refresh();
          return false;
        }
        const rows = page.rows.map((row) => child(row, query, opened));
        const results = await Promise.all(rows.map((row) => row.ready));
        if (attributes[page.attributes] && !loaded) details.insertBefore(make("p", "", attributes[page.attributes]), list);
        const focused = document.activeElement === more;
        list.append(...rows.map((row) => row.element));
        loaded += rows.length;
        details.dataset.loaded = loaded;
        more.textContent = "Показать ещё " + number(Math.min(PAGE, page.total - loaded)) + ", осталось " + number(page.total - loaded);
        more.hidden = loaded >= page.total;
        // Кнопка исчезла вместе с последней страницей: продолжить с первой новой строки.
        if (focused && more.hidden && rows.length) focus(rows[0].element.querySelector("summary") || rows[0].element);
        return results.every(Boolean);
      } catch (error) {
        more.textContent = "Не удалось загрузить: " + error.message + ". Повторить";
        return true;
      } finally {
        busy = false;
        details.removeAttribute("aria-busy");
      }
    }
    more.onclick = () => load();
    details.addEventListener("toggle", () => {
      if (details.open && !loaded) load();
    });
    let ready = true;
    if (opened?.has(key)) {
      ready = load(Math.min(Math.max(opened.get(key), PAGE), MAX_PAGE));
      details.open = true;
    }
    return { element: details, ready };
  }
  function child(row, query, opened) {
    const item = make("li", "");
    // Части показываем только у изменённого объекта, новый и удалённый - одна строка.
    if (!row.id || row.change !== "changed") {
      item.innerHTML = line(row);
      return { element: item, ready: true };
    }
    const { element, ready } = branch(query.kind + "|" + row.id, line(row), { ...query, object: row.id }, opened);
    item.append(element);
    return { element: item, ready };
  }

  function focus(element) {
    if (!element.matches("summary, button")) element.tabIndex = -1;
    element.focus({ preventScroll: true });
    element.scrollIntoView({ block: "nearest" });
  }
  function restore(section, key) {
    // Строка могла исчезнуть: тогда фокус получает её вид, затем первая строка списка, затем кнопка окна.
    const rows = [...section.querySelectorAll("summary")];
    focus(rows.find((row) => row.dataset.key === key) || rows.find((row) => row.dataset.key === key.split("|")[0]) ||
      rows[0] || $("wsCancel"));
  }

  async function draw(section, app, { item, title, details }) {
    const [heading, shares, notice, tree, texts] = section.children;
    const show = () => {
      heading.textContent = title;
      shares.innerHTML = item.kinds ? bar(item.counts) : "";
      texts.innerHTML = details;
    };
    section.wanted = item;
    if (section.version === item.version) return show();
    const opened = new Map([...tree.querySelectorAll("details[open]")]
      .map((node) => [node.firstChild.dataset.key, +node.dataset.loaded || 0]));
    const query = { id: app.id, group: item.project, version: item.version };
    const rows = (item.kinds || []).map((kind) => branch(kind.kind, kindLine(kind), { ...query, kind: kind.kind }, opened));
    // Прежний список остаётся целым, пока новый не загружен.
    if (opened.size && !(await Promise.all(rows.map((row) => row.ready))).every(Boolean)) return;
    if (section.wanted !== item || !section.isConnected) return;
    opened.clear();
    const active = tree.contains(document.activeElement) && document.activeElement;
    const key = active && (active.dataset.key || active.closest("details")?.firstChild.dataset.key || "");
    notice.textContent = section.version && item.version ? "Изменения пересчитаны, список обновлён." : "";
    section.version = item.version;
    show();
    tree.replaceChildren(...rows.map((row) => row.element));
    if (active) restore(section, key);
  }

  function update(host, app, groups) {
    const sections = new Map([...host.children].map((section) => [section.dataset.project, section]));
    for (const group of groups) {
      const id = group.item.project;
      let section = sections.get(id);
      sections.delete(id);
      if (!section) {
        section = make("section", "", '<h3></h3><div></div><p class="wsRecalculated" role="status"></p>' +
          '<div class="wsChanges"></div><div></div>');
        section.dataset.project = id;
        section.firstChild.id = "wsChanges-" + id;
        section.setAttribute("aria-labelledby", section.firstChild.id);
        host.append(section);
      }
      draw(section, app, group);
    }
    for (const section of sections.values()) {
      const focused = section.contains(document.activeElement);
      section.remove();
      if (focused) focus($("wsCancel"));
    }
  }
  return { update };
};
