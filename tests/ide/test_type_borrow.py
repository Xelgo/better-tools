"""The type picker borrows a reference without leaving the attribute draft."""

import unittest

from test_module_panel import Browser, descriptor, expect, wait_for_ide, write


class TypeBorrow(Browser):
    def test_borrow_from_search(self):
        self.root = self.folder / "main"
        ext = self.folder / "extension"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт",
              "<Catalog>Сотрудники</Catalog><Catalog>Отделы</Catalog>"))
        write(self.root, "Catalogs/Отделы.xml", descriptor("Catalog", "Отделы"))
        write(self.root, "Catalogs/Сотрудники.xml", descriptor(
            "Catalog", "Сотрудники", "<Attribute><Properties><Name>Номер</Name></Properties></Attribute>",
            "<Owners><xr:Item>Catalog.Отделы</xr:Item></Owners>"))
        write(ext, "Configuration.xml", descriptor(
            "Configuration", "Дополнение", "<Document>Доп_Заказ</Document>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        path = "Documents/Доп_Заказ.xml"
        write(ext, path, descriptor("Document", "Доп_Заказ"))
        with self.session() as page:
            page.evaluate("""path => projects.post({op:"project", kind:"extension", owner:"main", path})""", str(ext))
            page.reload()
            wait_for_ide(page)
            page.fill("#filter", "Доп_Заказ")
            page.locator("#tree").get_by_text("Доп_Заказ", exact=True).first.click()
            page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
            page.evaluate("""() => {
                const group = projects.group;
                window.readGroups = [];
                projects.group = (...args) => { readGroups.push(args[0]); return group(...args); };
            }""")
            page.click("#addField")
            page.select_option("#metadataKind", "Attribute")
            page.fill("#metadataName", "Исполнитель")
            page.fill("#metadataSynonym", "Ответственный")
            page.fill("#metadataComment", "Для печати")
            page.click('#metadataTypes [data-toggle="CatalogRef"]')
            warning = page.get_by_text('"Добавить в расширение" сразу запишет файлы. Если нажать "Отмена", объект останется в расширении.', exact=True)
            expect(warning).to_be_hidden()
            expect(page.locator("#metadataTypes")).not_to_contain_text("Сотрудники")
            self.assertNotIn("Catalog", page.evaluate("readGroups"))
            page.fill("#metadataSearch", "Сотруд")
            types = page.locator("#metadataTypes")
            expect(types).to_contain_text("Основная конфигурация")
            expect(types).to_contain_text("Сотрудники")
            choice = types.locator('input[value="CatalogRef.Сотрудники"]')
            expect(choice).to_have_count(0)
            expect(warning).to_be_visible()
            expect(page.locator("#metadataHint")).not_to_contain_text("черновике")
            self.assertFalse((ext / "Catalogs/Сотрудники.xml").exists())
            borrow = types.get_by_role("button", name="Добавить в расширение")
            borrow.click()
            expect(choice).to_be_checked()
            expect(warning).to_be_hidden()
            expect(page.locator("#metadataHint")).to_contain_text("черновике")
            expect(borrow).to_have_count(0)
            expect(page.locator("#metadataSearch")).to_have_value("Сотруд")
            expect(page.locator("#metadataName")).to_have_value("Исполнитель")
            expect(page.locator("#metadataSynonym")).to_have_value("Ответственный")
            expect(page.locator("#metadataComment")).to_have_value("Для печати")
            page.click("#metadataDone")
            expect(page.locator("#metadataDialog")).to_be_hidden()
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        raw = (ext / path).read_text("utf-8-sig")
        self.assertIn("cfg:CatalogRef.Сотрудники", raw)
        self.assertIn("Для печати", raw)
        adopted = (ext / "Catalogs/Сотрудники.xml").read_text("utf-8-sig")
        self.assertIn("Adopted", adopted)
        self.assertNotIn("Номер", adopted)
        self.assertNotIn("Отделы", adopted)
        self.assertFalse((ext / "Catalogs/Отделы.xml").exists())


if __name__ == "__main__":
    unittest.main()
