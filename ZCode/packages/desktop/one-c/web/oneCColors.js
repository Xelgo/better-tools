// RGB образцов окна «Выбор цвета» 1С. Даже одноимённые Web-цвета и CSS могут различаться.
// Имя в XML, подпись в диалоге, RGB, при необходимости отдельное имя в русской версии BSL.
window.oneCColors = (() => {
  const styles = [
    ["FormBackColor", "Фон формы", "#FCFAEB", "ЦветФонаФормы"],
    ["FormTextColor", "Текст формы", "#413003", "ЦветТекстаФормы"],
    ["ButtonBackColor", "Фон кнопки", "#F5F2DD", "ЦветФонаКнопки"],
    ["ButtonTextColor", "Текст кнопки", "#594304", "ЦветТекстаКнопки"],
    ["FieldBackColor", "Фон редактирования", "#FFFFFF", "ЦветФонаПоля"],
    ["FieldTextColor", "Текст редактирования", "#000000", "ЦветТекстаПоля"],
    ["FieldSelectionBackColor", "Фон выделения редактирования", "#536AC2", "ЦветФонаВыделенияПоля"],
    ["FieldSelectedTextColor", "Текст выделения редактирования", "#FFFFFF", "ЦветТекстаВыделенияПоля"],
    ["FieldAlternativeBackColor", "Альтернативный фон редактирования", "#F5FBF7", "АльтернативныйЦветФонаПоля"],
    ["ToolTipBackColor", "Фон подсказки", "#FFFADE", "ЦветФонаПодсказки"],
    ["ToolTipTextColor", "Текст подсказки", "#000000", "ЦветТекстаПодсказки"],
    ["SpecialTextColor", "Особый текст", "#FF0000", "ЦветОсобогоТекста"],
    ["NegativeTextColor", "Отрицательное число", "#FF0000", "ЦветОтрицательногоЧисла"],
    ["BorderColor", "Рамка", "#B3AC86", "ЦветРамки"],
    ["ReportHeaderBackColor", "Фон шапки отчета", "#F4ECC5", "ЦветФонаШапкиОтчета"],
    ["ReportGroup1BackColor", "Фон группировки отчета 1", "#F8F2D8", "ЦветФонаГруппировкиОтчета1"],
    ["ReportGroup2BackColor", "Фон группировки отчета 2", "#FBF9EC", "ЦветФонаГруппировкиОтчета2"],
    ["ReportLineColor", "Линия отчета", "#CCC085", "ЦветЛинииОтчета"],
    ["ButtonBorderColor", "Рамка кнопки", "#B3AC86", "ЦветРамкиКнопки"],
    ["TableHeaderBackColor", "Фон шапки таблицы", "#F5F2DD", "ЦветФонаШапкиТаблицы"],
    ["TableHeaderTextColor", "Текст шапки таблицы", "#594304", "ЦветТекстаШапкиТаблицы"],
    ["TableFooterBackColor", "Фон подвала таблицы", "#F5F2DD", "ЦветФонаПодвалаТаблицы"],
    ["TableFooterTextColor", "Текст подвала таблицы", "#594304", "ЦветТекстаПодвалаТаблицы"],
    ["ActivityColor", "Цвет активности", "#FACC1F"],
    ["AccentColor", "Цвет акцентирования", "#009646", "ЦветАкцента"],
    ["NavigationColor", "Цвет навигации", "#FBED9E"],
    ["AuxiliaryNavigationColor", "Цвет дополнительной навигации", "#FFFFD9"],
    ["ImportantColor", "Цвет важного", "#FFE100"],
  ];
  // Только для предпросмотра 8.5. Значения образцов в свойствах остаются прежними.
  const preview = {
    FormBackColor: "bg", FormTextColor: "fg", ButtonBackColor: "surface", ButtonTextColor: "fg",
    FieldBackColor: "bg", FieldTextColor: "title", FieldSelectionBackColor: "accent", FieldSelectedTextColor: "bg",
    FieldAlternativeBackColor: "stripe", ToolTipBackColor: "tooltip", ToolTipTextColor: "fg",
    SpecialTextColor: "special", NegativeTextColor: "special", BorderColor: "line", ButtonBorderColor: "line",
    TableHeaderBackColor: "table-style", TableHeaderTextColor: "title",
    TableFooterBackColor: "table-style", TableFooterTextColor: "title",
    ReportHeaderBackColor: "surface", ReportGroup1BackColor: "stripe", ReportGroup2BackColor: "surface",
    ReportLineColor: "row-line", ActivityColor: "focus-line", AccentColor: "accent",
    NavigationColor: "surface", AuxiliaryNavigationColor: "stripe", ImportantColor: "primary-fill",
  };
  const web = [
    ["White", "Белый", "#FFFFFF"],
    ["Snow", "Белоснежный", "#FFFAFA"],
    ["HoneyDew", "Роса", "#F0FFF0"],
    ["MintCream", "Мятный крем", "#F5FFFA"],
    ["Azure", "Лазурный", "#F0FFFF"],
    ["AliceBlue", "Акварельно-синий", "#F0F8FF"],
    ["GhostWhite", "Призрачно-белый", "#F8F8FF"],
    ["WhiteSmoke", "Дымчато-белый", "#F5F5F5"],
    ["SeaShell", "Перламутровый", "#FFF5EE"],
    ["Beige", "Бежевый", "#F5F5DC"],
    ["OldLace", "Старое кружево", "#FDF5E6"],
    ["Cream", "Кремовый", "#FFFBF0"],
    ["FloralWhite", "Цветок Белый", "#FFFAF0"],
    ["Ivory", "Слоновая кость", "#FFFFF0"],
    ["AntiqueWhite", "АнтикБелый", "#FAEBD7"],
    ["Linen", "Льняной", "#FAF0E6"],
    ["LavenderBlush", "Голубой с красным оттенком", "#FFF0F5"],
    ["MistyRose", "Тускло-розовый", "#FFE4E1"],
    ["Gainsboro", "Серебристо-серый", "#DCDCDC"],
    ["LightGray", "Светло-серый", "#C0C0C0"],
    ["Silver", "Серебряный", "#C0C0C0"],
    ["DarkGray", "Темно-серый", "#A9A9A9"],
    ["MediumGray", "Нейтрально-серый", "#A0A0A4"],
    ["Gray", "Серый", "#808080"],
    ["DimGray", "Тускло-серый", "#696969"],
    ["LightSlateGray", "Светло-грифельно-серый", "#778899"],
    ["SlateGray", "Грифельно-серый", "#708090"],
    ["DarkSlateGray", "Темно-грифельно-серый", "#2F4F4F"],
    ["Black", "Черный", "#000000"],
    ["IndianRed", "Киноварь", "#CD5C5C"],
    ["LightCoral", "Светло-коралловый", "#F08080"],
    ["Salmon", "Лосось", "#FA8072"],
    ["DarkSalmon", "Лосось Темный", "#E9967A"],
    ["LightSalmon", "Лосось светлый", "#FFA07A"],
    ["Crimson", "Малиновый", "#DC143C"],
    ["Red", "Красный", "#FF0000"],
    ["FireBrick", "Кирпичный", "#B22222"],
    ["DarkRed", "Темно-красный", "#8B0000"],
    ["Pink", "Розовый", "#FFC0CB"],
    ["LightPink", "Светло-розовый", "#FFB6C1"],
    ["HotPink", "Тепло-розовый", "#FF69B4"],
    ["DeepPink", "Насыщенно-розовый", "#FF1493"],
    ["MediumVioletRed", "Нейтрально-фиолетово-красный", "#C71585"],
    ["VioletRed", "Красно-фиолетовый", "#D02090"],
    ["PaleVioletRed", "Бледно-красно-фиолетовый", "#DB7093"],
    ["Coral", "Коралловый", "#FF7F50"],
    ["Tomato", "Томатный", "#FF6347"],
    ["OrangeRed", "Оранжево-красный", "#FF4500"],
    ["DarkOrange", "Темно-оранжевый", "#FF8C00"],
    ["Orange", "Оранжевый", "#FFA500"],
    ["Gold", "Золотой", "#FFD700"],
    ["Yellow", "Желтый", "#FFFF00"],
    ["LightYellow", "Светло-желтый", "#FFFFE0"],
    ["LemonChiffon", "Лимонный", "#FFFACD"],
    ["LightGoldenRodYellow", "Светло-желтый золотистый", "#FAFAD2"],
    ["PapayaWhip", "Топленое молоко", "#FFEFD5"],
    ["Moccasin", "Замша Светлый", "#FFE4B5"],
    ["PeachPuff", "Персиковый", "#FFDAB9"],
    ["PaleGoldenrod", "Бледно-золотистый", "#EEE8AA"],
    ["Khaki", "Хаки", "#F0E68C"],
    ["DarkKhaki", "Хаки Темный", "#BDB76B"],
    ["Lavender", "Бледно-лиловый", "#E6E6FA"],
    ["Thistle", "Бледно-сиреневый", "#D8BFD8"],
    ["Plum", "Сливовый", "#DDA0DD"],
    ["Violet", "Фиолетовый", "#EE82EE"],
    ["Orchid", "Орхидея", "#DA70D6"],
    ["Fuchsia", "Фуксия", "#FF00FF"],
    ["Magenta", "Фуксин", "#FF00FF"],
    ["MediumOrchid", "Орхидея Нейтральный", "#BA55D3"],
    ["MediumPurple", "Нейтрально-пурпурный", "#9370DB"],
    ["BlueViolet", "Сине-фиолетовый", "#8A2BE2"],
    ["DarkViolet", "Темно-фиолетовый", "#9400D3"],
    ["DarkOrchid", "Орхидея Темный", "#9932CC"],
    ["DarkMagenta", "Фуксин Темный", "#8B008B"],
    ["Purple", "Пурпурный", "#800080"],
    ["Indigo", "Индиго", "#4B0082"],
    ["LightSlateBlue", "Светло-грифельно-синий", "#8470FF"],
    ["SlateBlue", "Грифельно-синий", "#6A5ACD"],
    ["DarkSlateBlue", "Темно-грифельно-синий", "#483D8B"],
    ["MediumSlateBlue", "Нейтрально-грифельно-синий", "#7B68EE"],
    ["GreenYellow", "Зелено-желтый", "#ADFF2F"],
    ["Chartreuse", "Зеленовато-желтый", "#7FFF00"],
    ["LawnGreen", "Зеленая лужайка", "#7CFC00"],
    ["Lime", "Зеленовато-лимонный", "#00FF00"],
    ["LimeGreen", "Лимонно-зеленый", "#32CD32"],
    ["PaleGreen", "Бледно-зеленый", "#98FB98"],
    ["LightGreen", "Светло-зеленый", "#90EE90"],
    ["MediumSpringGreen", "Нейтрально-весенне-зеленый", "#00FA9A"],
    ["SpringGreen", "Весенне-зеленый", "#00FF7F"],
    ["MediumSeaGreen", "Цвет морской волны Нейтральный", "#3CB371"],
    ["SeaGreen", "Цвет морской волны", "#2E8B57"],
    ["ForestGreen", "Зеленый лес", "#228B22"],
    ["Green", "Зеленый", "#008000"],
    ["MediumGreen", "Нейтрально-зеленый", "#C0DCC0"],
    ["DarkGreen", "Темно-зеленый", "#006400"],
    ["YellowGreen", "Желто-зеленый", "#9ACD32"],
    ["OliveDrab", "Тускло-оливковый", "#6B8E23"],
    ["Olive", "Оливковый", "#808000"],
    ["DarkOliveGreen", "Темно-оливково-зеленый", "#556B2F"],
    ["MediumAquaMarine", "Нейтрально-аквамариновый", "#66CDAA"],
    ["DarkSeaGreen", "Цвет морской волны Темный", "#8FBC8B"],
    ["LightSeaGreen", "Цвет морской волны Светлый", "#20B2AA"],
    ["DarkCyan", "Циан Темный", "#008B8B"],
    ["Teal", "Циан Нейтральный", "#008080"],
    ["Aqua", "Циан акварельный", "#00FFFF"],
    ["Cyan", "Циан", "#00FFFF"],
    ["LightCyan", "Циан светлый", "#E0FFFF"],
    ["PaleTurquoise", "Бледно-бирюзовый", "#AFEEEE"],
    ["Aquamarine", "Аквамарин", "#7FFFD4"],
    ["Turquoise", "Бирюзовый", "#40E0D0"],
    ["MediumTurquoise", "Нейтрально-бирюзовый", "#48D1CC"],
    ["DarkTurquoise", "Темно-бирюзовый", "#00CED1"],
    ["CadetBlue", "Серо-синий", "#5F9EA0"],
    ["SteelBlue", "Синий со стальным оттенком", "#4682B4"],
    ["LightSteelBlue", "Голубой со стальным оттенком", "#B0C4DE"],
    ["PowderBlue", "Синий с пороховым оттенком", "#B0E0E6"],
    ["LightBlue", "Голубой", "#A6CAF0"],
    ["SkyBlue", "Небесно-голубой", "#87CEEB"],
    ["LightSkyBlue", "Светло-небесно-голубой", "#87CEFA"],
    ["DeepSkyBlue", "Насыщенно-небесно-голубой", "#00BFFF"],
    ["DodgerBlue", "Сине-серый", "#1E90FF"],
    ["CornFlowerBlue", "Васильковый", "#6495ED"],
    ["RoyalBlue", "Королевский Голубой", "#4169E1", "КоролевскиГолубой"],
    ["Blue", "Синий", "#0000FF"],
    ["MediumBlue", "Нейтрально-синий", "#0000CD"],
    ["DarkBlue", "Темно-синий", "#00008B"],
    ["Navy", "Ультрамарин", "#000080"],
    ["MidnightBlue", "Полночно-синий", "#191970"],
    ["CornSilk", "Шелковый оттенок", "#FFF8DC"],
    ["BlanchedAlmond", "Бледно-миндальный", "#FFEBCD"],
    ["Bisque", "Светло-коричневый", "#FFE4C4"],
    ["NavajoWhite", "Навахо Белый", "#FFDEAD"],
    ["Wheat", "Пшеничный", "#F5DEB3"],
    ["BurlyWood", "Древесный", "#DEB887"],
    ["Tan", "Рыжевато-коричневый", "#D2B48C"],
    ["RosyBrown", "Розово-коричневый", "#BC8F8F"],
    ["SandyBrown", "Песочно-коричневый", "#F4A460"],
    ["LightGoldenRod", "Светло-золотистый", "#FFEC8B"],
    ["Goldenrod", "Золотистый", "#DAA520"],
    ["DarkGoldenRod", "Темно-золотистый", "#B8860B"],
    ["Peru", "Нейтрально-коричневый", "#CD853F"],
    ["Chocolate", "Шоколадный", "#D2691E"],
    ["SaddleBrown", "Кожано-коричневый", "#8B4513"],
    ["Sienna", "Охра", "#A0522D"],
    ["Brown", "Коричневый", "#A52A2A"],
    ["Maroon", "Темно-бордовый", "#800000"],
  ];

  const normalize = (text) => text.toLowerCase().replaceAll("ё", "е").replace(/[\s-]/g, "");
  function index(rows) {
    const colors = new Map();
    for (const [name, label, hex, alias] of rows) {
      const title = window.tr && (name === "BorderColor" ? tr("Рамка", {}, "color") : tr(label));
      const color = { label: title || label, hex };
      for (const key of [name, label, alias, label + " (" + name + ")"])
        if (key) colors.set(normalize(key), color);
    }
    return colors;
  }
  const styleNames = index(styles);
  const webNames = index(web);

  function resolve(value, custom) {
    if (typeof value !== "string" || !value) return;
    let ref = value.trim();
    if (custom && Object.hasOwn(custom, ref)) ref = custom[ref].trim();
    if (/^#[0-9a-f]{6}$/i.test(ref)) return { hex: ref.toUpperCase() };
    const key = normalize(ref);
    const style = /^(?:style:|stylecolors\.|цветастиля\.)/.exec(key);
    if (style) return styleNames.get(key.slice(style[0].length));
    const web = /^(?:web:|webcolors\.|webцвета\.)/.exec(key);
    if (web) return webNames.get(key.slice(web[0].length));
    return styleNames.get(key) || webNames.get(key);
  }
  const previewColors = new Map(styles.map(([name]) => [styleNames.get(normalize(name)), preview[name]]));
  function css(value, custom, modern = false) {
    const color = resolve(value, custom);
    const variable = modern && previewColors.get(color);
    return variable ? "var(--" + variable + ")" : color?.hex || "";
  }
  function swatch(parent, value, custom) {
    const color = resolve(value, custom);
    if (!color) return;
    const sample = document.createElement("i");
    sample.className = "colorSwatch";
    sample.style.backgroundColor = color.hex;
    sample.title = color.label ? color.label + " · " + color.hex : color.hex;
    parent.prepend(sample);
  }

  function editor(t, field, label, title, apply) {
    const button = document.createElement("button");
    button.className = "formColorChoice";
    button.id = label.htmlFor = "color-" + field.id;
    button.disabled = field.disabled;
    const custom = t.doc.layout?.styleColors;
    function draw() {
      button.textContent = field.value === "auto" ? tr("Авто") : field.value || field.placeholder || "—";
      button.title = title + " · " + button.textContent;
      const key = label.closest(".property")?.dataset.key;
      const auto = key === "BackColor" ? "web:White" : key === "BorderColor" ? "web:DarkGray" : "web:Black";
      swatch(button, field.value === "auto" && t.mode === "form" && $("palette").classList.contains("stringField") ? auto : field.value, custom);
    }
    field.hidden = true;
    field.addEventListener("input", draw);
    draw();
    button.onclick = () => {
      if (t.saving) return;
      const initial = field.value;
      projects.modal(title,
        `<label class="wsField"><span>${esc(tr("Цвет"))}</span><select id="formColorList"></select></label>` +
        `<div class="wsField"><label for="formColorCode">RGB</label><div class="wsInput">` +
        `<input type="color" id="formColorPicker" aria-label="${esc(tr("Выбрать цвет"))}">` +
        '<input id="formColorCode" placeholder="#RRGGBB" maxlength="7" pattern="#[a-fA-F0-9]{6}" required></div></div>',
        tr("ОК"), () => {
          if (!button.isConnected || active !== t || t.saving || field.value !== initial)
            throw Error(tr("Форма изменилась. Повторите действие."));
          const value = list.value || code.value.toUpperCase();
          if (value !== initial) apply(value);
        });
      const list = $("formColorList"), picker = $("formColorPicker"), code = $("formColorCode");
      list.add(new Option(tr("Авто"), "auto"));
      list.add(new Option(tr("Другой цвет…"), ""));
      const entries = new Set(["auto", ""]);
      function addGroup(title, refs) {
        const group = document.createElement("optgroup");
        group.label = title;
        for (const ref of refs) {
          if (entries.has(ref)) continue;
          const color = resolve(ref, custom);
          const option = new Option(color?.label ? color.label + " · " + ref : ref, ref);
          group.append(option);
          entries.add(ref);
        }
        if (group.childElementCount) list.append(group);
      }
      addGroup(tr("Стиль"), [...Object.keys(custom || {}), ...styles.map(([key]) => "style:" + key)]);
      addGroup("Web", web.map(([key]) => "web:" + key));
      if (initial && !entries.has(initial) && !initial.startsWith("#")) list.add(new Option(initial, initial));
      list.value = initial.startsWith("#") && !entries.has(initial) ? "" : initial;
      function update() {
        const value = list.value;
        code.disabled = !!value;
        const selected = resolve(value || code.value, custom);
        if (selected) picker.value = selected.hex;
        code.value = selected?.hex || (value ? "" : picker.value.toUpperCase());
      }
      code.value = initial.startsWith("#") ? initial : "";
      list.onchange = update;
      picker.oninput = () => {
        list.value = "";
        code.disabled = false;
        code.value = picker.value.toUpperCase();
      };
      code.oninput = () => {
        if (code.validity.valid) picker.value = code.value;
      };
      update();
      list.focus();
    };
    const box = document.createElement("div");
    box.className = "formatProperty";
    box.append(field, button);
    return box;
  }
  return { resolve, css, swatch, editor };
})();
