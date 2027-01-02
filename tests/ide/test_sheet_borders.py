"""Borders and named areas on a disposable spreadsheet, including sparse cells and shared styles."""
import unittest
from unittest.mock import patch as mock_patch
from xml.dom import minidom

from test_module_panel import Browser, descriptor, expect, write
from test_copy_attributes import edit, install_menu
from test_mcp_extension import support
from metadata import xml
from spreadsheet import EDGES, patch, project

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
NONE = dict(borders={k: "none" for k in EDGES})
GRID = "b0992229-9289-4cfa-ad09-59dd4c7dd6ad"


def templates():
    """1C 8.5.1. Сетки and Новый from the XML dump, Пустоты and Плотный from the same setup."""
    def document(body):
        root = ('<document xmlns="http://v8.1c.ru/8.2/data/spreadsheet" xmlns:pal="http://v8.1c.ru/8.1/data/ui/colors/palette" '
                'xmlns:style="http://v8.1c.ru/8.1/data/ui/style" xmlns:v8="http://v8.1c.ru/8.1/data/core" '
                'xmlns:v8ui="http://v8.1c.ru/8.1/data/ui" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">')
        with minidom.parseString(root + body + "</document>") as doc:
            return b"\xef\xbb\xbf" + doc.toprettyxml(newl="\r\n", encoding="UTF-8").rstrip()

    def cell(text, c=0, f=0):
        index = f"<i>{c}</i>" if c else ""
        tl = f"<tl><v8:item><v8:lang>#</v8:lang><v8:content>{text}</v8:content></v8:item></tl>" if text else ""
        return f"<c>{index}<c><f>{f}</f>{tl}</c></c>"

    def row(i, body="<empty>true</empty>", end=None):
        tail = f"<indexTo>{end}</indexTo>" if end is not None else ""
        return f"<rowsItem><index>{i}</index>{tail}<row>{body}</row></rowsItem>"

    def area(name, first, end, grid="", c=-1, right=-1):
        kind = "Rows" if c < 0 else "Rectangle"
        return (f'<namedItem xsi:type="NamedItemCells"><name>{name}</name><area><type>{kind}</type>'
                f"<beginRow>{first}</beginRow><endRow>{end}</endRow><beginColumn>{c}</beginColumn>"
                f"<endColumn>{right}</endColumn>{grid}</area></namedItem>")

    height = "<height>10</height><vgRows>10</vgRows>"
    columns = "<columns><size>10</size></columns>"
    yield "Новый", document(columns + row(0) + "<templateMode>true</templateMode>" + height)
    yield "Пустоты", document("<columns><size>5</size></columns>" + row(0, cell("Начало")) + row(1, end=4)
                              + row(5, cell("Середина", 2)) + row(6, end=8) + row(9, cell("Конец", 4))
                              + height + area("Середина", 5, 5))
    grid = f"<columnsID>{GRID}</columnsID>"
    rows = "".join(row(i, (grid if i in (4, 5) else "") + cell(f"Строка {i+1}")
                       + ("" if i in (4, 5) else cell("")) + cell("Край", 5)) for i in range(8))
    yield "Сетки", document(f"<columns><size>6</size></columns><columns><id>{GRID}</id><size>6</size>"
                            "<columnsItem><index>1</index><column><formatIndex>1</formatIndex></column></columnsItem>"
                            "</columns>" + rows + "<defaultFormatIndex>2</defaultFormatIndex><height>8</height><vgRows>8</vgRows>"
                            "<merge><r>-1</r><c>1</c><w>1</w></merge>" + area("СвоиСтроки", 4, 5, grid)
                            + area("Своя", 4, 5, grid, 3, 4) + "<format><width>240</width></format><format><width>72</width></format>")
    rows = row(0, cell("Строка 1", f=1) + cell("", f=1))
    for i in range(1, 10):
        fmt = {6: "<formatIndex>2</formatIndex>", 8: "<formatIndex>3</formatIndex>"}.get(i, "")
        rows += row(i, fmt + cell(f"Строка {i+1}") + (cell('Угол "в кавычках" &amp; &lt;знак&gt;', 9) if i == 9 else ""))
    yield "Плотный", document("<columns><size>10</size><columnsItem><index>8</index><column><formatIndex>4</formatIndex>"
                              "</column></columnsItem><columnsItem><index>9</index><column><formatIndex>5</formatIndex>"
                              "</column></columnsItem></columns>" + rows + height + "<merge><r>1</r><c>1</c><h>1</h><w>1</w></merge>"
                              + area("Данные", 4, 4) + '<line width="1"><style>Solid</style></line>'
                              "<format><border>0</border><borderColor>web:Red</borderColor></format><format><height>90</height></format>"
                              "<format><topBorder>0</topBorder></format><format><width>160</width></format>"
                              "<format><rightBorder>0</rightBorder></format>")


