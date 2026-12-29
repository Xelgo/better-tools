"""Background startup in a real navigator with a disposable registry and a stdio analyzer."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import patch

from test_import_window import ImportWindowFixture
from test_incoming_support import RULES, rules
from test_snapshot_owner import MODULE
import bsl_service
from check_forms import descriptor, expect, write
from clean_dump import open_module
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

    def ready(self, index=0):
        expect(self.row).to_have_attribute("data-state", "done")
        project = self.ws.state["projects"][index]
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

    def test_attach_and_reload(self):
        self.attach(self.root)
        self.ready()
        self.attach(self.sources("Второй", ""))
        self.page.evaluate("projects.syncWorkspace({refresh: true})")
        self.ready()
        with self.page.expect_response("**/api/bsl") as status:
            self.page.reload()
        self.assertEqual(status.value.json()["state"], "ready")
        self.ready()

    def test_locked_then_editable(self):
        path = self.root / RULES
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(rules(1).replace(b"{6,0,", b"{6,1,"))
        self.attach(self.root)
        self.assertTrue(self.page.evaluate("projects.nodes[0].data.delivery.locked"))
        self.assertFalse(self.ws.languages)
        self.attach(self.sources("Другой", ""))
        self.ready(1)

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
