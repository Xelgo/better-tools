"""The keys of the native windows: WebKitGTK reports a key by the character of the active layout,
and neither WebKitGTK nor the WKWebView of the Rust window undoes the typing of a text field.

Chromium does both itself, so the tests send events with the key codes that WebKitGTK gives and
put the page into the Linux or the Mac window as the shell does.
"""

import sys
import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, expect, open_module

GTK = """() => {
    Object.defineProperty(window, "btDesktop", {value: {}});
    Object.defineProperty(navigator, "platform", {get: () => "Linux x86_64"});
}"""
MAC = """() => {
    Object.defineProperty(window, "btDesktop", {value: {}});
    Object.defineProperty(navigator, "platform", {get: () => "MacIntel"});
}"""
# WebKitGTK has no key code for a Cyrillic letter.
FIRE = """([code, key, keyCode, init]) => {
    const event = new KeyboardEvent("keydown", {code, key, ctrlKey: true, bubbles: true, cancelable: true, ...init});
    for (const name of ["keyCode", "which"]) Object.defineProperty(event, name, {configurable: true, value: keyCode});
    const allowed = document.activeElement.dispatchEvent(event);
    return [event.keyCode, event.which, allowed];
}"""
# The shortcut of a Mac is Cmd, not Ctrl.
META = """([code, key, init]) => {
    const event = new KeyboardEvent("keydown", {code, key, metaKey: true, bubbles: true, cancelable: true, ...init});
    return document.activeElement.dispatchEvent(event);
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

    @unittest.skipIf(sys.platform == "darwin", "Monaco takes Cmd instead of Ctrl there")
    def test_first_sign_with_the_english_interface(self):
        with self.session() as page:
            self.window(page)
            page.evaluate("document.documentElement.lang = 'en'")
            # Other signs say nothing about the layout before the first letter.
            self.assertEqual(self.fire(page, "Minus", "/", 191)[0], 191)
            page.evaluate("editor.getModel().setValue('А = 1;')")
            self.assertEqual(self.fire(page, "Slash", ".", 190), [191, 191, False])
            self.assertEqual(self.text(page), "// А = 1;")
            # A Latin letter has shown the layout: there the sign stays as it is.
            self.fire(page, "KeyQ", "q", 81)
            self.assertEqual(self.fire(page, "Slash", ".", 190)[0], 190)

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
                    ("KeyZ", "Я", 0, {"shiftKey": True}, "redo"),
                    ("KeyY", "н", 0, {}, "redo"),
                ):
                    with self.subTest(selector=selector, key=key, command=command):
                        page.evaluate("selector => { commands.length = 0; $(selector.slice(1)).focus(); }", selector)
                        self.assertFalse(self.fire(page, code, key, key_code, **init)[2])
                        self.assertEqual(page.evaluate("commands"), [command])

    def mac(self, page):
        page.add_init_script(f"({MAC})()")
        page.reload()
        page.wait_for_selector("#tree .row")
        open_module(page, COMMON)

    def meta(self, page, code, key, **init):
        return page.evaluate(META, [code, key, init])

    def test_mac_fields_undo_typing(self):
        with self.session() as page:
            self.mac(page)
            expect(page.locator("#filterProps")).to_be_visible()
            page.evaluate("""() => {
                window.commands = [];
                document.execCommand = command => { commands.push(command); return true; };
            }""")
            # Cmd+Z and Shift+Cmd+Z undo and repeat the typing of a field. There is no Cmd+Y.
            for selector in ("#filter", "#filterProps"):
                for code, key, init, command in (
                    ("KeyZ", "z", {}, "undo"), ("KeyZ", "я", {}, "undo"),
                    ("KeyZ", "Z", {"shiftKey": True}, "redo"),
                ):
                    with self.subTest(selector=selector, key=key, command=command):
                        page.evaluate("selector => { commands.length = 0; $(selector.slice(1)).focus(); }", selector)
                        self.assertFalse(self.meta(page, code, key, **init))
                        self.assertEqual(page.evaluate("commands"), [command])
            # Ctrl is not the shortcut of a Mac, and Cmd+Y is not a repeat: the field is left alone.
            page.evaluate("() => { commands.length = 0; $('filter').focus(); }")
            for code, key, init in (("KeyY", "y", {}), ("KeyZ", "z", {"metaKey": False, "ctrlKey": True})):
                with self.subTest(key=key, init=init):
                    self.assertTrue(self.meta(page, code, key, **init))
                    self.assertEqual(page.evaluate("commands"), [])
            # Monaco keeps its own stack: the page does not undo the editor.
            page.evaluate("() => { commands.length = 0; editor.focus(); }")
            self.meta(page, "KeyZ", "z")
            self.assertEqual(page.evaluate("commands"), [])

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
