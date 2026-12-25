window.chooseFormElementKind = (() => {
  const types = {
    UsualGroup: ["Группа - Обычная группа", "Объединяет элементы. В свойствах группы можно задать заголовок и направление размещения."],
    InvisibleGroup: ["Группа - Обычная группа без отображения", "Управляет размещением вложенных элементов без рамки и заголовка. Вложенные элементы остаются видимыми."],
    Pages: ["Группа - Страницы", "Создаёт набор страниц. Выделите его и нажмите Insert, чтобы добавить страницу."],
    Page: ["Группа - Страница", "Добавляет страницу в набор. Заголовок страницы отображается на её закладке."],
    CommandBar: ["Группа - Командная панель", "Размещает рядом кнопки и подменю. Добавьте их внутрь панели."],
    InputField: ["Поле", "Показывает значение реквизита или позволяет ввести его. Для привязки укажите путь к данным."],
    Button: ["Кнопка", "Выполняет команду формы. Без команды 1С не показывает кнопку."],
    Table: ["Таблица", "Выводит строки списка или табличной части. Чтобы сразу создать колонки, используйте «По пути к данным…»."],
    LabelDecoration: ["Декорация - Надпись", "Выводит текст без привязки к реквизиту. Текст задаётся в заголовке."],
    PictureDecoration: ["Декорация - Картинка", "Показывает изображение без привязки к реквизиту."],
    FormItemAddition: ["Дополнение элемента формы", "Добавляет вспомогательный элемент для работы со списком, например строку поиска."],
    ColumnGroup: ["Группа - Группа колонок", "Объединяет колонки таблицы под общим заголовком."],
    ButtonGroup: ["Группа - Группа кнопок", "Объединяет связанные команды внутри панели или подменю."],
    Popup: ["Группа - Подменю", "Открывает вложенный список команд."],
  };

  return (allowed, create, byPath, selected, tables, commands) => {
    projects.modal(
      "Тип элемента",
      '<select id="formElementKinds" aria-label="Тип элемента" size="10" required></select>' +
      '<div id="formAdditionOptions" hidden>' +
        '<label class="wsField"><span>Вид дополнения</span><select id="formAdditionType">' +
          '<option value="SearchStringRepresentation">Строка поиска</option>' +
          '<option value="ViewStatusRepresentation">Состояние просмотра</option>' +
          '<option value="SearchControl">Управление поиском</option></select></label>' +
        '<label class="wsField"><span>Источник</span><select id="formAdditionSource">' +
          '<option value="">Без привязки</option></select></label></div>' +
      '<div id="formButtonOptions" hidden><label class="wsField"><span>Команда формы</span><span class="wsInput">' +
        '<input id="formButtonCommand" list="formButtonCommands" autocomplete="off" maxlength="80"></span></label>' +
        '<datalist id="formButtonCommands"></datalist><p>Новое имя создаст команду. Без команды 1С не покажет кнопку.</p></div>' +
      '<div class="formKindActions">' +
        (byPath ? '<button id="elementByPath" type="button">По пути к данным…</button>' : "") +
        '<button id="formElementHelp" type="button" aria-controls="formKindInfo" aria-expanded="false">Справка</button>' +
      '</div><p id="formKindInfo" role="status" hidden></p>',
      "ОК", () => {
        const kind = list.value;
        if (kind === "Button") return create({kind, command: $("formButtonCommand").value.trim()});
        if (kind !== "FormItemAddition") return create({kind});
        return create({kind, source: $("formAdditionSource").value, additionType: $("formAdditionType").value});
      },
    );
    const list = $("formElementKinds");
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
