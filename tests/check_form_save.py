"""The "Сохранение" column of form attributes on disposable metadata. No database or 1C."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from check_forms import open_document, descriptor, expect, project, reader, sync_playwright, write
from clean_dump import launch

BOM = b"\xef\xbb\xbf"
EXTERNAL = {"ExternalDataProcessor": "ВнешняяОбработкаОбъект", "ExternalReport": "ВнешнийОтчетОбъект"}


def types(*names):
    tags = "".join(f"\n\t\t\t\t<v8:{'TypeSet' if n.startswith('cfg:DefinedType') else 'Type'}>{n}"
                   f"</v8:{'TypeSet' if n.startswith('cfg:DefinedType') else 'Type'}>" for n in names)
    return f"\n\t\t\t<Type>{tags}\n\t\t\t</Type>" if names else "\n\t\t\t<Type/>"


def saved(*paths):
    return "\n\t\t\t<Save>" + "".join(f"\n\t\t\t\t<Field>{p}</Field>" for p in paths) + "\n\t\t\t</Save>"


def form_xml(doc, mode="UseList"):
    """A form laid out as the Designer writes it: BOM, CRLF, tabs and omitted defaults."""
    attributes = {
        "Объект": types("cfg:DocumentObject." + doc) +
                  "\n\t\t\t<MainAttribute>true</MainAttribute>\n\t\t\t<SavedData>true</SavedData>",
        "Период": types("v8:StandardPeriod") + saved("Период", "Период.Variant"),
        "Начало": types("v8:StandardBeginningDate") + saved("Начало.Variant"),
        "Флаг": types("xs:boolean") + "\n\t\t\t<FunctionalOptions>\n\t\t\t\t<Item>FunctionalOption.Опция</Item>"
                "\n\t\t\t</FunctionalOptions>",
        "Состав": types("xs:string", "xs:decimal"),
        "Таблица": types("v8:ValueTable") + '\n\t\t\t<Columns>\n\t\t\t\t<Column name="Колонка" id="1">'
                   "\n\t\t\t\t\t<Type>\n\t\t\t\t\t\t<v8:Type>xs:string</v8:Type>\n\t\t\t\t\t</Type>"
                   "\n\t\t\t\t</Column>\n\t\t\t</Columns>",
        "Список": types("cfg:DynamicList"),
        "Печать": types("mxl:SpreadsheetDocument"),
        "Старый": types("mxl:SpreadsheetDocument") + saved("Старый"),
    }
    body = "".join(f'\n\t\t<Attribute name="{name}" id="{i}">{content}\n\t\t</Attribute>'
                   for i, (name, content) in enumerate(attributes.items(), 1))
    head = f"\n\t<SaveDataInSettings>{mode}</SaveDataInSettings>" if mode else ""
    text = ('<?xml version="1.0" encoding="UTF-8"?>\n<Form xmlns="http://v8.1c.ru/8.3/xcf/logform"'
            ' xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config"'
            ' xmlns:mxl="http://v8.1c.ru/8.2/data/spreadsheet" xmlns:v8="http://v8.1c.ru/8.1/data/core"'
            f' xmlns:xs="http://www.w3.org/2001/XMLSchema" version="2.20">{head}'
            '\n\t<AutoCommandBar name="ФормаКоманднаяПанель" id="-1"/>'
            f"\n\t<Attributes>{body}\n\t</Attributes>\n</Form>")
    return BOM + text.replace("\n", "\r\n").encode()


def prepare(root, mode="UseList"):
    data = project(root)
    data["file"] = root / data["path"] / "Ext/Form.xml"
    data["file"].write_bytes(form_xml(data["doc"], mode))
    return data


def external_form(root, kind, name):
    """An external data processor or report. Its file name differs from the object name."""
    file = root / (name + "_1.xml")
    children = "".join(f'<Attribute uuid="{uuid4()}"><Properties><Name>{key}</Name><Type><v8:Type>{value}</v8:Type></Type>'
                       "</Properties></Attribute>" for key, value in (("Порог", "xs:decimal"), ("Хранилище", "v8:ValueStorage")))
    write(root, file.name, descriptor(kind, name, children + "<Form>Форма</Form>"))
    write(root, file.stem + "/Forms/Форма.xml", descriptor("Form", "Форма", properties="<FormType>Managed</FormType>"))
    form = root / file.stem / "Forms/Форма/Ext/Form.xml"
    form.parent.mkdir(parents=True)
    form.write_bytes(form_xml("Документ").replace("cfg:DocumentObject.Документ".encode(), f"cfg:{kind}Object.{name}".encode()))
    return file, form


def exercise_external(page, url, file, form, caption):
    """Attributes of an external object open under the main attribute and take part in saving."""
    original = form.read_bytes()
    response = page.request.get(url + "/api/workspace")
    response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"}, data=dict(
        revision=response.json()["revision"], op="project", kind="external", owner="main", path=str(file)))
    assert response.ok, response.text()
    key = response.json()["projects"][-1]["id"]
    page.goto(url)
    page.wait_for_selector("#tree .row")
    page.evaluate("path => window.openReference(path)", f"@{key}/{file.stem}/Forms/Форма.xml")
    page.wait_for_function("key => active?.mode === 'form' && active.ready && active.path.startsWith('@' + key)", arg=key)
    row = page.locator("#formData .dataRow").filter(has_text="Объект").first
    expect(row).to_contain_text(caption)
    row.locator("[data-expand]").click()
    box = page.locator('#formData [data-saved="Объект.Порог"]')
    expect(page.locator('#formData [data-field$="Объект.Хранилище"]')).to_be_visible()
    expect(page.locator('#formData [data-saved="Объект.Хранилище"]')).to_have_count(0)
    box.click()
    expect(box).to_be_checked()
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    flag = "\r\n\t\t\t<SavedData>true</SavedData>".encode()
    assert form.read_bytes() == original.replace(flag, flag + saved("Объект.Порог").replace("\n", "\r\n").encode())


def open_form(page, url, data):
    page.goto(url)
    open_document(page, data)
    page.locator("#tabs .tab").filter(has_text=data["form"]).click()
    page.wait_for_function("active?.mode === 'form' && active.ready")
    page.locator("#formData [data-field]").filter(has_text="Объект").first.wait_for()


def outside_type(raw, name):
    """The file without the type of one attribute or column, whose layout the type dialog chooses."""
    # The new type may declare a namespace in its opening tag.
    start = raw.index(b"<Type", raw.index(f'name="{name}" id='.encode()))
    return raw[:start] + raw[raw.index(b"</Type>", start):]


def exercise_type_change(page, url, data):
    """A new type of an attribute takes away the saved paths which it does not have, in one undo step."""
    original = data["file"].read_bytes()
    open_form(page, url, data)
    field = page.locator("#formData [data-field]").get_by_text("Период", exact=True)

    def state():
        return page.evaluate("""() => {
            const props = active.doc.nodes.find(n => n.kind === "Attribute" && n.name === "Период").props;
            return [props.find(p => p.key === "Type").value.split(" ")[0],
                    valueOfProp(active, props.find(p => p.savedFields))];
        }""")

    def choose(kind):
        field.click()
        page.keyboard.press("F2")
        page.check(f'#metadataTypes input[value="{kind}"]')
        page.click("#metadataDone")
        expect(page.locator("#metadataDialog")).to_be_hidden()

    def save():
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        return outside_type(data["file"].read_bytes(), "Период")

    def step(button, expected):
        page.click(button)
        assert state() == expected, state()

    old = ["СтандартныйПериод", "Период\nПериод.Variant"]
    text = ["Строка", "Период"]
    assert state() == old, state()
    choose("string")
    assert state() == text, state()
    step("#undoDraft", old)
    step("#redoDraft", text)
    nested = "\r\n\t\t\t\t<Field>Период.Variant</Field>".encode()
    assert save() == outside_type(original.replace(nested, b""), "Период")
    # A type which 1C does not save loses the mark of the attribute as well.
    choose("SpreadsheetDocument")
    printed = ["ТабличныйДокумент", ""]
    assert state() == printed, state()
    step("#undoDraft", text)
    step("#redoDraft", printed)
    period = saved("Период", "Период.Variant").replace("\n", "\r\n").encode()
    assert save() == outside_type(original.replace(period, b""), "Период")


def exercise(page, url, data, shot=None):
    original = data["file"].read_bytes()
    nested = "Объект." + data["attr"]
    host = page.locator("#formData")
    column = host.locator(".dataHead").get_by_text("Сохранение", exact=True)

    def box(path):
        return host.locator(f'[data-saved="{path}"]')

    def set_mode(value):
        page.evaluate("selectItem(active, '0', false, true)")
        page.locator('#palette [data-key="SaveDataInSettings"] select').select_option(value)

    def save(expected):
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        assert data["file"].read_bytes() == expected

    def expand():
        page.locator("#formData .dataRow").filter(has_text="Объект").first.locator("[data-expand]").click()

    open_form(page, url, data)
    if not page.locator("#palette").is_visible():
        page.dispatch_event("#panelToggle", "click")
    # The column follows the draft of the form property, its undo and its redo.
    expect(column).to_have_count(0)
    set_mode("UseList")
    expect(column).to_be_visible()
    set_mode("DontUse")
    expect(column).to_have_count(0)
    page.click("#undoDraft")
    expect(column).to_be_visible()
    page.click("#undoDraft")
    expect(column).to_have_count(0)
    page.click("#redoDraft")
    expect(column).to_be_visible()

    # The state comes from the file. Only the types which 1C saves have a check box.
    expect(box("Период")).to_be_checked()
    expect(box("Флаг")).not_to_be_checked()
    expect(box("Состав")).to_be_enabled()
    expect(box("Таблица")).to_be_enabled()
    assert box("Начало").evaluate("e => e.indeterminate && !e.checked && !e.disabled")
    for name in ("Объект", "Список", "Печать"):
        expect(box(name)).to_have_count(0)
    expect(box("Старый")).to_be_checked()
    # Clearing a box and ticking it again gives back the stored list, nested paths included.
    box("Период").click()
    expect(box("Период")).not_to_be_checked()
    box("Период").click()
    expect(box("Период")).to_be_checked()
    assert page.evaluate("""() => {
        const prop = active.doc.nodes.find(n => n.name === "Период" && n.kind === "Attribute").props.find(p => p.savedFields);
        return valueOfProp(active, prop) === "Период\\nПериод.Variant" && !(prop.id in active.changes);
    }""")
    expand()
    expect(box(nested)).to_be_enabled()
    for name in (data["table"], "Дата", "Номер"):
        expect(box("Объект." + name)).to_have_count(0)
    page.locator("#formData .dataRow").filter(has_text="Таблица").first.locator("[data-expand]").click()
    expect(host.locator(".dataRow").filter(has_text="Колонка")).to_be_visible()
    expect(box("Таблица.Колонка")).to_have_count(0)

    # Mouse, keyboard and a double click, which must not open the type editor.
    box(nested).click()
    expect(box(nested)).to_be_checked()
    expect(box(nested)).to_be_focused()
    box("Флаг").focus()
    page.keyboard.press("Space")
    expect(box("Флаг")).to_be_checked()
    expect(box("Флаг")).to_be_focused()
    box("Состав").dblclick()
    expect(box("Состав")).not_to_be_checked()
    expect(page.locator("dialog[open]")).to_have_count(0)
    if shot:
        shot(page)
    page.click("#undoDraft")
    page.click("#undoDraft")
    page.click("#undoDraft")
    expect(box("Флаг")).not_to_be_checked()
    page.click("#redoDraft")
    expect(box("Флаг")).to_be_checked()

    def add(raw, before, path):
        text = saved(path).replace("\n", "\r\n").encode()
        assert raw.count(before) == 1
        return raw.replace(before, text + before)

    end = "\r\n\t\t</Attribute>\r\n\t\t<Attribute name=\"Период\"".encode()
    expected = original.replace(b'version="2.20">', b'version="2.20">\r\n\t<SaveDataInSettings>UseList</SaveDataInSettings>')
    assert expected != original
    listed = add(add(expected, end, nested), "\r\n\t\t\t<FunctionalOptions>".encode(), "Флаг")
    page.keyboard.press("Escape")
    save(listed)

    open_form(page, url, data)
    expand()
    for path in (nested, "Флаг", "Период"):
        expect(box(path)).to_be_checked()
    # The hidden parts of a value go with its check box, an emptied list leaves no element.
    for path in (nested, "Флаг", "Период"):
        box(path).click()
        expect(box(path)).not_to_be_checked()
    period = saved("Период", "Период.Variant").replace("\n", "\r\n").encode()
    cleared = expected.replace(period, b"")
    assert cleared != expected
    save(cleared)
    # A form locked by the support rules shows the list and refuses edits.
    page.evaluate("support => { active.locked = active.support; active.support = support; paintOutline(active); }", 0)
    expect(box("Флаг")).to_be_disabled()
    page.evaluate("() => { active.support = active.locked; paintOutline(active); }")
    expect(box("Флаг")).to_be_enabled()
    # A saved part of a value without its own check box is shown and cannot be changed.
    page.evaluate("""([name, path]) => {
        const prop = active.doc.nodes.find(n => n.name === name && n.kind === "Attribute").props.find(p => p.savedFields);
        active.changes[prop.id] = path;
        paintOutline(active);
        delete active.changes[prop.id];
    }""", ["Объект", f"Объект.{data['table']}.Часть"])
    assert box("Объект." + data["table"]).evaluate("e => e.indeterminate && e.disabled")
    # Another mode hides the column and keeps the stored list.
    set_mode("DontUse")
    expect(column).to_have_count(0)
    save(original.replace(period, b""))
    print("Column, check boxes, keyboard, undo and exact XML OK")


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "src"
        data = prepare(root, "")
        with reader(root) as url:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1570, "height": 940})
            page.set_default_timeout(20000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            exercise(page, url, data)
            for kind, caption in EXTERNAL.items():
                exercise_external(page, url, *external_form(Path(tmp) / "external", kind, "Внешний" + kind), caption)
            assert not errors, errors
            browser.close()
