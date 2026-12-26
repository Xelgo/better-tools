"""Borders and named areas on a disposable spreadsheet, including sparse cells and shared styles."""
import unittest

from test_module_panel import Browser, descriptor, expect, write
from test_mcp_extension import support
from metadata import xml
from spreadsheet import patch, project

TEMPLATE = "CommonTemplates/Печать"
PATH = TEMPLATE + "/Ext/Template.xml"
SHEET = """<document xmlns="http://v8.1c.ru/8.2/data/spreadsheet" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xmlns:v8ui="http://v8.1c.ru/8.1/data/ui">
 <columns><size>6</size></columns>
 <rowsItem><index>0</index><row><c><c><f>1</f></c></c><c><c><f>1</f></c></c></row></rowsItem>
 <rowsItem><index>3</index><row><c><i>5</i><c><f>0</f><v>42</v></c></c></row></rowsItem>
 <templateMode>true</templateMode><height>5</height><vgRows>5</vgRows>
 <merge><r>1</r><c>1</c><h>1</h><w>1</w></merge>
 <namedItem xsi:type="NamedItemDrawing"><name>Знак</name><drawingID>1</drawingID></namedItem>
 <line width="1"><style>Solid</style></line>
 <line width="2" gap="false"><v8ui:style xsi:type="v8ui:SpreadsheetDocumentDrawingLineType">Solid</v8ui:style></line>
 <format><border>0</border><borderColor>web:Red</borderColor></format>
</document>""".encode("utf-8-sig")


class SheetXML(unittest.TestCase):
    def test_designer_layout(self):
        source = SHEET.replace(b"\n ", b"\r\n\t").replace(b"\n</document>", b"\r\n</document>")
        area = dict(name="Итог", r=4, end=4, c=-1, right=-1, grid="")
        raw = patch(source, {"area:new1": area, "4:0": dict(borders={"leftBorder": "thick"})})
        self.assertIn(b'\r\n\t<line width="3" gap="false">\r\n\t\t<v8ui:style', raw)
        self.assertIn(b'\r\n\t<format>\r\n\t\t<leftBorder>2</leftBorder>\r\n\t</format>', raw)
        self.assertIn(b'<row>\r\n\t\t\t<c>\r\n\t\t\t\t<c>\r\n\t\t\t\t\t<f>2</f>', raw)
        self.assertIn(b'<namedItem xsi:type="NamedItemCells">\r\n\t\t<name>', raw)
        index = project(raw)["areas"][0]["index"]
        self.assertEqual(patch(raw, {f"area:{index}": dict(remove=True)}),
                         patch(source, {"4:0": dict(borders={"leftBorder": "thick"})}))

    def test_repeated_rows_do_not_share_an_edit(self):
        repeated = SHEET.replace(b"<index>0</index>", b"<index>0</index><indexTo>1</indexTo>")
        self.assertFalse(project(repeated)["writable"])
        with self.assertRaises(ValueError):
            patch(repeated, {"0:0": dict(borders={"leftBorder": "thin"})})

    def test_prefixed_document_is_read_only(self):
        raw = SHEET.replace(b'<document ', b'<s:document xmlns:s="http://v8.1c.ru/8.2/data/spreadsheet" ')
        raw = raw.replace(b'</document>', b'</s:document>')
        self.assertFalse(project(raw)["writable"])
        with self.assertRaises(ValueError):
            patch(raw, {"0:0": dict(borders={"topBorder": "thin"})})

    def test_shared_border_and_format(self):
        edit = dict(borders={"rightBorder": "medium"})
        raw = patch(SHEET, {"0:0": edit, "2:4": edit, "2:5": edit})
        data = project(raw)
        self.assertEqual(len(data["lines"]), 3)
        self.assertEqual(data["rows"][0]["cells"][1]["f"], 1)
        self.assertEqual(data["formats"][1], dict(border="0", borderColor="web:Red"))
        self.assertEqual(data["formats"][2], dict(leftBorder="0", topBorder="0", rightBorder="2",
                                                   bottomBorder="0", borderColor="web:Red"))
        self.assertEqual(data["rows"][2]["cells"][5]["f"], 3)
        self.assertIn(b'<v8ui:style xsi:type="v8ui:SpreadsheetDocumentCellLineType">Solid</v8ui:style>', raw)
        self.assertIn(SHEET.split(b"<rowsItem>")[2].split(b"</rowsItem>")[0], raw)
        again = project(patch(raw, {"0:0": dict(borders={"rightBorder": "thin"}), "4:3": edit}))
        self.assertEqual(again["lines"], data["lines"])
        self.assertEqual(again["formats"], data["formats"])
        self.assertEqual(again["rows"][0]["cells"][0]["f"], 1)
        self.assertEqual(again["rows"][4]["cells"][3]["f"], 3)

    def test_grid_and_bounds(self):
        raw = SHEET.replace(b"<rowsItem>", b"<columns><id>g</id><size>3</size></columns><rowsItem>", 1)
        raw = raw.replace(b"<row>", b"<row><columnsID>g</columnsID>", 1)
        area = dict(name="Блок", r=0, end=0, c=1, right=3, grid="g")
        result = patch(raw, {"area:new1": area})
        self.assertEqual(xml(result).findtext("namedItem/area/columnsID"), "g")
        self.assertEqual(project(result)["grids"]["g"]["size"], 4)
        for bad in (dict(end=1), dict(right=5), dict(c=4), dict(r=-2), dict(grid=""), dict(name="зНак"),
                    dict(name="Два слова"), dict(name=""), dict(end=True)):
            with self.subTest(bad), self.assertRaises(ValueError):
                patch(raw, {"area:new1": area | bad})
        for changes in ({"area:0": dict(remove=True)}, {"area:7": dict(name="Х")},
                        {"0:0": dict(borders={"font": "thin"})}, {"0:0": dict(borders={"border": "raw"})},
                        {"3:5": dict(borders={"topBorder": "thin"})}):
            with self.assertRaises(ValueError):
                patch(raw, changes)


