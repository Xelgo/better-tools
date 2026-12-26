"""Translations, initial response and reload of the workspace and native starter."""

import ast
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import test_module_panel as browser
import test_starter_analyzer as starter
import test_starter_look as look
from playwright.sync_api import expect

ROOT = browser.ROOT
READER = ROOT / "ZCode/packages/desktop/one-c"
WEB = READER / "web"
DESKTOP = READER.parent / "src/main/oneC"
STARTER = ROOT / "starter"
BASELINE = Path(__file__).with_name("language-baseline.json")
sys.path.insert(0, str(READER))
import language

CYRILLIC = re.compile("[а-яА-ЯёЁ]")
CALL = re.compile(r"""(?<!\w)(?:(?:t!?|_)\(|t\.n\([^,\n]+,)\s*("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')""")
LITERAL = re.compile(r"""(["'\x60])(?:\\.|(?!\1)[^\\\n])*\1""")
FIELD = re.compile(r"\{\w+\}")


def sources():
    yield WEB, list(WEB.glob("*.js"))
    yield READER, [*READER.glob("*.py"), *READER.glob("*.mjs"), *DESKTOP.glob("*.ts"), ROOT / "packaging/ide.mjs"]
    yield STARTER, [STARTER / "window.js", STARTER / "workspace.py", *(STARTER / "native/src").glob("*.rs")]


def source(path):
    text = path.read_text("utf8")
    if path.suffix == ".rs":
        text = text.split("#[cfg(test)]")[0]
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("//", "# ", "/*", "* ")))


def counts():
    result = {}
    for _, files in sources():
        for path in files:
            value = CALL.sub("", source(path))
            count = sum(bool(CYRILLIC.search(m[0])) for m in LITERAL.finditer(value))
            if count:
                result[path.relative_to(ROOT).as_posix()] = count
    return dict(sorted(result.items()))


