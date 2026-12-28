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

    def details(self, full=False, fqn="Document.Заказ"):
        item, = self.ask("get_metadata_details", "Учёт", objectFqns=[fqn], full=full)["objects"]
        return item["properties"]

    def test_long_references(self):
        names = ["AccumulationRegister." + "А" * 40 + str(i) for i in range(9)]
        items = "".join(f"<xr:Item>{name}</xr:Item>" for name in names)
        self.document(f"<RegisterRecords>{items}</RegisterRecords>")
        with self.subTest("summary"):
            self.assertEqual(self.details()["RegisterRecords"], names)
        field = next(p for p in self.details(full=True) if p["key"] == "RegisterRecords")
        self.assertTrue(field["value"].endswith(" … (9)"))

    def test_owners(self):
        self.root = self.folder / "Учёт"
        names = [f"Catalog.Владелец{i}" for i in range(40)]
        items = "".join(f"<xr:Item>{name}</xr:Item>" for name in names)
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт", "<Catalog>Товары</Catalog>"))
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", properties=f"<Owners>{items}</Owners>"))
        self.attach("configuration", self.root)
        self.assertEqual(self.details(fqn="Catalog.Товары")["Owners"], names)
        owners = next(p for p in self.details(True, "Catalog.Товары") if p["key"] == "Owners")
        self.assertEqual([item["name"] for item in owners["items"]], names)

    def test_empty_references(self):
        self.document("<RegisterRecords/><BasedOn/><InputByString/>")
        props = self.details()
        for key in ("RegisterRecords", "BasedOn", "InputByString"):
            with self.subTest(key):
                self.assertEqual(props[key], [])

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
        title = translation("en", "Order") + translation("ru", "Заказ")
        write(self.root, path + "/Ext/Form.xml",
              f'<Form xmlns:v8="v8"><Title>{title}</Title><ChildItems>{controls}</ChildItems></Form>')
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
        self.assertIn("У свойства Title нет русского перевода, общего для всех элементов", reply.get("error", ""))
        self.assertEqual(self.text(self.root, path), before)
        args["refs"] = refs[:2]
        props = self.ask("form_element_properties", "Учёт", **args)["properties"]
        with self.subTest("translations"):
            self.assertEqual([(p.get("language"), p["value"], p["mixed"]) for p in props if p["key"] == "Title"],
                             [(None, "Подпись", False), ("en", None, True)])
        self.ask("form_element_properties", "Учёт", **args, changes=changes)
        self.assertEqual(self.text(self.root, path), before.replace("Подпись", "Цена"))

    def test_formatted_decoration_translations(self):
        path = self.form() + "/Ext/Form.xml"
        form = "Document.Заказ.Form.Карточка"

        def request(**kw):
            snap = self.ask("get_form_layout_snapshot", "Учёт", formPath=form)
            return self.ask("form_element_properties", "Учёт", formPath=form, refs=[snap["children"][0]["ref"]],
                            revision=snap["revision"], **kw)

        props = request()["properties"]
        mode, = [p for p in props if p["key"] == "TitleFormatted"]
        self.assertFalse(mode["readOnly"])
        self.assertEqual(mode["value"], "false")
        change = [dict(name="TitleFormatted", value=True), dict(name="Title", value="<b>Текст</>"),
                  dict(name="Title", value="<b>Text</>", language="en")]
        before = self.text(self.root, path)
        self.assertIn("error", request(changes=change + [dict(name="Title", value="?", language="xx")]))
        self.assertEqual(before, self.text(self.root, path))
        self.assertEqual(request(changes=change)["updated"], 1)
        props = request()["properties"]
        self.assertEqual({p.get("language", "ru"): p["value"] for p in props if p["key"] == "Title"},
                         {"ru": "<b>Текст</>", "en": "<b>Text</>"})
        self.assertEqual(next(p["value"] for p in props if p["key"] == "TitleFormatted"), "true")
        self.assertEqual(request(changes=[dict(name="TitleFormatted", value=False)])["updated"], 1)
        self.assertIn("&lt;b&gt;Text&lt;/&gt;", self.text(self.root, path))

    def test_palette_form_title(self):
        path = self.form()
        layout = path + "/Ext/Form.xml"
        before = self.text(self.root, layout)
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", path + ".xml")
            page.locator('#outline [data-ref="0"]').click()
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")
            titles = page.locator('#palette [data-key="Title"] textarea')
            expect(titles).to_have_count(2)
            expect(titles.first).to_have_value("Заказ")
            expect(titles.last).to_have_value("Order")
            titles.first.fill("Заявка")
            page.click("#save")
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertEqual(self.text(self.root, layout), before.replace("Заказ", "Заявка"))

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
            expect(titles).to_have_count(1)
            page.locator('#palette [data-key="Title"] .chooseTitle').click()
            helper = page.locator("#wsDialog .formTitleEditor")
            expect(helper.locator("[data-lang=ru] textarea")).to_have_value("Цена")
            expect(helper.locator("[data-lang=en] textarea")).to_have_value("Label 2")
