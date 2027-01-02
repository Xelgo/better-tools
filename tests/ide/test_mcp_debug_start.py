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
from base_sessions import SessionQuestion
import ide_settings
import mcp_proxy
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
            db.execute("INSERT INTO mcp_permissions VALUES (?, 'debugStart', 1)", (self.server.workspace_key,))

    def prepare(self, client="managed", *, window=True):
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
        ide_settings.save(self.ws, dict(bindings={}, selected=0, profiles=[profile] if client else []))
        if window:
            self.open_window()
        return profile

    def open_window(self):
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

    def connected_session(self):
        self.assertTrue(self.server.debug_launch.ready.wait(15))
        state = self.read()
        self.assertEqual(state.get("state"), "running", state)
        return self.ws.platform.debug_session

    def running(self):
        session = self.connected_session()
        self.window.wait_for_function("debugTools.connected()")
        return session

    def test_consent_binding_window_and_busy(self):
        refusal = self.ask("start", owner="a")["error"]
        self.assertIn("Разрешить агентам MCP запускать отладку", refusal)
        self.assertIn('в разделе инструментов "Отладка"', refusal)
        self.grant()
        self.assertIn("list_projects", self.ask("start", owner="a")["error"])
        self.bind()
        broken = Mock()
        broken.sendall.side_effect = OSError("closed")
        self.server.modules.windows.add(broken)
        with patch.object(workspace_mcp, "time") as clock:
            clock.monotonic.return_value = 100
            self.assertIn("Окно IDE не ответило", self.ask("start", owner="a")["error"])
            self.assertNotIn(broken, self.server.modules.windows)
            self.assertIn("повторите debug_start", self.ask("start", owner="a")["error"])
            clock.monotonic.return_value = 114
            self.assertIn("повторите debug_start", self.ask("start", owner="a")["error"])
            reconnected = Mock()
            self.server.modules.windows.add(reconnected)
            self.assertIs(self.server.modules.debug(), reconnected)
            self.server.modules.windows.remove(reconnected)
            clock.monotonic.return_value = 115
            self.assertIsNone(self.server.modules.debug())
        self.check.assert_not_called()
        with patch.object(self.ws.platform, "progress", dict(state="running", message="Обновление")):
            self.assertIn("занята", self.ask("start", owner="a")["error"])
        self.spawn.assert_not_called()

    def test_headless_matches_f5_profile_rules_and_moved_points(self):
        profile = self.prepare("ordinary", window=False)
        other = dict(profile, name="Другой", client="thin", alias="Other")
        ide_settings.save(self.ws, dict(bindings={}, selected=1, lastLaunched=0, profiles=[profile, other]))
        rules = dict(errors=False, filters=[dict(text="Ошибка", enabled=True)])
        self.assertEqual(self.post("/api/debug", op="configure", settings=rules), {})
        self.points("set", 3, condition="А > 0")
        self.points("set", 7, enabled=False)
        self.shift()
        # A second match further away must not displace the nearest one.
        with (self.root / COMMON).open("a", encoding="utf-8") as module:
            module.write("\n    Сообщить(Текст);\n")
        self.assertEqual(self.lines(), [(4, "А > 0", True), (8, "", False)])
        self.assertNotIn("warning", self.start())
        session = self.connected_session()
        self.assertIn("/RunModeOrdinaryApplication", self.spawn.call_args.args[0])
        self.assertEqual(session.alias, "Test")
        self.assertEqual(session.settings["filters"], rules["filters"])
        self.assertEqual(self.fake.points[0], [(4, "А > 0")])
        self.assertEqual([p["base"] for p in self.post_get()], [4, 8])
        self.assertEqual(self.ask("stop", **self.ticket)["state"], "ended")
        # Compare with a fresh page, before it can inherit settings from a running session.
        self.open_window()
        options = self.window.evaluate("async () => { await debugTools.pointsRead(); return debugTools.quickOptions(ideSettings.profile()); }")
        self.assertEqual(options["profile"], profile)
        self.assertEqual(options["debugSettings"], session.settings)

    def test_headless_default_client_draft_warning_and_late_window(self):
        self.prepare(None, window=False)
        self.points("set", 3)
        self.points("set", 7)
        first, missing = self.post_get()
        self.change(dict(id=first["id"], base=7), dict(id=missing["id"], base=9, code="Б10 = 1;"))
        path = self.root / COMMON
        server = self.ws.language(self.ws.dumps[self.project])
        server.versions[path.as_uri()] = (1, "// private draft\n" + path.read_text("utf-8-sig"))
        ticket = self.start()
        self.assertIn("могли остаться черновики", ticket["warning"])
        self.assertNotIn("private draft", json.dumps(ticket))
        session = self.connected_session()
        self.assertEqual(self.read()["warning"], ticket["warning"])
        self.assertEqual(self.fake.points[0], [(3, None)])
        self.assertEqual(session.settings["types"], ["ManagedClient", "ServerEmulation", "Server"])
        self.assertTrue(self.spawn.call_args.args[0][0].name.startswith("1cv8c"))
        self.assertIn("error", self.ask("stop", owner="other", operationId=ticket["operationId"]))
        self.fake.stop(3)
        stopped = self.read(waitSeconds=10)["stops"][0]
        self.shift()  # The first point moves to 4. The missing code now appears on line 3.
        self.open_window()
        self.window.wait_for_function("debugTools.connected() && $('toggleDebug').classList.contains('paused')")
        points = self.window.evaluate("async () => { await debugTools.pointsRead(); return debugTools.quickOptions().debugSettings.points; }")
        self.assertEqual([p["line"] for p in points], [3])
        self.window.evaluate("debugTools.flushed()")
        self.assertEqual([(p["line"], p["base"]) for p in self.post_get()], [(4, 3), (3, 0)])
        # Force the late window to send its list even when it matches the initial settings.
        for expected in ([], [(3, None)]):
            with self.window.expect_response(lambda r: r.url.endswith("/api/debug") and r.request.post_data_json["op"] == "points"):
                self.window.evaluate("""document.querySelector('#dbgPoints [data-point="4"] [data-enable]').click()""")
            self.assertEqual(self.fake.points[-1], expected)
        self.assertIs(self.ws.platform.debug_session, session)
        self.assertEqual(self.read()["stops"][0]["stopId"], stopped["stopId"])
        self.stream.close()
        self.assertTrue(self.released.wait(5))
        self.client.terminate.assert_called_once()
        self.window.wait_for_function("!debugTools.connected()")

    def use_separate_workspace(self):
        area = self.folder / "Workspace"
        area.mkdir()
        self.ws = self.server.workspace = app.Workspace(app.Dump(area))
        self.addCleanup(self.ws.close)
        self.server.writer = self.ws.writer
        self.server.workspace_key = root_key(self.ws.state["workspacePath"])  # Windows may give a short temporary path.
        self.ws.change(dict(op="project", revision=0, kind="configuration", path=str(self.root)))

    def test_headless_attach_outside_workspace(self):
        self.use_separate_workspace()
        self.prepare("attach", window=False)
        result = self.points("set", 3, project=self.project)
        self.assertEqual(result["line"], 3)
        self.start()
        session = self.connected_session()
        self.assertEqual(self.fake.points[0], [(3, None)])
        self.assertEqual(self.ask("stop", project=self.project, **self.ticket)["state"], "ended")
        self.assertTrue(session.done.is_set())
        self.check.assert_not_called()
        self.spawn.assert_not_called()
        self.assertIn("detachDebugUI", self.fake.log)

    def test_headless_update_requires_a_decision(self):
        self.prepare(window=False)
        self.check.return_value = "Загружено, но не применено к базе"
        self.start()
        result = self.read(waitSeconds=10)
        self.assertEqual((result["state"], result["next"], result["message"]),
                         ("updateRequired", "update_database", self.check.return_value))
        self.assertIn("confirm=true", self.ask("start", owner="adapter", skipUpdate=True)["error"])
        self.spawn.assert_not_called()
        self.start(skipUpdate=True, confirm=True)
        self.connected_session()
        self.assertIn("/RunModeManagedApplication", self.spawn.call_args.args[0])
        self.assertEqual(self.ask("stop", **self.ticket)["state"], "ended")

    def test_headless_busy_question_is_cancelled(self):
        self.prepare(window=False)
        question = SessionQuestion(self.ws.state["apps"][0]["base"], "Проверка", [], False)

        def check(folder, base, activity):
            self.ws.platform.ask_sessions(question, activity)
            return ""

        self.check.side_effect = check
        self.start()
        self.assertIn("Дождитесь завершения сеансов", self.read(waitSeconds=10)["error"])
        self.assertTrue(question.ready.is_set())
        self.assertEqual(question.answer, "cancel")
        self.spawn.assert_not_called()

    def test_headless_lock_without_session_list(self):
        self.prepare(window=False)
        self.check.side_effect = ValueError("Infobase is locked")
        self.start()
        message = self.read(waitSeconds=10)["error"]
        self.assertIn("Infobase is locked", message)
        self.assertIn("Дождитесь завершения сеансов", message)
        self.spawn.assert_not_called()

    def test_stop_during_headless_question_releases_worker(self):
        self.prepare(window=False)
        worker = self.ws.platform
        question = SessionQuestion(self.ws.state["apps"][0]["base"], "Проверка", [], True)

        def check(folder, base, activity):
            # Stop before the watcher gets a chance to see the question.
            with self.ws.guard:
                worker.question = question
                worker.progress = dict(state="question", process=activity.snapshot())
                self.server.debug_launch.stop()
            return ""

        self.check.side_effect = check
        self.start()
        self.assertEqual(self.read(waitSeconds=10)["state"], "ended")
        self.assertTrue(question.ready.is_set())
        self.assertEqual(question.answer, "cancel")
        self.spawn.assert_not_called()

    def test_headless_server_without_url_refuses_like_f5(self):
        self.prepare(window=False)
        self.ws.change(dict(op="bind", id=self.key, owner=self.project, revision=self.ws.state["revision"],
                            base=dict(kind="server", server="localhost", ref="demo", name="Server")))
        self.start()
        error = self.read(waitSeconds=10)["error"]
        self.assertIn("Укажите сервер отладки", error)
        self.open_window()
        self.start()
        self.assertEqual(self.read(waitSeconds=10)["error"], error)
        self.check.assert_not_called()
        self.spawn.assert_not_called()

    @contextmanager
    def checking(self, timeout=15):
        checking, release = threading.Event(), threading.Event()

        def check(*args):
            checking.set()
            self.assertTrue(release.wait(timeout))
            return ""

        self.check.side_effect = check
        self.start()
        try:
            self.assertTrue(checking.wait(10))
            yield
        finally:
            release.set()

    def test_headless_rechecks_permission_and_rejects_page_commands(self):
        self.prepare(window=False)
        with self.checking():
            reply = self.post("/api/debug", op="launch", operationId=self.ticket["operationId"], error="wrong window")
            self.assertIn("изменился", reply["error"])
            with workspace_mcp.settings_db(self.ws.home) as db:
                db.execute("UPDATE mcp_permissions SET allowed = 0 WHERE workspace = ?", (self.server.workspace_key,))
        self.assertIn("Разрешить агентам MCP", self.read(waitSeconds=10)["error"])
        self.spawn.assert_not_called()

    def test_window_opened_during_check_must_check_drafts(self):
        self.prepare(window=False)
        with self.checking(timeout=40):
            self.open_window()
            debug.open_module(self.window, COMMON)
            self.window.evaluate("editor.setValue(editor.getValue() + '\\n// draft')")
            self.window.wait_for_function("active.dirty")
        self.assertIn("Повторите debug_start", self.read(waitSeconds=10)["error"])
        self.start()
        self.assertIn("несохранённые", self.read(waitSeconds=10)["error"])
        self.check.assert_called_once()
        self.spawn.assert_not_called()

    def test_window_disconnected_during_check(self):
        self.prepare(window=False)
        with self.checking():
            connection = Mock()
            with patch.object(workspace_mcp, "select"):
                self.server.modules.listen(connection)
        self.assertIn("Повторите debug_start", self.read(waitSeconds=10)["error"])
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
        self.start(skipUpdate=True, confirm=True)
        self.running()
        self.assertEqual(self.read()["updateSkipped"], self.check.return_value)
        self.assertEqual(self.ask("stop", **self.ticket)["state"], "ended")

    def test_skip_update_requires_consent_and_keeps_drafts(self):
        self.prepare()
        self.check.return_value = "Исходники изменились"
        self.assertIn("confirm=true", self.ask("start", owner="adapter", skipUpdate=True)["error"])
        self.spawn.assert_not_called()
        debug.open_module(self.window, COMMON)
        self.window.evaluate("editor.setValue(editor.getValue() + '\\n// draft')")
        self.window.wait_for_function("active.dirty")
        self.start(skipUpdate=True, confirm=True)
        self.running()
        self.check.assert_called_once()
        self.spawn.assert_called_once()
        self.assertTrue(self.window.evaluate("active.dirty && editor.getValue().endsWith('// draft')"))
        self.assertFalse(self.window.locator("#wsDialog").is_visible())
        self.ask("stop", **self.ticket)

    def test_start_refreshes_stale_progress_and_waits_for_points(self):
        self.prepare()
        self.window.evaluate("""() => {
            const start = window.launchAgentDebug;
            window.launchAgentDebug = request => {
                projects.progress({state: "running", applicationId: request.app.id, message: "Обновление"});
                return start(request);
            };
            const read = debugTools.pointsRead;
            debugTools.pointsRead = async () => {
                window.waitingForPoints = true;
                await new Promise(resolve => { window.releasePoints = resolve; });
                await read();
            };
        }""")
        self.assertTrue(self.window.evaluate("debugTools.syncPoints({revision: debugTools.pointsSeen()}) === undefined"))
        self.start()
        self.window.wait_for_function("window.waitingForPoints")
        self.spawn.assert_not_called()
        self.window.evaluate("releasePoints()")
        self.running()
        self.ask("stop", **self.ticket)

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
        with self.checking():
            with self.ws.guard:
                self.assertEqual(self.server.debug_launch.result["state"], "checking")
            self.assertEqual(self.read()["state"], "checking")
            with workspace_mcp.settings_db(self.ws.home) as db:
                db.execute("UPDATE mcp_permissions SET allowed = 0 WHERE workspace = ?", (self.server.workspace_key,))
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

    def test_reload_and_loss_of_window_keep_session_until_service_shutdown(self):
        self.prepare()
        self.start()
        session = self.running()
        launch = self.server.debug_launch
        self.fake.stop(3)
        stop = self.read(waitSeconds=5)["stops"][0]["stopId"]
        self.window.reload()
        self.window.wait_for_function("debugTools.connected() && $('toggleDebug').classList.contains('paused')")
        self.assertIs(self.ws.platform.debug_session, session)
        self.assertEqual(self.read()["stops"][0]["stopId"], stop)
        self.window.close()
        # Observe a complete pass of the owner watcher with no event stream.
        absent, checked = threading.Event(), threading.Event()
        wait = launch.done.wait

        def watching(timeout=None):
            if not self.server.modules.windows:
                if absent.is_set():
                    checked.set()
                absent.set()
            return wait(timeout)

        with patch.object(launch.done, "wait", watching):
            self.assertTrue(checked.wait(5))
        self.assertEqual(self.read()["state"], "stopped")
        self.client.terminate.assert_not_called()
        app.stop_processes(self.ws, launch)
        self.assertTrue(self.released.is_set())
        self.client.terminate.assert_called_once()

    def test_stop_releases_workspace_guard(self):
        profile = self.prepare()
        self.start()
        self.running()
        entered, release = threading.Event(), threading.Event()

        def terminate():
            entered.set()
            self.assertTrue(release.wait(10))
            self.client.poll.return_value = 0

        self.client.terminate.side_effect = terminate
        with ThreadPoolExecutor() as pool:
            stopping = pool.submit(self.ask, "stop", **self.ticket)
            try:
                self.assertTrue(entered.wait(5))
                f5 = pool.submit(self.ws.change, dict(op="run", id=self.key, command="debug", profile=profile,
                                                      revision=self.ws.state["revision"]))
                with self.assertRaisesRegex(ValueError, "отключите активный отладчик"):
                    f5.result(timeout=5)
                self.assertFalse(pool.submit(self.ws.busy).result(timeout=5))
                rival = pool.submit(self.ask, "start", owner="other")
                self.assertIn("завершается", rival.result(timeout=5)["error"])
            finally:
                release.set()
            self.assertEqual(stopping.result(timeout=5)["state"], "ended")
        self.client.terminate.assert_called_once()

    def test_failed_stop_allows_restart_after_manual_close(self):
        self.prepare()
        self.start()
        self.running()
        self.client.terminate.side_effect = OSError("denied")
        try:
            reply = self.ask("stop", **self.ticket)
            self.assertTrue(self.server.debug_launch.done.is_set())
            self.assertEqual(reply["state"], "error")
            self.assertIn("Закройте его вручную", reply["error"])
            self.assertEqual(self.read()["error"], reply["error"])
            self.assertEqual(self.ask("start", owner="other")["error"], reply["error"])
            self.spawn.assert_called_once()
        finally:
            self.client.poll.return_value = 0
        self.assertTrue(self.released.wait(5))
        self.window.wait_for_function("!debugTools.connected()")
        self.client.poll.return_value = None
        self.client.terminate.side_effect = lambda: setattr(self.client.poll, "return_value", 0)
        self.start()
        self.running()
        self.assertEqual(self.ask("stop", **self.ticket)["state"], "ended")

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

    def wait_for_new_event(self, session, send):
        entered = threading.Event()
        wait = session.calculated.wait

        def waiting(timeout=None):
            entered.set()
            return wait(timeout)

        with patch.object(session.calculated, "wait", waiting), ThreadPoolExecutor() as pool:
            result = pool.submit(self.ask, "read", owner="first", waitSeconds=20)
            try:
                self.assertTrue(entered.wait(5))
                self.assertFalse(result.done())
            finally:
                send()
            return result.result(timeout=5)

    def test_repeat_exception_is_new_for_each_reader(self):
        self.debug()
        event = (f"<result><cmdID>rteOnBPConditionProcessing</cmdID><targetID>{TARGET}</targetID>"
                 "<errorInfo><descr>Ошибка условия</descr></errorInfo></result>")
        self.fake.events.put(event)
        for owner in ("first", "second"):
            self.assertEqual(self.ask("read", owner=owner, waitSeconds=5)["error"], "Ошибка условия")
        self.assertEqual(self.post("/api/debug", op="state")["error"], "Ошибка условия")
        again = self.wait_for_new_event(self.session1c, lambda: self.fake.events.put(event))
        self.assertEqual(again["error"], "Ошибка условия")
        self.assertEqual(self.ask("read", owner="second")["error"], "Ошибка условия")
        stopped = self.wait_for_new_event(self.session1c, lambda: self.fake.stop(3))
        self.assertEqual(stopped["stops"][0]["line"], 3)
        self.assertNotIn("error", stopped)

    def test_persistent_server_error_does_not_wake_reader_twice(self):
        self.debug()
        session = self.session1c
        with patch.object(session, "discover", side_effect=ValueError("Нет ответа")):
            self.post("/api/debug", op="configure", session=session.http.uid,
                      settings=dict(types=["Server"], users=[], errors=False, filters=[]))
            self.assertEqual(self.ask("read", owner="first", waitSeconds=10)["error"], "Нет ответа")
            self.assertEqual(self.ask("read", owner="first")["error"], "Нет ответа")
            stopped = self.wait_for_new_event(session, lambda: self.fake.stop(7))
            self.assertEqual(stopped["stops"][0]["line"], 7)
            self.assertEqual(stopped["error"], "Нет ответа")

    def test_listener_error_until_next_successful_ping(self):
        self.debug()
        session = self.session1c
        send, recover = session.http.send, threading.Event()

        def interrupt(command, *args, **kwargs):
            if command == "pingDebugUIParams" and not recover.is_set():
                raise ValueError("Нет связи")
            return send(command, *args, **kwargs)

        with patch.object(session.http, "send", interrupt):
            self.assertEqual(self.ask("read", owner="first", waitSeconds=10)["error"], "Нет связи")
            self.assertEqual(self.ask("read", owner="first")["error"], "Нет связи")
            recover.set()
            self.fake.stop(3)
            stopped = self.ask("read", owner="first", waitSeconds=10)
            self.assertEqual(stopped["stops"][0]["line"], 3)
            self.assertNotIn("error", stopped)

    def test_attach_and_listener_error_outside_workspace(self):
        self.use_separate_workspace()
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
    def test_proxy_does_not_register_owner_tools(self):
        with patch.object(mcp_proxy.Connection, "start_adapter"), patch.object(mcp_proxy.Connection, "run", lambda c: None):
            proxy = mcp_proxy.Connection(dict(address="https://localhost", token="0" * 64, full=True), self.server)
        script = debug.TOOLS.replace(
            "globalThis.tools", "process.argv.splice(4, 1, ...JSON.parse(process.argv[4]).flags); globalThis.tools")
        script = script.replace("const answers = []", "const answers = [[...tools.keys()]]")
        calls = [("debug_read", dict(projectName=self.name)),
                 ("debug_control", dict(projectName=self.name, action="over", stopId="x"))]
        names, read, step = self.node(script, dict(calls=calls, zod=debug.ZOD.as_uri(), flags=proxy.command[4:]))
        self.assertIn("debug_read", names)
        self.assertNotIn("debug_start", names)
        self.assertNotIn("debug_stop", names)
        self.assertIn("F5", read["next"])
        self.assertNotIn("debug_start", read["next"])
        self.assertEqual(step["error"], read["next"])

    @unittest.skipUnless(shutil.which("node") and debug.ZOD.exists(), "The tools need Node.js and zod")
    def test_stdio_adapter(self):
        self.prepare()
        script = debug.TOOLS.replace("const parsed =", """
          if (args.operationId === "first") args.operationId = answers[0].operationId;
          const parsed =""")
        name = dict(projectName=self.name)
        operation = dict(name, operationId="first")
        self.spawn.side_effect = lambda *args, **kwargs: (self.fake.stop(3), self.client)[1]
        self.check.return_value = "Исходники изменились"
        calls = [("debug_start", dict(name, skipUpdate=True, confirm=True)),
                 ("debug_read", dict(operation, waitSeconds=15)), ("debug_stop", operation)]
        start, read, stop = self.node(script, dict(calls=calls, zod=debug.ZOD.as_uri()))
        self.assertEqual(start["operationId"], read["operationId"])
        self.assertEqual(read["stops"][0]["line"], 3)
        self.assertEqual(stop["state"], "ended")
        self.client.terminate.assert_called_once()
