"""Theme colors and font preferences in the BSL editor."""

import unittest

from test_module_panel import Browser, COMMON, expect, open_module, write

class EditorAppearance(Browser):
    def test_colors_and_font_apply_on_save(self):
        write(self.root, COMMON, 'Процедура Проба()\n    Значение = "Строка";\nКонецПроцедуры\n')
        with self.session() as page:
            open_module(page, COMMON)
            page.wait_for_function("""() => [...document.querySelectorAll('#editor .view-lines span span')]
                .some(el => el.textContent === '"Строка"' && getComputedStyle(el).color === 'rgb(139, 72, 0)')""")

            def settings():
                page.click("#ideSettings")
                page.click('[data-section="editor"]')

            def size(pixels):
                page.wait_for_function("n => editor.getOption(monaco.editor.EditorOption.fontSize) === n", arg=pixels)

            settings()
            page.fill("#wsEditorFontSize", "20")
            size(15)
            page.click("#wsCancel")
            settings()
            expect(page.locator("#wsEditorFontSize")).to_have_value("")
            page.fill("#wsEditorFont", "DejaVu Sans Mono")
            page.fill("#wsEditorFontSize", "20")
            page.locator('[data-editor-color="strings"]').fill("#704018")
            page.select_option("#wsEditorPalette", "dark")
            expect(page.locator('[data-editor-color="strings"]')).to_have_value("#f3c478")
            page.locator('[data-editor-color="strings"]').fill("#f9db88")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            size(20)
            self.assertIn("DejaVu Sans Mono", page.evaluate("editor.getOption(monaco.editor.EditorOption.fontFamily)"))
            page.wait_for_function("""() => [...document.querySelectorAll('#editor .view-lines span span')]
                .some(el => el.textContent === '"Строка"' && getComputedStyle(el).color === 'rgb(112, 64, 24)')""")
            page.emulate_media(color_scheme="dark")
            page.wait_for_function("""() => [...document.querySelectorAll('#editor .view-lines span span')]
                .some(el => el.textContent === '"Строка"' && getComputedStyle(el).color === 'rgb(249, 219, 136)')""")

        with self.session() as page:
            size(20)
            page.click("#ideSettings")
            page.click('[data-section="editor"]')
            page.click("#resetEditorSettings")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            size(15)
            settings = page.request.get(page.url + "api/ide-settings").json()
            self.assertNotIn("editor", settings)


if __name__ == "__main__":
    unittest.main()
