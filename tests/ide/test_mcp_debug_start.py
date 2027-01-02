"""An MCP launch goes through the actual F5 page and the same fake HTTP debugger as manual sessions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import shutil
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen

import test_mcp_debug as debug
from test_mcp_debug import COMMON, TARGET, app, root_key
import ide_settings
import workspace_mcp


class Launch(debug.Debugger):
    page = debug.Window.page
    node = debug.Agent.node

    def setUp(self):
        super().setUp()
        self.enterContext(patch("platform1c.Platform.version_folder", return_value=self.folder))
        self.enterContext(patch("platform1c.available", return_value=True))
        self.check = self.enterContext(patch("infobase_sync.Update.debug_status", return_value=""))
        self.client = Mock()
        self.client.poll.return_value = None
        self.client.terminate.side_effect = lambda: setattr(self.client.poll, "return_value", 0)
        self.spawn = self.enterContext(patch("client_auth.spawn", return_value=self.client))
        self.released = threading.Event()

    def bind(self, name="База"):
        folder = self.folder / name
        folder.mkdir()
        (folder / "1Cv8.1CD").touch()
        self.ws.change(dict(op="bind", revision=self.ws.state["revision"], owner=self.project,
                            base=dict(kind="file", name=name, folder=str(folder))))
        return self.ws.state["apps"][-1]["id"]

    def grant(self):
        self.project = self.ws.state["projects"][0]["id"]
        with workspace_mcp.settings_db(self.ws.home) as db:
            db.execute("INSERT INTO mcp_permissions VALUES (?, 'debugStart')", (self.server.workspace_key,))

    def prepare(self, client="managed"):
        self.grant()
        self.key = self.bind()
        address = self.fake_server()

        @contextmanager
        def local(folder):
            try:
                yield address
            finally:
                self.released.set()

        self.enterContext(patch.object(self.ws.platform, "local_debug_server", local))
        profile = dict(name="Проба", client=client, auth="application", user="", parameter="",
                       url=address if client == "attach" else "", alias="Test")
        ide_settings.save(self.ws, dict(bindings={}, selected=0, profiles=[profile]))
        self.window = self.page()
        self.window.wait_for_function("() => debugTools.pointsSeen() !== '' && $('mcpStatus').dataset.state === 'ready'")

    def start(self, **options):
        body = dict(op="agent", action="start", project=self.project, owner="adapter", **options)
        request = Request(self.url + "/api/debug", json.dumps(body).encode(),
                          {"Content-Type": "application/json", "X-1C-Editor": "1", "Origin": self.url,
                           "X-Better-Tools-Workspace": self.server.workspace_key})
        self.stream = self.enterContext(urlopen(request, timeout=20))
        ticket = json.loads(self.stream.readline())
        self.ticket = dict(owner="adapter", operationId=ticket["operationId"])
        self.assertEqual(ticket["next"], "debug_read")
        return ticket

    def read(self, **args):
        return self.ask("read", project=self.project, **self.ticket, **args)

    def running(self):
        self.assertTrue(self.server.debug_launch.ready.wait(15))
        state = self.read()
        self.assertEqual(state.get("state"), "running", state)
        self.window.wait_for_function("debugTools.connected()")
        return self.ws.platform.debug_session

    def test_consent_binding_window_and_busy(self):
        self.assertIn("Разрешить агентам MCP запускать отладку", self.ask("start", owner="a")["error"])
        self.grant()
        self.assertIn("list_projects", self.ask("start", owner="a")["error"])
        self.bind()
        self.assertIn("Откройте рабочую область", self.ask("start", owner="a")["error"])
        with patch.object(self.ws.platform, "progress", dict(state="running", message="Обновление")):
            self.assertIn("занята", self.ask("start", owner="a")["error"])
        self.spawn.assert_not_called()

    def test_manual_session_is_never_replaced_or_terminated(self):
        self.grant()
        self.bind()
        self.debug()
        self.session1c.client = self.client
        self.session1c.base = self.ws.state["apps"][0]["base"]
        self.assertIn("debug_read", self.ask("start", owner="a")["error"])
        self.assertIn("error", self.ask("stop", owner="a", operationId=self.session1c.http.uid, confirm=True))
        with self.assertRaisesRegex(ValueError, "debug_stop"):
            self.ws.change(dict(op="databaseUpdate", action="start", projectName=self.name, confirm=True))
        self.assertTrue(self.session1c.active())
        self.client.terminate.assert_not_called()
        self.spawn.assert_not_called()

    def test_breakpoint_stack_variables_continue_and_stop(self):
        self.prepare()
        self.points("set", 3)
        self.assertEqual(self.start()["applicationId"], self.key)
        session = self.running()
        self.check.assert_called_once()
        self.assertIn("/RunModeManagedApplication", self.spawn.call_args.args[0])
        self.assertNotIn("/P", self.spawn.call_args.args[0])
        self.assertEqual(session.alias, "Test")
        self.assertIn("Client", session.settings["types"])
        self.assertIn((3, None), self.fake.points[0])
        self.assertIn("debug_read", self.ask("start", owner="adapter")["error"])
        self.assertIn("error", self.ask("stop", owner="other", operationId=self.ticket["operationId"]))
        self.assertIn("debug_stop", self.ask("control", do="disconnect", confirm=True)["error"])
        self.client.terminate.assert_not_called()
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.read, waitSeconds=30)
            self.fake.stop(3, 7)
            result = waiting.result(timeout=5)
        self.assertEqual(result["state"], "stopped")
        stop = result["stops"][0]["stopId"]
        self.assertEqual([row["line"] for row in self.read(stopId=stop)["stack"]], [3, 7])
        self.assertEqual(self.read(stopId=stop, frame=0)["variables"][0]["value"], "Заказ 1")
        self.assertEqual(self.ask("control", do="continue", stopId=stop, waitSeconds=0)["stops"], [])
        self.assertEqual(self.ask("stop", **self.ticket)["state"], "ended")
        self.client.terminate.assert_called_once()
        self.assertTrue(self.released.is_set())
        self.assertIn("detachDebugUI", self.fake.log)
        self.window.wait_for_function("!debugTools.connected()")

    def test_check_requires_update(self):
        self.prepare()
        self.check.return_value = "Исходники изменились"
        self.start()
        reply = self.read(waitSeconds=15)
        self.assertEqual((reply["state"], reply["next"], reply["message"]),
                         ("updateRequired", "update_database", self.check.return_value))
        self.spawn.assert_not_called()

    def test_unsaved_tab_blocks_launch_without_a_dialog(self):
        self.prepare()
        debug.open_module(self.window, COMMON)
        self.window.evaluate("editor.setValue(editor.getValue() + '\\n// draft')")
        self.window.wait_for_function("active.dirty")
        self.start()
        self.assertIn("несохранённые", self.read(waitSeconds=15)["error"])
        self.assertFalse(self.window.locator("#wsDialog").is_visible())
        self.check.assert_not_called()
        self.spawn.assert_not_called()

    def test_error_of_1c(self):
        self.prepare()
        self.check.side_effect = ValueError("Ошибка проверки 1С")
        self.start()
        self.assertIn("Ошибка проверки 1С", self.read(waitSeconds=15)["error"])
        self.spawn.assert_not_called()

    def test_revoked_while_checking(self):
        self.prepare()
        checking, release = threading.Event(), threading.Event()

        def check(*args):
            checking.set()
            self.assertTrue(release.wait(15))
            return ""

        self.check.side_effect = check
        self.start()
        try:
            self.assertTrue(checking.wait(10))
            with self.ws.guard:
                self.assertEqual(self.server.debug_launch.result["state"], "checking")
            self.assertEqual(self.read()["state"], "checking")
            with workspace_mcp.settings_db(self.ws.home) as db:
                db.execute("DELETE FROM mcp_permissions WHERE workspace = ?", (self.server.workspace_key,))
        finally:
            release.set()
        self.assertIn("Разрешить агентам MCP запускать отладку", self.read(waitSeconds=15)["error"])
        self.spawn.assert_not_called()

    def test_failed_spawn_releases_server_and_redacts_diagnostic(self):
        self.prepare()
        self.ws.state["apps"][0]["base"].update(user="Test", protectedPassword="stub")
        self.spawn.side_effect = ValueError("Ошибка входа · dummy-value")
        with patch("client_auth.password_bytes", return_value=b"dummy-value"):
            self.start()
            result = self.read(waitSeconds=15)
        self.assertIn("Ошибка входа", result["error"])
        self.assertNotIn("dummy-value", json.dumps(result))
        self.assertTrue(self.released.is_set())

    def test_window_closed(self):
        self.prepare()
        self.start()
        self.running()
        self.window.close()
        self.assertTrue(self.released.wait(5))
        self.client.terminate.assert_called_once()

    def test_client_gone(self):
        self.prepare()
        self.start()
        self.running()
        self.client.poll.return_value = 0
        self.assertTrue(self.released.wait(5))
        self.assertEqual(self.read(waitSeconds=30)["state"], "ended")
        self.client.terminate.assert_not_called()

    def test_adapter_gone(self):
        self.prepare()
        self.start()
        self.running()
        self.stream.close()
        self.assertTrue(self.released.wait(5))
        self.client.terminate.assert_called_once()

    def test_attach_and_listener_error_outside_workspace(self):
        area = self.folder / "Workspace"
        area.mkdir()
        self.ws = self.server.workspace = app.Workspace(app.Dump(area))
        self.addCleanup(self.ws.close)
        self.server.writer = self.ws.writer
        self.server.workspace_key = root_key(area)
        self.ws.change(dict(op="project", revision=0, kind="configuration", path=str(self.root)))
        self.prepare("attach")
        self.start()
        session = self.running()
        self.check.assert_not_called()
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.read, waitSeconds=30)
            self.fake.events.put(f"<result><cmdID>rteProcessing</cmdID><targetID>{TARGET}</targetID>"
                                 "<errorInfo><descr>Ошибка 1С</descr></errorInfo></result>")
            self.assertEqual(waiting.result(timeout=5)["error"], "Ошибка 1С")
        self.ask("stop", project=self.project, **self.ticket)
        self.assertTrue(session.done.is_set())
        self.assertIn("detachDebugUI", self.fake.log)
        self.spawn.assert_not_called()

    @unittest.skipUnless(shutil.which("node") and debug.ZOD.exists(), "The tools need Node.js and zod")
    def test_stdio_adapter(self):
        self.prepare()
        script = debug.TOOLS.replace("const parsed =", """
          if (args.operationId === "first") args.operationId = answers[0].operationId;
          const parsed =""")
        name = dict(projectName=self.name)
        operation = dict(name, operationId="first")
        self.spawn.side_effect = lambda *args, **kwargs: (self.fake.stop(3), self.client)[1]
        calls = [("debug_start", name), ("debug_read", dict(operation, waitSeconds=15)), ("debug_stop", operation)]
        start, read, stop = self.node(script, dict(calls=calls, zod=debug.ZOD.as_uri()))
        self.assertEqual(start["operationId"], read["operationId"])
        self.assertEqual(read["stops"][0]["line"], 3)
        self.assertEqual(stop["state"], "ended")
        self.client.terminate.assert_called_once()
