"""Theme colors and font preferences in the BSL editor."""

import json
import subprocess
import sys
import unittest

from test_module_panel import Browser, COMMON, ROOT, expect, open_module, write

WINDOW = (ROOT / "ZCode/packages/desktop/src/main/oneC/windowSize.ts").as_uri()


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

    def test_fonts_that_the_system_does_not_have(self):
        missing = "Нет такого шрифта"
        with self.session() as page:
            open_module(page, COMMON)

            def settings():
                page.click("#ideSettings")
                page.click('[data-section="editor"]')

            settings()
            field, fonts, note = (page.locator(name) for name in ("#wsEditorFont", "#wsEditorFonts", "#editorFontNote"))
            expect(note).to_be_hidden()
            acting = field.get_attribute("placeholder")
            options = fonts.locator("option").evaluate_all("all => all.map(el => [el.value, el.textContent])")
            for name, text in options:
                self.assertEqual(text, name if page.evaluate("name => hasFont(name)", name) else name + " · нет в системе")
            if sys.platform == "win32":
                self.assertEqual((acting, options[0][1]), ("Consolas", "Consolas"))
            if sys.platform == "linux":
                system = subprocess.run(["fc-match", "-f", "%{family[0]}", "monospace"], check=True,
                                        capture_output=True, encoding="utf8").stdout
                self.assertEqual((acting, options[0][1]), (system, "Consolas · нет в системе"))
            fonts.select_option("Menlo")
            expect(field).to_have_value("Menlo")
            field.fill(missing)
            expect(note).to_contain_text(f'Шрифта "{missing}" в системе нет. Код выводится шрифтом ')
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            # Neither opening the section nor saving replaces the name.
            settings()
            expect(field).to_have_value(missing)
            expect(note).to_be_visible()
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            saved = page.request.get(page.url + "api/ide-settings").json()
            self.assertEqual(saved["editor"], {"fontFamily": missing})

    def test_colors_have_one_width_and_the_list_follows_the_theme(self):
        with self.session() as page:
            open_module(page, COMMON)
            for theme, background in (("light", "rgb(255, 255, 255)"), ("dark", "rgb(25, 28, 34)")):
                page.emulate_media(color_scheme=theme)
                page.wait_for_function("dark => document.body.classList.contains('dark') === dark", arg=theme == "dark")
                page.click("#ideSettings")
                page.click('[data-section="editor"]')
                widths = page.locator("[data-editor-color]").evaluate_all("all => all.map(el => el.offsetWidth)")
                self.assertEqual(widths, [34] * 10)
                self.assertEqual(page.locator("#wsEditorFonts").evaluate(
                    "el => [getComputedStyle(el).backgroundColor, getComputedStyle(el).colorScheme]"),
                    [background, "dark" if theme == "dark" else "normal"])
                page.click("#wsCancel")

    def test_smallest_window(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.set_viewport_size({"width": 850, "height": 520})
            # The problems share the bottom of the window with the list of bases.
            page.click("#applications")
            expect(page.locator("#wsBasesPanel")).to_be_visible()
            if page.locator("#problems").is_hidden():
                page.click("#toggleProblems")
            page.wait_for_function("() => { const { offsetWidth } = $('problems'); return offsetWidth > 0 && offsetWidth < 500; }")
            # As with a running analyzer, which the tests do not have.
            seen, whole = page.evaluate("""() => {
                const label = $("projectProgress");
                label.textContent = "Открытые модули";
                $("bslDetails").hidden = true;
                return [label.clientWidth, label.scrollWidth];
            }""")
            self.assertGreaterEqual(seen, whole)

    def test_window_fits_the_screen(self):
        def size(width, height):
            code = (f"import {{ windowSize }} from {json.dumps(WINDOW)};"
                    f"console.log(JSON.stringify(windowSize({{ width: {width}, height: {height} }})))")
            return json.loads(subprocess.run(["node", "--input-type=module", "-e", code], check=True,
                                             capture_output=True, encoding="utf8").stdout)

        self.assertEqual(size(1920, 1040), {"width": 1480, "height": 940, "minWidth": 850, "minHeight": 520})
        # 1440x900 at a scale of 200 %, with room for the title bar.
        self.assertEqual(size(720, 450), {"width": 680, "height": 410, "minWidth": 680, "minHeight": 410})


if __name__ == "__main__":
    unittest.main()
