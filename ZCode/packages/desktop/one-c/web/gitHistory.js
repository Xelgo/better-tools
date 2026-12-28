// The history of the repository: branches, the graph of commits and the objects that a commit has changed.
window.gitHistory = (() => {
  const PAGE = 200, MAX = 2000, REFS = 300, LANE = 12, LANES = 16, ITEM = 24, WORK = "work";
  const marks = { A: tr("добавлен"), M: tr("изменён"), D: tr("удалён"), R: tr("переименован") };
  function date(seconds) {
    const d = new Date(seconds * 1000);
    const two = n => String(n).padStart(2, "0");
    return two(d.getDate()) + "." + two(d.getMonth() + 1) + "." + d.getFullYear() + " " +
      two(d.getHours()) + ":" + two(d.getMinutes());
  }
  const short = (hash) => hash === WORK ? tr("рабочая копия") : hash.slice(0, 8);
  const empty = () => ({ ref: "", title: "", paths: [], text: "", author: "", since: "", until: "", path: "" });
  const fields = { text: "gitSearch", author: "gitAuthor", since: "gitSince", until: "gitUntil", path: "gitHistoryPath" };
  const running = {};
  let project, info, filter = empty(), wanted;
  let commits = [], graph = [], lanes, width = 1, more = false, next = 0, loading = false, tips = [];
  let labels = new Map(), hash = "", second = "", details, byFiles = false, narrow = false, diff, comparison, restoring;
  let closed = new Set(), opened = new Set(), rows = [], typing;

  /** A new request of the same kind replaces the previous one, and the server stops its Git. */
  async function ask(kind, op, data = {}) {
    running[kind]?.abort();
    const control = running[kind] = new AbortController();
    try {
      const result = await projects.post({ project, op, ...data }, "git-history", control.signal);
      control.signal.throwIfAborted();
      return result;
    } finally {
      if (running[kind] === control) delete running[kind];
    }
  }
  const failed = (error) => error.name !== "AbortError" && error;

  /** Only the visible rows are in the document. `host` may be a part of a longer scrolled pane. */
  function virtual(scroller, host, height, count, html) {
    host.innerHTML = "<div><div></div></div>";
    const [area] = host.children, [slice] = area.children;
    let frame;
    function draw() {
      const size = height(), total = count();
      area.style.height = total * size + "px";
      const top = scroller.getBoundingClientRect().top + scroller.clientTop - area.getBoundingClientRect().top;
      const first = Math.max(0, Math.min(total, Math.floor(top / size) - 8));
      const last = Math.min(total, Math.ceil((top + scroller.clientHeight) / size) + 8);
      slice.style.transform = "translateY(" + first * size + "px)";
      let text = "";
      for (let i = first; i < last; i++) text += html(i);
      const focused = slice.contains(document.activeElement) && Object.entries(document.activeElement.dataset)[0];
      slice.innerHTML = text;
      // The buttons are new. The focus stays at the same action of the same row.
      if (focused) slice.querySelector("[data-" + focused[0] + '="' + focused[1] + '"]')?.focus({ preventScroll: true });
    }
    scroller.addEventListener("scroll", () => {
      frame ??= requestAnimationFrame(() => {
        frame = null;
        draw();
      });
    });
    return {
      draw,
      reveal(i) {
        const size = height();
        const top = area.getBoundingClientRect().top - scroller.getBoundingClientRect().top - scroller.clientTop + i * size;
        if (top < 0) scroller.scrollTop += top;
        else if (top + size > scroller.clientHeight) scroller.scrollTop += top + size - scroller.clientHeight;
        draw();
      },
    };
  }

  const refName = (name) => name.replace(/^refs\/(heads|remotes|tags)\//, "");
  const refKind = (name) => name.split("/")[1];
  const badge = (kind, text, title) =>
    '<span class="gitLabel ' + kind + '" title="' + esc(title + " " + text) + '">' + esc(text) + "</span>";
  function badges(value, limit) {
    const list = labels.get(value) || [];
    return list.slice(0, limit).join("") + (list.length > limit ? badge("more", "+" + (list.length - limit), tr("Ещё меток:")) : "");
  }

  function drawing(row, height) {
    // The other lanes are not drawn. The place after the last lane has an arrow at the commits that belong there.
    const most = narrow ? 6 : LANES;
    const x = (column) => column * LANE + LANE / 2 + 1;
    const seen = ([edge, column]) => edge < most || column < most;
    const middle = height / 2;
    const line = ([edge, column, color], end) => {
      const a = x(edge), b = x(column);
      const path = a === b ? "M" + a + " " + end + "V" + middle
        : "M" + a + " " + end + "C" + a + " " + (end + middle) / 2 + " " + b + " " + (end + middle) / 2 + " " + b + " " + middle;
      return '<path stroke="var(--lane-' + color + ')" d="' + path + '"/>';
    };
    const size = Math.min(width, most + 1) * LANE + 2;
    return '<svg class="gitGraph" style="width:' + size + "px;height:" + height + 'px" aria-hidden="true">' +
      row.top.filter(seen).map((item) => line(item, 0)).join("") +
      row.bottom.filter(seen).map((item) => line(item, height)).join("") +
      (row.column >= most ? '<path class="gitBeyond" stroke="var(--lane-' + row.color + ')" d="M' + (x(most) - 2) + " " + (middle - 4) +
        'l4 4l-4 4"/></svg>' : '<circle cx="' + x(row.column) + '" cy="' + middle + '" r="4" stroke="var(--lane-' + row.color + ')" fill="' +
      (row.head ? "var(--bg)" : "var(--lane-" + row.color + ")") + '"/></svg>');
  }

  const rowHeight = () => narrow ? 40 : 24;
  const list = virtual($("gitCommits"), $("gitCommits"), rowHeight, () => commits.length, (i) => {
    const c = commits[i];
    return '<div role="option" class="gitCommitRow" id="gitCommit' + i + '" data-hash="' + c.hash + '" aria-selected="' +
      (c.hash === hash || c.hash === second) + '" style="height:' + rowHeight() + 'px" title="' +
      esc([c.subject, c.author + " · " + date(c.time), c.hash].join("\n")) + '">' + drawing(graph[i], rowHeight()) +
      '<div class="gitCommitText"><span class="gitSubject">' + badges(c.hash, narrow ? 2 : 4) +
      "<span>" + esc(c.subject || tr("Без сообщения")) + '</span></span><small class="gitAuthorName">' + esc(c.author) +
      '</small><small class="gitDate">' + date(c.time) + "</small><code>" + short(c.hash) + "</code></div></div>";
  });

  function note(text, error = false) {
    $("gitHistoryStatus").textContent = text;
    $("gitHistoryStatus").classList.toggle("warning", error);
  }

  const flat = () => !!(filter.text || filter.author || filter.since || filter.until);

  function append(page) {
    more = page.more;
    next = page.next;
    commits = commits.concat(page.commits);
    if (flat()) {
      // Commits between the found ones are absent, lines would connect wrong commits.
      graph = commits.map(() => ({ column: 0, color: 0, top: [], bottom: [] }));
      width = 1;
    } else {
      const { rows: added, state } = gitGraph.layout(page.commits, lanes, LANES);
      lanes = state;
      for (const row of added)
        for (const [edge] of [...row.top, ...row.bottom, [row.column]]) width = Math.max(width, edge + 1);
      graph = graph.concat(added);
    }
    graph.forEach((row, i) => { row.head = commits[i].hash === info.head; });
    $("gitAuthors").innerHTML = [...new Set(commits.map((c) => c.author))].slice(0, 200)
      .map((name) => "<option>" + esc(name) + "</option>").join("");
    list.draw();
    const count = commits.length.toLocaleString(document.documentElement.lang);
    if (commits.length) note(more ? tr("Загружено {count}, при прокрутке загрузятся следующие", { count }) :
      info.shallow ? tr("Всего {count}. Копия неполная: более старых коммитов на этом компьютере нет", { count }) : tr("Всего {count}", { count }));
    else note(filtered() ? tr("По этому отбору ничего не найдено") : tr("Коммитов ещё нет"));
  }

  const query = () => ({
    tips, text: filter.text, author: filter.author, since: filter.since, until: filter.until,
    paths: [...filter.paths, ...(filter.path ? [filter.path.replaceAll("\\", "/").replace(/^\/|\/$/g, "")] : [])],
  });

  /** `keep` reads the same commits again after an outside change, without moving the list. */
  async function load(keep = false) {
    const pane = $("gitCommits"), top = pane.scrollTop;
    const limit = keep ? Math.min(MAX, Math.max(PAGE, commits.length)) : PAGE;
    if (!keep) note(tr("Чтение истории…"));
    running.pages?.abort();
    loading = true;
    try {
      info = await ask("list", "refs");
      if (filter.ref && filter.ref !== "HEAD" && !info.refs.some((ref) => ref.name === filter.ref)) filter.ref = "";
      drawRefs();
      drawFilter();
      const hashes = filter.ref === "HEAD" ? [info.head]
        : filter.ref ? [info.refs.find((ref) => ref.name === filter.ref).hash]
          : [info.head, ...info.refs.map((ref) => ref.hash)];
      tips = [...new Set(hashes.filter(Boolean))];
      const pages = [await ask("list", "log", { ...query(), limit })];
      // The list can keep its place only when it is long enough again.
      const seen = keep ? (top + pane.clientHeight) / rowHeight() : 0;
      while (pages.at(-1).more && pages.at(-1).next < seen)
        pages.push(await ask("list", "log", { ...query(), limit: MAX, skip: pages.at(-1).next }));
      clear();
      for (const page of pages) append(page);
      pane.scrollTop = keep ? top : 0;
      loading = false;
      void loadNext();
    } catch (error) {
      if (!failed(error)) return;
      loading = false;
      if (!keep) {
        clear();
        list.draw();
      }
      note(error.message, true);
    }
  }

  function clear() {
    commits = [];
    graph = [];
    lanes = undefined;
    width = 1;
    more = false;
  }

  async function loadNext() {
    const pane = $("gitCommits");
    if (!more || loading || running.pages || !pane.clientHeight ||
        pane.scrollTop + pane.clientHeight < commits.length * rowHeight() - 1500) return;
    try {
      append(await ask("pages", "log", { ...query(), skip: next }));
      void loadNext();
    } catch (error) {
      if (!failed(error)) return;
      more = false;
      note(error.message, true);
    }
  }

  function drawRefs() {
    const current = "refs/heads/" + info.branch;
    labels = new Map();
    const label = (value, html) => labels.set(value, [...(labels.get(value) || []), html]);
    if (info.head) label(info.head, badge("head", "HEAD", tr("Рабочая копия")));
    const order = (ref) => ref.name === current ? 0 : { heads: 1, remotes: 2, tags: 3 }[refKind(ref.name)];
    const names = { heads: tr("Ветка"), remotes: tr("Удалённая ветка"), tags: tr("Метка") };
    for (const ref of [...info.refs].sort((a, b) => order(a) - order(b)))
      label(ref.hash, badge(refKind(ref.name) + (ref.name === current ? " current" : ""), refName(ref.name), names[refKind(ref.name)]));
    const term = $("gitRefSearch").value.trim().toLowerCase();
    const button = (name, text, extra = "") => '<button data-ref="' + esc(name) + '" aria-pressed="' + (filter.ref === name) +
      '" title="' + esc(text) + '"><span>' + esc(text) + "</span>" + extra + "</button>";
    let html = button("", tr("Все ветки"));
    if (info.head && !info.branch) html += button("HEAD", tr("HEAD вне ветки · {value}", { value: (short(info.head)) + "" }));
    for (const [kind, title] of [["heads", tr("Локальные")], ["remotes", tr("Удалённые")], ["tags", tr("Метки")]]) {
      const all = info.refs.filter((ref) => refKind(ref.name) === kind);
      const found = all.filter((ref) => refName(ref.name).toLowerCase().includes(term));
      if (!found.length) continue;
      const pane = $("gitRefList").querySelector('[data-kind="' + kind + '"]');
      const open = term || (pane ? pane.open : kind !== "tags" || all.length <= 10);
      html += '<details data-kind="' + kind + '"' + (open ? " open" : "") + "><summary>" + title + " <small>" + found.length +
        "</small></summary>" + found.slice(0, REFS).map((ref) => button(ref.name, refName(ref.name), ref.name !== current ?
          (ref.track ? `<small class="gitTrack" title="${esc(tr("К отправке и получению"))}">` + esc(ref.track) + "</small>" : "") :
          '<small class="gitCurrent" title="' + esc(!info.upstream ? tr("Текущая ветка") : tr("Текущая ветка. К отправке: {ahead}, к получению: {behind} ({value})",
            { ahead: (info.ahead) + "", behind: (info.behind) + "", value: (refName(info.upstream)) + "" })) + '">' +
          (info.upstream ? "↑" + info.ahead + " ↓" + info.behind : tr("текущая")) + "</small>")).join("") +
        (found.length > REFS ? `<p>${esc(tr("Ещё {count}. Уточните поиск.", { count: found.length - REFS }))}</p>` : "") + "</details>";
    }
    $("gitRefList").innerHTML = html;
  }

  const filtered = () => !!(flat() || filter.ref || filter.title || filter.path);

  /** Only a new filter changes the fields: the user may be typing in one of them. */
  function replaceFilter(values) {
    filter = { ...empty(), ...values };
    for (const [key, id] of Object.entries(fields)) {
      $(id).value = filter[key];
      if ($(id).type === "date") showDate($(id));
    }
    clearTimeout(typing);
    drawFilter();
  }

  function drawFilter() {
    const chip = (key, text) => '<button data-clear="' + key + `" title="${esc(tr("Убрать отбор"))}"><span>` + esc(text) + "</span>" + icon("x") + "</button>";
    $("gitChips").innerHTML = (filter.title ? chip("title", filter.title) : "") +
      (filter.ref ? chip("ref", tr("Ветка: {value}", { value: (refName(filter.ref)) + "" })) : "");
    $("gitResetFilter").hidden = !filtered();
  }

  function change(values) {
    Object.assign(filter, values);
    drawFilter();
    if (info) drawRefs();
    if (project) void load();
  }

  function choose(value) {
    hash = value;
    second = "";
    const index = commits.findIndex((c) => c.hash === value);
    if (index < 0) list.draw();
    else {
      list.reveal(index);
      $("gitCommits").setAttribute("aria-activedescendant", "gitCommit" + index);
    }
    void readCommit();
  }

  /** Ctrl adds the second commit to the chosen one. */
  function chooseSecond(value) {
    if (!hash || value === hash || value === second) return choose(value === hash && second || hash || value);
    second = value;
    list.draw();
    forget();
    const line = (item) => '<dd><code>' + short(item) + "</code> " + esc(commits.find((c) => c.hash === item)?.subject || "") + "</dd>";
    $("gitCommitInfo").innerHTML = `<h3>${esc(tr("Выбраны два коммита"))}</h3><dl><dt>1</dt>` + line(hash) + "<dt>2</dt>" + line(second) +
      `</dl><div class="gitRow"><button data-compare>${esc(tr("Сравнить коммиты"))}</button></div>`;
  }

  async function readCommit(parent = "") {
    const value = hash;
    running.details?.abort();
    // The composition of the previous commit must not open under the name of this one.
    $("gitDetails").inert = true;
    // Holding an arrow key passes many commits. Only the one where it stops is read.
    await new Promise((resolve) => setTimeout(resolve, 60));
    if (hash === value && !second) await read("commit", { hash: value, parent });
  }

  async function read(op, data) {
    $("gitDetails").inert = true;
    try {
      details = await ask("details", op, data);
      closed = new Set();
      opened = new Set();
      drawCommit();
      $("gitDetails").scrollTop = 0;
      composition.draw();
      $("gitDetails").inert = false;
    } catch (error) {
      if (!failed(error)) return;
      forget();
      $("gitCommitInfo").textContent = error.message;
    }
  }

  function forget() {
    running.details?.abort();
    details = null;
    rows = [];
    const hint = document.createElement("p");
    hint.className = "gitDetailsHint";
    hint.textContent = tr("Выберите коммит, чтобы увидеть изменённые объекты");
    $("gitCommitInfo").replaceChildren(hint);
    composition.draw();
    $("gitDetails").inert = false;
  }

  /** Which versions are compared. The left one is older until the user swaps them. */
  function comparedSides() {
    const side = (title, info) => "<dt>" + title + "</dt><dd>" + (info
      ? '<button class="gitParent" data-commit="' + info.hash + `" title="${esc(tr("Показать коммит"))}"><code>` + short(info.hash) + "</code> " +
        esc(info.subject) + "</button>" + esc(info.author) + " · " + date(info.time) : tr("Рабочая копия")) + "</dd>";
    return "<h3>" + (details.compare.every(Boolean) ? tr("Сравнение коммитов") : tr("Сравнение с рабочей копией")) + "</h3><dl>" +
      side(tr("Слева"), details.compare[0]) + side(tr("Справа"), details.compare[1]) + "</dl>";
  }

  function commitProperties() {
    const d = details, [subject, ...rest] = d.message.split("\n");
    const person = (name, email, time) => esc(name) + " &lt;" + esc(email) + "&gt; · " + date(time);
    const text = rest.join("\n").trim();
    const parent = (p) => '<button class="gitParent" data-commit="' + p.hash + `" title="${esc(tr("Перейти к родителю"))}"><code>` + short(p.hash) +
      "</code> " + esc(p.subject) + "</button>";
    return "<h3>" + esc(subject || tr("Без сообщения")) + "</h3>" + (text ? "<pre>" + esc(text) + "</pre>" : "") +
      `<dl><dt>${esc(tr("Хеш"))}</dt><dd><code class="gitHash">` + d.hash + `</code></dd><dt>${esc(tr("Автор"))}</dt><dd>` + person(d.author, d.email, d.time) + "</dd>" +
      (d.committer !== d.author || d.committed !== d.time
        ? `<dt>${esc(tr("Записал"))}</dt><dd>` + person(d.committer, d.committerEmail, d.committed) + "</dd>" : "") +
      (d.parents.length ? "<dt>" + (d.parents.length > 1 ? tr("Родители") : tr("Родитель")) + "</dt><dd>" + d.parents.map(parent).join("") + "</dd>" : "") +
      "</dl>" +
      (d.parents.length > 1 ? `<label class="gitAgainst">${esc(tr("Сравнить с родителем"))} <select id="gitAgainst">` + d.parents.map((p) =>
        '<option value="' + p.hash + '"' + (p.hash === d.parent ? " selected" : "") + ">" + esc(short(p.hash) + " " + p.subject) + "</option>").join("") +
        "</select></label>" : "");
  }

  function drawCommit() {
    const d = details;
    const action = (data, title, glyph) => "<button " + data + ' title="' + esc(title) + '" aria-label="' + esc(title) + '">' + icon(glyph) + "</button>";
    $("gitCommitInfo").innerHTML = (d.compare ? comparedSides() : commitProperties()) +
      '<div class="gitRow gitViews">' + (d.cut ? "" : '<button data-files="" aria-pressed="' + !byFiles +
        `">${esc(tr("Объекты"))}</button><button data-files="1" aria-pressed="` + byFiles + `">${esc(tr("Файлы"))}</button><small>` +
        esc(d.total > d.files.length ? tr("Показаны первые {count} файлов из {total}", { count: d.files.length.toLocaleString(document.documentElement.lang), total: d.total.toLocaleString(document.documentElement.lang) }) :
          tr("Файлов: {count}", { count: d.total.toLocaleString(document.documentElement.lang) })) + "</small>") + '<span class="fill"></span>' + (d.compare
        ? action("data-swap", tr("Поменять стороны местами"), "arrow-left-right")
        : action("data-copy=hash", tr("Копировать хеш"), "hash") + action("data-copy=message", tr("Копировать сообщение"), "copy") +
          (d.cut ? "" : action("data-patch", tr("Весь патч"), "file-diff"))) + "</div>" +
      (d.compare ? "" : `<div class="gitRow gitViews"><button data-work>${esc(tr("Сравнить с рабочей копией"))}</button>` +
        (filteredFile() ? `<button data-restore="filter">${esc(tr("Восстановить"))} ` + esc(filter.title) + "…</button>" : "") + "</div>") +
      (d.cut ? `<p>${esc(tr("Копия репозитория неполная: предыдущего коммита на этом компьютере нет, поэтому изменения неизвестны."))}</p>`
        : d.total ? "" : d.compare ? `<p>${esc(tr("Различий нет"))}</p>` : `<p>${esc(tr("Изменений файлов нет"))}</p>`);
    layout();
  }

  /** The rows of the composition: kinds, their objects and the files of the opened ones. */
  function layout() {
    rows = [];
    if (!details) return;
    const file = (index, label, depth) => rows.push({ index, label, depth, status: details.files[index].status });
    if (byFiles) return details.files.forEach((item, index) => file(index, item.path, 0));
    const groups = Map.groupBy(details.objects, (item) => item.group);
    const add = (label, count, draw, kind) => {
      rows.push({ group: label, label, count, kind, depth: 0, open: !closed.has(label) });
      if (!closed.has(label)) draw();
    };
    for (const [label, items] of groups)
      add(label, items.length, () => {
        for (const item of items) {
          const open = opened.has(item.path);
          rows.push({ item, label: item.name, depth: 1, status: item.status, open });
          if (open) for (const { index, label } of item.files) file(index, label, 2);
        }
      }, items[0].kind);
    for (const [label, indexes] of [[tr("Прочие файлы проекта"), details.other], [tr("Вне проекта 1С"), details.outside]])
      if (indexes.length) add(label, indexes.length, () => indexes.forEach((index) => file(index, details.files[index].path, 1)));
  }

  const composition = virtual($("gitDetails"), $("gitComposition"), () => ITEM, () => rows.length, (i) => {
    const row = rows[i], { item } = row;
    const was = item ? item.was : details.files[row.index]?.old;
    const twisty = row.group || item?.files.length > 1 ? icon(row.open ? "chevron-down" : "chevron-right") : "";
    const target = restorable(row);
    const button = (name, title, glyph) => "<button data-" + name + '="' + i + '" title="' + esc(title) + '" aria-label="' + esc(title) + '">' + icon(glyph) + "</button>";
    return '<div class="gitItem" style="--depth:' + row.depth + '"><button data-row="' + i + '"' +
      (twisty ? ' aria-expanded="' + row.open + '"' : "") + ' title="' + esc([item ? item.title + " " + row.label : row.label,
        row.status && marks[row.status], was && tr("было: {was}", { was: (was) + "" }), item?.parts.join(", ")].filter(Boolean).join("\n")) + '">' +
      '<span class="gitTwisty">' + twisty + "</span>" +
      (row.status ? '<b class="gitMark ' + row.status + '" aria-label="' + marks[row.status] + '">' + row.status + "</b>" : "") +
      (row.group && row.kind && row.kind !== "External" ? icon({ kind: row.kind }) : "") + "<span>" + esc(row.label) + "</span>" +
      "<small>" + (row.group ? row.count : esc([was && "← " + was, item?.parts.join(", ")].filter(Boolean).join(" · "))) + "</small></button>" +
      (target ? button("restore", tr("Восстановить из коммита {value}…", { value: (short(target.hash)) + "" }), "archive-restore") : "") +
      (item ? button("history", tr("Показать историю"), "history") : "") +
      (item?.exists ? button("locate", tr("Показать в навигаторе"), "locate-fixed") : "") + "</div>";
  });

  function toggle(set, key, i) {
    if (!set.delete(key)) set.add(key);
    layout();
    composition.draw();
    $("gitComposition").querySelector('[data-row="' + i + '"]')?.focus({ preventScroll: true });
  }

  /** The commit that has the file under its present name. A deleted file is only at the other side. */
  function versionOf(status) {
    const { hash: value, parent } = details;
    if (value === WORK) return "AR".includes(status) ? "" : parent;
    return status !== "D" ? value : parent === WORK ? "" : parent;
  }

  // Only a whole object, a module, a form or a template is restored. Other files come back with their object.
  const OBJECT = /^(?!Ext\/)(?:[^/]+|Subsystems(?:\/[^/]+\/Subsystems)+)\/[^/]+\.xml$/;
  const PART = /\.bsl$|^(?:[^/]+\/[^/]+\/)+(?:Forms|Templates)\/[^/]+(?:\.xml$|\/Ext\/)/;
  const target = (value, path, kinds) => {
    const external = projects.gitNodes.find((n) => n.workspaceId === project)?.project.kind === "external";
    return value && !external && kinds.some((kind) => kind.test(path)) ? { hash: value, path } : undefined;
  };

  /** What the button of the row restores. */
  function restorable(row) {
    if (!info || byFiles || row.group) return;
    if (row.item && row.item.kind !== "Configuration") return target(versionOf(row.item.status), row.item.path, [OBJECT]);
    const file = details.files[row.item ? (row.item.files.length === 1 ? row.item.files[0].index : -1) : row.index];
    return file?.path.startsWith(info.prefix) ? target(versionOf(file.status), file.path.slice(info.prefix.length), [PART]) : undefined;
  }

  /** The object whose history is shown, under the name that it has in this commit. */
  function filteredFile() {
    const inside = (path, file) => file.path === path || file.path.startsWith(path.slice(0, -4) + "/");
    const path = info && filter.paths.find((p) => p.endsWith(".xml") && details.files.some((file) => inside(p, file)));
    return path ? target(versionOf(details.files.find((f) => f.path === path)?.status), path.slice(info.prefix.length), [OBJECT, PART]) : undefined;
  }

  function closePair() {
    // The result of the writing and the way back must not disappear.
    if (restoring?.writing) return;
    running.pair?.abort();
    if (comparison) {
      diff.setModel(null);
      void gitFileDiff.release(comparison);
      comparison = null;
    }
    restoring = null;
    gitFileDiff.history.clear();
    $("gitPair").hidden = true;
  }

  function openPair(title, path, sides) {
    gitTools.showComparison();
    gitFileDiff.history.clear();
    restoring = null;
    $("gitRestorePlan").hidden = true;
    $("gitPair").hidden = false;
    $("gitPairTitle").textContent = title;
    $("gitPairTitle").title = path;
    $("gitPairSides").textContent = sides;
  }

  function compare(index, title) {
    if (restoring?.writing) return;
    const file = details.files[index], { hash: value, parent } = details;
    openPair(title, file.path, (parent ? (details.compare ? "" : tr("родитель ")) + short(parent) : tr("пусто")) + " → " + short(value));
    return showPair(file, {
      hash: value, parent, path: file.status === "D" ? "" : file.path, old: file.status === "A" ? "" : file.old || file.path,
    });
  }

  /** Whether a window of this workspace has changes of these files or of their object that are not on the disk yet. */
  async function unsaved({ prefix, plan: { owner, files } }) {
    const paths = new Set([owner, ...files.map((file) => file.name)].map((name) => prefix + name));
    const folder = prefix + (owner === "Configuration.xml" ? "Ext/" : owner.slice(0, -4) + "/");
    return (await allDrafts()).some((path) => path.startsWith(folder) || paths.has(path));
  }

  function showRestoring(text, { choice = false, undo = false } = {}) {
    $("gitRestorePlan").hidden = false;
    $("gitRestoreText").textContent = text;
    $("gitRestoreFile").hidden = $("gitRestoreApply").hidden = $("gitRestoreCancel").hidden = !choice;
    $("gitRestoreUndo").hidden = !undo;
    // The writing waits until the versions are on the screen.
    $("gitRestoreApply").disabled = choice;
    $("gitRestoreFile").disabled = $("gitRestoreCancel").disabled = $("gitRestoreUndo").disabled = false;
  }

  /** Nothing is written before the answer: the versions and the names of the files come first. */
  async function restore(request) {
    if (restoring?.writing) return;
    openPair(tr("Восстановление"), request.path, tr("рабочая копия → {value}", { value: (short(request.hash)) + "" }));
    $("gitPairEditor").hidden = true;
    $("gitPairMessage").textContent = tr("Чтение коммита…");
    const { prefix } = projects.gitNodes.find((n) => n.workspaceId === project).project;
    const job = restoring = { request, project, prefix };
    try {
      const plan = job.plan = await ask("pair", "restorePlan", request);
      if (restoring !== job) return;
      const count = (status) => plan.files.filter((file) => file.status === status).length;
      const parts = [["M", tr("заменить")], ["A", tr("добавить")], ["D", tr("удалить")]].filter(([status]) => count(status))
        .map(([status, text]) => text + " " + count(status));
      const { missing } = plan;
      $("gitPairTitle").textContent = plan.title;
      $("gitRestoreFile").innerHTML = plan.files.map((file, i) => '<option value="' + i + '">' +
        esc({ M: tr("Заменить: "), A: tr("Добавить: "), D: tr("Удалить: ") }[file.status] + file.label) + "</option>").join("");
      showRestoring(tr("Восстановить \"{title}\" из коммита {value}? Файлы рабочей копии: {value2}. Индекс и коммиты не изменятся.{value3}",
        { title: (plan.title) + "", value: (short(plan.hash)) + "", value2: (parts.join(", ")) + "", value3: (missing.length ? tr(" Эта версия ссылается на то, чего сейчас нет: {value}{value2}.",
          { value: (missing.slice(0, 10).join(", ")) + "", value2: (missing.length > 10 ? tr(" и ещё {value}", { value: (missing.length - 10) + "" }) : "") + "" }) : "") + "" }), { choice: true });
      void showRestoredFile();
    } catch (error) {
      if (failed(error)) $("gitPairMessage").textContent = error.message;
    }
  }

  async function showRestoredFile() {
    $("gitRestoreApply").disabled = true;
    const job = restoring, file = job.plan.files[$("gitRestoreFile").value];
    const seen = await showPair(file, { ...job.request, digest: job.plan.digest, name: file.name }, "restorePair");
    if (seen && restoring === job && !job.writing && job.plan.files[$("gitRestoreFile").value] === file)
      $("gitRestoreApply").disabled = false;
  }

  async function writeRestored(op, data, done) {
    const job = restoring, controls = ["Apply", "Undo", "File", "Cancel"].map((name) => $("gitRestore" + name));
    job.writing = true;
    for (const control of [...controls, $("gitPairClose")]) control.disabled = true;
    try {
      if (await unsaved(job)) throw Error(tr("Сначала сохраните или отмените изменения этого объекта во вкладках всех окон."));
      const { token } = await projects.post({ project: job.project, op, ...data, confirm: true }, "git");
      job.token = token;
      $("reload").click();
      void gitTools.open();
      if (details?.compare?.includes(null)) void read("compare", { from: details.parent, to: details.hash, ordered: true });
      running.pair?.abort();
      $("gitPairEditor").hidden = true;
      $("gitPairMessage").textContent = "";
      showRestoring(done, { undo: op === "restoreCommit" });
    } catch (error) {
      for (const control of controls) control.disabled = false;
      $("gitPairMessage").textContent = error.message;
      status(error.message, true);
    } finally {
      job.writing = false;
      $("gitPairClose").disabled = false;
    }
  }

  $("gitRestoreFile").onchange = () => void showRestoredFile();
  $("gitRestoreCancel").onclick = closePair;
  $("gitRestoreApply").onclick = () => writeRestored("restoreCommit", { ...restoring.request, digest: restoring.plan.digest },
    tr("Восстановлено: \"{title}\".", { title: (restoring.plan.title) + "" }));
  $("gitRestoreUndo").onclick = () => writeRestored("undoRestore", { token: restoring.token }, tr("Прежние файлы возвращены."));

  /** Whether the versions are shown. */
  async function showPair(file, request, op = "pair") {
    $("gitPairMessage").textContent = tr("Чтение различий…");
    $("gitPairEditor").hidden = true;
    try {
      const [pair] = await Promise.all([ask("pair", op, request), window.editorReady]);
      $("gitPairMessage").textContent = pair.note || (pair.left === pair.right ? tr("Содержимое файла не изменилось") : "");
      if (pair.left === undefined) return true;
      $("gitPairEditor").hidden = false;
      if (op === "pair") {
        gitFileDiff.history.show({
          pair: { left: request.path ? pair.right : null, right: request.old ? pair.left : null },
          current: request.path ? short(request.hash) : tr("пусто"),
          base: !request.old || !request.parent ? tr("пусто") : short(request.parent),
          patch: () => ask("pair", "pair", { ...request, asPatch: true }),
        });
      }
      diff ??= window.createReadOnlyDiff($("gitPairEditor"));
      const before = comparison;
      const language = gitFileDiff.languageFor(file.path) || "plaintext";
      comparison = diff.createViewModel({
        original: monaco.editor.createModel(pair.left, language), modified: monaco.editor.createModel(pair.right, language),
      });
      diff.setModel(comparison);
      if (before) void gitFileDiff.release(before);
      return true;
    } catch (error) {
      if (failed(error)) $("gitPairMessage").textContent = error.message;
    }
  }

  function press(i) {
    const row = rows[i], { item } = row;
    if (row.group) toggle(closed, row.group, i);
    else if (item?.files.length > 1) toggle(opened, item.path, i);
    else if (item) void compare(item.files[0].index, item.title + " " + item.name + ": " + item.files[0].label);
    else {
      const owner = details.objects.find((o) => o.files.some((f) => f.index === row.index));
      const label = owner?.files.find((f) => f.index === row.index).label;
      void compare(row.index, owner ? owner.title + " " + owner.name + ": " + label : row.label);
    }
  }

  async function showInNavigator(item) {
    const { prefix } = projects.gitNodes.find((n) => n.workspaceId === project).project;
    const node = await resolveFileNode(prefix + item.path).catch(() => null);
    if (node) showInTree(node);
    else status(tr("Объекта нет в навигаторе"), true);
  }

  function copy(text) {
    navigator.clipboard.writeText(text).then(() => status(tr("Скопировано")), () => status(tr("Не удалось скопировать"), true));
  }

  /** `off`: the user has disconnected the project from Git, nothing may read its repository. */
  async function open(id, off = false) {
    const node = projects.gitNodes.find((n) => n.workspaceId === id);
    const reason = !node ? tr("Откройте проект 1С") : !node.project.gitRoot ? tr("Проект ещё не подключён к Git")
      : off ? tr('Git отключён. Нажмите "Обновить", чтобы подключить.') : "";
    const same = !reason && project === id && commits.length > 0;
    if (reason || project !== id) {
      for (const control of Object.values(running)) control.abort();
      project = reason ? "" : id;
      replaceFilter();
      info = null;
      hash = "";
      second = "";
      loading = false;
      $("gitRefList").replaceChildren();
      clear();
      list.draw();
      forget();
      closePair();
    }
    const target = wanted?.id === id ? wanted : null;
    wanted = null;
    if (reason) return note(reason);
    if (target?.path) {
      note(tr("Чтение истории…"));
      try {
        const { title, paths } = await ask("list", "object", { path: target.path, exact: target.exact, from: target.from });
        replaceFilter({ title: paths.length ? title : "", paths });
      } catch (error) {
        if (failed(error)) note(error.message, true);
        return;
      }
    }
    if (target?.hash) choose(target.hash);
    await load(same && !target?.path);
    if (target?.hash && hash === target.hash) choose(hash);
  }

  $("gitCommits").addEventListener("scroll", () => void loadNext());
  $("gitCommits").oncontextmenu = (e) => {
    const value = e.target.closest("[data-hash]")?.dataset.hash;
    if (value) gitTools.historyMenu(e, { hash: value });
  };
  $("gitRefList").oncontextmenu = (e) => {
    const ref = e.target.closest("[data-ref]")?.dataset.ref;
    const target = info?.refs.find((item) => item.name === ref);
    if (target) gitTools.historyMenu(e, { hash: target.hash, ref });
  };
  $("gitCommits").onclick = (e) => {
    const value = e.target.closest("[data-hash]")?.dataset.hash;
    if (value) (e.ctrlKey || e.metaKey ? chooseSecond : choose)(value);
  };
  $("gitCommits").onkeydown = (e) => {
    const page = Math.max(1, Math.floor($("gitCommits").clientHeight / rowHeight()) - 1);
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: page, PageUp: -page, Home: -Infinity, End: Infinity }[e.key];
    if (!step || !commits.length || e.ctrlKey || e.metaKey || e.altKey) return;
    e.preventDefault();
    const index = commits.findIndex((c) => c.hash === hash);
    choose(commits[index < 0 ? 0 : Math.max(0, Math.min(commits.length - 1, index + step))].hash);
  };
  $("gitRefList").onclick = (e) => {
    const button = e.target.closest("[data-ref]");
    if (button) change({ ref: button.dataset.ref });
  };
  $("gitRefSearch").oninput = () => info && drawRefs();
  $("gitChips").onclick = (e) => {
    const key = e.target.closest("[data-clear]")?.dataset.clear;
    if (key) change(key === "title" ? { title: "", paths: [] } : { ref: "" });
  };
  $("gitResetFilter").onclick = () => {
    replaceFilter();
    change();
  };
  // Chromium formats date inputs in the system locale. Keep its calendar and edit the date separately.
  function showDate(calendar) {
    const text = $(calendar.id + "Text");
    text.value = calendar.value.split("-").reverse().join(".");
    text.setCustomValidity("");
  }
  for (const [key, id] of Object.entries(fields)) {
    const apply = () => {
      clearTimeout(typing);
      if (filter[key] !== $(id).value.trim()) change({ [key]: $(id).value.trim() });
    };
    $(id).onchange = apply;
    if ($(id).type === "date") {
      const calendar = $(id), text = $(id + "Text");
      calendar.onchange = () => {
        showDate(calendar);
        apply();
      };
      text.oninput = () => {
        const value = text.value;
        calendar.value = /^\d{2}\.\d{2}\.\d{4}$/.test(value) ? value.split(".").reverse().join("-") : "";
        text.setCustomValidity(value && !calendar.value ? tr("Введите дату в формате дд.мм.гггг") : "");
        if (text.validity.valid) apply();
      };
      text.onchange = () => text.reportValidity();
    } else $(id).oninput = () => {
      clearTimeout(typing);
      typing = setTimeout(apply, 400);
    };
  }
  $("gitCommitInfo").onclick = (e) => {
    const { dataset } = e.target.closest("button") || {};
    if (!dataset) return;
    if (dataset.commit) choose(dataset.commit);
    else if (dataset.compare !== undefined) void read("compare", { from: second, to: hash });
    else if (dataset.work !== undefined) void read("compare", { from: hash, to: WORK });
    else if (dataset.swap !== undefined) void read("compare", { from: details.hash, to: details.parent, ordered: true });
    else if (dataset.restore) void restore(filteredFile());
    else if (dataset.copy) copy(details[dataset.copy]);
    else if (dataset.patch !== undefined) gitTools.showPatch(details.hash, details.parent);
    else if (dataset.files !== undefined) {
      byFiles = !!dataset.files;
      drawCommit();
      composition.draw();
    }
  };
  $("gitCommitInfo").onchange = (e) => {
    if (e.target.id === "gitAgainst") void readCommit(e.target.value);
  };
  $("gitComposition").onclick = (e) => {
    const { dataset } = e.target.closest("button") || {};
    if (!dataset) return;
    if (dataset.row) press(+dataset.row);
    else if (dataset.restore) void restore(restorable(rows[dataset.restore]));
    else if (dataset.locate) void showInNavigator(rows[dataset.locate].item);
    else {
      const { item } = rows[dataset.history];
      gitTools.showHistory(project, item.path, false, versionOf(item.status));
    }
  };
  $("gitPairClose").onclick = closePair;
  // A narrow panel starts without the branches: the commits and their objects need the height more.
  let branches;
  function showBranches(shown) {
    $("gitBranches").hidden = !shown;
    $("gitBranchesToggle").setAttribute("aria-pressed", String(shown));
  }
  $("gitBranchesToggle").onclick = () => showBranches(branches = $("gitBranches").hidden);
  new ResizeObserver(() => {
    const panes = $("gitHistoryPanes");
    if (!panes.clientWidth) return;
    narrow = panes.clientWidth < 900;
    panes.classList.toggle("narrow", narrow);
    showBranches(branches ?? !narrow);
    list.draw();
    composition.draw();
    void loadNext();
  }).observe($("gitHistoryPanes"));
  forget();

  return {
    open, closePair,
    /** The next opening of the project shows the history of an object ({id, path, exact, from}) or a commit ({id, hash}). */
    request: (target) => { wanted = target; },
    /** The project whose references the watcher of the sources has to look at. */
    watched: () => info && $("gitHistoryPanes").clientWidth ? project : "",
    follow(value) {
      if (value === undefined || !info || loading || info.stamp === value) return;
      info.stamp = value;
      void load(true);
    },
  };
})();
