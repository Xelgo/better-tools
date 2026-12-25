"""Taxi at 100%. Compare body sizes and relative offsets, independent of the window and text metrics."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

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
        assert "✓" in css(".check", "content", "::before")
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
        assert css(".sectionToggle", "textDecorationLine") == "underline"
        assert css(".sectionToggle", "content", "::before") == "none"
    elif name == "СтраницыСверху":
        assert css(".sheet", "borderColor") == "rgb(179, 179, 179)"
    elif name == "ГруппыКолонок":
        assert css("th", "textAlign") == "left"
    elif name == "ШиринаКолонок":
        assert css("th", "verticalAlign") == "top"
        assert css("th", "borderRightColor") == "rgb(204, 204, 204)"
        assert css("th", "backgroundColor") == "rgb(242, 242, 242)"


class Taxi(unittest.TestCase):
    def test_column_types(self):
        sys.path.insert(0, str(WEB.parent))
        from metadata import Dump

        xml = b"""<Form><ChildItems><Table name="Rows"><ChildItems>
          <InputField name="Qty"><DataPath>Rows.Qty</DataPath></InputField>
          <InputField name="Date"><DataPath>Rows.Date</DataPath></InputField>
        </ChildItems></Table></ChildItems><Attributes><Attribute name="Rows"><Columns>
          <Column name="Qty"><Type><Type>xs:decimal</Type><NumberQualifiers><Digits>10</Digits>
          <FractionDigits>2</FractionDigits></NumberQualifiers></Type></Column>
          <Column name="Date"><Type><Type>xs:dateTime</Type><DateQualifiers>
          <DateFractions>Date</DateFractions></DateQualifiers></Type></Column>
        </Columns></Attribute></Attributes></Form>"""
        with TemporaryDirectory() as root:
            layout = Dump(Path(root)).form("Form.xml", xml)
        self.assertEqual(layout["columnTypes"], {"Rows.Qty": {"digits": 10}, "Rows.Date": {"dataType": "Дата"}})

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
        for limit in (1, 3):
            count = sum(e <= limit for e in errors)
            print(f"Taxi <= {limit} px: {count}/{len(errors)} ({count / len(errors):.1%})")
        self.assertLessEqual(max(errors), 1)
