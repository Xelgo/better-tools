"""Insertions in the form editor preserve the surrounding XML."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from form_elements import attribute_step, place


class FormElements(unittest.TestCase):
    def test_insertions(self):
        for newline, encoding in (("\r\n", "utf-8-sig"), ("\n", "utf-8")):
            def form(body):
                return ("<Form>\n\t<!-- keep -->\n\t" + body + "\n</Form>").replace("\n", newline).encode(encoding)

            with self.subTest(newline=newline):
                raw = form("<Attributes/>")
                raw, _ = attribute_step(raw, dict(name="Флаг", type="boolean"), None, False, None, 0)
                attributes = ('<Attributes>\n\t\t<Attribute name="Флаг" id="1">\n'
                              '\t\t\t<Type xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xs="http://www.w3.org/2001/XMLSchema">\n'
                              '\t\t\t\t<v8:Type>xs:boolean</v8:Type>\n\t\t\t</Type>\n\t\t</Attribute>\n\t</Attributes>')
                self.assertEqual(raw, form(attributes))
                controls = ""
                for name, uid in (("А", 1), ("Б", 4)):
                    raw, _ = place(raw, dict(kind="InputField", name=name), {})
                    controls += (f'\t\t<InputField name="{name}" id="{uid}">\n'
                                 f'\t\t\t<ContextMenu name="{name}КонтекстноеМеню" id="{uid + 1}"/>\n'
                                 f'\t\t\t<ExtendedTooltip name="{name}РасширеннаяПодсказка" id="{uid + 2}"/>\n'
                                 '\t\t</InputField>\n')
                    self.assertEqual(raw, form("<ChildItems>\n" + controls + "\t</ChildItems>\n\t" + attributes))
