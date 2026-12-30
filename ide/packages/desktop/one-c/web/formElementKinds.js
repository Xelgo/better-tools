window.chooseFormElementKind = (() => {
  const types = {
    UsualGroup: [tr("Группа - Обычная группа"), tr("Объединяет элементы. В свойствах группы можно задать заголовок и направление размещения.")],
    InvisibleGroup: [tr("Группа - Обычная группа без отображения"), tr("Управляет размещением вложенных элементов без рамки и заголовка. Вложенные элементы остаются видимыми.")],
    Pages: [tr("Группа - Страницы"), tr("Создаёт набор страниц. Выделите его и нажмите Insert, чтобы добавить страницу.")],
    Page: [tr("Группа - Страница"), tr("Добавляет страницу в набор. Заголовок страницы отображается на её закладке.")],
    CommandBar: [tr("Группа - Командная панель"), tr("Размещает рядом кнопки и подменю. Добавьте их внутрь панели.")],
    InputField: [tr("Поле"), tr("Показывает значение реквизита или позволяет ввести его. Для привязки укажите путь к данным.")],
    Button: [tr("Кнопка"), tr("Выполняет команду формы. Без команды 1С не показывает кнопку.")],
    Table: [tr("Таблица"), tr("Выводит строки списка или табличной части. Чтобы сразу создать колонки, используйте «По пути к данным…».")],
    LabelDecoration: [tr("Декорация - Надпись"), tr("Выводит текст без привязки к реквизиту. Текст задаётся в заголовке.")],
    PictureDecoration: [tr("Декорация - Картинка"), tr("Показывает изображение без привязки к реквизиту.")],
    FormItemAddition: [tr("Дополнение элемента формы"), tr("Добавляет вспомогательный элемент для работы со списком, например строку поиска.")],
    ColumnGroup: [tr("Группа - Группа колонок"), tr("Объединяет колонки таблицы под общим заголовком.")],
    ButtonGroup: [tr("Группа - Группа кнопок"), tr("Объединяет связанные команды внутри панели или подменю.")],
    Popup: [tr("Группа - Подменю"), tr("Открывает вложенный список команд.")],
  };

  return (allowed, create, byPath, selected, tables, commands, fieldKinds) => {
    projects.modal(
      tr("Тип элемента"),
      `<select id="formElementKinds" aria-label="${esc(tr("Тип элемента"))}" size="10" required></select>` +
      `<label id="formFieldOptions" class="wsField" hidden><span>${esc(tr("Вид элемента"))}</span><select id="formFieldKind"></select></label>` +
      '<div id="formAdditionOptions" hidden>' +
        `<label class="wsField"><span>${esc(tr("Вид дополнения"))}</span><select id="formAdditionType">` +
          `<option value="SearchStringRepresentation">${esc(tr("Строка поиска"))}</option>` +
          `<option value="ViewStatusRepresentation">${esc(tr("Состояние просмотра"))}</option>` +
          `<option value="SearchControl">${esc(tr("Управление поиском"))}</option></select></label>` +
        `<label class="wsField"><span>${esc(tr("Источник"))}</span><select id="formAdditionSource">` +
          `<option value="">${esc(tr("Без привязки"))}</option></select></label></div>` +
      `<div id="formButtonOptions" hidden><label class="wsField"><span>${esc(tr("Команда формы"))}</span><span class="wsInput">` +
        '<input id="formButtonCommand" list="formButtonCommands" autocomplete="off" maxlength="80"></span></label>' +
        `<datalist id="formButtonCommands"></datalist><p>${esc(tr("Новое имя создаст команду. Без команды 1С не покажет кнопку."))}</p></div>` +
      '<div class="formKindActions">' +
        (byPath ? `<button id="elementByPath" type="button">${esc(tr("По пути к данным…"))}</button>` : "") +
        `<button id="formElementHelp" type="button" aria-controls="formKindInfo" aria-expanded="false">${esc(tr("Справка"))}</button>` +
      '</div><p id="formKindInfo" role="status" hidden></p>',
      tr("ОК"), () => {
        const kind = list.value;
        if (kind === "InputField" && fieldKinds) return create({kind: $("formFieldKind").value});
        if (kind === "Button") return create({kind, command: $("formButtonCommand").value.trim()});
        if (kind !== "FormItemAddition") return create({kind});
        return create({kind, source: $("formAdditionSource").value, additionType: $("formAdditionType").value});
      },
    );
    const list = $("formElementKinds");
    for (const [key, label] of Object.entries(fieldKinds || {})) $("formFieldKind").add(new Option(label, key));
    for (const name of tables) $("formAdditionSource").add(new Option(name, name));
    $("formButtonCommands").append(...commands.map(name => new Option(name, name)));
    const taken = new Set(commands.map(name => name.toLowerCase()));
    let number = 1;
    while (taken.has("команда" + number)) number++;
    $("formButtonCommand").value = "Команда" + number;
    const info = $("formKindInfo");
    const help = $("formElementHelp");
    const submit = () => list.form.requestSubmit($("wsApply"));
    for (const key of allowed) list.add(new Option(types[key][0], key));
    list.size = Math.max(4, allowed.length);
    list.value = allowed.includes(selected) ? selected : allowed[0];
    list.onchange = () => {
      $("wsError").textContent = "";
      $("formFieldOptions").hidden = list.value !== "InputField" || !fieldKinds;
      $("formAdditionOptions").hidden = list.value !== "FormItemAddition";
      $("formButtonOptions").hidden = list.value !== "Button";
      info.textContent = types[list.value][1];
    };
    list.ondblclick = (e) => {
      if (e.target.tagName === "OPTION") submit();
    };
    list.onkeydown = (e) => {
      if (e.key !== "Enter" || e.isComposing) return;
      e.preventDefault();
      if (!e.repeat) submit();
    };
    help.onclick = () => {
      info.hidden = !info.hidden;
      help.setAttribute("aria-expanded", String(!info.hidden));
      list.focus();
    };
    if (byPath) $("elementByPath").onclick = () => byPath(list.value);
    list.onchange();
    list.focus();
  };
})();

