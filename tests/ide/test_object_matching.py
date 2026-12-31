"""One reviewed pair only transfers changes to the chosen local module."""
from test_module_panel import Browser, expect
from test_merge_selection import CONFIG, obj, uid


def processor(root, name, number, value):
    prefix = f"DataProcessors/{name}"
    files = {
        CONFIG: obj("Configuration", "Пример", 1, f"<DataProcessor>{name}</DataProcessor>"),
        prefix + ".xml": obj("DataProcessor", name, number, "<Form>Форма</Form>"),
        prefix + "/Forms/Форма.xml": obj("Form", "Форма", 12),
        prefix + "/Forms/Форма/Ext/Form.xml": f"<Form><Title>{name}</Title></Form>".encode(),
        prefix + "/Ext/ObjectModule.bsl": f"Функция Число()\n Возврат {value};\nКонецФункции".encode(),
    }
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return files


class MatchObjects(Browser):
    def test_compare_pair(self):
        self.root, other = self.folder / "project", self.folder / "other"
        local = processor(self.root, "ЗаполнениеГрафика", 2, 5)
        incoming = processor(other, "ЗаполнениеКалендаря", 3, 6)
        with self.session() as page:
            page.locator(".projectRow").first.click(button="right")
            page.get_by_role("menuitem", name="Сравнить и объединить…").click()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            question = page.locator("dialog.question")
            row = page.locator(".mergeRow.leaf").filter(has_text="Модуль объекта")

            def bind():
                page.get_by_role("button", name="Задать соответствие", exact=True).click()
                expect(question).to_contain_text(uid(2))
                expect(question.locator("select")).to_contain_text(uid(3))
                question.locator(".yes").click()
                expect(page.locator("#mergeWarning")).to_contain_text("ЗаполнениеГрафика")
                expect(page.locator("#mergeWarning")).to_contain_text("ЗаполнениеКалендаря")
                expect(row).to_have_count(1)

            bind()
            page.get_by_role("button", name="Отменить соответствие", exact=True).click()
            question.locator(".yes").click()
            expect(row).to_have_count(2)
            for path, data in local.items():
                self.assertEqual((self.root / path).read_bytes(), data)
            bind()
            row.locator(".mergeLabel button").click()
            expect(page.locator("#mergeDiff .editor.original .view-lines")).to_contain_text("Возврат 5")
            expect(page.locator("#mergeDiff .editor.modified .view-lines")).to_contain_text("Возврат 6")
            row.locator("input").check()
            page.click("#mergeApply")
            expect(question).to_contain_text(uid(2))
            expect(question).to_contain_text(uid(3))
            question.locator(".yes").click()
            expect(page.locator("#status")).to_contain_text("Объединено файлов · 1")
            for path, data in local.items():
                expected = incoming[path.replace("ЗаполнениеГрафика", "ЗаполнениеКалендаря")] if path.endswith(".bsl") else data
                self.assertEqual((self.root / path).read_bytes(), expected)
            self.assertFalse((self.root / "DataProcessors/ЗаполнениеКалендаря.xml").exists())
            for path, data in incoming.items():
                self.assertEqual((other / path).read_bytes(), data)
