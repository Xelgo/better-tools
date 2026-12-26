"""Navigator commands against disposable XML, both direct and linked."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch


def exercise(browser, base, linked):
    root = base / "source"
    catalog = name()
    data = project(root, extra=f"<Catalog>{catalog}</Catalog>")
    write(root, f"Catalogs/{catalog}.xml", descriptor("Catalog", catalog, properties="<Characteristics/>"))
    write(root, f"Documents/{data['doc']}/Ext/ObjectModule.bsl", f"Ссылка = Справочники.{catalog}.ПустаяСсылка();")
    workspace = base / "workspace" if linked else root
    workspace.mkdir(exist_ok=True)
    errors = []
    with reader(workspace) as url:
        page = browser.new_page(viewport={"width": 1360, "height": 780})
        page.set_default_timeout(6000)
        page.on("pageerror", lambda ex: errors.append(str(ex)))
        page.goto(url)
        if linked:
            page.click("#addProject")
            page.select_option("#wsKind", "configuration")
            page.fill("#wsPath", str(root))
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
        else:
            page.wait_for_selector("#tree .row")
        tree, menu = page.locator("#tree"), page.locator("#context")
        key = page.keyboard.press

        def row(label):
            return tree.get_by_text(label, exact=True).first

        def select(label):
            row(label).click()
            expect(tree.locator(".selected .label")).to_have_text(label)

        def check(kind, new=None, shortcut="Insert"):
            key(shortcut)
            expect(page.locator("#metadataDialog")).to_be_visible()
            expect(page.locator("#metadataKind")).to_have_value(kind)
            if new:
                page.fill("#metadataName", new)
                page.click("#metadataDone")
                expect(tree.locator(".selected .label")).to_have_text(new)
            else:
                key("Escape")

        page.fill("#filter", data["doc"])
        select(data["doc"])
        page.click("#locate")
        row(data["doc"]).click(button="right")
        menu.locator('[data-submenu="add"]').hover()
        expect(menu.locator('[role="menu"] button span')).to_have_text(
            ["Реквизит", "Форма", "Табличная часть", "Макет", "Команда", "Документ"])
        key("Escape")
        check("Document")
        select("Реквизиты")
        check("Attribute")
        select(data["attr"])
        check("Attribute")
        select("Табличные части")
        check("TabularSection")
        select(data["table"])
        row(data["table"]).click(button="right")
        menu.locator('[data-submenu="add"]').hover()
        expect(menu.locator('[role="menu"] button').first).to_contain_text("Ins")
        menu.locator('[role="menu"] button').last.click()
        expect(page.locator("#metadataKind")).to_have_value("TabularSection")
        key("Escape")
        new, other = name(), name()
        select(data["table"])
        check("ColumnAttribute", new)
        check("ColumnAttribute", other)
        doc = root / "Documents" / (data["doc"] + ".xml")
        assert new not in doc.read_text("utf-8-sig")
        page.click("#undoDraft")
        expect(row(other)).to_have_count(0)
        page.click("#redoDraft")
        select(other)
        key("Control+Shift+ArrowUp")
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        columns = ET.parse(doc).findall(".//TabularSection/ChildObjects/Attribute/Properties/Name")
        assert [e.text for e in columns][-2:] == [other, new]
        select(data["table"])
        key("F9")
        copied = name()
        page.fill("#treeCopyName", copied)
        page.click("#wsApply")
        expect(tree.locator(".selected .label")).to_have_text(copied)
        key("Delete")
        expect(page.locator("#attributeConfirm")).to_be_enabled()
        page.click("#attributeConfirm")
        expect(row(copied)).to_have_count(0)
        page.click("#undoDraft")
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        sections = ET.parse(doc).findall(".//TabularSection")
        assert len(sections) == 2 and sections[0].get("uuid") != sections[1].get("uuid")
        assert len(sections[1].findall("ChildObjects/Attribute")) == len(columns)
        select(data["doc"])
        key("F9")
        duplicate = name()
        page.fill("#treeCopyName", duplicate)
        page.click("#wsApply")
        expect(row(duplicate)).to_be_visible()
        clone = root / "Documents" / (duplicate + ".xml")
        assert ET.parse(clone).findtext(".//DefaultObjectForm") == "Document." + duplicate + ".Form." + data["form"]
        select(duplicate)
        key("Control+Shift+ArrowUp")
        page.wait_for_function("name => projects.objects('Document')[0].label === name", arg=duplicate)
        assert ET.parse(root / "Configuration.xml").findtext(".//ChildObjects/Document") == duplicate
        select(data["doc"])
        row(data["doc"]).click(button="right")
        menu.locator('[data-command="treeReferences"]').click()
        expect(page.locator("#attributeReview")).to_be_visible()
        expect(page.locator("#attributeConfirm")).to_be_hidden()
        expect(page.locator("#attributeProgress")).to_contain_text("Проверено")
        key("Escape")
        row(data["doc"]).click(button="right")
        menu.locator('[data-command="treeLinks"]').click()
        expect(page.locator("#wsFields .treeLink")).to_contain_text(catalog)
        key("Escape")
        select(data["doc"])
        key("Alt+Shift+Enter")
        expect(page.locator("#wsFields input").first).to_have_value("Document." + data["doc"])
        key("Escape")
        page.click("#ideSettings")
        binding = page.locator('[data-binding="treeAdd"]')
        binding.click()
        key("F2")
        expect(page.locator("#wsError")).to_contain_text("уже назначено")
        key("Backspace")
        expect(binding).to_have_text("Назначить")
        page.click('[data-reset="treeAdd"]')
        expect(binding).to_have_text("Ins")
        binding.click()
        key("Control+Insert")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.reload()
        page.wait_for_function("active?.ready")
        page.fill("#filter", data["doc"])
        select(data["doc"])
        key("Insert")
        expect(page.locator("#metadataDialog")).to_be_hidden()
        check("Document", shortcut="Control+Insert")
        page.fill("#filter", catalog)
        select(catalog)
        row(catalog).click(button="right")
        expect(menu.get_by_text("Открыть основную форму группы", exact=True)).to_be_visible()
        check("Catalog", shortcut="Control+Insert")
        def dialog(command):
            row(catalog).click(button="right")
            menu.locator(f'[data-command="{command}"]').click()
            expect(page.locator("#wsDialog")).to_be_visible()

        def accept():
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()

        dialog("treeIndexes")
        key("Control+Insert")
        expect(page.locator("#indexList input")).to_be_visible()
        page.locator('[data-available="Code"]').dblclick()
        page.locator('[data-available="Ref"]').dblclick()
        page.click('[data-fields="additional"]')
        page.locator('[data-available="DeletionMark"]').dblclick()
        accept()
        ext = root / "Catalogs" / catalog / "Ext"
        index = ET.parse(ext / "AdditionalIndexes.xml")
        assert [e.text for e in index.findall(".//{*}IndexedFields/{*}Field")] == ["Code", "Ref"]
        assert index.findtext(".//{*}AdditionalFields/{*}Field") == "DeletionMark"
        dialog("treeIndexes")
        expect(page.locator("[data-picked]")).to_have_count(3)
        page.locator("#indexList button").first.dblclick()
        page.fill("#indexList input", name())
        assert not page.evaluate('window.dispatchEvent(new Event("beforeunload", {cancelable: true}))')
        key("Enter")
        index_path = ext / "AdditionalIndexes.xml"
        changed = index_path.read_bytes() + b"\n"
        index_path.write_bytes(changed)
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("изменилось на диске")
        assert index_path.read_bytes() == changed
        key("Escape")
        expect(page.locator("#wsError")).to_contain_text("ещё раз Esc")
        key("Escape")
        dialog("treeHelp")
        page.fill("#helpSource", "<html><body>Проверка</body></html>")
        key("ControlOrMeta+s")
        expect(page.locator("#wsDialog")).to_be_hidden()
        assert "Проверка" in (ext / "Help/ru.html").read_text("utf-8-sig")
        dialog("treeHelp")
        expect(page.locator("#helpSource")).to_have_value("<html><body>Проверка</body></html>")
        key("Escape")
        dialog("treeCharacteristics")
        page.click("#characteristicAdd")
        key("Escape")
        expect(page.locator("#wsError")).to_contain_text("ещё раз Esc")
        for selector in ["types", "values"]:
            page.fill(f'[data-source="{selector}"]', "Catalog." + catalog)
            page.locator(f'[data-source="{selector}"]').blur()
        for k, field in [("KeyField","Ref"), ("ObjectField","Ref"), ("TypeField","Code"), ("ValueField","Description")]:
            page.select_option(f'[data-field="{k}"]', f"Catalog.{catalog}.StandardAttribute.{field}")
        accept()
        dialog("treeCharacteristics")
        expect(page.locator('[data-field="ValueField"]')).to_have_value(f"Catalog.{catalog}.StandardAttribute.Description")
        source = page.locator('[data-source="types"]')
        saved = source.input_value()
        source.fill(name())
        key("Escape")
        expect(page.locator("#wsError")).to_contain_text("ещё раз Esc")
        source.fill(saved)
        key("Escape")
        expect(page.locator("#wsDialog")).to_be_hidden()
        assert not errors, errors
        assert not (root / ".build").exists()
        if linked:
            assert not (root / ".metadata").exists()
        page.close()
    print("linked" if linked else "direct", "OK", flush=True)


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with sync_playwright() as pw:
        browser = launch(pw)
        for linked in (False, True):
            with TemporaryDirectory() as temp:
                exercise(browser, Path(temp), linked)
        browser.close()
