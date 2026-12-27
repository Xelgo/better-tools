"""Реквизиты внешних объектов в окне и через MCP. Состав свойств по выгрузке 1С 8.5.1."""

from test_mcp_external_forms import ExternalObjects
from check_forms import expect, name
from metadata import xml

STORAGE = {"Indexing", "FullTextSearch", "DataHistory"}
FILL = {"FillFromFillingValue", "FillValue"}
LEGACY = (b"<FillFromFillingValue>false</FillFromFillingValue><FillValue/>"
          b"<Indexing>DontIndex</Indexing><FullTextSearch>Use</FullTextSearch><DataHistory>Use</DataHistory>")
EXTRA = b"<FutureProperty>42</FutureProperty>"


def keys(item):
    return {child.tag for child in item.find("Properties")}


class ExternalFields(ExternalObjects):
    def source(self, member):
        return self.shared / member / (member + ".xml")

    def details(self, member, *fqns):
        return self.ok("get_metadata_details", member, objectFqns=list(fqns), full=True)["objects"]

    def check_fields(self, member):
        owner = xml(self.source(member))[0]
        field, section = owner.findall("ChildObjects/Attribute") + owner.findall("ChildObjects/TabularSection")
        column, = section.findall("ChildObjects/Attribute")
        self.assertFalse(keys(field) & (STORAGE | FILL))
        self.assertIn("FillChecking", keys(field))
        self.assertEqual(keys(section), {"Name", "Synonym", "Comment", "ToolTip", "FillChecking"})
        self.assertEqual(keys(column), keys(field) | FILL)
        prefix = owner.tag.removeprefix("External")
        table = section.findtext("Properties/Name")
        self.assertEqual([t.get("name") for t in section.findall("InternalInfo/GeneratedType")],
                         [f"{prefix}{kind}.{member}.{table}" for kind in ("TabularSection", "TabularSectionRow")])

    def test_batch_creates_section_and_column(self):
        for member, form in self.paths.items():
            with self.subTest(member=member):
                root = form.partition(".Form.")[0]
                table = root + ".TabularSection." + name()
                column = table + ".Attribute." + name()
                field = root + ".Attribute." + name()
                operations = [dict(action="create", fqn=fqn) for fqn in (table, column, field)]
                self.ok("apply_metadata_changes", member, operations=operations)
                self.check_fields(member)
                attr, section, cell = self.details(member, field, table, column)
                self.assertFalse({p["key"] for p in attr["properties"]} & (FILL | STORAGE))
                self.assertNotIn("LineNumberLength", {p["key"] for p in section["properties"]})
                self.assertEqual({p["key"] for p in cell["properties"]} & (FILL | STORAGE), FILL)
                self.ok("modify_metadata", member, fqn=column, properties=[dict(name="Type", value="Number(9,2)")])
                self.check_fields(member)
                self.assertEqual(xml(self.source(member)).findtext(
                    ".//TabularSection/ChildObjects/Attribute/Properties/Type/Type"), "xs:decimal")

    def legacy(self, member, root):
        fields = [root + ".Attribute." + name() for _ in range(2)]
        self.ok("apply_metadata_changes", member, operations=[dict(action="create", fqn=f) for f in fields])
        file = self.source(member)
        before = file.read_bytes()
        self.assertNotIn(b"<Indexing>", before)
        file.write_bytes(before.replace(b"<FillChecking>", EXTRA + LEGACY + b"<FillChecking>"))
        self.assertEqual(file.read_bytes().count(LEGACY), 2)
        return fields

    def test_legacy_cleanup_only_on_field_save(self):
        for member, form in self.paths.items():
            with self.subTest(member=member):
                root = form.partition(".Form.")[0]
                first, second = self.legacy(member, root)
                file = self.source(member)
                old = file.read_bytes()
                ids = [item.get("uuid") for item in xml(old).findall(".//Attribute")]
                for item in self.details(member, first, second):
                    self.assertFalse({p["key"] for p in item["properties"]} & (STORAGE | FILL))
                self.assertEqual(file.read_bytes(), old)
                self.assertIn("error", self.ask("modify_metadata", member, fqn=first,
                                               properties=[dict(name="Indexing", value="Index")]))
                self.assertIn("error", self.ask("modify_metadata", member, fqn=first, revision="old",
                                               properties=[dict(name="Type", value="Boolean")]))
                self.assertEqual(file.read_bytes(), old)
                self.ok("modify_metadata", member, fqn=root, properties=[dict(name="Comment", value=name())])
                self.assertEqual(file.read_bytes().count(LEGACY), 2)
                self.ok("modify_metadata", member, fqn=second, properties=[dict(name="Type", value="Boolean")])
                self.assertEqual(file.read_bytes().count(LEGACY), 1)
                self.assertEqual([keys(a) & (STORAGE | FILL) for a in xml(file).findall(".//Attribute")],
                                 [STORAGE | FILL, set()])
                self.ok("modify_metadata", member, fqn=first, properties=[dict(name="Synonym", value=name())])
                self.assertNotIn(LEGACY, file.read_bytes())
                self.assertEqual(file.read_bytes().count(EXTRA), 2)
                self.assertEqual([item.get("uuid") for item in xml(file).findall(".//Attribute")], ids)

    def test_legacy_column_keeps_fill_and_section_until_edited(self):
        member = self.report
        root = self.paths[member].partition(".Form.")[0]
        table = root + ".TabularSection." + name()
        column = table + ".Attribute." + name()
        self.ok("apply_metadata_changes", member, operations=[dict(action="create", fqn=f) for f in (table, column)])
        file = self.source(member)
        length = b"<LineNumberLength>9</LineNumberLength>"
        original = file.read_bytes().replace(b"<FillChecking>", length + b"<FillChecking>", 1)
        file.write_bytes(original.replace(b"<FillFromFillingValue>", b"<Indexing>DontIndex</Indexing><FillFromFillingValue>"))
        section, field = self.details(member, table, column)
        self.assertNotIn("LineNumberLength", {p["key"] for p in section["properties"]})
        self.assertNotIn("Indexing", {p["key"] for p in field["properties"]})
        self.ok("modify_metadata", member, fqn=column, properties=[dict(name="Comment", value=name())])
        self.assertIn(length, file.read_bytes())
        self.assertNotIn(b"<Indexing>", file.read_bytes())
        self.ok("modify_metadata", member, fqn=table, properties=[dict(name="Comment", value=name())])
        self.assertNotIn(length, file.read_bytes())
        self.assertTrue(FILL <= keys(xml(file).find(".//TabularSection/ChildObjects/Attribute")))

    def test_legacy_palette(self):
        member = self.processor
        root = self.paths[member].partition(".Form.")[0]
        field, _ = self.legacy(member, root)
        file = self.source(member)
        before = file.read_bytes()
        with self.page() as page:
            page.locator("#tree .row").filter(has_text=member).last.click(button="right")
            page.locator("#context").get_by_text("Свойства", exact=True).click()
            page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
            page.locator("#outline").get_by_text(field.split(".")[-1], exact=True).click()
            palette = page.locator("#palette")
            if not palette.is_visible():
                page.dispatch_event("#panelToggle", "click")
            expect(palette.locator('[data-key="FillChecking"]')).to_have_count(1)
            for key in STORAGE | FILL:
                expect(palette.locator(f'[data-key="{key}"]')).to_have_count(0)
            self.assertEqual(file.read_bytes(), before)
            comment = palette.locator('[data-key="Comment"]').locator("input, textarea").first
            comment.fill(name())
            comment.press("Tab")
            page.click("#save")
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertEqual(file.read_bytes().count(LEGACY), 1)

    def test_window_creates_fields(self):
        with self.page() as page:
            for member in self.paths:
                with self.subTest(member=member):
                    page.locator("#tree .row").filter(has_text=member).last.click(button="right")
                    page.locator("#context").get_by_text("Свойства", exact=True).click()
                    page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
                    for kind in ("Attribute", "TabularSection", "ColumnAttribute"):
                        page.click("#addField")
                        expect(page.locator(f'#metadataKind option[value="{kind}"]')).to_have_count(1)
                        page.select_option("#metadataKind", kind)
                        page.fill("#metadataName", name())
                        page.click("#metadataDone")
                        expect(page.locator("#metadataDialog")).to_be_hidden()
                    page.click("#save")
                    page.wait_for_function("active.ready && !active.dirty && !active.saving")
                    self.check_fields(member)
