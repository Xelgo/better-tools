"""Structural operations are previewed against a disposable XML sheet."""
import unittest

from test_sheet_borders import Browser, PATH, SAMPLES, TEMPLATE, descriptor, expect, open_sheet, save, select, write
from spreadsheet import patch, project


def step(axis, at, count=1, delete=False, **edits):
    return dict(axis=axis, at=at, count=count, remove=delete, edits=edits)


class SheetStructure(unittest.TestCase):
    def test_move_ranges_and_formats(self):
        raw = SAMPLES["Плотный"]
        draft = [step("row", 1, 2), step("col", 0)]
        result = project(patch(raw, dict(shifts=draft)))
        self.assertEqual(result["merges"], [dict(r=3, c=2, w=1, h=1)])
        self.assertEqual(result["height"], 12)
        self.assertEqual(result["grids"][""]["size"], 11)
        self.assertEqual(result["grids"][""]["cols"], {9: 4, 10: 5})
        self.assertEqual(result["rows"][8]["f"], 2)
        self.assertEqual(result["rows"][0]["cells"][1]["f"], 1)
        self.assertEqual(result["areas"][0]["r"], 6)
        reverse = [step("col", 0, delete=True), step("row", 1, 2, True)]
        self.assertEqual(project(patch(raw, dict(shifts=draft + reverse))), project(raw))

    def test_sparse_runs(self):
        raw = SAMPLES["Пустоты"]
        result = project(patch(raw, dict(shifts=[step("row", 2, 2)])))
        self.assertEqual(sorted(result["rows"]), [0, 1, 4, 5, 6, 7, 8, 9, 10, 11])
        self.assertEqual(result["rows"][7]["cells"][2]["value"], "Середина")
        result = project(patch(raw, dict(shifts=[step("row", 1, 3, True), step("col", 0, 2, True)])))
        self.assertEqual(result["rows"][2]["cells"][0]["value"], "Середина")
        self.assertEqual(result["rows"][6]["cells"][2]["value"], "Конец")
        self.assertEqual(result["areas"][0]["r"], 2)

    def test_implicit_and_explicit_column_indices(self):
        raw = patch(SAMPLES["Новый"], {f"0:{i}": dict(value=str(i)) for i in [0, 1, 2, 4, 5, 6]})
        for change, expected in [
            (step("col", 1, 2), {0: "0", 3: "1", 4: "2", 6: "4", 7: "5", 8: "6"}),
            (step("col", 2, 3, True), {0: "0", 1: "1", 2: "5", 3: "6"}),
        ]:
            cells = project(patch(raw, dict(shifts=[change])))["rows"][0]["cells"]
            self.assertEqual({i: c["value"] for i, c in cells.items()}, expected)

    def test_reject_unsafe_edits(self):
        for change in [step("row", 2), step("row", 4, delete=True), step("col", 2),
                       step("col", 1, 2, True), step("col", 0, 10, True), step("row", -1),
                       step("col", 0, 0), step("other", 0), step("row", 0, shifts=[])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                patch(SAMPLES["Плотный"], dict(shifts=[change]))
        for source in [SAMPLES["Сетки"], SAMPLES["Новый"].replace(b"</document>", b"<drawing/></document>")]:
            with self.assertRaises(ValueError):
                patch(source, dict(shifts=[step("row", 0)]))
        for axis, part, reason in [
            ("row", b"<vg><b>5</b><e>6</e></vg>", "группы"),
            ("col", b"<hg><b>0</b><e>1</e></hg>", "группы"),
            ("row", b"<printArea><beginRow>0</beginRow><endRow>8</endRow></printArea>", "область печати"),
            ("row", b"<repeatRows><beginRow>0</beginRow><endRow>0</endRow></repeatRows>", "повтор"),
            ("col", b"<repeatColumns><beginColumn>0</beginColumn><endColumn>0</endColumn></repeatColumns>", "повтор"),
        ]:
            raw = SAMPLES["Новый"].replace(b"</document>", part + b"</document>")
            for delete in (False, True):
                with self.subTest(part=part, delete=delete), self.assertRaisesRegex(ValueError, reason):
                    patch(raw, dict(shifts=[step(axis, 0, delete=delete)]))
        defaults = (b"<vg/><hg/><printArea><beginRow>-1</beginRow><endRow>-1</endRow></printArea>"
                    b"<repeatRows/><repeatColumns><beginColumn>-1</beginColumn></repeatColumns>")
        printed = {
            "row": b"<printArea><beginColumn>0</beginColumn><endColumn>1</endColumn></printArea>"
                   b"<repeatColumns><beginColumn>0</beginColumn><endColumn>0</endColumn></repeatColumns>",
            "col": b"<printArea><beginRow>0</beginRow><endRow>8</endRow></printArea>"
                   b"<repeatRows><beginRow>0</beginRow><endRow>0</endRow><beginColumn>0</beginColumn></repeatRows>",
        }
        for axis, other in [("row", b"hg"), ("col", b"vg")]:
            group = b"<%s><b>1</b><e>2</e></%s>" % (other, other) + printed[axis]
            raw = SAMPLES["Новый"].replace(b"</document>", defaults + group + b"</document>")
            result = project(patch(raw, dict(shifts=[step(axis, 0)])))
            self.assertEqual(result["height"] if axis == "row" else result["grids"][""]["size"], 11)


class SheetStructureEditor(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример",
              "<CommonTemplate>Печать</CommonTemplate>"))
        write(self.root, TEMPLATE + ".xml", descriptor("CommonTemplate", "Печать", properties=
              "<TemplateType>SpreadsheetDocument</TemplateType>"))
        (self.root / PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / PATH).write_bytes(SAMPLES["Новый"])

    def test_preview_cancel_history_and_save(self):
        with self.session() as page:
            open_sheet(page)

            def menu(target, label):
                page.locator(f'#sheetGrid [data-{target}]').click(button="right")
                page.get_by_role("menuitem", name=label, exact=True).click()

            select(page, 'cell="2:1"')
            page.fill("#sheetValue", "Сумма")
            page.select_option("#sheetType", "Parameter")
            menu('row="2"', "Вставить строки выше")
            expect(page.locator('[data-cell="3:1"]')).to_have_text("<Сумма>")
            menu('row="2"', "Удалить строки")
            page.keyboard.press("Escape")
            expect(page.locator('[data-cell="3:1"]')).to_have_text("<Сумма>")
            menu('row="2"', "Удалить строки")
            page.click("dialog.question button.yes")
            expect(page.locator('[data-cell="2:1"]')).to_have_text("<Сумма>")
            select(page, 'col="0"', 'col="1"')
            menu('col="0"', "Вставить колонки слева")
            expect(page.locator('[data-cell="2:3"]')).to_have_text("<Сумма>")
            page.click("#undoDraft")
            expect(page.locator('[data-cell="2:1"]')).to_have_text("<Сумма>")
            page.click("#redoDraft")
            expect(page.locator('[data-cell="2:3"]')).to_have_text("<Сумма>")
            self.assertEqual((self.root / PATH).read_bytes(), SAMPLES["Новый"])
            select(page, 'cell="2:4"')
            page.fill("#sheetValue", "Итог")
            save(page)
            sheet = project((self.root / PATH).read_bytes())
            self.assertEqual(sheet["height"], 10)
            self.assertEqual(sheet["grids"][""]["size"], 12)
            cells = sheet["rows"][2]["cells"]
            self.assertEqual((cells[3]["value"], cells[3]["type"], cells[4]["value"]), ("Сумма", "Parameter", "Итог"))
