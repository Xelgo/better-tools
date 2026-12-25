"""The theme of the IDE follows the system until the user chooses another mode with the button."""

import json
import subprocess
import unittest

from test_module_panel import Browser, COMMON, ROOT, expect, open_module

# The page, the native controls and the editor, whose background comes from the theme of Monaco.
LOOK = """() => [document.body, document.querySelector("#editor .monaco-editor-background")]
    .map(el => getComputedStyle(el).backgroundColor).concat(getComputedStyle(document.body).colorScheme).join(" ")"""
LIGHT = "rgb(255, 255, 255) rgb(255, 255, 255) normal"
DARK = "rgb(25, 28, 34) rgb(25, 28, 34) dark"
DESKTOP = (ROOT / "ZCode/packages/desktop/src/main/oneC/theme.ts").as_uri()


class Theme(Browser):
    def look(self, page, expected):
        page.wait_for_function(f"expected => ({LOOK})() === expected", arg=expected)

    def mode(self, page, name):
        """The button names the mode and has its own icon for each of them."""
        button = page.get_by_role("button", name="Тема: " + name, exact=True)
        expect(button).to_have_attribute("title", "Тема: " + name)
        icon = button.locator({"Авто": "svg circle + path", "Светлая": 'use[href$="#sun"]', "Тёмная": 'use[href$="#moon"]'}[name])
        expect(icon).to_have_count(1)
        self.assertEqual(button.locator("svg").evaluate("""svg => {
            const {width, height} = svg.getBoundingClientRect();
            return [width, height, svg.getAttribute("viewBox"), getComputedStyle(svg).strokeWidth];
        }"""), [16, 16, "0 0 24 24", "1.7px"])

    def click(self, page, name):
        with page.expect_response("**/api/ide-settings") as saved:
            page.click("#theme")
        self.assertEqual(saved.value.status, 200)
        self.mode(page, name)

    def settings(self, page, **data):
        url = page.url.rstrip("/") + "/api/ide-settings"
        if not data:
            return page.request.get(url).json()
        return page.request.post(url, data={"settings": data}, headers={
            "Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})

    def desktop(self):
        """The theme that the main process of Electron reads before it opens the window."""
        code = f"import {{ savedTheme }} from {json.dumps(DESKTOP)}; console.log(savedTheme(process.argv[1]))"
        return subprocess.run(["node", "--input-type=module", "-e", code, str(self.root)], check=True,
                              capture_output=True, encoding="utf8").stdout.strip()

    def test_system_theme_is_followed_live(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.mode(page, "Авто")
            self.look(page, LIGHT)
            page.emulate_media(color_scheme="dark")
            self.look(page, DARK)
            page.reload()
            open_module(page, COMMON)
            self.look(page, DARK)
            page.emulate_media(color_scheme="light")
            self.look(page, LIGHT)
            self.mode(page, "Авто")
            self.assertNotIn("theme", self.settings(page))

    def test_first_click_always_changes_the_look(self):
        with self.session() as page:
            open_module(page, COMMON)
            for system, cycle in (("light", (("Тёмная", DARK), ("Светлая", LIGHT), ("Авто", LIGHT))),
                                  ("dark", (("Светлая", LIGHT), ("Тёмная", DARK), ("Авто", DARK)))):
                page.emulate_media(color_scheme=system)
                self.look(page, cycle[-1][1])
                for name, look in cycle:
                    with self.subTest(system=system, mode=name):
                        self.click(page, name)
                        self.look(page, look)
                        self.assertEqual(self.settings(page).get("theme"), {"Тёмная": "dark", "Светлая": "light"}.get(name))

    def test_choice_keeps_the_text_and_is_remembered(self):
        self.assertEqual(self.desktop(), "system")
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("() => { window.sent = []; window.oneCTheme = theme => sent.push(theme); }")
            page.locator("#editor .view-lines").click()
            page.keyboard.type("// черновик")
            expect(page.locator("#tabs .tab.active.dirty")).to_have_count(1)
            state = """() => JSON.stringify([editor.getValue(), editor.getPosition(), active.path, active.dirty,
                document.querySelectorAll("#tabs .tab").length])"""
            before = page.evaluate(state)
            self.click(page, "Тёмная")
            self.look(page, DARK)
            self.click(page, "Светлая")
            # A chosen theme does not follow the system.
            page.emulate_media(color_scheme="dark")
            page.wait_for_function("matchMedia('(prefers-color-scheme: dark)').matches")
            page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            self.look(page, LIGHT)
            self.click(page, "Тёмная")
            # The settings window keeps the theme.
            page.click("#ideSettings")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.mode(page, "Тёмная")
            self.assertEqual(self.settings(page)["theme"], "dark")
            self.assertEqual(page.evaluate("sent"), ["dark", "light", "dark", "dark"])
            self.assertEqual(page.evaluate(state), before)
        self.assertEqual(self.desktop(), "dark")
        with self.session() as page:
            open_module(page, COMMON)
            self.look(page, DARK)
            # The first paint does not wait for the settings.
            page.route("**/api/ide-settings*", lambda route: None)
            page.reload(wait_until="domcontentloaded")
            self.assertTrue(page.evaluate("document.body.classList.contains('dark')"))
            self.mode(page, "Тёмная")

    def test_wrong_value_is_refused(self):
        with self.session() as page:
            page.emulate_media(color_scheme="dark")
            good = self.settings(page)
            for theme in ("blue", "", None, True, ["dark"], '"><script>'):
                answer = self.settings(page, **good, theme=theme)
                self.assertEqual((answer.status, answer.json()["error"]), (400, "Проверьте тему IDE"), theme)
            self.assertEqual(self.settings(page), good)
            url = page.url.rstrip("/")
            answer = page.request.post(url + "/api/ide-settings", data={"theme": "blue"},
                                       headers={"Origin": url, "X-1C-Editor": "1"})
            self.assertEqual(answer.status, 400)
            # A file damaged by hand does not stop the page.
            self.assertEqual(self.settings(page, **good, theme="light").status, 200)
            file, = (self.root / ".BetterTools").glob("*/ide-settings.json")
            file.write_text(json.dumps(dict(good, theme="blue")), "utf8")
            self.assertEqual(self.desktop(), "system")
            page.reload()
            expect(page.locator("#status")).to_contain_text("Не удалось прочитать настройки IDE")
            expect(page.locator("body.dark")).to_have_count(1)
            # Neither does the button replace this file.
            page.click("#theme")
            self.mode(page, "Светлая")
            expect(page.locator("#status")).to_contain_text("Не удалось сохранить тему")
            self.assertIn("blue", file.read_text("utf8"))


if __name__ == "__main__":
    unittest.main()
