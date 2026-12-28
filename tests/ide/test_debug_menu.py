"""Icons and key combinations of the debug menu, export and import of the IDE settings. 1C never starts."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "ZCode/packages/desktop/one-c"))
import app
from check_forms import descriptor, expect, sync_playwright, write

KEYS = {"dbgStart": "F5", "dbgContinue": "F5", "dbgStep": "F10", "dbgIn": "F11", "dbgOut": "Shift+F11"}
NATIVE = dict(KEYS)
if sys.platform == "darwin":
    KEYS.update(dbgStep="F10 / ⌃⌘6", dbgIn="F11 / ⌃⌘7", dbgOut="Shift+F11 / ⌃⌘8")
    NATIVE.update(dbgStep="Ctrl+Meta+6", dbgIn="Ctrl+Meta+7", dbgOut="Ctrl+Meta+8")
SECRETS = ("ПарольИзПараметра", "ИмяВхода", "server-name", "ПсевдонимБазы", "ИмяПрофиля")
PROFILE = dict(name=SECRETS[4], client="thin", auth="named", user=SECRETS[1], parameter="token=" + SECRETS[0],
               url=f"http://{SECRETS[2]}:1550", alias=SECRETS[3])
SHOWN = """() => Object.fromEntries([...document.querySelectorAll("#dbgMenu button")]
    .map(b => [b.id, b.querySelector("kbd")?.textContent]).filter(([, key]) => key !== undefined))"""
# Contrast of every icon with the background of the menu. Disabled commands are measured without their dimming.
CONTRAST = """() => {
  const canvas = document.createElement("canvas").getContext("2d", {willReadFrequently: true});
  const light = color => {
    canvas.fillStyle = color;
    canvas.fillRect(0, 0, 1, 1);
    const [r, g, b] = [...canvas.getImageData(0, 0, 1, 1).data].map(v => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const back = light(getComputedStyle(document.querySelector("#dbgMenu")).backgroundColor);
  return [...document.querySelectorAll("#dbgMenu [data-icon] svg")].map(svg => {
    const own = light(getComputedStyle(svg).stroke);
    return (Math.max(own, back) + 0.05) / (Math.min(own, back) + 0.05);
  });
}"""


def written(bindings):
    """The settings on disk omit the default keys that older versions reject."""
    return {name: key for name, key in bindings.items() if not key.endswith(("Subtract", "Add"))}


class DebugMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()

    def area(self, name, outside=False):
        """A workspace folder. Its project is the folder itself or lies next to it."""
        area = self.folder / name
        project = self.folder / (name + "-исходники") if outside else area
        write(project, "Configuration.xml", descriptor("Configuration", "Проверка", ""))
        if outside:
            area.mkdir()
            with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / (name + "-profile")), ONEC_NO_LSP="1"):
                workspace = app.Workspace(app.Dump(area))
                try:
                    workspace.change(dict(op="project", revision=0, kind="configuration", path=str(project)))
                finally:
                    workspace.close()
        return area

    @contextmanager
    def session(self, area, debug=None):
        """Start the reader with a clean page. The next session of the same area sees its saved settings."""
        reader = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", str(area), "--port", "0"],
            stdout=subprocess.PIPE, text=True, cwd=ROOT,
            env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(area) + "-profile", ONEC_NO_LSP="1"))
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(20000)
        if debug:
            page.route("**/api/debug", debug)
        try:
            page.goto(reader.stdout.readline().strip())
            self.ready(page)
            yield page
            self.assertEqual(errors, [])
        finally:
            page.close()
            reader.terminate()
            reader.wait()
            reader.stdout.close()

    def ready(self, page):
        page.wait_for_function("() => !!document.querySelector('#dbgStart').onclick")

    def settings(self, page, data=None):
        url = page.url.rstrip("/") + "/api/ide-settings"
        if data is None:
            return page.request.get(url).json()
        answer = page.request.post(url, data={"settings": data}, headers={
            "Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})
        self.assertEqual(answer.status, 200, answer.text())
        page.reload()
        self.ready(page)

    def section(self, page, name):
        if not page.locator("#wsDialog").is_visible():
            page.click("#ideSettings")
        page.click(f'[data-section="{name}"]')

    def assign(self, page, command, key):
        self.section(page, "keys")
        page.click(f'[data-binding="{command}"]')
        page.keyboard.press(key)

    def apply(self, page):
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()

    def export(self, page):
        self.section(page, "transfer")
        # Without the picker the browser downloads the file, as in Firefox.
        page.evaluate("window.showSaveFilePicker = undefined")
        with page.expect_download() as download:
            page.click("#settingsExport")
        self.assertEqual(download.value.suggested_filename, "better-tools-settings.json")
        expect(page.locator("#settingsResult")).to_contain_text("в загрузки браузера")
        return Path(download.value.path()).read_text("utf-8")

    def choose(self, page, content):
        self.section(page, "transfer")
        if not isinstance(content, (str, bytes)):
            content = json.dumps(content, ensure_ascii=False)
        page.set_input_files("#settingsFile", dict(
            name="settings.json", mimeType="application/json",
            buffer=content if isinstance(content, bytes) else content.encode()))

    def test_menu_shows_icons_and_combinations(self):
        with self.session(self.area("Проект")) as page:
            self.assertEqual(page.evaluate(SHOWN), KEYS)
            page.click("#dbgMenuButton")
            for command in ("dbgContinue", "dbgStep", "dbgIn", "dbgOut", "dbgCursor",
                            "dbgDisableAll", "dbgEnableAll", "dbgRemoveAll"):
                expect(page.locator("#" + command)).to_be_disabled()
                if command in KEYS:
                    expect(page.locator(f"#{command} kbd")).to_be_visible()
            expect(page.locator("#dbgStep")).to_contain_text("Шаг через")
            icons = page.locator("#dbgMenu button").evaluate_all(
                "all => all.map(b => b.querySelector('[data-icon]')?.dataset.icon)")
            self.assertEqual(len(icons), 23)
            self.assertNotIn(None, icons)
            self.assertEqual(len(set(icons)), len(icons))
            sprite = page.request.get(page.url + "vendor/lucide-static/sprite.svg").text()
            for name in icons:
                self.assertIn(f'id="{name}"', sprite)
            for theme in ("light", "dark"):
                with self.subTest(theme):
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
                    ratios = page.evaluate(CONTRAST)
                    self.assertEqual(len(ratios), 23)
                    self.assertGreaterEqual(min(ratios), 4.5)

    def test_reassigned_key_reaches_menu_and_keyboard(self):
        commands = []

        def debug(route):
            op = route.request.post_data_json["op"]
            if op == "evaluate":
                return route.fulfill(json={"values": []})
            if op != "state":
                commands.append(op)
            route.fulfill(json=dict(session="s", application="Проверка", recording=True, canTerminate=False,
                                    targets=[dict(id="t", kind="Server", connected=True)],
                                    stops={"t": dict(id="1", frames=[dict(name="Тест", line=2)])}))

        area = self.area("Проект")
        with self.session(area, debug) as page:
            expect(page.locator("#dbgStep")).to_be_enabled()
            # A new title of the command keeps its icon.
            expect(page.locator("#dbgMeasure")).to_have_text("Завершить замер")
            expect(page.locator("#dbgMeasure svg")).to_have_count(1)
            self.assign(page, "searchNext", "Backspace")
            self.assign(page, "dbgStep", "F8")
            self.assign(page, "dbgDisableAll", "Shift+F6")
            self.assign(page, "dbgMeasure", "Control+F8")
            self.assign(page, "dbgOut", "Backspace")
            self.assign(page, "debug", "F6")
            # The menu is already open when the new combinations are applied.
            page.evaluate("document.querySelector('#dbgMenu').showPopover()")
            expect(page.locator("#dbgStep kbd")).to_have_text(KEYS["dbgStep"])
            page.evaluate("document.querySelector('#wsApply').click()")
            expect(page.locator("#dbgStep kbd")).to_have_text("F8")
            expect(page.locator("#dbgMenu")).to_be_visible()
            expect(page.locator("#wsDialog")).to_be_hidden()
            changed = dict(KEYS, dbgStart="F6", dbgContinue="F6", dbgStep="F8", dbgMeasure="Ctrl+F8",
                           dbgDisableAll="Shift+F6")
            expect(page.locator('[data-points-command="dbgDisableAll"]')).to_have_attribute(
                "title", "Отключить все (Shift+F6)")
            del changed["dbgOut"]
            self.assertEqual(page.evaluate(SHOWN), changed)
            self.assertIn("(F6)", page.locator("#wsDebug").get_attribute("title"))
            page.keyboard.press("Escape")
            for key in ("F10", "Shift+F11", "F5", "F8"):
                page.keyboard.press(key)
            expect(page.locator("#dbgStep")).to_be_enabled()
            page.keyboard.press("F6")
            for _ in range(300):
                if len(commands) > 1:
                    break
                page.wait_for_timeout(50)
            self.assertEqual(commands, ["Step", "Continue"])

    def test_settings_move_to_a_clean_profile(self):
        for outside in (False, True):
            with self.subTest(outside=outside):
                name = "Вне" if outside else "Прямо"
                with self.session(self.area(name + "1", outside)) as page:
                    self.settings(page, dict(bindings={}, profiles=[PROFILE], selected=0, lastLaunched=0))
                    self.assign(page, "searchNext", "Backspace")
                    self.assign(page, "dbgStep", "F8")
                    self.assign(page, "dbgIn", "Backspace")
                    self.section(page, "interface")
                    page.select_option("#wsDensity", "large")
                    page.check("#wsMinimap")
                    self.section(page, "editor")
                    page.fill("#wsEditorFont", "Cascadia Mono")
                    page.fill("#wsEditorFontSize", "19")
                    page.fill("#wsAutosave", "40")
                    page.locator('[data-editor-color="strings"]').fill("#905000")
                    page.locator('[data-editor-color="debugLine"]').fill("#baddad")
                    page.locator('[data-editor-color="gitColors"]').fill("#904000")
                    text = self.export(page)
                    self.apply(page)
                data = json.loads(text)
                self.assertEqual(set(data), {"format", "version", "bindings", "density", "minimap", "autosave", "editor",
                                             "toolbar", "serverCalls", "gitColors"})
                self.assertEqual(data["gitColors"], {"light": "#904000"})
                self.assertEqual((data["density"], data["minimap"], data["autosave"]), ("large", True, 40))
                self.assertEqual(data["editor"], dict(fontFamily="Cascadia Mono", fontSize=19,
                                                      colors=dict(light=dict(strings="#905000", debugLine="#baddad"))))
                for secret in (*SECRETS, str(self.folder), name):
                    self.assertNotIn(secret, text)

                area = self.area(name + "2", outside)
                other = dict(PROFILE, name="Свой")
                with self.session(area) as page:
                    self.settings(page, dict(bindings={}, profiles=[other], selected=0))
                    self.choose(page, text)
                    expect(page.locator("#settingsResult")).to_contain_text("Настройки загружены")
                    expect(page.locator("#settingsResult")).not_to_contain_text("Пропущены")
                    # Nothing changes before the user saves the dialog.
                    self.assertEqual(self.settings(page)["bindings"], {})
                    self.apply(page)
                with self.session(area) as page:
                    saved = self.settings(page)
                    self.assertEqual(saved["bindings"], written(data["bindings"]))
                    self.assertEqual((saved["density"], saved["minimap"], saved["autosave"]), ("large", True, 40))
                    self.assertEqual(saved["editor"], data["editor"])
                    self.assertEqual(page.evaluate("gitTree.settings()"), data["gitColors"])
                    self.assertNotIn("gitColors", saved)
                    page.wait_for_function("editor?.getOption(monaco.editor.EditorOption.fontSize) === 19")
                    self.assertEqual(saved["profiles"], [other])
                    shown = dict(KEYS, dbgStep="F8")
                    del shown["dbgIn"]
                    self.assertEqual(page.evaluate(SHOWN), shown)

    def test_bad_files_change_nothing(self):
        with self.session(self.area("Проект")) as page:
            self.assign(page, "searchNext", "Backspace")
            self.assign(page, "dbgStep", "F8")
            before = self.export(page)
            good = json.loads(before)

            def keys(**changes):
                return dict(good, bindings=dict(good["bindings"], **changes))

            cases = {
                "повреждён": before[: len(before) // 2],
                "не файл настроек": dict(good, format="other"),
                "Это не файл": [1],
                "более новой версии": dict(good, version=2),
                "неверно указана версия": dict(good, version="1"),
                "нет списка горячих клавиш": dict(good, bindings=[]),
                "размер интерфейса": dict(good, density="huge"),
                "карты кода": dict(good, minimap=1),
                "время автосохранения": dict(good, autosave="40"),
                "неверно указан цвет изменений Git": dict(good, gitColors={"dark": 5}),
                "размер шрифта": dict(good, editor={"fontSize": 42}),
                "цвета редактора": dict(good, editor={"colors": {"dark": {"strings": "red"}}}),
                'сочетание для команды "Шаг в"': keys(dbgIn=5),
                'сочетание для команды "Шаг из"': keys(dbgOut="Ctrl+C"),
                'сочетание для команды "Шаг через"': keys(dbgStep="Q"),
                'сочетание для команды "Обновить"': keys(update="Insert"),
                "F8 назначено двум командам": keys(dbgIn="F8"),
                "слишком большой": before + " " * 65536,
            }
            error = page.locator("#wsError")
            for message, content in cases.items():
                with self.subTest(message):
                    self.choose(page, content)
                    expect(error).to_contain_text(message)
                    expect(error).to_contain_text("не изменены")
                    expect(page.locator("#settingsResult")).to_have_text("")
                    self.assertEqual(self.export(page), before)
                    expect(error).to_have_text("")
            self.choose(page, b"\xff\xfe\x00")
            expect(error).to_contain_text("повреждён")
            self.apply(page)
            self.assertEqual(self.settings(page)["bindings"], written(good["bindings"]))

    def test_unknown_and_missing_settings(self):
        with self.session(self.area("Проект")) as page:
            self.assign(page, "dbgMeasure", "Control+F8")
            # The file does not know the measure and the profiles do not belong to it.
            self.choose(page, dict(format="better-tools-ide-settings", version=1, profiles=[PROFILE],
                                   bindings=dict(dbgIn="Ctrl+F8", dbgFuture="F8", dbgOut="")))
            result = page.locator("#settingsResult")
            expect(result).to_contain_text("неизвестные параметры: profiles, dbgFuture.")
            expect(result).to_contain_text("занято: Начать или завершить замер.")
            self.apply(page)
            self.assertEqual(page.evaluate(SHOWN), {
                "dbgStart": "F5", "dbgContinue": "F5", "dbgStep": KEYS["dbgStep"], "dbgIn": "Ctrl+F8"})
            saved = self.settings(page)
            self.assertEqual(saved["profiles"], [])
            self.assertNotIn("dbgFuture", saved["bindings"])

    def test_browser_asks_where_to_save(self):
        with self.session(self.area("Проект")) as page:
            self.section(page, "transfer")
            page.evaluate("""() => {
                window.written = [];
                window.showSaveFilePicker = async ({suggestedName}) => ({createWritable: async () => ({
                    write: async text => written.push(suggestedName, text), close: async () => written.push("closed")})});
            }""")
            page.click("#settingsExport")
            page.wait_for_function("written.length === 3")
            name, text, _ = page.evaluate("written")
            self.assertEqual(name, "better-tools-settings.json")
            self.assertEqual(json.loads(text)["bindings"]["debug"], "F5")
            error, result = page.locator("#wsError"), page.locator("#settingsResult")
            expect(result).to_have_text("Настройки записаны в файл.")
            page.evaluate("() => { window.showSaveFilePicker = async () => { throw Error('Нет места') } }")
            page.click("#settingsExport")
            expect(error).to_contain_text("Не удалось записать файл. Нет места")
            page.evaluate("() => { window.showSaveFilePicker = async () => { throw new DOMException('', 'AbortError') } }")
            page.click("#settingsExport")
            page.evaluate("() => new Promise(resolve => setTimeout(resolve, 100))")
            self.assertEqual((error.text_content(), result.text_content()), ("", ""))

    def test_electron_reports_the_result_of_saving(self):
        with self.session(self.area("Проект")) as page:
            self.section(page, "transfer")
            error, result = page.locator("#wsError"), page.locator("#settingsResult")
            for answer, failure, success in (
                    ({}, "", "Настройки записаны в файл."),
                    ({"error": "Нет места"}, "Не удалось записать файл. Нет места", ""),
                    ({"canceled": True}, "", "")):
                with self.subTest(answer):
                    page.evaluate("""answer => {
                        window.asked = [];
                        window.oneCSaveSettings = async (...sent) => { asked.push(...sent); return answer; };
                    }""", answer)
                    page.click("#settingsExport")
                    page.wait_for_function("asked.length === 2")
                    expect(error).to_have_text(failure)
                    expect(result).to_have_text(success)
                    name, text = page.evaluate("asked")
                    self.assertEqual(name, "better-tools-settings.json")
                    self.assertEqual(json.loads(text)["bindings"]["debug"], "F5")

    def test_unreadable_settings_leave_default_combinations(self):
        with self.session(self.area("Проект")) as page:
            page.route("**/api/ide-settings", lambda route: route.fulfill(status=500, json={"error": "Файл повреждён"}))
            page.add_init_script("window.oneCDebugMenu = {onCommand() {}, update() {}, look: v => { window.looks = {...window.looks, ...v} }}")
            page.reload()
            self.ready(page)
            page.wait_for_function("window.looks?.keys")
            self.assertEqual(page.evaluate(SHOWN), KEYS)
            self.assertEqual(page.evaluate("looks.keys"), dict(NATIVE, save="⌘S" if sys.platform == "darwin" else "Ctrl+S"))
            self.assertIn("(F5)", page.locator("#wsDebug").get_attribute("title"))


if __name__ == "__main__":
    unittest.main()
