"""check_module and check_object of the MCP adapter: diagnostics of saved modules, apart from the drafts in the editor."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[2]
IDE = BASE / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(BASE / "tests"))
sys.path.insert(0, str(IDE))
import app
import bsl_service
import check_forms
from storage import root_key

FAKE = Path(__file__).with_name("fake_analyzer.py")
# The tool itself needs the SDK, which the CI does not install. The rest of the way is real.
REQUEST = """const { api } = await import(process.argv[1]);
const { checkModule, checkObject } = await import(new URL("mcpCheck.mjs", process.argv[1]));
const defaults = { includeAll: false, offset: 0, limit: 100, waitSeconds: 10 };
const answers = [];
for (const args of JSON.parse(process.argv[4]))
  answers.push(await (args.fqn ? checkObject(api, args) : checkModule(api, { ...defaults, ...args })).catch((error) => ({ error: error.message })));
console.log(JSON.stringify(answers));"""


@unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
class McpCheck(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(
            patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP=""))
        self.control = self.folder / "control"
        self.control.mkdir()
        fake_args = ["-X", "utf8", str(FAKE), str(self.control)]
        self.enterContext(patch.dict(os.environ, ONEC_BSL_ANALYZER=sys.executable))
        self.enterContext(patch.object(bsl_service, "command", lambda executable: [str(executable), *fake_args]))
        self.root = self.folder / "Проект"
        doc = check_forms.project(self.root, extra="<Catalog>Товары</Catalog>")["doc"]
        # The catalog has no module files, as in an export with empty modules.
        check_forms.write(self.root, "Catalogs/Товары.xml", check_forms.descriptor("Catalog", "Товары"))
        self.module = f"Documents/{doc}/Ext/ObjectModule.bsl"
        self.other = f"Documents/{doc}/Ext/ManagerModule.bsl"

    def serve(self, area=None):
        """The project lies outside the workspace unless its own folder is opened."""
        if not area:
            area = self.folder / "Область"
            area.mkdir()
        self.ws = ws = app.Workspace(app.Dump(area))
        self.server = server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(ws.close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(area), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        if area != self.root:
            self.attach("configuration", self.root)
        self.name = ws.state["projects"][0]["label"]

    def attach(self, kind, path, **values):
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind=kind, path=str(path), **values))

    def ask(self, *calls):
        calls = [dict(projectName=self.name, modulePath=self.module) | call for call in calls]
        result = subprocess.run(
            ["node", "--input-type=module", "-e", REQUEST, (IDE / "mcpReader.mjs").as_uri(),
             f"http://127.0.0.1:{self.server.server_port}", self.server.workspace_key, json.dumps(calls)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def check(self, **call):
        return self.ask(call)[0]

    def codes(self, reply):
        self.assertEqual(reply.get("state"), "checked", reply)
        return [d["code"] for d in reply["diagnostics"]]

    def refused(self, reply, state):
        self.assertEqual(reply.get("state"), state, reply)
        self.assertTrue(reply["message"])
        self.assertFalse({"total", "diagnostics"} & set(reply))

    def write(self, text, path=None):
        check_forms.write(self.root, path or self.module, text)

    @property
    def language(self):
        return self.ws.language(self.ws.resolve(self.module)[0])

    def draft(self, text):
        """What the editor does after a pause in typing."""
        reply = self.language.assist(dict(action="diagnostic", path=self.module, text=text))
        return [d["code"] for d in reply["items"]]

    def turn(self, name, value="on"):
        (self.control / name).write_text(value)
        if value == "on":
            self.addCleanup(self.turn, name, "off")

    def log(self):
        file = self.control / "log"
        return [json.loads(line) for line in file.read_text("utf-8").splitlines()] if file.exists() else []

    def test_saved_module(self):
        self.serve()
        self.write("\n  СОВЕТ\n  ВНИМАНИЕ\nОШИБКА СВЕДЕНИЯ")
        raw = (self.root / self.module).read_bytes()
        brief, full, first, last = self.ask(
            {}, dict(includeAll=True), dict(limit=1), dict(limit=1, offset=1))
        self.assertEqual(self.codes(brief), ["ВНИМАНИЕ", "ОШИБКА"])
        self.assertEqual([(d["line"], d["column"], d["severity"]) for d in brief["diagnostics"]],
                         [(3, 3, "warning"), (4, 1, "error")])
        self.assertEqual((brief["total"], brief["hidden"], brief["nextOffset"]), (2, 2, None))
        self.assertEqual(brief["revision"], sha256(raw).hexdigest())
        self.assertEqual(self.codes(full), ["СОВЕТ", "ВНИМАНИЕ", "ОШИБКА", "СВЕДЕНИЯ"])
        self.assertEqual((self.codes(first), first["nextOffset"]), (["ВНИМАНИЕ"], 1))
        self.assertEqual((self.codes(last), last["nextOffset"]), (["ОШИБКА"], None))
        self.assertEqual((self.root / self.module).read_bytes(), raw)
        self.write("Чисто")
        self.assertEqual(self.codes(self.check()), [])

    def test_draft_is_kept(self):
        self.serve()
        self.write("ОШИБКА")
        self.check()
        self.assertEqual(self.draft("ВНИМАНИЕ"), ["ВНИМАНИЕ"])
        self.refused(self.check(), "draft")
        self.assertEqual(self.language.versions[(self.root / self.module).as_uri()][1], "ВНИМАНИЕ")
        self.assertEqual(self.draft("ВНИМАНИЕ"), ["ВНИМАНИЕ"])

    def test_open_tab_without_changes(self):
        self.serve()
        self.write("Чисто", self.other)
        # The file has the line ends of Windows, the tab those of the editor.
        (self.root / self.module).write_bytes("ЗОВЁТ\r\nВНИМАНИЕ".encode())
        self.check()
        self.assertEqual(self.draft("ЗОВЁТ\nВНИМАНИЕ"), ["НетМетода", "ВНИМАНИЕ"])
        # The other module gets the method, so the report of the open tab is out of date.
        self.language.assist(dict(action="diagnostic", path=self.other, text="ЦЕЛЬ"))
        self.assertEqual(self.codes(self.check()), ["ВНИМАНИЕ"])
        # The tab stays open with its text.
        self.assertEqual(self.language.versions[(self.root / self.module).as_uri()][1], "ЗОВЁТ\nВНИМАНИЕ")

    def test_no_result_is_not_a_clean_module(self):
        self.serve()
        self.write("ОШИБКА")
        dump = self.ws.resolve(self.module)[0]
        with patch.dict(os.environ, ONEC_BSL_ANALYZER=str(self.folder / "missing")):
            self.refused(self.check(), "missing")
        self.ws.release_indexer(dump)
        self.turn("loading")
        for reply in self.ask(dict(waitSeconds=0), dict(waitSeconds=1)):
            self.refused(reply, "starting")
        self.turn("loading", "off")
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        process = self.language.process
        with patch.object(app.Dump, "permission", lambda *args, **kwargs: (0, "")):
            self.refused(self.check(), "skipped")
        self.ws.release_indexer(dump)
        self.assertTrue(process.stdin.closed and process.stdout.closed)
        self.turn("crash")
        self.refused(self.check(), "failed")
        process = self.language.process
        self.ws.release_indexer(dump)
        self.assertTrue(process.stdin.closed and process.stdout.closed)

    def test_wait_ends_with_loading(self):
        self.serve()
        self.write("ОШИБКА")
        self.turn("loading")
        timer = threading.Timer(1.5, self.turn, ("loading", "off"))
        timer.start()
        self.addCleanup(timer.join)
        started = time.monotonic()
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertLess(time.monotonic() - started, 9)

    def test_projects(self):
        self.serve()
        extension = self.folder / "Расширение"
        inner = "CommonModules/Общий/Ext/Module.bsl"
        check_forms.write(extension, "Configuration.xml", check_forms.descriptor(
            "Configuration", "Расширение", "<CommonModule>Общий</CommonModule>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        check_forms.write(extension, "CommonModules/Общий.xml", check_forms.descriptor("CommonModule", "Общий"))
        check_forms.write(extension, inner, "ОШИБКА")
        self.attach("extension", extension, owner=self.ws.state["projects"][0]["id"])
        self.write("Чисто")
        main, own, foreign, unknown, empty = self.ask(
            {}, dict(projectName="Расширение", modulePath=inner), dict(modulePath=inner),
            dict(projectName="Нет"), dict(modulePath="Catalogs/Товары/Ext/ObjectModule.bsl"))
        self.assertEqual((self.codes(main), self.codes(own)), ([], ["ОШИБКА"]))
        self.assertEqual((main["project"], own["project"]), ("configuration", "extension"))
        self.assertIn("error", foreign)
        self.assertIn("Расширение", unknown["error"])
        self.assertIn("нет файла", empty["error"])

    def test_object(self):
        self.serve()
        extension = self.folder / "Расширение"
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        check_forms.write(extension, "Configuration.xml", check_forms.descriptor(
            "Configuration", "Расширение", "<Catalog>Свой</Catalog>", purpose))
        check_forms.write(extension, "Catalogs/Свой.xml", check_forms.descriptor(
            "Catalog", "Свой", "", "<Owners><xr:Item>Catalog.Товары</xr:Item></Owners>"))
        self.attach("extension", extension, owner=self.ws.state["projects"][0]["id"])
        clean, own, foreign, unknown = self.ask(
            dict(fqn="Catalog.Товары", limit=1), dict(fqn="Catalog.Свой", projectName="Расширение"),
            dict(fqn="Catalog.Свой"), dict(fqn="Catalog.Товары", projectName="Нет"))
        self.assertEqual((clean["state"], clean["project"], clean["findings"]), ("checked", "configuration", []))
        self.assertEqual((own["project"], [f["code"] for f in own["findings"]]), ("extension", ["reference"]))
        self.assertEqual((own["findings"][0]["path"], own["findings"][0]["severity"]), ("Catalogs/Свой.xml", "warning"))
        self.assertIn("не найден", foreign["error"])
        self.assertIn("Расширение", unknown["error"])

    def test_electron_shutdown_is_not_an_analyzer_error(self):
        for shutdown in (True, False):
            with self.subTest(shutdown=shutdown):
                host = app.ElectronHost()
                events = Mock()
                language = bsl_service.LanguageServer(app.Dump(self.root), host, events=events)
                with patch.object(host, "send"):
                    channel = host.open("override", sys.executable)
                language.process = channel
                host.closed = shutdown
                host.finish(channel.key, reason="" if shutdown else "unexpected exit")
                language._read()
                language.close()
                if shutdown:
                    events.add.assert_not_called()
                else:
                    events.add.assert_called_once_with("error", "BSL", "unexpected exit", "")

    def test_analyzer_fails_during_check(self):
        self.serve()
        self.write("ВНИМАНИЕ")
        self.check()
        for error in (TimeoutError(), RuntimeError("BSL Analyzer closed")):
            with patch.object(bsl_service.LanguageServer, "_diagnose", side_effect=error):
                self.refused(self.check(), "failed")
        self.assertEqual(self.codes(self.check()), ["ВНИМАНИЕ"])
        # The project scan of the IDE still gets an error and leaves an open tab alone.
        scan = dict(action="checkFile", path=self.module)
        with patch.object(bsl_service.LanguageServer, "_diagnose", side_effect=TimeoutError()):
            self.assertRaises(TimeoutError, self.language.assist, dict(scan))
        self.draft("ВНИМАНИЕ")
        self.assertEqual(self.language.assist(dict(scan)), dict(open=True))

    def test_direct_opening(self):
        self.serve(self.root)
        self.write("ОШИБКА")
        before = {p for p in self.root.rglob("*") if ".metadata" not in p.parts}
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertEqual({p for p in self.root.rglob("*") if ".metadata" not in p.parts}, before)


if __name__ == "__main__":
    unittest.main()
