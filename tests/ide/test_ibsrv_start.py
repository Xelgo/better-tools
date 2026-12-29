"""The standalone server reports readiness, a missing Java and the reason of a refused update."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from infobase_sync import Update
from platform1c import Platform
from platform_execution import IbsrvAgent
from platform_session import PlatformSession, java_environment
from process_log import PlatformFailure, ProcessLog
from storage import runtime, workspace_scope

READY = "1C:Enterprise 8.5 (x86-64)  (8.5.1.1664) Stand-alone Server ready."
NO_JAVA = ("[FATAL] [/builder/animal/uv/process.cpp:116]: Unable to start process: /tmp/-Dconsole=none. "
           "Error -2: No such file or directory")


class IbsrvStart(unittest.TestCase):
    def wait(self, line):
        """The server keeps running after the line, as the real one does."""
        script = "import sys, time; print(sys.argv[1], flush=True); time.sleep(50)"
        process = subprocess.Popen([sys.executable, "-c", script, line], stdout=subprocess.PIPE)
        try:
            started = monotonic()
            PlatformSession.wait_autonomous_ready(process)
        finally:
            process.kill()
            process.wait()
            self.assertLess(monotonic() - started, 20)

    def test_ready(self):
        self.wait(READY)

    def test_missing_java_is_named_at_once(self):
        with self.assertRaisesRegex(OSError, "Java.*JAVA_HOME"):
            self.wait(NO_JAVA)

    def test_java_home(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "jvm"
            java = home / "bin/java"
            java.parent.mkdir(parents=True)
            java.touch()
            with patch("platform_session.shutil.which", return_value=str(java)):
                with patch.dict(os.environ, {"JAVA_HOME": ""}):
                    self.assertIsNone(java_environment(), "a stub without the library is not Java")
                    (home / "lib").mkdir()
                    (home / "lib/modules").touch()
                    env = java_environment()
                    self.assertEqual(env["JAVA_HOME"], str(home))
                    self.assertEqual(env.get("PATH"), os.environ.get("PATH"))
                with patch.dict(os.environ, {"JAVA_HOME": "/own/java"}):
                    self.assertIsNone(java_environment(), "the user's own choice stays")
            with patch("platform_session.shutil.which", return_value=None), patch.dict(os.environ, {"JAVA_HOME": ""}):
                self.assertIsNone(java_environment())

    def test_answer_of_1c_stays_when_sessions_are_unknown(self):
        answer = "Обновление конфигурации базы данных отменено"

        def run(*args):
            raise PlatformFailure(answer, answer, reason="canceled")

        session = SimpleNamespace(alive=lambda: True, folder=Path("1c"), root=Path("base"), base={}, label="ibsrv",
                                  process=SimpleNamespace(pid=1))
        execution = SimpleNamespace(session=session, ibcmd=True, ibsrv=True, run=run)
        activity = ProcessLog(lambda data: None, "Обновление", 1)
        refused = subprocess.CompletedProcess([], 1, b"Session list is closed", b"")
        with (patch("platform1c.current_execution", return_value=execution),
              patch("base_sessions.reader_processes.run_batch", return_value=refused),
              self.assertRaises(ValueError) as failed):
            Platform(RLock())._plan_step(Path("1c"), {"kind": "file"}, [], "Применение", ["config", "apply"], object(), activity)
        first, second = str(failed.exception).splitlines()
        self.assertEqual(first, answer)
        self.assertRegex(second, "^Список сеансов недоступен.*Session list is closed")
        self.assertEqual([step["state"] for step in activity.steps], ["question", "error"])


class IbsrvApply(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(folder))))
        self.pending = runtime(folder) / "sync" / "base.apply"
        self.pending.parent.mkdir(parents=True)
        self.platform = Platform(versions={})
        self.activity = ProcessLog(lambda data: None, "Обновление", 2)
        self.wait = self.enterContext(patch.object(self.activity.control.stopped, "wait"))
        self.ask = self.enterContext(patch.object(self.platform, "ask_sessions", return_value="cancel"))
        session = Mock(label="ibsrv", base={}, folder=folder, root=folder)
        self.execute = session.execute
        self.enterContext(patch("platform1c.current_execution", return_value=IbsrvAgent(session)))
        self.alone = subprocess.CompletedProcess([], 0, b"session: 1\napp-id: Designer", b"")
        self.client = subprocess.CompletedProcess([], 0, b"session: 11111111-1111-1111-1111-111111111111\napp-id: WebClient", b"")
        self.sessions = self.enterContext(patch("reader_processes.run_batch", return_value=self.alone))
        self.cancel = PlatformFailure("Обновление конфигурации базы данных отменено", "", reason="canceled")
        self.load = ["/LoadConfigFromFiles", folder]
        self.apply = ["/UpdateDBCfg"]

    def update(self, *answers, name=""):
        update = Mock(connection=None, check_only=False, projects={}, apply_steps={1: name})
        update.before.return_value = None
        update.loaded.side_effect = lambda target: self.pending.touch()
        update.pending_file.return_value = self.pending
        update.pending_marks = {}
        update.applied.side_effect = lambda target: Update.applied(update, target)
        update.prepare.return_value = [("Загрузка", self.load), ("Применение", self.apply)]
        self.execute.side_effect = answers
        self.platform.execute(Path("1c"), dict(kind="file", name="База"), [], [], update, activity=self.activity)
        return self.platform.progress

    def test_success_needs_no_wait_or_session_list(self):
        self.assertEqual(self.update("", "")["state"], "done")
        self.wait.assert_not_called()
        self.sessions.assert_not_called()
        self.assertFalse(self.pending.exists())

    def test_retry_only_apply(self):
        self.apply.extend(["-Extension", "Дополнение"])
        result = self.update("", self.cancel, "", name="Дополнение")
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(self.execute.call_args_list, [call(self.load), call(self.apply), call(self.apply)])
        self.wait.assert_called_once_with(8)
        self.assertTrue(any("через 8 с" in step["title"] for step in result["process"]["steps"]))
        self.assertFalse(self.pending.exists())

    def test_login_refused_until_server_is_ready(self):
        self.sessions.side_effect = [subprocess.CompletedProcess([], 1, b"Authentication failed", b""), self.alone]
        self.assertEqual(self.update("", self.cancel, "")["state"], "done")
        self.wait.assert_called_once_with(8)
        self.assertEqual(self.sessions.call_count, 2)

    def test_cannot_confirm_absence_of_sessions(self):
        self.sessions.return_value = subprocess.CompletedProcess([], 1, b"Authentication failed", b"")
        result = self.update("", self.cancel)
        self.wait.assert_called_once_with(8)
        self.assertEqual(self.execute.call_count, 2)
        self.assertIn(str(self.cancel), result["message"])
        self.assertIn("Не удалось войти в базу", result["message"])
        self.assertTrue(self.pending.is_file())

    def test_second_refusal_keeps_marker_and_answer(self):
        refusal = PlatformFailure("Повторный отказ", "", reason="cancel")
        result = self.update("", self.cancel, refusal)
        self.assertEqual(result["state"], "error")
        self.assertIn("Повторный отказ", result["message"])
        self.assertEqual(self.execute.call_count, 3)
        self.assertTrue(self.pending.is_file())

    def test_client_question_without_delay(self):
        self.sessions.return_value = self.client
        self.assertEqual(self.update("", self.cancel)["state"], "cancelled")
        self.assertEqual(self.ask.call_args.args[0].data["decision"], "terminate")
        self.wait.assert_not_called()

    def test_client_connected_during_wait(self):
        self.sessions.side_effect = [self.alone, self.client]
        self.assertEqual(self.update("", self.cancel)["state"], "cancelled")
        self.assertEqual(self.ask.call_args.args[0].data["decision"], "terminate")
        self.assertEqual(self.execute.call_count, 2)

    def test_other_session_still_present(self):
        self.sessions.return_value = subprocess.CompletedProcess([], 0, b"session: 2\napp-id: BackgroundJob", b"")
        self.assertEqual(self.update("", self.cancel)["state"], "error")
        self.wait.assert_called_once_with(8)
        self.assertEqual(self.execute.call_count, 2)

    def test_no_retry_if_marker_gone(self):
        self.wait.side_effect = lambda seconds: self.pending.rename(self.pending.with_suffix(".old"))
        self.assertEqual(self.update("", self.cancel)["state"], "error")
        self.wait.assert_called_once_with(8)
        self.assertEqual(self.execute.call_count, 2)

    def test_stop_during_wait(self):
        self.wait.side_effect = lambda seconds: self.activity.control.stop()
        self.assertEqual(self.update("", self.cancel)["state"], "cancelled")
        self.assertEqual(self.execute.call_count, 2)
        self.assertTrue(self.pending.is_file())


if __name__ == "__main__":
    unittest.main()
