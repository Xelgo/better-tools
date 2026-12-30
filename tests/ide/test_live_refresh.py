"""The open IDE follows MCP and external writes with a native watcher and without one."""

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c")
)
import app
import check_forms
from check_forms import expect, sync_playwright
from creation import replace_checked
from storage import root_key

# The request transport of the MCP adapter. Its tool layer needs packages that the CI does not install.
REQUEST = """const { api } = await import(process.argv[1]);
const [route, path, body] = JSON.parse(process.argv[4]);
console.log(JSON.stringify(await api(route, path, body ?? undefined)));"""


@unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
class LiveRefresh(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        env = patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1")
        env.start()
        self.addCleanup(env.stop)
        self.root = self.folder / "Проект"
        self.data = check_forms.project(self.root)
        self.form = self.data["path"] + "/Ext/Form.xml"

    def serve(self, area, native):
        if not native:
            watcher = patch("source_guard.watcher_command", return_value=None)
            watcher.start()
            self.addCleanup(watcher.stop)
        self.workspace = app.Workspace(app.Dump(area))
        self.addCleanup(self.workspace.close)
        if area != self.root:
            self.workspace.change(dict(op="project", revision=0, kind="configuration", path=str(self.root)))
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = self.workspace, self.workspace.writer
        server.workspace_key, server.mcp_enabled = root_key(area), True
        if not self.workspace.sources:
            self.workspace.start_guard()
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.key = server.workspace_key
        index = self.workspace.sources.projects["main"]
        deadline = time.monotonic() + 20
        while index.native != native or index.hashes is None:
            if time.monotonic() >= deadline:
                self.fail("The source watcher is not ready")
            time.sleep(0.02)
        return server

    def mcp(self, route, path="Configuration.xml", body=None):
        result = subprocess.run(
            ["node", "--input-type=module", "-e", REQUEST, (app.WEB.parent / "mcpReader.mjs").as_uri(),
             self.origin, self.key, json.dumps([route, path, body])],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def add_field(self, label):
        self.mcp("save", self.form, dict(
            revision=self.mcp("document", self.form)["revision"], changes={},
            structure=dict(formSteps=[dict(element=dict(kind="InputField", name=label))])))

    def replace(self, rel, old, new):
        """An editor or Git replaces the file, so its identity changes as well."""
        file = self.root / rel
        text = file.read_text("utf-8-sig")
        self.assertIn(old, text)
        stage = self.folder / "stage"
        stage.write_text(text.replace(old, new), "utf-8-sig")
        # Windows does not replace a file that is open for reading, whatever its sharing mode is.
        # Git and the IDE itself repeat the attempt until the short background reading ends.
        replace_checked(stage, file, lambda: None)

    def scenario(self, area, native):
        self.serve(area, native)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(locale="ru-RU", viewport={"width": 1570, "height": 940})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(20000)
                page.goto(self.origin)
                page.wait_for_selector("#tree .row")
                badge = page.locator("footer #mcpStatus")
                expect(badge).to_be_enabled()
                self.assertIn(self.origin, badge.get_attribute("title"))
                check_forms.open_document(page, self.data)
                self.navigator(page)
                self.clean_form(page)
                self.draft(page)
                self.scope(page, area, native)
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def test_mcp_status_and_clipboard(self):
        server = self.serve(self.outside(), False)
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(locale="ru-RU", viewport={"width": 850, "height": 650},
                                    permissions=["clipboard-read", "clipboard-write"])
            page.goto(self.origin)
            badge = page.locator("footer #mcpStatus")
            expect(badge).to_have_text("MCP работает")
            expect(badge).to_be_in_viewport(ratio=1)
            config = page.request.get(self.origin + "/api/mcp").json()
            url = config["mcpServers"]["better-tools"]["args"][1]
            self.assertIn(url, badge.get_attribute("title"))
            badge.click()
            expect(badge).to_have_text("URL скопирован")
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), url)

            # Drop the actual event stream while the workspace remains open.
            with server.modules.lock:
                for connection in server.modules.windows:
                    connection.shutdown(socket.SHUT_RDWR)
            expect(badge).to_have_text("MCP недоступен")
            expect(badge).to_be_disabled()
            self.assertNotIn(url, badge.get_attribute("title"))
            expect(badge).to_have_text("MCP работает")
            page.evaluate("() => { navigator.clipboard.writeText = async () => { throw Error('denied'); }; }")
            badge.press("Enter")
            expect(badge).to_have_text("Не удалось скопировать")
            expect(badge).to_have_text("MCP работает")

            server.mcp_enabled = False
            page.reload()
            expect(badge).to_have_text("MCP отключён")
            expect(badge).to_be_disabled()
            self.assertNotIn(url, badge.get_attribute("title"))
            self.assertFalse((self.root / ".metadata").exists())

    def navigator(self, page):
        # The second write replaces a file that has already been replaced once.
        for label in ("ПервыйСправочник", "ВторойСправочник"):
            self.mcp("create", body=dict(revision=self.mcp("metadata")["revision"], name=label, kind="Catalog"))
            page.fill("#filter", label)
            expect(page.locator("#tree .row .label").filter(has_text=label)).to_have_count(1, timeout=8000)
        page.fill("#filter", "")

    def clean_form(self, page):
        page.locator("#tabs .tab").filter(has_text=self.data["form"]).click()
        page.wait_for_function("active?.mode === 'form' && active.ready")
        outline = page.locator("#outline")
        for label in ("ПервоеПоле", "ВтороеПоле"):
            self.add_field(label)
            expect(outline).to_contain_text(label, timeout=8000)
        self.replace(self.form, "ВтороеПоле", "ВнешнееПоле")
        expect(outline).to_contain_text("ВнешнееПоле", timeout=8000)
        self.assertFalse(page.evaluate("active.dirty || !!active.pendingMetadata"))

    def draft(self, page):
        page.locator("#outline [data-ref]").get_by_text("ПервоеПоле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.dispatch_event("#panelToggle", "click")
        width = page.locator('#palette [data-key="Width"] input')
        width.fill("37")
        page.wait_for_function("active.dirty")
        self.add_field("ПолеПослеЧерновика")
        raw = (self.root / self.form).read_bytes()
        page.wait_for_function("active.pendingMetadata")
        expect(width).to_have_value("37")
        expect(page.locator("#outline")).not_to_contain_text("ПолеПослеЧерновика")
        page.click("#save")
        expect(page.locator("#status")).to_contain_text("изменён", timeout=8000)
        self.assertEqual((self.root / self.form).read_bytes(), raw)
        self.assertTrue(page.evaluate("active.dirty"))
        expect(width).to_have_value("37")
        page.evaluate("historyStep(false)")
        expect(page.locator("#outline")).to_contain_text("ПолеПослеЧерновика", timeout=8000)
        self.assertFalse(page.evaluate("active.dirty || !!active.pendingMetadata"))

    def scope(self, page, area, native):
        guard = self.workspace.sources
        after = guard.changes(0, "")["revision"]
        requests = []
        page.on("request", lambda r: requests.append(urlsplit(r.url)))
        for folder in {area, self.root}:
            for rel in (".metadata/BetterTools/tmp/Configuration.xml", ".git/Configuration.xml",
                        ".BetterTools/Configuration.xml", "Сосед/Configuration.xml", "Сосед/Catalogs/Чужой.xml"):
                check_forms.write(folder, rel, "<MetaDataObject/>")
        self.replace(self.form, "ВнешнееПоле", "КонтрольноеПоле")
        expect(page.locator("#outline")).to_contain_text("КонтрольноеПоле", timeout=8000)
        if native:
            self.assertEqual(guard.changes(after, guard.token)["paths"], [self.form])
        read = {parse_qs(r.query)["path"][0] for r in requests
                if r.path in ("/api/tree", "/api/branch", "/api/document")}
        owner = "Documents/" + self.data["doc"]
        self.assertTrue(read)
        self.assertEqual({path for path in read if not path.startswith((owner + ".xml", owner + "/"))}, set())

    def outside(self):
        area = self.folder / "Рабочая область"
        area.mkdir()
        return area

    def test_direct_opening_with_native_watcher(self):
        self.scenario(self.root, True)

    def test_direct_opening_without_native_watcher(self):
        self.scenario(self.root, False)

    def test_project_outside_workspace_with_native_watcher(self):
        self.scenario(self.outside(), True)

    def test_project_outside_workspace_without_native_watcher(self):
        self.scenario(self.outside(), False)


if __name__ == "__main__":
    unittest.main()
