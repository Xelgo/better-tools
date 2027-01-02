"""Sparse scrolling and cell commands in the same web editor as the desktop IDE."""
import base64
import unittest

from test_sheet_borders import Browser, PATH, SAMPLES, expect, open_sheet, patch, project, save, select, write_sheet


def operation(axis, action, r=1, c=1, end=1, right=1):
    return dict(axis=axis, action=action, rect=dict(r=r, c=c, end=end, right=right), edits={})


class CellOperations(unittest.TestCase):
    def setUp(self):
        self.raw = patch(SAMPLES["Новый"], {
            "1:1": dict(value="Сумма", type="Parameter", note="Нет НДС", bold=True),
            "1:2": dict(value="Сосед"), "1:3": dict(value="Правее"),
            "2:1": dict(value="Снизу"), "3:1": dict(value="Ниже"),
        })

    def test_move_cells(self):
        for axis, dst, neighbor in [("row", (2, 1), (1, 2)), ("col", (1, 2), (2, 1))]:
            with self.subTest(axis=axis):
                move = operation(axis, "insert")
                raw = patch(self.raw, dict(shifts=[move]))
                result = project(raw)
                cells = result["rows"]
                self.assertNotIn(1, cells[1]["cells"])
                moved = cells[dst[0]]["cells"][dst[1]]
                self.assertEqual(moved, project(self.raw)["rows"][1]["cells"][1])
                self.assertEqual(cells[neighbor[0]]["cells"][neighbor[1]], project(self.raw)["rows"][neighbor[0]]["cells"][neighbor[1]])
                self.assertEqual(project(patch(raw, dict(shifts=[operation(axis, "delete")]))), project(self.raw))

    def test_split_keeps_other_cells(self):
        for axis in ["row", "col"]:
            result = project(patch(self.raw, dict(shifts=[operation(axis, "split")])))
            self.assertEqual(len(result["merges"]), 9)
            self.assertEqual(result["rows"][1]["cells"][1]["note"], "Нет НДС")
            self.assertEqual(result["rows"][1]["cells"][3 if axis == "col" else 2]["value"], "Сосед")
            self.assertEqual(result["rows"][3 if axis == "row" else 2]["cells"][1]["value"], "Снизу")
            self.assertFalse(any(m["r"] == m["c"] == 1 for m in result["merges"]))
        with self.assertRaises(ValueError):
            patch(SAMPLES["Плотный"], dict(shifts=[operation("row", "insert")]))

    def test_sparse_clear_and_format(self):
        raw = patch(self.raw, {"1:2": dict(value="")})
        self.assertEqual(project(raw)["rows"][1]["cells"][3]["value"], "Правее")
        self.assertNotIn(2, project(raw)["rows"][1]["cells"])
        cell = project(patch(raw, {"1:1": dict(resetFormat=True)}))["rows"][1]["cells"][1]
        self.assertEqual((cell["type"], cell["value"], cell["note"]), ("Parameter", "Сумма", "Нет НДС"))
        self.assertEqual(patch(raw, {"97000:15000": dict(value="")}, editor=True), raw)
        raw = patch(raw, {"1:1": dict(borderColor="#ff0000")})
        cleared = patch(raw, {"1:1": dict(value="", type="Text", resetFormat=True, note="", formatted=False,
                                          detail="", borders={side+"Border": "none" for side in ("left","right","top","bottom")})})
        self.assertEqual(list(project(cleared)["rows"][1]["cells"]), [3])


def menu(page, target, label):
    page.locator(f'[data-cell="{target}"]').click(button="right")
    page.get_by_role("menuitem", name=label, exact=True).click()


