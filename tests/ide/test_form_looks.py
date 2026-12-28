"""Taxi and 8.5 at 100%. Compare body sizes and relative offsets with the measured forms.

"columns" of taxi.json hold the place of an element: [x, y, width, height, letters in x, letters in width].
The fonts differ between machines, so x and width are counted from the widest title of the column on this page.
All places are counted from the corner where the contents of the form begin, not from the first element.
"""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, project, reader, sync_playwright, write

WEB = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c/web"
EXPECTED = json.loads(Path(__file__).with_name("taxi.json").read_text("utf-8"))
GAPS = ("None", "Half", "Single", "OneAndHalf", "Double")


def item(kind, name, *children, **options):
    return dict(kind=kind, name=name, ref=name, title=options.pop("title", name),
                children=children, data=name, **options)


def field(name, **options):
    return item("InputField", name, **options)


def group(name, *children, **options):
    return item("UsualGroup", name, *children, Group=options.pop("way", "Vertical"),
                title=options.pop("title", ""), **options)


def button(name, **options):
    return item("Button", name, Type=options.pop("Type", "UsualButton"), **options)


def table(name, *columns, bar=False, **options):
    if not bar:
        options.update(CommandBarLocation="None", SearchStringLocation="None", ViewStatusLocation="None")
    return item("Table", name, *columns, title="", barRef=name + "Bar", bar=[], autofill=True, **options)


def forms():
    yield "Отступы", [field(n) for n in ("Первое", "Второе", "Третье", "Четвертое")]
    yield "ИнтервалыВертикально", [group(g, field(g + "1"), field(g + "2"), VerticalSpacing=g) for g in GAPS]
    yield "ИнтервалыГоризонтально", [
        group(g, *(field(g + str(i), Width="8", TitleLocation="None", HorizontalStretch="false") for i in range(3)),
              way="AlwaysHorizontal", HorizontalSpacing=g) for g in GAPS]
    yield "ВложенныеГруппы", [
        field("Снаружи"), group("Уровень1", field("ПолеУровня1"),
            group("Уровень2", field("ПолеУровня2"),
                  group("Уровень3", field("ПолеУровня3"), title="Третий уровень"), title="Второй уровень"),
            title="Первый уровень"), field("ПослеГрупп")]
    yield "ОтображениеГрупп", [
        group(r, field("Поле" + r), title="Отображение " + r, Representation=r)
        for r in ("None", "WeakSeparation", "NormalSeparation", "StrongSeparation")]
    yield "ПоведениеГрупп", [
        group("Открытая", field("ВОткрытой"), title="Открытая группа", Behavior="Collapsible"),
        group("Закрытая", field("ВЗакрытой"), title="Закрытая группа", Behavior="Collapsible", Collapsed="true"),
        group("Всплывающая", field("ВоВсплывающей"), title="Всплывающая группа", Behavior="PopUp"), field("Последнее")]
    yield "МногострочныеПоля", [
        *(field("В" + h, MultiLine="true", VerticalStretch="false", Height=h) for h in "1235"),
        field("Авто", MultiLine="true", VerticalStretch="false"), field("Растянуто", MultiLine="true", VerticalStretch="true")]
    yield "Флажки", [
        *(item("CheckBoxField", "Флаг" + p, title="Флажок " + p, TitleLocation=p)
          for p in ("Auto", "Left", "Right", "Top", "None")),
        item("CheckBoxField", "Выключатель", CheckBoxType="Switcher"),
        item("CheckBoxField", "Тумблер", CheckBoxType="Tumbler"), field("Поле")]
    choices = ["Первый", "Второй", "Третий"]
    yield "Переключатели", [
        item("RadioButtonField", "Столбиком", choices=choices, ColumnsCount="1"),
        item("RadioButtonField", "В строку", choices=choices, ColumnsCount="3"),
        item("RadioButtonField", "Тумблер", choices=["Первый", "Второй вариант", "3"], RadioButtonType="Tumbler")]
    yield "Кнопки", [
        group("Ряд", button("Обычная"), button("Основная", DefaultButton="true"), button("Ок", title="OK"),
              way="AlwaysHorizontal"),
        button("Ссылка", title="Кнопка-гиперссылка", Type="Hyperlink"),
        button("Картинка", picture="StdPicture.Refresh", Representation="Picture"),
        button("КартинкаИТекст", title="Картинка и текст", picture="StdPicture.Refresh", Representation="PictureAndText"),
        button("Широкая", Width="30"), button("Высокая", Height="2"), button("Растянутая", HorizontalStretch="true")]
    yield "ПоложениеПодчиненных", [
        group(a, button("Первая" + a, title="Первая"), button("Вторая" + a, title="Вторая"),
              way="AlwaysHorizontal", HorizontalAlign=a, HorizontalStretch="true") for a in ("Left", "Center", "Right")]
    yield "ВысотаТаблиц", [
        table("ТриСтроки", field("А"), HeightInTableRows="3", HeightControlVariant="UseHeightInTableRows", VerticalStretch="false"),
        table("БезШапки", field("Б"), Height="4", Header="false", VerticalStretch="false"),
        table("СПанелью", field("В"), Height="6", VerticalStretch="false", bar=True)]
    yield "ШиринаКолонок", [table("Строки", *(
        field("К" + w, title="Ширина " + w, Width=w, HorizontalStretch="false") for w in ("5", "10", "20")),
        field("Тянется", title="Колонка с длинным заголовком, который занимает две строки", HorizontalStretch="true"),
        HeaderHeight="2")]
    yield "ТаблицаСПодвалом", [table("Строки", field("Товар", FooterText="Итого"),
        field("Количество", FooterText="12"), field("Дата"), item("CheckBoxField", "Готово"), Footer="true")]
    yield "ГруппыКолонок", [table("Строки", *(
        item("ColumnGroup", "Группа " + g, field(g + "1", title="Первая"), field(g + "2", title="Вторая"),
             Group=g, ShowInHeader="true") for g in ("Vertical", "Horizontal", "InCell")))]
    yield "Надписи", [
        item("LabelDecoration", "Короткая надпись"),
        item("LabelDecoration", "Длинный текст надписи, который обязан перейти на следующую строку, "
             "если ширины окна для него не хватает. " * 2),
        item("LabelDecoration", "Надпись-гиперссылка", Hyperlink="true"),
        item("LabelDecoration", "Ширина 20 и высота 2", Width="20", Height="2"),
        item("LabelDecoration", "По центру", HorizontalAlign="Center", HorizontalStretch="true"),
        item("LabelField", "СЗаголовком", title="Поле надписи"), item("LabelField", "БезЗаголовка", TitleLocation="None"), field("ДляСравнения")]
    yield "Картинки", [item("PictureDecoration", "Своя", picture="StdPicture.Refresh"),
        item("PictureDecoration", "Размер", Width="10", Height="3", PictureSize="Proportionally", picture="StdPicture.Refresh"), field("Ниже")]
    yield "СтраницыСверху", [field("Выше"), item("Pages", "Страницы",
        item("Page", "Первая", field("НаПервой")),
        item("Page", "Вторая страница", *(field("НаВторой" + str(i)) for i in range(4))),
        item("Page", "3", field("НаТретьей")), PagesRepresentation="TabsOnTop"), field("Ниже")]


def across(name, *children, **options):
    return group(name, *children, way=options.pop("way", "AlwaysHorizontal"), **options)


def column_forms():
    """The forms of the columns: name, elements, types of the values that are not strings of 50 characters."""
    known = dict(forms())
    for name in ("ВложенныеГруппы", "ПоведениеГрупп", "Флажки", "Надписи", "ТаблицаСПодвалом", "СтраницыСверху"):
        yield name, known[name], {}
    yield "ШиринаЗаголовков", [
        field("Код"), field("Средний", title="Заголовок средней длины"),
        field("Длинный", title="Очень длинный заголовок поля, который занимает заметную часть ширины узкого окна"),
        field("ДвеСтроки", title="Заголовок в две строки с достаточно длинным текстом", TitleHeight="2")], {}
    yield "ПоложениеЗаголовков", [field("Поле" + p, title="Заголовок " + p, TitleLocation=p)
                                  for p in ("None", "Auto", "Left", "Top", "Right", "Bottom")], {}
    yield "ЗаголовкиПодчиненных", [
        group("Группа" + p, field(p + "1", title="Имя"), field(p + "2", title="Полное имя"), ChildItemsTitleLocation=p)
        for p in ("Auto", "Left", "LeftIfPossible", "Top")], {}
    yield "ВыравниваниеЗаголовков", [
        group("Группа" + p, field(p + "1", title="Имя"),
              field(p + "2", title="Название подлиннее", Width="10", HorizontalStretch="false"), ChildrenAlign=p)
        for p in ("None", "ItemsLeftTitlesLeft", "ItemsRightTitlesLeft", "ItemsLeftTitlesRight", "ItemsRightTitlesRight")], {}
    yield "СквозноеВыравнивание", [field("Общее", title="Заголовок поля формы"), *(
        group("Группа" + p, field("Поле" + p, title="Имя"), ThroughAlign=p, title="Группа " + p)
        for p in ("Auto", "Use", "DontUse"))], {}
    yield "ДвеКолонки", [across(
        "Колонки", group("Левая", field("Л1", title="Имя"), field("Л2", title="Полное имя"), field("Л3")),
        group("Правая", field("П1", title="Город"), field("П2", title="Улица и дом"), field("П3")))], dict(Л3="date", П3=10)
    yield "ШиринаПодчиненных", [
        across("Группа" + w, *(field(w + i, TitleLocation="None") for i in "01"), ChildItemsWidth=w)
        for w in ("Auto", "Equal", "LeftWide", "LeftWidest", "LeftNarrow", "LeftNarrowest")], {}
    yield "ЕслиВозможно", [
        across(p, *(field(f"{p}{i}", title=f"Поле {i}", Width="20", HorizontalStretch="false") for i in range(count)), way=way)
        for p, count, way in (("П2", 2, "HorizontalIfPossible"), ("П3", 3, "HorizontalIfPossible"),
                              ("П4", 4, "HorizontalIfPossible"), ("П5", 5, "HorizontalIfPossible"),
                              ("В", 5, "AlwaysHorizontal"))], {}
    yield "РастягиваниеГрупп", [
        group("Авто", field("ВАвто"), title="Авто"),
        group("Растянута", field("ВРастянутой"), title="Да", HorizontalStretch="true"),
        group("Сжата", field("ВСжатой"), title="Нет", HorizontalStretch="false"),
        group("Задана", field("ВЗаданной"), title="Ширина 30", Width="30", HorizontalStretch="false")], {}
    yield "ШиринаПоТипу", [
        *(field("Тип" + t) for t in ("s5", "s20", "s50", "s200", "n5", "n15", "date")),
        field("Максимум", AutoMaxWidth="false", MaxWidth="30"), field("БезМаксимума", AutoMaxWidth="false"),
        field("Растянутое", HorizontalStretch="true"), field("НеРастянутое", HorizontalStretch="false")], dict(
        Типs5="s5", Типs20="s20", Типs200="s200", Типn5=5, Типn15=15, Типdate="date", Максимум="s200",
        БезМаксимума="s200", Растянутое="s20", НеРастянутое="s200")
    widths = ("1", "5", "10", "20", "40", "80")
    yield "ЗаданнаяШирина", [field("Ш" + w, Width=w, HorizontalStretch="false") for w in widths], {
        "Ш" + w: "s200" for w in widths}
    yield "КнопкиВПоле", [
        field("Выбор", ChoiceButton="true"), field("Очистка", ClearButton="true"), field("Список", DropListButton="true"),
        field("Регулирование", SpinButton="true"), field("Открытие", OpenButton="true"),
        field("Все", ChoiceButton="true", ClearButton="true", DropListButton="true", OpenButton="true"),
        field("Календарь"), field("Просмотр", ReadOnly="true")], dict(Регулирование=10, Календарь="date")
    yield "ЦветаСтиля", [group("СФоном", field("ВФоне"), BackColor="style:ToolTipBackColor"),
                         group("БезФона", field("НеВФоне"))], {}
    yield "ОбъединенныеГруппы", [
        across("Ряд" + u, group("Флажки" + u, *(item("CheckBoxField", f"Флаг{i}{u}") for i in "12"), United=u),
               group("Поля" + u, field("Поле1" + u, MultiLine="true", Height="3"), field("Поле2" + u), United=u))
        for u in ("false", "true")], dict(Поле1false="s50", Поле1true="s50")
    yield "ФормаВОкне", [field("Имя"), field("Адрес"), across("Низ", button("Готово"), button("Отмена"))], {}
    yield "ВидыСтраниц", [
        item("Pages", "Страницы" + r, item("Page", "А" + r, field("ПолеА" + r), title="Первая"),
             item("Page", "Б" + r, field("ПолеБ" + r), title="Вторая"), PagesRepresentation=r)
        for r in ("TabsOnBottom", "TabsOnLeftHorizontal", "TabsOnRightHorizontal", "None")], {}