SAMPLES = dict(templates())
PARAMETER = SAMPLES["Новый"].replace(b"</document>", b"<format><fillType>Parameter</fillType></format></document>")
PARAMETER_ROW = PARAMETER.replace(b"<empty>true</empty>", b"<formatIndex>1</formatIndex>")


class SheetXML(unittest.TestCase):
    def test_inherited_parameter(self):
        for source in (
            PARAMETER.replace(b"<height>", b"<defaultFormatIndex>1</defaultFormatIndex><height>"),
            PARAMETER.replace(b"</columns>", b"<columnsItem><index>2</index><column><formatIndex>1</formatIndex>"
                              b"</column></columnsItem></columns>"),
            PARAMETER_ROW,
        ):
            self.assertEqual(patch(source, {"0:2": dict(value="")}), source)
            with self.assertRaisesRegex(ValueError, "имя параметра"):
                patch(source, {"0:2": dict(value="Два слова")})
            saved = patch(source, {"0:2": dict(value="Сумма")})
            self.assertIn("<parameter>Сумма</parameter>".encode(), saved)
            cell = project(saved)["rows"][0]["cells"][2]
            self.assertEqual((cell["type"], cell["value"], cell["f"]), ("Parameter", "Сумма", 0))
            saved = patch(source, {"0:2": dict(type="Text", value="Два слова")})
            self.assertEqual(project(saved)["rows"][0]["cells"][2]["value"], "Два слова")

    def test_cell_line_breaks(self):
        raw = patch(SAMPLES["Новый"], {"0:0": dict(value="А\r\nБ\rВ\n")})
        self.assertIn("А\r\nБ\r\nВ\r\n".encode(), raw)
        self.assertEqual(project(raw)["rows"][0]["cells"][0]["value"], "А\nБ\nВ\n")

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
        raw = SAMPLES["Пустоты"]
        self.assertEqual(list(project(raw)["rows"]), list(range(10)))
        changed = patch(raw, {"2:0": dict(borders={"leftBorder": "thin"}), "row:2": dict(height=60)})
        self.assertEqual([(n.findtext("index"), n.findtext("indexTo")) for n in xml(changed).findall("rowsItem")],
                         [("0", None), ("1", None), ("2", None), ("3", "4"), ("5", None), ("6", "8"), ("9", None)])
        data = project(changed)
        self.assertEqual(data["formats"][data["rows"][2]["f"]]["height"], "60")
        self.assertEqual(data["formats"][data["rows"][2]["cells"][0]["f"]], {"leftBorder": "0"})
        for i in (1, 3, 4, 6, 7, 8):
            self.assertEqual(data["rows"][i], project(raw)["rows"][i])
        changed = patch(raw, {"4:1": dict(value="Конец"), "1:0": dict(value="Начало"), "3:1": dict(value="Текст")})
        self.assertEqual([project(changed)["rows"][i]["cells"].get(1, {}).get("value") for i in range(1, 5)],
                         [None, None, "Текст", "Конец"])

    def test_existing_edits_on_each_template(self):
        for name, raw in SAMPLES.items():
            with self.subTest(name=name):
                sheet = project(raw)
                self.assertTrue(sheet["writable"])
                changes = {"0:0": dict(value="Проба", bold=True, size=12, align="Center", wrap="Wrap", detail="Код"),
                           "row:0": dict(height=60), "col:0:0": dict(width=120), "merge:0:3": dict(h=0, w=1)}
                if sheet["areas"]:
                    changes["area:0"] = dict(name="НовоеИмя")
                data = project(patch(raw, changes))
                row = data["rows"][0]
                cell = row["cells"][0]
                self.assertEqual((cell["value"], cell["detail"]), ("Проба", "Код"))
                style = data["formats"][cell["f"]]
                self.assertEqual((style["horizontalAlignment"], style["textPlacement"]), ("Center", "Wrap"))
                font = data["fonts"][int(style["font"])]
                self.assertEqual((font["bold"], font["height"]), ("true", "12"))
                self.assertEqual(data["formats"][row["f"]]["height"], "60")
                self.assertEqual(data["formats"][data["grids"][""]["cols"][0]]["width"], "120")
                self.assertIn(dict(r=0, c=3, h=0, w=1), data["merges"])
                if sheet["areas"]:
                    self.assertIn("НовоеИмя", [a["name"] for a in data["areas"]])

    def test_clear_only_masks_inherited_edges(self):
        for raw in SAMPLES.values():
            self.assertEqual(patch(raw, {"3:3": NONE, "4:4": NONE, "9:6": NONE}), raw)
        data = project(patch(SAMPLES["Плотный"], {"0:1": NONE, "8:9": NONE}))
        def style(r, c):
            return data["formats"][data["rows"][r]["cells"][c]["f"]]
        self.assertEqual(style(0, 1), {"borderColor": "web:Red"})
        self.assertEqual(style(0, 0)["border"], "0")
        self.assertEqual(style(8, 9), {"topBorder": "1", "rightBorder": "1"})
        self.assertEqual(data["lines"][1]["style"], "None")
        raw = SHEET.replace(b"<borderColor>web:Red</borderColor>", b"")
        data = project(patch(raw, {"0:0": NONE}))
        self.assertEqual(data["rows"][0]["cells"][0]["f"], 0)
        self.assertEqual(len(data["formats"]), 2)
        raw = raw.replace(b"<templateMode>", b"<defaultFormatIndex>1</defaultFormatIndex><templateMode>")
        data = project(patch(raw, {"4:0": NONE}))
        self.assertEqual(data["formats"][-1], {"border": "2"})

    def test_column_merge_depends_on_grid(self):
        raw = SAMPLES["Сетки"]
        for c in (1, 2):
            with self.assertRaisesRegex(ValueError, "объединённых колонках"):
                patch(raw, {f"0:{c}": NONE})
        patch(raw, {"4:1": dict(borders={"leftBorder": "thin"}), "0:2": dict(value="Текст")})
        other = raw.replace(b"<merge>", f"<merge><columnsID>{GRID}</columnsID>".encode())
        with self.assertRaisesRegex(ValueError, "объединённых колонках"):
            patch(other, {"4:1": NONE})

    def test_sparse_column_batches_row_insertions(self):
        raw = SAMPLES["Пустоты"].replace(b"<height>10", b"<height>20000")
        changes = {f"{r}:3": dict(borders={"leftBorder": "thin"}) for r in reversed(range(20000))}
        original = minidom.Element.insertBefore
        calls = 0
        def count(parent, child, anchor):
            nonlocal calls
            if parent.localName == "document":
                calls += 1
            return original(parent, child, anchor)
        with mock_patch.object(minidom.Element, "insertBefore", count):
            result = patch(raw, changes)
        self.assertLess(calls, 10)
        self.assertEqual([int(n.findtext("index")) for n in xml(result).findall("rowsItem")], list(range(20000)))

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
                    dict(name="Два слова"), dict(name=""), dict(end=True), dict(name="R1C1"), dict(name="r2"), dict(name="C3")):
            with self.subTest(bad), self.assertRaises(ValueError):
                patch(raw, {"area:new1": area | bad})
        for changes in ({"area:0": dict(remove=True)}, {"area:7": dict(name="Х")},
                        {"0:0": dict(borders={"font": "thin"})}, {"0:0": dict(borders={"border": "raw"})},
                        {"3:5": dict(borders={"topBorder": "thin"})}):
            with self.assertRaises(ValueError):
                patch(raw, changes)


