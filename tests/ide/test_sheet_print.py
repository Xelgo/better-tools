"""Static MXL print preview must leave the template and its undo stack alone."""
from test_sheet_borders import Browser, PATH, SAMPLES, TEMPLATE, descriptor, expect, open_sheet, patch, select, write


class PrintPreview(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример",
              "<CommonTemplate>Печать</CommonTemplate>"))
        write(self.root, TEMPLATE + ".xml", descriptor("CommonTemplate", "Печать", properties=
              "<TemplateType>SpreadsheetDocument</TemplateType>"))
        self.file = self.root / PATH
        self.file.parent.mkdir(parents=True, exist_ok=True)
        edits = {"0:0": dict(value="Накладная"), "merge:0:0": dict(h=0, w=6),
                 "1:0": dict(value="Колонка"), "79:0": dict(value="Итог")}
        for i in range(80):
            edits[f"{i}:7"] = dict(value="Служебное")
            edits[f"row:{i}"] = dict(height=90)
            if 1 < i < 79:
                edits[f"{i}:0"] = dict(value=str(i + 1))
        self.raw = patch(SAMPLES["Новый"], edits, expand=True)
        self.file.write_bytes(self.raw)

    def test_pagination_repeat_and_close(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:0"')
            page.locator("#sheetViewport").evaluate("v=>v.scrollTop=v.scrollHeight")
            page.locator('[data-cell="79:6"]').click(modifiers=["Shift"])
            page.click("#sheetPrint")
            expect(page.locator("#printArea")).to_have_value("A1:G80")
            repeat = page.locator("#printRepeat")
            repeat.fill("1:2")
            repeat.press("Tab")
            paper = page.locator("#printPage")
            position = page.locator("#printPosition")
            expect(position).to_contain_text("Страница 1 из 3")
            rows = []
            for n in range(3):
                if n:
                    page.click("#printForward")
                expect(paper).to_contain_text("Накладная")
                expect(paper).to_contain_text("Колонка")
                expect(paper).not_to_contain_text("Служебное")
                rows.extend(paper.locator(".filled span").all_text_contents()[2:])
            self.assertEqual(rows, [str(i) for i in range(3, 80)] + ["Итог"])
            page.select_option("#printSide", "landscape")
            expect(position).to_contain_text("Страница 1 из 4")
            page.click("#printForward")
            previous = position.text_content()
            page.select_option("#printZoom", "125%")
            self.assertEqual(position.text_content(), previous)
            self.assertEqual(paper.evaluate("el => el.style.zoom"), "1.25")
            repeat.fill("1")
            repeat.press("Tab")
            page.click("#printForward")
            expect(paper).to_contain_text("Накладная")
            expect(paper).not_to_contain_text("Колонка")
            repeat.fill("1:")
            repeat.press("Tab")
            expect(page.locator("#printError")).to_contain_text("Повтор должен начинаться")
            expect(paper).to_be_hidden()
            repeat.fill("")
            repeat.press("Tab")
            page.click("#printForward")
            expect(paper).not_to_contain_text("Накладная")
            page.fill("#printArea", "")
            page.press("#printArea", "Tab")
            expect(paper).to_contain_text("Служебное")
            page.click("#sheetPrintClose")
            expect(page.locator("#sheetPrintDialog")).to_be_hidden()
            self.assertFalse(page.evaluate("active.dirty || active.history.length"))
            self.assertEqual(self.file.read_bytes(), self.raw)

    def test_width_draft_and_invalid_settings(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="5:6"')
            page.click("#sheetProps")
            page.fill("#sheetWidth", "500")
            page.click("#sheetProperties button[type=submit]")
            before = page.evaluate("active.changes")
            page.click("#sheetPrint")
            page.fill("#printArea", "A1:G80")
            page.press("#printArea", "Tab")
            expect(page.locator("#printPosition")).to_contain_text("A1:F")
            page.click("#printForward")
            expect(page.locator("#printPosition")).to_contain_text("G1:G")
            page.select_option("#printSide", "landscape")
            expect(page.locator("#printPosition")).to_contain_text("A1:G")
            page.fill("#printArea", "Z1:A2")
            page.press("#printArea", "Tab")
            expect(page.locator("#printError")).to_be_visible()
            expect(page.locator("#printPage")).to_be_hidden()
            page.fill("#printArea", "A1:G80")
            page.fill("#printRepeat", "1:79")
            page.press("#printRepeat", "Tab")
            expect(page.locator("#printError")).to_contain_text("не помещаются")
            page.keyboard.press("Escape")
            self.assertEqual(page.evaluate("active.changes"), before)
            self.assertEqual(self.file.read_bytes(), self.raw)