def modern_forms():
    cases = {n: (c, {}, {}) for n, c in forms()}
    cases.update({n: (c, types, {}) for n, c, types in column_forms()})

    def action(name, **options):
        return button(name, Type="CommandBarButton", **options)

    cases["ПанельФормы"] = ([field("Поле")], {}, dict(CommandBarLocation="Auto", barRef="Панель", autofill=False,
        bar=[action("Главная", DefaultButton="true"), item("ButtonGroup", "Группа", action("Раз"), action("Два")),
             item("Popup", "Подменю", action("ВПодменю")), action("Скрытая", LocationInCommandBar="InAdditionalSubmenu")]))
    cases["ПанельВГруппе"] = ([field("Выше"), item("CommandBar", "Панель", action("Раз"),
        action("Два", picture="StdPicture.Refresh"),
        item("ButtonGroup", "Плотно", action("Три"), action("Четыре"), Representation="Compact")),
        item("CommandBar", "Справа", action("Пять"), HorizontalLocation="Right"), field("Ниже")], {}, {})
    for scale, variant in (("Обычный", "Normal"), ("Компактный", "Compact")):
        cases["Масштаб" + scale] = ([field("Первое"), field("Второе"), item("CheckBoxField", "Отметка"),
            across("Кнопки", button("Записать"), button("Отменить")), table("Строки", field("Товар"), field("Сумма"))],
            dict(Второе="date", Сумма=10), dict(ScaleVariant=variant))
    pairs = ("Form", "Button", "Field", "TableHeader", "ToolTip", "Form")
    labels = []
    for i, prefix in enumerate(pairs):
        back = prefix + "BackColor"
        text = prefix + "TextColor" if i < 5 else "SpecialTextColor"
        labels.append(item("LabelDecoration", f"Ц{i}", title=back + " и " + text, BackColor="style:" + back,
                           TextColor="style:" + text))
    cases["ЦветаСтиля"][0][:0] = labels
    cases["ШрифтыСтиля"] = ([*(item("LabelDecoration", "Н" + key, title="Шрифт " + key, font={"style": key})
        for key in ("TextFont", "SmallTextFont", "NormalTextFont", "LargeTextFont", "ExtraLargeTextFont")),
        item("LabelDecoration", "Жирный", title="Заданный Arial 14", font=dict(faceName="Arial", height="14", bold="true")),
        field("Крупное", title="Поле крупным шрифтом", font={"style": "LargeTextFont"}), field("Обычное")], {}, {})
    cases["ВысокаяФорма"] = ([field(f"Поле{i:02}") for i in range(24)], {}, {})
    return cases


def preview(page):
    page.set_content('<!doctype html><body class="dark"><div id="preview"></div></body>')
    for name in ("ide", "workspace", "metadata", "form85"):
        page.add_style_tag(path=WEB / (name + ".css"))
    for name in ("icons", "oneCColors", "formatModel", "formSizing", "formPreviewFields", "formPopupGroups",
                 "standardPictures", "form"):
        page.add_script_tag(path=WEB / (name + ".js"))


def show(page, name, children, types=(), room=0, look="taxi", **options):
    """Draw the form. `room` is the width between the edges of its contents, 0 - the width of the preview."""
    values = [dict(name="Дата", dataType="Дата"), dict(name="Количество", dataType="Число", digits=10)]
    for key, kind in dict(types).items():
        if isinstance(kind, dict):
            values.append(dict(name=key, **kind))
            continue
        values.append(dict(name=key, **(dict(dataType="Дата") if kind == "date" else dict(
            dataType="Число", digits=kind) if isinstance(kind, int) else dict(dataType="Строка", length=int(kind[1:])))))
    page.evaluate("""([root, values, room, look]) => {
        window.active = null;
        const fields = [...root.children.map(x => ({name:x.name, dataType:"Строка", length:50})), ...values];
        const pane = renderForm(root, {label:root.title}, {sections:{"Закрытая":false}}, fields, look);
        document.getElementById("preview").replaceChildren(pane);
        const style = getComputedStyle(pane);
        if (room) pane.style.width = room + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight) + 2 + "px";
        pane.fitPages();
    }""", [item("Form", name, *children, **dict(dict(Group="Vertical", CommandBarLocation="None"), **options)), values, room, look])


# The corner where the contents of the form begin. It does not depend on the elements that are measured.
CORNER = """() => {
    const pane = document.querySelector(".paper"), head = pane.querySelector(":scope>.formHead");
    const style = getComputedStyle(pane);
    return {left: pane.getBoundingClientRect().left + 1 + parseFloat(style.paddingLeft),
            top: head.getBoundingClientRect().bottom + parseFloat(getComputedStyle(head).marginBottom) + parseFloat(style.rowGap)};
}"""

# The place of every named element and the end of the letters of its title.
PLACES = """names => {
    const pane = document.querySelector(".paper"), {left, top} = (%s)();
    const canvas = Object.assign(document.createElement("canvas"), {width: 1000, height: 30});
    const pen = canvas.getContext("2d", {willReadFrequently: true});
    pen.font = "13px Arial, Helvetica, sans-serif";
    // The forms were measured by pixels, so the letters end at their last drawn column. The box of measureText is
    // a fraction and on Windows it is wider than the letters.
    const lettersEnd = text => {
        pen.clearRect(0, 0, 1000, 30);
        pen.fillText(text, 0, 20);
        const {data} = pen.getImageData(0, 0, 1000, 30);
        let end = 0;
        for (let i = 3; i < data.length; i += 4) if (data[i] > 64) end = Math.max(end, (i >> 2) % 1000 + 1);
        return end;
    };
    const places = {}, letters = {};
    for (const el of pane.querySelectorAll("[data-control]")) {
        const name = el.dataset.control, check = el.classList.contains("check");
        const title = check ? el : el.querySelector(":scope>.fieldLabel") || (el.matches(".caption") && el);
        if (title) letters[name] = lettersEnd(title.textContent.replace(/:$/, "") + ":");
        if (!names.includes(name)) continue;
        const body = check ? el : el.querySelector(":scope>.input,:scope>.cells");
        const box = body.getBoundingClientRect();
        let [x, y, width, height] = [box.left, box.top, box.width, box.height];
        if (check) {
            const mark = getComputedStyle(el, "::before");
            width = parseFloat(mark.width);
            if (mark.order === "1") x = box.right - width;
            height = parseFloat(mark.height);
            y += (box.height - Math.max(height, 16)) / 2;  // The measured box of a check mark is 16.
        }
        places[name] = [x - left, y - top, width, height];
    }
    return [places, letters];
}""".replace("%s", CORNER)


def compare_columns(page, report=print, placed=False):
    """The largest error of every element of the column forms in the wide and in the narrow window.

    `placed` leaves only the elements with a measured vertical place.
    """
    errors = []
    for name, children, types in column_forms():
        expected = EXPECTED["columns"].get(name)
        if not expected:
            continue
        for size, room in (("wide", 1767), ("narrow", 867)):
            wanted = {**expected.get("both", {}), **expected.get(size, {})}
            if not wanted or size == "narrow" and set(expected) == {"wide"}:
                continue
            show(page, name, children, types, room)
            places, letters = page.evaluate(PLACES, list(wanted))

            before = {}  # The last element of every line: the next one is compared with it, so the errors do not add up.

            def widest(terms):
                return sum(k * max(letters.get(n, 0) for n in names.split()) for names, k in terms.items())

            for key, (x, y, width, height, *terms) in wanted.items():
                if placed and y is None:
                    continue
                got = places[key]
                pairs = [(got[2], width + widest(terms[1] if len(terms) > 1 else {}))]
                if isinstance(x, list):
                    pairs.append((got[0] + got[2], room + x[1]))
                else:
                    want = x + widest(terms[0] if terms else {})
                    start, shift = before.get(y, (0, 0))
                    pairs.append((got[0] - start, want - shift))
                    if y is not None:
                        before[y] = got[0], want
                if height is not None:
                    pairs.append((got[3], height))
                if y is not None:
                    pairs.append((got[1], y))
                error = max(abs(a - b) for a, b in pairs)
                errors.append(error)
                if error > 1:
                    report(name, size, key, [tuple(round(v, 1) for v in pair) for pair in pairs])
    return errors


def share(name, errors):
    for limit in (1, 3):
        count = sum(e <= limit for e in errors)
        print(f"{name} <= {limit} px: {count}/{len(errors)} ({count / len(errors):.1%})")


# One vector per element. Omit damaged titles, clipped boxes, text widths, automatic stretch
# and the unexplained minimum of the five-character column. Button height includes its shadow.
MEASURE = """name => {
    const {left, top} = (%s)();
    const all = selector => [...document.querySelectorAll(".paper " + selector)];
    const rect = e => e.getBoundingClientRect();
    const style = e => getComputedStyle(e);
    const px = parseFloat;
    const heights = selector => all(selector).map(e => [rect(e).height]);
    const inputs = all(".field>.input").map(rect);
    const steps = boxes => boxes.map((b,i) => [b.height, b.y - (i ? boxes[i-1].y : top)]);
    const buttons = all(".cmd").map(rect);
    const mark = e => {
        const s = getComputedStyle(e, "::before");
        return [px(s.width), px(s.height), px(style(e).columnGap)];
    };
    switch (name) {
        case "Отступы":
        case "ИнтервалыВертикально":
        case "ОтображениеГрупп":
            return steps(inputs);
        case "ВложенныеГруппы":
            return steps(inputs.filter((_,i) => i !== 1));
        case "ИнтервалыГоризонтально":
            return inputs.map((r,i) => [r.width, r.x - (i%3 ? inputs[i-1].right : left)]);
        case "ПоведениеГрупп":
            return [[inputs[0].y - rect(all(".collapsible")[0]).y], [rect(all(".collapsible")[1]).height]];
        case "МногострочныеПоля":
            return steps(inputs.slice(0,-1));
        case "Флажки":
            return all(".check:not(.switcher,.leftTitle)").map(mark);
        case "Переключатели":
            return all(".options:not(.tumbler) .radio").map(mark);
        case "Кнопки":
            return [[buttons[1].width - buttons[0].width, buttons[1].x - buttons[0].right],
                    [buttons[2].width - buttons[0].width], [buttons[4].y - buttons[0].y],
                    [buttons[5].width - buttons[4].width, buttons[5].y - buttons[4].y],
                    [buttons[6].width, buttons[6].y - buttons[5].y], [buttons[7].height]];
        case "ПоложениеПодчиненных":
            return buttons.filter((_,i) => i%2).map((b,i) => [b.width - buttons[i*2].width,
                b.x - buttons[i*2].right, b.y - (i ? buttons[i*2-1].y : top)]);
        case "ВысотаТаблиц":
            return steps(all(".cells").map(rect));
        case "ШиринаКолонок":
            return all("th").slice(1,3).map(e => [rect(e).width, rect(e).height, px(style(e).paddingLeft)]);
        case "ТаблицаСПодвалом":
            return [[rect(all("th")[0]).height], [rect(all("td")[0]).height],
                    ...all("th").slice(1,3).map(e => [rect(e).width])];
        case "ГруппыКолонок":
            return heights("thead tr");
        case "Надписи":
            return heights(".caption").filter((_,i) => [0,2,3,4].includes(i));
        case "Картинки":
            return heights(".picture").slice(1);
        case "СтраницыСверху":
            return [[px(style(all(".sheet")[0]).borderLeftWidth)]];
    }
}""".replace("%s", CORNER)


