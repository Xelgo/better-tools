"""Background startup in a real navigator with a disposable registry and a stdio analyzer."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import patch

from test_import_window import ImportWindowFixture
from test_incoming_support import OBJ, OTHER, ROOT, RULES, rules
from test_snapshot_owner import MODULE, OTHER as OPEN_MODULE
import bsl_service
from check_forms import descriptor, expect, write
from clean_dump import open_module
from metadata import xml
from projects import prefix


class AnalyzerStartup(ImportWindowFixture):
    def setUp(self):
        super().setUp()
        self.change(self.ws, op="detach", id="main")
        self.control = self.folder / "control"
        self.control.mkdir()
        fake = Path(__file__).with_name("fake_analyzer.py")
        self.enterContext(patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=sys.executable,
                                     BSL_PLATFORM_PATH=str(self.control), LOCALAPPDATA=str(self.control)))
        self.command = self.enterContext(patch.object(bsl_service, "command", return_value=[
            sys.executable, "-X", "utf8", str(fake), str(self.control)]))
        self.page.goto(self.url)
        expect(self.page.locator("#projectAssistant")).to_be_visible()
        self.assertFalse(self.ws.languages)
        self.row = self.page.locator("#processChains .processChain").filter(has_text="BSL Analyzer")

    def attach(self, root):
        self.page.click("#addProject")
        self.page.fill("#wsPath", str(root))
        self.page.click("#wsApply")
        expect(self.page.locator("#wsDialog")).to_be_hidden()

    def ready(self):
        expect(self.row).to_have_attribute("data-state", "done")
        project = self.ws.state["projects"][0]
        self.assertEqual(list(self.ws.languages), [self.ws.dumps[project["id"]]])
        self.command.assert_called_once()
        records = (self.control / "log").read_text("utf-8").splitlines()
        self.assertEqual(sum(json.loads(line)["method"] == "initialize" for line in records), 1)

    def test_database_import(self):
        entered, release = threading.Event(), threading.Event()

        def hold_export():
            entered.set()
            if not release.wait(10):
                raise AssertionError("Export not released")

        self.db.exported = hold_export
        loading = self.control / "loading"
        loading.write_text("on")
        page = self.page
        page.locator("#projectAssistant").get_by_text("Импорт конфигурации и расширений").click()
        self.choose("Файловая")
        try:
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertTrue(entered.wait(5))
            self.assertFalse(self.ws.languages)
            self.command.assert_not_called()
        finally:
            release.set()
        self.assertEqual(self.finish(self.ws)["state"], "done")
        expect(self.row).to_contain_text("Индексация модулей и метаданных")
        expect(page.locator("footer #wsProgress")).to_have_text("BSL…")
        self.assertEqual(page.evaluate("tabs.length"), 0)
        loading.write_text("off")
        self.ready()

    def test_git_import(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.page.get_by_role("button", name="Импорт проектов из Git").click()
        self.page.get_by_role("button", name="Существующий локальный репозиторий").click()
        self.page.click("#wsApply")
        self.page.fill("#wsPath", str(self.root))
        self.page.click("#wsApply")
        expect(self.page.locator(".wsCandidate")).to_have_count(1)
        self.page.click("#wsApply")
        expect(self.page.locator("#wsDialog")).to_be_hidden()
        self.ready()

    def test_create(self):
        def ibcmd(exe, tmp, *args):
            if args[:2] == ("config", "export"):
                write(args[-1], "Configuration.xml", descriptor("Configuration", "Empty", properties="<Synonym/>"))

        with patch("project_setup.available", return_value=True), patch("project_setup.run_local_ibcmd", ibcmd):
            self.page.click('[data-create="configuration"]:visible')
            self.page.fill("#wsName", "Новая")
            self.page.click("#wsApply")
            expect(self.page.locator("#wsDialog")).to_be_hidden()
        self.ready()

    def wait_for_startup_poll(self):
        # Finish polling before Playwright starts listening for the new page's request or response.
        self.assertEqual(self.page.evaluate("bslContext.ensureStarted(projects.nodes[0].cfg.path)"), "ready")

    def test_attach_and_reload(self):
        self.attach(self.root)
        self.ready()
        self.attach(self.sources("Второй", ""))
        self.page.evaluate("projects.syncWorkspace({refresh: true})")
        self.ready()
        self.wait_for_startup_poll()
        with self.page.expect_response("**/api/bsl") as status:
            self.page.reload()
        self.assertEqual(status.value.json()["state"], "ready")
        self.ready()

    def lock(self, root, whole=True):
        path = root / RULES
        path.parent.mkdir(exist_ok=True)
        data = rules(0, 1)
        for key, file in [(ROOT, "Configuration"), (OBJ, "Catalogs/Товары"), (OTHER, "Catalogs/Склады")]:
            uid = xml(root / (file + ".xml"))[0].get("uuid")
            data = data.replace(key.encode(), uid.encode())
        path.write_bytes(data.replace(b"{6,0,", b"{6,1,") if whole else data)

    def test_locked_import_and_reload(self):
        self.lock(self.db.trees[""])
        self.page.locator("#projectAssistant").get_by_text("Импорт конфигурации и расширений").click()
        self.choose("Файловая")
        self.submit()
        self.ready()
        self.assertTrue(self.page.evaluate("projects.nodes[0].data.delivery.locked"))
        self.wait_for_startup_poll()
        with self.page.expect_response("**/api/bsl") as response:
            self.page.reload()
        self.assertEqual(response.value.json()["state"], "ready")
        self.ready()

    def test_locked_then_editable(self):
        self.lock(self.root)
        self.attach(self.root)
        self.assertTrue(self.page.evaluate("projects.nodes[0].data.delivery.locked"))
        self.ready()
        self.attach(self.sources("Другой", ""))
        self.ready()
        editable = self.page.evaluate("projects.nodes[1].cfg.path")
        self.wait_for_startup_poll()
        with self.page.expect_request("**/api/bsl") as startup:
            self.page.reload()
        self.assertEqual(startup.value.post_data_json["path"], editable)
        self.assertEqual(startup.value.post_data_json["action"], "status")

    def test_module_first(self):
        # Hold the automatic call until the editor has asked for the same project.
        self.page.evaluate("""() => {
            const start = bslContext.ensureStarted;
            bslContext.ensureStarted = path => {
                if (path === configuration.path) {
                    window.resumeStartup = () => start(path);
                    return Promise.resolve("starting");
                }
                return start(path);
            };
        }""")
        self.attach(self.root)
        self.assertTrue(self.page.evaluate("!!window.resumeStartup"))
        path = prefix(self.ws.state["projects"][0]["id"]) + MODULE
        open_module(self.page, path)
        self.assertEqual(self.page.evaluate("resumeStartup()"), "ready")
        self.ready()

    def unavailable(self):
        with self.page.expect_response("**/api/bsl"):
            self.attach(self.root)
        self.until(lambda: next(iter(self.ws.languages.values())).state == "missing")
        self.command.assert_not_called()

    def test_disabled(self):
        os.environ["ONEC_NO_LSP"] = "1"
        self.unavailable()
        self.assertFalse(self.ws.progress()["bslProcesses"])

    def test_not_installed(self):
        os.environ["ONEC_BSL_ANALYZER"] = ""
        self.unavailable()
        expect(self.row).to_have_attribute("data-state", "error")

    def open_locked(self, whole):
        self.lock(self.root, whole)
        write(self.root, MODULE, "Процедура Расчёт(Сумма) Экспорт\nКонецПроцедуры\nРасчёт(1); // ОШИБКА")
        (self.control / "assist").write_text("on")
        self.calls = []
        self.page.on("request", lambda r: self.calls.append(r.post_data_json) if r.url.endswith("/api/bsl") else None)
        self.attach(self.root)
        self.ready()
        self.scope = prefix(self.ws.state["projects"][0]["id"])
        open_module(self.page, self.scope + MODULE)
        self.assertEqual(self.page.evaluate("bslContext.ensureStarted(active.path)"), "ready")
        self.server = next(iter(self.ws.languages.values()))
        self.read_only()

    def read_only(self):
        self.assertTrue(self.page.evaluate("active.support === 0 && editor.getOption(monaco.editor.EditorOption.readOnly)"))
        expect(self.page.locator("#save")).to_be_disabled()
        self.assertEqual(self.page.evaluate("monaco.editor.getModelMarkers({resource: active.model.uri}).length"), 0)
        self.assertFalse(any(r["action"] in ("diagnostic", "checkFile", "completion") and
                             r["path"] == self.scope + MODULE for r in self.calls))

    def hints(self):
        info = self.page.evaluate("""async () => {
            const m = editor.getModel(), p = {lineNumber: 3, column: 3};
            const hover = await bslContext.hover(m, p, {});
            const signature = await bslContext.signature(m, {...p, column: 8}, {});
            const completions = await bslContext.complete(m, p, {}, {});
            return [hover?.contents[0].value, signature?.value.signatures[0].label, completions.suggestions.length];
        }""")
        self.assertEqual(info, ["Описание", "Расчёт(Сумма)", 0])
        self.read_only()

    def test_locked_navigation(self):
        self.open_locked(True)
        self.hints()
        page = self.page
        self.assertEqual(page.evaluate("bslOutline(active.model).methods[0].name"), "Расчёт")
        page.evaluate("editor.setPosition({lineNumber: 3, column: 3})")
        page.evaluate("usageSearch.start()")
        expect(page.locator("#usageList")).to_contain_text("Расчёт")
        page.evaluate("bslContext.goToDefinition()")
        self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 1)
        page.evaluate("closeOwners([ownerTab(active)])")
        self.assertFalse(self.server.versions)
        self.assertFalse(self.server.reports)
        open_module(page, self.scope + MODULE)
        self.hints()
        page.reload()
        self.ready()
        self.assertFalse(self.server.versions)

    def test_locked_occurrences(self):
        self.open_locked(True)
        page = self.page
        page.evaluate("""() => {
            editor.focus();
            editor.setPosition({lineNumber: 3, column: 2});
        }""")
        page.keyboard.press("ArrowRight")
        page.wait_for_function("""active.model.getLineDecorations(1).some(d =>
            d.options.className === 'wordHighlightStrong' && d.range.startColumn === 11 && d.range.endColumn === 17)""")
        self.assertTrue(any(r["action"] == "documentHighlight" and r["preview"] for r in self.calls))
        self.read_only()
        self.assertFalse(self.server.versions)
        self.assertFalse(self.server.reports)

    def test_mixed_rules(self):
        self.open_locked(False)
        self.hints()
        self.page.evaluate("document.getElementById('toggleProblems').click()")
        expect(self.page.locator("#checkProject")).to_be_enabled()
        self.page.evaluate("document.getElementById('checkProject').click()")
        expect(self.page.locator("#projectProgress")).to_contain_text("Проверено 1 из 1")
        self.assertEqual([r["path"] for r in self.calls if r["action"] == "checkFile"], [self.scope + OPEN_MODULE])
        expect(self.page.locator("#problemErrors")).to_have_text("0")
        self.read_only()

    def test_rule_change(self):
        self.open_locked(False)
        self.hints()
        page = self.page

        def change(mode):
            page.evaluate("supportEditor.open(active.supportId)")
            page.locator("#supportRows select").select_option(str(mode))
            page.click("#supportSave")
            page.click("dialog.question .yes")
            expect(page.locator("#supportDialog")).to_be_hidden()

        change(1)
        page.wait_for_function("monaco.editor.getModelMarkers({resource: active.model.uri}).length > 0")
        self.assertEqual(sum(r["action"] == "diagnostic" for r in self.calls), 1)
        self.calls.clear()
        page.evaluate("() => {editor.focus(); editor.setPosition({lineNumber: 3, column: 2});}")
        page.keyboard.press("ArrowRight")
        page.wait_for_function("""active.model.getLineDecorations(1).some(d =>
            d.options.className?.startsWith('wordHighlight') && d.range.startColumn === 11)""")
        self.assertFalse(any(r["action"] == "documentHighlight" for r in self.calls))
        self.calls.clear()
        change(0)
        self.until(lambda: not self.server.versions)
        self.hints()
        expect(page.locator("#problemErrors")).to_have_text("0")
        self.assertFalse(self.server.reports)

    def test_extension_on_locked_base(self):
        self.open_locked(True)
        self.hints()
        write(self.addon, MODULE, "// ОШИБКА")
        main = self.ws.state["projects"][0]["id"]
        result = self.change(self.ws, op="project", kind="extension", path=str(self.addon), owner=main)
        self.page.evaluate("revision => projects.syncWorkspace({revision})", result["revision"])
        path = prefix(result["projects"][-1]["id"]) + MODULE
        open_module(self.page, path)
        self.page.wait_for_function("active.support && monaco.editor.getModelMarkers({resource: active.model.uri}).length")
        self.assertEqual([r["path"] for r in self.calls if r["action"] == "diagnostic"], [path])
        self.assertFalse(self.server.versions)
        self.assertEqual(self.command.call_count, 2)
