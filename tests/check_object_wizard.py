"""Rename a Designer object from its property and verify the entire published tree."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import attribute_rename
import project_writes
from metadata import Dump, xml
from projects import Workspace
from storage import workspace_scope

from check_bsl_extension import update_project
from check_extension_borrow import describe, descriptor, files
from check_forms import expect, reader, sync_playwright, write
from clean_dump import field, launch


def fixture(root):
    describe(root, "Configuration.xml", descriptor("Configuration", "Проект", children=
             "<Catalog>Товары</Catalog><Catalog>Партнеры</Catalog><Document>Товары</Document><Role>Доступ</Role>"))
    describe(root, "Documents/Товары.xml", descriptor("Document", "Товары"))
    describe(root, "Roles/Доступ.xml", descriptor("Role", "Доступ"))
    write(root, "Roles/Доступ/Ext/Rights.xml",
          "<Rights><object><name>Catalog.Товары.Attribute.Код</name></object></Rights>")
    card = descriptor("Catalog", "Товары", "<Comment>Catalog.Товары</Comment>"
                      "<DefaultObjectForm>Catalog.Товары.Form.Карточка</DefaultObjectForm>",
                      "<Form>Карточка</Form>")
    describe(root, "Catalogs/Товары.xml", card.replace("<Properties>",
             '<InternalInfo><xr:GeneratedType name="CatalogRef.Товары"/></InternalInfo><Properties>'))
    describe(root, "Catalogs/Товары/Forms/Карточка.xml", descriptor("Form", "Карточка"))
    write(root, "Catalogs/Товары/Forms/Карточка/Ext/Form.xml",
          "<Form><Attributes><Attribute><Type>cfg:CatalogObject.Товары</Type></Attribute></Attributes></Form>")
    describe(root, "Catalogs/Партнеры.xml", descriptor("Catalog", "Партнеры",
             children=field("Товары").replace("xs:string", "cfg:CatalogRef.Товары")))
    write(root, "Catalogs/Товары/Ext/ObjectModule.bsl",
          'А = Справочники.Товары.ПустаяСсылка();\nБ = Документы.Товары.ПустаяСсылка();\n'
          'В = "ВЫБРАТЬ * ИЗ Справочник.Товары"; // Товары\n')
    asset = root / "Catalogs/Товары/Templates/Макет/Ext/Template.bin"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(bytes(range(256)))
    return asset


def rollback(folder):
    root = folder / "Проект"
    describe(root, "Configuration.xml", descriptor("Configuration", "Проект", children=
             "<CommonModule>Старый</CommonModule><Catalog>Справочник</Catalog>"))
    describe(root, "CommonModules/Старый.xml", descriptor("CommonModule", "Старый"))
    describe(root, "Catalogs/Справочник.xml", descriptor("Catalog", "Справочник"))
    write(root, "CommonModules/Старый/Ext/Module.bsl", "Процедура Тест() Экспорт\nКонецПроцедуры")
    other = "Catalogs/Справочник/Ext/ObjectModule.bsl"
    write(root, other, "Старый.Тест(); // Старый")
    ws = Workspace(Dump(root), index=folder / "profile/workspaces/test.json")
    try:
        with workspace_scope(ws):
            args = dict(path="CommonModules/Старый.xml", wizard=True, objectRename=True, fqn="CommonModule.Старый")
            review = attribute_rename.run(ws, args)
            assert [r.get("confirmed", False) for r in review["attention"]] == [True, False]
            args.update(newName="Новый", confirmed=True, revision=review["revision"],
                        reviewToken=review["reviewToken"], selected=[0])
            put = project_writes.put
            before = files(root)

            def fail(path, old, new, **kwargs):
                if kwargs.get("record") and new is None and path.suffix == ".bsl":
                    raise OSError("Сбой при снятии старого пути")
                put(path, old, new, **kwargs)

            with patch.object(project_writes, "put", side_effect=fail):
                try:
                    attribute_rename.run(ws, args, apply=True)
                except OSError as error:
                    assert "Сбой при снятии" in str(error)
                else:
                    raise AssertionError("Не проверен откат")
            assert files(root) == before
            assert not (root / "CommonModules/Новый").exists()
            with patch.object(attribute_rename.Plan, "candidates", side_effect=AssertionError("Повторный поиск")), \
                    patch.object(attribute_rename.Plan, "module_rows", side_effect=AssertionError("Повторный разбор BSL")):
                attribute_rename.run(ws, args, apply=True)
            assert (root / "CommonModules/Новый/Ext/Module.bsl").is_file()
            assert (root / other).read_text("utf-8-sig") == "Новый.Тест(); // Старый"
    finally:
        ws.close()


def scenario(browser, folder, separate):
    root = folder / "Проект"
    workspace = folder / "Область" if separate else root
    workspace.mkdir(parents=True)
    asset = fixture(root)
    card = root / "Catalogs/Товары.xml"
    uid = xml(card)[0].get("uuid")
    before = files(root)
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(e.stack))
    with reader(workspace) as url:
        if separate:
            update_project(page, url, root, kind="configuration")
        headers = {"Origin": url, "X-1C-Editor": "1"}
        target = dict(path="Catalogs/Товары.xml", fqn="Catalog.Товары", wizard=True, objectRename=True)
        def post(data, apply=False):
            return page.request.post(url + "/api/attribute-rename" + ("" if apply else "-review"),
                                     headers=headers, data=target | data)
        response = post({})
        assert response.ok, response.text()
        review = response.json()
        request = dict(confirmed=True, reviewToken=review["reviewToken"], revision=review["revision"],
                       selected=[0], newName="Изделия")
        assert not post(request | dict(newName="Партнеры"), True).ok
        assert not post(request | dict(newName="../Выход"), True).ok
        assert not post(request | dict(fqn="Document.Товары"), True).ok
        asset.unlink()
        assert not post(request, True).ok
        asset.write_bytes(b"changed")
        assert not post(request, True).ok
        asset.write_bytes(bytes(range(256)))
        assert files(root) == before
        page.goto(url)
        page.fill("#filter", "Товары")
        page.locator("#tree .label", has_text="Товары").first.click()
        button = page.locator('#palette [data-key="Name"] button').first
        button.click(timeout=5000)
        expect(page.locator("#renameHeading")).to_have_text("Переименование объекта")
        expect(page.locator("#renameOld")).to_have_value("Товары")
        page.keyboard.press("Escape")
        assert files(root) == before
        button.click()
        page.fill("#renameNew", "Изделия")
        expect(page.locator("#renameOwner")).to_contain_text("Catalogs/Товары.xml → Catalogs/Изделия.xml")
        boxes = page.locator("#renameList input:enabled")
        expect(boxes).to_have_count(4)
        assert boxes.evaluate_all("boxes => boxes.map(b => b.checked)") == [True, False, True, False]
        page.locator("#renameNew").press("ArrowDown")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Shift+ArrowDown")
        page.keyboard.press("Space")
        assert boxes.nth(1).is_checked()
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Space")
        assert not boxes.nth(1).is_checked()
        page.wait_for_function("""() => monaco.editor.getDiffEditors().some(d =>
            d.getModel()?.modified.getValue().includes("Справочники.Изделия."))""")
        page.click("#renameApply")
        expect(page.locator("#renameAttribute")).not_to_be_visible()
        expect(page.locator("#tree .label", has_text="Изделия").first).to_be_visible()
        expect(button).to_contain_text("Изделия")
        assert not card.exists() and not card.with_suffix("").exists()
        new = xml(root / "Catalogs/Изделия.xml")[0]
        assert new.get("uuid") == uid and new.findtext("Properties/Name") == "Изделия"
        assert new.findtext("Properties/Comment") == "Catalog.Товары"
        assert new.find("InternalInfo/GeneratedType").get("name") == "CatalogRef.Изделия"
        assert new.findtext("Properties/DefaultObjectForm") == "Catalog.Изделия.Form.Карточка"
        assert xml(root / "Configuration.xml")[0].findtext("ChildObjects/Catalog") == "Изделия"
        assert xml(root / "Configuration.xml")[0].findtext("ChildObjects/Document") == "Товары"
        assert xml(root / "Roles/Доступ/Ext/Rights.xml").findtext("object/name") == "Catalog.Изделия.Attribute.Код"
        assert xml(root / "Catalogs/Партнеры.xml").findtext(".//Attribute/Properties/Name") == "Товары"
        assert xml(root / "Catalogs/Партнеры.xml").findtext(".//Type/Type") == "cfg:CatalogRef.Изделия"
        assert xml(root / "Catalogs/Изделия/Forms/Карточка/Ext/Form.xml").findtext(".//Type") == "cfg:CatalogObject.Изделия"
        assert (root / "Catalogs/Изделия/Templates/Макет/Ext/Template.bin").read_bytes() == bytes(range(256))
        code = (root / "Catalogs/Изделия/Ext/ObjectModule.bsl").read_text("utf-8-sig")
        assert "Справочники.Изделия." in code and "Документы.Товары." in code
        assert "Справочник.Изделия" in code and "// Товары" in code
        if separate:
            assert not (root / ".metadata").exists()
        assert not errors, errors
    page.close()


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        rollback(Path(tmp) / "rollback")
        browser = launch(pw)
        scenario(browser, Path(tmp) / "direct", False)
        scenario(browser, Path(tmp) / "outside", True)
        browser.close()
    print("Object wizard OK")