def check_styles(page, name):
    def css(selector, prop, pseudo=None):
        return page.locator(".paper " + selector).first.evaluate(
            "(e,[key,pseudo]) => getComputedStyle(e,pseudo)[key]", [prop, pseudo])

    if name == "Отступы":
        assert css(".fieldLabel", "color") == "rgb(77, 77, 77)"
        assert css(".input", "borderColor") == "rgb(160, 160, 160)"
        assert css(".input", "borderRadius") == "3px"
        assert css(".input", "backgroundColor") == "rgb(255, 255, 255)"
        assert page.locator(".paper").evaluate("e => getComputedStyle(e).colorScheme") == "light"
    elif name == "Надписи":
        assert css(".caption", "color") == "rgb(51, 51, 51)"
    elif name == "Флажки":
        assert css(".check", "color", "::before") == "rgb(0, 150, 70)"
        assert css(".check", "content", "::before") == '""'
        assert css(".switcher", "width", "::before") == "34px"
        assert css(".switcher", "height", "::before") == "20px"
    elif name == "Переключатели":
        assert "rgb(0, 150, 70)" in css(".radio", "backgroundImage", "::before")
        assert css(".radio + .radio", "backgroundImage", "::before") == "none"
        assert css(".options", "rowGap") == "9px"
    elif name == "Кнопки":
        assert css(".primary", "fontSize") == "13px"
        assert css(".primary", "borderColor") == "rgb(170, 150, 0)"
        assert css(".usualButton", "borderTopColor") == "rgb(178, 178, 178)"
        assert "rgb(255, 232, 60)" in css(".primary", "backgroundImage")
        assert css(".usualButton", "paddingLeft") == "13.5px"
    elif name == "ПоведениеГрупп":
        assert css(".sectionToggle", "fontSize") == "16px"
        assert css(".sectionToggle", "textDecorationLine") == "none"
        assert css(".sectionToggle", "transform", "::before") != "none"
    elif name == "СтраницыСверху":
        assert css(".sheet", "borderColor") == "rgb(179, 179, 179)"
    elif name == "ГруппыКолонок":
        assert css("th", "textAlign") == "left"
    elif name == "ШиринаКолонок":
        assert css("th", "verticalAlign") == "top"
        assert css("th", "borderRightColor") == "rgb(204, 204, 204)"
        assert css("th", "backgroundColor") == "rgb(242, 242, 242)"


# light85.json: [x, y, width, height] from results.csv, relative to the top left of the content.
# Omit clipped boxes, suspect rows, dimensions set by text or vertical stretch and the adaptive narrow row.
# The positions of the left titles, button gaps and the table lines are tested separately.
MODERN_BOXES = """names => {
    const pane = document.querySelector(".paper"), {left, top} = (%s)();
    return names.map(name => {
        const el = pane.querySelector('[data-control="' + name + '"]');
        const body = el.querySelector(":scope>.input,:scope>.inputLine>.input,:scope>.cells") || el;
        const {left:x, top:y, width, height} = body.getBoundingClientRect();
        if (!el.matches(".check")) return [x-left,y-top,width,height];
        const mark = getComputedStyle(el, "::before");
        const w = parseFloat(mark.width), h = parseFloat(mark.height);
        return [x-left+(mark.order==="1" ? width-w : 0), y-top+(height-h)/2,w,h];
    });
}""".replace("%s", CORNER)


def compare_modern(page, report=print):
    expected = json.loads(Path(__file__).with_name("light85.json").read_text("utf-8"))
    errors = []
    cases = modern_forms()
    for name, sizes in expected.items():
        children, values, options = cases[name]
        for size, room in (("wide", 1704), ("narrow", 804)):
            wanted = {**sizes.get("both", {}), **sizes.get(size, {})}
            if not wanted:
                continue
            show(page, name, children, values, room, "light", **options)
            rows = page.evaluate(MODERN_BOXES, list(wanted))
            for (key, want), got in zip(wanted.items(), rows, strict=True):
                error = max(abs(v - w) for v, w in zip(got, want, strict=True) if w is not None)
                errors.append(error)
                if error > 1:
                    report(name, size, key, got, want)
    return errors


SAMPLES = json.loads(Path(__file__).with_name("form_samples.json").read_text("utf-8"))


def sample_form(sample):
    """Items hold [kind, name, properties, *children]. Types use the same notation as show()."""
    types = {}

    def build(row):
        kind, key, props, *kids = row
        values = dict(props)
        if "type" in values:
            types[key] = values.pop("type")
        children = [build(kid) for kid in kids]
        if kind == "Table":
            return table(key, *children, **values)
        return item(kind, key, *children, **values)

    options = {"ScaleVariant": sample.get("scale", "Normal")}
    if "ChildrenAlign" in sample:
        options["ChildrenAlign"] = sample["ChildrenAlign"]
    if "bar" in sample:
        options.update(CommandBarLocation="Auto", barRef="bar", bar=[build(x) for x in sample["bar"]], autofill=False)
    return [build(row) for row in sample["items"]], types, options


SAMPLE_BOXES = """([keys, height]) => {
    const pane = document.querySelector(".paper");
    const style = getComputedStyle(pane);
    const edge = (%s)().top - pane.getBoundingClientRect().y + parseFloat(style.paddingBottom) + 1;
    pane.parentElement.style.cssText = "padding:0;height:" + (height + edge) + "px";
    pane.fitPages();
    const {left,top} = (%s)();
    return keys.map(key => {
        const el = pane.querySelector('[data-control="' + key + '"]');
        if (!el) throw Error("Missing control " + key);
        if (el.matches("th")) {
            const mark = el.previousElementSibling?.matches(".rowMark");
            const width = el.getBoundingClientRect().width || el.closest("table").querySelectorAll("col")[el.cellIndex]?.getBoundingClientRect().width;
            return [(width || 0) + (mark ? parseFloat(style.getPropertyValue("--select-width")) : 0)];
        }
        const body = el.querySelector(":scope>.input,:scope>.inputLine>.input,:scope>.cells") || el;
        const {x,y,width,height} = body.getBoundingClientRect();
        if (el.matches(".check")) {
            const mark = getComputedStyle(el, "::before"), w = parseFloat(mark.width), h = parseFloat(mark.height);
            return [x-left+(mark.order==="1" ? width-w : 0),y-top+(height-h)/2,w,h];
        }
        if (el.matches(".valueTitle")) {
            const inset = parseFloat(style.getPropertyValue("--label-gap")) + parseFloat(getComputedStyle(el).getPropertyValue("--label"));
            return [x-left+inset,y-top,width-inset,height];
        }
        if (el.matches(".valueAbove")) return [x-left,y-top+height-24,width,24];
        return [x-left,y-top,width,height];
    });
}""".replace("%s", CORNER)


def compare_samples(page, look, report=None, capture=None):
    """Body rectangles from the two window sizes. A single number is the width of one column.
    A table partly covered by cells in 8.5 has only a reliable bottom edge (null y).
    Omit clipped controls, unreliable captions, the 8.5 settings form and incomplete table backgrounds.
    """
    errors = {}
    width, height = (1767, 886) if look == "taxi" else (1704, 804)
    for name, sample in SAMPLES.items():
        children, types, options = sample_form(sample)
        for size, room, high in (("wide", width, height), ("narrow", width - 900, height - 360)):
            show(page, name, children, types, room, look, **options)
            wanted = sample[look][size]
            actual = page.evaluate(SAMPLE_BOXES, [list(wanted), high])
            if capture:
                capture(page, name, size)
            # Compare neighbours on the same line so rounding the letters cannot shift every later column.
            before = {}
            for (key, target), got in zip(wanted.items(), actual, strict=True):
                want = list(target)
                if len(want) == 4:
                    if want[1] is None:
                        got[3] += got[1]
                    else:
                        previous, start = before.get(want[1], (0, 0))
                        before[want[1]] = got[0], want[0]
                        got[0] -= previous
                        want[0] -= start
                error = max(abs(a - b) for a, b in zip(got, want, strict=True) if b is not None)
                errors[name, size, key] = error
                if report and error > 1:
                    report(look, name, size, key, [round(v, 1) for v in got], want)
    return errors


