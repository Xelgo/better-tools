"""The window of an external file: the first main schema of a report and the types of the linked configuration."""

import unittest

from test_mcp_modules import McpArea, PURPOSE
from check_forms import descriptor, expect, write
from metadata import xml

SCHEMA = "ОсновнаяСхемаКомпоновкиДанных"
FORM = "Обмен/Forms/Карточка/Ext/Form.xml"


class ExternalWindow(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / "Учёт"
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт", "<Catalog>Сотрудники</Catalog>"))
        write(self.main, "Catalogs/Сотрудники.xml", descriptor("Catalog", "Сотрудники"))
        self.attach("configuration", self.main)

    def external(self, kind, name, owner="main"):
        write(self.folder, name + ".xml", descriptor(kind, name))
        return self.attach("external", self.folder / (name + ".xml"), owner=owner)

    def menu(self, page, name, item):
        page.locator("#tree .row").filter(has_text=name).last.click(button="right")
        page.locator("#context").get_by_text(item, exact=True).click()

    def test_first_main_schema(self):
        self.external("ExternalReport", "Остатки")
        self.external("ExternalDataProcessor", "Обмен")
        report = self.folder / "Остатки.xml"
        with self.page() as page:
            self.menu(page, "Остатки", "Свойства")
            page.locator("#objectPage").get_by_text("Создать схему…").click()
            expect(page.locator("#metadataName")).to_have_value(SCHEMA)
            expect(page.locator("#metadataSynonym")).to_be_hidden()
            page.click("#metadataDone")
            expect(page.locator("#metadataDialog")).to_be_hidden()
            expect(page.locator("#dcs")).to_be_visible()
            root = xml(report)[0]
            self.assertEqual(root.findtext("Properties/MainDataCompositionSchema"),
                             f"ExternalReport.Остатки.Template.{SCHEMA}")
            self.assertEqual([item.text for item in root.findall("ChildObjects/Template")], [SCHEMA])
            self.assertTrue((self.folder / f"Остатки/Templates/{SCHEMA}/Ext/Template.xml").is_file())
            saved = report.read_bytes()

            self.menu(page, "Обмен", "Создать · Макет…")
            expect(page.locator("#metadataTemplate option")).to_have_count(1)
            page.click("#metadataCancel")
            self.menu(page, "Остатки", "Создать · Макет…")
            page.select_option("#metadataTemplate", "DataCompositionSchema")
            page.fill("#metadataName", "Вторая")
            page.click("#metadataDone")
            expect(page.locator("#metadataError")).to_contain_text("уже назначена основная СКД")
            page.click("#metadataCancel")
            self.assertEqual(report.read_bytes(), saved)

            self.menu(page, "Остатки", "Свойства")
            page.locator("#objectPage").get_by_text(SCHEMA, exact=True).click()
            expect(page.locator("#dcs")).to_be_visible()

    def extend(self):
        addon = self.folder / "Прокат"
        write(addon, "Configuration.xml", descriptor(
            "Configuration", "Прокат", "<Catalog>Сотрудники</Catalog><Catalog>ТД_Инструменты</Catalog>", PURPOSE))
        for name in ("Сотрудники", "ТД_Инструменты"):
            write(addon, f"Catalogs/{name}.xml", descriptor("Catalog", name))
        self.attach("extension", addon, owner="main")

    def form(self, owner="main"):
        key = self.external("ExternalDataProcessor", "Обмен", owner)
        reply = self.ask("create_metadata", "Обмен", fqn="ExternalDataProcessor.Обмен.Form.Карточка")
        self.assertNotIn("error", reply)
        return f"@{key}/Обмен/Forms/Карточка.xml"

    def types(self, page, path):
        page.evaluate("path => window.openReference(path)", path)
        page.wait_for_function("active?.ready && active.mode === 'form'")
        page.locator('#dataTabs [data-pane="Реквизиты"]').click()
        page.click("#addFormAttribute")
        page.fill("#metadataName", "Исполнитель")
        return page.locator("#metadataTypes")

    def test_types_of_the_linked_configuration(self):
        self.extend()
        path = self.form()
        with self.page() as page:
            types = self.types(page, path)
            page.fill("#metadataSearch", "Инструмент")
            expect(types).to_contain_text("Есть только в расширении: ТД_Инструменты")
            expect(types.locator('input[value$="ТД_Инструменты"]')).to_have_count(0)
            page.fill("#metadataSearch", "Сотруд")
            choice = types.locator('input[value="CatalogRef.Сотрудники"]')
            expect(choice).to_have_count(1)
            page.fill("#metadataSearch", "")
            types.locator('[data-toggle="CatalogRef"]').click()
            choice.check()
            page.click("#metadataDone")
            expect(page.locator("#metadataDialog")).to_be_hidden()
            page.click("#save")
            page.wait_for_function("active.ready && !active.dirty && !active.saving")
        attribute = xml(self.folder / FORM).find("Attributes/Attribute[@name='Исполнитель']")
        self.assertEqual(attribute.findtext("Type/Type"), "cfg:CatalogRef.Сотрудники")

    def test_type_of_an_object_attribute(self):
        self.extend()
        self.external("ExternalDataProcessor", "Обмен")
        own = dict(fqn="ExternalDataProcessor.Обмен.Attribute.Исполнитель")
        refused = self.ask("create_metadata", "Обмен", **own,
                           properties=[dict(name="type", value="CatalogRef.ТД_Инструменты")])
        self.assertIn("Выберите существующий объект", str(refused))
        reply = self.ask("create_metadata", "Обмен", **own,
                         properties=[dict(name="type", value="CatalogRef.Сотрудники")])
        self.assertNotIn("error", reply)
        raw = (self.folder / "Обмен.xml").read_text("utf-8-sig")
        self.assertIn("cfg:CatalogRef.Сотрудники", raw)
        self.assertIn("xmlns:cfg=", raw)

    def test_without_configuration(self):
        path = self.form(owner="")
        with self.page() as page:
            types = self.types(page, path)
            types.locator('[data-toggle="CatalogRef"]').click()
            expect(types).to_contain_text("Внешний объект не связан с конфигурацией")
            page.fill("#metadataSearch", "Сотрудники")
            expect(types).to_contain_text("Внешний объект не связан с конфигурацией")


if __name__ == "__main__":
    unittest.main()
