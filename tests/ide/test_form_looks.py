"""Taxi at 100%. Compare body sizes and relative offsets, independent of the window and text metrics."""

import json
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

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
        item("LabelField", "Поле надписи"), item("LabelField", "БезЗаголовка", TitleLocation="None"), field("ДляСравнения")]
    yield "Картинки", [item("PictureDecoration", "Своя", picture="StdPicture.Refresh"),
        item("PictureDecoration", "Размер", Width="10", Height="3", picture="StdPicture.Refresh"), field("Ниже")]
    yield "СтраницыСверху", [field("Выше"), item("Pages", "Страницы",
        item("Page", "Первая", field("НаПервой")),
        item("Page", "Вторая страница", *(field("НаВторой" + str(i)) for i in range(4))),
        item("Page", "3", field("НаТретьей")), PagesRepresentation="TabsOnTop"), field("Ниже")]


def preview(page):
    page.set_content('<!doctype html><body class="dark"><div id="preview"></div></body>')
    for name in ("ide", "workspace", "metadata"):
        page.add_style_tag(path=WEB / (name + ".css"))
    for name in ("icons", "oneCColors", "formatModel", "formSizing", "formPreviewFields", "formPopupGroups", "form"):
        page.add_script_tag(path=WEB / (name + ".js"))


def show(page, name, children):
    page.evaluate("""root => {
        window.active = null;
        const fields = [...root.children.map(x => ({name:x.name, dataType:"Строка", length:50})),
            {name:"Дата", dataType:"Дата"}, {name:"Количество", dataType:"Число", digits:10}];
        const pane = renderForm(root, {label:root.title}, {sections:{"Закрытая":false}}, fields);
        document.getElementById("preview").replaceChildren(pane);
        pane.fitPages();
    }""", item("Form", name, *children, Group="Vertical", CommandBarLocation="None"))


# One vector per element. Omit damaged titles, clipped boxes, text widths, automatic stretch
# and the unexplained minimum of the five-character column. Button height includes its shadow.
MEASURE = """name => {
    const all = selector => [...document.querySelectorAll(".paper " + selector)];
    const rect = e => e.getBoundingClientRect();
    const style = e => getComputedStyle(e);
    const px = parseFloat;
    const heights = selector => all(selector).map(e => [rect(e).height]);
    const inputs = all(".field>.input").map(rect);
    const steps = boxes => boxes.map((b,i) => [b.height, i ? b.y - boxes[i-1].y : 0]);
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
            return inputs.map((r,i) => [r.width, i%3 ? r.x - inputs[i-1].right : 0]);
        case "ПоведениеГрупп":
            return [[inputs[0].y - rect(all(".collapsible")[0]).y], [rect(all(".collapsible")[1]).height]];
        case "МногострочныеПоля":
            return steps(inputs.slice(0,-1));
        case "Флажки":
            return all(".check:not(.switcher)").slice(0,5).map(mark);
        case "Переключатели":
            return all(".options:not(.tumbler) .radio").map(mark);
        case "Кнопки":
            return [[buttons[1].width - buttons[0].width, buttons[1].x - buttons[0].right],
                    [buttons[2].width - buttons[0].width], [buttons[4].y - buttons[0].y],
                    [buttons[5].width - buttons[4].width, buttons[5].y - buttons[4].y],
                    [buttons[6].width, buttons[6].y - buttons[5].y], [buttons[7].height]];
        case "ПоложениеПодчиненных":
            return buttons.filter((_,i) => i%2).map((b,i) => [b.width - buttons[i*2].width,
                b.x - buttons[i*2].right, i ? b.y - buttons[i*2-1].y : 0]);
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
}"""


class Taxi(unittest.TestCase):
    def test_preview(self):
        errors = []
        with sync_playwright() as tools:
            browser = tools.chromium.launch()
            page = browser.new_page(viewport={"width": 1800, "height": 1060})
            preview(page)
            for name, children in forms():
                show(page, name, children)
                actual = page.evaluate(MEASURE, name)
                for i, (got, want) in enumerate(zip(actual, EXPECTED[name], strict=True)):
                    error = max(abs(a - b) for a, b in zip(got, want, strict=True))
                    errors.append(error)
                    if error > 1:
                        print(name, i, got, "expected", want)
            browser.close()
        for limit in (1, 3):
            count = sum(e <= limit for e in errors)
            print(f"Taxi <= {limit} px: {count}/{len(errors)} ({count / len(errors):.1%})")
        self.assertLessEqual(max(errors), 1)
