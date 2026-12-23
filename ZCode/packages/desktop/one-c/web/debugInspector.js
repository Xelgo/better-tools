// The dock and the inspector use the same page format and the same 1C property paths.
window.createDebugInspector = ({ request, debugContext, empty, table, cell }) => {
  const dialogs = new Set();

  async function load(view, render, current) {
    if (!view || view.loading || !current()) return;
    const { value, rows } = view;
    view.loading = true;
    view.error = "";
    render();
    try {
      const result = await request({
        op: "evaluate", ...debugContext(), expression: value.expression, path: value.path,
        view: value.collection || "context", offset: rows.length,
      });
      if (!current()) return;
      view.count = result.count;
      rows.push(...result.values);
      if (!result.values.length && rows.length < view.count)
        view.error = "1С не вернула следующую часть коллекции";
    } catch (error) {
      view.error = error.message;
    } finally {
      view.loading = false;
      if (current()) render();
    }
  }

  function grid(view, full = false) {
    const { value, count, rows, loading, error } = view;
    let content = "";
    if (rows.length && value.collection) {
      const columns = [...new Set(rows.flatMap(row => row.fields.map(f => f.name)))];
      const withValue = full || !columns.length || rows.some(row => !row.fields.length);
      const headers = ["Индекс", ...(withValue ? ["Значение элемента", "Тип элемента"] : []), ...columns.map(name => esc(name))];
      view.columns = columns;
      content = table(headers, rows.map(row => {
        const fields = new Map(row.fields.map(field => [field.name, field.value]));
        return `<tr>${cell(row.name)}${withValue ? cell(row.value) + cell(row.type) : ""}
          ${columns.map(name => cell(fields.get(name) ?? "—")).join("")}</tr>`;
      }).join(""));
    } else if (rows.length) {
      content = table(["Свойство", "Значение", "Тип"], rows.map(row =>
        `<tr>${cell(row.name)}${cell(row.value)}${cell(row.type)}</tr>`).join(""));
    } else if (!error && !loading) {
      content = empty(value.collection ? "Коллекция пуста" : "Нет свойств");
    }
    return content + (loading ? empty("Загрузка…") : "") +
      (error ? `<p class="dbgEmpty warning" role="status">${esc(error)}</p>` : "") +
      (!loading && (error || rows.length < count)
        ? `<button type="button" data-collection-more>${error ? "Повторить" : "Показать ещё"}</button>` : "");
  }

  function childAt(view, td) {
    const { value, rows, columns } = view;
    const row = rows[td.parentElement.sectionRowIndex];
    if (!value.collection) return { ...row, expression: value.expression };
    const path = [...(value.path || []), row.name];
    if (td.cellIndex < 3) return { ...row, expression: value.expression, path };
    const field = row.fields.find(f => f.name === columns[td.cellIndex - 3]);
    if (field) return { ...field, expression: value.expression, path: [...path, field.name] };
  }

  function open(value, page) {
    const dialog = document.createElement("dialog");
    const title = (value.expression || value.name) + (value.path || [])
      .map(part => typeof part === "number" ? `[${part}]` : "." + part).join("");
    const properties = value.expandable || value.fields?.length;
    const detailed = value.collection || properties;
    const both = value.collection && properties;
    dialog.className = "dbgInspector" + (detailed ? "" : " dbgScalar");
    dialog.setAttribute("aria-label", title);
    dialog.innerHTML = `<div class="wsBar">
        <strong title="${esc(title)}">${esc(title)}</strong>
        <button data-maximize title="Развернуть" aria-label="Развернуть">${icon("maximize-2")}</button>
        <button data-close title="Закрыть" aria-label="Закрыть">${icon("x")}</button>
      </div>
      <div class="dbgInfo"><span>${esc(value.type)}</span>
        ${both ? '<button data-mode="context">Свойства</button><button data-mode="collection">Элементы</button>' : ""}
        <span data-count></span>
        ${detailed ? `<button data-open disabled title="Открыть выбранное значение (F2)">${icon("external-link")}Открыть</button>`
          : '<label><input type="checkbox" checked> Переносить строки</label>'}
      </div>
      <div class="dbgBody" tabindex="0" autofocus></div>`;
    const body = dialog.querySelector(".dbgBody");
    const button = dialog.querySelector("[data-open]");
    const maximize = dialog.querySelector("[data-maximize]");
    maximize.onclick = () => {
      const full = dialog.classList.toggle("dbgMaximized");
      maximize.title = full ? "Восстановить" : "Развернуть";
      maximize.setAttribute("aria-label", maximize.title);
      maximize.innerHTML = icon(full ? "minimize-2" : "maximize-2");
    };
    dialog.querySelector(".wsBar").ondblclick = e => {
      if (!e.target.closest("button")) maximize.click();
    };
    dialog.querySelector("[data-close]").onclick = () => dialog.close();
    dialog.onclose = () => {
      dialogs.delete(dialog);
      dialog.remove();
    };
    document.body.append(dialog);
    dialogs.add(dialog);
    dialog.showModal();
    if (!detailed) {
      body.innerHTML = `<pre class="dbgFullValue">${esc(value.value)}</pre>`;
      dialog.querySelector("input").onchange = e => {
        body.firstElementChild.style.whiteSpace = e.target.checked ? "pre-wrap" : "pre";
      };
      return;
    }

    const elements = { value, rows: page ? [...page.rows] : [], count: page?.count };
    const context = { value: { ...value, collection: "" }, rows: [] };
    let view = page || !properties || value.collection === "collection" ? elements : context;
    let selected;
    function select(td) {
      body.querySelector(".dbgSelected")?.classList.remove("dbgSelected");
      selected = td;
      td?.classList.add("dbgSelected");
      button.disabled = !td || !childAt(view, td);
    }
    function render() {
      const row = selected?.parentElement.sectionRowIndex ?? 0;
      const column = selected?.cellIndex ?? 0;
      dialog.querySelector("[data-count]").textContent = view.count === undefined ? "" : "Элементов " + view.count;
      body.innerHTML = grid(view, true);
      select(body.querySelector("tbody")?.rows[row]?.cells[column]);
    }
    function more() {
      const target = view;
      return load(target, () => {
        if (view === target) render();
      }, () => dialog.open);
    }
    button.onclick = () => {
      const child = selected && childAt(view, selected);
      if (child) open(child);
    };
    body.onclick = e => {
      const td = e.target.closest("td");
      if (td) select(td);
      if (e.target.closest("[data-collection-more]")) void more();
    };
    body.ondblclick = e => {
      if (e.target.closest("td")) button.click();
    };
    dialog.onkeydown = e => {
      if (e.key === "F2" || (e.target === body && e.key === "Enter")) {
        e.preventDefault();
        button.click();
      } else if (selected && e.target === body && e.key.startsWith("Arrow")) {
        e.preventDefault();
        const row = selected.parentElement;
        const next = { ArrowLeft: selected.previousElementSibling, ArrowRight: selected.nextElementSibling,
          ArrowUp: row.previousElementSibling?.cells[selected.cellIndex],
          ArrowDown: row.nextElementSibling?.cells[selected.cellIndex] }[e.key];
        if (next) {
          select(next);
          next.scrollIntoView({ block: "nearest", inline: "nearest" });
        }
      }
    };
    function show(target) {
      view = target;
      selected = undefined;
      for (const mode of dialog.querySelectorAll("[data-mode]")) {
        const choice = mode.dataset.mode === "context" ? context : elements;
        mode.setAttribute("aria-pressed", String(choice === view));
        mode.onclick = () => show(choice);
      }
      if (view.loading || view.rows.length || view.count !== undefined) render();
      else void more();
    }
    show(view);
  }

  function closeAll() {
    for (const dialog of [...dialogs].reverse()) dialog.close();
  }

  return { open, closeAll, load, grid };
};
