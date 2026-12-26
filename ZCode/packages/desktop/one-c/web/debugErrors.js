// Rules "stop on error": their rows in the list of breakpoints, the dialog and the fields of the debug settings.
// "configure" sends new rules to the server. Until it agrees, everything shows the old ones.
window.createDebugErrors = ({ settings, configure, body, render, fail }) => {
  const all = tr("Все исключения"),
    checked = (value) => (value ? " checked" : ""),
    rules = () => structuredClone({ errors: settings().errors, filters: settings().filters });
  let queue = Promise.resolve(),
    shown = []; // The fragments by their rows in the list.

  /** The changes go one after another: each one starts from the rules that the server has accepted. */
  function change(edit) {
    const task = queue.then(() => {
      const next = rules();
      return configure(edit(next) || next);
    });
    queue = task.catch(() => {});
    return task;
  }

  const direct = (edit) => change(edit).catch(fail).finally(render);

  function toggle(text, enabled) {
    return direct((next) => {
      if (text === undefined) next.errors = enabled;
      else for (const row of next.filters) if (row.text === text) row.enabled = enabled;
    });
  }

  const removeFilter = (text) => direct((next) => {
    next.filters = next.filters.filter((row) => row.text !== text);
  });

  function rows() {
    const { errors, filters } = settings();
    shown = filters.map((row) => row.text);
    const button = $("dbgErrorRules");
    button.setAttribute("aria-pressed", String(errors || filters.some((row) => row.enabled)));
    const row = (key, enabled, text, hint = text, idle = false) =>
      `<tr data-rule="${key}"><td><input type="checkbox" aria-label="${esc(text)}"${checked(enabled)}></td>
        <td colspan="3"><button class="dbgPlace dbgRuleName${idle ? " dbgIdle" : ""}" title="${esc(hint)}">${
          icon("octagon-alert")}<span class="dbgModule">${esc(text)}</span></button></td></tr>`;
    return row("all", errors, all) + filters.map(({ text, enabled }, i) => {
      const label = tr("Сообщение содержит: {text}", { text: (text) + "" });
      return row(i, enabled, label, errors ? tr("{label}\nСейчас действует правило \"{all}\"", { label: (label) + "", all: (all) + "" }) : label, errors);
    }).join("");
  }

  const fields = () => `<div id="dbgRules">
    <label class="dbgRuleAll"><input type="checkbox" id="dbgErrors">${all}</label>
    <div class="dbgRuleHead"><strong>${esc(tr("Сообщение содержит"))}</strong>
      <input id="dbgRuleSearch" type="search" placeholder="${esc(tr("Поиск по фильтрам"))}" aria-label="${esc(tr("Поиск по фильтрам"))}"></div>
    <div id="dbgRuleList" role="group" aria-label="${esc(tr("Сообщение содержит"))}"></div>
    <div id="dbgRuleFull" hidden></div>
    <div id="dbgRuleEntry" hidden><label for="dbgRuleText">${esc(tr("Фрагмент сообщения"))}</label>
      <input id="dbgRuleText" maxlength="1000" autocomplete="off">
      <button type="button" id="dbgRuleDone" title="${esc(tr("Готово (Enter)"))}" aria-label="${esc(tr("Готово"))}">${icon("check")}</button>
      <button type="button" id="dbgRuleBack" title="${esc(tr("Отменить ввод (Esc)"))}" aria-label="${esc(tr("Отменить ввод"))}">${icon("x")}</button></div>
    <div class="dbgRuleActions"><button type="button" id="dbgRuleAdd">${esc(tr("Добавить…"))}</button>
      <button type="button" id="dbgRuleEdit">${esc(tr("Изменить…"))}</button>
      <button type="button" id="dbgRuleRemove">${esc(tr("Удалить", {}, "remove"))}</button></div>
    <p id="dbgRuleHint"></p></div>`;

  /** Fill the fields and return the function that reads the draft. */
  function bind(chosen, edit) {
    const draft = rules(),
      [list, search, entry, input] = ["List", "Search", "Entry", "Text"].map((id) => $("dbgRule" + id));
    let current = draft.filters.find((row) => row.text === chosen),
      editing; // The filter in the input, undefined for a new one.
    const buttons = () => [...list.querySelectorAll("button")];
    const filterAt = (element) => draft.filters[element.closest("[data-filter]")?.dataset.filter];

    function mark() {
      let button;
      for (const item of buttons()) {
        const selected = filterAt(item) === current;
        item.setAttribute("aria-pressed", String(selected));
        item.parentElement.classList.toggle("dbgSelected", selected);
        if (selected) button = item;
      }
      $("dbgRuleEdit").disabled = $("dbgRuleRemove").disabled = !button;
      $("dbgRuleFull").hidden = !button || button.scrollWidth <= button.clientWidth;
      $("dbgRuleFull").textContent = button ? current.text : "";
      button?.scrollIntoView({ block: "nearest" });
      return button;
    }

    function hint() {
      $("dbgRuleHint").textContent = draft.errors ? tr("Остановка на любом исключении. Фильтры сохраняются, но сейчас не действуют.")
        : draft.filters.some((row) => row.enabled) ? tr("Остановка, если сообщение содержит хотя бы один отмеченный фрагмент.")
          : tr("Остановка по ошибке выключена.");
    }

    function draw() {
      const query = search.value.trim().toLowerCase();
      list.innerHTML = draft.filters.map(({ text, enabled }, i) => text.toLowerCase().includes(query)
        ? `<div data-filter="${i}"><input type="checkbox" aria-label="${esc(text)}"${checked(enabled)}>
          <button type="button">${esc(text)}</button></div>` : "").join("") ||
        `<p>${draft.filters.length ? tr("Ничего не найдено") : tr("Фильтров нет")}</p>`;
      hint();
      return mark();
    }

    function openEntry(row) {
      editing = row;
      entry.hidden = false;
      input.value = row?.text || "";
      $("wsError").textContent = "";
      input.select();
      input.focus();
    }

    function closeEntry() {
      entry.hidden = true;
      $("wsError").textContent = "";
      (mark() || $("dbgRuleAdd")).focus();
    }

    function accept() {
      const text = input.value.trim();
      if (!text) throw Error(tr("Введите фрагмент сообщения."));
      if (draft.filters.some((row) => row !== editing && row.text === text)) throw Error(tr("Такой фрагмент уже есть в списке."));
      if (editing) editing.text = text;
      else draft.filters.push(editing = { text, enabled: true });
      current = editing;
      if (!text.toLowerCase().includes(search.value.trim().toLowerCase())) search.value = "";
      draw();
      closeEntry();
    }

    function done() {
      try {
        accept();
      } catch (error) {
        $("wsError").textContent = error.message;
        input.focus();
      }
    }

    function remove() {
      const index = buttons().findIndex((item) => filterAt(item) === current);
      if (index < 0) return;
      if (editing === current && !entry.hidden) closeEntry();
      draft.filters.splice(draft.filters.indexOf(current), 1);
      current = undefined;
      draw();
      const next = buttons()[Math.min(index, buttons().length - 1)];
      current = next && filterAt(next);
      (mark() || $("dbgRuleAdd")).focus();
    }

    $("dbgErrors").checked = draft.errors;
    $("dbgErrors").onchange = (e) => {
      draft.errors = e.target.checked;
      hint();
    };
    search.oninput = draw;
    search.onkeydown = (e) => {
      if (e.key === "Enter") e.preventDefault();
    };
    list.onclick = (e) => {
      const button = e.target.closest("button");
      if (!button) return;
      current = filterAt(button);
      mark();
    };
    list.onchange = (e) => {
      filterAt(e.target).enabled = e.target.checked;
      hint();
    };
    list.ondblclick = (e) => {
      if (e.target.closest("button")) openEntry(filterAt(e.target));
    };
    list.onkeydown = (e) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[e.key];
      const row = filterAt(e.target);
      if (!row || !step && e.key !== "F2" && e.key !== "Delete") return;
      e.preventDefault();
      current = row;
      if (step) {
        const items = buttons(), next = items[items.findIndex((item) => filterAt(item) === row) + step];
        if (next) current = filterAt(next);
        mark().focus();
      } else {
        mark();
        if (e.key === "F2") openEntry(row);
        else remove();
      }
    };
    input.onkeydown = (e) => {
      if (e.key !== "Enter" && e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Enter") done();
      else closeEntry();
    };
    $("dbgRuleDone").onclick = done;
    $("dbgRuleBack").onclick = closeEntry;
    $("dbgRuleAdd").onclick = () => openEntry();
    $("dbgRuleEdit").onclick = () => openEntry(current);
    $("dbgRuleRemove").onclick = remove;
    // The additional parameters of a launch are folded at first: nothing has a width there.
    $("dbgRules").closest("details")?.addEventListener("toggle", mark);
    const selected = draw();
    if (selected) selected.focus();
    if (selected && edit) openEntry(current);
    return () => {
      // An unfinished input belongs to the draft too.
      if (!entry.hidden) accept();
      return draft;
    };
  }

  function open(chosen, edit) {
    projects.modal(tr("Остановка по ошибке"), fields(), tr("Применить"), () => {
      const next = read();
      return change(() => next).then(render);
    });
    const read = bind(chosen, edit);
  }

  function init() {
    const ruleAt = (e) => {
      const key = e.target.closest("[data-rule]")?.dataset.rule;
      return key && { text: shown[key], box: e.target.closest("tr").querySelector("input") };
    };
    $("dbgErrorRules").onclick = $("dbgShowErrors").onclick = () => open();
    body.addEventListener("change", (e) => {
      const rule = ruleAt(e);
      if (rule) void toggle(rule.text, e.target.checked);
    });
    body.addEventListener("click", (e) => {
      // A click of the mouse waits for the second one, the keyboard opens the dialog at once.
      const rule = e.detail === 0 && e.target.closest(".dbgRuleName") && ruleAt(e);
      if (rule) open(rule.text);
    });
    body.addEventListener("dblclick", (e) => {
      const rule = !e.target.closest("input") && ruleAt(e);
      if (rule) open(rule.text);
    });
    body.addEventListener("contextmenu", (e) => {
      const rule = ruleAt(e);
      if (!rule) return;
      const { text, box } = rule, enabled = !box.checked;
      projects.menuAt(e, [
        [enabled ? tr("Включить") : tr("Выключить"), enabled ? "circle-check" : "circle-off", () => toggle(text, enabled)],
        ...(text === undefined ? [[tr("Настроить…"), "settings", () => open()]] : [
          [tr("Изменить…"), "pencil", () => open(text, true)],
          [tr("Удалить", {}, "remove"), "trash-2", () => removeFilter(text)],
        ]),
      ]);
    });
  }

  return { rows, fields, bind, change, init };
};
