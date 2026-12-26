"""Browser check of metadata markers and UUID navigation across three isolated projects."""
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import expect, name, reader, sync_playwright, write
from clean_dump import launch
from check_extension_borrow import describe, descriptor, files
from extension_borrow import borrow
from metadata import Dump


def exercise(folder):
    unrelated, source, target = [folder / tag for tag in ("first", "linked", "extension")]
    owner, field, form, tab, column, own, local_attr, local_form, common, enum, value = (name() for _ in range(11))
    another = name()
    path = f"Catalogs/{owner}.xml"
    form_path = f"Catalogs/{owner}/Forms/{form}.xml"
    common_path = f"CommonForms/{common}.xml"
    enum_path = f"Enums/{enum}.xml"
    flag = "<Type><v8:Type>xs:boolean</v8:Type></Type>"
    layout = f'<Form version="2.21"><AutoCommandBar id="-1" name="{name()}"/><Attributes/></Form>'

    for root in (unrelated, source):
        # Same labels and addresses in two configurations with different UUIDs.
        describe(root, "Configuration.xml", descriptor("Configuration", name(), children=(
            f"<CommonForm>{common}</CommonForm><Catalog>{owner}</Catalog><Enum>{enum}</Enum>")))
        describe(root, path, descriptor("Catalog", owner, "<DescriptionLength>55</DescriptionLength>",
            descriptor("Attribute", another, flag) + descriptor("Attribute", field, flag)
            + descriptor("TabularSection", tab, children=(
                descriptor("Attribute", name(), flag) + descriptor("Attribute", column, flag)))
            + f"<Form>{form}</Form>"))
        describe(root, enum_path, descriptor("Enum", enum, children=(
            descriptor("EnumValue", name()) + descriptor("EnumValue", value))))
        for kind, key, rel in (("Form", form, form_path), ("CommonForm", common, common_path)):
            describe(root, rel, descriptor(kind, key, "<FormType>Managed</FormType>"))
            write(root, rel[:-4] + "/Ext/Form.xml", layout)
    describe(target, "Configuration.xml", descriptor("Configuration", name(),
             "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>", f"<Catalog>{own}</Catalog>"))
    describe(target, f"Catalogs/{own}.xml", descriptor("Catalog", own))

    base, ext = Dump(source), Dump(target)
    cases = [
        (path, "Catalog", owner, ""),
        (path, "Attribute", field, "0.0.1.1"),
        (path, "TabularSection", tab, "0.0.1.2"),
        (path, "Attribute", column, "0.0.1.2.1.1"),
        (form_path, "Form", form, ""),
        (common_path, "CommonForm", common, ""),
        (enum_path, "EnumValue", value, "0.0.1.1"),
    ]
    for rel, kind, key, ref in cases:
        borrow(base, ext, rel, dict(kind=kind, name=key, ref=ref))
    original = (target / path).read_text("utf-8-sig")
    write(target, path, original.replace("<ChildObjects>", "<ChildObjects>" +
          descriptor("Attribute", local_attr, flag) + f"<Form>{local_form}</Form>", 1))
    local_path = f"Catalogs/{owner}/Forms/{local_form}.xml"
    describe(target, local_path, descriptor("Form", local_form, "<FormType>Managed</FormType>"))
    write(target, local_path[:-4] + "/Ext/Form.xml", layout)
    before = [files(root) for root in (unrelated, source, target)]

    with reader(unrelated) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1570, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(7000)

        def post(reject=False, **body):
            revision = page.request.get(url + "/api/workspace").json()["revision"]
            response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
                                         data=dict(revision=revision, **body))
            if reject:
                assert response.status == 400, response.text()
            else:
                assert response.ok, response.text()
                return response.json()

        linked = post(op="project", path=str(source), kind="configuration", owner="")["projects"][-1]["id"]
        extension = post(op="project", path=str(target), kind="extension", owner=linked)["projects"][-1]["id"]
        prefix = "@" + extension + "/"
        page.goto(url)
        expect(page.locator(".projectRow")).to_have_count(3)
        selected = page.locator("#tree .row.selected")
        marker = selected.locator(".baseFormMark")
        action = page.locator("#context").get_by_text("Перейти к оригиналу", exact=True)

        def select(rel, key):
            # Expand the virtualized branch via the navigator. Use the real row for context actions.
            ref = page.evaluate("""async ([path, label]) => {
                const owner = await resolveFileNode(path);
                if (owner.label !== label) await expand(owner);
                const node = owner.label === label ? owner : walkTree(owner.children, n => n.label === label);
                locate(node);
                return node.ref || "";
            }""", [prefix + rel, key])
            expect(selected.locator(".label")).to_have_text(key)
            return ref

        for rel, key in [(f"Catalogs/{own}.xml", own), (path, local_attr), (local_path, local_form)]:
            select(rel, key)
            expect(marker).to_have_count(0)
            selected.click(button="right")
            expect(page.locator("#context")).to_be_visible()
            expect(action).to_have_count(0)
            page.keyboard.press("Escape")
        for rel, kind, key, ref in cases:
            local_ref = select(rel, key)
            if ref:
                assert local_ref and local_ref != ref, (local_ref, ref)
            assert page.evaluate("treeSelection().extensionOrigin") == "borrowed", (rel, kind)
            result = post(op="original", path=prefix + rel, ref=local_ref, kind=kind, name=key)
            assert result["project"] == linked and result["path"] == "@" + linked + "/" + rel, result
            assert result["ref"] == ref and result["kind"] == kind, result
            expect(marker).to_be_visible()
            expect(marker).to_have_css("fill", "rgb(255, 203, 40)")
            selected.locator(".label").click(button="right")
            action.click()
            page.wait_for_function("""([id, label, ref]) => active?.ready && active.n.workspaceId === id &&
                treeSelection()?.workspaceId === id && treeSelection()?.label === label &&
                (ref ? active.ref === ref : active.n.label === label)""", arg=[linked, key, ref])
            expect(selected.locator(".label")).to_have_text(key)
            expect(marker).to_have_count(0)
            if ref:
                assert page.evaluate("active.byId.get(active.ref).name") == key
        def card(prefix, tab):
            page.evaluate("path => window.openReference(path)", prefix + path)
            page.locator("#objectTabs").get_by_text(tab, exact=True).click()

        def field_row(key):
            return page.locator("#outline [data-ref]").filter(has=page.get_by_text(key, exact=True))

        jump = page.locator("#wsMenu").get_by_text("Перейти к оригиналу", exact=True)
        card(prefix, "Данные")
        expect(field_row(local_attr).locator(".baseFormMark")).to_have_count(0)
        expect(field_row(field).locator(".baseFormMark")).to_be_visible()
        field_row(field).click(button="right")
        jump.click()
        page.wait_for_function("id => active?.n.workspaceId === id && active.ref === '0.0.1.1'", arg=linked)
        card(prefix, "Формы")
        forms = page.locator("#ownerForms [role=option]")
        expect(forms.filter(has_text=local_form).locator(".baseFormMark")).to_have_count(0)
        expect(forms.filter(has_text=form).locator(".baseFormMark")).to_be_visible()
        forms.filter(has_text=form).click(button="right")
        jump.click()
        page.wait_for_function("([id,key]) => active?.n.workspaceId === id && active.n.label === key", arg=[linked,form])
        assert [files(root) for root in (unrelated, source, target)] == before
        # Newly adopted items must acquire their markers in the current workspace.
        card("@" + linked + "/", "Данные")
        field_row(another).click(button="right")
        page.locator("#wsMenu").get_by_text("Добавить в расширение").click()
        expect(page.locator("#status")).to_contain_text(another)
        select(path, another)
        expect(marker).to_be_visible()
        selected.locator(".label").click(button="right")
        action.click()
        page.wait_for_function("id => active?.n.workspaceId === id && active.ref === '0.0.1.0'", arg=linked)
        assert page.evaluate("active.byId.get(active.ref).name") == another
        # A different source with an identical path and name cannot be accepted as the original.
        post(op="project", path=str(target), id=extension, owner="main")
        post(reject=True, op="original", path=prefix + path, ref="", kind="Catalog", name=owner)
        # Detaching the project preserves metadata markers but removes navigation.
        post(op="project", path=str(target), id=extension, owner="")
        post(reject=True, op="original", path=prefix + path, ref="", kind="Catalog", name=owner)
        page.reload()
        expect(page.locator(".projectRow")).to_have_count(3)
        page.wait_for_function("active?.ready")
        select(path, owner)
        expect(marker).to_be_visible()
        selected.locator(".label").click(button="right")
        expect(page.locator("#context")).to_be_visible()
        expect(action).to_have_count(0)
        assert not errors, errors
        browser.close()
    assert [files(root) for root in (unrelated, source)] == before[:2]
    assert another.encode() in (target / path).read_bytes()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory).resolve())
    print("OK: adopted metadata markers and navigation to the linked original by UUID")
