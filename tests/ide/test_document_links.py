"""References edited on the document tabs share the document draft."""

import unittest

from test_module_panel import Browser, descriptor, expect, write


class DocumentLinks(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "links"
        objects = [("Document", "Заказ"), ("Document", "Счёт"), ("Catalog", "Счёт"),
                   ("AccumulationRegister", "Запасы"), ("InformationRegister", "Цены"),
                   ("AccumulationRegister", "Цены"), ("InformationRegister", "История")]
        write(self.root, "Configuration.xml", descriptor(
            "Configuration", "Склад", "".join(f"<{k}>{n}</{k}>" for k, n in objects)))
        for kind, name in objects:
            props = "<RegisterRecords/><BasedOn/>" if kind == "Document" else ""
            write(self.root, f"{kind}s/{name}.xml", descriptor(kind, name, properties=props))

    def open(self, page):
        page.fill("#filter", "Заказ")
        page.locator("#tree").get_by_text("Заказ", exact=True).first.click()
        page.locator("#objectTabs").get_by_text("Движения", exact=True).click()
        return page.locator("#objectPage .objectLink")

    def add(self, page, name):
        page.fill(".registerPicker input", name)
        page.click(".registerPicker button")

    def test_names_and_choice(self):
        with self.session() as page:
            rows = self.open(page)
            self.add(page, "запасы")
            expect(rows).to_contain_text(["AccumulationRegister.Запасы"])
            self.add(page, "РегистрСведений.История")
            expect(rows).to_have_count(2)
            self.add(page, "Цены")
            choices = page.locator("#objectPage")
            expect(choices.get_by_role("button", name="РегистрНакопления.Цены", exact=True)).to_be_visible()
            expect(rows).to_have_count(2)
            page.get_by_role("button", name="РегистрСведений.Цены", exact=True).click()
            expect(rows).to_contain_text(["InformationRegister.Цены"])
            self.add(page, "AccumulationRegister.Цены")
            expect(rows).to_have_count(4)
            page.locator("#objectTabs").get_by_text("Ввод на основании", exact=True).click()
            self.add(page, "Счёт")
            page.get_by_role("button", name="Документ.Счёт", exact=True).click()
            expect(rows).to_have_text(["Document.Счёт"])
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        with self.session() as page:
            expect(self.open(page)).to_have_count(4)
            page.locator("#objectTabs").get_by_text("Ввод на основании", exact=True).click()
            expect(page.locator("#objectPage .objectLink")).to_have_text(["Document.Счёт"])


if __name__ == "__main__":
    unittest.main()
