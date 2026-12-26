"""Browser acceptance for borrowed data types and extension commands. Disposable XML only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from check_forms import name as synthetic_name, write
from check_metadata_scenarios import expect, reader, sync_playwright, xml
from clean_dump import launch
from designer_xml import namespaces


def fixture(folder, extension=False, ids=(), subscription=""):
    folder.mkdir()
    headers = namespaces("v8 xr cfg xs xsi", "2.21")
    root = f'<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"{headers} version="2.21">'
    purpose = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>" if extension else ""
    name = "Задания"
    owner, attr = uuid4(), uuid4()

    def props(key, title):
        if not extension:
            return f"<Name>{title}</Name>"
        return (f"<ObjectBelonging>Adopted</ObjectBelonging><Name>{title}</Name>"
                f"<ExtendedConfigurationObject>{ids[key]}</ExtendedConfigurationObject>")

    children = f"<Catalog>{name}</Catalog>"
    if subscription:
        children += f"<EventSubscription>{subscription}</EventSubscription>"
        write(folder, f"EventSubscriptions/{subscription}.xml",
              f'{root}<EventSubscription uuid="{uuid4()}"><Properties><Name>{subscription}</Name>'
              '<Source/><Event/><Handler/></Properties></EventSubscription></MetaDataObject>')
    (folder / "Configuration.xml").write_text(
        f'{root}<Configuration uuid="{uuid4()}"><Properties><Name>{folder.name}</Name>{purpose}</Properties>'
        f'<ChildObjects>{children}</ChildObjects></Configuration></MetaDataObject>', encoding="utf8")
    catalogs = folder / "Catalogs"
    catalogs.mkdir()
    forms = ""
    if not extension:
        forms = (f'<Attribute uuid="{uuid4()}"><InternalInfo/><Properties><Name>Готовность</Name>'
                 '<Type><v8:Type>xs:boolean</v8:Type></Type></Properties></Attribute><Form>Карточка</Form>')
        path = catalogs / name / "Forms"
        path.mkdir(parents=True)
        (path / "Карточка.xml").write_text(
            f'{root}<Form uuid="{uuid4()}"><Properties><Name>Карточка</Name>'
            '<FormType>Managed</FormType></Properties></Form></MetaDataObject>',
            encoding="utf8")
        ext = path / "Карточка/Ext"
        ext.mkdir(parents=True)
        (ext / "Form.xml").write_text(
            f'<Form xmlns="http://v8.1c.ru/8.3/xcf/logform"{headers} version="2.21">'
            '<AutoCommandBar name="КоманднаяПанель" id="-1"/><ChildItems><InputField name="Готовность" id="1">'
            '<DataPath>Объект.Готовность</DataPath></InputField></ChildItems><Attributes>'
            '<Attribute name="Объект" id="1"><Type><v8:Type>cfg:CatalogObject.Задания</v8:Type></Type>'
            '<MainAttribute>true</MainAttribute></Attribute><Attribute name="Замечание" id="2">'
            '<Type><v8:Type>xs:boolean</v8:Type></Type></Attribute></Attributes></Form>', encoding="utf8")
    (catalogs / f"{name}.xml").write_text(
        f'{root}<Catalog uuid="{owner}"><Properties>{props(0, name)}</Properties>'
        f'<ChildObjects><Attribute uuid="{attr}"><InternalInfo/><Properties>{props(1, "Контроль")}'
        '<Comment>Маркер</Comment><Type><v8:Type>xs:boolean</v8:Type><v8:Type>xs:dateTime</v8:Type>'
        '<v8:DateQualifiers><v8:DateFractions>DateTime</v8:DateFractions></v8:DateQualifiers></Type></Properties></Attribute>'
        f'{forms}</ChildObjects></Catalog></MetaDataObject>', encoding="utf8")
    return owner, attr


def exercise(page, url, folder, subscription):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(7000)
    page.goto(url)
    row = page.locator("#tree .label").get_by_text("Задания", exact=True)
    page.fill("#filter", "Задания")
    row.first.click(button="right")
    command = page.locator("#context").get_by_text("Добавить в расширение", exact=False)
    expect(page.locator("#context")).to_be_visible()
    expect(command).to_have_count(0)
    page.keyboard.press("Escape")
    for key, parent in (("Дополнение", "main"), ("Другое", "main"), ("Одиночное", "")):
        page.click("#addProject")
        page.select_option("#wsKind", "extension")
        page.fill("#wsPath", str(folder / key))
        page.select_option("#wsParent", parent)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
    page.fill("#filter", "Задания")
    row.first.click(button="right")
    command.click()
    expect(page.locator("#wsBorrowTarget option")).to_have_count(2)
    page.click("#wsCancel")
    row.first.click()
    page.locator("#objectTabs").get_by_text("Формы", exact=True).click()
    page.locator("#ownerForms [role=option]").first.click(button="right")
    page.locator("#wsMenu").get_by_text("Добавить в расширение", exact=False).click()
    expect(page.locator("#wsBorrowTarget option")).to_have_count(2)
    expect(page.locator("#wsMainAttribute")).to_have_count(0)
    page.click("#wsCancel")
    form = page.locator("#ownerForms [role=option]").first
    form.click()
    page.keyboard.press("Alt+Shift+F2")
    page.select_option("#wsBorrowTarget", label="Другое")
    expect(page.locator("#wsMainAttribute")).to_have_count(0)
    page.click("#wsApply")
    expect(page.locator("#wsDialog")).to_be_hidden()
    expect(page.locator("#filter")).to_have_value("")
    expect(page.locator("#tree .row.selected .label")).to_have_text("Карточка")
    assert page.evaluate("""active.ready && active.mode === 'form' && selected === active.n &&
        projects.forPath(active.path).label === 'Другое'""")
    page.evaluate("window.openReference('Catalogs/Задания.xml')")
    form_path = folder / "Другое/Catalogs/Задания/Forms/Карточка/Ext/Form.xml"
    assert xml(form_path).find("BaseForm") is not None
    assert not list(xml(form_path).iter("Attribute"))
    assert len(xml(folder / "Другое/Catalogs/Задания.xml")[0].findall("ChildObjects/Attribute")) == 1
    data = page.locator("#objectTabs").get_by_text("Данные", exact=True)
    data.click()
    attr = page.locator("#outline .part").get_by_text("Контроль", exact=True)
    dialog = page.locator("#metadataDialog")
    adopted_dialog = page.locator("#metadataDialog.adoptedType")

    def edit_type(adopted):
        attr.dblclick()
        expect(dialog).to_be_visible()
        if adopted:
            expect(adopted_dialog).to_be_visible()
        else:
            expect(adopted_dialog).to_have_count(0)
        expect(page.locator("#metadataCompound")).to_be_visible()

    attr.click(button="right")
    page.locator("#wsMenu").get_by_text("Добавить в расширение", exact=False).click()
    expect(page.locator("#wsBorrowTarget option")).to_have_count(2)
    page.click("#wsCancel")
    attr.click()
    page.keyboard.press("Alt+Shift+F2")
    expect(page.locator("#wsDialog")).to_be_visible()
    page.click("#wsCancel")
    extra = page.locator("#outline .part").get_by_text("Готовность", exact=True)
    extra.click(button="right")
    page.locator("#wsMenu").get_by_text("Добавить в расширение", exact=False).click()
    page.select_option("#wsBorrowTarget", label="Дополнение")
    page.click("#wsApply")
    expect(page.locator("#wsDialog")).to_be_hidden()
    assert page.evaluate("active.mode === 'object' && active.path === 'Catalogs/Задания.xml'")
    target = folder / "Дополнение/Catalogs/Задания.xml"
    assert xml(target)[0].findtext("ChildObjects/Attribute[2]/Properties/Name") == "Готовность"
    assert len(xml(folder / "Одиночное/Catalogs/Задания.xml")[0].findall("ChildObjects/Attribute")) == 1
    for _ in range(2):
        edit_type(False)
        expect(page.locator(".typeMode")).to_have_count(0)
        page.click("#metadataCancel")
    before = target.read_bytes()
    page.fill("#filter", "Задания")
    row.first.click(button="right")
    command.click()
    page.select_option("#wsBorrowTarget", label="Дополнение")
    page.click("#wsApply")
    expect(page.locator("#wsDialog")).to_be_hidden()
    expect(page.locator("#tree .row.selected .label")).to_have_text("Задания")
    assert page.evaluate("""active.ready && active.mode === 'object' && selected === active.n &&
        projects.forPath(active.path).label === 'Дополнение'""")
    data.click()
    expect(extra).to_be_visible()
    edit_type(True)
    mode = lambda name: page.locator(f'[data-type="{name}"] .typeMode')
    expect(mode("boolean")).to_have_value("Check")
    mode("boolean").select_option("Notify")
    page.locator('[data-type="string"] input').check()
    expect(mode("string")).to_have_value("Extend")
    page.fill("#metadataLength", "45")
    expect(mode("dateTime")).to_have_value("Check")
    page.click("#metadataDone")
    expect(page.locator("#metadataDialog")).to_be_hidden()
    assert target.read_bytes() == before
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    item = xml(target)[0].find("ChildObjects/Attribute")
    assert item.findtext("Properties/Comment") == "Маркер"
    assert item.findtext("InternalInfo/PropertyState/State") == "MultiState"
    field = item.find("Properties/Type")
    assert field.findtext("CheckValue/Type") == "xs:dateTime"
    assert field.findtext("NotifyValue/Type") == "xs:boolean"
    assert field.findtext("ExtendValue/StringQualifiers/Length") == "45"
    edit_type(True)
    for key, value in (("string", "Extend"), ("boolean", "Notify"), ("dateTime", "Check")):
        expect(mode(key)).to_have_value(value)
    page.click("#metadataCancel")
    edit_type(True)
    page.locator('[data-type="string"] input').uncheck()
    mode("boolean").select_option("Check")
    page.click("#metadataDone")
    expect(page.locator("#metadataDialog")).to_be_hidden()
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    item = xml(target)[0].find("ChildObjects/Attribute")
    assert item.find("InternalInfo/PropertyState") is None
    assert [x.text for x in item.findall("Properties/Type/Type")] == ["xs:dateTime", "xs:boolean"]

    page.fill("#filter", subscription)
    page.locator("#tree .label").get_by_text(subscription, exact=True).click()
    sources = page.locator('#objectPage [title="Выбрать источники"]')
    for _ in range(2):
        sources.click()
        expect(dialog).to_be_visible()
        expect(adopted_dialog).to_have_count(0)
        expect(page.locator("#metadataCompound")).to_be_hidden()
        page.click("#metadataCancel")
    page.fill("#filter", "Задания")
    row.first.click()
    data.click()
    edit_type(False)
    page.click("#metadataCancel")
    assert not errors, errors


if __name__ == "__main__":
    with TemporaryDirectory() as temp, sync_playwright() as playwright:
        base = Path(temp)
        subscription = synthetic_name()
        ids = fixture(base / "Основа", subscription=subscription)
        for label in ("Дополнение", "Другое", "Одиночное"):
            fixture(base / label, True, ids)
        original = (base / "Основа/Catalogs/Задания.xml").read_bytes()
        with reader(base / "Основа") as url:
            browser = launch(playwright)
            exercise(browser.new_page(viewport={"width": 1500, "height": 930}), url, base, subscription)
            browser.close()
        assert (base / "Основа/Catalogs/Задания.xml").read_bytes() == original
        print("Extension type modes and command routing OK")