class Dictionaries(unittest.TestCase):
    def test_complete(self):
        for folder, files in sources():
            with self.subTest(folder=folder.name):
                used = {ast.literal_eval(m[1]) for path in files for m in CALL.finditer(source(path))
                        if CYRILLIC.search(m[1])}
                if folder in (WEB, STARTER):
                    def collect(key):
                        if key != "Русский" and CYRILLIC.search(key):
                            used.add(key)
                    language.translate((folder / "index.html").read_text("utf8"), collect)
                else:
                    # The native menu receives titles and tooltips of quick panels from this static list.
                    panels = source(WEB / "showPanel.js").split("];")[0].split("},")
                    for item in panels:
                        if "quick: true" in item:
                            used.update(re.findall(r'(?:title|reason): "([^"]+)"', item))
                raw = (folder / "locale/en.json").read_text("utf8")
                words = json.loads(raw)
                self.assertEqual(used, set(words))
                self.assertEqual(raw, json.dumps(words, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
                for key, value in words.items():
                    self.assertTrue(value.strip(), key)
                    self.assertEqual(sorted(FIELD.findall(key)), sorted(FIELD.findall(value)), key)
                    if key.count("|") == 2:
                        self.assertEqual(value.count("|"), 1, key)

    def test_untranslated_literals_cannot_grow(self):
        limits = json.loads(BASELINE.read_text("utf8"))["limits"]
        self.assertEqual({path: n for path, n in counts().items() if n > limits.get(path, 0)}, {})

    def test_system(self):
        for code, expected in (("ru-RU", "ru"), ("ru-KZ", "ru"), ("en-US", "en"), ("de-DE", "en"),
                               ("ru;q=0.1,en;q=0.8", "en"), ("RU, en;q=0.3", "ru"), ("", "en")):
            self.assertEqual(language.resolve("system", code), expected)
        self.assertEqual(language.resolve("ru", "de-DE"), "ru")
        self.assertEqual(language.resolve("en", "ru-RU"), "en")
        token = language.current.set("en")
        try:
            self.assertEqual(language._("Выберите язык интерфейса"), "Select the interface language")
            self.assertEqual(language._("Файл {name}", name="{name}"), "Файл {name}")
        finally:
            language.current.reset(token)


def shot(page, name):
    if folder := os.environ.get("LANGUAGE_SHOTS"):
        page.screenshot(path=Path(folder) / (name + ".png"))


class Workspace(browser.Browser):
    @contextmanager
    def window(self, locale="en-US", **extra):
        env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1",
                   BETTER_TOOLS_LANGUAGE="1", ONEC_SYSTEM_LANGUAGE="")
        reader = subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(READER / "app.py"), str(self.root),
                                   "--port", "0"], stdout=subprocess.PIPE, text=True, cwd=ROOT, env={**env, **extra})
        page = self.browser.new_page(locale=locale, viewport={"width": 1280, "height": 850})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            url = reader.stdout.readline().strip()
            self.assertTrue(url)
            page.goto(url)
            self.ready(page)
            yield page
            self.assertEqual(errors, [])
        finally:
            page.close()
            reader.terminate()
            reader.wait()
            reader.stdout.close()

    def ready(self, page):
        page.wait_for_function("""() => window.openReference && (active?.ready || !document.getElementById('notice').textContent ||
            ['Выберите объект в навигаторе', 'Select an object in the navigator'].includes(
                document.getElementById('notice').textContent))""")
        page.evaluate("() => editorReady.then(() => true)")

    def settings(self, page):
        page.click("#ideSettings")
        page.click('[data-section="interface"]')

    def test_first_response(self):
        with self.window() as page:
            for code, lang in (("ru-RU", "ru"), ("ru-KZ", "ru"), ("en-US", "en"), ("de-DE", "en")):
                text = page.request.get(page.url, headers={"Accept-Language": code}).text()
                self.assertIn(f'lang="{lang}"', text)
                self.assertIn('data-language="system"', text)
                opening = "Opening workspace…" if lang == "en" else "Открытие рабочей области…"
                self.assertIn(f'<div id="notice">{opening}</div>', text)
                self.assertEqual('id="translations"' in text, lang == "en")
                if lang == "en":
                    self.assertLess(text.index('id="notice"'), text.index('id="translations"'))
                    self.assertLess(text.index('id="translations"'), text.index('src="ideSettings.js"'))
                self.assertNotIn("locale/en.json", text)
            for value in (None, [], {}, "fr", 1, '"><script>'):
                result = page.request.post(page.url + "api/language", data={"language": value},
                                           headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})
                self.assertEqual(result.status, 400)
            self.assertFalse(list(self.root.rglob("language.json")))
            expect(page.locator("#queryCompare option").last).to_have_text("ЕСТЬ НЕ NULL")
            self.assertEqual(page.evaluate("""() => t('Стр {line}   Стлб {column}', {line: '{column}', column: 'Имя'})"""),
                             "Ln {column}   Col Имя")
            self.assertEqual(page.evaluate("() => [0,1,2].map(n => t.n(n, 'file|files'))"), ["files", "file", "files"])
        with self.window("de-DE", ONEC_SYSTEM_LANGUAGE="ru-KZ") as page:
            expect(page.locator("html")).to_have_attribute("lang", "ru")
            self.assertEqual(page.evaluate("() => [1,2,5,11,21].map(n => t.n(n, 'модуль|модуля|модулей'))"),
                             ["модуль", "модуля", "модулей", "модулей", "модуль"])

    def test_language_before_paint(self):
        with self.window("en-US") as page:
            page.emulate_media(color_scheme="dark")
            page.add_init_script("""window.framesSeen = [];
                requestAnimationFrame(function sample() {
                    const node = document.getElementById("notice");
                    if (node?.textContent) framesSeen.push([document.documentElement.lang, node.textContent,
                        document.body.classList.contains("dark")]);
                    if (framesSeen.length < 20) requestAnimationFrame(sample);
                })""")
            held = []
            page.route("**/api/workspace?*", lambda route: held.append(route))
            page.reload(wait_until="domcontentloaded")
            page.wait_for_function("framesSeen.length >= 3")
            self.assertEqual({tuple(frame) for frame in page.evaluate("framesSeen")}, {("en", "Opening workspace…", True)})
            held[0].continue_()
            self.ready(page)

    def test_reload_and_profile(self):
        path = self.root / browser.COMMON
        before = path.read_bytes()
        with self.window("ru-KZ") as page:
            profile = dict(name="Настройки IDE", client="thin", auth="application", user="", parameter="", url="", alias="")
            page.evaluate("""profile => projects.post({settings:{bindings:{}, profiles:[profile], selected:0}}, 'ide-settings')""",
                          profile)
            page.reload()
            browser.open_module(page, browser.COMMON)
            page.locator("#editor .view-lines").click()
            page.keyboard.type("// local changes")
            text = page.evaluate("active.model.getValue()")
            expect(page.locator("#tabs .tab.active.dirty")).to_have_count(1)
            page.evaluate("window.oneCLanguage = lang => window.menuLang = lang")
            self.settings(page)
            page.select_option("#wsLanguage", "en")
            page.click("#wsApply")
            expect(page.locator(".question")).to_be_visible()
            self.assertEqual(page.evaluate("menuLang"), "en")
            with page.expect_navigation():
                page.click(".question .yes")
            page.wait_for_function("active?.dirty && editor.getModel() === active.model")
            expect(page.locator("html")).to_have_attribute("lang", "en")
            self.assertEqual(page.evaluate("active.model.getValue()"), text)
            self.assertEqual(path.read_bytes(), before)
            self.settings(page)
            expect(page.locator("#wsLanguage")).to_have_value("en")
            page.click('[data-section="debug"]')
            expect(page.locator("#wsProfileName")).to_have_value(profile["name"])
            page.click('[data-section="interface"]')
            page.select_option("#wsLanguage", "system")
            page.click("#wsApply")
            page.get_by_role("button", name="Later", exact=True).click()
            expect(page.locator("html")).to_have_attribute("lang", "en")
            self.assertEqual(page.evaluate("active.model.getValue()"), text)
        file, = (self.root / ".BetterTools").glob("*/language.json")
        self.assertEqual(json.loads(file.read_text("utf8")), {"language": "system"})
        self.assertNotIn("language", json.loads(file.with_name("ide-settings.json").read_text("utf8")))
        file.write_text('{"language":[]}', "utf8")
        with self.window("ru-RU") as page:
            expect(page.locator("html")).to_have_attribute("lang", "ru")

    def test_settings_and_menu(self):
        for code, lang, title, debug in (("ru-RU", "ru", "Настройки IDE", "Запустить отладку"),
                                         ("de-DE", "en", "IDE settings", "Start debugging")):
            with self.window(code) as page:
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    self.settings(page)
                    expect(page.locator("#wsTitle")).to_have_text(title)
                    expect(page.locator("#wsLanguage")).to_have_value("system")
                    self.assertTrue(page.eval_on_selector("#ideSection", "s => s.scrollWidth <= s.clientWidth"))
                    shot(page, f"settings-{lang}-{theme}")
                    page.click("#wsCancel")
                    page.click("#dbgMenuButton")
                    expect(page.locator("#dbgStart")).to_contain_text(debug)
                    measure = "Начать замер" if lang == "ru" else "Start measurement"
                    expect(page.locator("#dbgMeasure")).to_contain_text(measure)
                    shot(page, f"menu-{lang}-{theme}")
                    page.keyboard.press("Escape")

    def test_external_project(self):
        workspace = self.folder / "workspace"
        workspace.mkdir()
        external, self.root = self.root, workspace
        with self.window() as page:
            page.evaluate("path => projects.post({op:'project',path,kind:'configuration'})", str(external))
            page.evaluate("() => projects.post({language:'ru'}, 'language')")
            page.reload()
            expect(page.locator("html")).to_have_attribute("lang", "ru")
            self.assertTrue(list(workspace.glob(".BetterTools/*/language.json")))
            self.assertFalse(list(external.rglob("language.json")))
            self.assertFalse((external / ".metadata").exists())

    def test_preview_off(self):
        with self.session() as page:
            self.settings(page)
            expect(page.locator("#wsLanguage")).to_have_count(0)


