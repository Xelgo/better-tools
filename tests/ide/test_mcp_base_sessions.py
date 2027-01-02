"""MCP and the session dialog resume the same waiting apply step."""

import json
from threading import Event
from unittest.mock import Mock, patch
from uuid import uuid4

from test_mcp_modules import McpArea
from test_snapshot_owner import Base
from check_forms import descriptor, write
from infobase_sync import Update
from platform_execution import DesignerBatch, IbsrvAgent
from process_log import PlatformFailure
from workspace_mcp import settings_db


SETTING = "Разрешить агентам MCP завершать сеансы при обновлении базы"
ROW = "компьютер: А, сеанс: 7, начат: 12:30, приложение: Тонкий клиент, пользователь: Ирина"


class BaseSessions(McpArea):
    def setUp(self):
        self.enterContext(patch("projects.connections", return_value=[]))
        super().setUp()
        root = self.folder / "Учёт"
        write(root, "Configuration.xml", descriptor("Configuration", root.name, ""))
        self.owner = self.attach("configuration", root)
        self.platform = self.ws.platform
        self.finished, self.waiting = Event(), Event()
        self.platform.on_finish = self.finished.set
        self.platform.before_update = Mock()
        self.enterContext(patch.object(self.platform, "version_folder", return_value=self.folder / "8.3.23.1000"))
        self.enterContext(patch.object(Update, "before", return_value=None))
        self.enterContext(patch.object(Update, "after"))
        self.checkpoint = self.enterContext(patch.object(Update, "checkpoint", return_value="same"))

        def prepare(update, *args, **kwargs):
            update.apply_steps[0] = ""
            return [("Применение", ["/UpdateDBCfg"])]

        self.enterContext(patch.object(Update, "prepare", prepare))
        self.db = Base({})
        self.failure = PlatformFailure("Занято", "Активны сеансы:\n" + ROW)

        def busy(flags, activity):
            if len(self.db.applies) == 1:
                raise self.failure

        self.db.on_apply = busy
        self.enterContext(patch.object(DesignerBatch, "run", lambda _, *args: self.db.run(*args)))
        ask = self.platform.ask_sessions

        def question(item, activity):
            wait = item.ready.wait

            def waiting():
                self.waiting.set()
                return wait()

            with patch.object(item.ready, "wait", waiting):
                return ask(item, activity)

        self.enterContext(patch.object(self.platform, "ask_sessions", question))

    def grant(self, value=True, *, key=None, action="terminateSessions"):
        with settings_db(self.ws.home) as db:
            db.execute("INSERT OR REPLACE INTO mcp_permissions VALUES (?, ?, ?)", (key or self.key, action, value))

    def bind(self, server):
        if server:
            base = dict(kind="server", server="localhost", ref="Example")
        else:
            folder = self.folder / "db"
            folder.mkdir()
            (folder / "1Cv8.1CD").touch()
            base = dict(kind="file", folder=str(folder))
        self.ws.change(dict(op="bind", owner=self.owner, revision=self.ws.state["revision"], base=dict(base, name="База")))
        return self.ws.state["apps"][0]["base"]

    def start(self, *, error=False):
        job = self.ask("update_database", "Учёт", confirm=True, waitSeconds=0)
        self.operation = job["operationId"]
        self.assertTrue((self.finished if error else self.waiting).wait(10), self.platform.progress)
        result = self.status()
        if error:
            return json.loads(result["error"])
        self.assertEqual(result["state"], "question", result)
        self.token = result["reviewToken"]
        self.assertEqual(result["reason"], "activeSessions")
        self.platform.before_update.assert_not_called()
        return result

    def status(self):
        return self.ask("get_database_update", "Учёт", operationId=self.operation, waitSeconds=0)

    def resolve(self, decision, token=None):
        return self.ask("resolve_database_update", "Учёт", operationId=self.operation,
                        reviewToken=token or self.token, decision=decision, waitSeconds=0)

    def finish(self, decision, state="done"):
        reply = self.resolve(decision)
        self.assertEqual(reply["state"], "running", reply)
        self.assertTrue(self.finished.wait(10))
        result = self.status()
        if state == "error":
            result = json.loads(result["error"])
        self.assertEqual(result["state"], state, result)
        return result

    def test_file_only_retries_even_with_permission(self):
        self.bind(False)
        self.grant()
        job = self.start()
        self.assertEqual(job["sessions"], dict(rows=[ROW], canTerminate=False))
        self.assertIn("decision=retry", job["next"])
        self.assertIn("доступное действие", self.resolve("terminate")["error"])
        self.finish("retry")
        self.assertEqual(self.db.applies, [["/UpdateDBCfg"], ["/UpdateDBCfg"]])
        self.checkpoint.assert_not_called()

    def test_permission_is_current_and_specific_to_workspace_and_action(self):
        base = self.bind(True)
        self.grant(key="other")
        self.grant(action="debugStart")
        job = self.start()
        self.assertEqual(job["sessions"], dict(rows=[ROW], canTerminate=True, allowed=False, scope="base"))
        self.assertIn(SETTING, job["next"])
        self.assertIn(SETTING, self.resolve("terminate")["error"])
        self.grant()
        ready = self.status()
        self.assertIn("decision=terminate", ready["next"])
        self.assertIn("другого агента", ready["warning"])
        self.assertIn("Конфигуратор", ready["warning"])
        self.assertIn("устарел", self.resolve("terminate", "old")["error"])
        self.grant(False)
        self.assertIn(SETTING, self.resolve("terminate")["error"])
        self.grant()
        debug = Mock(base=base, mcp_owned=True)
        debug.can_terminate.return_value = False
        debug.agent = None
        debug.active.return_value = True
        with patch.object(self.platform, "debug_session", debug):
            self.assertIn("debug_stop", self.resolve("terminate")["error"])
            debug.base = dict(base, ref="Other")
            self.finish("terminate")
        debug.terminate_for_update.assert_not_called()
        self.assertEqual(self.db.applies, [["/UpdateDBCfg"], ["/UpdateDBCfg", "-SessionTerminate", "force"]])
        self.assertEqual(self.checkpoint.call_count, 2)

    def test_changed_checkpoint_stops_force(self):
        self.bind(True)
        self.grant()
        self.checkpoint.side_effect = ["before", "after"]
        self.start()
        self.assertIn("изменились", self.finish("terminate", "error")["message"])
        self.assertEqual(self.db.applies, [["/UpdateDBCfg"]])

    def test_empty_report_allows_cancel(self):
        self.bind(False)
        self.failure = PlatformFailure("Занято", "Active sessions:")
        self.assertEqual(self.start()["sessions"], dict(rows=[], canTerminate=False))
        self.finish("cancel", "cancelled")
        self.assertEqual(self.db.applies, [["/UpdateDBCfg"]])

    def test_cluster_designer_blocks_force_and_filters_other_base(self):
        self.bind(True)
        self.grant()
        self.failure = PlatformFailure("Занято", "exclusive lock")
        cluster, db, other = (str(uuid4()) for _ in range(3))
        rows = (f"session : 1\ninfobase : {other}\nuser-name : Other\n\n"
                f"session : 2\ninfobase : {db}\nuser-name : Tester\napp-id : Designer\nhost : A\nstarted-at : 12:00")
        with patch("base_sessions.rac", side_effect=[f"cluster : {cluster}\nport : 1541",
                                                    f"infobase : {db}\nname : Example", rows]) as rac:
            job = self.start(error=True)
        self.assertIn("--infobase=" + db, rac.call_args.args)
        self.assertEqual(job["sessions"], dict(rows=["Tester · Designer · A · 12:00 · № 2"], canTerminate=False))
        self.assertNotIn("reviewToken", job)
        self.assertIn("Конфигуратор", job["next"])
        self.assertIn("update_database", job["next"])
        self.checkpoint.assert_not_called()

    def test_designer_report_hides_password(self):
        base = self.bind(False)
        base.update(user="Tester", protectedPassword="saved")
        line = "session: 3, application: Designer, user: Tester, host: A"
        self.failure = PlatformFailure("locked for designing test-secret", line + ", password: test-secret")
        with patch("client_auth.password_bytes", return_value=b"test-secret"):
            job = self.start(error=True)
        self.assertNotIn("test-secret", str(job))
        self.assertNotIn("test-secret", str(self.platform.progress))
        self.assertNotIn("test-secret", str(self.ws.events.read(0)))
        self.assertIn(line, job["sessions"]["rows"][0])
        self.assertFalse(job["sessions"]["canTerminate"])

    def test_ibsrv_cannot_end_a_background_job(self):
        base = self.bind(False)
        self.grant()
        agent = Mock(base=base, label="Агент ibsrv")
        agent.execute.side_effect = PlatformFailure("Отмена", "", reason="cancel")
        with (patch("platform1c.current_execution", return_value=IbsrvAgent(agent)),
              patch("base_sessions.autonomous_session_command",
                    return_value="session: 7\napp-id: BackgroundJob") as command):
            job = self.start(error=True)
        self.assertEqual(job["sessions"], dict(rows=["BackgroundJob · № 7"], canTerminate=False))
        self.assertEqual(command.call_args.args, (agent, "list"))
        command.assert_called_once()

    def test_ibsrv_only_ends_surviving_listed_http_client(self):
        base = self.bind(False)
        self.grant()
        agent = Mock(base=base, label="Агент ibsrv")
        agent.execute.side_effect = [PlatformFailure("Занято", "", reason="cancel"), ""]
        gone, existing, new = (str(uuid4()) for _ in range(3))

        def rows(first, last):
            return (f"session : {first}\napp-id : 1CV8C\n\nsession : {last}\napp-id : WebClient\n\n"
                    f"session : {uuid4()}\napp-id : Designer")

        with (patch("platform1c.current_execution", return_value=IbsrvAgent(agent)),
              patch("base_sessions.autonomous_session_command",
                    side_effect=[rows(gone, existing), rows(existing, new), ""]) as command):
            sessions = self.start()["sessions"]
            self.assertEqual(sessions, dict(rows=["1CV8C · № " + gone, "WebClient · № " + existing],
                                            canTerminate=True, scope="listed", allowed=True))
            self.finish("terminate")
        self.assertEqual([call.args for call in command.call_args_list],
                         [(agent, "list"), (agent, "list"), (agent, "terminate", "--session=" + existing)])
        self.assertEqual([call.args for call in agent.execute.call_args_list], [(["/UpdateDBCfg"],)] * 2)
