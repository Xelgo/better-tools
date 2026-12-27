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
  const open = document.createElement("button");
  open.id = label.htmlFor = "prop-" + prop.id;
  open.type = "button";
  open.textContent = prop.value || tr("Открыть");
  open.insertAdjacentHTML("beforeend", icon("ellipsis"));
  open.disabled = !t.support || !node.support || prop.disabled;
  open.onclick = () => {
    const original = t.doc;
    const labels = {
      "xs:string": tr("Строка"), "xs:decimal": tr("Число"), "xs:boolean": tr("Булево"), "xs:dateTime": tr("Дата"),
    };
    const headers = [tr("Тип значения"), tr("Значение"), tr("Представление")];
    projects.modal(prop.label,
      '<div class="formChoiceHead">' + headers.map(title => "<span>" + esc(title) + "</span>").join("") + '</div>' +
      '<div id="formChoiceRows"></div><button id="addChoiceItem" type="button">' + icon("plus") + esc(tr("Добавить")) + '</button>',
      tr("ОК"), () => {
        if (active !== t || t.doc !== original || t.ref !== node.id || t.saving)
          throw Error(tr("Форма изменилась. Повторите действие."));
        const items = [...rows.children].map(row => {
          const [type, value, title] = row.children;
          const read = field => field.value === field.defaultValue ? field.originalText : field.value;
          return { type: type.value, value: read(value), title: read(title) };
        });
        if (JSON.stringify(items) !== JSON.stringify(prop.choiceItems))
          return formElementsDraft.changeChoices(t, {name: node.name, items});
      });
    const rows = $("formChoiceRows");
    function updateActions() {
      for (const row of rows.children) {
        row.children[3].disabled = !row.previousElementSibling;
        row.children[4].disabled = !row.nextElementSibling;
      }
    }
    function add(entry) {
      const row = document.createElement("div");
      row.className = "formChoiceRow";
      const type = document.createElement("select");
      for (const key of prop.valueTypes) type.add(new Option(labels[key], key));
      type.value = entry?.type || prop.valueTypes[0];
      type.setAttribute("aria-label", headers[0]);
      function text(value, index) {
        const box = document.createElement(/[\r\n]/.test(value) ? "textarea" : "input");
        box.originalText = value;
        box.value = value;
        box.defaultValue = box.value;
        box.setAttribute("aria-label", headers[index]);
        return box;
      }
      const title = text(entry?.title || "", 2);
      row.append(type, title);
      function showValue(initial) {
        const boolean = type.value === "xs:boolean";
        const value = boolean ? document.createElement("select") : text(initial, 1);
        if (boolean) {
          value.add(new Option(tr("Да"), "true"));
          value.add(new Option(tr("Нет"), "false"));
          value.value = initial === "false" ? "false" : "true";
          value.setAttribute("aria-label", headers[1]);
        } else if (type.value === "xs:dateTime") value.placeholder = "2026-12-31T23:59:59";
        else if (type.value === "xs:decimal") value.placeholder = "0.00";
        title.before(value);
      }
      showValue(entry?.value || "");
      type.onchange = () => {
        const previous = row.children[1];
        previous.remove();
        showValue(previous.value);
      };
      function action(caption, glyph, run) {
        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("aria-label", caption);
        button.title = caption;
        button.innerHTML = icon(glyph);
        button.onclick = () => { run(); updateActions(); };
        row.append(button);
      }
      action(tr("Переместить вверх"), "arrow-up", () => row.previousElementSibling.before(row));
      action(tr("Переместить вниз"), "arrow-down", () => row.nextElementSibling.after(row));
      action(tr("Удалить"), "trash-2", () => row.remove());
      rows.append(row);
    }
    for (const entry of prop.choiceItems) add(entry);
    updateActions();
    $("addChoiceItem").onclick = () => {
      add();
      updateActions();
      rows.lastElementChild.children[1].focus();
    };
  };
  return open;
};
