"""The language selected in a spreadsheet also governs the text shown in Designer."""

from test_mcp_modules import McpArea, PURPOSE
from test_sheet_borders import SAMPLES, save
from check_forms import descriptor, expect, write
from metadata import xml
import app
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

    def test_external_wizard_and_save(self):
        for kind, name in (("ExternalReport", "Продажи"), ("ExternalDataProcessor", "Обмен")):
            write(self.folder, name + ".xml", descriptor(kind, name))
            self.attach("external", self.folder / (name + ".xml"), owner="main")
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
