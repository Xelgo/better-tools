"""End-to-end document/preview/save contract shared by the form editor and MCP."""

import sys
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from app import Conflict, Dump, document, revision, save
from form_controls import FIELDS, DECORATIONS
from form_elements import project
from form_events import CATALOG
from language import using
from metadata import xml
from xml_schema import form_elements, form_fields


def field(name, datatype):
    return f'<Attribute name="{name}"><Type><Type>{datatype}</Type></Type></Attribute>'


def prop(doc, name, key):
    item = next(n for n in doc["nodes"] if n["name"] == name and n.get("orderGroup"))
    return next(p for p in item["props"] if p["key"] == key)


class KindChanges(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dump = Dump(temp.name)
        (self.dump.root / "Configuration.xml").write_bytes(b"<MetaDataObject><Configuration/></MetaDataObject>")
        self.rel = "CommonForms/Example/Ext/Form.xml"
        self.file = Path(temp.name) / self.rel
        self.file.parent.mkdir(parents=True)

    def form(self, controls, extra="", base=""):
        text = (f'<Form version="2.20">\r\n<ChildItems>{controls}</ChildItems>\r\n'
                f'<Attributes>{field("Text", "xs:string")}{field("Flag", "xs:boolean")}{extra}</Attributes>'
                f'{base}</Form>')
        self.raw = text.encode("utf-8-sig")
        self.file.write_bytes(self.raw)
        return document(self.dump, self.rel, self.raw)

    def apply(self, *steps, preview=False):
        return save(self.dump, dict(path=self.rel, revision=revision(self.raw), changes={},
                                    structure=dict(formSteps=list(steps))), preview)

    def reject(self, *steps):
        with self.assertRaises(ValueError):
            self.apply(*steps)
        self.assertEqual(self.file.read_bytes(), self.raw)

    def test_field_kind_preview_commit_and_stale_revision(self):
        doc = self.form('<InputField name="Sample" id="7"><DataPath>Text</DataPath><!--keep-->'
                        '<Visible>false</Visible><ContextMenu name="Menu" id="8"/>'
                        '<ExtendedTooltip name="Tip" id="9"/><Events><Event name="OnChange">Run</Event>'
                        '</Events></InputField>')
        kinds = prop(doc, "Sample", "ElementKind")
        self.assertEqual(kinds["choices"], doc["formPaths"]["Text"]["kinds"])
        self.assertEqual(kinds["value"], "InputField")
        self.assertNotIn("CheckBoxField", kinds["choices"])
        self.assertIn("RadioButtonField", kinds["choices"])
        step = dict(changeKind=dict(name="Sample", kind="RadioButtonField"))
        preview = self.apply(step, preview=True)
        self.assertEqual(self.file.read_bytes(), self.raw)
        self.assertEqual(preview["addedElement"], "Sample")
        self.assertEqual(prop(preview, "Sample", "ElementKind")["value"], "RadioButtonField")
        self.assertIn("choices", prop(preview, "Sample", "RadioButtonType"))
        self.reject(dict(step, previewRevision="stale"))
        self.apply(dict(step, previewRevision=preview["previewRevision"]))
        self.assertEqual(self.file.read_bytes(), self.raw.replace(b"InputField", b"RadioButtonField"))
        with self.assertRaises(Conflict):
            self.apply(step)

    def test_designer_primitive_kinds_in_order(self):
        doc = self.form("", field("Count", "xs:decimal") + field("Day", "xs:dateTime"))
        expected = {
            "Text": ["RadioButtonField", "PictureField", "HTMLDocumentField", "TextDocumentField"],
            "Count": ["CheckBoxField", "RadioButtonField", "PictureField", "ProgressBarField", "TrackBarField"],
            "Day": ["CalendarField"],
            "Flag": ["CheckBoxField", "PictureField"],
        }
        for path, extra in expected.items():
            info = doc["formPaths"][path]
            self.assertEqual(list(info["kinds"]), ["InputField", "LabelField", *extra])
            self.assertEqual(info["kind"], "CheckBoxField" if path == "Flag" else "InputField")
        for path in ("Day", "Flag"):
            self.reject(dict(element=dict(kind="RadioButtonField", dataPath=path)))
        bind = dict(element=dict(name="Sample", kind="CheckBoxField", dataPath="Count"))
        self.reject(bind, dict(changeDataPath=dict(name="Sample", dataPath="Day")))
        self.apply(bind, dict(changeKind=dict(name="Sample", kind="PictureField")),
                   dict(changeDataPath=dict(name="Sample", dataPath="Flag")))
        self.assertEqual(xml(self.file).findtext("ChildItems/PictureField/DataPath"), "Flag")

    def test_designer_references_type_sets_and_composite(self):
        defined = self.dump.root / "DefinedTypes"
        defined.mkdir()
        (defined / "Code.xml").write_text(
            "<MetaDataObject><DefinedType><Properties><Name>Code</Name><Type><Type>xs:string</Type></Type>"
            "</Properties></DefinedType></MetaDataObject>")
        doc = self.form("", field("Any", "cfg:AnyIBRef") + field("Catalogs", "cfg:CatalogRef")
                        + field("One", "cfg:CatalogRef.Goods") + field("Pretty", "v8ui:FormattedString")
                        + field("Color", "v8ui:Color") + field("Code", "cfg:DefinedType.Code")
                        + field("Mixed", "xs:string</Type><Type>xs:decimal")
                        + '<Attribute name="Arbitrary"><Type/></Attribute><Attribute name="DefaultText"/>')
        paths = doc["formPaths"]
        for path in ("Any", "Catalogs", "Mixed", "Color", "Arbitrary"):
            self.assertEqual(list(paths[path]["kinds"]), ["InputField", "LabelField"])
            self.reject(dict(element=dict(kind="RadioButtonField", dataPath=path)))
        self.assertIn("RadioButtonField", paths["One"]["kinds"])
        self.assertEqual(paths["Pretty"]["kind"], "LabelField")
        self.assertEqual(paths["Code"]["types"], ["cfg:DefinedType.Code"])
        self.assertEqual(paths["Code"]["kinds"], paths["Text"]["kinds"])
        self.assertEqual(paths["DefaultText"]["kinds"], paths["Text"]["kinds"])

    def test_special_fields_and_settings(self):
        types = dict(Period="v8:StandardPeriod", Key="v8:UUID", Style="v8ui:Border",
                     Char="cfg:Characteristic.Example", Options="dcsset:SettingsComposer",
                     Selection="dcsset:Filter", Codes="v8:ValueListType")
        paths = self.form("", "".join(field(k, t) for k, t in types.items()))["formPaths"]
        self.assertEqual(list(paths["Period"]["kinds"]), ["InputField", "LabelField", "PeriodField"])
        self.assertEqual(paths["Period"]["kind"], "InputField")
        self.assertEqual(list(paths["Key"]["kinds"]), ["LabelField"])
        for key in ("Style", "Char"):
            self.assertEqual(list(paths[key]["kinds"]), ["InputField", "LabelField"])
        self.assertEqual(list(paths["Codes"]["kinds"]), ["InputField", "LabelField", "Table"])
        self.assertFalse(paths["Options"]["kinds"])
        for key in ("Selection", "Options.Settings", "Options.UserSettings", "Options.FixedSettings"):
            self.assertEqual(list(paths[key]["kinds"]), ["Table"])
        self.assertEqual(sum(bool(p.get("composerParent")) for p in paths.values()), 26)
        self.assertEqual(paths["Options.Settings.HasFilter"]["kind"], "CheckBoxField")
        self.assertEqual(paths["Options.FixedSettings.ReportStructurePicture"]["kind"], "PictureField")
        self.assertEqual(list(paths["Options.UserSettings.Value"]["kinds"]), ["InputField", "LabelField"])
        first = dict(element=dict(name="Normal", dataPath="Options.Settings"))
        second = dict(element=dict(name="User", dataPath="Options.UserSettings"))
        self.reject(dict(element=dict(dataPath="Options")))
        self.reject(first, dict(element=dict(parent="Normal", dataPath="Options.UserSettings.Setting")))
        self.apply(first, second, dict(element=dict(parent="User", dataPath="Options.UserSettings.Setting")))
        normal, user = xml(self.file).findall("ChildItems/Table")
        self.assertEqual(normal.findtext("Representation"), "Tree")
        self.assertIsNone(normal.find("ChildItems"))
        self.assertEqual(user.findtext("ViewMode"), "All")
        self.assertIsNone(user.find("ComplexSettingsViewMode"))
        self.assertEqual(user.findtext("ChildItems/InputField/DataPath"), "Options.UserSettings.Setting")

    def test_composer_titles_in_english_interface(self):
        with using("en"):
            doc = self.form("", field("Options", "dcsset:SettingsComposer"))
            self.assertEqual(doc["formPaths"]["Options.Settings"]["title"], "Settings")
            self.apply(dict(element=dict(name="Grid", dataPath="Options.Settings")),
                       dict(element=dict(parent="Grid", dataPath="Options.Settings.ReportStructure")),
                       dict(element=dict(parent="Grid", dataPath="Options.Settings.Use", title="Мой флаг")))
        titles = xml(self.file).findall(".//Title/item")
        self.assertEqual([(item.findtext("lang"), item.findtext("content")) for item in titles],
                         [("ru", "Настройки"), ("ru", "СтруктураОтчета"), ("ru", "Мой флаг")])

    def test_object_containers_are_not_fields(self):
        refs = dict(Owner="cfg:CatalogObject.Goods", Report="cfg:ReportObject", Constants="cfg:ConstantsSet")
        doc = self.form("", "".join(field(k, t) for k, t in refs.items()))
        for key in refs:
            info = doc["formPaths"][key]
            self.assertFalse(info["kinds"])
            self.assertFalse(info["kind"])
            self.reject(dict(element=dict(dataPath=key)))

    def test_create_and_rebind(self):
        doc = self.form('<InputField name="Sample" id="8"/>')
        self.assertEqual(prop(doc, "Sample", "DataPath")["kind"], "dataPath")
        bind = dict(changeDataPath=dict(name="Sample", dataPath="Flag"))
        toggle = dict(changeKind=dict(name="Sample", kind="CheckBoxField"))
        self.reject(dict(changeDataPath=dict(name="Sample", dataPath="Absent")))
        self.reject(bind, toggle, dict(changeDataPath=dict(name="Sample", dataPath="Text")))
        self.reject(dict(element=dict(kind="CheckBoxField", dataPath="Text")))
        self.apply(bind, toggle, dict(element=dict(kind="RadioButtonField", dataPath="Text")))
        root = xml(self.file)
        self.assertEqual(root.findtext("ChildItems/CheckBoxField/DataPath"), "Flag")
        self.assertEqual(root.findtext("ChildItems/RadioButtonField/DataPath"), "Text")
        self.assertIsNotNone(root.find("ChildItems/RadioButtonField/ContextMenu"))

    def test_extension_identity_and_preservation(self):
        old = '<LabelDecoration name="Base" id="1"/>'
        own = '<LabelDecoration name="Extra" id="9"><Visible>false</Visible></LabelDecoration>'
        base = f'<BaseForm><ChildItems>{old}</ChildItems></BaseForm>'
        doc = self.form(old + own, base=base)
        self.assertEqual(prop(doc, "Base", "ElementKind")["kind"], "readonly")
        self.assertEqual(prop(doc, "Extra", "ElementKind")["kind"], "choice")
        self.reject(dict(changeKind=dict(name="Base", kind="PictureDecoration")))
        self.reject(dict(changeKind=dict(name="Extra", kind="InputField")))
        self.apply(dict(changeKind=dict(name="Extra", kind="PictureDecoration")))
        self.assertEqual(self.file.read_bytes(), self.raw.replace(own.encode(), own.replace("Label", "Picture").encode()))

    def test_incompatible_properties_events_and_support_block_change(self):
        step = dict(changeKind=dict(name="Sample", kind="RadioButtonField"))
        for authored in ('<Mask>AA</Mask>', '<Events><Event name="StartChoice">Choose</Event></Events>',
                         '<Unknown/>'):
            self.form(f'<InputField name="Sample" id="7"><DataPath>Text</DataPath>{authored}</InputField>')
            self.reject(step)
        self.form('<InputField name="Sample" id="7"><DataPath>Text</DataPath></InputField>')
        with self.assertRaises(ValueError):
            project(self.dump, self.rel, self.raw, dict(formSteps=[step]), None, self.dump.support, 0)
        self.reject(dict(changeKind=dict(name="Sample", kind="InputField><Other")))
        self.reject(dict(changeKind=dict(name="Absent", kind="RadioButtonField")))
        self.reject(dict(changeKind=dict(name="Sample", kind="RadioButtonField"), element={}))

    def test_specialized_types_and_table_members(self):
        table = ('<Attribute name="Rows"><Type><Type>v8:ValueTable</Type></Type><Columns>'
                 '<Column name="Text"><Type><Type>xs:string</Type></Type></Column></Columns></Attribute>')
        doc = self.form('<Table name="Grid" id="1"><DataPath>Rows</DataPath><ChildItems>'
                        '<InputField name="Cell" id="7"/></ChildItems></Table>',
                        table + field("Graph", "d8p1:Chart"))
        self.assertEqual(doc["formPaths"]["Graph"]["kind"], "ChartField")
        self.assertEqual(list(doc["formPaths"]["Rows"]["kinds"]), ["Table"])
        self.reject(dict(changeDataPath=dict(name="Cell", dataPath="Text")))
        self.reject(dict(element=dict(dataPath="Graph", kind="CheckBoxField")))
        self.apply(dict(changeDataPath=dict(name="Cell", dataPath="Rows.Text")),
                   dict(element=dict(dataPath="Graph")))
        self.assertEqual(xml(self.file).findtext(".//InputField/DataPath"), "Rows.Text")
        self.assertEqual(xml(self.file).findtext(".//ChartField/DataPath"), "Graph")

    def test_field_catalog_and_legacy_names(self):
        aliases = {"LableField", "LableDecoration"}
        for version in ("2.20", "2.21"):
            tags = {t for t in form_elements(version) if t.endswith(("Field", "Decoration"))}
            self.assertEqual(tags - aliases, (FIELDS | DECORATIONS).keys())
            for tag in tags - aliases:
                self.assertIn(tag, CATALOG)
                self.assertIn("UserVisible", form_fields(version, tag))
                if tag in FIELDS:
                    self.assertIn("DataPath", form_fields(version, tag))
        doc = self.form('<LableField name="Old" id="2"/><LableDecoration name="Other" id="3"/>')
        for name in ("Old", "Other"):
            self.assertEqual(prop(doc, name, "ElementKind")["kind"], "readonly")

    def test_list_as_table_and_incompatible_type_change(self):
        doc = self.form('<InputField name="Input" id="1"><DataPath>Items</DataPath></InputField>',
                        field("Items", "v8:ValueListType"))
        self.assertIn("Table", doc["formPaths"]["Items"]["kinds"])
        self.assertEqual(doc["formPaths"]["Items"]["kind"], "Table")
        self.assertNotIn("Table", prop(doc, "Input", "ElementKind")["choices"])
        table = dict(element=dict(kind="Table", dataPath="Items"))
        self.reject(table, dict(attributeType=dict(name="Items", type="string")))
        self.apply(table)
        columns = xml(self.file).findall("ChildItems/Table/ChildItems/*")
        self.assertEqual([(n.tag, n.findtext("DataPath")) for n in columns],
                         [("CheckBoxField", "Items.Check"), ("InputField", "Items.Value"),
                          ("InputField", "Items.Presentation"), ("PictureField", "Items.Picture")])

    def test_auto_columns_skip_incompatible_types(self):
        doc = self.form("", '<Attribute name="Rows"><Type><Type>v8:ValueTable</Type></Type><Columns>'
                        '<Column name="Graph"><Type><Type>chart:Chart</Type></Type></Column></Columns></Attribute>')
        self.assertFalse(doc["formPaths"]["Rows.Graph"]["kinds"])
        self.apply(dict(element=dict(dataPath="Rows")))
        self.assertIsNone(xml(self.file).find("ChildItems/Table/ChildItems"))

    def test_role_exceptions_and_reset(self):
        cfg = self.dump.root / "Configuration.xml"
        cfg.write_bytes(b"<MetaDataObject><Configuration><ChildObjects><Role>Reviewer</Role>"
                        b"</ChildObjects></Configuration></MetaDataObject>")
        doc = self.form('<InputField name="Sample" id="7"><DataPath>Text</DataPath></InputField>')
        self.assertEqual(doc["visibilityRoles"], ["Reviewer"])
        self.assertEqual(prop(doc, "Sample", "UserVisible")["kind"], "userVisible")
        values = dict(common=False, roles=dict(Reviewer=True))
        step = dict(changeVisibility=dict(name="Sample", **values))
        for invalid in (dict(Reviewer="true"), {"Fake": True}, {"Reviewer><x": False}):
            self.reject(dict(changeVisibility=dict(name="Sample", common=True, roles=invalid)))
        preview = self.apply(step, preview=True)
        self.assertEqual(json.loads(prop(preview, "Sample", "UserVisible")["value"]), values)
        self.assertEqual(self.file.read_bytes(), self.raw)
        result = self.apply(step)
        self.assertEqual(json.loads(prop(result, "Sample", "UserVisible")["value"]), values)
        self.assertEqual(xml(self.file).findtext(".//UserVisible/Common"), "false")
        self.assertEqual(xml(self.file).find(".//UserVisible/Value").get("name"), "Role.Reviewer")
        self.raw = self.file.read_bytes()
        cfg.write_bytes(b"<MetaDataObject><Configuration/></MetaDataObject>")
        self.reject(step)
        cfg.write_bytes(b"<MetaDataObject><Configuration><ChildObjects><Role>Reviewer</Role>"
                        b"</ChildObjects></Configuration></MetaDataObject>")
        self.apply(dict(changeVisibility=dict(name="Sample", common=True, roles={})))
        self.assertIsNone(xml(self.file).find(".//UserVisible"))

    def test_preserve_complex_role_markup(self):
        for value in ('<Common>false</Common><!--custom-->', '<Common>true</Common><Other/>',
                      '<Common>false</Common><Value name="Role.Absent">true</Value>'):
            doc = self.form(f'<Button name="Cmd" id="2"><UserVisible>{value}</UserVisible></Button>')
            self.assertEqual(prop(doc, "Cmd", "UserVisible")["kind"], "readonly")
            self.reject(dict(changeVisibility=dict(name="Cmd", common=True, roles={})))


if __name__ == "__main__":
    unittest.main()
