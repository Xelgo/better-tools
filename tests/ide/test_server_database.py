"""Server infobase import. A child process emulates each CLI, including a partial export."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]

import app
from check_forms import descriptor
import fast_ibcmd
import ibcmd_auth
from platform1c import command_connection
from platform_paths import program
from process_log import ProcessLog
import project_setup
import server_database
import standalone
import storage


SQL_SECRET = "demo-database-secret"
LOGIN_SECRET = "demo-login-secret"
CHILD = r'''
import json, os, sys
from pathlib import Path
root = Path(__file__).parent
tool, *args = sys.argv[1:]
stock = tool == "ibcmd"
mode = (root / "mode").read_text("utf8")
passwords = sys.stdin.buffer.read().splitlines()
expected = [b"demo-database-secret"] if "--request-db-pwd" in args else []
if stock and "--user=Jane" in args:
    expected.append(b"demo-login-secret")
with (root / "calls").open("a", encoding="utf8") as f:
    print(json.dumps([tool, args, str(Path.cwd()), passwords == expected,
                      any(s.decode() in str(os.environ) for s in expected)]), file=f)
if passwords != expected:
    sys.exit(69)
if mode.startswith("error ") or (not stock and mode == "fallback"):
    print("[ERROR] " + mode, *[s.decode() for s in passwords], file=sys.stderr)
    sys.exit(7)
if "import" in args or "apply" in args or "load" in args:
    print("success", *[s.decode() for s in passwords], flush=True)
    if mode == "crash":
        os._exit(42)
    if mode == "busy":
        print("[WARN] exclusive access denied", flush=True)
elif "generation-id" in args:
    print(("b" if mode == "change" and (root / "exported").exists() else "a") * 40)
elif "list" in args:
    print('name                         : "Addon"')
elif "export" in args:
    path = Path(next(a for a in args if os.path.isabs(a)))
    path.mkdir()
    (root / "exported").touch()
    (path / "Configuration.xml").write_bytes((root / "source.xml").read_bytes())
    if mode == "crash" or (not stock and mode == "recover"):
        (path / "partial").touch()
        os._exit(42)
    (path / "ConfigDumpInfo.xml").write_text("<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>")
else:
    sys.exit(70)
'''


class ServerDatabase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.area = self.root / "Workspace"
        self.area.mkdir()
        self.folder = self.root / "8.3.27.1000"
        self.folder.mkdir()
        self.exe = self.folder / program("ibcmd-rs")
        self.stock = self.folder / program("ibcmd")
        for path in (self.exe, self.stock):
            path.touch(mode=0o755)
        self.mode("ok")
        (self.root / "child.py").write_text(CHILD, "utf8")
        (self.root / "source.xml").write_text(descriptor("Configuration", "Sample"), "utf8")
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / "profile"), ONEC_NO_LSP="1"))
        self.enterContext(storage.workspace_scope(SimpleNamespace(runtime=storage.runtime(self.area))))
        self.enterContext(patch.object(fast_ibcmd, "BINARY", self.exe))
        self.enterContext(patch.object(fast_ibcmd, "available_memory", return_value=16 << 30))
        self.enterContext(patch.object(ibcmd_auth, "password_bytes", side_effect=lambda login:
                                (SQL_SECRET if "dbms" in login else LOGIN_SECRET).encode()))
        spawn = subprocess.Popen

        def fake(args, **options):
            if args[0] in (self.exe, self.stock):
                tool = "ibcmd" if args[0] == self.stock else "ibcmd-rs"
                return spawn([sys.executable, "-I", "-B", self.root / "child.py", tool, *args[1:]], **options)
            return spawn(args, **options)

        self.enterContext(patch("subprocess.Popen", fake))
        self.platform = SimpleNamespace(platform_folder=lambda _: self.folder)
        self.base = dict(kind="server", name="Demo", server="cluster", ref="Demo", version="8.3.27",
                         directRead=True, database=dict(dbms="MSSQLServer", server="db,1433", name="Sample", user="Read", isolated=True))
        self.target = self.root / "out"
        self.events = []
        self.activity = ProcessLog(lambda _: None, "Import", 1, event=lambda *event: self.events.append(event))

    def mode(self, value):
        (self.root / "mode").write_text(value, "utf8")

    def calls(self):
        calls = [json.loads(line) for line in (self.root / "calls").read_text("utf8").splitlines()]
        for _, args, cwd, valid, leaked in calls:
            self.assertTrue(valid, args)
            self.assertFalse(leaked)
            self.assertTrue(Path(cwd).is_relative_to(storage.temp_parent()))
            self.assertFalse(Path(cwd).exists())
        self.no_secrets([calls, self.events, self.activity.snapshot()])
        return [(tool, args) for tool, args, *_ in calls]

    def no_secrets(self, value):
        for secret in (SQL_SECRET, LOGIN_SECRET):
            self.assertNotIn(secret, str(value))

    def export(self, name=""):
        def run():
            with project_setup.import_generation(self.folder, self.base, name, self.activity):
                self.activity.step("Export")
                project_setup.export(self.folder, self.base, self.target, extension=name, on_return=self.activity.returned)
        self.activity.control.run(run)

    def test_read(self):
        project_setup.check_database(self.platform, self.base)
        self.assertEqual(project_setup.list_extensions(self.platform, self.base), ["Addon"])
        self.export()
        calls = self.calls()
        self.assertEqual([args[2] for _, args in calls],
                         ["generation-id", "extension", "generation-id", "export", "generation-id"])
        for tool, args in calls:
            self.assertEqual(tool, "ibcmd-rs")
            self.assertEqual(args[:2], ["infobase", "config"])
            self.assertIn("--platform=8.3.27", args)
            self.assertFalse(any(a.startswith("--user") for a in args))
            self.assertIn("--request-db-pwd", args)
            self.assertIn("--db-server=db,1433", args)
            self.assertIn("--db-name=Sample", args)
            self.assertIn("--db-user=Read", args)
        for log in (self.events, self.activity.snapshot()):
            self.assertIn("ibcmd-rs · config export · SQL Server", str(log))

    def test_fallback(self):
        self.base.update(user="Jane")
        self.base["database"].update(dbms="PostgreSQL", server="pg:5432")
        self.mode("fallback")
        self.export()
        calls = self.calls()
        self.assertEqual([tool for tool, _ in calls], ["ibcmd-rs", "ibcmd", "ibcmd", "ibcmd"])
        for tool, args in calls:
            self.assertIn("--dbms=PostgreSQL", args)
            self.assertIn("--db-server=pg:5432", args)
            self.assertIn("--request-db-pwd", args)
            self.assertEqual("--user=Jane" in args, tool == "ibcmd")
        self.assertIn("Вместо ibcmd-rs", str(self.events))

    def test_cluster_blocks_stock_only(self):
        self.base["database"].pop("isolated")
        self.base.update(user="Jane")
        project_setup.check_database(self.platform, self.base)
        self.mode("fallback")
        with self.assertRaisesRegex(ValueError, "ibcmd.*кластер.*Конфигуратор"):
            self.export()
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd-rs", "ibcmd-rs"])

    def test_stock_requires_login(self):
        self.mode("fallback")
        with self.assertRaisesRegex(ValueError, "ibcmd.*1С.*Конфигуратор"):
            self.export()
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd-rs"])

    def test_extension(self):
        self.base.update(user="Jane")
        self.export("Addon")
        for tool, args in self.calls():
            self.assertEqual(tool, "ibcmd")
            self.assertIn("--extension=Addon", args)

    def test_generation(self):
        self.mode("change")
        with self.assertRaisesRegex(ValueError, "изменились"):
            self.export()

    def test_database_errors(self):
        for number, (error, expected) in enumerate((
            ("18456", "пароль СУБД"), ("28P01", "пароль СУБД"),
            ("connection refused", "недоступен"), ("permission denied", "SELECT"),
            ("requires visible storage definitions", "VIEW DEFINITION"), ("4060", "имя базы"),
            ("missing ordinary metadata relation", "таблицы 1С"),
            ("missing PostgreSQL configuration relation", "таблицы 1С"),
        ), 1):
            self.mode("error " + error)
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, expected) as caught:
                project_setup.check_database(self.platform, self.base)
            self.no_secrets(caught.exception)
            self.assertIn("Конфигуратор", str(caught.exception))
            self.assertEqual(len(self.calls()), number)

    def test_recovery_is_clean(self):
        self.base.update(user="Jane")
        self.mode("recover")
        self.export()
        self.assertFalse((self.target / "partial").exists())
        self.assertTrue((self.target / "ConfigDumpInfo.xml").exists())
        self.assertIn("42", str(self.events))
        self.assertIn("Конфигуратор", str(self.events))
        self.calls()

    def test_failed_import_never_publishes(self):
        self.base.update(user="Jane")
        self.mode("crash")
        ws = app.Workspace(app.Dump(self.area))
        self.addCleanup(ws.close)
        ws.platform.versions = {self.folder.name: self.folder}
        outside = self.root / "outside"
        outside.mkdir()
        ws.change(dict(op="databaseImport", revision=ws.state["revision"], path=str(outside),
                       base=self.base, extensions=[], label="Imported", bind=True))
        deadline = time.monotonic() + 10
        while ws.busy() and time.monotonic() < deadline:
            time.sleep(0.02)
        result = ws.platform.progress
        self.assertEqual(result["state"], "error", result)
        self.assertRegex(result["message"], "ibcmd.*42.*Конфигуратор")
        self.assertFalse((outside / "Imported").exists())
        self.assertFalse(ws.state["apps"])
        self.no_secrets([result, ws.events.read(0)])
        self.assertFalse(list(storage.temp_parent().rglob("partial")))
        self.calls()

    def test_credential_binding(self):
        db = dict(self.base["database"], password=SQL_SECRET)
        saved = {k: v for k, v in self.base.items() if k != "database"}
        with patch.object(ibcmd_auth, "crypt", return_value=b"opaque"), patch.object(sys, "platform", "linux"):
            server_database.configure(saved, dict(directRead=True, database=db), None)
        self.no_secrets(saved)
        db.pop("password")
        db["passwordFrom"] = "app"
        for key in ("server", "name", "user", "dbms"):
            other = dict(db, **{key: "PostgreSQL" if key == "dbms" else "other"})
            with self.assertRaises(ValueError):
                server_database.configure(self.base, dict(directRead=True, database=other), lambda _: saved)
        server_database.configure(self.base, dict(directRead=True, database=db), lambda _: saved)
        self.assertEqual(self.base["database"], saved["database"])
        self.assertNotEqual(ibcmd_auth._scope(saved["database"]), ibcmd_auth._scope(dict(saved, user="Read")))

    def test_integrated(self):
        with patch.object(server_database.os, "name", "nt"):
            server_database.configure(self.base, dict(directRead=True, database=dict(
                self.base["database"], windowsAuth=True, password=SQL_SECRET)), None)
            args, secret = server_database.parameters(self.base)
        self.assertIsNone(secret)
        self.assertFalse(any(a.startswith("--db-user=") or a == "--request-db-pwd" for a in args))
        self.no_secrets(self.base)

    def test_server_work(self):
        from base_status import update_mode
        for read in (True, False):
            row = dict(self.base, directRead=read, useStandalone=True, user="Jane")
            for action in ("update", "extension", "cf", "import", "importExtension"):
                base = command_connection(row, {"command": action})
                self.assertEqual(update_mode(base), "ibcmd")
                self.assertNotIn("directRead", base)
                self.assertEqual(base["database"], self.base["database"])
            with self.assertRaises(ValueError):
                command_connection(row, {"command": "update", "engine": "designer"})
            self.assertEqual(project_setup.generation_id(self.folder, base, "", None, ""), "a" * 40)
            self.assertEqual(project_setup.list_extensions(self.platform, base), ["Addon"])
            project_setup.export(self.folder, base, self.root / str(read))
            for flags in (("import", "files", "--partial"), ("load", "main.cf"),
                          ("apply", "--extension=Addon", "--force")):
                standalone.run(self.folder, base, "config", *flags)
        calls = self.calls()
        self.assertEqual([args[1] for _, args in calls], ["generation-id", "extension", "export", "import", "load", "apply"] * 2)
        for tool, args in calls:
            self.assertEqual(tool, "ibcmd")
            for flag in ("--user=Jane", "--db-user=Read", "--db-server=db,1433", "--request-db-pwd"):
                self.assertIn(flag, args)
            if "apply" in args:
                for flag in ("--extension=Addon", "--dynamic=disable", "--session-terminate=disable"):
                    self.assertIn(flag, args)
                self.assertNotIn("--force", args)

    def test_refuse_work(self):
        base = dict(self.base, directRead=False, useStandalone=True, user="Jane")
        for invalid in (dict(base, user=""), dict(base, database=None),
                        dict(base, database=dict(base["database"], isolated=False))):
            with self.assertRaisesRegex(ValueError, "ibcmd.*Использовать автономный сервер"):
                command_connection(invalid, {"command": "update"})
        self.assertFalse((self.root / "calls").exists())
        for mode, operation, expected in (("crash", "import", "42"), ("busy", "apply", "занята")):
            self.mode(mode)
            with self.assertRaisesRegex(ValueError, "ibcmd.*" + expected + ".*Использовать автономный сервер") as error:
                standalone.run(self.folder, base, "config", operation)
            self.no_secrets(error.exception)
        self.assertEqual(len(self.calls()), 2)

    def test_designer(self):
        for command in ("update", "debug", "extension"):
            base = command_connection(self.base, {"command": command})
            self.assertNotIn("database", base)
            self.assertNotIn("useStandalone", base)
        with self.assertRaises(ValueError):
            standalone.read_server(self.folder, self.base, "import")
        self.assertFalse((self.root / "calls").exists())
