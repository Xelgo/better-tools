"""Tab pressed before the hints of the object search arrive waits for them instead of leaving the field."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, reader, sync_playwright, write

# Holds the answers with members until release(), which returns when the page has handled them.
HOLD_MEMBERS = """() => {
    const members = metadataMembers, answers = [];
    let open;
    const gate = new Promise(resolve => open = resolve);
    window.metadataMembers = (...args) => {
        const answer = gate.then(() => members(...args));
        answers.push(answer);
        return answer;
    };
    window.release = async () => {
        open();
        await Promise.all(answers);
        await new Promise(resolve => setTimeout(resolve));
    };
}"""

# Lists of types and objects do not ask for members: hold the request to the search worker.
HOLD_OBJECTS = """() => {
    const post = Worker.prototype.postMessage, held = [];
    Worker.prototype.postMessage = function (message, ...rest) {
        if (message?.hint === undefined) return post.call(this, message, ...rest);
        held.push(() => post.call(this, message, ...rest));
    };
    window.release = () => held.splice(0).forEach(send => send());
}"""


def catalog(root, name, *attributes):
    children = "".join(f'<Attribute uuid="{uuid4()}"><Properties><Name>{key}</Name></Properties></Attribute>'
                       for key in attributes)
    write(root, f"Catalogs/{name}.xml", descriptor("Catalog", name, children))


class SearchTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        env = patch.dict(os.environ, ONEC_NO_LSP="1")
        env.start()
        self.addCleanup(env.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve() / "src"
        write(root, "Configuration.xml", descriptor(
            "Configuration", "Проверка", "<Catalog>Банки</Catalog><Catalog>Валюты</Catalog>"))
        catalog(root, "Банки", "Адрес")
        catalog(root, "Валюты", "Кратность", "Курс")
        server = reader(root)
        url = server.__enter__()
        self.addCleanup(server.__exit__, None, None, None)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.set_default_timeout(20000)
        self.page.goto(url)
        self.field = self.page.locator("#filter")
        self.hints = self.page.locator("#treeHints")
        self.choices = self.hints.locator("[role=option]")
        expect(self.field).to_be_enabled()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def press_tab(self):
        # The keyboard of the page, unlike the locator, does not bring the focus back to the field.
        self.page.keyboard.press("Tab")

    def waiting_tab(self):
        """Choose the group of attributes with the mouse and press Tab before its list arrives."""
        self.field.fill("Справочник.Валюты.")
        self.field.press("Control+Space")
        expect(self.choices).to_have_text(["Реквизиты."])
        self.page.evaluate(HOLD_MEMBERS)
        self.choices.click()
        self.press_tab()
        expect(self.field).to_be_focused()
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.")
        expect(self.hints).to_be_hidden()

    def test_tab_takes_the_first_member(self):
        self.waiting_tab()
        self.page.evaluate("release()")
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.Кратность")
        expect(self.field).to_be_focused()

    def test_escape_cancels(self):
        self.waiting_tab()
        self.page.keyboard.press("Escape")
        self.page.evaluate("release()")
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.")
        expect(self.hints).to_be_hidden()
        expect(self.field).to_be_focused()
        self.press_tab()
        expect(self.field).not_to_be_focused()

    def test_typing_cancels(self):
        self.waiting_tab()
        self.page.keyboard.type("Ку")
        self.page.evaluate("release()")
        expect(self.choices).to_have_text(["Курс"])
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.Ку")

    def check_nothing_to_insert(self, query):
        self.page.evaluate(HOLD_MEMBERS)
        self.field.fill(query)
        self.field.press("Control+Space")
        self.press_tab()
        expect(self.field).to_be_focused()
        self.page.evaluate("release()")
        expect(self.hints).to_be_hidden()
        expect(self.field).to_have_value(query)
        expect(self.field).to_be_focused()
        # The waiting Tab is dropped, the next one leaves the field as usual.
        self.press_tab()
        expect(self.field).not_to_be_focused()

    def test_empty_answer(self):
        self.check_nothing_to_insert("Справочник.Валюты.Отсутствует")

    def test_error_answer(self):
        failed = []

        def fail(route):
            failed.append(route.request.url)
            route.fulfill(status=500, json={"error": "Проверочный отказ"})

        self.page.route("**/api/branch?**", fail)
        self.check_nothing_to_insert("Справочник.Банки.")
        self.assertTrue(failed)

    def test_tab_takes_the_first_object_of_a_chosen_type(self):
        self.field.fill("Спра")
        self.field.press("Control+Space")
        expect(self.choices).to_have_text(["Справочник."])
        self.page.evaluate(HOLD_OBJECTS)
        self.choices.click()
        self.press_tab()
        expect(self.field).to_be_focused()
        self.page.evaluate("release()")
        expect(self.field).to_have_value("Справочник.Банки")


if __name__ == "__main__":
    unittest.main()
