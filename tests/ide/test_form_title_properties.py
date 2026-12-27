"""Editing decoration Title and translations in a synthetic Designer export."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from app import Dump, document, save
from attribute_removal import checked_patch
from metadata import xml
from properties import inspect_xml, patch_xml


def form(title, kind="LabelDecoration"):
    return (f'<Form version="2.20" xmlns:v8="http://v8.1c.ru/8.1/data/core">\r\n'
            f'<ChildItems><{kind} name="Tag" id="1">{title}<!--keep--></{kind}></ChildItems>'
            f'</Form>').encode("utf-8-sig")


def item(code, text):
    return f'<v8:item><v8:lang>{code}</v8:lang><v8:content>{text}</v8:content></v8:item>'


def fields(doc):
    return {p.get("language", "ru") if p["key"] == "Title" else p["key"]: p
            for p in doc["nodes"][1]["props"]}


class DecorationTitle(unittest.TestCase):
    def test_preserve_unedited_translations_and_extensions(self):
        other = item("en", "&#x41; &lt;custom tag&gt;B&lt;/&gt;")
        raw = form("<Title formatted='true'>" + other + "<!--ok-->" + item("ru", "Test") + "</Title>")
        raw = raw.replace(b"</Form>", b"<BaseForm>" + raw[raw.index(b"<ChildItems>"):-7] + b"</BaseForm></Form>")
        props = fields(inspect_xml(raw))
        flag = props["TitleFormatted"]
        self.assertEqual(flag["value"], "true")
        changes = {flag["id"]: "false", props["ru"]["id"]: "A <b>B</> & C"}
        output = patch_xml(raw, changes)
        self.assertEqual(output, raw.replace(b"Test", b"A &lt;b&gt;B&lt;/&gt; &amp; C", 1)
                         .replace(b"'true'", b"'false'", 1))
        read = fields(inspect_xml(output))
        self.assertEqual(read["TitleFormatted"]["value"], "false")
        self.assertEqual(read["ru"]["value"], "A <b>B</> & C")
        self.assertEqual(patch_xml(output, changes), output)
        with self.assertRaises(ValueError):
            patch_xml(raw, {flag["id"]: "1"})

    def test_languages_from_base_and_sparse_title(self):
        with TemporaryDirectory() as temp:
            dump = Dump(temp)
            root = Path(temp)
            (root / "Configuration.xml").write_bytes(b"<MetaDataObject><Configuration/></MetaDataObject>")
            base = root / "base"
            (base / "Languages").mkdir(parents=True)
            dump.base_dump = Dump(base)
            (base / "Configuration.xml").write_bytes(
                b"<MetaDataObject><Configuration><ChildObjects><Language>English</Language>"
                b"</ChildObjects></Configuration></MetaDataObject>")
            (base / "Languages/English.xml").write_bytes(
                b"<MetaDataObject><Language><Properties><LanguageCode>en</LanguageCode>"
                b"</Properties></Language></MetaDataObject>")
            rel = "CommonForms/Example/Ext/Form.xml"
            path = root / rel
            path.parent.mkdir(parents=True)
            for title in ("", '<Title/>', '<Title formatted="true"/>', '<Title>' + item("ru", "Old") + '</Title>'):
                with self.subTest(title=title):
                    raw = form(title, "PictureDecoration")
                    path.write_bytes(raw)
                    doc = document(dump, rel, raw)
                    self.assertEqual(doc["titleLanguages"]["en"], "English")
                    props = fields(doc)
                    self.assertTrue(props["en"]["newTranslation"])
                    changes = {props["TitleFormatted"]["id"]: "true", props["en"]["id"]: "<b>Text</>",
                               props["ru"]["id"]: "Строка\n2"}
                    saved = save(dump, dict(path=rel, revision=doc["revision"], changes=changes))
                    read = fields(saved)
                    self.assertEqual(read["en"]["value"], "<b>Text</>")
                    self.assertEqual(read["ru"]["value"], "Строка\n2")
                    self.assertNotIn(b"\n", path.read_bytes().replace(b"\r\n", b""))
                    title, = xml(path).findall("ChildItems/PictureDecoration/Title")
                    self.assertEqual(title.get("formatted"), "true")
                    self.assertEqual(len(title), 2)
                    cleared = patch_xml(path.read_bytes(), {read["en"]["id"]: ""})
                    self.assertEqual(fields(inspect_xml(cleared))["ru"]["value"], "Строка\n2")

    def test_support_and_empty_title(self):
        class Locked:
            rules = True

            def annotate(self, nodes, mode):
                for node in nodes:
                    node["support"] = node["kind"] == "Form"

        raw = form('<Title/>')
        props = fields(inspect_xml(raw))
        change = {props["TitleFormatted"]["id"]: "true"}
        with self.assertRaises(ValueError):
            checked_patch(raw, change, {}, Locked(), True)
        with self.assertRaises(ValueError):
            patch_xml(raw, {"0.0.0.0@Title:xx": "Unlisted language"})
        output = patch_xml(raw, change)
        self.assertEqual(output, raw.replace(b"<Title/>", b'<Title formatted="true"/>'))
        self.assertEqual(fields(inspect_xml(output))["TitleFormatted"]["value"], "true")

    def test_unsafe_or_unsupported_titles(self):
        for title in ('<Title formatted="invalid"/>', '<Title/>' * 2,
                      '<Title>' + item("ru", "A") * 2 + '</Title>',
                      '<Title>' + item("en", "<Child/>") + '</Title>'):
            props = fields(inspect_xml(form(title)))
            self.assertNotIn("TitleFormatted", props)
            self.assertEqual(props["ru"]["kind"], "readonly")
        self.assertNotIn("TitleFormatted", fields(inspect_xml(form("", "LabelField"))))
