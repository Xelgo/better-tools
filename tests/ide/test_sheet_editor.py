"""Interactive MXL authoring on fresh Designer XML, through the real IDE."""
import unittest

from test_sheet_borders import (
    Browser, GRID, PATH, SAMPLES, SHEET, clipboard_event, expect, open_sheet, patch, project,
    save, select, write_sheet,
)


def resize(page, target, dx=0, dy=0):
    grip = page.locator(f'#sheetGrid [data-{target}] .mxGrip').bounding_box()
    x, y = grip["x"] + grip["width"]/2, grip["y"] + grip["height"]/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=4)
    expect(page.locator(".mxGuide")).to_be_visible()
    page.mouse.up()


class SheetEditor(Browser):
    def setUp(self):
        super().setUp()
        write_sheet(self.root, SAMPLES["Новый"])
        self.file = self.root / PATH

    def test_in_place_and_tab(self):
        self.file.write_bytes(patch(SAMPLES["Новый"], {"0:0": dict(value="Сумма", type="Parameter")}))
        with self.session() as page:
            open_sheet(page)
            cell = page.locator('[data-cell="0:0"]')
            cell.dblclick()
            inline = page.locator("#sheetGrid .mxInput")
            expect(inline).to_be_focused()
            expect(inline).to_have_value("Сумма")
            inline.fill("Другое")
            expect(page.locator("#sheetValue")).to_have_value("Другое")
            inline.press("Escape")
            expect(cell).to_have_text("<Сумма>")
            self.assertFalse(page.evaluate("active.dirty || active.redo.length"))
            page.keyboard.press("F2")
            inline.fill("Итого")
            inline.press("Tab")
            expect(page.locator("#sheetAddress")).to_have_text("R1C2")
            page.keyboard.press("a")
            inline.press("Shift+Enter")
            page.keyboard.insert_text("Б")
            inline.press("Enter")
            expect(page.locator("#sheetValue")).to_have_value("a\nБ")
            self.assertGreater(cell.bounding_box()["height"], 24)
            page.keyboard.press("Shift+Tab")
            expect(page.locator("#sheetAddress")).to_have_text("R1C1")
            save(page)
            saved = project(self.file.read_bytes())
            self.assertEqual(saved["height"], 10)
            cells = saved["rows"][0]["cells"]
            self.assertEqual((cells[0]["type"], cells[0]["value"], cells[1]["value"]), ("Parameter", "Итого", "a\nБ"))

    def test_format_and_clear_rectangle(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:0"')
            clipboard_event(page, "paste", {"text/plain": "a\tb\nc\td"})
            select(page, 'cell="1:1"', 'cell="0:0"')
            page.keyboard.press("Control+b")
            page.click("#sheetBottom")
            page.click("#sheetRight")
            page.fill("#sheetFace", "Times New Roman")
            page.press("#sheetFace", "Enter")
            for name, value in (("Back", "#ffcc66"), ("Text", "#2222cc")):
                page.locator(f"#sheet{name}Color").evaluate("""(el,value)=>{
                    el.value=value; el.dispatchEvent(new Event("change"));
                }""", value)
            page.click("#sheetProps")
            page.fill("#sheetIndent", "2")
            page.fill("#sheetNumberFormat", "ЧДЦ=2")
            page.click("#sheetProperties button[type=submit]")
            expect(page.locator(".mxCell.inRange")).to_have_count(4)
            page.locator('[data-cell="0:1"]').click(button="right")
            page.get_by_role("menuitem", name="Очистить содержимое").click()
            expect(page.locator(".mxCell.filled")).to_have_count(0)
            page.click("#undoDraft")
            expect(page.locator(".mxCell.filled")).to_have_count(4)
            save(page)
            data = project(self.file.read_bytes())
            for y in range(2):
                cells = data["rows"][y]["cells"]
                self.assertEqual(set(cells), {0, 1})
                for cell in cells.values():
                    fmt = data["formats"][cell["f"]]
                    self.assertEqual(fmt["backColor"], "#FFCC66")
                    self.assertEqual(fmt["textColor"], "#2222CC")
                    self.assertEqual(fmt["verticalAlignment"], "Bottom")
                    self.assertEqual(fmt["horizontalAlignment"], "Right")
                    self.assertEqual(fmt["indent"], "2")
                    self.assertEqual(fmt["format"], "ЧДЦ=2")
                    font = data["fonts"][int(fmt["font"])]
                    self.assertEqual((font["faceName"], font["bold"]), ("Times New Roman", "true"))
        with self.session(width=1050) as page:
            open_sheet(page)
            expect(page.locator('[data-cell="0:1"]')).to_have_css("background-color", "rgb(255, 204, 102)")
            page.click("#sheetGridLines")
            self.assertFalse(page.evaluate("active.dirty"))
            page.click(".mxCorner")
            page.keyboard.press("Delete")
            expect(page.locator(".mxCell.filled")).to_have_count(0)

    def test_paste_from_headers(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:0"')
            clipboard_event(page, "paste", {"text/plain": "a\tb\nc\td"})
            for header, first, second, value in (
                ("col", "0:3", "1:3", "c"), ("row", "3:0", "3:1", "b")
            ):
                select(page, 'cell="4:4"')
                select(page, f'{header}="0"')
                formats = clipboard_event(page, "copy")
                select(page, f'{header}="3"')
                self.assertTrue(clipboard_event(page, "paste", formats))
                expect(page.locator(f'[data-cell="{first}"]')).to_have_text("a")
                expect(page.locator(f'[data-cell="{second}"]')).to_have_text(value)
                page.keyboard.press("Control+z")
                expect(page.locator(f'[data-cell="{first}"]')).to_have_text("")

    def test_paste_from_header_of_own_columns(self):
        self.file.write_bytes(SAMPLES["Сетки"])
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="5:3"')
            select(page, 'col="3"')
            clipboard_event(page, "paste", {"text/plain": "x"})
            expect(page.locator('[data-cell="4:3"]')).to_have_text("x")
            expect(page.locator('[data-cell="0:3"]')).to_have_text("")
            expect(page.locator('[data-cell="5:3"]')).to_have_text("")

    def test_copy_attributes_only_with_matching_clipboard(self):
        self.file.write_bytes(patch(SAMPLES["Новый"], {
            "0:0": dict(value="Сумма", type="Parameter", detail="Код", bold=True,
                        textColor="#223344", numberFormat="ЧДЦ=2", borders={"bottomBorder": "medium"}),
            "1:0": dict(value="Итого [Сумма]", type="Template", backColor="#CCFFDD")}))
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:0"', 'cell="1:0"')
            formats = clipboard_event(page, "copy")
            self.assertEqual(formats["text/plain"], "<Сумма>\nИтого [Сумма]")
            select(page, 'cell="0:2"')
            clipboard_event(page, "paste", formats)
            expect(page.locator('[data-cell="0:2"]')).to_have_css("font-weight", "700")
            page.click("#undoDraft")
            self.assertFalse(page.evaluate("active.dirty"))
            page.click("#redoDraft")
            select(page, 'cell="0:3"')
            clipboard_event(page, "paste", {"text/plain": formats["text/plain"]})
            save(page)
            sheet = project(self.file.read_bytes())
            first, second = sheet["rows"][0]["cells"], sheet["rows"][1]["cells"]
            self.assertEqual((first[2]["type"], first[2]["value"], first[2]["detail"]), ("Parameter", "Сумма", "Код"))
            self.assertEqual(second[2]["type"], "Template")
            self.assertEqual((first[3]["value"], first[3]["type"]), (formats["text/plain"], "Text"))
            fmt = sheet["formats"][first[2]["f"]]
            self.assertEqual((fmt["textColor"], fmt["format"]), ("#223344", "ЧДЦ=2"))
            self.assertIn("bottomBorder", fmt)
            self.assertEqual(sheet["formats"][second[2]["f"]]["backColor"], "#CCFFDD")

    def test_mouse_drag_header_and_context_copy(self):
        with self.session() as page:
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            open_sheet(page)
            select(page, 'cell="0:0"')
            page.fill("#sheetValue", "Итог")
            page.press("#sheetValue", "Enter")
            page.click("#sheetItalic")
            page.locator('[data-cell="0:0"]').click(button="right")
            page.get_by_role("menuitem", name="Копировать", exact=True).click()
            page.locator('[data-cell="0:4"]').click(button="right")
            page.get_by_role("menuitem", name="Вставить", exact=True).click()
            expect(page.locator('[data-cell="0:4"]')).to_have_text("Итог")
            expect(page.locator('[data-cell="0:4"]')).to_have_css("font-style", "italic")
            page.locator('[data-row="1"]').drag_to(page.locator('[data-row="3"]'))
            expect(page.locator(".mxNum.sel")).to_have_count(3)
            page.click("#sheetUnderline")
            self.assertEqual(len([v for v in page.evaluate("Object.values(active.changes)") if v.get("underline")]), 30)

    def test_spill_and_zoom_on_short_template(self):
        self.file.write_bytes(patch(SAMPLES["Новый"], {
            "0:0": dict(value="Наименование товара и единица измерения"),
            "0:2": dict(value="Цена"), "1:0": dict(value="Очень длинное название для переноса", wrap="Wrap")}))
        with self.session() as page:
            open_sheet(page)
            label = page.locator('[data-cell="0:0"] span').bounding_box()
            price = page.locator('[data-cell="0:2"]').bounding_box()
            self.assertLessEqual(label["x"] + label["width"], price["x"])
            self.assertGreater(page.locator('[data-row="1"]').bounding_box()["height"], 17)
            page.select_option("#sheetZoom", "whole")
            self.assertTrue(page.locator("#sheetViewport").evaluate("v=>v.scrollHeight<=v.clientHeight+1"))
            self.assertFalse(page.evaluate("active.dirty"))

    def test_resize_headers_in_zoomed_grid(self):
        with self.session() as page:
            open_sheet(page)
            page.select_option("#sheetZoom", "125")
            select(page, 'col="1"', 'col="2"')
            resize(page, 'col="1"', dx=35)
            expect(page.locator('[data-col="2"]')).to_have_css("width", "91px")
            page.click("#undoDraft")
            expect(page.locator('[data-col="2"]')).to_have_css("width", "63px")
            page.click("#redoDraft")
            resize(page, 'row="2"', dy=25)
            expect(page.locator('[data-row="2"]')).to_have_css("height", "37px")
            save(page)
            sheet = project(self.file.read_bytes())
            self.assertEqual(set(sheet["grids"][""]["cols"]), {1, 2})
            self.assertEqual(sheet["formats"][sheet["rows"][2]["f"]]["height"], "111")
            select(page, 'cell="2:0"')
            page.click("#sheetProps")
            page.fill("#sheetHeight", "")
            page.click("#sheetProperties button[type=submit]")
            save(page)
            expect(page.locator('[data-row="2"]')).to_have_css("height", "17px")

    def test_grid_merges_names_and_locked_ranges(self):
        self.file.write_bytes(SAMPLES["Сетки"])
        with self.session() as page:
            open_sheet(page)
            expect(page.locator('[data-cell="0:2"]')).to_have_count(0)
            select(page, 'cell="0:1"')
            expect(page.locator("#sheetSplit")).to_be_disabled()
            page.select_option("#sheetArea", label="Своя")
            expect(page.locator(".mxCell.inRange")).to_have_count(4)
            resize(page, 'col="1"', dx=35)
            save(page)
            sheet = project(self.file.read_bytes())
            self.assertFalse(sheet["grids"][""]["cols"])
            idx = sheet["grids"][GRID]["cols"][1]
            self.assertEqual(sheet["formats"][idx]["width"], "280")
        self.file.write_bytes(SHEET)
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="3:1"', 'cell="3:5"')
            page.click("#sheetBold")
            expect(page.locator("#status")).to_contain_text("только для чтения")
            self.assertFalse(page.evaluate("active.dirty"))

    def test_drawing_and_spare_rows(self):
        drawing = (b"<drawing><drawingType>Text</drawingType><beginColumn>1</beginColumn>"
                   b"<endColumn>3</endColumn><endRow>2</endRow><text>Logo</text></drawing>")
        self.file.write_bytes(SAMPLES["Новый"].replace(b"<templateMode>", drawing + b"<templateMode>"))
        with self.session() as page:
            open_sheet(page)
            expect(page.locator(".mxDrawing")).to_have_text("Logo")
            expect(page.locator(".mxDrawing")).to_have_css("width", "126px")
            select(page, 'cell="28:1"')
            page.fill("#sheetValue", "Конец")
            save(page)
            self.assertIn(drawing, self.file.read_bytes())
            self.assertEqual(project(self.file.read_bytes())["height"], 29)


class SheetStyle(unittest.TestCase):
    def test_reject_invalid_attributes(self):
        for style in [dict(vertical="Invalid"), dict(indent=-1), dict(backColor="bad"), dict(textColor="#ff"),
                      dict(face=" "), dict(strikeout=1)]:
            with self.subTest(style=style), self.assertRaises(ValueError):
                patch(SAMPLES["Новый"], {"1:1": style})
