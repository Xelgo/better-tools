// The diagram of one base: a bar per project and a list of kinds, objects and their parts, loaded in pages.
// Every page belongs to one calculation. After a new one the list of the project is built again aside and replaces
// the shown one when every row that was loaded in it is ready.
window.createBaseChanges = ({ kinds: words, refresh, retry, done }) => {
  const PAGE = 200, MAX_PAGE = 500;
  const attributes = {
    compared: "Изменения синонимов, комментариев и других свойств, которые не влияют на структуру базы, здесь не перечислены.",
    replaced: "Это другой объект с тем же именем, поэтому реквизиты прежнего и нового IDE не сравнивает: показаны только файлы и формы.",
    unknown: "Полностью сравнить описания не удалось: показаны файлы и формы, список реквизитов и свойств может быть неполным.",
    skipped: "Реквизиты и свойства объектов этого вида IDE не сравнивает: показаны только файлы и формы.",
  };
  const time = new Intl.DateTimeFormat("ru-RU", { timeStyle: "medium" });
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

  const outdated = Error("Изменения пересчитаны");
  async function request(query) {
    const response = await fetch("/api/base-status/changes?" + new URLSearchParams(query));
    const data = await response.json();
    if (!response.ok) throw Error(data.error);
    if (data.outdated) throw outdated;
    return data;
  }

  // Branches collects every expandable row of one list by its key.
  function branch(key, html, query, branches) {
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
      const rows = page.rows.map((row) => child(row, key, query, branches));
      if (total === undefined && attributes[page.attributes])
        details.insertBefore(make("p", "", attributes[page.attributes]), list);
      const focused = document.activeElement === more;
      list.append(...rows);
      loaded += rows.length;
      total = page.total;
      details.dataset.loaded = loaded;
      more.textContent = "Показать ещё " + number(Math.min(PAGE, total - loaded)) + ", осталось " + number(total - loaded);
      more.hidden = loaded >= total;
      // Кнопка исчезла вместе с последней страницей: продолжить с первой новой строки.
      if (focused && more.hidden && rows.length) focus(rows[0].querySelector("summary") || rows[0]);
    }
    async function load() {
      if (busy) return;
      busy = true;
      details.setAttribute("aria-busy", "true");
      more.hidden = false;
      more.textContent = "Загружаем…";
      try {
        await append(PAGE);
      } catch (error) {
        const section = details.closest("section");
        if (error !== outdated) more.textContent = "Не удалось загрузить: " + error.message + ". Повторить";
        else if (section) {
          more.textContent = "Изменения пересчитаны, обновляем список…";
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
  function child(row, parent, query, branches) {
    const item = make("li", "");
    // Части показываем только у изменённого объекта, новый и удалённый - одна строка.
    if (row.id && row.change === "changed")
      item.append(branch(parent + "|" + row.id, line(row), { ...query, object: row.id }, branches));
    else {
      item.innerHTML = line(row);
      item.dataset.key = parent + "|" + (row.id || row.change + " " + row.title);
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
    const places = [...(active ? [active] : []), ...host.querySelectorAll("section > h3, [data-key], section > :last-child")]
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

  function show({ children: [heading, shares, , , texts], group: { item, title, details } }) {
    heading.textContent = title;
    shares.innerHTML = item.kinds ? bar(item.counts) : "";
    texts.innerHTML = details;
  }
  const opened = (tree) => new Map([...tree.querySelectorAll("details[open]")]
    .map((node) => [node.firstChild.dataset.key, +node.dataset.loaded || 0]));

  // Shows the group at once or after its rows are loaded. A section has one pending list, the last one asked for.
  async function draw(section, app, group) {
    const { item } = group, [, , notice, tree] = section.children;
    section.group = group;
    if (section.version === item.version) {
      section.pending = null;
      return show(section);
    }
    if (section.pending && section.pending.version === item.version) return;
    const pending = section.pending = { version: item.version };
    const branches = new Map();
    const query = { id: app.id, group: item.project, version: item.version };
    const rows = (item.kinds || []).map((kind) => branch(kind.kind, kindLine(kind), { ...query, kind: kind.kind }, branches));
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
      notice.textContent = tree.firstChild && rows.length ? "Изменения пересчитаны, список обновлён в " + time.format() + "." : "";
      section.version = item.version;
      section.pending = null;
      show(section);
      tree.replaceChildren(...rows);
    });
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
