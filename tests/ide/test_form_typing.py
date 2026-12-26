"""Typing in the property inspector of a managed form."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import project, reader, sync_playwright


class FormTyping(unittest.TestCase):
    def test_preview(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root)
            browser = tools.chromium.launch()
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.clock.install()
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                page.locator(".paper .input").first.click()
                page.clock.pause_at(4_000_000_000_000)
                page.evaluate("""() => {
                    const title = active.byId.get(active.ref).props.find(p => p.key === "Title");
                    window.typeTitle = text => {
                        const field = $("prop-" + title.id);
                        field.value = text;
                        field.dispatchEvent(new Event("input"));
                        return active.changes[title.id];
                    };
                    window.draws = [0, 0, 0];
                    ["preview", "outline", "formData"].forEach((id, i) => {
                        new MutationObserver(() => draws[i]++).observe($(id), {childList: true});
                    });
                }""")
                word = "Количество"
                for i in range(1, len(word) + 1):
                    self.assertEqual(page.evaluate("typeTitle", word[:i]), word[:i])
                    if i < len(word):
                        page.clock.run_for(250)
                page.clock.run_for(299)
                self.assertEqual(page.evaluate("draws"), [0, 0, 0])
                page.clock.run_for(1)
                self.assertEqual(page.evaluate("draws"), [1, 1, 1])
                self.assertIn(word, page.text_content("#preview"))
                self.assertIn(word, page.locator("#outline .picked").get_attribute("title"))

                # Undo, redo and a change of selection before the next preview.
                page.evaluate('typeTitle("Сумма")')
                page.evaluate('$("undoDraft").click()')
                self.assertFalse(page.evaluate("active.dirty"))
                page.evaluate('$("redoDraft").click()')
                self.assertIn("Сумма", page.text_content("#preview"))
                draws = page.evaluate("draws")
                page.clock.run_for(300)
                self.assertEqual(page.evaluate("draws"), draws)
                page.evaluate('typeTitle("Остаток")')
                page.evaluate('document.querySelector("#outline [data-ref=\'0\']").click()')
                page.clock.run_for(300)
                self.assertEqual(page.evaluate("active.ref"), "0")
                self.assertIn("Остаток", page.text_content("#preview"))

                # Closing asks about the unsaved value. Cancel and save it immediately.
                page.evaluate('document.querySelector(".paper .input").click()')
                page.evaluate('typeTitle("Поступление")')
                page.evaluate('document.querySelector("#tabs .tabClose").click()')
                self.assertTrue(page.locator("dialog.question").is_visible())
                page.evaluate('document.querySelector("dialog.question button:not(.yes)").click()')
                page.evaluate("saveActive()")
                self.assertFalse(page.evaluate("active.dirty"))
                file = root / data["path"] / "Ext/Form.xml"
                self.assertIn("Поступление", file.read_text("utf-8-sig"))
            browser.close()