class MeasuredForms(unittest.TestCase):
    def test_nested_rows(self):
        grid = table("Товары", field("Товар"), bar=True, ViewStatusAddition={"ref": "Состояние"})
        report = group("Параметры", group("Начало", field("Дата")),
                       group("Право", item("RadioButtonField", "Вид", choices=["По дням", "По неделям", "По месяцам"]),
                             field("Порог")), title="Параметры отчета", Behavior="Collapsible", way="HorizontalIfPossible")
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)
            for look in ("light", "dark"):
                show(page, "Отчет", [report], room=804, look=look)
                self.assertEqual(page.locator(".input").evaluate_all("els => els.map(e => e.offsetWidth)"), [380, 380])
                for count in (3, 4):
                    fields = [field(name) for name in ("Номер", "Дата", "Статус", "Вид")[:count]]
                    header = group("Шапка", *fields, way="HorizontalIfPossible")
                    main = group("Главное", header, field("Клиент", OpenButton="true"),
                                 item("Pages", "Разделы", item("Page", "Товары и услуги", grid), item("Page", "Оплата")))
                    for side in (field("Склад"), across("Ряд", field("Склад"), field("Отдел"))):
                        order = across("Основа", main, group("Настройки", side, title="Условия отгрузки"))
                        for room in (804, 1704):
                            with self.subTest(look=look, count=count, side=side["name"], room=room):
                                show(page, "Заказ", [order], room=room, look=look)
                                self.assertEqual(page.locator(".stackGroup").count(), int(count == 4))
                                self.assertTrue(page.locator(".paper").evaluate("e => e.scrollWidth <= e.clientWidth"))
                                self.assertEqual(page.locator(".viewStatus").count(), 0)
                                if count == 4 and side["name"] == "Склад" and room == 804:
                                    boxes = page.evaluate(MODERN_BOXES, ["Номер", "Склад"])
                                    for box in boxes:
                                        self.assertAlmostEqual(box[2], 394, delta=1)
            show(page, "Панели", [grid, table("Список", field("Код"), bar=True),
                                 table("Отбор", field("Вид"), bar=True, ViewStatusLocation="Bottom")],
                 dict(Список=dict(dataType="ДинамическийСписок")), room=867)
            self.assertEqual(page.locator(".viewStatus").evaluate_all("els => els.map(e => e.parentElement.dataset.control)"),
                             ["Список", "Отбор"])
            browser.close()

    def test_field_appearance(self):
        cases = modern_forms()
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)
            for look in ("taxi", "light", "dark"):
                taxi = look == "taxi"
                items, types, _ = cases["КнопкиВПоле"]
                show(page, "Кнопки", items, types, 867, look)
                self.assertEqual(page.locator(".input>.openRef").count(), 2 if taxi else 0)
                left = page.locator(".zero").evaluate("e => e.getBoundingClientRect().x - e.parentElement.getBoundingClientRect().x")
                if taxi:
                    self.assertGreater(left, 80)
                else:
                    self.assertEqual(left, 11)
                items, types, _ = cases["ШрифтыСтиля"]
                show(page, "Шрифты", items, types, 867, look)
                large = page.locator('[data-control="НLargeTextFont"]')
                self.assertEqual(large.bounding_box()["height"], 24 if taxi else 29)
                self.assertEqual(page.locator(".input").first.evaluate("e => [e.offsetWidth, e.offsetHeight]"),
                                 [611, 34] if taxi else [451, 40])
                if taxi:
                    extra = page.locator('[data-control="НExtraLargeTextFont"]')
                    self.assertEqual(extra.evaluate("e => [e.offsetHeight, getComputedStyle(e).fontSize]"), [29, "24px"])
                numbers = dict(Left=10, Center=10, Right=10)
                show(page, "Числа", [field(key, HorizontalAlign=key) for key in numbers], numbers, 867, look)
                left, center, right = page.locator(".zero").evaluate_all(
                    "els => els.map(e => e.getBoundingClientRect().x - e.parentElement.getBoundingClientRect().x)")
                self.assertLess(left, center)
                self.assertLess(center, right)
            show(page, "Надписи", cases["Надписи"][0], room=867)
            self.assertEqual(page.locator(".caption").nth(1).bounding_box()["height"], 66)
            show(page, "Стили", [item("LabelDecoration", "Текст", title="Первая вторая", Width="6", font={"style": "NormalTextFont"}),
                                  field("Открыть", OpenButton="true", font={"style": "LargeTextFont"})], room=867)
            self.assertEqual(page.locator(".caption").bounding_box()["height"], 34)
            center = page.locator(".openRef").evaluate("""e => {
                const top = part => parseFloat(getComputedStyle(e, part).top);
                return (top("::before") + top("::after") + 6 - e.clientHeight) / 2;
            }""")
            self.assertAlmostEqual(center, 0, delta=0.5)
            tree = table("Дерево", field("Группа"), Representation="Tree", Width="30", HorizontalStretch="false")
            show(page, "Остатки", [tree], room=867)
            self.assertEqual(page.locator("th").bounding_box()["width"], 298)
            tree["children"][0].update(Width="50", HorizontalStretch="false")
            show(page, "Остатки", [tree], room=867)
            self.assertTrue(page.locator(".cells").evaluate("e => e.scrollWidth > e.clientWidth"))
            browser.close()

    def test_samples(self):
        self.assertEqual(len(SAMPLES), 60)
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            for look in ("taxi", "light"):
                page = browser.new_page(viewport={"width": 1900, "height": 1100})
                preview(page)
                errors = compare_samples(page, look)
                share(look + " 60", list(errors.values()))
                share(look + " 5", [e for (name, _, _), e in errors.items() if name.startswith("Типов")])
                for size in ("wide", "narrow"):
                    if look == "taxi":
                        for name in ("ДлинаСтроки", "ШиринаИРастягивание"):
                            for key in SAMPLES[name][look][size]:
                                self.assertLessEqual(errors[name, size, key], 1)
                    for key in ("С5", "С20", "С50", "Ч5"):
                        self.assertLessEqual(errors["КолонкиПоТипу", size, key], 1)
                name = "ВысотаПоровну" if look == "taxi" else "ВысотаСвободно"
                for key in ("М1", "М2", "Строки"):
                    self.assertLessEqual(errors[name, "wide", key], 1)
                self.assertLessEqual(errors["ВысотаРастянуть", "wide", "Предел"], 1)
                self.assertLessEqual(errors["ВысотаСтраниц", "wide", "Т"], 1)
                for key in ("Товар", "Остаток", "ПКоличество"):
                    self.assertLessEqual(errors["ТиповойПодбор", "wide", key], 1)
                if look == "light":
                    for name, keys in (
                        ("ТиповойДокумент", ("Дата", "Контрагент", "Организация")),
                        ("РядСПолем", ("Ф2", "Ф4")),
                        ("СтрокиСЗаголовками", ("А1", "А2", "Б1", "Б2", "В2")),
                        ("КомпактГруппы", ("ПолеNone", "ПолеStrongSeparation", "ВОткрытой", "Ниже")),
                        ("КомпактПоля", ("М2", "М4", "Авто", "Ш10")),
                        ("КомпактСтраницы", ("Открытие", "Регулирование")),
                        ("ДругиеОтображения", ("ПолеGroupBox", "ПолеLine", "ПолеMargin")),
                    ):
                        for key in keys:
                            with self.subTest(name=name, key=key):
                                self.assertLessEqual(errors[name, "wide", key], 1)
                    self.assertLessEqual(errors["ТиповойДокумент", "narrow", "Дата"], 1)
                page.close()
            browser.close()


