"""The Linux window: WebKitGTK reports a key by the character of the active layout.

Chromium does not, so the tests send events with the key codes that WebKitGTK gives.
"""

import sys
import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, expect, open_module

GTK = """() => {
    Object.defineProperty(window, "btDesktop", {value: {}});
    Object.defineProperty(navigator, "platform", {get: () => "Linux x86_64"});
}"""
# WebKitGTK has no key code for a Cyrillic letter.
FIRE = """([code, key, keyCode, init]) => {
    const event = new KeyboardEvent("keydown", {code, key, ctrlKey: true, bubbles: true, cancelable: true, ...init});
    for (const name of ["keyCode", "which"]) Object.defineProperty(event, name, {configurable: true, value: keyCode});
    const allowed = document.activeElement.dispatchEvent(event);
    return [event.keyCode, event.which, allowed];
}"""


class KeyLayout(Browser):
    def window(self, page, gtk=True):
        if gtk:
            page.add_init_script(f"({GTK})()")
            page.reload()
            page.wait_for_selector("#tree .row")
        open_module(page, COMMON)
        page.evaluate("""() => {
            editor.getModel().setValue("А = 1;");
            editor.setPosition({lineNumber: 1, column: 7});
            editor.focus();
        }""")

    def fire(self, page, code, key, key_code=0, **init):
        return page.evaluate(FIRE, [code, key, key_code, init])

    def text(self, page):
        return page.evaluate("editor.getValue()")

    @unittest.skipIf(sys.platform == "darwin", "Monaco takes Cmd instead of Ctrl there")
    def test_editor_in_the_russian_layout(self):
        with self.session() as page:
            self.window(page)
            # The first key after the start is a sign: no letter has shown the layout yet.
            self.assertEqual(self.fire(page, "Slash", ".", 190), [191, 191, False])
            self.assertEqual(self.text(page), "// А = 1;")
            self.assertEqual(self.fire(page, "KeyZ", "я")[0], 90)
            self.assertEqual(self.text(page), "А = 1;")
            self.fire(page, "KeyY", "н")
            self.assertEqual(self.text(page), "// А = 1;")
            self.fire(page, "KeyF", "а")
            expect(page.locator("#editor .find-widget.visible")).to_be_visible()

    def test_keys_that_need_no_help(self):
        with self.session() as page:
            self.window(page)
            for code, key, key_code, init in (
                ("KeyA", "q", 81, {}),  # AZERTY
                ("Digit2", "é", 50, {}),
                ("Slash", "-", 189, {}),  # German, after a Latin letter
                ("KeyZ", "я", 0, {"altKey": True}),
                ("KeyZ", "я", 229, {}),
                ("KeyZ", "я", 0, {"isComposing": True}),
            ):
                with self.subTest(code=code, key=key):
                    self.assertEqual(self.fire(page, code, key, key_code, **init)[0], key_code)
            self.assertEqual(self.text(page), "А = 1;")

    def test_other_engines_are_left_alone(self):
        with self.session() as page:
            self.window(page, gtk=False)
            self.assertEqual(self.fire(page, "KeyZ", "я")[0], 0)

    def test_search_fields_undo_typing(self):
        with self.session() as page:
            self.window(page)
            expect(page.locator("#filterProps")).to_be_visible()
            page.evaluate("""() => {
                window.commands = [];
                document.execCommand = command => { commands.push(command); return true; };
            }""")
            for selector in ("#filter", "#filterProps"):
                for code, key, key_code, init, command in (
                    ("KeyZ", "z", 90, {}, "undo"), ("KeyZ", "я", 0, {}, "undo"),
                    ("KeyW", "z", 90, {}, "undo"), ("KeyZ", "Я", 0, {"shiftKey": True}, "redo"),
                    ("KeyY", "н", 0, {}, "redo"),
                ):
                    with self.subTest(selector=selector, key=key, command=command):
                        page.evaluate("selector => { commands.length = 0; $(selector.slice(1)).focus(); }", selector)
                        self.assertFalse(self.fire(page, code, key, key_code, **init)[2])
                        self.assertEqual(page.evaluate("commands"), [command])

    def test_search_does_not_undo_the_document(self):
        with self.session() as page:
            page.evaluate("path => openReference(path)", f"Documents/{DOCUMENT}.xml")
            page.wait_for_function("active?.mode === 'object' && active.ready")
            for selector in ("#filter", "#filterProps"):
                with self.subTest(selector=selector):
                    taken = page.evaluate("""selector => {
                        const target = document.querySelector(selector);
                        let event;
                        target.addEventListener("keydown", e => { event = e; }, {once: true});
                        target.dispatchEvent(new KeyboardEvent("keydown", {code: "KeyZ", key: "z", ctrlKey: true}));
                        return !!visualShortcut(active, event);
                    }""", selector)
                    self.assertFalse(taken)


if __name__ == "__main__":
    unittest.main()
