"""Insertions in the form editor preserve the surrounding XML."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import expect, project, reader, sync_playwright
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

    def test_first_drop_keeps_data_tree_open(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "Проект"
            data = project(root, " ")
            file = root / data["path"] / "Ext/Form.xml"
            file.write_bytes(file.read_bytes().replace(b"<ChildItems> </ChildItems>", b""))
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.goto(url)
                    page.wait_for_selector("#tree .row")
                    page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                    expand = page.locator("#formData .mainAttribute [data-expand]")
                    expand.click()
                    field = page.locator(f'#formData [data-form-path="{data["main"]}.Date"]')
                    field.drag_to(page.locator('#outline [data-ref="0"]'))
                    page.wait_for_function("!active.previewing && active.dirty")
                    expect(expand).to_have_attribute("aria-expanded", "true")
                    expect(field).to_be_visible()
                finally:
                    browser.close()