@unittest.skipUnless(os.environ.get("BT_STARTER"), "native starter not built")
class Starter(starter.Window):
    def confirm_language(self):
        # The close handler sends the request on the next frame. The starter blocks eval in polling loops.
        page = self.page
        page.evaluate("""() => {
            window.confirmed = new Promise(resolve => document.getElementById('reloadLanguage')
                .addEventListener('close', () => resolve(sent.splice(0)), {once: true}));
        }""")
        page.click('#reloadLanguage [value="reload"]')
        expect(page.locator("#reloadLanguage")).not_to_be_visible()
        request, = page.evaluate("window.confirmed")
        self.assertEqual(request["action"], "language")
        self.assertEqual(request["data"], {"language": "system"})
        return request["id"]

    def test_languages(self):
        with TemporaryDirectory() as folder:
            home = Path(folder) / "one-c"
            home.mkdir()
            for lang, name in (("ru", "Настройки стартера"), ("en", "Starter settings")):
                (home / "starter-language.json").write_text(json.dumps({"language": lang}), "utf8")
                env = dict(os.environ, ZCODE_DATA_BASE_DIR=folder, BETTER_TOOLS_LANGUAGE="1")
                page = self.page
                html = json.loads(subprocess.check_output([env["BT_STARTER"], "--cli", "page"], env=env, encoding="utf8"))
                self.assertIn(f'lang="{lang}"', html)
                page.route("**/starter/index.html", lambda route: route.fulfill(content_type="text/html", body=html))
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    page.reload()
                    self.reply(self.request("list"), entries=look.AREAS, info=look.INFO, theme=theme, separator="/")
                    expect(page.locator("#list")).to_contain_text(look.AREAS[0]["name"])
                    shot(page, f"starter-{lang}-{theme}")
                    page.click("#manager")
                    self.reply(self.request("manager"), info=look.INFO, manage=True)
                    self.reply(self.request("analyzer"), analyzer=starter.MISSING)
                    self.reply(0, python=dict(state="installed", status="3.14.2", note=""))
                    expect(page.locator("#versionsTitle")).to_have_text(name)
                    expect(page.locator("#language")).to_have_value(lang)
                    self.assertEqual(page.evaluate(look.PROBLEMS), [])
                    shot(page, f"starter-settings-{lang}-{theme}")
                    page.select_option("#language", "system")
                    page.click('#reloadLanguage [value="cancel"]')
                    expect(page.locator("#language")).to_have_value(lang)
                    page.select_option("#language", "system")
                    self.reply(self.confirm_language(), error="IO error")
                    expect(page.locator("#versions .error")).to_have_text("IO error")
                    expect(page.locator("#language")).to_have_value(lang)
                    page.select_option("#language", "system")
                    with page.expect_navigation():
                        self.reply(self.confirm_language(), language="system")
