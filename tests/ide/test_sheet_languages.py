"""The language selected in a spreadsheet also governs the text shown in Designer."""

from itertools import permutations

from test_mcp_modules import McpArea, PURPOSE
from test_sheet_borders import SAMPLES, save
from check_forms import descriptor, expect, write
from metadata import xml
import app
import creation
import spreadsheet


def language(root, name, code, extra=""):
    write(root, "Configuration.xml", descriptor("Configuration", root.name,
          f"<Language>{name}</Language><Document>Заказ</Document>",
          extra + f"<DefaultLanguage>Language.{name}</DefaultLanguage>"))
    write(root, "Languages/" + name + ".xml", descriptor("Language", name,
          properties=f"<LanguageCode>{code}</LanguageCode>"))
    write(root, "Documents/Заказ.xml", descriptor("Document", "Заказ"))


class SheetLanguages(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / "Учёт"
        language(self.main, "English", "en")
        self.attach("configuration", self.main)

    def check_language(self, raw, code="en", name="English"):
        settings = xml(raw).find("languageSettings")
        self.assertIsNotNone(settings)
        self.assertEqual([settings.findtext(path) for path in ("currentLanguage", "defaultLanguage",
                         "languageInfo/id", "languageInfo/code", "languageInfo/description")],
                         [code, code, code, name, name])

    def test_mcp_common_and_extension(self):
        extension = self.folder / "Дополнение"
        write(extension, "Configuration.xml", descriptor("Configuration", extension.name, properties=PURPOSE))
        self.attach("extension", extension, owner="main")
        for root in (self.main, extension):
            reply = self.ask("create_metadata", root.name, fqn="CommonTemplate.Печать")
            self.assertNotIn("error", reply)
            self.check_language((root / "CommonTemplates/Печать/Ext/Template.xml").read_bytes())
        own = self.folder / "Перевод"
        language(own, "Deutsch", "de", PURPOSE)
        self.attach("extension", own, owner="main")
        reply = self.ask("create_metadata", own.name, fqn="Document.Заказ.Template.Печать")
        self.assertNotIn("error", reply)
        raw = (own / "Documents/Заказ/Templates/Печать/Ext/Template.xml").read_bytes()
        self.check_language(raw, "de", "Deutsch")
        edited = spreadsheet.patch(raw, {"0:0": dict(value="Preis")})
        self.assertEqual(xml(edited).findtext(".//tl/item/lang"), "de")

    def test_mcp_repairs_text_and_number_formats_in_configuration_language(self):
        fqn = "CommonTemplate.Печать"
        self.assertNotIn("error", self.ask("create_metadata", self.main.name, fqn=fqn))
        path = self.main / "CommonTemplates/Печать/Ext/Template.xml"
        path.write_bytes(SAMPLES["Новый"].replace(b"</document>",
            b"<format><format><v8:item><v8:lang>ru</v8:lang><v8:content>NFD=1</v8:content>"
            b"</v8:item></format></format></document>"))
        before = self.ask("read_sheet_template", self.main.name, fqn=fqn)
        change = dict(op="setCell", row=20, column=1, type="Text", value="Price", numberFormat="NFD=2")
        saved = self.ask("edit_sheet_template", self.main.name, fqn=fqn, revision=before["revision"],
                         operations=[change])
        self.assertTrue(saved.get("changed"), saved)
        raw = path.read_bytes()
        self.check_language(raw)
        self.assertEqual(xml(raw).findtext(".//tl/item/lang"), "en")
        self.assertEqual([i.text for i in xml(raw).findall("format/format/item/lang")], ["en", "en"])
        view = self.ask("read_sheet_template", self.main.name, fqn=fqn,
                        range=dict(row=20, column=1, endRow=20, endColumn=1))
        self.assertEqual(view["cells"][0]["numberFormat"], "NFD=2")

    def test_old_sheet_repaired_on_change_only(self):
        path = "Documents/Заказ/Templates/Печать/Ext/Template.xml"
        raw = SAMPLES["Новый"].replace(b"<empty>true</empty>",
            b"<c><c><f>0</f><tl><v8:item><v8:lang>ru</v8:lang><v8:content>Price</v8:content></v8:item></tl></c></c>")
        file = self.main / path
        file.parent.mkdir(parents=True)
        file.write_bytes(raw)
        original = file.read_bytes()
        dump = app.Dump(self.main)
        doc = app.document(dump, path, original)
        self.assertEqual(doc["sheet"]["rows"][0]["cells"][0]["value"], "Price")
        self.assertEqual(file.read_bytes(), original)
        self.assertEqual(spreadsheet.patch(original, {}), original)
        app.save(dump, dict(path=path, revision=doc["revision"], changes={"0:1": dict(value="Total")}))
        self.check_language(file.read_bytes())
        self.assertEqual([(item.findtext("lang"), item.findtext("content")) for item in xml(file).iter("item")],
                         [("en", "Price"), ("en", "Total")])

    def test_preserve_settings_and_other_translations(self):
        settings = (b"<languageSettings>  <currentLanguage>de</currentLanguage>\r\n"
                    b"<defaultLanguage>ru</defaultLanguage></languageSettings>")
        raw = SAMPLES["Новый"].replace(b"<columns>", settings + b"<columns>").replace(b"<empty>true</empty>",
              b"<c><c><tl><v8:item><v8:lang>ru</v8:lang><v8:content>A</v8:content></v8:item></tl></c></c>")
        edited = spreadsheet.patch(raw, {"0:0": dict(value="B")})
        self.assertIn(settings, edited)
        self.assertEqual([item.findtext("content") for item in xml(edited).iter("item")], ["A", "B"])
        self.assertEqual(spreadsheet.project(edited)["rows"][0]["cells"][0]["value"], "B")
        native = spreadsheet.patch(SAMPLES["Сетки"], {"0:1": dict(value="B")})
        self.assertIsNone(xml(native).find("languageSettings"))
        self.assertEqual({el.text for el in xml(native).iter("lang")}, {"#"})

    def test_cell_variants_after_save(self):
        def items(codes):
            return "".join(f"<v8:item><v8:lang>{code}</v8:lang><v8:content>{code}</v8:content></v8:item>"
                           for code in codes)

        settings = ("", "<languageSettings/>", "<languageSettings><currentLanguage/></languageSettings>",
                    "<languageSettings><defaultLanguage>en</defaultLanguage></languageSettings>",
                    *[f"<languageSettings><currentLanguage>{code}</currentLanguage>"
                      "<defaultLanguage>de</defaultLanguage></languageSettings>" for code in ("ru", "en", "#")])
        variants = [group for n in range(4) for group in permutations(("ru", "#", "en"), n)]
        for block in settings:
            for codes in variants:
                for neighbor in ("ru", "#"):
                    with self.subTest(block=block, codes=codes, neighbor=neighbor):
                        cells = (f"<c><c><f>1</f><tl>{items(codes)}</tl></c></c>"
                                 f"<c><c><tl>{items([neighbor])}</tl></c></c>")
                        raw = SAMPLES["Новый"].replace(b"<columns>", (block + "<columns>").encode())
                        raw = raw.replace(b"<empty>true</empty>", cells.encode()).replace(
                            b"</document>", f"<format><format>{items(codes)}</format></format></document>".encode())
                        for text in ("Цена", "Сумма"):
                            raw = spreadsheet.patch(raw, {"0:0": dict(value=text, numberFormat=text)})
                            sheet = spreadsheet.project(raw)
                            cell = sheet["rows"][0]["cells"][0]
                            self.assertEqual(cell["value"], text)
                            self.assertEqual(sheet["formats"][cell["f"]]["format"], text)
                            if block:
                                self.assertIn(block.encode(), raw)
                            fmt = xml(raw).findall("format")[cell["f"] - 1]
                            code = sheet["language"]
                            self.assertEqual([i.findtext("lang") for i in fmt.findall("format/item")
                                              if i.findtext("content") == text], [code if code and code != "#" else "ru"])

    def test_external_wizard_and_save(self):
        for kind, name in (("ExternalReport", "Продажи"), ("ExternalDataProcessor", "Обмен")):
            write(self.folder, name + ".xml", descriptor(kind, name))
            self.attach("external", self.folder / (name + ".xml"), owner="main")
            dump = app.Dump(self.folder, external=name + ".xml")
            catalog = creation.catalog(dump)
            self.assertEqual(set(catalog["descriptors"][kind]), {"Form", "Template"})
            self.assertEqual(list(catalog["templateTypes"]), ["SpreadsheetDocument"] +
                             ["DataCompositionSchema"] * (kind == "ExternalReport"))
            with self.assertRaisesRegex(ValueError, "табличный макет"):
                creation.create(dump, dict(path=dump.external, kind="Template", templateType="TextDocument"), ValueError)
        with self.page() as page:
            for name in ("Продажи", "Обмен"):
                page.locator("#tree .row").filter(has_text=name).last.click(button="right")
                page.locator("#context").get_by_text("Создать · Макет…").click()
                page.fill("#metadataName", "Печать")
                page.click("#metadataDone")
                expect(page.locator("#metadataDialog")).to_be_hidden()
                cell = page.locator('#sheetGrid [data-cell="0:0"]')
                cell.click()
                page.keyboard.press("F2")
                page.keyboard.insert_text("Total")
                page.keyboard.press("Enter")
                save(page)
                raw = (self.folder / name / "Templates/Печать/Ext/Template.xml").read_bytes()
                self.check_language(raw)
                self.assertEqual(xml(raw).findtext(".//tl/item/lang"), "en")

        # The same objects must still accept the MCP operations after the wizard saved a sheet.
        for kind, name in (("ExternalReport", "Продажи"), ("ExternalDataProcessor", "Обмен")):
            form = self.ask("create_metadata", name, fqn=f"{kind}.{name}.Form.Карточка")
            self.assertNotIn("error", form)
            self.assertTrue((self.folder / name / "Forms/Карточка/Ext/Form.xml").is_file())
        schema = "ExternalReport.Продажи.Template.Схема"
        result = self.ask("create_external_report_dcs", "Продажи", fqn=schema)
        self.assertNotIn("error", result)
        report = xml(self.folder / "Продажи.xml")[0]
        self.assertEqual(report.findtext("Properties/MainDataCompositionSchema"), schema)
        self.assertEqual([item.text for item in report.findall("ChildObjects/Template")], ["Печать", "Схема"])
