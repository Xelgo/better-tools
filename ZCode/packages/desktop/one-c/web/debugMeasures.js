window.createDebugMeasures = ({ body, request, navigate, label, serverTypes, empty, table, cell, fail }) => {
  const api = (action, fields) => request({ op: "measures", action, ...fields });
  const date = new Intl.DateTimeFormat(document.documentElement.lang, { dateStyle: "short", timeStyle: "medium" });
  const collator = new Intl.Collator("ru", { sensitivity: "base" });
  const selected = new Set();
  let items = [], anchor, cursor, ticket = 0, revision = 0, live, scroll = 0;
  let data = [], visible = [], pair, column, descending, limit, opened;
  const chosen = () => items.filter((item) => selected.has(item.id));
  const rows = () => body.querySelectorAll("[data-measure]");
  const control = (e) => e.ctrlKey || e.metaKey;

  function mark() {
    for (const row of rows()) {
      const id = row.dataset.measure;
      row.classList.toggle("dbgSelected", selected.has(id));
      row.setAttribute("aria-selected", String(selected.has(id)));
      row.tabIndex = id === cursor ? 0 : -1;
    }
    $("dbgCompare").disabled = selected.size !== 2;
    $("dbgChosen").textContent = selected.size ? tr("Выбрано {size}", { size: (selected.size) + "" }) : tr("{modifier} или Shift для выбора", { modifier: (ideSettings.modifier) + "" });
  }

  function choose(id, e) {
    ++ticket;
    const ids = items.map((item) => item.id);
    const first = e.shiftKey ? ids.indexOf(anchor) : -1, index = ids.indexOf(id);
    if (first < 0) anchor = id;
    const keys = first < 0 ? [id] : ids.slice(Math.min(first, index), Math.max(first, index) + 1);
    window.selectListRows(selected, keys, control(e), e.shiftKey);
    cursor = id;
    mark();
    rows()[index].focus({ preventScroll: true });
  }

  async function refresh(action = "list", fields) {
    const token = ++revision;
    const result = await api(action, fields);
    if (token !== revision) return;
    items = result.items;
    const ids = new Set(items.map((item) => item.id));
    for (const id of selected) if (!ids.has(id)) selected.delete(id);
    if (!ids.has(cursor)) cursor = items[0]?.id;
    const list = $("dbgMeasureList"), focused = list.contains(list.ownerDocument.activeElement);
    const top = list.scrollTop;
    list.innerHTML = items.length ? table([tr("Название"), tr("Дата и время"), tr("Приложение"), tr("Длительность, с"), tr("Строк")],
      items.map((item) => `<tr data-measure="${item.id}">${cell(item.name)}${cell(date.format(item.date * 1000))}
        ${cell(item.application)}${cell(item.duration.toFixed(2))}${cell(item.count)}</tr>`).join(""))
      : empty(tr("Сохранённых замеров нет"));
    mark();
    columnWidths.table(list);
    list.scrollTop = top;
    if (focused) list.querySelector('[tabindex="0"]')?.focus({ preventScroll: true });
  }

  function rename() {
    const [item] = chosen();
    projects.modal(tr("Переименовать замер"),
      `<label>${esc(tr("Название"))}<input id="dbgMeasureName" maxlength="120" required value="${esc(item.name)}"></label>`,
      tr("Сохранить"), () => refresh("rename", { id: item.id, name: $("dbgMeasureName").value }));
    $("dbgMeasureName").select();
  }

  async function remove(all) {
    const ids = (all ? items : chosen()).map((item) => item.id);
    const message = all ? tr("Удалить все замеры?") : tr("Удалить выбранные замеры ({length})?", { length: (ids.length) + "" });
    if (await ask(message, { title: tr("Удаление замеров"), yes: tr("Удалить"), danger: true }))
      await refresh("delete", { ids });
  }

  function menu(e) {
    const row = e.target.closest("[data-measure]");
    if (!row) return;
    if (!selected.has(row.dataset.measure)) choose(row.dataset.measure, {});
    projects.menuAt(e, [
      [tr("Сравнить"), "git-compare", open, selected.size !== 2],
      [tr("Переименовать…"), "pencil", rename, selected.size !== 1, "F2"],
      null,
      [tr("Удалить"), "trash-2", () => remove(false)],
      [tr("Удалить все"), "trash-2", () => remove(true)],
    ]);
  }

  function keyboard(e) {
    const row = e.target.closest("[data-measure]");
    if (!row) return;
    if (control(e) && e.code === "KeyA") {
      for (const item of items) selected.add(item.id);
      anchor = row.dataset.measure;
      mark();
    } else if (e.key === "F2" && selected.size === 1) rename();
    else if (e.key === "Enter") {
      choose(row.dataset.measure, {});
      open().catch(fail);
    } else if (e.key === " ") choose(row.dataset.measure, { ctrlKey: true });
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const next = e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
      if (next) {
        choose(next.dataset.measure, e);
        next.scrollIntoView({ block: "nearest" });
      }
    } else return;
    e.preventDefault();
    e.stopPropagation();
  }

  // Lines with the same number go first. The others keep their order, and the sum of their shifts is the smallest.
  function match(before, after) {
    const groups = new Map(), pairs = [];
    // Without the source only the number tells the lines apart.
    const key = (r) => JSON.stringify([r.name, r.kind, r.code || r.line]);
    for (const row of before) {
      const id = key(row);
      if (!groups.has(id)) groups.set(id, [new Map(), []]);
      groups.get(id)[0].set(row.line, row);
    }
    for (const row of after) {
      const group = groups.get(key(row)), same = group?.[0].get(row.line);
      if (same) group[0].delete(row.line);
      if (same || !group) pairs.push([same, row]);
      else group[1].push(row);
    }
    for (const [old, added] of groups.values()) {
      const sides = [[...old.values()], added];
      for (const side of sides) side.sort((a, b) => a.line - b.line);
      const less = sides[0].length > sides[1].length ? 1 : 0, few = sides[less], many = sides[1 - less];
      // costs[skip]: the smallest sum so far with at most this number of lines left without a pair.
      const width = many.length - few.length + 1, costs = new Float64Array(width);
      const taken = new Uint8Array(few.length * width), found = new Map();
      few.forEach((row, i) => {
        let best = Infinity;
        for (let skip = 0; skip < width; skip++) {
          const cost = costs[skip] + Math.abs(many[i + skip].line - row.line);
          if (cost < best) {
            best = cost;
            taken[i * width + skip] = 1;
          }
          costs[skip] = best;
        }
      });
      for (let i = few.length - 1, skip = width - 1; i >= 0; i--) {
        while (!taken[i * width + skip]) skip--;
        found.set(many[i + skip], few[i]);
      }
      for (const row of many) pairs.push(less ? [row, found.get(row)] : [found.get(row), row]);
    }
    return pairs;
  }

  function delta(before, after) {
    if (after == null) return -Infinity;
    if (before == null || (!before && after)) return Infinity;
    return before ? 100 * (after - before) / before : 0;
  }

  function contrast() {
    const [a, b] = pair.items;
    const total = (item) => tr("{name} · {count} выз. · {value} с", { name: (item.name) + "", count: (item.count) + "", value: (item.pure.toFixed(7)) + "" });
    $("dbgMeasureTitle").textContent = tr("До · {value} → После · {value2}", { value: (total(a)) + "", value2: (total(b)) + "" });
    data = pair.rows.map(([before, after]) => {
      const [old, next] = pair.swapped ? [after, before] : [before, after];
      return { ...(next || old), oldCount: old?.count, newCount: next?.count,
        counts: delta(old?.count, next?.count), oldTime: old?.pure, newTime: next?.pure,
        times: delta(old?.pure, next?.pure) };
    });
    prepare();
  }

  async function open() {
    const token = ++ticket, entries = chosen().reverse();
    const results = await Promise.all(entries.map(({ id }) => api("open", { id })));
    if (token !== ticket) return;
    live = null;
    if (entries.length === 1) {
      show(entries[0].name);
      data = results[0].rows;
      prepare();
    } else {
      const totals = results.map(({ rows }, i) => ({ name: entries[i].name,
        pure: sum(rows, "pure"), count: sum(rows, "count") }));
      show("", { items: totals, rows: match(results[0].rows, results[1].rows) });
      contrast();
    }
  }

  function show(title, comparison) {
    pair = comparison;
    scroll = $("dbgMeasureList").scrollTop;
    column = pair ? "newTime" : "time";
    descending = true;
    $("dbgHistory").hidden = true;
    $("dbgDetail").hidden = false;
    $("dbgMeasureTitle").textContent = title;
    $("dbgSwap").hidden = !pair;
    $("dbgTotal").parentElement.hidden = !!pair;
    $("dbgTotal").checked = false;
    $("dbgFilter").value = "";
    for (const box of body.querySelectorAll("[data-context]")) box.checked = true;
  }

  function prepare() {
    for (const row of data) {
      row.subject = label(row.kind);
      row.server = serverTypes.has(row.kind);
    }
    filter();
  }

  const sum = (list, key) => list.reduce((n, row) => n + (row[key] || 0), 0);
  const common = { name: tr("Модуль"), line: tr("Строка", {}, "line"), code: tr("Код") };
  const single = { ...common, count: tr("Вызовы"), time: tr("Время, с"), share: tr("Доля, %"), subject: tr("Предмет"), calls: tr("На сервер") };
  const comparison = { ...common, oldCount: tr("Вызовы до"), newCount: tr("Вызовы после"), counts: tr("Δ вызовов, %"),
    oldTime: tr("Время до, с"), newTime: tr("Время после, с"), times: tr("Δ времени, %"), subject: tr("Предмет") };

  function filter() {
    const words = $("dbgFilter").value.toLowerCase().match(/\S+/g) || [];
    const client = body.querySelector('[data-context="client"]').checked;
    const server = body.querySelector('[data-context="server"]').checked;
    const metric = $("dbgTotal").checked ? "total" : "pure";
    const duration = sum(data, metric);
    visible = data.filter((r) => {
      if (!(r.server ? server : client)) return false;
      if (!words.length) return true;
      r.search ??= (r.name + "\n" + r.code).toLowerCase();
      return words.every((word) => r.search.includes(word));
    });
    for (const row of visible) {
      row.time = row[metric];
      row.share = duration ? row.time * 100 / duration : 0;
    }
    const seconds = (key) => tr("{value} с", { value: (sum(visible, key).toFixed(7)) + "" });
    $("dbgSum").textContent = tr("{length} из {length2} · {value}",
      { length: (visible.length) + "", length2: (data.length) + "", value: (pair ? seconds("oldTime") + " → " + seconds("newTime") : seconds("time")) + "" });
    visible.sort((a, b) => {
      const x = a[column], y = b[column];
      if (x == null || y == null) return Number(x == null) - Number(y == null);
      const order = typeof x === "string" ? collator.compare(x, y) : x - y;
      return descending ? -order : order;
    });
    limit = 300;
    draw();
  }

  function format(key, value) {
    if (value == null) return "—";
    if (value === Infinity) return tr("новая");
    if (value === -Infinity) return tr("нет");
    if (["time", "oldTime", "newTime"].includes(key)) return value.toFixed(7);
    if (key === "counts" || key === "times") return (value > 0 ? "+" : "") + value.toFixed(2);
    return key === "share" ? value.toFixed(2) : value;
  }

  function draw() {
    const columns = pair ? comparison : single;
    const headers = Object.entries(columns).map(([key, title]) =>
      `<th${column === key ? ` aria-sort="${descending ? "descending" : "ascending"}"` : ""}>
        <button data-sort="${key}">${title}${column === key ? (descending ? " ↓" : " ↑") : ""}</button></th>`);
    $("dbgResults").innerHTML = `<table><thead><tr>${headers.join("")}</tr></thead><tbody></tbody></table>
      <button id="dbgMore"></button>`;
    columnWidths.table($("dbgResults"), body, Object.keys(columns));
    $("dbgMore").onclick = () => {
      limit += 300;
      append();
    };
    $("dbgResults").scrollTop = 0;
    append();
  }

  function append() {
    const keys = Object.keys(pair ? comparison : single).slice(1);
    const start = limit - 300;
    const html = visible.slice(start, limit).map((row, i) => {
      const link = row.path ? `<button class="dbgLink">${esc(row.path)}</button>` : esc(row.name);
      return `<tr data-line="${esc(row.line)}" data-index="${start + i}"><td title="${esc(row.name)}">${link}</td>
        ${keys.map((key) => cell(format(key, row[key]))).join("")}</tr>`;
    }).join("");
    $("dbgResults").querySelector("tbody").insertAdjacentHTML("beforeend", html);
    if (!visible.length) $("dbgResults").insertAdjacentHTML("beforeend", empty(tr("Нет подходящих строк")));
    $("dbgMore").hidden = visible.length <= limit;
    $("dbgMore").textContent = tr("Показать ещё · {limit} из {length}", { limit: `${limit}`, length: `${visible.length}` });
  }

  function back(focus = true) {
    live = pair = null;
    data = visible = [];
    $("dbgResults").replaceChildren();
    $("dbgDetail").hidden = true;
    $("dbgHistory").hidden = false;
    $("dbgMeasureList").scrollTop = scroll;
    if (focus) $("dbgMeasureList").querySelector('[tabindex="0"]')?.focus({ preventScroll: true });
  }

  function click(e) {
    const row = e.target.closest("[data-measure]");
    // The second click of a double one gets into the table that the first has opened.
    if (e.detail < 2) opened = !!row;
    else if (opened && !row) return;
    if (row) {
      choose(row.dataset.measure, e);
      if (!e.shiftKey && !control(e)) open().catch(fail);
    }
    const key = e.target.closest("[data-sort]")?.dataset.sort;
    if (key) {
      descending = key === column && !descending;
      column = key;
      filter();
      body.querySelector('[aria-sort] button').focus({ preventScroll: true });
    }
    const result = e.target.closest("[data-index]");
    if (result) navigate(visible[result.dataset.index]).catch(fail);
  }

  function init() {
    body.innerHTML = `<div id="dbgHistory">
      <div class="dbgInfo"><button id="dbgCompare" disabled>${esc(tr("Сравнить"))}</button>
        <span id="dbgChosen"></span><strong id="dbgMeasureNotice" role="status"></strong></div>
      <div id="dbgMeasureList"></div></div>
      <div id="dbgDetail" hidden>
        <div class="dbgInfo"><button id="dbgBack">${esc(tr("Назад к списку"))}</button>
          <button id="dbgSwap">${esc(tr("Поменять местами"))}</button><strong id="dbgMeasureTitle"></strong></div>
        <div class="dbgInfo"><input id="dbgFilter" type="search" placeholder="${esc(tr("Модуль или код"))}" aria-label="${esc(tr("Отбор по модулю и коду"))}">
          <span id="dbgSum"></span>
          <label><input type="checkbox" data-context="client">${esc(tr("Клиент"))}</label>
          <label><input type="checkbox" data-context="server">${esc(tr("Сервер"))}</label>
          <label title="${esc(tr("Включать время вызванных процедур и функций"))}"><input type="checkbox" id="dbgTotal">${esc(tr("С вызовами"))}</label>
        </div>
        <div id="dbgResults"></div>
      </div>`;
    body.onclick = click;
    $("dbgMeasureList").oncontextmenu = menu;
    $("dbgMeasureList").onkeydown = keyboard;
    $("dbgCompare").onclick = () => open().catch(fail);
    $("dbgBack").onclick = () => back();
    $("dbgSwap").onclick = () => {
      pair.items.reverse();
      pair.swapped = !pair.swapped;
      contrast();
    };
    $("dbgFilter").oninput = filter;
    $("dbgFilter").onkeydown = (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      $("dbgFilter").value = "";
      filter();
    };
    for (const box of body.querySelectorAll("[type=checkbox]")) box.onchange = filter;
    new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) refresh().catch(fail);
    }).observe($("dbgHistory"));
  }

  function update(previous, state) {
    if (state.recording && !previous.recording) {
      ++ticket;
      back(false);
      $("dbgMeasureNotice").textContent = tr("Идёт замер");
    } else if (!state.recording && previous.recording) {
      $("dbgMeasureNotice").textContent = "";
      if (state.measureId) {
        ++ticket;
        back(false);
        live = state.measureId;
      }
    }
    if (!state.session && previous.session) {
      refresh().then(() => {
        if (previous.recording && !items.some((item) => item.id === previous.measureId))
          $("dbgMeasureNotice").textContent = tr("Отладка закончилась до завершения замера. Замер не сохранён.");
      }).catch(fail);
      return;
    }
    if (state.recording || !state.rows) return;
    if (!live || state.measureId !== live) {
      if (state.rows.length && !$("dbgHistory").hidden) refresh().catch(fail);
      return;
    }
    data = state.rows;
    if (!data.length) {
      $("dbgMeasureNotice").textContent = tr("В замере нет строк. Замер не сохранён.");
      return;
    }
    $("dbgMeasureNotice").textContent = "";
    if ($("dbgDetail").hidden) show(state.application);
    $("dbgMeasureTitle").textContent = state.measureError || state.application;
    prepare();
  }
  return { init, update };
};
