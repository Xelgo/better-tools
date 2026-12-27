"""End-to-end document/preview/save contract shared by the form editor and MCP."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from app import Conflict, Dump, document, revision, save
from form_elements import project
from metadata import xml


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


if __name__ == "__main__":
    unittest.main()
