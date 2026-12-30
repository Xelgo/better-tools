"""Клавиши в нелатинской раскладке: код клавиши для Monaco и отмена в полях ввода.

Окно на WebKitGTK берёт KeyboardEvent.keyCode из символа активной раскладки, поэтому
кириллица не находит Ctrl+Z, Ctrl+F и Ctrl+/. Chromium для нелатинского символа берёт
физическую клавишу. Модуль keyLayout.js повторяет поведение Chromium.
"""

import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, ROOT, expect, open_module

WEB = ROOT / "ide/packages/desktop/one-c/web"

# Коды кириллицы, которые присылает WebKitGTK: символ, а не клавиша.
CYRILLIC_Z, CYRILLIC_F, CYRILLIC_Y, CYRILLIC_A = ("я", 1103), ("а", 1072), ("н", 1085), ("ф", 1092)
FOCUSED = "active"

COLLECT = """() => {
  window.seen = [];
  if (window.collectKeys) return;
  window.collectKeys = true;
  addEventListener("keydown", e => seen.push([e.code, e.key, e.keyCode, e.which, e.defaultPrevented]), true);
}"""

# Синтетическое событие получает тот же код клавиши, который прислал бы движок.
FIRE = """([init, keyCode, selector]) => {
  const event = new KeyboardEvent("keydown", Object.assign({bubbles: true, cancelable: true}, init));
  for (const name of ["keyCode", "which"])
    Object.defineProperty(event, name, {configurable: true, value: keyCode});
  const target = selector === "active" ? document.activeElement : document.querySelector(selector || "body");
  const allowed = target.dispatchEvent(event);
  return {seen: seen.at(-1), allowed};
}"""