window.formChoiceListButton = (t, node, prop, label) => {
  const box = document.createElement("div");
  box.className = "formChoiceField";
  box.innerHTML = '<button type="button" class="formChoiceOpen"><span></span>' + icon("ellipsis") +
    '</button><button type="button" class="resetProperty">' + icon("x") + '</button>';
  const [open, clear] = box.children;
  open.id = label.htmlFor = "prop-" + prop.id;
  open.firstElementChild.textContent = prop.value;
  open.title = prop.value || tr("Список выбора");
  clear.title = tr("Очистить");
  clear.setAttribute("aria-label", clear.title);
  open.disabled = !t.support || !node.support || prop.disabled;
  clear.disabled = open.disabled || !prop.choiceItems.length;
  const original = t.doc;
  async function apply(items) {
    if (active !== t || t.doc !== original || t.ref !== node.id || t.saving)
      throw Error(tr("Форма изменилась. Повторите действие."));
    if (JSON.stringify(items) !== JSON.stringify(prop.choiceItems))
      await formElementsDraft.changeChoices(t, {name: node.name, items});
  }
  clear.onclick = () => apply([]).catch(error => status(error.message, true));
  open.onclick = () => edit(prop, apply);
  return box;

  function edit({choiceItems, valueTypes}, save) {
    const typed = valueTypes.length > 1;
    const labels = {
      "xs:string": tr("Строка"), "xs:decimal": tr("Число"), "xs:boolean": tr("Булево"), "xs:dateTime": tr("Дата"),
    };
    const headers = [tr("Значение"), tr("Представление")];
    if (typed) headers.unshift(tr("Тип значения"));
    projects.modal(tr("Список выбора"),
      '<div id="formChoiceTools" role="toolbar"></div>' +
      '<div id="formChoiceGrid"><table><thead><tr>' +
        headers.map(title => '<th scope="col">' + esc(title) + '</th>').join("") +
      '</tr></thead><tbody id="formChoiceRows"></tbody><tfoot><tr id="formChoiceEmpty" tabindex="0"><td colspan="' +
        headers.length + '"></td></tr></tfoot></table></div>',
      tr("ОК"), () => save([...rows.children].map(row => row.item)));
    columnWidths.table($("formChoiceGrid"));
    const rows = $("formChoiceRows"), empty = $("formChoiceEmpty"), tools = $("formChoiceTools");
    let selected;
    function action(id, caption, glyph, run) {
      const button = document.createElement("button");
      button.id = id;
      button.type = "button";
      button.title = caption;
      button.setAttribute("aria-label", caption);
      button.innerHTML = glyph ? icon(glyph) : esc(caption);
      button.onclick = run;
      tools.append(button);
      return button;
    }
    const add = action("addChoiceItem", tr("Добавить"), "circle-plus", () => insert());
    const copy = action("copyChoiceItem", tr("Копировать"), "copy", () => insert(selected));
    const remove = action("deleteChoiceItem", tr("Удалить"), "x", () => {
      const next = selected.nextElementSibling || selected.previousElementSibling;
      selected.remove();
      empty.hidden = Boolean(next);
      (next || empty).focus();
    });
    const up = action("moveChoiceUp", tr("Переместить вверх"), "arrow-up", () => {
      selected.previousElementSibling.before(selected);
      selected.focus();
    });
    const down = action("moveChoiceDown", tr("Переместить вниз"), "arrow-down", () => {
      selected.nextElementSibling.after(selected);
      selected.focus();
    });
    action("fillChoiceItems", tr("Заполнить"), "", null).disabled = true;
    function select(row) {
      selected?.removeAttribute("aria-selected");
      selected = row === empty ? null : row;
      selected?.setAttribute("aria-selected", "true");
      copy.disabled = remove.disabled = !selected;
      up.disabled = !selected?.previousElementSibling;
      down.disabled = !selected?.nextElementSibling;
    }
    function insert(source) {
      const row = makeRow(source?.item || {type: valueTypes[0], value: "", title: ""});
      if (source) source.after(row);
      else rows.append(row);
      empty.hidden = true;
      const field = row.cells[typed ? 1 : 0].firstChild;
      field.focus();
      field.select?.();
    }
    function makeRow(entry) {
      const row = document.createElement("tr");
      row.className = "formChoiceRow";
      row.tabIndex = -1;
      const item = {...entry};
      row.item = item;
      function addCell(field, key, cell = row.insertCell()) {
        field.setAttribute("aria-label", headers[cell.cellIndex]);
        field.value = item[key];
        field.oninput = () => { item[key] = field.value; };
        cell.replaceChildren(field);
      }
      function text(value) {
        return document.createElement(/[\r\n]/.test(value) ? "textarea" : "input");
      }
      function valueField() {
        if (item.type === "xs:boolean") {
          const field = document.createElement("select");
          field.add(new Option(tr("Да"), "true"));
          field.add(new Option(tr("Нет"), "false"));
          if (item.value !== "false") item.value = "true";
          return field;
        }
        const field = text(item.value);
        if (item.type === "xs:dateTime") field.placeholder = "2026-12-31T23:59:59";
        else if (item.type === "xs:decimal") field.placeholder = "0.00";
        return field;
      }
      if (typed) {
        const type = document.createElement("select");
        for (const key of valueTypes) type.add(new Option(labels[key], key));
        addCell(type, "type");
        type.onchange = () => addCell(valueField(), "value", row.cells[1]);
      }
      addCell(valueField(), "value");
      addCell(text(item.title), "title");
      return row;
    }
    const grid = $("formChoiceGrid");
    grid.addEventListener("focusin", e => select(e.target.closest("tr") || empty));
    grid.ondblclick = e => {
      if (e.target === grid || e.target.closest("#formChoiceEmpty")) insert();
    };
    grid.onkeydown = e => {
      if (e.isComposing || e.altKey || e.shiftKey) return;
      const ctrl = e.ctrlKey || e.metaKey;
      const editing = e.target.matches("input, textarea, select");
      const arrow = e.key === "ArrowUp" || e.key === "ArrowDown";
      if (ctrl && e.key === "Enter") $("wsApply").click();
      else if (ctrl && arrow) (e.key === "ArrowUp" ? up : down).click();
      else if (ctrl) return;
      else if (e.key === "Insert") add.click();
      else if (e.key === "F9") copy.click();
      else if (e.key === "Delete" && !editing) remove.click();
      else if (arrow && !e.target.matches("textarea, select")) {
        const next = e.key === "ArrowUp" ? selected?.previousElementSibling : selected?.nextElementSibling;
        if (next) (editing ? next.cells[e.target.parentNode.cellIndex].firstChild : next).focus();
      } else if (e.key === "F2" || (e.key === "Enter" && !editing)) {
        if (selected) selected.cells[typed ? 1 : 0].firstChild.focus();
        else add.click();
      } else if (e.key === "Enter" && e.target.matches("input")) selected.focus();
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    for (const item of choiceItems) rows.append(makeRow(item));
    empty.hidden = Boolean(rows.children.length);
    select(rows.firstChild || empty);
    (rows.firstChild || empty).focus();
  }
};
