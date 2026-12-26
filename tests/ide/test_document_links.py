"""References edited on the document tabs share the document draft."""

import unittest

from test_module_panel import Browser, descriptor, expect, write
from app import Dump, revision, save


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

    def test_unlink(self):
        with self.session() as page:
            rows = self.open(page)
            self.add(page, "AccumulationRegister.Запасы")
            expect(rows).to_have_count(1)
            self.add(page, "InformationRegister.История")
            expect(rows).to_have_count(2)
            page.locator("#objectTabs").get_by_text("Ввод на основании", exact=True).click()
            self.add(page, "Документ.Счёт")
            expect(rows).to_have_text(["Document.Счёт"])
            rows.first.press("Delete")
            expect(rows).to_have_count(0)
            page.locator("#objectTabs").get_by_text("Движения", exact=True).click()
            page.get_by_role("button", name="Убрать связь с AccumulationRegister.Запасы").click()
            expect(rows).to_have_text(["InformationRegister.История"])
            page.click("#undoDraft")
            expect(rows).to_have_count(2)
            rows.filter(has_text="Запасы").press("Delete")
            expect(rows).to_have_text(["InformationRegister.История"])
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        with self.session() as page:
            rows = self.open(page)
            expect(rows).to_have_text(["InformationRegister.История"])
            self.add(page, "Запасы")
            expect(rows).to_have_count(2)
            self.add(page, "РегистрНакопления.Запасы")
            expect(page.locator("#status")).to_contain_text("Связь уже есть")
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        text = (self.root / "Documents/Заказ.xml").read_text("utf-8-sig")
        self.assertEqual(text.count("AccumulationRegister.Запасы"), 1)
        self.assertEqual(text.count("InformationRegister.История"), 1)
        self.assertNotIn("Document.Счёт", text)

    def test_partial_dump(self):
        path = "Documents/Заказ.xml"
        first = "<xr:Item>InformationRegister.Удалён</xr:Item>"
        second = "<xr:Item>InformationRegister.Утрачен</xr:Item>"
        uuid = '<xr:Item xsi:type="xr:MDObjectRef">11111111-2222-3333-4444-555555555555</xr:Item>'
        missing = "<xr:Item>InformationRegister.БезФайла</xr:Item>"
        duplicate = "<xr:Item>InformationRegister.Цен&#x44B;</xr:Item>"
        other = "<xr:Item>InformationRegister.Цены</xr:Item>"
        cfg = (self.root / "Configuration.xml").read_text("utf-8-sig")
        write(self.root, "Configuration.xml", cfg.replace("</ChildObjects>",
              "<InformationRegister>БезФайла</InformationRegister></ChildObjects>"))
        write(self.root, path, descriptor("Document", "Заказ", properties=(
            f"<RegisterRecords>{first}{second}{duplicate}{uuid}{other}{missing}</RegisterRecords>"
            f"<BasedOn>{uuid}<xr:Item>Document.Счёт</xr:Item></BasedOn>")))
        with self.session() as page:
            rows = self.open(page)
            page.get_by_role("button", name="Убрать связь с InformationRegister.Удалён").click()
            expect(rows).to_have_count(5)
            self.add(page, "Запасы")
            expect(rows).to_have_count(6)
            page.locator("#objectTabs").get_by_text("Ввод на основании", exact=True).click()
            rows.filter(has_text="Счёт").press("Delete")
            expect(rows).to_have_count(1)
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        raw = (self.root / path).read_bytes()
        self.assertNotIn(first.encode(), raw)
        kept = [raw.index(item.encode()) for item in (second, duplicate, uuid, other, missing)]
        self.assertEqual(kept, sorted(kept))
        self.assertEqual(raw.count(uuid.encode()), 2)
        self.assertIn("AccumulationRegister.Запасы".encode(), raw)
        self.assertNotIn("Document.Счёт".encode(), raw)
        with self.session() as page:
            rows = self.open(page)
            rows.filter(has_text="Цены").first.press("Delete")
            expect(rows.filter(has_text="Цены")).to_have_count(1)
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        raw = (self.root / path).read_bytes()
        self.assertNotIn(duplicate.encode(), raw)
        self.assertIn(other.encode(), raw)

    def test_validate_only_added(self):
        path = "Documents/Заказ.xml"
        dead, live = "InformationRegister.Удалён", "InformationRegister.Цены"
        write(self.root, path, descriptor("Document", "Заказ", properties=(
            f"<RegisterRecords><xr:Item>{dead}</xr:Item></RegisterRecords>")))
        dump = Dump(self.root)
        body = dict(path=path, changes={}, revision=revision(dump.path(path).read_bytes()))
        for refs in ([dead, dead], [dead, live, live], [dead, "InformationRegister.Нет"], [dead, "Document.Счёт"]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                save(dump, dict(body, structure=dict(registers=refs)), preview=True)
        save(dump, dict(body, structure=dict(registers=[dead, live])), preview=True)

    def test_borrowed_document(self):
        ext = self.folder / "extension"
        write(ext, "Configuration.xml", descriptor(
            "Configuration", "Дополнение", "<AccumulationRegister>Доп_Запасы</AccumulationRegister>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(ext, "AccumulationRegisters/Доп_Запасы.xml", descriptor("AccumulationRegister", "Доп_Запасы"))
        with self.session() as page:
            prefix = page.evaluate("""async path => {
                const p = (await projects.post({op:"project", kind:"extension", owner:"main", path})).projects.at(-1);
                return p.prefix;
            }""", str(ext))
            page.reload()
            page.wait_for_selector("#tree .projectRow")
            page.evaluate("""async prefix => {
                await projects.post({op:"borrow", path:"Documents/Заказ.xml", id:prefix.slice(1,-1),
                    name:"Заказ",kind:"Document"});
            }""", prefix)
            page.reload()
            page.wait_for_selector("#tree .projectRow")
            page.evaluate('async path => { await show(await resolveFileNode(path), "object"); }',
                          prefix + "Documents/Заказ.xml")
            page.locator("#objectTabs").get_by_text("Движения", exact=True).click()
            expect(page.locator("#registerOptions option")).to_have_count(1)
            self.add(page, "Доп_Запасы")
            row = page.locator("#objectPage .objectLink")
            expect(row).to_have_text("AccumulationRegister.Доп_Запасы")
            row.press("Delete")
            expect(row).to_have_count(0)
            page.click("#undoDraft")
            expect(row).to_have_count(1)
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        self.assertIn("AccumulationRegister.Доп_Запасы", (ext / "Documents/Заказ.xml").read_text("utf-8-sig"))
        self.assertNotIn("Доп_Запасы", (self.root / "Documents/Заказ.xml").read_text("utf-8-sig"))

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