class Normalizer(Browser):
    """Исправление кода клавиши до того, как событие прочитает страница и Monaco."""

    def page(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content("<!doctype html><html lang=ru><body>"
                         "<input id=field><div class=monaco-editor><textarea id=monaco></textarea></div>"
                         "</body></html>")
        page.add_script_tag(path=WEB / "keyLayout.js")
        page.evaluate(COLLECT)
        return page

    def key(self, page, code, key, keyCode, selector=None, **init):
        return page.evaluate(FIRE, [{"ctrlKey": True, **init, "code": code, "key": key}, keyCode, selector])

    def test_a_non_latin_letter_gives_the_physical_key(self):
        page = self.page()
        self.assertEqual(self.key(page, "KeyZ", *CYRILLIC_Z)["seen"], ["KeyZ", "я", 90, 90, False])
        self.assertEqual(self.key(page, "KeyF", *CYRILLIC_F)["seen"], ["KeyF", "а", 70, 70, False])
        self.assertEqual(self.key(page, "KeyY", *CYRILLIC_Y)["seen"], ["KeyY", "н", 89, 89, False])

    def test_a_sign_of_a_non_latin_layout_takes_the_physical_key(self):
        # В русской раскладке на клавише "/" стоит ".", и GTK показывает на Ctrl+точку выбор эмодзи.
        page = self.page()
        self.key(page, "KeyA", *CYRILLIC_A)
        self.assertEqual(self.key(page, "Slash", ".", 190)["seen"], ["Slash", ".", 191, 191, False])
        # Без нелатинской буквы знаки латинских раскладок остаются своими.
        german = self.page()
        self.key(german, "KeyA", "a", 65)
        self.assertEqual(self.key(german, "Slash", "-", 189)["seen"], ["Slash", "-", 189, 189, False])

    def test_latin_layouts_are_not_touched(self):
        # AZERTY: физическая A несёт Q, страница и Chromium оставляют символ.
        page = self.page()
        self.assertEqual(self.key(page, "KeyA", "q", 81)["seen"], ["KeyA", "q", 81, 81, False])
        # После кириллицы знак, который клавиша сама даёт в своей раскладке, тоже остаётся.
        self.key(page, "KeyA", *CYRILLIC_A)
        self.assertEqual(self.key(page, "Digit1", "!", 49)["seen"], ["Digit1", "!", 49, 49, False])

    def test_events_that_need_no_help(self):
        page = self.page()
        self.key(page, "KeyA", *CYRILLIC_A)
        for name, init, keyCode in [
            ("F5", {"code": "F5", "key": "F5"}, 116),
            ("AltGr", {"code": "KeyZ", "key": "я", "altKey": True}, CYRILLIC_Z[1]),
            ("сочетание ввода", {"code": "KeyZ", "key": "я", "isComposing": True}, CYRILLIC_Z[1]),
            ("код метода ввода", {"code": "KeyZ", "key": "я"}, 229),
            ("мёртвая клавиша", {"code": "KeyZ", "key": "Dead"}, 0),
            ("стрелка", {"code": "ArrowLeft", "key": "ArrowLeft"}, 37),
        ]:
            with self.subTest(name):
                seen = self.key(page, init.pop("code"), init.pop("key"), keyCode, **init)["seen"]
                self.assertEqual(seen[2], keyCode)

    def test_a_field_runs_its_own_command(self):
        page = self.page()
        page.evaluate("""() => {
          window.commands = [];
          document.execCommand = (command, ui, text) => { commands.push([command, text ?? null]); return true; };
        }""")
        for name, init, command in [
            ("отмена", {"code": "KeyZ", "key": "я"}, "undo"),
            ("повтор", {"code": "KeyZ", "key": "Я", "shiftKey": True}, "redo"),
            ("повтор клавишей", {"code": "KeyY", "key": "н"}, "redo"),
            ("копирование", {"code": "KeyC", "key": "с"}, "copy"),
            ("вырезание", {"code": "KeyX", "key": "ч"}, "cut"),
        ]:
            with self.subTest(name):
                page.evaluate("() => { commands.length = 0; }")
                page.evaluate("() => document.getElementById('field').focus()")
                fired = self.key(page, init.pop("code"), init.pop("key"), 1103, "#field", **init)
                self.assertEqual(page.evaluate("commands"), [[command, None]])
                self.assertFalse(fired["allowed"])

    def test_a_key_taken_by_the_page_does_not_reach_the_field(self):
        page = self.page()
        page.evaluate("""() => {
          window.commands = [];
          document.execCommand = command => { commands.push(command); return true; };
          addEventListener("keydown", e => e.preventDefault());
          document.getElementById("field").focus();
        }""")
        self.key(page, "KeyZ", *CYRILLIC_Z, "#field")
        self.assertEqual(page.evaluate("commands"), [])

    def test_the_editor_and_latin_keys_keep_their_commands(self):
        page = self.page()
        page.evaluate("""() => {
          window.commands = [];
          document.execCommand = command => { commands.push(command); return true; };
          document.getElementById("monaco").focus();
        }""")
        # Monaco сам читает код клавиши и сам выполняет команду.
        self.key(page, "KeyZ", *CYRILLIC_Z, "#monaco")
        self.assertEqual(page.evaluate("commands"), [])
        # Латинская раскладка не требует повтора команд движка.
        page.evaluate("() => document.getElementById('field').focus()")
        fired = self.key(page, "KeyZ", "z", 90, "#field")
        self.assertEqual(page.evaluate("commands"), [])
        self.assertEqual(fired["seen"][4], False)

    def test_the_event_is_not_sent_twice(self):
        page = self.page()
        self.key(page, "KeyZ", *CYRILLIC_Z)
        self.assertEqual(page.evaluate("seen.length"), 1)


class Window(Browser):
    """Настоящая страница: Monaco находит клавиши, а поля ввода держат свою отмену."""

    def fire(self, page, code, key, keyCode, selector=FOCUSED, **init):
        page.evaluate(COLLECT)
        return page.evaluate(FIRE, [{"ctrlKey": True, **init, "code": code, "key": key}, keyCode, selector])

    def text(self, page):
        return page.evaluate("editor.getModel().getValue()")

    def draft(self, page, text):
        page.evaluate("""text => {
          editor.getModel().setValue(text);
          editor.setPosition({lineNumber: 1, column: text.length + 1});
          editor.focus();
        }""", text)

    def test_monaco_undoes_and_redoes_once(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.draft(page, "А = 1;")
            page.keyboard.type("Б")
            self.assertEqual(self.text(page), "А = 1;Б")
            undone = self.fire(page, "KeyZ", *CYRILLIC_Z)
            self.assertEqual(self.text(page), "А = 1;")
            # Страница увидела одно событие: повторной отправки нет.
            self.assertEqual(page.evaluate("seen.length"), 1)
            self.assertEqual(undone["seen"][2], 90)
            self.fire(page, "KeyY", *CYRILLIC_Y)
            self.assertEqual(self.text(page), "А = 1;Б")

    def test_monaco_finds_in_a_non_latin_layout(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("editor.focus()")
            self.fire(page, "KeyF", *CYRILLIC_F)
            expect(page.locator("#editor .find-widget.visible")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#editor .find-widget.visible")).to_be_hidden()

    def test_the_slash_key_comments_in_the_russian_layout(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.draft(page, "А = 1;")
            # Раскладка запоминается по букве: у неё на клавише "/" стоит ".".
            self.fire(page, "KeyA", *CYRILLIC_A)
            fired = self.fire(page, "Slash", ".", 190)
            self.assertEqual(self.text(page), "// А = 1;")
            # preventDefault доходит до самого события: выбор эмодзи GTK не откроется.
            self.assertEqual(fired["allowed"], False)

    def test_latin_layouts_keep_their_keys(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.draft(page, "А = 1;")
            page.keyboard.type("Б")
            fired = self.fire(page, "KeyA", "q", 81)
            self.assertEqual(fired["seen"][2], 81)
            self.assertEqual(self.text(page), "А = 1;Б")

    def test_a_field_keeps_its_undo(self):
        with self.session() as page:
            open_module(page, COMMON)
            # Поиск по структуре модуля.
            expect(page.locator("#filterProps")).to_be_visible()
            page.click("#filterProps")
            page.keyboard.type("svo")
            expect(page.locator("#filterProps")).to_have_value("svo")
            page.keyboard.press("Control+z")
            expect(page.locator("#filterProps")).to_have_value("")
            # В русской раскладке команду движка выполняет страница.
            page.keyboard.type("svo")
            self.fire(page, "KeyZ", *CYRILLIC_Z, "#filterProps")
            expect(page.locator("#filterProps")).to_have_value("")
            # Навигатор с открытым объектом: история документа не забирает отмену у поля.
            page.evaluate("path => window.openReference(path)", f"Documents/{DOCUMENT}.xml")
            page.wait_for_function("active?.mode === 'object' && active.ready")
            page.click("#filter")
            page.keyboard.type("Справочник")
            expect(page.locator("#filter")).to_have_value("Справочник")
            page.keyboard.press("Control+z")
            expect(page.locator("#filter")).to_have_value("")
            self.assertEqual(page.evaluate("Object.keys(active.changes || {}).length"), 0)


if __name__ == "__main__":
    unittest.main()