class SheetGrid(Browser):
    def setUp(self):
        super().setUp()
        write_sheet(self.root, SAMPLES["Новый"])
        self.file = self.root / PATH

    def test_names_and_scroll(self):
        area = dict(name="Данные", r=-1, end=-1, c=2, right=4, grid="")
        self.file.write_bytes(patch(self.file.read_bytes(), {"area:new1": area, "area:new2": area | dict(
            name="Итоги", r=0, end=1)}))
        with self.session() as page:
            open_sheet(page)
            title = page.locator(".mxTitle").filter(has_text="Данные")
            title.click()
            expect(page.locator(".mxCol.sel")).to_have_count(3)
            view = page.locator("#sheetViewport")
            for _ in range(3):
                old = view.evaluate("v=>[v.scrollWidth,v.scrollHeight]")
                view.evaluate("v=>v.scrollTo(v.scrollWidth,v.scrollHeight)")
                page.wait_for_function("""([w,h])=>{
                    const v=document.getElementById('sheetViewport');
                    return v.scrollWidth>w && v.scrollHeight>h;
                }""", arg=old, timeout=4000)
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertLess(page.locator(".mxCell").count(), 6000)
            page.keyboard.press("Control+g")
            page.fill("#sheetGoRow", "3001")
            page.fill("#sheetGoCol", "301")
            page.click("#sheetAction button[type=submit]")
            page.keyboard.press("F2")
            page.fill(".mxInput", "Конец")
            page.press(".mxInput", "Enter")
            save(page)
            data = project(self.file.read_bytes())
            self.assertEqual(data["height"], 3001)
            self.assertEqual(data["grids"][""]["size"], 301)
            self.assertEqual(list(data["rows"][3000]["cells"]), [300])
            self.assertEqual(len(data["rows"]), 2)
        with self.session() as page:
            open_sheet(page)
            page.fill("#sheetSearch", "Конец")
            page.press("#sheetSearch", "Enter")
            expect(page.locator(".mxCell.picked")).to_have_text("Конец")
            expect(page.locator(".mxCell.picked")).to_be_in_viewport()

    def test_scroll_keeps_visible_rows_and_selection(self):
        raw = patch(self.file.read_bytes(), {
            "0:0": dict(value="Высокая"), "merge:0:0": dict(h=75, w=1),
            "28:2": dict(value="Строка"), "100:4": dict(value="Дальше"),
            "area:new1": dict(name="Заголовок", r=-1, end=-1, c=2, right=4, grid=""),
        }, editor=True)
        self.file.write_bytes(raw)
        with self.session() as page:
            open_sheet(page)
            select(page, 'col="2"')
            initial = page.locator('[data-cell="28:2"]').element_handle()
            heading = page.locator('[data-col="2"]').element_handle()
            title = page.locator(".mxTitle").element_handle()
            view = page.locator("#sheetViewport")

            def scroll(y):
                view.evaluate("async(v,y)=>{v.scrollTop=y;await new Promise(requestAnimationFrame);"
                              "await new Promise(requestAnimationFrame)}", y)

            scroll(340)
            self.assertTrue(initial.evaluate("el=>el.isConnected && el.classList.contains('inRange')"))
            scroll(950)
            expect(page.locator('[data-cell="0:0"]')).to_have_count(1)
            expect(page.locator('[data-cell="56:2"]')).to_have_class("mxCell inRange")
            expect(page.locator('[data-cell="56:1"]')).to_have_count(0)
            scroll(100000)
            self.assertGreater(page.evaluate("active.sheet.viewHeight"), 110)
            scroll(0)
            self.assertTrue(heading.evaluate("el=>el.isConnected && el.classList.contains('sel')"))
            self.assertTrue(title.evaluate("el=>el.isConnected"))
            expect(page.locator('[data-cell="28:2"]')).to_have_text("Строка")
            expect(page.locator('[data-cell="0:0"]')).to_have_count(1)
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertEqual(self.file.read_bytes(), raw)

    def test_inline_change_repaints_one_row_unless_height_changes(self):
        with self.session() as page:
            open_sheet(page)
            neighbor = page.locator('[data-cell="2:1"]').element_handle()
            select(page, 'cell="1:1"')
            page.keyboard.press("F2")
            page.fill(".mxInput", "Пример")
            page.press(".mxInput", "Enter")
            self.assertTrue(neighbor.evaluate("el=>el.isConnected"))
            expect(page.locator('[data-cell="1:1"].picked')).to_have_text("Пример")
            before = neighbor.bounding_box()["y"]
            page.keyboard.press("F2")
            page.fill(".mxInput", "Раз\nДва\nТри")
            page.press(".mxInput", "Enter")
            self.assertGreater(page.locator('[data-cell="2:1"]').bounding_box()["y"], before)

    def test_commands(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="1:1"')
            page.keyboard.press("Alt+Enter")
            page.fill("#sheetContent", "Товар")
            page.fill("#sheetComment", "Опт")
            page.click("#sheetProperties button[type=submit]")
            menu(page, "1:1", "Раздвинуть…")
            page.click("#sheetAction button[type=submit]")
            expect(page.locator('[data-cell="1:2"]')).to_have_text("Товар")
            page.click("#undoDraft")
            expect(page.locator('[data-cell="1:1"]')).to_have_text("Товар")
            menu(page, "1:1", "Разбить ячейку…")
            page.click("#sheetAction button[type=submit]")
            expect(page.locator('[data-cell="0:2"]')).to_have_count(0)
            select(page, 'cell="1:1"', 'cell="1:2"')
            page.keyboard.press("Control+m")
            expect(page.locator('[data-cell="1:2"]')).to_have_count(0)
            page.keyboard.press("Control+m")
            expect(page.locator('[data-cell="1:2"]')).to_have_count(1)
            save(page)
            cell = project(self.file.read_bytes())["rows"][1]["cells"][1]
            self.assertEqual((cell["note"], cell["value"]), ("Опт", "Товар"))

    def test_groups_and_print(self):
        with self.session() as page:
            open_sheet(page)

            def table(group, item):
                page.click("#sheetMenu")
                page.get_by_role("menuitem", name=group, exact=True).click()
                page.get_by_role("menuitem", name=item, exact=True).click()

            select(page, 'row="2"', 'row="4"')
            table("Группы", "Объединить в группу")
            page.click("#sheetGroups button")
            expect(page.locator('[data-row="3"]')).to_have_count(0)
            page.click("#sheetGroups button")
            expect(page.locator('[data-row="3"]')).to_have_count(1)
            select(page, 'col="0"')
            table("Настройки печати", "Повторять на каждом листе")
            select(page, 'cell="0:0"', 'cell="9:6"')
            table("Настройки печати", "Задать область печати")
            select(page, 'cell="5:1"')
            table("Настройки печати", "Вставить разрыв страницы")
            table("Настройки печати", "Колонтитулы…")
            page.fill('#sheetHeaders [name="centerHeader"]', 'Лист [&НомерСтраницы]')
            page.click('#sheetHeaders button[type=submit]')
            page.click("#sheetPrint")
            expect(page.locator("#printPosition")).to_contain_text("1 из 2")
            page.click("#printForward")
            expect(page.locator("#printPage")).to_contain_text("Лист 2")
            page.click("#sheetPrintClose")
            save(page)
            data = project(self.file.read_bytes())
            self.assertEqual(data["groups"], [dict(axis="row", start=2, end=4)])
            self.assertEqual(data["printOptions"]["horizontalPageBreak"], [5])
            self.assertEqual(data["printOptions"]["repeatColumns"]["right"], 0)
            self.assertEqual(data["printOptions"]["printArea"]["right"], 6)

    def test_picture_and_replacement(self):
        with self.session() as page:
            open_sheet(page)
            png = page.evaluate("""() => [1,2].map(i=>{
                const canvas=document.createElement('canvas');
                canvas.width=64*i;canvas.height=32*i;
                return canvas.toDataURL();
            })""")

            def upload(selector, index):
                with page.expect_file_chooser() as chooser:
                    selector.click()
                chooser.value.set_files(dict(name="stamp.png", mimeType="image/png",
                    buffer=base64.b64decode(png[index].split(",")[1])))

            for y in (1, 5):
                select(page, f'cell="{y}:1"')
                page.click("#sheetMenu")
                page.get_by_role("menuitem", name="Рисунки", exact=True).click()
                upload(page.get_by_role("menuitem", name="Картинка…", exact=True), 0)
                expect(page.locator(".mxDrawing.selected img")).to_have_attribute("src", png[0])
                page.click("#sheetObjectsDone")
            save(page)
            page.click("#sheetMenu")
            page.get_by_role("menuitem", name="Рисунки", exact=True).click()
            page.get_by_role("menuitem", name="Выделение рисованных объектов").click()
            page.select_option("#sheetObjectList", "0")
            upload(page.locator("#sheetObjectReplace"), 1)
            expect(page.locator(".mxDrawing.selected img")).to_have_attribute("src", png[1])
            expect(page.locator(".mxDrawing.selected")).to_have_css("width", "64px")
            page.click("#undoDraft")
            expect(page.locator(".mxDrawing.selected img")).to_have_attribute("src", png[0])
            page.click("#redoDraft")
            save(page)
            data = project(self.file.read_bytes())
            self.assertEqual([d["pictureIndex"] for d in data["drawingItems"]], [2, 1])
            self.assertEqual(len(data["pictures"]), 2)
        with self.session() as page:
            open_sheet(page)
            for i in range(2):
                expect(page.locator(".mxDrawing img").nth(i)).to_have_attribute("src", png[1-i])
