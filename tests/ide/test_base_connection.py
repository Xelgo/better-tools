"""The kept 1C connection belongs to each base binding. The platform session is a stand-in."""

import errno
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from sqlite3 import connect
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "tests"))
sys.path.insert(0, str(BASE / "ZCode/packages/desktop/one-c"))
import app
import check_forms
import projects
from check_forms import expect, sync_playwright
from platform_execution import DesignerBatch, IbcmdBatch, current_execution
from platform_session import identity
from storage import publish_base, publish_copy, root_key

CAPTIONS = ["Использовать автономный сервер", "Держать соединение с базой"]


class Session:
    def __init__(self, folder, base):
        self.folder, self.base, self.key = folder, base, identity(base)
        self.autonomous, self.label = bool(base.get("useStandalone")), "Агент"
        self.open = True

    def matches(self, base):
        return identity(base) == self.key

    def alive(self):
        return self.open

    def close(self):
        self.open = False


class BaseConnection(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.root = self.folder / "Проект"
        check_forms.project(self.root)
        self.outside = self.folder / "Область"
        self.outside.mkdir()
        self.sessions = []
        self.checks = []
        self.hold = None

        def session(folder, base):
            self.sessions.append(Session(folder, base))
            return self.sessions[-1]

        def check(update, folder, base, activity):
            self.checks.append((base["name"], current_execution(base)))
            if self.hold and base["name"] == self.hold[0]:
                self.hold[1].wait(10)
            return None if update.mode == "compare" else ""

        for target, value in (("platform_session.PlatformSession", session),
                              ("project_setup.generation_id", lambda *args, **kwargs: "a" * 40),
                              ("platform1c.Platform.version_folder", lambda *args: self.folder),
                              ("infobase_sync.Update.debug_status", check),
                              ("infobase_sync.Update.compare_only", check)):
            self.enterContext(patch(target, value))

    def workspace(self, area=None, *, cleanup=None):
        ws = app.Workspace(app.Dump(area or self.root))

        def close():
            ws.close()
            # При выходе сервера ожидание ограничено. Перед удалением временной папки
            # дождёмся, пока фоновый поток закроет structure.sqlite3.
            if ws.base_status:
                ws.base_status.worker.join()

        (cleanup or self.addCleanup)(close)
        if area and not ws.state["projects"]:
            self.change(ws, op="project", kind="configuration", path=str(self.root))
        return ws

    def change(self, ws, **body):
        return ws.change(dict(revision=ws.state["revision"], **body))

    def base(self, name, **values):
        folder = self.folder / name
        folder.mkdir(exist_ok=True)
        (folder / "1Cv8.1CD").touch()
        return dict(kind="file", folder=str(folder), name=name, **values)

    def bind(self, ws, name, key=None, **values):
        owner = ws.state["projects"][0]["id"]
        apps = self.change(ws, op="bind", owner=owner, id=key, base=self.base(name, **values))["apps"]
        return next(a["id"] for a in apps if a["base"]["name"] == name)

    def until(self, condition):
        deadline = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def held(self, ws, name):
        self.until(lambda: ws.main_connection.session and ws.main_connection.session.base["name"] == name)
        self.assertEqual([s.base["name"] for s in self.sessions if s.open], [name])

    def check(self, ws, key, **body):
        """Pre-debug check or comparison. Returns the execution chosen for the base."""
        count = len(self.checks)
        self.change(ws, **dict(dict(op="run", command="debugCheck", id=key), **body))
        self.until(lambda: len(self.checks) > count)
        if not self.hold:
            self.until(lambda: not ws.busy())
        return self.checks[-1][1]

    def legacy(self, area, enabled=True):
        """The table row an older starter writes."""
        home = self.folder / "profile/one-c"
        home.mkdir(parents=True, exist_ok=True)
        with closing(connect(home / "workspace-mcp.sqlite3")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS persistent_connections (workspace TEXT PRIMARY KEY)")
            db.execute("INSERT OR IGNORE INTO persistent_connections VALUES (?)" if enabled else
                       "DELETE FROM persistent_connections WHERE workspace = ?", (root_key(area),))

    def flags(self, ws):
        return {a["base"]["name"]: a["base"].get("keepConnection", False) for a in ws.state["apps"]}

    def test_binding_waits_for_one_file_without_locking_the_workspace(self):
        ws = self.workspace()
        base = self.base("Remote")
        target = Path(base["folder"]) / "1Cv8.1CD"
        release, done, probes = threading.Event(), threading.Event(), []
        self.addCleanup(release.set)
        is_file = Path.is_file

        def stalled(path):
            if path != target:
                return is_file(path)
            probes.append((path, ws.writer.locked(), ws.guard.acquire(blocking=False)))
            if probes[-1][2]:
                ws.guard.release()
            release.wait(10)
            done.set()
            return True

        with patch.object(Path, "is_file", stalled), self.assertRaisesRegex(ValueError, "не отвечает"):
            ws.change(dict(revision=ws.state["revision"], op="bind", owner="main", base=base), writer=ws.writer)
        release.set()
        self.assertTrue(done.wait(5))
        self.assertEqual(probes, [(target, False, True)])
        self.assertEqual(ws.state["apps"], [])

    def test_edit_offline_application_without_probing_its_folder(self):
        ws = self.workspace()
        key = self.bind(ws, "First")
        folder = self.folder / "First"
        folder.rename(self.folder / "Offline")
        base = dict(kind="file", name="Новое имя", folder=str(folder), version="8.5", user="Тест")
        with patch("projects.file_base_exists", side_effect=AssertionError("offline")):
            self.change(ws, op="bind", owner="main", id=key, base=base)
        self.assertEqual(ws.state["apps"][0]["base"], base)

    def test_create_without_login_and_pass_one_connection_argument(self):
        self.root = self.root.rename(self.folder / "Проект с пробелом")
        ws = self.workspace()
        key = self.bind(ws, "First")
        for login in (dict(user="Тест", password="secret"), dict(windowsAuth=True)):
            target = self.folder / ("Новая" if "user" in login else "Другая")
            target.mkdir()
            base = dict(kind="file", folder=str(target), name=target.name)

            def launch(args, *, cwd, **options):
                db = Path(cwd) / "db"
                self.assertIn("Проект с пробелом", db.parts)
                exe = "1cv8.exe" if os.name == "nt" else "1cv8"
                self.assertEqual(args, [self.folder / exe, "CREATEINFOBASE", f'File="{db}";',
                                        "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", Path(cwd) / "designer.log"])
                check_forms.write(db, "1Cv8.1CD", "new")
                return process

            with patch("client_auth.subprocess") as client, patch("storage.os.link", side_effect=OSError(errno.EPERM, "no links")):
                process = client.Popen.return_value
                process.returncode = 0
                process.communicate.return_value = (b"", b"")
                client.Popen.side_effect = launch
                self.change(ws, op="bind", owner="main", id=key, base=dict(base, **login), createBase=True)
                self.until(lambda: not ws.busy())
                client.Popen.assert_called_once()
            self.assertEqual(ws.platform.progress["state"], "done", ws.platform.progress)
            self.assertEqual(ws.state["apps"][0]["base"], dict(base, version=""))

    def test_creation_stops_waiting_for_a_stalled_folder(self):
        ws = self.workspace()
        target = self.folder / "Remote"
        target.mkdir()
        release = threading.Event()
        self.addCleanup(release.set)
        iterdir = Path.iterdir

        def stalled(path):
            if path == target:
                release.wait(12)
            return iterdir(path)

        with patch.object(Path, "iterdir", stalled), patch("project_setup.run") as run:
            self.change(ws, op="bind", owner="main", createBase=True,
                        base=dict(kind="file", name="Remote", folder=str(target)))
            self.until(lambda: not ws.busy())
            self.assertIn("не отвечает", ws.platform.progress["message"])
            run.assert_not_called()
        release.set()
        self.assertFalse(list(target.iterdir()))
        self.assertEqual(ws.state["apps"], [])

    def test_publish_without_hard_links(self):
        source = self.folder / "source"
        source.write_bytes(b"new")
        folder = self.folder / "Base"
        folder.mkdir()
        target = folder / "1Cv8.1CD"
        with patch("storage.os.link", side_effect=OSError(errno.EPERM, "no links")):
            with patch("storage.shutil.copyfileobj", side_effect=OSError("full")), self.assertRaisesRegex(OSError, "full"):
                publish_base(source, target)
            self.assertFalse(list(folder.iterdir()))
            publish_base(source, target)
            source.write_bytes(b"other")
            with self.assertRaises(FileExistsError):
                publish_base(source, target)
            self.assertEqual(target.read_bytes(), b"new")

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_cross_volume_copy_keeps_group_access(self):
        source = self.folder / "source"
        source.write_bytes(b"new")
        source.chmod(0o660)
        target = self.folder / "1Cv8.1CD"
        publish_copy(source, target)
        self.assertEqual(target.stat().st_mode, source.stat().st_mode)

    def test_failed_creation_preserves_the_binding_and_files(self):
        ws = self.workspace()
        key = self.bind(ws, "First")
        before = ws.file.read_bytes()
        target = self.folder / "New"
        target.mkdir()
        base = dict(kind="file", name="New", folder=str(target))
        request = dict(op="bind", owner="main", id=key, base=base)
        self.assertEqual(self.change(ws, **request), {"missingBase": True})

        def fail(*args):
            raise ValueError("Ошибка 1С")

        def compete(args, cwd, *options):
            check_forms.write(Path(cwd) / "db", "1Cv8.1CD", "new")
            (target / "1Cv8.1CD").write_bytes(b"other")

        for action, message in ((fail, "Ошибка 1С"), (lambda *args: None, "не создала"),
                                (compete, "не пуста"), (fail, "не пуста")):
            with patch("project_setup.run", side_effect=action) as run:
                self.change(ws, **request, createBase=True)
                self.until(lambda: not ws.busy())
                job = ws.platform.progress
                self.assertEqual(job["state"], "error")
                self.assertIn(message, job["message"])
                if action == fail and message == "не пуста":
                    run.assert_not_called()
                self.assertEqual(ws.file.read_bytes(), before)
                self.assertEqual(ws.state["apps"][0]["base"]["name"], "First")
        self.assertEqual((target / "1Cv8.1CD").read_bytes(), b"other")

    def test_each_base_uses_its_own_mode(self):
        for area in (None, self.outside):
            with self.subTest(outside=bool(area)):
                self.sessions.clear()
                ws = self.workspace(area)
                first = self.bind(ws, "First", keepConnection=True)
                self.held(ws, "First")
                second = self.bind(ws, "Second", useStandalone=True)
                self.assertEqual(self.flags(ws), {"First": True, "Second": False})
                self.assertIs(self.check(ws, first).session, self.sessions[0])
                # База без флажка работает в пакетном режиме и не закрывает чужой сеанс.
                self.assertIsInstance(self.check(ws, second), IbcmdBatch)
                self.held(ws, "First")
                self.bind(ws, "Second", second, useStandalone=True, keepConnection=True)
                self.assertTrue(self.check(ws, second).ibsrv)
                self.held(ws, "Second")
                self.bind(ws, "First", first)
                self.held(ws, "Second")
                self.assertIsInstance(self.check(ws, first), DesignerBatch)
                self.assertEqual(self.flags(ws), {"First": False, "Second": True})
                ws.close()

                # После открытия сеанс получает только приложение по умолчанию со своим флажком.
                again = self.workspace(area)
                self.assertEqual(self.flags(again), {"First": False, "Second": True})
                count = len(self.sessions)
                again.start_main_connection()
                self.assertEqual(len(self.sessions), count)
                self.change(again, op="default", id=second)
                self.held(again, "Second")
                again.close()

    def test_session_follows_saved_properties(self):
        ws = self.workspace()
        first = self.bind(ws, "First", keepConnection=True)
        self.held(ws, "First")
        for values in (dict(useStandalone=True), dict(user="Tester"), {}):
            count = len(self.sessions)
            self.bind(ws, "First", first, keepConnection=True, **values)
            self.until(lambda: len(self.sessions) > count)
            self.held(ws, "First")
        self.bind(ws, "First", first, keepConnection=True)
        self.assertEqual(len(self.sessions), count + 1)
        self.bind(ws, "First", first)
        self.assertFalse(any(s.open for s in self.sessions))
        server = self.change(ws, op="bind", owner="main", base=dict(
            kind="server", server="localhost", ref="demo", name="Server", useStandalone=True, keepConnection=True))
        saved = server["apps"][-1]
        self.assertTrue(saved["base"]["keepConnection"])
        self.assertNotIn("useStandalone", saved["base"])
        self.change(ws, op="default", id=saved["id"])
        self.held(ws, "Server")
        self.assertFalse(self.sessions[-1].autonomous)
        self.change(ws, op="unbind", id=saved["id"])
        self.assertFalse(any(s.open for s in self.sessions))

    def test_one_agent_per_update_does_not_displace_the_kept_base(self):
        ws = self.workspace(self.outside)
        self.bind(ws, "Kept", keepConnection=True)
        self.held(ws, "Kept")
        kept, = self.sessions
        seen = []

        def before(update, folder, base, activity):
            seen.append(current_execution(base).session)
            self.assertTrue(update.body["verifyReview"])
            self.assertTrue(seen[-1].alive())

        with patch("infobase_sync.Update.before", before), patch("infobase_sync.Update.prepare", return_value=[]):
            for standalone in (False, True):
                key = self.bind(ws, "Standalone" if standalone else "Designer", useStandalone=standalone)
                for _ in range(2):
                    self.change(ws, op="run", command="update", id=key, confirm=key)
                    self.until(lambda: not ws.busy())
                    self.assertEqual(ws.platform.progress["state"], "done", ws.platform.progress)
                    self.assertFalse(seen[-1].alive())
                    self.assertEqual(seen[-1].autonomous, standalone)
                    self.assertIs(ws.main_connection.session, kept)
                    self.assertTrue(kept.alive())
        self.assertEqual(len(set(seen)), 4)

    def test_temporary_agent_closed_before_review_error_and_cancellation(self):
        ws = self.workspace()
        key = self.bind(ws, "Transient")

        def before(update, folder, base, activity):
            self.assertIs(current_execution(base).session, self.sessions[-1])
            if outcome == "error":
                raise ValueError("failed")
            if outcome == "cancelled":
                activity.control.stop()
                activity.control.check()
            return SimpleNamespace(token="review", close=lambda: None)

        with patch("infobase_sync.Update.before", before):
            for outcome in ("error", "cancelled", "review"):
                self.change(ws, op="run", command="update", id=key, confirm=key)
                self.until(lambda: not ws.busy())
                self.assertEqual(ws.platform.progress["state"], outcome, ws.platform.progress)
                self.assertFalse(self.sessions[-1].alive())
        self.assertEqual(len(self.sessions), 3)

    def test_update_falls_back_only_when_connecting(self):
        ws = self.workspace()
        key = self.bind(ws, "Unavailable")
        seen = []

        def before(update, folder, base, activity):
            seen.append(current_execution(base))

        with patch("project_setup.generation_id", side_effect=OSError("unavailable")), \
                patch("infobase_sync.Update.before", before), patch("infobase_sync.Update.prepare", return_value=[]):
            for params in ({}, {"engine": "designer"}):
                self.change(ws, op="run", command="update", id=key, confirm=key, **params)
                self.until(lambda: not ws.busy())
                self.assertEqual(ws.platform.progress["state"], "done", ws.platform.progress)
        self.assertEqual(len(self.sessions), 1)
        self.assertFalse(self.sessions[0].alive())
        self.assertEqual([type(item) for item in seen], [DesignerBatch, DesignerBatch])
        self.assertTrue(any("пакетный режим" in e["message"] for e in ws.events.read(0)["entries"]))

    def test_running_update_keeps_the_session(self):
        ws = self.workspace()
        first = self.bind(ws, "First", keepConnection=True)
        second = self.bind(ws, "Second", keepConnection=True)
        self.held(ws, "First")
        release = threading.Event()
        self.addCleanup(release.set)
        self.hold = "First", release
        compare = dict(command="update", syncMode="compare")
        self.assertIs(self.check(ws, first, **compare).session, self.sessions[0])
        self.assertIsNone(self.check(ws, second, **compare).session)
        self.held(ws, "First")
        self.assertTrue(any("занято другой базой" in e["message"] for e in ws.events.read(0)["entries"]))
        with self.assertRaises(ValueError):
            self.bind(ws, "First", first)
        release.set()
        self.until(lambda: not ws.busy())
        self.hold = None
        self.assertIs(self.check(ws, second).session, self.sessions[-1])
        self.held(ws, "Second")

    def test_debugger_keeps_the_session(self):
        ws = self.workspace()
        first = self.bind(ws, "First", keepConnection=True, useStandalone=True)
        second = self.bind(ws, "Second", keepConnection=True)
        self.held(ws, "First")
        debug = SimpleNamespace(agent=self.sessions[0], active=lambda: True, close=lambda: None, base=self.base("First"))
        ws.platform.debug_session = debug
        self.assertIs(ws.debug_execution(self.base("First")).session, self.sessions[0])
        self.assertIsNone(self.check(ws, second).session)
        with self.assertRaisesRegex(ValueError, "Завершите отладку"):
            self.change(ws, op="unbind", id=first)
        with self.assertRaisesRegex(ValueError, "Завершите отладку"):
            self.bind(ws, "First", first, useStandalone=True)
        self.assertEqual(self.flags(ws), {"First": True, "Second": True})
        self.held(ws, "First")
        debug.active = lambda: False
        self.change(ws, op="default", id=second)
        self.held(ws, "Second")

    def moved(self):
        """Two flagged bases. The session has moved from the main base to the second one."""
        ws = self.workspace()
        first = self.bind(ws, "First", keepConnection=True)
        second = self.bind(ws, "Second", keepConnection=True)
        self.held(ws, "First")
        self.check(ws, second)
        self.held(ws, "Second")
        return ws, first, second

    def test_saving_discards_the_comparison_before_connecting(self):
        ws, first, second = self.moved()
        warmed = threading.Event()
        ensure = ws.main_connection.ensure

        def warm(*args, **kwargs):
            try:
                return ensure(*args, **kwargs)
            finally:
                warmed.set()

        def compared():
            ws.platform.agent_base = ws.kept_base(ws.require(ws.state["apps"], second))
            # Закрытие ждёт фоновое подключение, если оно началось раньше.
            ws.platform.review = SimpleNamespace(close=lambda: early.append(warmed.wait(0.5)), token="review")

        early = []
        compared()
        with patch("projects.save_registry", side_effect=OSError), self.assertRaises(OSError):
            self.bind(ws, "First", first, keepConnection=True, user="Tester")
        self.assertIsNotNone(ws.platform.review)
        self.held(ws, "Second")
        with patch.object(ws.main_connection, "ensure", warm):
            self.bind(ws, "First", first, keepConnection=True, user="Tester")
            self.assertTrue(warmed.wait(8))
        self.assertEqual(early, [False])
        self.assertIsNone(ws.platform.review)
        self.held(ws, "First")
        self.assertEqual(self.sessions[-1].base["user"], "Tester")

    def test_debugger_allows_changes_of_another_base(self):
        ws, first, second = self.moved()
        session = self.sessions[-1]
        debug = SimpleNamespace(agent=session, active=lambda: True, close=lambda: None, base=self.base("Second"))
        ws.platform.debug_session = debug
        self.bind(ws, "First", first, keepConnection=True, user="Tester")
        self.until(lambda: any("Оно откроется при следующем обновлении" in e["message"]
                               for e in ws.events.read(0)["entries"]))
        self.bind(ws, "First", first)
        self.bind(ws, "First", first, keepConnection=True)
        self.assertIs(ws.main_connection.session, session)
        self.held(ws, "Second")
        for change in (lambda: self.bind(ws, "Second", second),
                       lambda: self.bind(ws, "Second", second, keepConnection=True, user="Tester"),
                       lambda: self.change(ws, op="unbind", id=second)):
            with self.assertRaisesRegex(ValueError, "Завершите отладку"):
                change()
        self.held(ws, "Second")
        debug.active = lambda: False
        self.check(ws, first)
        self.held(ws, "First")

    def test_connection_started_while_saving(self):
        ws = self.workspace()
        first = self.bind(ws, "First", keepConnection=True)
        self.held(ws, "First")
        ws.main_connection.pause()
        save = projects.save_registry

        def slow(*args):
            ws.start_main_connection()
            self.held(ws, "First")
            return save(*args)

        with patch("projects.save_registry", slow):
            self.bind(ws, "First", first)
        self.assertFalse(any(s.open for s in self.sessions))

        # Флажок снят между проверкой настройки и открытием сеанса.
        self.bind(ws, "First", first, keepConnection=True)
        self.held(ws, "First")
        ws.main_connection.pause()
        release, count = ws.main_connection.release, len(self.sessions)

        def late():
            release()
            if self.flags(ws)["First"]:
                self.bind(ws, "First", first)

        base = ws.main_base()
        with patch.object(ws.main_connection, "release", late):
            self.assertIsNone(ws.main_connection.ensure(self.folder, base, current=lambda: ws.main_base() == base))
        self.assertEqual(len(self.sessions), count)
        self.assertIsNone(ws.main_connection.base)

    def test_closing_session_is_visible_until_it_stops(self):
        ws = self.workspace()
        self.bind(ws, "First", keepConnection=True)
        self.held(ws, "First")
        session, base = ws.main_connection.session, ws.main_base()
        seen = []

        def close():
            seen.append(ws.main_connection.base)
            session.open = False
            raise OSError

        with patch.object(session, "close", close), self.assertRaises(OSError):
            ws.release_connection(base)
        self.assertEqual(seen, [base])
        self.assertIsNone(ws.main_connection.base)

        # Другой поток ждёт завершения процесса.
        ws.start_main_connection()
        self.held(ws, "First")
        session = ws.main_connection.session
        closing, stop, waiting = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(stop.set)
        pause, order = ws.main_connection.pause, []

        def slow():
            closing.set()
            stop.wait(8)
            order.append("closed")

        def waits():
            waiting.set()
            pause()

        def second():
            ws.release_connection(base)
            order.append("released")
            waiting.set()

        session.close = slow
        threads = [threading.Thread(target=pause), threading.Thread(target=second)]
        threads[0].start()
        self.assertTrue(closing.wait(8))
        with patch.object(ws.main_connection, "pause", waits):
            threads[1].start()
            self.assertTrue(waiting.wait(8))
            stop.set()
            for thread in threads:
                thread.join(8)
        self.assertEqual(order, ["closed", "released"])

    def test_workspace_value_moves_once(self):
        for area in (None, self.outside):
            with self.subTest(outside=bool(area)):
                path = area or self.root
                ws = self.workspace(area)
                first = self.bind(ws, "First")
                self.bind(ws, "Second")
                ws.close()
                self.legacy(path)
                ws = self.workspace(area)
                self.assertEqual(self.flags(ws), {"First": True, "Second": False})
                ws.start_main_connection()
                self.held(ws, "First")
                self.bind(ws, "First", first)
                ws.close()
                # Прежний стартер по-прежнему видит строку таблицы и может записать её снова.
                for enabled in (True, False, True):
                    self.legacy(path, enabled)
                    ws = self.workspace(area)
                    self.assertEqual(self.flags(ws), {"First": False, "Second": False})
                    ws.close()

    def test_workspace_value_without_a_base(self):
        self.legacy(self.root)
        ws = self.workspace()
        self.bind(ws, "First")
        ws.close()
        self.assertEqual(self.flags(self.workspace()), {"First": False})

    def test_starter_has_no_connection_option(self):
        self.legacy(self.root)
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", BASE / "starter/workspace.py", "settings", self.root],
            capture_output=True, encoding="utf8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("keepMainConnection", json.loads(result.stdout))
        for name in ("index.html", "window.js", "native/src/app.rs"):
            text = (BASE / "starter" / name).read_text("utf8")
            self.assertIsNone(re.search("keep-?main-?connection|Держать соединение", text, re.I), name)

    def test_properties_dialog(self):
        ws = self.workspace(self.outside)
        self.bind(ws, "First")
        self.bind(ws, "Second", useStandalone=True)
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        ws.start_guard()
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(20000)
                page.goto(f"http://127.0.0.1:{server.server_port}")
                self.dialog(page, ws)
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def properties(self, page, name):
        page.locator("#wsApps").get_by_text(name, exact=True).click(button="right")
        page.get_by_text("Открыть свойства…").click()
        expect(page.locator("#wsBaseName")).to_have_value(name)

    def dialog(self, page, ws):
        self.properties(page, "First")
        labels = page.locator("#wsDialog .wsCheck:visible")
        self.assertEqual([s.strip() for s in labels.all_inner_texts()][:2], CAPTIONS)
        boxes = [page.get_by_role("checkbox", name=caption, exact=True) for caption in CAPTIONS]
        for box in boxes:
            expect(box).not_to_be_checked()
        boxes[1].check()
        if folder := os.environ.get("BT_SCREENSHOTS"):
            page.screenshot(path=str(Path(folder) / "base-properties.png"))
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(self.flags(ws), {"First": True, "Second": False})
        self.held(ws, "First")
        self.assertFalse(self.sessions[-1].autonomous)
        self.assertIs(self.check(ws, ws.state["apps"][0]["id"]).session, self.sessions[-1])
        self.properties(page, "Second")
        expect(boxes[0]).to_be_checked()
        expect(boxes[1]).not_to_be_checked()
        page.select_option("#wsStorage", "server")
        expect(boxes[0]).to_be_hidden()
        expect(boxes[1]).to_be_visible()
        page.keyboard.press("Escape")
        page.reload()
        self.properties(page, "First")
        expect(boxes[0]).not_to_be_checked()
        expect(boxes[1]).to_be_checked()


if __name__ == "__main__":
    unittest.main()
