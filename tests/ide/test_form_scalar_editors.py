"""Namespace scope and non-destructive scalar edits in managed forms."""
from pathlib import Path
import sys
import unittest
from xml.dom.minidom import parseString

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from properties import inspect_xml, patch_xml


def form(content):
    return (f'<Form version="2.20"><ChildItems><InputField name="Field" id="1">'
            f'{content}</InputField></ChildItems></Form>').encode()


def props(raw, key):
    field = next(n for n in inspect_xml(raw)["nodes"] if n["kind"] == "InputField")
    return [p for p in field["props"] if p["key"] == key]


class ScalarEditors(unittest.TestCase):
    def test_qname_after_sibling(self):
        for prefix, suffix, name in (("web", "colors/web", "Red"), ("win", "colors/windows", "Window"),
                                     ("style", "style", "FormTextColor")):
            uri = "http://v8.1c.ru/8.1/data/ui/" + suffix
            sibling = f'<BackColor xmlns:{prefix}="{uri}">{prefix}:{name}</BackColor>'
            for content in ("", "<TextColor>#123456</TextColor>"):
                with self.subTest(prefix=prefix, existing=bool(content)):
                    raw = form(sibling + content)
                    value = prefix + ":" + name
                    data = patch_xml(raw, {props(raw, "TextColor")[0]["id"]: value})
                    self.assertIn(sibling.encode(), data)
                    with parseString(data) as doc:
                        field = doc.getElementsByTagName("TextColor")[0]
                        self.assertEqual(field.getAttribute("xmlns:" + prefix), uri)
                        self.assertEqual(field.firstChild.data, value)
                    item, = props(data, "TextColor")
                    self.assertEqual(item["kind"], "text")
                    self.assertEqual(patch_xml(data, {item["id"]: value}), data)
                    reset = patch_xml(data, {item["id"]: item["default"]})
                    self.assertTrue(props(reset, "TextColor")[0]["implicit"])
                    self.assertIn(sibling.encode(), reset)

    def test_preserve_complex_and_duplicate_properties(self):
        for key, value, replacement, default in (("Shortcut", "Ctrl+Del", "F12", ""),
                                                  ("TitleTextColor", "#123456", "web:Red", "auto")):
            leaf = f"<{key}>{value}</{key}>"
            for content in (leaf * 2, f'<{key} mode="custom">{value}</{key}>',
                            f"<{key}>{value}<Extra/></{key}>", f"<{key}><![CDATA[{value}]]></{key}>",
                            f"<{key}>{value}<!--preserve--></{key}>", f"<{key}><?keep custom?>{value}</{key}>"):
                with self.subTest(content=content):
                    raw = form(content)
                    fields = props(raw, key)
                    self.assertEqual(len(fields), 2 if content == leaf * 2 else 1)
                    for field in fields:
                        self.assertEqual(field["kind"], "readonly")
                        for new_value in (default, replacement):
                            with self.assertRaises(ValueError):
                                patch_xml(raw, {field["id"]: new_value})
                    edited = patch_xml(raw, {props(raw, "Visible")[0]["id"]: "false"})
                    self.assertIn(content.encode(), edited)

    def test_shortcut_replacement_and_reset(self):
        raw = form("<Shortcut>Alt+Ins</Shortcut>")
        changed = patch_xml(raw, {props(raw, "Shortcut")[0]["id"]: "Ctrl+BackSpace"})
        self.assertEqual(changed, raw.replace(b"Alt+Ins", b"Ctrl+BackSpace"))
        reset = patch_xml(changed, {props(changed, "Shortcut")[0]["id"]: ""})
        self.assertTrue(props(reset, "Shortcut")[0]["implicit"])
