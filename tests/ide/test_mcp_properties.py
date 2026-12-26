"""The metadata and form tools read and edit the same values as the property palette."""

from test_mcp_modules import McpArea
from check_forms import descriptor, expect, write


def translation(lang, text):
    return f"<v8:item><v8:lang>{lang}</v8:lang><v8:content>{text}</v8:content></v8:item>"


class McpProperties(McpArea):
    def document(self, props="", children=""):
        self.root = self.folder / "Учёт"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт", "<Document>Заказ</Document>"))
        write(self.root, "Documents/Заказ.xml", descriptor("Document", "Заказ", children, props))
        self.attach("configuration", self.root)

    def details(self, full=False):
        item, = self.ask("get_metadata_details", "Учёт", objectFqns=["Document.Заказ"], full=full)["objects"]
        return item["properties"]

    def test_long_references(self):
        names = ["AccumulationRegister." + "А" * 40 + str(i) for i in range(9)]
        items = "".join(f"<xr:Item>{name}</xr:Item>" for name in names)
        self.document(f"<RegisterRecords>{items}</RegisterRecords>")
        with self.subTest("summary"):
            self.assertEqual(self.details()["RegisterRecords"], names)
        field = next(p for p in self.details(full=True) if p["key"] == "RegisterRecords")
        self.assertTrue(field["value"].endswith(" … (9)"))

    def test_synonym(self):
        self.document("<Synonym>" + translation("en", "Order") + translation("ru", "Заказ") + "</Synonym>")
        self.assertEqual(self.details()["Synonym"], "Заказ")
        self.ask("modify_metadata", "Учёт", fqn="Document.Заказ", properties=[dict(name="Synonym", value="Заявка")])
        self.assertEqual([(p.get("language"), p["value"]) for p in self.details(True) if p["key"] == "Synonym"],
                         [(None, "Заявка"), ("en", "Order")])

    def test_missing_russian_synonym(self):
        self.document("<Synonym>" + translation("en", "Order") + "</Synonym>")
        before = (self.root / "Documents/Заказ.xml").read_bytes()
        reply = self.ask("modify_metadata", "Учёт", fqn="Document.Заказ",
                         properties=[dict(name="Synonym", language="ru", value="Заявка")])
        self.assertIn("русск", reply.get("error", ""))
        self.assertEqual((self.root / "Documents/Заказ.xml").read_bytes(), before)

    def form(self):
        self.document(children="<Form>Карточка</Form>")
        path = "Documents/Заказ/Forms/Карточка"
        write(self.root, path + ".xml", descriptor("Form", "Карточка"))
        controls = "".join(f'<LabelDecoration name="Текст{i}" id="{i}"><Title>'
                           + translation("en", f"Label {i}") + (translation("ru", "Подпись") if i < 3 else "")
                           + "</Title></LabelDecoration>" for i in (1, 2, 3))
        write(self.root, path + "/Ext/Form.xml", f'<Form xmlns:v8="v8"><ChildItems>{controls}</ChildItems></Form>')
        return path

    def test_form_translations(self):
        path = self.form() + "/Ext/Form.xml"
        form = "Document.Заказ.Form.Карточка"
        snap = self.ask("get_form_layout_snapshot", "Учёт", formPath=form)
        refs = [item["ref"] for item in snap["children"]]
        args = dict(formPath=form, revision=snap["revision"])
        changes = [dict(name="Title", value="Цена", language="ru")]
        before = self.text(self.root, path)
        reply = self.ask("form_element_properties", "Учёт", **args, refs=refs, changes=changes)
        self.assertIn("Недоступное общее свойство Title", reply.get("error", ""))
        self.assertEqual(self.text(self.root, path), before)
        args["refs"] = refs[:2]
        props = self.ask("form_element_properties", "Учёт", **args)["properties"]
        with self.subTest("translations"):
            self.assertEqual([(p.get("language"), p["value"], p["mixed"]) for p in props if p["key"] == "Title"],
                             [(None, "Подпись", False), ("en", None, True)])
        self.ask("form_element_properties", "Учёт", **args, changes=changes)
        self.assertEqual(self.text(self.root, path), before.replace("Подпись", "Цена"))

    def test_palette_translations(self):
        path = self.form()
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", path + ".xml")
            parts = page.locator("#outline .part")
            parts.get_by_text("Текст1", exact=True).click()
            parts.get_by_text("Текст2", exact=True).click(modifiers=["ControlOrMeta"])
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")
            titles = page.locator('#palette [data-key="Title"] textarea')
            expect(titles.first).to_have_value("Подпись")
            expect(titles.last).to_have_attribute("placeholder", "Разные значения")
            titles.first.fill("Цена")
            parts.get_by_text("Текст2", exact=True).click()
            expect(titles.first).to_have_value("Цена")
            expect(titles.last).to_have_value("Label 2")