class Taxi(unittest.TestCase):
    def test_column_types(self):
        sys.path.insert(0, str(WEB.parent))
        from metadata import Dump

        xml = b"""<Form><ChildItems><Table name="Rows"><ChildItems>
          <InputField name="Qty"><DataPath>Rows.Qty</DataPath></InputField>
          <InputField name="Date"><DataPath>Rows.Date</DataPath></InputField>
          <InputField name="Name"><DataPath>Rows.Name</DataPath><AutoWidthInTable>ByData</AutoWidthInTable></InputField>
          <InputField name="Mixed"><DataPath>Rows.Mixed</DataPath></InputField>
        </ChildItems></Table></ChildItems><Attributes><Attribute name="Rows"><Columns>
          <Column name="Name"><Type><Type>xs:string</Type><StringQualifiers><Length>9</Length></StringQualifiers></Type></Column>
          <Column name="Mixed"><Type><Type>cfg:CatalogRef.Goods</Type><Type>xs:string</Type>
          <StringQualifiers><Length>9</Length></StringQualifiers></Type></Column>
          <Column name="Qty"><Type><Type>xs:decimal</Type><NumberQualifiers><Digits>10</Digits>
          <FractionDigits>2</FractionDigits></NumberQualifiers></Type></Column>
          <Column name="Date"><Type><Type>xs:dateTime</Type><DateQualifiers>
          <DateFractions>Date</DateFractions></DateQualifiers></Type></Column>
        </Columns></Attribute></Attributes></Form>"""
        with TemporaryDirectory() as root:
            layout = Dump(Path(root)).form("Form.xml", xml)
        self.assertEqual(layout["columnTypes"], {
            "Rows.Qty": {"digits": 10}, "Rows.Date": {"dataType": "Дата"}, "Rows.Name": {"length": 9}})
        self.assertEqual(layout["children"][0]["children"][2]["AutoWidthInTable"], "ByData")

    def test_preview(self):
        errors = []
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1800, "height": 1060})
            preview(page)
            for name, children in forms():
                show(page, name, children)
                with self.subTest(form=name):
                    check_styles(page, name)
                actual = page.evaluate(MEASURE, name)
                for i, (got, want) in enumerate(zip(actual, EXPECTED[name], strict=True)):
                    error = max(abs(a - b) for a, b in zip(got, want, strict=True))
                    errors.append(error)
                    if error > 1:
                        print(name, i, got, "expected", want)
            group_buttons = group("Закрытая", button("Да"), button("Продолжить"), title="Выбор", Behavior="Collapsible")
            show(page, "Выбор", [group_buttons])
            page.locator(".sectionToggle").click()
            widths = page.locator(".usualButton").evaluate_all("items => items.map(e => e.offsetWidth)")
            self.assertEqual(widths[0], widths[1])
            self.assertGreater(widths[0], 0)
            browser.close()
        share("Taxi", errors)
        self.assertLessEqual(max(errors), 1)

    def test_columns(self):
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)
            errors = compare_columns(page)
            share("Columns", errors)
            # The comparison notices contents that moved as a whole, also in a form with one vertical place.
            moved = page.add_style_tag(content=".paper>:not(.formHead) {position:relative;top:5px}")
            self.assertGreater(min(compare_columns(page, lambda *_: None, placed=True)), 3)
            moved.evaluate("e => e.remove()")

            def boxes(selector):
                return [item.bounding_box() for item in page.locator(".paper " + selector).all()]

            known = {name: children for name, children, _ in column_forms()}
            # An isolated caption can be wider than 300. A much shorter neighbour triggers wrapping.
            longest = known["ШиринаЗаголовков"][2]
            show(page, "Один", [longest], room=1767)
            self.assertGreater(boxes(".fieldLabel")[0]["width"], 300)
            self.assertLess(boxes(".fieldLabel")[0]["height"], 25)
            items, types, options = sample_form(SAMPLES["ПределЗаголовка"])
            show(page, "Заголовки по отдельности", items, types, 1767, **options)
            labels = boxes(".fieldLabel")
            self.assertGreater(labels[-1]["width"], 1000)
            self.assertLess(labels[0]["width"], 200)
            show(page, "Заголовки", known["ШиринаЗаголовков"], room=867)
            titles, inputs = boxes(".fieldLabel"), boxes(".input")
            self.assertEqual([round(box["height"] / 16) for box in titles], [1, 1, 2, 2])
            self.assertEqual({box["x"] for box in inputs}, {inputs[0]["x"]})
            self.assertTrue(270 < inputs[0]["x"] - titles[0]["x"] <= 304, inputs[0])
            known = dict(forms())
            show(page, "Ряды", known["ПоложениеПодчиненных"], room=1767)
            rows, buttons = boxes(".horizontal"), boxes(".cmd")
            for i, side in enumerate(("left", "center", "right")):
                first, last = buttons[2 * i], buttons[2 * i + 1]
                before, after = first["x"] - rows[i]["x"], rows[i]["x"] + rows[i]["width"] - last["x"] - last["width"]
                with self.subTest(align=side):
                    self.assertLessEqual(abs({"left": before, "center": before - after, "right": after}[side]), 1)
            # The background of a group ends 5 px after its field.
            show(page, "Фон", [group("СФоном", field("ВФоне"), BackColor="style:ToolTipBackColor")], room=1767)
            tinted, inner = boxes(".tinted")[0], boxes(".input")[0]
            self.assertLessEqual(abs(tinted["x"] + tinted["width"] - inner["x"] - inner["width"] - 5), 1)
            show(page, "Подвал", known["ТаблицаСПодвалом"], room=867)
            self.assertEqual(page.locator("tfoot td").all_inner_texts(), ["Итого", "12", "", ""])
            foot, cells = boxes("tfoot tr")[0], boxes(".cells")[0]
            self.assertEqual(foot["height"], 31)
            self.assertLessEqual(abs(foot["y"] + foot["height"] + 1 - cells["y"] - cells["height"]), 1)
            show(page, "Варианты", known["Переключатели"], room=867)
            titles, options = boxes(".fieldLabel"), boxes(".options")
            self.assertEqual(options[0]["y"] - titles[0]["y"], 20)
            self.assertGreater(options[1]["x"], titles[1]["x"] + titles[1]["width"])
            self.assertEqual(options[1]["x"], options[2]["x"])
            # A table takes the room that the fields beside it leave.
            show(page, "Таблица рядом", [across("Ряд", group("Поля", field("Имя")), group("Таблица", table("Строки", field("А"))))],
                 room=1767)
            row, inputs, cells = boxes(".horizontal")[0], boxes(".input"), boxes(".cells")[0]
            self.assertEqual(inputs[0]["width"], 411)
            self.assertLessEqual(abs(cells["x"] + cells["width"] - row["x"] - row["width"]), 1)
            self.assertGreater(cells["width"], 1000)
            # Commands that went to the menu come back when the preview becomes wider.
            bar = [button("Команда" + str(i), Type="CommandBarButton") for i in range(9)]
            for look in ("taxi", "light", "dark"):
                show(page, "Панель", [field("Имя")], room=500, look=look, CommandBarLocation="Auto", barRef="bar", bar=bar, autofill=True)
                line = page.locator(".autoFormBar")
                self.assertGreater(line.locator(".moreCommands .cmd[data-control]").count(), 0)
                page.locator(".paper").evaluate("e => {e.style.width = '1800px'; e.fitPages();}")
                self.assertEqual(line.locator(":scope > .cmd[data-control]").all_inner_texts(), [b["name"] for b in bar])
            # Columns that must not stretch keep their width, the others share the room.
            show(page, "Колонки", [table("Строки", field("А", Width="20"), field("Б", Width="8", HorizontalStretch="false"),
                                         field("В", Width="20"))], room=1767)
            widths = [box["width"] for box in boxes("th")]
            self.assertEqual(widths[1], 97)
            self.assertAlmostEqual(widths[0], widths[2] * 237 / 217, delta=1)
            self.assertAlmostEqual(sum(widths), 1765, delta=1)
            # "КолонкиПоТипу". Compare each width independently, without adding up font errors.
            types = {"А": "s5", "Б": "s20", "В": "s50", "Г": 5, "Д": 15, "Е": "date"}
            grid = table("Строки", *(field(key) for key in types), item("CheckBoxField", "Ж"))
            for look, expected in (("taxi", [88, 424, 812, 89, 189, 129, 34]), ("light", [120, 240, 240, 108, 130, 160, 60])):
                show(page, "КолонкиПоТипу", [grid], types, 1767 if look == "taxi" else 1704, look)
                widths = [box["width"] for box in boxes("th")]
                if look == "light":
                    widths[0] += boxes(".rowMark")[0]["width"]
                for actual, target in zip(widths, expected, strict=True):
                    self.assertAlmostEqual(actual, target, delta=1)
            grid = table("Строки", *(field(str(i), Width="17") for i in range(9)))
            show(page, "КолонкиМного", [grid], room=867)
            self.assertAlmostEqual(boxes("th")[1]["width"], 187 * .75, delta=1)
            self.assertTrue(page.locator(".cells").evaluate("e => e.scrollWidth > e.clientWidth"))
            browser.close()
        # Up to 1 px comes from the rounding of the letters here and as much from the measured pictures.
        self.assertLessEqual(max(errors), 2)

    def test_field_widths(self):
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)

            def widths():
                return page.locator(".input").evaluate_all("items => items.map(el => el.offsetWidth)")

            lengths = {f"Д{n}": f"s{n}" for n in (6, 8, 10, 11)}
            show(page, "ДлинаСтроки", [field(key) for key in lengths], lengths, 1767)
            self.assertEqual(widths(), [71, 91, 111, 411])
            fields = [field(f"Ш{n}", Width=str(n)) for n in (5, 10, 20, 40, 60)]
            fields += [field("Мин", MinWidth="60"), field("Макс", MaxWidth="5"),
                       field("Предел", AutoMaxWidth="false", MaxWidth="28")]
            for look, limit, long, cap in (("taxi", 411, 611, 291), ("light", 451, 671, 319)):
                show(page, "ШиринаИРастягивание", fields, room=1767, look=look)
                self.assertEqual(widths(), [limit] * 4 + [long, limit, limit, cap])
                row = across("Ряд", *(field(str(n), Width=str(n), TitleLocation="None") for n in (30, 0, 10)))
                show(page, "МинимумВРяду", [row], room=765 if look == "taxi" else 804, look=look)
                expected = [278, 368, 99] if look == "taxi" else [288, 382, 102]
                for got, want in zip(widths(), expected, strict=True):
                    self.assertAlmostEqual(got, want, delta=1)
                group_row = across("Таблицы", table("Л", field("А")), table("П", field("Б")), ChildItemsWidth="LeftWide")
                show(page, "ТиповойПодбор", [group_row], room=1767 if look == "taxi" else 1704, look=look)
                left, right = [box.bounding_box()["width"] for box in page.locator(".cells").all()]
                self.assertAlmostEqual(left, right, delta=1)
                self.assertAlmostEqual(left, 879 if look == "taxi" else 844, delta=1)
            browser.close()

    def test_resize(self):
        """A form that was wider or narrower before looks like a new one."""
        def fields(*names, **options):
            return [field(n, TitleLocation="None", **options) for n in names]

        choice = item("RadioButtonField", "Вид", choices=["Первый", "Второй"], ColumnsCount="2")
        bar = item("CommandBar", "Панель", button("Заполнить"), button("Очистить"))
        picture = item("PictureDecoration", "Картинка", picture="StdPicture.Print")
        rows = across("Ряд", *fields("А", "Б"))
        cases = {
            "Beside a table": [across("Два", group("Поля", choice, bar, picture, *fields("В")), table("Строки", field("Г")))],
            "Unlimited": [across("Два", group("Поля", choice, bar, *fields("В", AutoMaxWidth="false")), *fields("Г"))],
            "One page": [item("Pages", "Страницы", item("Page", "Одна", rows))],
            "No tabs": [item("Pages", "Страницы", item("Page", "Одна", rows), item("Page", "Две"), PagesRepresentation="None")],
            "Two pages": [item("Pages", "Страницы", item("Page", "Одна", rows), item("Page", "Две", field("В")))],
            "Background": [group("Фон", rows, BackColor="#FFEAC0")],
            "Page in a row": [across("Два", item("Pages", "Страницы", item("Page", "Одна", choice, bar, *fields("А"))), *fields("Г"))],
        }
        places = """() => [...document.querySelectorAll(".paper,.paper [data-control],.paper .input")].map(e => {
            const r = e.getBoundingClientRect();
            return [r.x, r.y, r.width, r.height];
        })"""
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)
            for look in ("taxi", "light"):
                for name, children in cases.items():
                    drawn = {}
                    for room in (1700, 640):
                        show(page, name, children, room=room, look=look)
                        drawn[page.locator(".paper").evaluate("e => e.style.width")] = page.evaluate(places)
                    for width, expected in drawn.items():
                        page.locator(".paper").evaluate("(e, width) => {e.style.width = width; e.fitPages();}", width)
                        with self.subTest(name, look=look, width=width):
                            for got, want in zip(page.evaluate(places), expected, strict=True):
                                for a, b in zip(got, want, strict=True):
                                    self.assertAlmostEqual(a, b, delta=.5)
            browser.close()

    def test_edge_cases(self):
        """Parts of a row that are not fields, unusual types and the height of a form."""
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)

            def boxes(selector):
                return [box.bounding_box() for box in page.locator(".paper " + selector).all()]

            def fitted():
                """The paper did not have to grow."""
                self.assertEqual(page.locator(".paper").evaluate("e => e.style.minWidth"), "")

            bare = dict(TitleLocation="None")
            wide = field("Поле", **bare)
            with self.subTest("A table keeps a visible width"):
                show(page, "Таблица", [across("Ряд", *(field(n, Width="20", HorizontalStretch="false", **bare) for n in "АБ"),
                                              table("Строки", field("В")))], room=467)
                self.assertGreaterEqual(boxes(".grid")[0]["width"], 160)
            titles = ("Основание для оплаты и условия договора", "Основание для оплаты и условия поставки",
                      "Дополнительные сведения о покупателе", "Порядок расчётов с поставщиком товара",
                      "Получатель груза и адрес его доставки", "Сведения о договоре и сроках оплаты")
            short = field("Дата", Width="8", HorizontalStretch="false", **bare)
            with self.subTest("Fields leave room for the title of a group"):
                for title in titles:
                    show(page, "Заголовок", [across("Ряд", group("А", short, title=title), group("Б", wide))], room=600)
                    fitted()
                    self.assertLess(boxes(".legend")[0]["height"], 25, title)
            with self.subTest("Fields leave room for the tabs"):
                pages = [item("Page", n, short if n == "1" else group("Пусто" + n), title="Страница " + n) for n in "12345"]
                show(page, "Закладки", [across("Ряд", item("Pages", "Страницы", *pages), wide)], room=600)
                fitted()
                self.assertTrue(page.locator(".pagebar").evaluate("e => e.scrollWidth <= e.clientWidth"))
            with self.subTest("Tabs on the right are counted once"):
                side = item("Pages", "Страницы", item("Page", "Одна", field("А", **bare)), item("Page", "Две"),
                            PagesRepresentation="TabsOnRightHorizontal")
                show(page, "Справа", [across("Ряд", side, wide)], room=1100)
                self.assertEqual([box["width"] for box in boxes(".input")], [411, 411])
            with self.subTest("The neighbours of pages do not move with the tab"):
                pages = item("Pages", "Страницы", item("Page", "Одна", short), item("Page", "Две", field("А", **bare)))
                show(page, "Соседи", [across("Ряд", pages, table("Строки", field("Б")))], room=1200)
                before = boxes(".grid")
                page.locator(".pagebar button").last.click()
                self.assertEqual(boxes(".grid"), before)
                page.locator(".pagebar button").first.click()
                self.assertEqual(boxes(".grid"), before)
                fitted()
            with self.subTest("Stretched groups keep the width of their contents"):
                show(page, "Группы", [across("Ряд", group("А", *(field(n, **bare) for n in "12"), title="А", way="Horizontal",
                                                          HorizontalStretch="true"),
                                             group("Б", wide, title="Б", HorizontalStretch="true"))], room=1400)
                self.assertEqual([box["width"] for box in boxes(".input")], [411] * 3)
                first, second = boxes(".framed")
                self.assertLess(boxes(".input")[1]["x"] + 411, second["x"])
                self.assertAlmostEqual(second["x"] + second["width"] - first["x"], 1400, delta=1)
            limited = [field("А", HorizontalStretch="false", AutoMaxWidth="false", MaxWidth="10"),
                       field("Б", Width="20", HorizontalStretch="false", AutoMaxWidth="false", MaxWidth="10")]
            for look, width in (("taxi", 111), ("light", 121)):
                with self.subTest("MaxWidth limits a field that does not stretch", look=look):
                    show(page, "Предел", limited, room=867, look=look)
                    self.assertEqual([box["width"] for box in boxes(".input")], [width] * 2)
            with self.subTest("A composite type is not a short string"):
                types = dict(А=dict(dataType="Строка (9)", length="9"),
                             Б=dict(dataType="Строка (9), СправочникСсылка.Товары", length="9"))
                show(page, "Составной", [field("А", **bare), field("Б", **bare)], types, room=867)
                self.assertEqual([box["width"] for box in boxes(".input")], [101, 411])
            with self.subTest("TitleHeight is stronger than two lines"):
                long = "Подробное описание условий поставки товара на склад покупателя в другом городе и порядка его оплаты после приёмки по количеству и качеству"
                show(page, "Строки", [field("Имя"), field("Б", title=long, TitleHeight="3")], room=867)
                self.assertEqual(round(boxes(".fieldLabel")[1]["height"] / 16), 3)
            with self.subTest("A nested column shares the width of the table"):
                columns = item("ColumnGroup", "Группа", field("А", AutoWidthInTable="None"), field("Б"), ShowInHeader="true")
                show(page, "Колонки", [table("Строки", columns)], room=804, look="light")
                self.assertAlmostEqual(boxes("tbody tr")[0]["width"], 804, delta=1)
                self.assertAlmostEqual(sum(box["width"] for box in boxes("thead tr+tr th")) + 40, 804, delta=1)
            preview_height = "(e, height) => {e.style.height = height;}"
            with self.subTest("A table fills the height of the form"):
                page.locator("#preview").evaluate(preview_height, "600px")
                show(page, "Высота", [table("Строки", field("А"), Height="-5")], room=867, Height="30")
                paper, cells = page.locator(".paper").bounding_box(), boxes(".cells")[0]
                self.assertEqual(paper["height"], 780)
                self.assertAlmostEqual(paper["y"] + paper["height"] - cells["y"] - cells["height"], 14, delta=1)
            with self.subTest("The height of the preview does not stretch a popup group"):
                show(page, "Всплывающая", [group("Окно", group("А", field("Имя"), VerticalStretch="true"), title="Окно",
                                                 Behavior="PopUp"), field("Адрес")], room=867)
                page.locator("#preview").evaluate(preview_height, "900px")
                page.locator(".popupTrigger").click()
                self.assertLess(page.locator(".groupOverlay").evaluate("e => e.scrollHeight"), 120)
            with self.subTest("Shared rows follow a field that has grown"):
                column = group("Флажки", *(item("CheckBoxField", n) for n in "12"), United="false")
                other = group("Поля", field("Много", MultiLine="true", Height="3"), field("Одно"), United="false")
                show(page, "Строки", [across("Ряд", column, other)], room=867)
                height = page.locator(".paper").bounding_box()["height"]
                self.assertGreater(boxes(".input")[0]["height"], 500)
                for _ in range(3):
                    self.assertAlmostEqual(boxes(".check")[0]["y"], boxes(".input")[0]["y"], delta=1)
                    mark, line = boxes(".check")[1], boxes(".input")[1]
                    self.assertAlmostEqual(mark["y"] + mark["height"] / 2, line["y"] + line["height"] / 2, delta=1)
                    self.assertEqual(page.locator(".paper").bounding_box()["height"], height)
                    page.locator(".paper").evaluate("e => e.fitPages()")
                page.locator("#preview").evaluate(preview_height, "100px")
                page.locator(".paper").evaluate("e => e.fitPages()")
                self.assertEqual(boxes(".input")[0]["height"], 85)
            browser.close()

    def test_no_room(self):
        """Rows, pages and groups when the room or the visibility changes."""
        def fixed(name, *children, **options):
            return group(name, *(children or [field("Поле" + name, TitleLocation="None")]),
                         Width="40", HorizontalStretch="false", **options)

        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)

            def boxes(selector):
                return [item.bounding_box() for item in page.locator(".paper " + selector).all()]

            def resize(width):
                page.locator(".paper").evaluate("(e, width) => {e.style.width = width + 'px'; e.fitPages();}", width)

            def inside():
                """No part of the form is to the left or to the right of its edges."""
                paper, items = page.locator(".paper").bounding_box(), boxes("[data-control]")
                self.assertGreaterEqual(min(box["x"] for box in items), paper["x"])
                self.assertLessEqual(max(box["x"] + box["width"] for box in items), paper["x"] + paper["width"] + .5)

            for side in ("Center", "Right"):
                with self.subTest("The beginning of an aligned row can be reached", align=side):
                    show(page, "Ряд", [across("Ряд", *(button(n, Width="40") for n in ("Да", "Нет")), HorizontalAlign=side)], room=633)
                    self.assertEqual([box["width"] for box in boxes(".cmd")], [400, 400])
                    inside()

            flexible = dict(way="HorizontalIfPossible")
            with self.subTest("An 810 px flexible row stacks in a narrow preview"):
                show(page, "Группы", [across("Ряд", fixed("А"), fixed("Б"), **flexible)], room=600)
                first, second = boxes(".horizontal>.vertical")
                self.assertGreater(second["y"], first["y"])
                self.assertEqual(second["x"], first["x"])
                inside()
                resize(1000)
                first, second = boxes(".horizontal>.vertical")
                self.assertEqual(first["y"], second["y"])
            with self.subTest("A nested row goes into a column, the outer one stays"):
                show(page, "Вложенный", [across("Ряд", group("Слева", across("Внутри", fixed("А"), fixed("Б"), fixed("В"), fixed("Г"), **flexible)),
                                                group("Справа", field("Поле", TitleLocation="None")))], room=850)
                first, second, _, _, last = boxes(".input")
                self.assertEqual(first["x"], second["x"])
                self.assertEqual(first["y"], last["y"])
                self.assertEqual(last["width"], 411)
                inside()
            with self.subTest("A mandatory horizontal row shrinks its fields"):
                show(page, "Поля", [across("Ряд", group("А", field("Имя", TitleLocation="None")),
                                           group("Б", field("Адрес", TitleLocation="None")))], room=633)
                first, second = boxes(".input")
                self.assertEqual(first["y"], second["y"])
                self.assertLessEqual(abs(first["width"] - 311.5), 1)

            with self.subTest("A field shrinks beside a table of a fixed width"):
                show(page, "Таблица", [across("Ряд", table("Строки", field("А", Width="8"), Width="50", HorizontalStretch="false"),
                                              field("Поле", TitleLocation="None"))], room=633)
                self.assertEqual(boxes(".grid")[0]["width"], 500)
                self.assertLessEqual(abs(boxes(".field>.input")[0]["width"] - 123), 1)
                inside()
            with self.subTest("MinWidth does not change the share of a field"):
                show(page, "Наименьшая", [across("Ряд", group("А", field("Имя", TitleLocation="None", MinWidth="35")),
                                                 group("Б", field("Адрес", TitleLocation="None")))], room=633)
                first, second = boxes(".input")
                self.assertAlmostEqual(first["width"], 311.5, delta=1)
                self.assertEqual(first["width"], second["width"])
                inside()

            def tabs():
                """The heights of the frame with every page open."""
                heights = []
                for tab in page.locator(".pagebar button").all():
                    tab.click()
                    heights.append(boxes(".pages")[0]["height"])
                return heights

            two = item("Pages", "Страницы", item("Page", "Первая", field("Одно")),
                       item("Page", "Вторая", across("Ряд", *(field(n, Width="40", HorizontalStretch="false") for n in ("А", "Б")), **flexible),
                            field("В"), field("Г")))
            with self.subTest("Pages of a collapsed group"):
                show(page, "Свернутая", [group("Закрытая", two, title="Закрытая", Behavior="Collapsible")], room=1767)
                resize(1700)
                page.locator(".sectionToggle").click()
                heights = tabs()
                self.assertGreater(heights[0], 120)
                self.assertEqual(heights[0], heights[1])
            with self.subTest("Pages with a collapsed group"):
                hidden = group("Закрытая", *(field(n) for n in "АБВГ"), title="Закрытая", Behavior="Collapsible")
                show(page, "Группа", [item("Pages", "Страницы", item("Page", "Первая", hidden),
                                           item("Page", "Вторая", field("Одно")))], room=1767)
                low = tabs()
                page.locator(".pagebar button").first.click()
                page.locator(".sectionToggle").click()
                high = tabs()
                self.assertGreater(high[0], low[0] + 100)
                self.assertEqual(high[0], high[1])
                page.locator(".pagebar button").first.click()
                page.locator(".sectionToggle").click()
                self.assertEqual(tabs(), low)
            with self.subTest("Pages follow the width"):
                show(page, "Страницы", [two], room=1767)
                wide = tabs()
                resize(700)
                narrow = tabs()
                self.assertEqual(narrow[0], narrow[1])
                self.assertGreater(narrow[0], wide[0])
                resize(1700)
                self.assertEqual(tabs(), wide)

            inner = group("Внутри", field("Имя"), title="Внутри", Behavior="Collapsible")
            inner["ref"] = "Снаружи.Внутри"
            inner["children"][0]["ref"] = "Снаружи.Внутри.Имя"
            outer = group("Снаружи", inner, table("Строки", field("А")), title="Снаружи", Behavior="Collapsible")
            with self.subTest("One calculation for one change of visibility"):
                show(page, "Группы", [across("Ряд", outer, group("Рядом", field("Адрес")))], room=1767)
                page.evaluate("""() => {
                    const fit = formSizing.fitRows;
                    window.count = 0;
                    formSizing.fitRows = (...args) => {count++; fit(...args);};
                }""")

                def count(action):
                    page.evaluate("count = 0")
                    action()
                    return page.evaluate("count")

                def reveal():
                    page.locator(".paper").evaluate("e => {e.revealControl('Снаружи.Внутри.Имя');}")

                toggles = page.locator(".sectionToggle")
                self.assertGreater(boxes(".framed")[0]["width"], 1000)
                self.assertEqual(count(reveal), 0)
                self.assertEqual(count(toggles.last.click), 1)
                self.assertEqual(count(toggles.first.click), 1)
                self.assertLess(boxes(".framed")[0]["width"], 200)
                self.assertEqual(count(reveal), 1)
                self.assertGreater(boxes(".framed")[0]["width"], 1000)
                self.assertTrue(page.locator(".input").first.is_visible())

            with self.subTest("The footer of a dynamic list is above its navigation"):
                show(page, "Список", [table("Список", field("А"), Height="20", Footer="true", VerticalStretch="false")],
                     dict(Список=dict(dataType="ДинамическийСписок", main=True)), room=867)
                foot, bar, cells = boxes("tfoot tr")[0], boxes(".listNavigation")[0], boxes(".cells")[0]
                self.assertEqual(cells["height"], 603)
                self.assertLessEqual(abs(foot["y"] + foot["height"] - bar["y"]), 1)
                self.assertLessEqual(abs(bar["y"] + bar["height"] + 1 - cells["y"] - cells["height"]), 1)
            browser.close()

    def test_fallback_drop_and_resize(self):
        for look in ("taxi", "light", "dark"):
            with self.subTest(look=look):
                self.drop_and_resize(look)

    def drop_and_resize(self, look):
        column = '<UsualGroup name="{0}" id="{1}"><Group>Vertical</Group><ShowTitle>false</ShowTitle><ChildItems>{2}</ChildItems></UsualGroup>'
        item_xml = '<InputField name="{0}" id="{1}"><Title>{2}</Title></InputField>'
        controls = ('<UsualGroup name="Ряд" id="20"><Group>AlwaysHorizontal</Group><ShowTitle>false</ShowTitle><ChildItems>' +
                    column.format("Левая", 21, item_xml.format("Имя", 22, "Полное имя")) +
                    column.format("Правая", 23, item_xml.format("Город", 24, "Город")) + "</ChildItems></UsualGroup>" +
                    item_xml.format("Адрес", 25, "Адрес") + item_xml.format("Место", 26, "Место") +
                    '<UsualGroup name="Гибкий" id="27"><Group>HorizontalIfPossible</Group><ShowTitle>false</ShowTitle><ChildItems>' +
                    "".join(f'<InputField name="{key}" id="{i}"><Width>72</Width><HorizontalStretch>false</HorizontalStretch></InputField>'
                            for i, key in enumerate(("Верх", "Низ"), 28)) + "</ChildItems></UsualGroup>")
        commands = "".join(f'<Button name="Команда{i}" id="{40 + i}"><Title>Команда {i}</Title></Button>' for i in range(8))
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "Проект"
            data = project(root, controls)
            form = root / data["path"] / "Ext/Form.xml"
            form.write_text(form.read_text("utf-8-sig").replace("<Autofill>false</Autofill><ChildItems>",
                                                                 "<ChildItems>" + commands), "utf-8")
            with reader(root) as url, sync_playwright() as tools:
                browser = tools.chromium.launch(ignore_default_args=["--hide-scrollbars"])
                page = browser.new_page(viewport={"width": 1900, "height": 1000})
                # Exercise the built-in fitRows renderer when the external bundle fails to load.
                page.route("**/formCore/core.min.js", lambda route: route.abort())
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")

                def element(name):
                    return page.locator(f'#preview [data-control][title^="{name}"]')

                def children(parent, names):
                    page.wait_for_function("""([parent, names]) => {
                        const id = active.doc.nodes.find(n => n.name === parent)?.id;
                        return !active.previewing && JSON.stringify(ordered(active, active.doc.nodes, "id")
                            .filter(n => n.parent === id && n.orderGroup).map(n => n.name)) === JSON.stringify(names);
                    }""", arg=[parent, names], timeout=10000)

                expect(element("Город")).to_be_visible()
                page.select_option("#formLook", look)
                title = element("Имя").locator(".fieldLabel")
                bottom = {"x": 5, "y": title.bounding_box()["height"] - 2}
                if look != "taxi":
                    # The title on top is the upper half of the field: before it, also at the lower edge of the title.
                    element("Адрес").drag_to(title, target_position=bottom)
                    children("Левая", ["Адрес", "Имя"])
                    title = element("Имя").locator(".input")
                # The lower half of a field: after it.
                element("Адрес").drag_to(title, target_position=bottom)
                children("Левая", ["Имя", "Адрес"])
                # The room to the right of the last column belongs to the row.
                row = element("Ряд").bounding_box()
                last = element("Правая").bounding_box()
                self.assertGreater(row["x"] + row["width"], last["x"] + last["width"] + 20)
                element("Место").drag_to(element("Ряд"), target_position={"x": row["width"] - 5, "y": row["height"] / 2})
                children("Ряд", ["Левая", "Правая", "Место"])
                widths = """([expected, limit]) => {
                    const all = [...document.querySelectorAll("#preview .boundedField>.input")].map(e => e.offsetWidth);
                    return all.length === 4 && all.every(w => Math.abs(w - all[0]) <= 1) && (all[0] < limit) === expected;
                }"""
                limit = 411 if look == "taxi" else 451
                # В 8.5 заголовок делит строку с командами. Сначала даём панели всю ширину большого предпросмотра.
                if look != "taxi":
                    panels = page.viewport_size["width"] - page.locator("#preview").bounding_box()["width"]
                    page.set_viewport_size({"width": round(1700 + panels), "height": page.viewport_size["height"]})
                    page.wait_for_function(widths, arg=[False, limit], timeout=5000)
                # The command that is selected goes to the menu and stays in sight.
                command = element("Команда7")
                command.click()
                menu = page.locator("#preview .autoFormBar>.moreCommands")
                expect(menu.locator('[title^="Команда7"]')).to_have_count(0)
                page.evaluate("document.querySelector('#preview').style.width = '760px'")
                page.wait_for_function(widths, arg=[True, limit], timeout=5000)
                expect(menu.locator('[title^="Команда7"]')).to_be_visible()
                # The elements of a stacked row are dropped by the vertical place.
                element("Адрес").locator(".input").click()
                low = element("Низ")
                box = low.bounding_box()
                self.assertGreater(box["y"], element("Верх").bounding_box()["y"])
                place = {"x": 10, "y": box["height"] - 3}
                element("Верх").hover()
                page.mouse.down()
                low.hover(position=place)
                low.hover(position=place)
                self.assertEqual(low.get_attribute("data-form-drop"), "after")
                page.mouse.up()
                children("Гибкий", ["Низ", "Верх"])
                page.evaluate("document.querySelector('#preview').style.width = '1700px'")
                page.wait_for_function(widths, arg=[False, limit], timeout=5000)
                expect(menu.locator('[title^="Команда7"]')).to_have_count(0)
                # One calculation for one change, also when it brings a scroll bar, and the selection does not need another.
                counted = page.evaluate("""async () => {
                    const preview = document.getElementById("preview"), fit = formSizing.fitRows;
                    const frame = () => new Promise(done => requestAnimationFrame(() => setTimeout(done, 0)));
                    const runs = [];
                    for (const menu of preview.querySelectorAll("details[open]")) menu.open = false;
                    preview.querySelector(".field").style.minWidth = "900px";
                    let count = 0, marked = 0;
                    formSizing.fitRows = (...args) => {
                        count++;
                        marked += preview.querySelectorAll(".controlSelected").length;
                        return fit(...args);
                    };
                    for (const width of ["500px", "1700px", "500px"]) {
                        count = 0;
                        preview.style.width = width;
                        // Wait for the deferred fit, then check for duplicate work on the next frames.
                        const deadline = performance.now() + 3000;
                        while (!count && performance.now() < deadline) await frame();
                        for (let i = 0; i < 4; i++) await frame();
                        runs.push(count);
                    }
                    count = marked = 0;
                    // The failed bundle load was checked above. Measure only the fallback pass,
                    // without waiting for a second asynchronous network error within four frames.
                    paintFallbackForm(active, false);
                    for (let i = 0; i < 4; i++) await frame();
                    formSizing.fitRows = fit;
                    return [runs, count, marked];
                }""")
                self.assertEqual(counted, [[1, 1, 1], 1, 1])
                browser.close()


