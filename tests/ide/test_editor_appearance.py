"""Theme colors and font preferences in the BSL editor."""

import json
import subprocess
import sys
import unittest

from test_module_panel import Browser, COMMON, ROOT, expect, open_module, write

WINDOW = (ROOT / "ide/packages/desktop/src/main/oneC/windowSize.ts").as_uri()


class EditorAppearance(Browser):
    def test_interrupted_editor_assets(self):
        for asset in ("1c-query.tmLanguage.json", "1c.tmLanguage.json", "vscode-oniguruma/release/onig.wasm"):
            with self.subTest(asset=asset):
                requests = []

                def interrupt_first(route):
                    requests.append(route.request.method)
                    if len(requests) > 1:
                        return route.continue_()
                    if asset == "1c.tmLanguage.json":
                        data = (ROOT / "ide/packages/desktop/one-c/web/vendor" / asset).read_bytes()
                        return route.fulfill(content_type="application/json", body=data[:3820])
                    route.abort()

                with self.session(route=("**/vendor/" + asset, interrupt_first)) as page:
                    page.evaluate("() => editorReady.then(() => true)")
                    open_module(page, COMMON)
                    self.assertEqual(page.evaluate("editor.getModel().getLanguageId()"), "bsl")
                    self.assertEqual(requests, ["GET", "GET"])

    def test_editor_asset_reports_persistent_failure(self):
        with self.session() as page:
            page.evaluate("() => editorReady.then(() => true)")
            for status, count in ((200, 2), (404, 1)):
                requests = []

                def broken(route):
                    requests.append(route.request.method)
                    route.fulfill(status=status, content_type="application/json", body="{")

                path = f"broken-{status}.json"
                page.route("**/vendor/" + path, broken)
                message = page.evaluate("""path => editorAsset(path, r => r.json()).then(
                    () => "unexpected success", error => error.toString())""", path)
                self.assertIn("SyntaxError" if status == 200 else "HTTP 404", message)
                self.assertEqual(requests, ["GET"] * count)

    def test_debug_line_color_and_pause(self):
        write(self.root, COMMON, "Процедура Проба()\n    А = 1;\n    Б = 2;\n    В = 3;\nКонецПроцедуры")
        reply = dict(session="s1", address="", application="Проба", error="", recording=False, canTerminate=False, version=0,
                     targets=[dict(id="t", kind="Server", user="", number="1", connected=True)],
                     stops={"t": dict(id="r", error="", frames=[dict(name="Проба", line=3, path=COMMON)])})
        settings = dict(types=["Server"], users=[], errors=False, filters=[], points=[])

        def debug(route):
            if route.request.post_data_json["op"] == "evaluate":
                return route.fulfill(status=400, json={"error": "Нет значений"})
            route.fulfill(json=dict(reply, settings=settings))

        with self.session() as page:
            open_module(page, COMMON)
            page.route("**/api/debug", debug)
            page.evaluate("debugTools.started(debugTools.quickOptions(null).debugSettings)")
            page.wait_for_function("editor.getPosition().lineNumber === 3")

            line = page.locator("#editor .dbgCurrent")
            expect(line).to_be_visible()
            expect(page.locator("#editor .dbgArrow")).to_be_visible()
            initial = "rgb(203, 225, 177)"
            expect(line).to_have_css("background-color", initial)
            page.evaluate("jumpLine(5)")
            marked = """() => editor.getModel().getAllDecorations()
                .filter(d => d.options.className === 'dbgCurrent').map(d => d.range.startLineNumber)"""
            self.assertEqual(page.evaluate(marked), [3])
            expect(line).to_have_css("background-color", initial)

            def palette():
                page.click("#ideSettings")
                page.click('[data-section="editor"]')
                return page.locator('[data-editor-color="debugLine"]')

            field = palette()
            field.fill("#acf6af")
            expect(page.locator("#editorColorPreview .debugLinePreview")).to_have_css("background-color", "rgb(172, 246, 175)")
            page.click("#wsCancel")
            expect(line).to_have_css("background-color", initial)
            field = palette()
            field.fill("#acf6af")
            page.select_option("#wsEditorPalette", "dark")
            field.fill("#344f33")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            expect(line).to_have_css("background-color", "rgb(172, 246, 175)")
            file, = (self.root / ".BetterTools").glob("*/ide-settings.json")
            self.assertNotIn("debugLine", file.read_text("utf8"))
            page.emulate_media(color_scheme="dark")
            expect(line).to_have_css("background-color", "rgb(52, 79, 51)")

            reply["stops"]["t"] = dict(id="next", error="", frames=[dict(name="Проба", line=4, path=COMMON)])
            page.wait_for_function("editor.getPosition().lineNumber === 4")
            self.assertEqual(page.evaluate(marked), [4])
            reply["stops"] = {}
            expect(line).to_have_count(0)
            expect(page.locator("#editor .dbgArrow")).to_have_count(0)

        with self.session() as page:
            field = palette()
            expect(field).to_have_value("#acf6af")
            page.select_option("#wsEditorPalette", "dark")
            expect(field).to_have_value("#344f33")
            page.click("#resetEditorSettings")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertNotIn("editor", page.request.get(page.url + "api/ide-settings").json())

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
                self.assertEqual(widths, [34] * 11)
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
