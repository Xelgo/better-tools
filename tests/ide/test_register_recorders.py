"""The card of a register lists the documents that record to it, by the reading of get_metadata_details."""

import unittest
from pathlib import Path
from unittest.mock import patch

from test_module_panel import Browser, descriptor, expect, write
import metadata

STOCK, HISTORY, PRICES = "AccumulationRegister.Запасы", "InformationRegister.История", "InformationRegister.Цены"
PURPOSE = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"


def configuration(root, name, documents, properties="", adopted=()):
    objects = [*(f"Document.{doc}" for doc in documents), STOCK, HISTORY, PRICES]
    write(root, "Configuration.xml", descriptor("Configuration", name, "".join(
        "<{0}>{1}</{0}>".format(*fqn.split(".")) for fqn in objects), properties))
    for fqn, mode in ((STOCK, ""), (HISTORY, "RecorderSubordinate"), (PRICES, "Independent")):
        kind, label = fqn.split(".")
        write(root, metadata.object_path(kind, label),
              descriptor(kind, label, properties=f"<WriteMode>{mode}</WriteMode>" if mode else ""))
    for doc, records in documents.items():
        document(root, doc, records, doc in adopted)


def document(root, name, records, adopted=False):
    items = "".join(f"<xr:Item>{fqn}</xr:Item>" for fqn in records)
    belonging = "<ObjectBelonging>Adopted</ObjectBelonging>" if adopted else ""
    write(root, f"Documents/{name}.xml", descriptor(
        "Document", name, properties=f"{belonging}<RegisterRecords>{items}</RegisterRecords>"))


class RegisterRecorders(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "recorders"
        configuration(self.root, "Склад", {"Заказ": [STOCK, HISTORY], "Отгрузка": [STOCK], "Счёт": []})

    def section(self, page, path, name="Регистраторы"):
        page.evaluate("async path => openReference(path)", path)
        page.wait_for_function("path => active?.path === path && active.ready", arg=path)
        page.locator("#objectTabs").get_by_role("tab", name=name, exact=True).click()
        return page.locator("#objectPage .objectLink")

    def test_list_jump_and_removed_movement(self):
        stock, history = (metadata.object_path(*fqn.split(".")) for fqn in (STOCK, HISTORY))
        with self.session() as page:
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.evaluate("async path => openReference(path)", stock)
            tab = page.locator("#objectTabs").get_by_role("tab", name="Регистраторы", exact=True)
            expect(tab).to_be_visible()
            # Documents are read for the open section only, not for every card.
            self.assertFalse([url for url in requests if "/api/relations/Document" in url])
            rows = self.section(page, stock)
            expect(rows).to_have_text(["Заказ", "Отгрузка"])
            expect(self.section(page, history)).to_have_text(["Заказ"])
            rows.first.click()
            page.wait_for_function("active?.path === 'Documents/Заказ.xml' && active.ready")
            page.locator("#objectTabs").get_by_role("tab", name="Движения", exact=True).click()
            page.get_by_role("button", name=f"Убрать связь с {STOCK}").click()
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
            expect(self.section(page, stock)).to_have_text(["Отгрузка"])
            expect(self.section(page, history)).to_have_text(["Заказ"])
            page.evaluate("async path => openReference(path)", metadata.object_path(*PRICES.split(".")))
            page.wait_for_function("active?.n.label === 'Цены' && active.ready")
            expect(page.locator("#objectTabs").get_by_role("tab", name="Подсистемы", exact=True)).to_be_visible()
            expect(tab).to_have_count(0)

    def test_own_and_borrowed_in_extension(self):
        ext = self.folder / "extension"
        configuration(ext, "Дополнение", {"Заказ": [STOCK], "Доп_Возврат": [STOCK]}, PURPOSE, adopted=["Заказ"])
        with self.session() as page:
            prefix = page.evaluate("""async path =>
                (await projects.post({op:"project", kind:"extension", owner:"main", path})).projects.at(-1).prefix""", str(ext))
            page.reload()
            page.wait_for_selector("#tree .projectRow")
            rows = self.section(page, prefix + metadata.object_path(*STOCK.split(".")))
            expect(rows).to_have_text(["ЗаказЗаимствован", "Доп_Возврат"])
            rows.last.click()
            page.wait_for_function("path => active?.path === path", arg=prefix + "Documents/Доп_Возврат.xml")

    def test_only_changed_documents_are_read_again(self):
        dump = metadata.Dump(self.root)
        reads = []
        original = metadata.xml

        def track(source):
            if isinstance(source, Path) and source.parent.name == "Documents":
                reads.append(source.stem)
            return original(source)

        def names():
            reads.clear()
            return [item["name"] for item in dump.relations("AccumulationRegisters/Запасы.xml", "Document")["items"]]

        with patch.object(metadata, "xml", track):
            self.assertEqual(names(), ["Заказ", "Отгрузка"])
            self.assertEqual(reads, ["Заказ", "Отгрузка", "Счёт"])
            self.assertEqual(names(), ["Заказ", "Отгрузка"])
            self.assertEqual(reads, [])
            self.assertEqual(dump.register_recorders([STOCK]), {STOCK: ["Document.Заказ", "Document.Отгрузка"]})
            document(self.root, "Счёт", [STOCK, HISTORY])
            self.assertEqual(names(), ["Заказ", "Отгрузка", "Счёт"])
            self.assertEqual(reads, ["Счёт"])

    def test_one_damaged_document_does_not_hide_the_others(self):
        write(self.root, "Documents/Заказ.xml", "<<<<<<< HEAD")
        with self.session() as page:
            expect(self.section(page, metadata.object_path(*STOCK.split(".")))).to_have_text(["Отгрузка"])
            expect(page.locator("#objectPage")).to_contain_text("Не удалось прочитать документы: Заказ")


if __name__ == "__main__":
    unittest.main()
