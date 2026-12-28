window.eventLog = (() => {
  const panel = $("journal"), list = $("eventList"), rows = $("eventRows"), details = $("eventDetails");
  const search = $("eventSearch"), level = $("eventLevel"), dialog = $("eventDialog");
  const labels = {info: tr.mark("Информация"), warning: tr.mark("Предупреждение"), error: tr.mark("Ошибка")};
  const icons = {info: "info", warning: "triangle-alert", error: "circle-x"};
  const clock = new Intl.DateTimeFormat(document.documentElement.lang, {
    day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3,
  });
  const timestamp = time => clock.format(time).replace(", ", " ");
  const message = e => e.message + (e.outputPath ? " " + e.outputPath : "");
  const line = e => "[" + timestamp(e.time) + "] " + labels[e.level] + " · " + e.source + " · " +
    e.message + (e.details ? "\n" + e.details : "");
  const pageSize = 150;
  let entries = [], limit, selected, shown = pageSize, reading, timer;

  function report(severity, message, stack = "") {
    if (!message) return;
    // 日志和面板保存共用 keepalive 配额，读完响应且不要递归报告日志错误。
    apiFetch("events", {
      method: "POST", keepalive: true,
      headers: {"Content-Type": "application/json", "X-1C-Editor": "1"},
      body: JSON.stringify({level: severity, message: String(message).slice(0, 4096),
        details: String(stack).slice(0, 4096)}),
    }).then(response => response.text()).catch(() => {});
  }
  window.addEventListener("error", e => {
    // Chromium 会把推迟到下一帧的尺寸通知作为无堆栈事件发给窗口。
    if (e.isTrusted && !e.error?.stack && e.message === "ResizeObserver loop completed with undelivered notifications.") return;
    report("error", e.message, e.error?.stack);
  });
  window.addEventListener("unhandledrejection", e => {
    // Let the editor discard cancelled Monaco operations first.
    setTimeout(() => {
      if (!e.defaultPrevented) report("error", e.reason?.message || String(e.reason), e.reason?.stack);
    }, 0);
  });

  function filtered(events) {
    const term = search.value.trim().toLowerCase();
    return events.filter(e => (!level.value || level.value === e.level) &&
      (!term || [message(e), e.details, e.source].some(value => value.toLowerCase().includes(term))));
  }

  function select(entry) {
    rows.querySelector('[aria-expanded="true"]')?.setAttribute("aria-expanded", "false");
    selected = entry;
    details.hidden = !entry;
    if (!entry) return;
    rows.querySelector('[data-id="' + entry.id + '"]')?.setAttribute("aria-expanded", "true");
    details.dataset.level = entry.level;
    $("eventSeverity").textContent = tr(labels[entry.level]);
    $("eventMeta").textContent = entry.source + " · " + timestamp(entry.time);
    const body = $("eventMessage");
    body.textContent = entry.message;
    if (entry.outputPath) {
      const path = document.createElement(window.oneCRevealBuild ? "button" : "span");
      path.textContent = entry.outputPath;
      if (window.oneCRevealBuild) {
        path.type = "button";
        path.title = tr("Показать в папке");
        path.onclick = async () => {
          if (!await window.oneCRevealBuild(entry.id).catch(() => false))
            status(tr("Не удалось показать собранный файл в папке"), true, false);
        };
      }
      body.append("\n", path);
    }
    $("eventStack").hidden = !entry.details;
    $("eventStack").textContent = entry.details;
    details.scrollTop = 0;
  }

  function row(entry) {
    const item = document.createElement("button");
    item.type = "button";
    item.dataset.level = entry.level;
    item.dataset.id = entry.id;
    item.setAttribute("aria-expanded", String(entry === selected));
    item.setAttribute("aria-controls", "eventDetails");
    item.innerHTML = '<time></time><span class="eventText"><i></i><span></span></span><span></span>';
    item.firstChild.textContent = timestamp(entry.time);
    const badge = item.querySelector("i");
    badge.innerHTML = icon(icons[entry.level]);
    badge.title = tr(labels[entry.level]);
    badge.setAttribute("role", "img");
    badge.setAttribute("aria-label", badge.title);
    badge.nextElementSibling.textContent = message(entry);
    item.lastChild.textContent = entry.source;
    item.onclick = () => {
      select(entry);
      if (!list.clientWidth) $("eventBack").focus();
    };
    return item;
  }

  function render() {
    const matches = filtered(entries).reverse();
    const selectedIndex = matches.indexOf(selected);
    if (selectedIndex >= shown) shown = selectedIndex + 1;
    const visible = matches.slice(0, shown);
    if (selected && selectedIndex === -1) select(null);
    $("eventCount").textContent = tr("{length} из {length2}", { length: (matches.length) + "", length2: (entries.length) + "" });
    $("eventEmpty").hidden = !!matches.length;
    $("eventEmpty").textContent = entries.length ? tr("Нет событий по заданным условиям") : tr("В журнале пока нет событий");
    $("eventMore").hidden = matches.length <= shown;
    // Keep the focused row and current scroll anchor while new events arrive.
    const keep = new Set(visible.map(e => e.id));
    for (const item of Array.from(rows.children)) {
      if (!keep.has(Number(item.dataset.id))) item.remove();
    }
    for (const [i, entry] of visible.entries()) {
      if (Number(rows.children[i]?.dataset.id) !== entry.id) rows.insertBefore(row(entry), rows.children[i] || null);
    }
  }

  function reset() {
    shown = pageSize;
    list.scrollTop = 0;
    render();
  }
  search.oninput = level.onchange = reset;
  $("eventMore").onclick = () => { shown += pageSize; render(); };
  $("eventBack").onclick = () => {
    const item = rows.querySelector('[aria-expanded="true"]');
    select(null);
    (item || search).focus();
  };
  panel.addEventListener("keydown", e => {
    if (e.key === "Escape" && selected) $("eventBack").click();
    const step = {ArrowUp: -1, ArrowDown: 1}[e.key];
    if (!step || e.target.parentElement !== rows) return;
    e.preventDefault();
    const next = step === 1 ? e.target.nextElementSibling : e.target.previousElementSibling;
    next?.focus();
    if (selected) next?.click();
  });
  $("eventCopy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(line(selected) + (selected.outputPath ? "\n" + selected.outputPath : ""));
      status(tr("Событие скопировано"));
    } catch {
      status(tr("Не удалось скопировать событие"), true, false);
    }
  };

  async function read() {
    const warning = $("eventWarning");
    try {
      const response = await apiFetch("events?after=" + (entries.at(-1)?.id || 0));
      const data = await response.json();
      if (!response.ok) throw Error(data.error);
      if (data.entries.length || !entries.length) {
        limit = data.limit;
        entries = entries.concat(data.entries).slice(-limit);
        render();
      }
      warning.textContent = data.warning;
      warning.hidden = !data.warning;
      $("eventExport").disabled = !entries.length;
      return true;
    } catch {
      warning.textContent = tr("Не удалось обновить журнал. Повторяем подключение…");
      warning.hidden = false;
      $("eventExport").disabled = true;
      return false;
    }
  }
  const refresh = () => reading ??= read().finally(() => { reading = null; });
  function watch() {
    clearInterval(timer);
    if (!panelDock.isActive(panel) || panel.ownerDocument.hidden) return;
    refresh();
    timer = setInterval(refresh, 2000);
  }
  new MutationObserver(watch).observe(panel, {attributes: true, attributeFilter: ["hidden", "class"]});
  document.addEventListener("visibilitychange", watch);
  panel.addEventListener("panelvisibility", watch);
  function show(open) {
    panel.hidden = !open;
    panelDock.refresh?.(open ? panel.id : null);
    editor?.layout();
  }
  $("toggleJournal").onclick = () => show(!panelDock.isActive(panel));
  $("closeJournal").onclick = () => show(false);

  const period = $("eventPeriod"), from = $("eventFrom"), to = $("eventTo");
  const useFilters = $("eventUseFilters");
  let snapshot = [], exported = [], capturedAt;
  const durations = {hour: 3600000, week: 7 * 86400000};
  function localMinute(ms) {
    const date = new Date(ms);
    return new Date(ms - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }
  function preview() {
    const start = Date.parse(from.value), end = Date.parse(to.value) + 60000;
    let error = "";
    if (!Number.isFinite(start) || !Number.isFinite(end)) error = tr("Укажите обе даты");
    else if (end <= start) error = tr("Начало позже окончания");
    const source = useFilters.checked ? filtered(snapshot) : snapshot;
    const duration = durations[period.value];
    const lower = duration ? capturedAt - duration : start;
    exported = period.value === "all" ? source : source.filter(e => e.time >= lower && e.time < end);
    $("eventSave").disabled = !!error || !exported.length;
    $("eventSummary").textContent = error || (exported.length ? tr("Записей в файле · {length}", { length: (exported.length) + "" }) : tr("Нет событий за период"));
  }
  function preset() {
    if (period.value !== "custom") {
      let start = snapshot[0].time;
      if (period.value === "today") start = new Date(capturedAt).setHours(0, 0, 0, 0);
      if (durations[period.value]) start = capturedAt - durations[period.value];
      from.value = localMinute(start);
      to.value = localMinute(period.value === "all" ? snapshot.at(-1).time : capturedAt);
    }
    preview();
  }
  $("eventExport").onclick = async () => {
    if (!await refresh() || dialog.open || !entries.length) return;
    capturedAt = Date.now();
    snapshot = entries.slice().sort((a, b) => a.time - b.time || a.id - b.id);
    useFilters.checked = Boolean(level.value || search.value.trim());
    $("eventFiltered").hidden = !useFilters.checked;
    $("eventRetention").hidden = snapshot.length < limit;
    $("eventRetention").textContent = tr("Доступны последние {value} событий с {value2}",
      { value: (limit.toLocaleString(document.documentElement.lang)) + "", value2: (timestamp(snapshot[0].time)) + "" });
    preset();
    dialog.showModal();
  };
  period.onchange = preset;
  useFilters.onchange = preview;
  from.oninput = to.oninput = () => { period.value = "custom"; preview(); };
  $("eventCancel").onclick = $("eventDismiss").onclick = () => dialog.close();
  dialog.onclose = () => { snapshot = exported = []; };
  $("eventForm").onsubmit = event => {
    event.preventDefault();
    preview();
    if (!exported.length) return;
    const format = $("eventFormat").value;
    const file = format === "json"
      ? new Blob([JSON.stringify(exported, (key, value) => key === "outputPath" ? undefined : value, 2)], {type: "application/json"})
      : new Blob(["\uFEFF", exported.map(line).join("\n\n") + "\n"], {type: "text/plain;charset=utf-8"});
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "better-tools_" + [from.value, to.value].join("_").replaceAll(":", "-") + "." + format;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    dialog.close();
  };
  return {report};
})();
