"""The window of an external file: the first main schema of a report."""

import unittest

from test_mcp_modules import McpArea
from check_forms import descriptor, expect, write
from metadata import xml

SCHEMA = "ОсновнаяСхемаКомпоновкиДанных"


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


if __name__ == "__main__":
    unittest.main()
