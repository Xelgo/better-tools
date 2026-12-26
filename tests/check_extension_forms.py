"""Acceptance of adopted managed forms. All sources and extension files are disposable."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.etree import ElementTree as ET
from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch
from app import Dump, document, revision, save
from metadata import xml
from extension_forms import borrowed_form_xml, form_attribute_paths, form_dependencies


def check(base, target):
    data = project(base)
    rel = data["path"] + "/Ext/Form.xml"
    source = base / rel
    original = source.read_bytes()
    target.mkdir()
    for path in ("Configuration.xml", data["path"] + ".xml", "Documents/" + data["doc"] + ".xml"):
        write(target, path, (base / path).read_text(encoding="utf-8-sig"))
    descriptor_path = data["path"] + ".xml"
    uid = xml(base / descriptor_path)[0].get("uuid")
    write(target, descriptor_path, descriptor("Form", data["form"], properties=(
          f"<ObjectBelonging>Adopted</ObjectBelonging><ExtendedConfigurationObject>{uid}</ExtendedConfigurationObject>")))
    simple = borrowed_form_xml(source)
    write(target, rel, simple.decode("utf-8-sig"))
    dump = Dump(target)
    dump.base_configuration = str(base)
    path = dump.path(rel)
    raw = path.read_bytes()
    assert xml(raw).find("BaseForm").get("version") == "2.20"
    assert not list(xml(raw).iter("DataPath")) and not list(xml(raw).iter("Command"))
    assert {x.text for x in xml(raw).iter("CommandName")} == {"0"}
    assert borrowed_form_xml(source, "", raw) == raw
    doc = document(dump, rel, raw)
    assert any(n["name"] == data["main"] for n in doc["baseFormAttributes"])
    field = next(n for n in doc["nodes"] if n["kind"] == "InputField")
    assert field["extensionOrigin"] == "borrowed"
    visibility = next(p["id"] for p in field["props"] if p["key"] == "Visible")
    steps = [dict(attribute=dict(name=name(), type="string")) for _ in range(3)]
    names = [s["attribute"]["name"] for s in steps]
    steps.extend(dict(element=dict(dataPath=n)) for n in names[::2])
    steps[0]["changes"] = {visibility: "false"}
    body = dict(path=rel, revision=revision(raw), changes={}, structure=dict(formSteps=steps))
    preview = save(dump, body, True)
    assert path.read_bytes() == raw and preview["addedElement"] == names[2]
    save(dump, body)
    updated = path.read_bytes()
    assert updated.split(b"<BaseForm")[1] == raw.split(b"<BaseForm")[1]
    root = xml(updated)
    assert root.findtext("ChildItems/InputField/Visible") == "false"
    assert [a.get("id") for a in root.findall("Attributes/Attribute")] == ["1000001", "1000002", "1000003"]
    assert [n.text for n in root.iter("DataPath")] == names[::2]
    saved = document(dump, rel, updated)
    assert all(n["extensionOrigin"] == "own" for n in saved["nodes"] if n["name"] in names)
    paths = form_attribute_paths(source)
    assert data["attr"] in paths and data["table"] + "." + data["columns"][0] in paths
    merged = borrowed_form_xml(source, "Form", updated)
    assert borrowed_form_xml(source, "All", merged) == merged
    assert source.read_bytes() == original
    root = xml(merged)
    assert root.findtext("ChildItems/InputField/Visible") == "false"
    assert root.findtext("BaseForm/ChildItems/InputField/Visible") is None
    assert root.findtext("BaseForm/ChildItems/InputField/DataPath") == data["main"] + "." + data["attr"]
    assert len(root.findall("Attributes/Attribute")) == 4
    assert len(root.findall("BaseForm/Attributes/Attribute")) == 1
    assert ("Document", data["doc"]) in form_dependencies(merged)
    parameter, command = name(), data["command"]
    base_with_parameter = original.replace(b"</Form>", (
        f'<Parameters><Parameter name="{parameter}"/></Parameters></Form>').encode())
    source.write_bytes(base_with_parameter)
    local = updated.replace(b"<BaseForm", (
        f'<Parameters><Parameter name="{parameter.lower()}"/></Parameters><BaseForm').encode(), 1)
    assert [(n["kind"], n["name"]) for n in document(dump, rel, local)["baseFormMembers"]] == [
        ("Command", command)]
    assert path.read_bytes() == updated and source.read_bytes() == base_with_parameter


def check_list(root):
    main, parameter, owner, picture, style, column, query_field = (name() for _ in range(7))
    write(root, "Form.xml", f"""<Form version="2.21">
    <AutoCommandBar name="{name()}" id="-1"/><Events><Event name="OnOpen">{name()}</Event></Events>
    <ChildItems><InputField name="{name()}" id="5"><DataPath>{parameter}</DataPath></InputField>
    <Table name="{name()}" id="7"><DataPath>{main}</DataPath>
    <CommandSet><ExcludedCommand>Copy</ExcludedCommand></CommandSet>
    <Picture><Ref>CommonPicture.{picture}</Ref></Picture><TextColor>style:{style}</TextColor></Table></ChildItems>
    <Attributes><Attribute name="{main}" id="1"><Type><Type>cfg:DynamicList</Type></Type>
    <MainAttribute>true</MainAttribute><UseAlways><Field>{main}.{column}</Field></UseAlways>
    <Settings><MainTable>Catalog.{owner}</MainTable><QueryText>ВЫБРАТЬ
    Строки.{query_field} ИЗ Справочник.{owner} КАК Строки</QueryText></Settings></Attribute>
    <Attribute name="{parameter}" id="2"><Type><Type>cfg:CatalogRef.{owner}</Type></Type></Attribute>
    </Attributes></Form>""")
    source = root / "Form.xml"
    raw = borrowed_form_xml(source, "Form")
    form = xml(raw)
    assert not list(form.iter("Events"))
    visual = borrowed_form_xml(source)
    assert not list(xml(visual).iter("CommandSet"))
    first = borrowed_form_xml(source, "Form", visual, main)
    final = borrowed_form_xml(source, "", first, parameter)
    assert ET.tostring(xml(final).find("BaseForm")) == ET.tostring(form.find("BaseForm"))
    assert xml(final).findtext("ChildItems/Table/CommandSet/ExcludedCommand") == "Copy"
    assert borrowed_form_xml(source, "", final, parameter) == final
    assert {column, query_field} <= form_attribute_paths(source)
    assert {("CommonPicture", picture), ("StyleItem", style), ("Catalog", owner)} <= form_dependencies(raw)
    assert [a.get("name") for a in form.findall("Attributes/Attribute")] == [main, parameter]
    for section in (form.find("Attributes"), form.find("BaseForm/Attributes")):
        ET.indent(section)
    assert ET.tostring(form.find("Attributes")).strip() == ET.tostring(form.find("BaseForm/Attributes")).strip()


def check_palette(folder, all_fields=False):
    base, target = folder / "base", folder / "extension"
    common = name()
    data = project(base, extra=f"<CommonForm>{common}</CommonForm>")
    write(base, f"CommonForms/{common}.xml", descriptor("CommonForm", common,
          properties="<FormType>Managed</FormType>"))
    write(base, f"CommonForms/{common}/Ext/Form.xml", '<Form version="2.20"><ChildItems/></Form>')
    write(target, "Configuration.xml", descriptor("Configuration", name(), properties=
          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    path = data["path"] + ".xml"
    write(base, path, descriptor("Form", data["form"], properties="<FormType>Managed</FormType>"))
    layout = data["path"] + "/Ext/Form.xml"
    document_file = "Documents/" + data["doc"] + ".xml"
    extra, used, unused = name(), name(), name()
    parameter, handler = name(), name()
    source = (base / layout).read_text(encoding="utf-8-sig")
    source = source.replace("</Attributes>",
        f'<Attribute name="{used}" id="2"><Type><Type>xs:boolean</Type></Type></Attribute>'
        f'<Attribute name="{unused}" id="3"><Type><Type>xs:boolean</Type></Type></Attribute></Attributes>')
    source = source.replace("<Pages ", f'<InputField name="{name()}" id="32"><DataPath>{used}</DataPath></InputField><Pages ')
    source = source.replace(
        f'<Command name="{data["command"]}" id="1"/>',
        f'<Command name="{data["command"]}" id="1"><Action>{handler}</Action></Command>')
    source = source.replace("</Form>", f'<Parameters><Parameter name="{parameter}"><Type><Type>xs:boolean</Type>'
                            '</Type></Parameter></Parameters></Form>')
    write(base, layout, source)
    original = (base / document_file).read_text(encoding="utf-8-sig")
    write(base, document_file, original.replace("<Form>",
          f'<Attribute uuid="{uuid4()}"><Properties><Name>{extra}</Name><Type><Type>xs:boolean</Type></Type>'
          '</Properties></Attribute><Form>'))
    saved = {key: (base / key).read_bytes() for key in (layout, document_file, path)}
    with reader(base) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1580, "height": 900})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(8000)
        def post(**body):
            revision = page.request.get(url + "/api/workspace").json()["revision"]
            response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
                                         data=dict(revision=revision, **body))
            assert response.ok, response.text()
            return response.json()

        ext = post(op="project", kind="extension", path=str(target), owner="main")["projects"][-1]["id"]
        page.goto(url)
        expect(page.locator(".projectRow")).to_have_count(2)
        def active_target(descriptor, mode, label):
            expected = "@" + ext + "/" + descriptor
            page.wait_for_function("""([path, mode]) => active?.ready && active.mode === mode &&
                active.n.path === path && selected === active.n""", arg=[expected, mode])
            expect(page.locator("#tree .row.selected .label")).to_have_text(label)
            expect(page.locator("#tree .row.selected")).to_be_in_viewport()
            expect(page.locator("#filter")).to_have_value("")

        def borrow_tree(label):
            page.fill("#filter", label)
            page.wait_for_function("s => treeSearch.query === normalized(s)", arg=label)
            page.locator("#tree .label").get_by_text(label, exact=True).first.click(button="right")
            page.locator("#context").get_by_text("Добавить в расширение", exact=False).click()

        if all_fields:
            borrow_tree(data["doc"])
            active_target(document_file, "object", data["doc"])
            assert not xml(target / document_file)[0].findall("ChildObjects/Attribute")
        page.evaluate("path => window.openReference(path)", document_file)
        page.locator("#objectTabs").get_by_text("Формы", exact=True).click()
        form = page.locator("#ownerForms [role=option]").first
        with page.expect_response(lambda r: r.url == url + "/api/workspace" and r.request.method == "POST") as ack:
            form.click(button="right")
            page.locator("#wsMenu").get_by_text("Добавить в расширение").click()
        assert ack.value.ok, ack.value.text()
        assert not ack.value.request.post_data_json.get("mainAttribute")
        expect(page.locator("#wsDialog")).to_be_hidden()
        # POST завершён до перечитывания дерева. Переходить можно только после обновления UI.
        expect(page.locator("#status")).to_contain_text("Добавлено в расширение")
        assert not list(xml(target / layout).iter("Attribute"))
        assert not xml(target / document_file)[0].findall("ChildObjects/Attribute")
        active_target(path, "form", data["form"])
        if not all_fields:
            panes = page.locator("#dataTabs")
            panes.get_by_text("Команды", exact=True).click()
            commands = page.locator("#formData .inheritedField")
            expect(commands).to_contain_text(data["command"])
            expect(commands).to_contain_text(handler)
            expect(commands.locator("[data-handler]")).to_have_count(0)
            commands.get_by_text(data["command"], exact=True).click()
            expect(page.locator("#subject")).to_contain_text(data["command"])
            expect(page.locator("#palette").get_by_role("button", name="Привязать команду…")).to_have_count(0)
            panes.get_by_text("Параметры", exact=True).click()
            expect(page.locator("#formData .inheritedField")).to_contain_text(parameter)
            page.fill("#dataFilter", "ОтсутствующийПараметр")
            expect(page.locator("#formData .inheritedField")).to_have_count(0)
            panes.get_by_text("Реквизиты", exact=True).click()
        # Selecting a group in the base must keep the newly adopted form available.
        search = page.locator("#filter")
        hints = page.locator("#treeHints [role=option]")
        search.fill("Документ." + data["doc"] + ".")
        hints.filter(has_text="Формы").first.click()
        expect(hints.locator("span")).to_have_text([data["form"]] * 2)
        hints.first.click()
        page.wait_for_function("path => active?.ready && active.n.path === path", arg=path)
        expect(page.locator("#tree .label mark")).to_have_text([data["form"]] * 2)
        search.press("Control+Space")
        expect(hints).to_have_count(2)
        search.press("ArrowDown")
        search.press("Enter")
        page.wait_for_function("path => active?.ready && active.n.path === path", arg="@" + ext + "/" + path)
        expect(page.locator("#tree .label mark")).to_have_text([data["form"]] * 2)
        page.click("#clear")
        active_target(path, "form", data["form"])
        def field(label):
            return page.locator("#formData [data-field]").get_by_text(label, exact=True)
        def attributes():
            root = xml(target / layout)
            names = [n.get("name") for n in root.findall("Attributes/Attribute")]
            assert names == [n.get("name") for n in root.findall("BaseForm/Attributes/Attribute")]
            assert len(names) == len(set(names))
            return set(names)
        menu = page.locator("#context")
        more = "Заимствовать со всеми реквизитами объекта"
        field(data["main"]).click(button="right")
        expect(menu.locator("button span")).to_have_text(["Заимствовать", more, "Свойства"])
        menu.get_by_text(more if all_fields else "Заимствовать", exact=True).click()
        expect(page.locator("#formData .inheritedField").filter(has_text=data["main"])).to_have_count(0)
        expect(page.locator("#formData .mainAttribute")).to_contain_text(data["main"])
        assert attributes() == {data["main"]}
        names = {n.text for n in xml(target / document_file)[0].findall("ChildObjects/Attribute/Properties/Name")}
        assert names == ({data["attr"], extra} if all_fields else {data["attr"]}), names
        field(data["main"]).click(button="right")
        expect(menu.get_by_text("Заимствовать")).to_have_count(0)
        page.click("#dataTitle")
        field(used).click(button="right")
        expect(menu.locator("button span")).to_have_text(["Заимствовать", "Свойства"])
        page.click("#dataTitle")
        field(used).click()
        page.keyboard.press("Alt+Shift+F2")
        expect(page.locator("#formData .inheritedField").filter(has_text=used)).to_have_count(0)
        assert attributes() == {data["main"], used}
        active_target(path, "form", data["form"])
        if not all_fields:
            module = document_file[:-4] + "/Ext/ObjectModule.bsl"
            page.evaluate("path => window.openReference(path)", module)
            page.wait_for_function("path => active.ready && active.path === path", arg=module)
            page.evaluate("""() => active.model.pushEditOperations([], [{
                range: new monaco.Range(1,1,1,1), text: '// Черновик\\n'
            }], () => null)""")
            borrow_tree(data["doc"])
            expect(page.locator("#status")).to_contain_text("Сначала сохраните")
            assert page.evaluate("path => active.path === path && active.dirty", module)
            for _ in range(2):
                borrow_tree(common)
                active_target(f"CommonForms/{common}.xml", "form", common)
                assert page.evaluate("tabs.filter(t => t.key === active.key).length") == 1
                page.evaluate("path => window.openReference(path)", document_file)
            assert page.evaluate("""path => tabs.some(t => t.path === path && t.dirty &&
                t.model.getLineContent(1) === '// Черновик')""", module)
            page.evaluate("path => tabs.find(t => t.path === path).model.undo()", module)
        page.reload()
        expect(page.locator(".projectRow")).to_have_count(2)
        page.evaluate("path => window.openReference(path)", "@" + ext + "/" + path)
        for label in (data["main"], used, unused):
            expect(field(label)).to_have_count(1)
        expect(page.locator("#formData .inheritedField")).to_have_count(1)
        field(used).click(button="right")
        expect(menu.get_by_text("Заимствовать")).to_have_count(0)
        assert attributes() == {data["main"], used}
        # Only attributes of the extension itself can be saved: a source attribute has to be borrowed first.
        own = name()
        write(target, layout, (target / layout).read_text(encoding="utf-8-sig").replace("</Attributes>",
              f'<Attribute name="{own}" id="1000009"><Type><Type>xs:boolean</Type></Type></Attribute></Attributes>', 1))
        page.reload()
        expect(page.locator(".projectRow")).to_have_count(2)
        page.evaluate("path => window.openReference(path)", "@" + ext + "/" + path)
        expect(field(own)).to_have_count(1)
        page.evaluate("""() => {
            active.changes[active.doc.nodes[0].props.find(p => p.key === "SaveDataInSettings").id] = "UseList";
            paintOutline(active);
        }""")
        def box(path):
            return page.locator(f'#formData [data-saved="{path}"]')
        expect(box(unused)).to_be_disabled()
        for label in (own, used):
            expect(box(label)).to_be_enabled()
        assert all((base / key).read_bytes() == raw for key, raw in saved.items())
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        root = Path(folder)
        check(root / "base", root / "extension")
        check_list(root)
        check_palette(root / "browser")
        check_palette(root / "all", all_fields=True)
    print("OK: extension form projection, bindings, edits, source safety and repeated adoption")