class Interface85(unittest.TestCase):
    def test_auto(self):
        sys.path.insert(0, str(WEB.parent))
        import metadata
        from extension_borrow import form_stamp
        from metadata import Dump

        with TemporaryDirectory() as temp:
            root = Path(temp)
            main = Dump(root)
            other = root / "Расширение"
            other.mkdir()
            extension = Dump(other)
            extension.base_dump = main
            rel = "CommonForms/Окно/Ext/Form.xml"
            times = iter(range(10**18, 2 * 10**18, 10**9))

            def look(mode, form="Any", version="DontUse", theme="Dark", dump=main):
                write(root, "Configuration.xml", descriptor("Configuration", "Учёт", properties=(
                    f"<CompatibilityMode>{version}</CompatibilityMode>"
                    f"<InterfaceCompatibilityMode>{mode}</InterfaceCompatibilityMode>"
                    f"<ClientApplicationTheme>{theme}</ClientApplicationTheme>")))
                # Two writes in a row can get the same time.
                time = next(times)
                os.utime(root / "Configuration.xml", ns=(time, time))
                write(dump.root, "CommonForms/Окно.xml", descriptor("CommonForm", "Окно", properties=(
                    f"<UseInInterfaceCompatibilityMode>{form}</UseInInterfaceCompatibilityMode>")))
                return dump.preview_interface(rel)

            self.assertEqual(main.preview_interface(rel), "taxi")
            for version in ("Version8_1", "Version8_2_16", "Version8_3_6", "", "Unknown"):
                self.assertEqual(look("Version8_5", version=version), "taxi")
            self.assertEqual(look("Version8_5", "Taxi", "Version8_3_7"), "dark")
            self.assertEqual(look("Version8_5", theme="Auto"), "light")
            self.assertEqual(look("Version8_5", theme="Light"), "light")
            self.assertEqual(look("Version8_5EnableTaxi"), "light")
            self.assertEqual(look("Version8_5EnableTaxi", "Taxi"), "taxi")
            self.assertEqual(look("TaxiEnableVersion8_5"), "taxi")
            self.assertEqual(look("TaxiEnableVersion8_5", "Version85"), "light")
            write(other, "CommonForms/Окно.xml", descriptor("CommonForm", "Окно", properties=(
                "<ObjectBelonging>Adopted</ObjectBelonging>")))
            self.assertEqual(extension.preview_interface(rel), "light")
            write(other, "CommonForms/Окно.xml", descriptor("CommonForm", "Окно"))
            self.assertEqual(extension.preview_interface(rel), "taxi")
            for mode in ("Taxi", "TaxiEnableVersion8_2", "Unknown", ""):
                self.assertEqual(look(mode, "Version85"), "taxi")
            for mode in ("Version8_2", "Version8_2EnableTaxi"):
                self.assertEqual(look(mode), "legacy")
            self.assertEqual(look("Version8_5", dump=extension), "dark")
            # An unchanged configuration is read once for all its forms and extensions, but not for another project.
            with patch("metadata.xml", wraps=metadata.xml) as read:
                self.assertEqual([main.preview_interface(rel), extension.preview_interface(rel)], ["dark", "dark"])
                read.assert_not_called()
                self.assertEqual(look("Version8_5", theme="Auto"), "light")
                read.assert_called_once()
                self.assertEqual(Dump(other).preview_interface(rel), "taxi")
            # Without a native watcher the open forms are updated by their stamps.
            before = form_stamp(main, rel), form_stamp(extension, rel)
            write(root, "Configuration.xml", descriptor("Configuration", "Другая"))
            self.assertNotEqual(form_stamp(main, rel), before[0])
            self.assertNotEqual(form_stamp(extension, rel), before[1])
            self.assertEqual(Dump(root, external="Документ.xml").preview_interface(rel), "taxi")
            self.assertEqual(main.form(rel, b"<Form><ScaleVariant>Compact</ScaleVariant></Form>")["ScaleVariant"], "Compact")

    def test_saved_choice(self):
        sys.path.insert(0, str(WEB.parent))
        import ide_settings

        with TemporaryDirectory() as temp:
            workspace = SimpleNamespace(file=Path(temp).resolve() / "workspace.json")
            file = workspace.file.with_name("formLook.json")
            ide_settings.save_form_look(workspace, "dark")
            self.assertIn(b'data-form-look="dark"', ide_settings.page(workspace, b"<html >"))
            for text in ("", "{", "[]", '{"formLook": ["dark"]}', '{"formLook": "light86"}'):
                file.write_text(text, "utf-8")
                self.assertNotIn(b"data-form-look", ide_settings.page(workspace, b"<html >"))
                self.assertEqual(file.read_text("utf-8"), text)
            with self.assertRaises(ValueError):
                ide_settings.save_form_look(workspace, "light86")

    def test_preview(self):
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1900, "height": 1060})
            preview(page)
            errors = compare_modern(page)
            share("8.5", errors)
            cases = modern_forms()
            for look in ("light", "dark"):
                with self.subTest(look=look):
                    self.check_styles(page, cases, look)
            browser.close()
        self.assertLessEqual(max(errors), 1)

    def check_styles(self, page, cases, look):
        def draw(name):
            children, types, options = cases[name]
            show(page, name, children, types, 804, look, **options)

        def style(selector, key, pseudo=None):
            return page.locator(selector).first.evaluate("(e,a) => getComputedStyle(e,a[1])[a[0]]", [key, pseudo])

        dark = look == "dark"
        background = "rgb(26, 26, 26)" if dark else "rgb(255, 255, 255)"
        surface = "rgb(64, 64, 64)" if dark else "rgb(242, 242, 242)"
        text = "rgb(237, 237, 242)" if dark else "rgb(28, 28, 31)"
        title = "rgb(184, 184, 191)" if dark else "rgb(77, 77, 84)"
        primary = "rgb(255, 228, 51)" if dark else "rgb(255, 221, 0)"
        draw("ЦветаСтиля")
        self.assertEqual(style(".paper", "colorScheme"), look)
        self.assertEqual(style(".caption", "backgroundColor"), background)
        self.assertEqual(style(".caption", "color"), text)
        self.assertEqual(style(".fieldLabel", "color"), title)
        self.assertEqual(style(".caption+.caption", "backgroundColor"), surface)
        self.assertEqual(style(".tinted", "backgroundColor"), "rgb(38, 34, 14)" if dark else "rgb(255, 253, 242)")
        self.assertEqual(page.evaluate('oneCColors.css("style:FormBackColor")'), "#FCFAEB")
        paint = dict(BackColor="#010203", TextColor="#040506", BorderColor="#070809", font={"height": "23"})
        show(page, "Оформление", [field("Имя", **paint), button("Далее", **paint)], room=804, look=look)
        self.assertEqual(style(".input", "backgroundColor"), background)
        self.assertEqual(style(".input", "borderTopColor"), "rgb(7, 8, 9)")
        self.assertEqual(style(".input", "color"), title)
        self.assertEqual(style(".cmd", "backgroundColor"), "rgb(1, 2, 3)")
        self.assertEqual(style(".cmd", "color"), text)
        self.assertEqual(style(".cmd", "fontSize"), "16px")
        draw("Картинки")
        self.assertEqual(style(".picture", "width"), "24px")
        self.assertEqual(style(".fitPicture svg", "width"), "110px")
        self.assertEqual(style(".fitPicture svg", "height"), "120px")
        draw("КнопкиВПоле")
        self.assertEqual(style(".readonly", "backgroundColor"), surface)
        self.assertEqual(page.locator(".inputLine>.spin").count(), 2)
        self.assertEqual(page.locator(".inputLine>.openRef").count(), 2)
        draw("ПоложениеЗаголовков")
        self.assertEqual(page.locator(".fieldLabel").all_inner_texts(),
                         ["Заголовок Auto", "Заголовок Left:", "Заголовок Top", "Заголовок Right", "Заголовок Bottom"])
        self.assertEqual(style(".field:has(>.aligned)", "columnGap"), "7px")
        draw("Флажки")
        self.assertEqual(style(".check", "columnGap"), "8px")
        self.assertEqual(style(".check", "borderColor", "::before"), "rgb(90, 166, 249)" if dark else "rgb(39, 139, 249)")
        draw("Переключатели")
        self.assertEqual(style(".options", "height"), "104px")
        self.assertEqual(style(".tumbler", "height"), "40px")
        draw("Кнопки")
        self.assertEqual(style(".primary", "backgroundColor"), primary)
        self.assertEqual(style(".usualButton", "backgroundColor"), "rgb(87, 87, 87)" if dark else "rgb(219, 219, 219)")
        self.assertLess(page.locator('[data-control="Ок"]').bounding_box()["width"],
                        page.locator(".primary").bounding_box()["width"])
        show(page, "Справка", [field("Имя"), item("CalendarField", "Дни")], room=804, look=look,
             CommandBarLocation="Auto", barRef="bar", autofill=False,
             bar=[button("Помощь", Type="CommandBarButton", CommandName="Form.StandardCommand.Help", cmd="Help")])
        self.assertEqual(style(".moreCommands+.cmd", "color"), text)
        weekend = "rgb(255, 128, 128)" if dark else "rgb(196, 61, 38)"
        self.assertEqual(style(".month>:nth-child(8)", "color"), weekend)
        draw("ПанельФормы")
        self.assertEqual(style(".formHead .primary", "backgroundColor"), surface)
        self.assertEqual(style(".formHead .buttonGroup", "gap"), "8px")
        self.assertEqual(page.locator(".formHead .commandbar").get_attribute("data-control"), "Панель")
        draw("ВидыСтраниц")
        self.assertIn(primary, style(".sideTabs .current", "boxShadow"))
        page.locator(".sideTabs .pagebar button").nth(1).press("Enter")
        expect(page.locator('[data-control="ПолеБTabsOnLeftHorizontal"]')).to_be_visible()
        draw("ПоведениеГрупп")
        page.locator(".sectionToggle").first.press("Space")
        expect(page.locator('[data-control="ВОткрытой"]')).to_be_hidden()
        draw("ТаблицаСПодвалом")
        self.assertEqual(style(".cells", "borderTopWidth"), "0px")
        self.assertEqual(style(".rowMark", "width", "::before"), "20px")
        self.assertEqual(style("th", "height"), "42px")
        self.assertEqual(style("tfoot td", "height"), "42px")
        self.assertEqual(style(".cells .switcher", "width", "::before"), "34px")
        draw("ВысотаТаблиц")
        self.assertEqual(style(".grid>.commandbar", "height"), "53px")
        self.assertEqual(style(".grid .moveArrow svg", "width"), "20px")
        self.assertEqual(style(".grid .compact .cmd", "backgroundColor"), "rgba(0, 0, 0, 0)")
        search = page.locator(".grid .cmd.search-placeholder").first
        expect(search).to_have_text("Поиск")
        self.assertGreater(search.bounding_box()["x"], page.locator(".grid>.commandbar").first.bounding_box()["width"] / 2)
        draw("МасштабКомпактный")
        self.assertEqual(style(".check", "width", "::before"), "20px")
        self.assertEqual(style("th", "height"), "34px")
        self.assertEqual(style("tbody td", "height"), "31px")

    def test_preview_workspace(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root)
            file = root / data["path"] / "Ext/Form.xml"
            original = file.read_bytes()
            browser = tools.chromium.launch()
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 990})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                frame = page.frame_locator("#preview iframe")
                table = frame.locator('[data-tag="Table"]')
                height = table.bounding_box()["height"]
                taller = """h => document.querySelector('#preview iframe').contentDocument
                    .querySelector('[data-tag="Table"]').offsetHeight > h + 100"""
                page.set_viewport_size({"width": 1600, "height": 1490})
                page.wait_for_function(taller, arg=height)
                tabs = frame.locator(".fp-pages-tab")
                expect(tabs).to_have_count(2)
                name = tabs.last.get_attribute("data-page-source-name")
                tabs.last.click()
                for look in ("dark", "light", "taxi"):
                    page.select_option("#formLook", look)
                    page.wait_for_function("look => document.querySelector('#preview iframe').drawn?.look === look", arg=look)
                    expect(tabs.last).to_have_attribute("aria-selected", "true")
                self.assertFalse(page.evaluate("!!active.dirty"))
                tabs.last.drag_to(tabs.first, target_position={"x": 6, "y": 4})
                expect(tabs.first).to_have_attribute("data-page-source-name", name)
                self.assertTrue(page.evaluate("active.dirty"))
                self.assertEqual(file.read_bytes(), original)
            browser.close()

    def test_fallback_workspace(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root)
            file = root / data["path"] / "Ext/Form.xml"
            original = file.read_bytes()
            browser = tools.chromium.launch()
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1200, "height": 900})
                page.route("**/formCore/core.min.js", lambda route: route.abort())
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                choice = page.locator("#formLook")
                expect(choice).to_be_visible()
                expect(choice.locator("option").first).to_have_text("Авто: Такси")
                # A higher window makes the table higher and a lower one gives the first height back.
                height = page.locator(".paper .cells").first.bounding_box()["height"]
                page.set_viewport_size({"width": 1200, "height": 1500})
                taller = "h => Math.abs(document.querySelector('.paper .cells').offsetHeight - h) > 100"
                page.wait_for_function(taller, arg=height, timeout=5000)
                page.set_viewport_size({"width": 1200, "height": 900})
                page.wait_for_function(taller.replace("> 100", "< 1"), arg=height, timeout=5000)
                for theme, line, back in (("dark", "rgb(52, 57, 64)", "rgb(25, 28, 34)"),
                                          ("light", "rgb(223, 228, 234)", "rgb(255, 255, 255)")):
                    page.evaluate("theme => ideTheme.set(theme)", theme)
                    expect(choice).to_have_css("border-top-color", line)
                    expect(choice).to_have_css("background-color", back)
                page.locator(".paper .input").first.click()
                selected = page.evaluate("active.ref")
                choice.focus()
                # The first letter of a value works in a closed list on every system, End does not on macOS.
                with page.expect_response("**/api/form-look") as saved:
                    choice.press("8")
                self.assertTrue(saved.value.ok)
                expect(page.locator(".paper")).to_have_attribute("data-look", "light")
                with page.expect_response("**/api/form-look"):
                    choice.select_option("dark")
                expect(page.locator(".paper")).to_have_attribute("data-look", "dark")
                self.assertEqual(page.evaluate("[active.ref, active.history.length, !!active.dirty]"), [selected, 0, False])
                expect(page.locator(".controlSelected")).to_have_attribute("data-control", selected)
                page.locator(".pagebar button").last.press("Enter")
                expect(page.locator(".pagebar button.current:last-child")).to_be_visible()
                page.click("#layoutToggle")
                expect(choice).to_be_visible()
                with page.expect_response("**/api/form-look"):
                    choice.select_option("light")
                expect(page.locator(".pagebar button.current:last-child")).to_be_visible()
                page.reload()
                expect(choice).to_have_value("light")
                self.assertEqual(file.read_bytes(), original)
                self.assertFalse((root / ".build/BetterTools").exists())
                other = root.parent / "Второй"
                second = project(other, """
                    <UsualGroup name="Группа" id="21"><Title>Место</Title>
                      <ChildItems><InputField name="Город" id="22"/></ChildItems></UsualGroup>
                    <UsualGroup name="Детали" id="23"><Title>Адрес</Title>
                      <Behavior>Collapsible</Behavior><Collapsed>true</Collapsed>
                      <ChildItems><InputField name="Улица" id="24"/></ChildItems></UsualGroup>
                    <Pages name="Страницы" id="25"><PagesRepresentation>TabsOnRightHorizontal</PagesRepresentation>
                      <ChildItems><Page name="Первая" id="26"><ChildItems/></Page>
                      <Page name="Вторая" id="27"><ChildItems/></Page></ChildItems></Pages>""")
                write(other, "Configuration.xml", descriptor("Configuration", "Второй",
                    f"<Document>{second['doc']}</Document>", "<CompatibilityMode>DontUse</CompatibilityMode>"
                    "<InterfaceCompatibilityMode>Version8_5</InterfaceCompatibilityMode><ClientApplicationTheme>Dark</ClientApplicationTheme>"))
                page.wait_for_selector("#tree .row")
                page.evaluate("""async path => {
                    await projects.post({op:"project", path, kind:"configuration", label:"Второй"});
                    $("wsRefresh").click();
                }""", str(other))
                prefix = page.wait_for_function('projects.nodes.find(n => n.label === "Второй")?.project.prefix').json_value()
                page.evaluate("path => window.openReference(path)", prefix + second["path"] + ".xml")
                expect(choice.locator("option").first).to_have_text("Авто: 8.5 тёмная")
                expect(page.locator(".paper")).to_have_attribute("data-look", "light")
                with page.expect_response("**/api/form-look"):
                    choice.select_option("auto")
                expect(page.locator(".paper")).to_have_attribute("data-look", "dark")
                expect(page.locator("#preview .legend").first).to_have_css("min-height", "40px")
                toggle = page.locator("#preview .sectionToggle")
                expect(toggle).to_have_attribute("aria-expanded", "false")
                toggle.press("Space")
                expect(page.locator('#preview [title="Улица"]')).to_be_visible()
                for look in ("light", "taxi", "auto"):
                    choice.select_option(look)
                    expect(toggle).to_have_attribute("aria-expanded", "true")
                toggle.press("Space")
                for look in ("taxi", "auto"):
                    choice.select_option(look)
                    expect(toggle).to_have_attribute("aria-expanded", "false")
                tabs = page.locator("#preview .sideTabs .pagebar button")
                expect(tabs.first).to_have_attribute("title", "Первая")
                tabs.last.drag_to(tabs.first, target_position={"x": 8, "y": 3})
                expect(tabs.first).to_have_attribute("title", "Вторая")
                self.assertFalse(list(other.rglob("formLook.json")))
                self.assertFalse((other / ".build/BetterTools").exists())
            browser.close()

    def test_auto_follows_configuration(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root, target = (Path(temp).resolve() / key for key in ("Основная", "Расширение"))
            data, own = project(root), project(target)
            write(target, "Configuration.xml", descriptor("Configuration", "Расширение", f"<Document>{own['doc']}</Document>",
                                                          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))

            def configuration(mode, theme="Auto"):
                write(root, "Configuration.xml", descriptor("Configuration", "Основная", f"<Document>{data['doc']}</Document>", (
                    "<CompatibilityMode>DontUse</CompatibilityMode>"
                    f"<InterfaceCompatibilityMode>{mode}</InterfaceCompatibilityMode>"
                    f"<ClientApplicationTheme>{theme}</ClientApplicationTheme>")))

            configuration("Taxi")
            browser = tools.chromium.launch()
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1200, "height": 900})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                connect = """async body => {
                    await projects.post({op:"project", kind:"extension", label:"Расширение", ...body});
                    $("wsRefresh").click();
                }"""
                page.evaluate(connect, dict(path=str(target), owner="main"))
                extension = page.wait_for_function(
                    'projects.nodes.find(n => n.label === "Расширение")?.project').json_value()
                auto = page.locator("#formLook option").first
                for prefix, form, looks in (("", data, ("Такси", "8.5 светлая")),
                                            (extension["prefix"], own, ("8.5 светлая", "8.5 тёмная"))):
                    page.evaluate("path => window.openReference(path)", prefix + form["path"] + ".xml")
                    expect(auto).to_have_text("Авто: " + looks[0])
                    preview = page.frame_locator("#preview iframe")
                    preview.locator('[data-tag="InputField"]').first.click()
                    selected = page.evaluate("active.ref")
                    configuration("Version8_5", "Dark" if looks[1].endswith("тёмная") else "Light")
                    expect(auto).to_have_text("Авто: " + looks[1], timeout=15000)
                    expect(preview.locator(".controlSelected")).to_have_attribute("data-control", selected)
                    self.assertFalse(page.evaluate("!!active.dirty"))
                page.evaluate(connect, dict(id=extension["id"], path=str(target), owner=""))
                expect(auto).to_have_text("Авто: Такси", timeout=15000)
            browser.close()