def write_sheet(root, source):
    write(root, "Configuration.xml", descriptor("Configuration", "Пример", "<CommonTemplate>Печать</CommonTemplate>"))
    write(root, TEMPLATE + ".xml", descriptor("CommonTemplate", "Печать", properties=
          "<TemplateType>SpreadsheetDocument</TemplateType>"))
    write(root, PATH, source.decode("utf-8-sig"))


def open_sheet(page):
    page.evaluate("async path => { await show(await resolveFileNode(path), 'sheet'); }", PATH)
    page.wait_for_selector("#sheetGrid .mxCell")
    page.select_option("#sheetZoom", "100")


def select(page, start, end=None):
    page.locator(f'#sheetGrid [data-{start}]').click()
    if end:
        page.locator(f'#sheetGrid [data-{end}]').click(modifiers=["Shift"])


def clipboard_event(page, action, formats=None):
    return page.locator("#sheetViewport").evaluate("""(el, [action, formats]) => {
        const data = new DataTransfer();
        for (const [type, value] of Object.entries(formats)) data.setData(type, value);
        const handled = !el.dispatchEvent(new ClipboardEvent(action, {
            clipboardData: data, bubbles: true, cancelable: true
        }));
        if (action === "paste") return handled;
        return Object.fromEntries(data.types.map(type => [type, data.getData(type)]));
    }""", [action, formats or {}])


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
        write_sheet(self.root, SHEET)

    def test_window_menu_sheet_clipboard(self):
        values = {"4:2": "11", "4:3": "12", "5:2": "21", "5:3": "22"}
        (self.root / PATH).write_bytes(patch(SAMPLES["Новый"], {k: dict(value=v) for k, v in values.items()}))
        with self.session() as page:
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            install_menu(page)
            open_sheet(page)
            for end, text, result in (
                ('cell="5:3"', "11\t12\n21\t22", {"4:5": "11", "4:6": "12", "5:5": "21", "5:6": "22"}),
                (None, "11", {"4:5": "11"}),
                ('cell="5:2"', "11\n21", {"4:5": "11", "5:5": "21"}),
            ):
                with self.subTest(end=end):
                    page.evaluate("navigator.clipboard.writeText('Марка')")
                    select(page, 'cell="4:2"', end)
                    edit(page, "Copy")
                    self.assertEqual(page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n"), text)
                    select(page, 'cell="4:5"')
                    edit(page, "Paste")
                    expect(page.locator('[data-cell="4:5"]')).to_have_text("11")
                    self.assertEqual(page.evaluate("active.changes"), {k: dict(value=v) for k, v in result.items()})
                    edit(page, "Undo")
                    self.assertEqual(page.evaluate("active.changes"), {})

            # An external copy of exactly the same text as the last column is one multiline cell.
            page.evaluate(r"navigator.clipboard.writeText('11\n21')")
            select(page, 'cell="4:5"')
            edit(page, "Paste")
            expect(page.locator('[data-cell="4:5"]')).to_have_text("11\n21")
            self.assertEqual(page.evaluate("active.changes"), {"4:5": dict(value="11\n21")})

    def test_window_menu_sheet_empty_copy_and_cut(self):
        (self.root / PATH).write_bytes(SAMPLES["Плотный"])
        with self.session() as page:
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            install_menu(page)
            open_sheet(page)
            for end, text, cells in ((None, "", ["0:0"]), ('cell="1:3"', "\n", ["0:0", "1:0"])):
                with self.subTest(end=end):
                    page.evaluate("navigator.clipboard.writeText('Марка')")
                    select(page, 'cell="0:3"', end)
                    edit(page, "Copy")
                    self.assertEqual(page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n"), text)
                    select(page, 'cell="0:0"')
                    edit(page, "Paste")
                    expect(page.locator('[data-cell="0:0"]')).to_have_text("")
                    self.assertEqual(page.evaluate("active.changes"), {k: dict(value="") for k in cells})
                    edit(page, "Undo")
                    self.assertEqual(page.evaluate("active.changes"), {})

            page.evaluate("navigator.clipboard.writeText('Марка')")
            select(page, 'cell="0:0"')
            edit(page, "Cut")
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Строка 1")
            expect(page.locator('[data-cell="0:0"]')).to_have_text("")
            edit(page, "Undo")
            self.assertEqual(page.evaluate("active.changes"), {})
            page.locator("#sheetValue").evaluate("f => { f.focus(); f.setSelectionRange(0, 3); }")
            edit(page, "Copy")
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Стр")

    def test_sheet_clipboard_html(self):
        quoted, multiline = 'Текст "А" & <b>', "Б\nВ"
        (self.root / PATH).write_bytes(patch(SAMPLES["Новый"], {
            "0:0": dict(value=quoted), "1:0": dict(value=multiline)}))
        with self.session() as page:
            open_sheet(page)
            for start, end, values in (("0:0", None, [quoted]), ("1:0", None, [multiline]),
                                       ("0:0", "1:0", [quoted, multiline])):
                with self.subTest(start=start, end=end):
                    select(page, f'cell="{start}"', end and f'cell="{end}"')
                    html = clipboard_event(page, "copy")["text/html"]
                    rows = page.evaluate(r"""html => {
                        const doc = new DOMParser().parseFromString(html, "text/html");
                        const table = doc.querySelector("table#bettertools-sheet-tsv");
                        for (const br of table.querySelectorAll('br[style="mso-data-placement:same-cell"]'))
                            br.replaceWith("\n");
                        return Array.from(table.rows, row => Array.from(row.cells, cell => cell.textContent));
                    }""", html)
                    self.assertEqual(rows, [[value] for value in values])

    def test_sheet_paste_without_plain_text(self):
        (self.root / PATH).write_bytes(SAMPLES["Плотный"])
        with self.session() as page:
            def menu_paste(mime, value):
                page.evaluate("""([type, value]) => {
                    navigator.clipboard.read = async () => [{
                        types: [type], getType: async () => new Blob([value], {type})
                    }];
                }""", [mime, value])
                edit(page, "Paste")

            install_menu(page)
            open_sheet(page)
            select(page, 'cell="0:3"')
            copy = clipboard_event(page, "copy")
            self.assertEqual(copy["text/plain"], "")
            for i, mime in enumerate(("text/html", "application/x-bettertools-sheet-tsv")):
                with self.subTest(mime=mime):
                    select(page, f'cell="{i}:0"')
                    self.assertTrue(clipboard_event(page, "paste", {mime: copy[mime]}))
                    select(page, f'cell="{i + 2}:0"')
                    menu_paste(mime, copy[mime])
                    expect(page.locator(f'[data-cell="{i + 2}:0"]')).to_have_text("")
            cleared = {f"{i}:0": dict(value="") for i in range(4)}
            self.assertEqual(page.evaluate("active.changes"), cleared)
            select(page, 'cell="4:0"')
            self.assertFalse(clipboard_event(page, "paste", {"text/html": "<p>А</p>"}))
            menu_paste("text/html", "<p>А</p>")
            expect(page.locator("#status")).to_have_text("Вставка невозможна.")
            self.assertEqual(page.evaluate("active.changes"), cleared)

    def test_sheet_late_paste_keeps_new_selection(self):
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:0"')
            page.evaluate("""() => {
                navigator.clipboard.read = () => new Promise(resolve => { window.finishRead = resolve; });
                window.pendingPaste = sheetEditor.pasteFromClipboard();
            }""")
            select(page, 'cell="0:1"')
            page.evaluate("""() => {
                finishRead([new ClipboardItem({"text/plain": new Blob(["А"], {type: "text/plain"})})]);
                return pendingPaste;
            }""")
            self.assertEqual(page.evaluate("active.selection"), dict(r=0, c=1))
            self.assertEqual(page.evaluate("active.changes"), {})

    def test_parameter_in_spare_column(self):
        (self.root / PATH).write_bytes(PARAMETER_ROW)
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:10"')
            expect(page.locator("#sheetType")).to_have_value("Parameter")
            page.fill("#sheetValue", "Итого")
            save(page)
            expect(page.locator('[data-cell="0:10"]')).to_have_text("<Итого>")
            cell = project((self.root / PATH).read_bytes())["rows"][0]["cells"][10]
            self.assertEqual(cell["value"], "Итого")

    def test_paste_line_breaks(self):
        (self.root / PATH).write_bytes(SAMPLES["Новый"])
        with self.session() as page:
            open_sheet(page)
            for col, eol in enumerate(("\r\n", "\n", "\r")):
                select(page, f'cell="0:{col}"')
                page.locator("#sheetViewport").evaluate("""(el, text) => {
                    const data = new DataTransfer();
                    data.setData("text/plain", text);
                    el.dispatchEvent(new ClipboardEvent("paste", {clipboardData: data, bubbles: true, cancelable: true}));
                }""", "А" + eol + "Б" + eol)
                self.assertEqual(page.evaluate("key => active.changes[key].value", f"0:{col}"), "А\nБ\n")
            save(page)
            cells = project((self.root / PATH).read_bytes())["rows"][0]["cells"]
            self.assertEqual([cells[c]["value"] for c in range(3)], ["А\nБ\n"] * 3)

    def test_clipboard_range(self):
        (self.root / PATH).write_bytes(SAMPLES["Новый"])
        with self.session() as page:
            open_sheet(page)

            def transfer(action, text=None):
                return page.locator("#sheetViewport").evaluate("""(el, [action, text]) => {
                    if (text !== null || action === "copy") window.clip = new DataTransfer();
                    if (text !== null) window.clip.setData("text/plain", text);
                    el.dispatchEvent(new ClipboardEvent(action, {clipboardData: window.clip, bubbles: true,
                                                                 cancelable: true}));
                    return window.clip.getData("text/plain");
                }""", [action, text])

            select(page, 'cell="4:2"')
            transfer("paste", "11\t12\r\n21\t22\r\n")
            select(page, 'cell="5:3"', 'cell="4:2"')
            self.assertEqual(transfer("copy"), "11\t12\n21\t22")
            select(page, 'cell="4:5"')
            transfer("paste")
            page.click("#undoDraft")
            self.assertEqual(len(page.evaluate("Object.keys(active.changes)")), 4)
            page.click("#redoDraft")
            select(page, 'cell="4:7"')
            transfer("paste", 'A\t\t"С\tкавычкой ""\nвнутри"\n1\t2\t3')
            select(page, 'cell="4:9"', 'cell="5:9"')
            transfer("copy")
            select(page, 'cell="0:1"')
            transfer("paste")
            select(page, 'cell="0:3"')
            before = page.evaluate("active.changes")
            transfer("paste", "Строка\tНеверный\x01текст")
            expect(page.locator("#status")).to_contain_text("Недопустимое содержимое")
            self.assertEqual(page.evaluate("active.changes"), before)
            save(page)
            rows = project((self.root / PATH).read_bytes())["rows"]
            for col in (2, 5):
                self.assertEqual([rows[r]["cells"][c]["value"] for r in (4, 5) for c in (col, col + 1)],
                                 ["11", "12", "21", "22"])
            self.assertNotIn(8, rows[4]["cells"])
            self.assertEqual(rows[0]["cells"][1]["value"], 'С\tкавычкой "\nвнутри')
            self.assertEqual(rows[1]["cells"][1]["value"], "3")

    def test_reject_partial_paste(self):
        with self.session() as page:
            open_sheet(page)
            for target, reason in (("0:0", "объединения"), ("3:4", "только для чтения")):
                select(page, f'cell="{target}"')
                page.locator("#sheetViewport").evaluate(r"""el => {
                    const data = new DataTransfer();
                    data.setData("text/plain", "1\t2\n3\t4");
                    el.dispatchEvent(new ClipboardEvent("paste", {clipboardData: data, bubbles: true}));
                }""")
                expect(page.locator("#status")).to_contain_text(reason)
                self.assertFalse(page.evaluate("active.dirty"))
                self.assertEqual(page.evaluate("active.changes"), {})

            select(page, 'cell="6:7"')
            clipboard_event(page, "paste", {"text/plain": "1\t2\n3\t4"})
            expect(page.locator('[data-cell="7:8"]')).to_have_text("4")

    def test_xml_lock_reason(self):
        raw = SHEET.replace(b"<row>", b"<row><columnsID>missing</columnsID>", 1)
        (self.root / PATH).write_bytes(raw)
        with self.session() as page:
            open_sheet(page)
            expect(page.locator("#sheetLock")).to_be_visible()
            expect(page.locator("#sheetLock")).to_have_attribute("title", "Этот вид XML редактор не записывает")
            expect(page.locator("#sheetBorders")).to_be_disabled()

    def test_named_columns_on_default_grid(self):
        extra = f"<columns><id>{GRID}</id><size>2</size></columns>".encode()
        raw = SHEET.replace(b"</columns>", b"</columns>" + extra)
        raw = raw.replace(b"<row>", f"<row><columnsID>{GRID}</columnsID>".encode(), 1)
        area = dict(name="Итог", r=-1, end=-1, c=5, right=5, grid="")
        (self.root / PATH).write_bytes(patch(raw, {"area:new1": area}))
        with self.session() as page:
            open_sheet(page)
            page.select_option("#sheetArea", label="Итог")
            expect(page.locator("#sheetAddress")).to_have_text("R2C6")
            page.fill("#sheetValue", "Сумма")
            save(page)
            rows = project((self.root / PATH).read_bytes())["rows"]
            self.assertEqual(rows[1]["cells"][5]["value"], "Сумма")
            self.assertEqual(rows[0], project(raw)["rows"][0])

    def test_column_merge_and_address_names(self):
        (self.root / PATH).write_bytes(SAMPLES["Сетки"])
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="0:0"', 'cell="0:3"')
            borders(page, "left")
            expect(page.locator("#status")).to_contain_text("объединённых колонках")
            self.assertFalse(page.evaluate("active.dirty"))
            select(page, 'cell="4:1"')
            borders(page, "all")
            expect(page.locator('[data-cell="4:1"]')).to_have_css("border-right-style", "solid")
            name_area(page, "r1C1")
            expect(page.locator("#sheetDialog")).to_be_visible()
            for name in ("R2", "C3"):
                page.fill("#sheetName", name)
                page.click("#sheetProperties button[type=submit]")
                self.assertIn("адресом", page.locator("#sheetName").evaluate("el => el.validationMessage"))
            page.fill("#sheetName", "R2_Итог")
            page.click("#sheetProperties button[type=submit]")
            save(page)
            self.assertIn("R2_Итог", [a["name"] for a in project((self.root / PATH).read_bytes())["areas"]])

    def test_keep_selection_and_clear_empty_rows(self):
        raw = SAMPLES["Пустоты"].replace(b"</columns>", b"<columnsItem><index>8</index><column>"
                                         b"<formatIndex>0</formatIndex></column></columnsItem></columns>")
        (self.root / PATH).write_bytes(raw)
        with self.session() as page:
            open_sheet(page)
            select(page, 'row="1"', 'row="3"')
            borders(page, "all")
            expect(page.locator(".mxCell.inRange")).to_have_count(15)
            borders(page, "none")
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertEqual((self.root / PATH).read_bytes(), raw)
            borders(page, "outside", "thick")
            borders(page, "inside", "dotted")
            save(page)
            data = project((self.root / PATH).read_bytes())
            self.assertEqual(data["grids"][""]["size"], 5)
            self.assertEqual(sorted(data["rows"][2]["cells"]), list(range(5)))
            last = page.locator('[data-cell="2:4"]')
            expect(last).to_have_css("border-right-width", "3px")
            expect(last).to_have_css("border-left-style", "dotted")
            select(page, 'cell="6:1"', 'cell="7:3"')
            borders(page, "outside", "double")
            borders(page, "inside", "dashed")
            expect(page.locator('[data-cell="7:3"]')).to_have_css("border-left-style", "dashed")
            expect(page.locator('[data-cell="7:3"]')).to_have_css("border-bottom-style", "double")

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

    def test_font_zero_is_not_the_default(self):
        file = self.root / PATH
        file.write_bytes(patch(SAMPLES["Новый"], {"0:0": dict(value="Лево", bold=True, size=14),
                                                 "0:1": dict(value="Право", align="Right")}))
        with self.session() as page:
            open_sheet(page)
            expect(page.locator('[data-cell="0:0"]')).to_have_css("font-weight", "700")
            select(page, 'cell="0:1"')
            expect(page.locator('[data-cell="0:1"]')).to_have_css("font-weight", "400")
            expect(page.locator("#sheetBold")).to_have_attribute("aria-pressed", "false")
            expect(page.locator("#sheetSize")).to_have_value("8")
            page.click("#sheetItalic")
            save(page)
        data = project(file.read_bytes())
        style = data["formats"][data["rows"][0]["cells"][1]["f"]]
        face = data["fonts"][int(style["font"])]
        self.assertEqual((face["faceName"], face["height"], face["italic"]), ("Arial", "8", "true"))
        self.assertNotEqual(face.get("bold"), "true")
        inherited = file.read_bytes().replace(b"<height>10", b"<defaultFormatIndex>1</defaultFormatIndex><height>10")
        file.write_bytes(inherited)
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="1:0"')
            expect(page.locator("#sheetBold")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#sheetSize")).to_have_value("14")
        # A referenced style without a numeric height keeps the existing preview size.
        file.write_bytes(inherited.replace(b'height="14"', b'ref="style:Normal"')
                         .replace(b'kind="Absolute"', b'kind="StyleItem"'))
        with self.session() as page:
            open_sheet(page)
            select(page, 'cell="1:0"')
            expect(page.locator("#sheetSize")).to_have_value("10")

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
            select(page, 'cell="0:0"')
            self.assertEqual(clipboard_event(page, "copy")["text/plain"], "")
            self.assertFalse(clipboard_event(page, "paste", {"text/plain": "А"}))
            page.evaluate("""() => {
                navigator.clipboard.read = () => { throw Error("Unexpected clipboard read"); };
                return sheetEditor.pasteFromClipboard();
            }""")
            self.assertEqual(page.evaluate("active.changes"), {})
            self.assertFalse(page.evaluate("active.dirty"))
            headers = {"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"}
            reply = page.request.post(page.url + "api/save", headers=headers,
                                      data=dict(path=PATH, revision=page.evaluate("active.revision"),
                                                changes={"0:0": dict(borders={"topBorder": "thin"})}))
            self.assertFalse(reply.ok)
            self.assertIn("поддержк", reply.json()["error"])
