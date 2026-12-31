"""The selection of the form editor after a paste whose answer the user waited for."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_copy_items as items
from check_forms import expect


class PasteSelection(unittest.TestCase):
    """The form of test_copy_items: its fixture and its page are used without its tests."""

    def setUp(self):
        items.CopyItems.setUp(self)

    def editor(self):
        return items.CopyItems.editor(self)

    def test_click_during_a_paste_keeps_the_clicked_item(self):
        page = self.editor()

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        part("Поле").click()
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        part("Добавить").click()
        # The answer of the paste is held back while the user clicks another item.
        page.evaluate("""() => {
            const post = metadataTools.post;
            window.held = Promise.withResolvers();
            window.release = () => { metadataTools.post = post; held.resolve(); };
            metadataTools.post = async (name, body, ...rest) => {
                if (name === "preview" && body?.structure?.formSteps?.some(step => step.element?.paste)) {
                    window.holding = true;
                    await held.promise;
                }
                return post(name, body, ...rest);
            };
        }""")
        page.keyboard.press("ControlOrMeta+v")
        page.wait_for_function("window.holding")
        # The clicked item stands after the insertion point: its id in the new document is another.
        part("Закрыть").click()
        old = page.evaluate("active.ref")
        page.evaluate("release()")
        page.wait_for_function("!active.previewing")
        expect(part("Поле1")).to_be_visible()
        self.assertNotEqual(page.evaluate("active.ref"), old)
        # The click wins over the pasted item: the next Ctrl+C copies the clicked item.
        expect(page.locator("#outline .picked")).to_have_text("Закрыть")
        self.assertTrue(page.evaluate("active.dirty"))
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Закрыть")
        # Undo and redo restore a correct selection.
        page.click("#undoDraft")
        expect(part("Поле1")).to_have_count(0)
        expect(page.locator("#outline .picked")).to_have_text("Добавить")
        page.click("#redoDraft")
        expect(page.locator("#outline .picked")).to_have_text("Закрыть")
        page.click("#undoDraft")
        expect(part("Поле1")).to_have_count(0)
        # Without a click the pasted item is selected as before.
        part("Поле").click()
        page.keyboard.press("ControlOrMeta+c")
        part("Добавить").click()
        page.keyboard.press("ControlOrMeta+v")
        page.wait_for_function("active.dirty && !active.previewing")
        expect(page.locator("#outline .picked")).to_have_text("Поле1")
