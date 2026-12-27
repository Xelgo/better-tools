"""Sparse font changes on arbitrary 1C forms."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from properties import inspect_xml, patch_xml
from metadata import xml


def form(content):
    return f'<Form version="2.20"><ChildItems><InputField name="Field" id="1">{content}</InputField></ChildItems></Form>'.encode()


def prop(raw, key="Font"):
    node = next(node for node in inspect_xml(raw)["nodes"] if node["kind"] == "InputField")
    return next(p for p in node["props"] if p["key"] == key)


class Font(unittest.TestCase):
    def test_font_and_title_font(self):
        raw = form("<Visible>false</Visible>")
        style = {"kind": "StyleItem", "ref": "style:NormalTextFont"}
        attrs = {"faceName": 'A&B "Sans"', "kind": "Absolute", "height": "11", "bold": "true"}
        data = patch_xml(raw, {prop(raw)["id"]: json.dumps(attrs), prop(raw, "TitleFont")["id"]: json.dumps(style)})
        self.assertEqual(xml(data).find(".//Font").attrib, attrs)
        self.assertEqual(json.loads(prop(data, "TitleFont")["value"]), style)
        self.assertIn(b"xmlns:style=", data)
        self.assertEqual(data, patch_xml(data, {prop(data)["id"]: prop(data)["value"]}))
        updated = patch_xml(data, {prop(data)["id"]: json.dumps(dict(attrs, italic="true"))})
        self.assertEqual(xml(updated).find(".//Font").get("italic"), "true")
        restored = patch_xml(updated, {prop(updated)["id"]: "", prop(updated, "TitleFont")["id"]: ""})
        self.assertIsNone(xml(restored).find(".//Font"))
        self.assertIsNone(xml(restored).find(".//TitleFont"))
        self.assertEqual(xml(restored).findtext(".//Visible"), "false")

    def test_unknown_and_invalid(self):
        for content in ('<Font future="true"/>', '<Font><Other/></Font>', '<Font><!--keep--></Font>',
                        '<Font kind="Future"/>', '<Font/><Font/>', '<Font kind="StyleItem"/>'):
            raw = form(content)
            self.assertEqual(prop(raw)["kind"], "readonly")
            self.assertEqual(patch_xml(raw, {}), raw)
            with self.assertRaises(ValueError):
                patch_xml(raw, {prop(raw)["id"]: ""})
        raw = form("")
        for bad in ('[]', '{', '{"kind":"StyleItem"}', '{"bold":"yes"}', '{"bad":"tag"}',
                    '{"height":"-2"}', '{"kind":"StyleItem","ref":"style:bad ref"}'):
            with self.assertRaises(ValueError):
                patch_xml(raw, {prop(raw)["id"]: bad})