def open_sheet(page):
    page.evaluate("async path => { await show(await resolveFileNode(path), 'sheet'); }", PATH)
    page.wait_for_selector("#sheetGrid .mxCell")
    page.select_option("#sheetZoom", "100")


def select(page, start, end=None):
    page.locator(f'#sheetGrid [data-{start}]').click()
    if end:
        page.locator(f'#sheetGrid [data-{end}]').click(modifiers=["Shift"])


def borders(page, side, line="thin"):
    page.click("#sheetBorders")
    page.select_option("#sheetLine", line)
    page.click(f'[data-border="{side}"]')


def name_area(page, name, action="sheetAssign"):
    page.click("#" + action)
    page.fill("#sheetName", name)
    page.click("#sheetProperties button[type=submit]")


def save(page):
    page.click("#save")
    page.wait_for_function("active.ready && !active.dirty && !active.saving")


class SheetCommands(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример",
              "<CommonTemplate>Печать</CommonTemplate>"))
        write(self.root, TEMPLATE + ".xml", descriptor("CommonTemplate", "Печать", properties=
              "<TemplateType>SpreadsheetDocument</TemplateType>"))
        write(self.root, PATH, SHEET.decode("utf-8-sig"))

    def test_edges_and_merge(self):
        with self.session() as page:
            open_sheet(page)
            merged = page.locator('[data-cell="1:1"]')
            select(page, 'row="1"')
            borders(page, "all")
            self.assertFalse(page.evaluate("active.dirty"))
            select(page, 'cell="1:1"', 'cell="2:3"')
            borders(page, "outside", "double")
            expect(merged).to_have_css("border-bottom-style", "double")
            expect(merged).to_have_css("border-right-style", "none")
            page.click("#undoDraft")
            expect(merged).to_have_css("border-left-style", "none")
            page.click("#redoDraft")
            select(page, 'cell="1:1"', 'cell="2:3"')
            borders(page, "inside", "dashed")
            expect(merged).to_have_css("border-right-style", "dashed")
            expect(merged).to_have_css("border-top-style", "double")
            for edge, line, prop, expected in [
                    ("all", "medium", "left-width", "2px"), ("none", "thin", "left-style", "none"),
                    ("left", "dotted", "left-style", "dotted"), ("top", "thick", "top-width", "3px"),
                    ("bottom", "thin", "bottom-width", "1px"), ("right", "medium", "right-width", "2px")]:
                select(page, 'cell="0:0"')
                borders(page, edge, line)
                expect(page.locator('[data-cell="0:0"]')).to_have_css("border-" + prop, expected)
            save(page)
            expect(merged).to_have_css("border-right-style", "dashed")
            expect(merged).to_have_css("border-bottom-style", "double")
            expect(page.locator('[data-cell="0:0"]')).to_have_css("border-left-color", "rgb(255, 0, 0)")
            expect(page.locator('[data-cell="0:1"]')).to_have_css("border-top-width", "1px")
            select(page, 'cell="3:5"')
            expect(page.locator("#sheetBorders")).to_be_disabled()
        with self.session() as page:
            open_sheet(page)
            expect(page.locator('[data-cell="1:1"]')).to_have_css("border-right-style", "dashed")

    def test_headers_names_and_extension(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonTemplate>Печать</CommonTemplate>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        with self.session() as page:
            open_sheet(page)
            select(page, 'row="0"', 'row="2"')
            name_area(page, "Шапка")
            select(page, 'col="3"', 'col="4"')
            name_area(page, "Суммы")
            select(page, 'cell="0:0"', 'cell="1:1"')
            name_area(page, "шАпКа")
            expect(page.locator("#sheetDialog")).to_be_visible()
            page.fill("#sheetName", "Блок")
            page.click("#sheetProperties button[type=submit]")
            page.select_option("#sheetArea", label="Шапка")
            name_area(page, "Верх", "sheetRename")
            select(page, 'row="4"')
            borders(page, "all", "thick")
            select(page, 'col="4"')
            borders(page, "left", "dotted")
            save(page)
            data = project((self.root / PATH).read_bytes())
            self.assertEqual([(a["name"], a["type"], a["r"], a["end"], a["c"], a["right"]) for a in data["areas"]],
                             [("Блок", "Rectangle", 0, 2, 0, 2), ("Верх", "Rows", 0, 2, -1, -1),
                              ("Суммы", "Columns", -1, -1, 3, 4)])
            self.assertEqual(data["height"], 5)
            self.assertEqual(data["grids"][""]["size"], 6)
            self.assertEqual(len(data["rows"][4]["cells"]), 6)
            self.assertTrue(all(4 in row["cells"] for row in data["rows"].values()))
            page.select_option("#sheetArea", label="Верх")
            name_area(page, "Строки", "sheetRename")
            page.click("#sheetRemove")
            expect(page.locator("#sheetWarning")).to_contain_text("модуле владельца")
            page.click("#sheetProperties button[type=submit]")
            expect(page.locator("#sheetArea option")).to_have_count(3)
            page.click("#undoDraft")
            expect(page.locator("#sheetArea option")).to_have_count(4)
            page.click("#redoDraft")
            save(page)
            self.assertEqual([a["name"] for a in project((self.root / PATH).read_bytes())["areas"]], ["Блок", "Суммы"])

    def test_headers_include_new_content_but_not_unused_cells(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="5:6"')
            page.fill("#sheetValue", "За краем")
            page.press("#sheetValue", "Enter")
            select(page, 'row="5"')
            borders(page, "bottom", "medium")
            select(page, 'col="6"')
            borders(page, "right", "dotted")
            save(page)
            data = project((self.root / PATH).read_bytes())
            self.assertEqual((data["height"], data["grids"][""]["size"]), (6, 7))
            cell = data["rows"][5]["cells"][6]
            self.assertEqual(cell["value"], "За краем")
            self.assertEqual(set(data["formats"][cell["f"]]), {"rightBorder", "bottomBorder"})

    def test_locked_sheet(self):
        support(self.root, TEMPLATE + ".xml", 0)
        with self.session() as page:
            open_sheet(page)
            select(page, 'row="0"')
            for button in ("sheetAssign", "sheetBorders", "sheetRemove", "sheetRename"):
                expect(page.locator("#" + button)).to_be_disabled()
            self.assertFalse(page.evaluate("active.dirty"))
            headers = {"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"}
            reply = page.request.post(page.url + "api/save", headers=headers,
                                      data=dict(path=PATH, revision=page.evaluate("active.revision"),
                                                changes={"0:0": dict(borders={"topBorder": "thin"})}))
            self.assertFalse(reply.ok)
            self.assertIn("поддержк", reply.json()["error"])
