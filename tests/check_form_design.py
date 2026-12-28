"""Independent form data, layout and event round trip on temporary projects only."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch
from app import Conflict, Dump, revision, save
from metadata import xml
from form_commands import handler_source


def model(root):
    data = project(root)
    dump = Dump(root)
    rel = data["path"] + "/Ext/Form.xml"
    original = dump.path(rel).read_bytes()
    attr = name()
    body = dict(path=rel, revision=revision(original), changes={})

    def reject(*steps):
        try:
            save(dump, dict(body, structure=dict(formSteps=list(steps))))
        except ValueError as error:
            assert str(error)
        else:
            raise AssertionError(steps)
        assert dump.path(rel).read_bytes() == original

    for invalid in [dict(name=data["main"].lower(), type="string"), dict(name="1", type="boolean"),
                    dict(name=attr, type="bad"), dict(name=attr, type="decimal", digits=2, fraction=3),
                    dict(name=attr, type="string", length=-1), dict(name=attr, type="boolean", length=10)]:
        reject(dict(attribute=invalid))
    first = dict(attribute=dict(name=attr, type="decimal", digits=10, fraction=3))
    reject(first, first)
    reject(first, dict(element=dict(kind="CalendarField", dataPath=attr)))
    reject(dict(element=dict(kind="UsualGroup", name=attr, dataPath=data["main"])))
    reject(dict(element=dict(kind="UsualGroup", name=attr)), dict(element=dict(kind="UsualGroup", name=attr.lower())))
    reject(dict(first, previewRevision="stale"))
    reject(dict(attribute=dict(name=attr, type="boolean")), dict(element=dict(dataPath=attr)),
           dict(attributeType=dict(name=attr, type="string")))
    reject(dict(attributeType=dict(name=data["main"], type="string")))
    reject(dict(removeAttribute=dict(name=data["main"])))
    reject(first, dict(element=dict(dataPath=attr)), dict(removeAttribute=dict(name=attr)))
    reject(first, dict(renameAttribute=dict(name=attr, newName=data["main"])))
    reject(first, dict(attribute=dict(name=name(), table=attr, type="string")))
    reject(dict(attribute=dict(name=attr, types=[dict(type="boolean"), dict(type="boolean")])))
    reject(dict(attribute=dict(name=attr, types=[dict(type="DocumentObject", reference=name())])))
    reject(dict(attribute=dict(name=attr, types=[dict(type="string", length=0, allowedLength="Fixed")])))
    # У объекта на форму переносят реквизиты и табличные части.
    obj = dict(attribute=dict(name=attr, types=[dict(type="DocumentObject", reference=data["doc"])]))
    paths = save(dump, dict(body, structure=dict(formSteps=[obj])), True)["formPaths"]
    assert not paths[attr]["kind"] and not paths[attr]["kinds"]
    assert paths[attr + "." + data["attr"]]["kind"] == "InputField"
    assert paths[attr + "." + data["table"]]["kind"] == "Table"
    reject(obj, dict(element=dict(dataPath=attr)))
    mixed = dict(attribute=dict(name=attr, types=[dict(type="boolean"), dict(type="DocumentRef")]))
    path = save(dump, dict(body, structure=dict(formSteps=[mixed])), True)["formPaths"][attr]
    assert path["kind"] == "InputField" and list(path["kinds"]) == ["InputField", "LabelField"]
    save(dump, dict(body, structure=dict(formSteps=[first, dict(element=dict(dataPath=attr))])))
    result = xml(dump.path(rel))
    number = result.find(f"Attributes/Attribute[@name='{attr}']/Type/NumberQualifiers")
    assert number.findtext("Digits") == "10" and number.findtext("FractionDigits") == "3"
    assert result.find(f"ChildItems/InputField[@name='{attr}']/DataPath").text == attr
    try:
        save(dump, body)
    except Conflict:
        pass
    else:
        raise AssertionError("Stale revision accepted")
    source = f"&НаСервере\nПроцедура {attr}(Элемент)\nКонецПроцедуры".encode()
    try:
        handler_source(source, attr, True, "НаКлиенте", "Элемент")
    except ValueError:
        pass
    else:
        raise AssertionError("Server method used as client handler")


def attribute_ui(browser, root):
    other, member, table, column = (name() for _ in range(4))
    data = project(root, extra=f"<Document>{other}</Document>")
    write(root, f"Documents/{other}.xml", descriptor("Document", other,
          f"<Attribute><Properties><Name>{member}</Name><Type><Type>xs:boolean</Type></Type></Properties></Attribute>"))
    main = data["main"]
    rel = data["path"] + "/Ext/Form.xml"
    with reader(root) as url:
        p = browser.new_page(viewport={"width": 1600, "height": 1000})
        p.set_default_timeout(6000)
        errors = []
        p.on("pageerror", lambda err: errors.append(str(err)))
        def field(key):
            return p.locator("#formData [data-field]").get_by_text(key, exact=True)

        def opened():
            p.goto(url)
            p.wait_for_selector("#tree .row")
            p.evaluate("path=>window.openReference(path)", data["path"] + ".xml")
            expand = p.locator("#formData .mainAttribute [data-expand]")
            if expand.get_attribute("aria-expanded") == "false":
                expand.click()

        opened()
        if p.locator("#palette").is_visible():
            p.dispatch_event("#panelToggle", "click")
        field(data["attr"]).click()
        expect(p.locator("#subject")).to_contain_text(data["attr"])
        assert p.evaluate("active.mode") == "form"
        expect(p.locator("#formData .picked [data-field]")).to_have_text(data["attr"])
        expect(p.locator("#editFormAttribute")).to_be_disabled()
        field(main).click()
        expect(p.locator("#palette")).to_be_visible()
        p.click('#palette [data-key="Type"] .typeChoice')
        p.check(f'#metadataTypes input[value="DocumentObject.{other}"]')
        p.click("#metadataDone")
        expect(field(member)).to_be_visible()
        expect(field(data["attr"])).to_have_count(0)
        expect(p.locator("#status")).to_contain_text("Проверьте привязки")
        assert p.evaluate("key=>active.doc.formPaths[key].kind", main + "." + member) == "CheckBoxField"
        p.evaluate("historyStep(false)")
        expect(field(data["attr"])).to_be_visible()
        p.evaluate("historyStep(true)")
        expect(field(member)).to_be_visible()
        field(main).click(button="right")
        p.locator("#context").get_by_text("Добавить реквизит", exact=True).click()
        p.fill("#metadataName", table)
        p.check('#metadataTypes input[value="ValueTable"]')
        p.click("#metadataDone")
        field(table).click(button="right")
        p.locator("#context").get_by_text("Добавить колонку реквизита").click()
        p.fill("#metadataName", column)
        p.click("#metadataDone")
        field(column).click()
        p.keyboard.press("F2")
        expect(p.locator("#metadataDialog")).to_be_visible()
        p.keyboard.press("Escape")
        field(column).click(button="right")
        p.locator("#context").get_by_text("Удалить", exact=True).click()
        expect(field(column)).to_have_count(0)
        p.evaluate("historyStep(false)")
        expect(field(column)).to_be_visible()
        field(table).click()
        expect(p.locator('#palette [data-key="MainAttribute"] input')).to_be_disabled()
        note, new_name, caption = name(), name(), name()
        p.click("#addFormAttribute")
        p.fill("#metadataName", note)
        p.click("#metadataDone")
        field(note).click()
        p.click("#addFormElement")
        p.click("#wsApply")
        expect(p.locator(f'#outline [title^="{note}"]')).to_be_visible()
        p.dispatch_event("#panelToggle", "click")
        field(note).click()
        p.fill('#palette [data-key="Title"] textarea', caption)
        p.click('#palette [data-key="Name"] button')
        p.fill("#formAttributeName", new_name)
        p.click("#wsApply")
        field(new_name).click()
        p.keyboard.press("F12")
        expect(p.locator('#palette [data-key="DataPath"]')).to_contain_text(new_name)
        assert p.evaluate("active.mode") == "form"
        p.keyboard.press("ControlOrMeta+s")
        p.wait_for_function("!active.dirty && !active.saving")
        opened()
        field(member).click(button="right")
        assert p.evaluate("active.mode") == "form"
        p.locator("#context").get_by_text("Перейти к реквизиту", exact=True).click()
        p.wait_for_function("key=>active.mode==='object' && active.byId?.get(active.ref)?.name===key", arg=member)
        assert p.evaluate("active.n.label") == other
        assert not errors, errors
        p.close()
    result = xml(root / rel)
    assert result.findtext(f"Attributes/Attribute[@name='{new_name}']/Title/item/content") == caption
    assert result.findtext(f".//InputField[@name='{note}']/DataPath") == new_name
    assert result.findtext(f"Attributes/Attribute[@name='{main}']/Type/Type") == "cfg:DocumentObject." + other
    assert result.find(f"Attributes/Attribute[@name='{table}']/Columns/Column[@name='{column}']") is not None


def ui(browser, root, data=None):
    group, attr, title = name(), name(), "Текст & " + name()
    data = data or project(root)
    form = root / data["path"] / "Ext/Form.xml"
    module = form.parent / "Form/Module.bsl"
    before, code = form.read_bytes(), module.read_bytes()
    untouched = before[before.index(b"<Table "):before.index(b"</Table>")+8]
    with reader(root) as url:
        p = browser.new_page(viewport={"width": 1830, "height": 1420})
        p.set_default_timeout(6000)
        errors = []
        p.on("pageerror", lambda err: errors.append(str(err)))
        tree = lambda key: p.locator(f'#outline [data-ref][title^="{key}"]')
        prop = lambda key: p.locator(f'#palette [data-key="{key}"]')
        row = p.locator(f'#formData [data-form-path="{attr}"]')
        preview = p.locator(f'#preview [data-control][title^="{attr}"]')
        target = p.locator(f'#preview [data-control][title^="{group}"]')
        root_item = p.locator('#outline [data-ref="0"]')

        def opened():
            p.wait_for_selector("#tree .row")
            p.evaluate("path=>window.openReference(path)", data["path"] + ".xml")
            expect(root_item).to_be_visible()
            if not p.locator("#palette").is_visible():
                p.dispatch_event("#panelToggle", "click")

        p.goto(url)
        opened()
        mixed = name()
        p.click("#addFormAttribute")
        for type_key, kind in [("CatalogObject", "Catalog"), ("CatalogRef", "Catalog"), ("SystemEnums", "Enum")]:
            expect(p.locator(f'#metadataTypes [data-type="{type_key}"] > svg.{kind} use')).to_have_count(1)
        p.fill("#metadataName", mixed)
        p.check('#metadataTypes input[value="Color"]')
        p.check("#metadataCompound")
        for kind in ("Font", "StandardBeginningDate"):
            p.check(f'#metadataTypes input[value="{kind}"]')
        p.click('#metadataTypes [data-toggle="SystemEnums"]')
        expect(p.locator('#metadataTypes [data-type="AccountType"] > svg.Enum use')).to_have_count(1)
        p.check('#metadataTypes input[value="AccountType"]')
        p.fill("#metadataSearch", "горизонтальное положение")
        p.check('#metadataTypes input[value="HorizontalAlign"]')
        p.click("#metadataDone")
        mixed_row = p.locator(f'#formData [data-form-path="{mixed}"]')
        expect(mixed_row).to_contain_text("ГоризонтальноеПоложение")
        mixed_row.dblclick()
        expect(p.locator("#metadataTypes input:checked")).to_have_count(5)
        p.click("#metadataCancel")
        p.click("#editFormAttribute")
        expect(p.locator('#metadataTypes input[value="HorizontalAlign"]')).to_be_checked()
        p.click("#metadataClose")
        p.click("#addFormAttribute")
        p.fill("#metadataName", data["main"].lower())
        p.click("#metadataDone")
        expect(p.locator("#metadataError")).to_contain_text("занято")
        p.fill("#metadataName", attr)
        p.fill("#metadataLength", "180")
        p.select_option("#metadataAllowedLength", "Fixed")
        p.click("#metadataDone")
        expect(row).to_be_visible()
        p.evaluate("historyStep(false)")
        expect(row).to_have_count(0)
        p.evaluate("historyStep(true)")
        row.click()
        row.dblclick()
        expect(p.locator("#metadataLength")).to_have_value("180")
        expect(p.locator("#metadataAllowedLength")).to_have_value("Fixed")
        p.check("#metadataUnlimited")
        expect(p.locator("#metadataLength")).to_be_disabled()
        p.keyboard.press("Escape")
        prop("Length").locator("button").click()
        p.fill("#metadataLength", "240")
        p.click("#metadataDone")
        expect(prop("Length")).to_contain_text("240")
        p.click("#addFormElement")
        expect(p.locator("#newDataPath")).to_have_value(attr)
        p.click("#wsApply")
        expect(tree(attr)).to_be_visible()
        tree(attr).click()
        prop("Title").locator("textarea").fill(title)
        prop("MultiLine").locator("select").select_option("true")
        expect(preview).to_have_class(re.compile("multiLineField"))
        expect(preview).to_have_class(re.compile("stacked"))
        p.click("#addFormElement")
        p.click("#elementByPath")
        p.select_option("#newElementKind", "UsualGroup")
        expect(p.locator("#newDataPath")).to_be_hidden()
        p.fill("#newElementName", attr)
        p.click("#wsApply")
        expect(p.locator("#wsError")).to_contain_text("занято")
        p.fill("#newElementName", group)
        p.click("#wsApply")
        tree(attr).drag_to(tree(group))
        expect(target.locator(".multiLineField")).to_contain_text(title)
        tree(attr).drag_to(root_item)
        expect(target.locator(".multiLineField")).to_have_count(0)
        expect(preview).to_be_visible()
        tree(attr).drag_to(tree(group))
        expect(target.locator(".multiLineField")).to_contain_text(title)
        assert form.read_bytes() == before
        tree(attr).click()
        prop("OnChange").locator("select").select_option("edit")
        expect(p.locator("#wsApply")).to_have_text("Сохранить и продолжить")
        p.click("#wsApply")
        handler = attr + "ПриИзменении"
        expect(p.locator('input[name="generation"][value="client"]')).to_be_checked()
        p.click("#wsApply")
        p.wait_for_function("h=>active.mode==='bsl' && active.ready && editor.getModel()?.getLineContent(editor.getPosition().lineNumber).includes(h+'(Элемент)')", arg=handler)
        p.click("#formDesign")
        prop("OnChange").locator(".openEvent").click()
        p.wait_for_function("h=>active.mode==='bsl' && editor.getValue().includes(h+'(Элемент)')", arg=handler)
        p.click("#formDesign")
        p.reload()
        opened()
        expect(mixed_row).to_contain_text("СтандартнаяДатаНачала")
        expect(row).to_be_visible()
        expect(target.locator(".multiLineField")).to_contain_text(title)
        tree(attr).click()
        expect(prop("MultiLine").locator("select")).to_have_value("true")
        expect(prop("OnChange").locator(".openEvent")).to_be_visible()
        assert not errors, errors
        p.close()
    assert untouched in form.read_bytes()
    assert module.read_bytes().startswith(code)
    assert module.read_text("utf-8-sig").count(f"&НаКлиенте\nПроцедура {handler}(Элемент)") == 1
    result = xml(form)
    assert result.find(f"Attributes/Attribute[@name='{attr}']/Type/StringQualifiers/Length").text == "240"
    assert result.findtext(f"Attributes/Attribute[@name='{attr}']/Type/StringQualifiers/AllowedLength") == "Fixed"
    field = result.find(f"ChildItems/UsualGroup[@name='{group}']/ChildItems/InputField[@name='{attr}']")
    assert field.findtext("DataPath") == attr and field.findtext("MultiLine") == "true"
    assert field.findtext("Events/Event[@name='OnChange']") == handler
    return group, attr, handler


if __name__ == "__main__":
    with TemporaryDirectory() as temp, sync_playwright() as pw:
        model(Path(temp) / "model")
        browser = launch(pw)
        attribute_ui(browser, Path(temp) / "attrs" / "project")
        ui(browser, Path(temp) / "ui")
        browser.close()
        print("Form attributes, groups, property edits, moves, event and reload OK")
