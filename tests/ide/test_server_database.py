"""Server infobase import. A child process emulates each CLI, including a partial export."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]

import app
from check_forms import descriptor
import fast_ibcmd
import ibcmd_auth
from platform1c import command_connection
from platform_paths import program
from platform_execution import current_execution
from platform_session import WorkspaceConnection, session_scope
from process_log import PlatformFailure, ProcessLog
from infobase_sync import Update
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
expected = [b"demo-database-secret"] if "--request-db-pwd" in args or "-W" in args else []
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
if tool == "ibsrv":
    import time
    print("Info Stand-alone Server ready.", flush=True)
    time.sleep(90)
    sys.exit(0)
if "import" in args or "apply" in args or "load" in args:
    print("success", *[s.decode() for s in passwords], flush=True)
    if mode == "crash":
        os._exit(42)
    if mode == "help":
        print("[WARN] Help.html: Возможно неверная ссылка в разделе внутри справки.")
    if mode == "busy":
        print("[WARN] exclusive access denied", flush=True)
elif "generation-id" in args:
    changed = mode == "saved" or mode == "change" and (root / "exported").exists()
    print(("b" if changed else "a") * 40)
elif "list" in args:
    print('name                         : "Addon"')
elif "objects" in args:
    assert stock and "CommonForm.Search" in args
    out = Path(next(a[6:] for a in args if a.startswith("--out=")))
    form = out / "CommonForms/Search/Ext/Form.xml"
    form.parent.mkdir(parents=True)
    form.write_bytes(b'<Form><Event name="BeforeWrite"/></Form>')
elif "export" in args:
    path = Path(next(a for a in args if os.path.isabs(a)))
    path.mkdir(exist_ok=True)
    (root / "exported").touch()
    (path / "Configuration.xml").write_bytes((root / "source.xml").read_bytes())
    if mode == "crash" or (not stock and mode == "recover"):
        (path / "partial").touch()
        os._exit(42)
    (path / "ConfigDumpInfo.xml").write_text("<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>")
    if mode == "events":
        form = path / "CommonForms/Search/Ext/Form.xml"
        form.parent.mkdir(parents=True)
        form.write_bytes(b'<Form><Event name="fe115cc8-9e33-4684-a166-bd5136fe7a9f"/>'
                         b'<Event name="cdf36690-e995-488f-877f-111111111111"/></Form>')
else:
    sys.exit(70)
'''


class ConnectionCheck(unittest.TestCase):
    def test_local_server(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            server_database.check_connection(dict(dbms="MSSQLServer", server=f"127.0.0.1,{port}"))
            listener.settimeout(1)
            with listener.accept()[0] as client:
                client.settimeout(1)
                self.assertEqual(client.recv(1), b"")

    def test_hosts_and_ports(self):
        with patch.object(server_database, "_connect") as connect:
            for engine, value, host, port in (
                ("MSSQLServer", "server", "server", 1433),
                ("PostgreSQL", "server", "server", 5432),
                ("PostgreSQL", "[::1]:55432", "::1", 55432),
                ("MSSQLServer", "[::1],1444", "::1", 1444),
                ("MSSQLServer", r"server\instance,1444", "server", 1444),
                ("PostgreSQL", "::1", "::1", 5432),
            ):
                with self.subTest(value=value):
                    connect.reset_mock()
                    server_database.check_connection(dict(dbms=engine, server=value))
                    self.assertEqual(connect.call_args.args[:2], (host, port))
            connect.reset_mock()
            for server in (r"server\instance", "server/instance"):
                server_database.check_connection(dict(dbms="MSSQLServer", server=server))
            connect.assert_not_called()

    def test_postgres_ipv6_option_and_invalid_endpoints(self):
        db = dict(dbms="PostgreSQL", server="[::1]:55432")
        self.assertEqual(server_database.server_option(db), "::1 port=55432")
        for value in ("[::g]:5432", "[::1]:0", "pg:65536", "pg:10 port=20", "pg:12:34"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "адрес СУБД"):
                server_database.server_address("PostgreSQL", value)

    def test_unreachable_address(self):
        for cause, reason in ((socket.gaierror(), "Узел не найден"), (ConnectionRefusedError(), "порт"),
                              (TimeoutError(), "недоступен")):
            with self.subTest(reason=reason), patch.object(server_database, "_connect", side_effect=cause):
                with self.assertRaisesRegex(ValueError, reason + '.*"Сервер СУБД"'):
                    server_database.check_connection(dict(dbms="PostgreSQL", server="server:5432"))

    def test_both_address_families_share_deadline(self):
        rows = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 1433, 0, 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 1433))]
        with (patch.object(socket, "getaddrinfo", return_value=rows), patch.object(socket, "socket") as factory):
            sock = factory.return_value.__enter__.return_value
            sock.connect.side_effect = [TimeoutError(), None]
            server_database.check_connection(dict(dbms="MSSQLServer", server="server"))
            self.assertEqual([call.args[0] for call in sock.connect.call_args_list], [row[-1] for row in rows])
            first, last = sock.settimeout.call_args_list
            self.assertLessEqual(first.args[0], 1.5)
            self.assertLessEqual(last.args[0], 3)

    def test_slow_dns_cannot_start_late_connection(self):
        with (patch.object(server_database, "monotonic", return_value=4),
              patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 1433))]),
              patch.object(socket, "socket") as factory, self.assertRaises(TimeoutError)):
            server_database._connect("server", 1433, 3, threading.Event())
        factory.assert_not_called()

    def test_cancel_during_resolution(self):
        control = standalone.reader_processes.BatchControl()
        release = threading.Event()

        def resolve(*args, **kwargs):
            control.stop()
            release.wait(5)
            return []

        with patch.object(socket, "getaddrinfo", resolve):
            try:
                with self.assertRaises(standalone.reader_processes.OperationStopped):
                    control.run(server_database.check_connection, dict(dbms="MSSQLServer", server="server"))
            finally:
                release.set()


class ServerDatabase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.area = self.root / "Workspace"
        self.area.mkdir()
        self.folder = self.root / "8.3.27.1000"
        self.folder.mkdir()
        self.exe = self.folder / program("ibcmd-rs")
        self.stock = self.folder / program("ibcmd")
        self.held = self.folder / program("ibsrv")
        for path in (self.exe, self.stock):
            path.touch(mode=0o755)
        self.exe.write_bytes(b"fixture")
        self.mode("ok")
        (self.root / "child.py").write_text(CHILD, "utf8")
        (self.root / "source.xml").write_text(descriptor("Configuration", "Sample"), "utf8")
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / "profile"), ONEC_NO_LSP="1"))
        self.enterContext(storage.workspace_scope(SimpleNamespace(runtime=storage.runtime(self.area))))
        self.cert = self.enterContext(patch("sql_certificate.untrusted", return_value=False))
        self.enterContext(patch.object(fast_ibcmd, "BINARY", self.exe))
        self.enterContext(patch.object(fast_ibcmd, "available_memory", return_value=16 << 30))
        self.enterContext(patch.object(ibcmd_auth, "password_bytes", side_effect=lambda login:
                                (SQL_SECRET if "dbms" in login else LOGIN_SECRET).encode()))
        spawn = subprocess.Popen

        def fake(args, **options):
            programs = {self.exe: "ibcmd-rs", self.stock: "ibcmd", self.held: "ibsrv"}
            if args[0] in programs:
                tool = programs[args[0]]
                # -I ignores PYTHONUTF8. The CLI fixture writes Russian warnings to a pipe.
                return spawn([sys.executable, "-I", "-X", "utf8", "-B", self.root / "child.py", tool, *args[1:]], **options)
            return spawn(args, **options)

        self.enterContext(patch("subprocess.Popen", fake))
        self.probe = self.enterContext(patch.object(server_database, "check_connection"))
        self.platform = SimpleNamespace(platform_folder=lambda _: self.folder)
        self.base = dict(kind="server", name="Demo", server="cluster", ref="Demo", version="8.3.27",
                         fastExport=True, directRead=True,
                         database=dict(dbms="MSSQLServer", server="db,1433", name="Sample", user="Read", isolated=True))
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

    def test_only_initial_probe_limits_server_generation(self):
        self.base.update(fastExport=False, user="Jane")
        with patch.object(standalone.reader_processes, "run_batch",
                          wraps=standalone.reader_processes.run_batch) as run:
            self.export()
        self.assertEqual([call.kwargs["timeout"] for call in run.call_args_list], [60, None, None])
        self.assertTrue((self.target / "Configuration.xml").is_file())

    def test_cancel_final_server_generation(self):
        self.base.update(fastExport=False, user="Jane")
        communicate = ibcmd_auth.communicate

        def stop(process, password, timeout, **options):
            if (self.root / "exported").exists():
                self.assertIsNone(timeout)
                self.assertIs(self.activity.control.process, process)
                self.activity.control.stop()
                process.wait(timeout=5)
                return b"", b""
            return communicate(process, password, timeout, **options)

        with patch.object(ibcmd_auth, "communicate", stop), self.assertRaises(standalone.reader_processes.OperationStopped):
            self.export()
        self.assertIsNone(self.activity.control.process)
        self.assertEqual([args[1] for _, args in self.calls()], ["generation-id", "export"])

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
            self.assertIn("-W", args)
            self.assertNotIn("--trust-server-certificate", args)
            self.assertIn("--db-server=db,1433", args)
            self.assertIn("--db-name=Sample", args)
            self.assertIn("--db-user=Read", args)
        for log in (self.events, self.activity.snapshot()):
            self.assertIn("ibcmd-rs · config export · SQL Server", str(log))

    def test_form_events_without_login(self):
        self.mode("events")
        self.export()
        path = "CommonForms/Search/Ext/Form.xml"
        self.assertEqual((self.target / path).read_bytes(), b'<Form><Event name="OnChange"/>'
                         b'<Event name="cdf36690-e995-488f-877f-111111111111"/></Form>')
        self.assertTrue(any(e[0] == "warning" and path in e[1] for e in self.events))
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd-rs"] * 3)

    def test_cluster_form_events_with_login(self):
        self.mode("events")
        self.base.update(user="Jane")
        self.base["database"].pop("isolated")
        self.export()
        path = "CommonForms/Search/Ext/Form.xml"
        self.assertIn(b"cdf36690-e995-488f-877f-111111111111", (self.target / path).read_bytes())
        self.assertTrue(any(e[0] == "warning" and path in e[1] and "кластер" in e[1] for e in self.events))
        self.assertTrue(self.activity.fast_exported)
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd-rs"] * 3)

    def test_fast_server_verification_waits_like_export(self):
        with patch.object(fast_ibcmd.reader_processes, "run_batch",
                          wraps=fast_ibcmd.reader_processes.run_batch) as run:
            project_setup.verify_generation(self.folder, self.base, "", self.activity, "a" * 40, scanning=True)
        self.assertIsNone(run.call_args.kwargs["timeout"])

    def test_form_events_with_login(self):
        self.mode("events")
        self.base["user"] = "Jane"
        self.export()
        calls = self.calls()
        self.assertEqual([tool for tool, _ in calls], ["ibcmd-rs", "ibcmd-rs", "ibcmd", "ibcmd-rs"])
        self.assertEqual(calls[2][1][:3], ["config", "export", "objects"])
        self.assertIn("--request-db-pwd", calls[2][1])
        self.assertEqual((self.target / "CommonForms/Search/Ext/Form.xml").read_bytes(),
                         b'<Form><Event name="BeforeWrite"/></Form>')

    def test_server_without_fast_setting_uses_stock(self):
        self.base.pop("fastExport")
        self.base["user"] = "Jane"
        with patch.object(fast_ibcmd, "check_reader", side_effect=AssertionError):
            project_setup.check_database(self.platform, self.base)
            self.assertEqual(project_setup.list_extensions(self.platform, self.base), ["Addon"])
            self.export()
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd"] * 5)
        self.cert.assert_not_called()

    def test_stock_reader_selected(self):
        from platform1c import connection
        row = dict(self.base, user="Jane", fastExport=False)
        self.base = connection(row)
        server_database.configure(self.base, row, None)
        self.assertFalse(self.base["fastExport"])
        with patch.object(fast_ibcmd, "check_reader", side_effect=AssertionError):
            project_setup.check_database(self.platform, self.base)
            self.assertEqual(project_setup.list_extensions(self.platform, self.base), ["Addon"])
            self.export()
        self.cert.assert_not_called()
        calls = self.calls()
        self.assertEqual([args[1] for _, args in calls], ["generation-id", "extension", "generation-id", "export", "generation-id"])
        for tool, args in calls:
            self.assertEqual(tool, "ibcmd")
            for value in ("--db-server=db,1433", "--db-name=Sample", "--db-user=Read", "--request-db-pwd", "--user=Jane"):
                self.assertIn(value, args)
        self.assertNotIn("Вместо ibcmd-rs", str(self.events))

    def test_fallback(self):
        self.base.update(user="Jane")
        self.base["database"].update(dbms="PostgreSQL", server="pg:55433")
        self.mode("fallback")
        self.export()
        calls = self.calls()
        self.assertEqual([tool for tool, _ in calls], ["ibcmd-rs", "ibcmd", "ibcmd", "ibcmd"])
        for tool, args in calls:
            self.assertIn("--dbms=PostgreSQL", args)
            self.assertIn("--db-server=pg port=55433" if tool == "ibcmd" else "--db-server=pg:55433", args)
            self.assertIn("--request-db-pwd" if tool == "ibcmd" else "-W", args)
            self.assertNotIn("--trust-server-certificate", args)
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
            ("UnknownIssuer", "Доверять сертификату сервера"),
            ("invalid peer certificate", "Доверять сертификату сервера"),
            ("SSL Provider: The certificate chain was issued by an authority that is not trusted", "Доверять сертификату сервера"),
            ("18456", "пароль СУБД"), ("28P01", "пароль СУБД"),
            ("connection refused", "недоступен"), ("permission denied", "SELECT"),
            ("requires visible storage definitions", "VIEW DEFINITION"), ("4060", "Имя базы в СУБД"),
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

    def test_platform_connection_errors(self):
        self.base.update(user="Jane", fastExport=False)
        for error, field in (
            ("База данных отсутствует в сервере баз данных", "Имя базы в СУБД"),
            ("Не найдена база данных", "Имя базы в СУБД"),
            ("Соединение с сервером баз данных разорвано администратором", "Сервер СУБД"),
            ("Could not open a connection to SQL Server", "Сервер СУБД"),
            ("отверг запрос на подключение", "Сервер СУБД"),
        ):
            self.mode("error " + error)
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, f'"{field}"') as caught:
                project_setup.check_database(self.platform, self.base)
            self.no_secrets(caught.exception)
            self.assertNotIn("Код завершения", str(caught.exception))

    def test_unreachable_server_does_not_start_reader(self):
        self.probe.side_effect = ValueError("offline")
        with self.assertRaisesRegex(ValueError, "offline"):
            project_setup.check_database(self.platform, self.base)
        self.probe.assert_called_once_with(self.base["database"])
        self.assertFalse((self.root / "calls").exists())

    def test_signed_exit_code(self):
        self.base.update(user="Jane", fastExport=False)
        result = subprocess.CompletedProcess([], 4294967295, b"", b"")
        returned = []
        with patch.object(standalone.reader_processes, "run_batch", return_value=result):
            with self.assertRaisesRegex(ValueError, "Код завершения -1"):
                standalone.read_server(self.folder, self.base, "generation-id", on_return=returned.append)
        self.assertEqual(returned, [-1])

    def test_save_between_server_connections_cannot_publish(self):
        # Simulate a save after the first read returns, before the export connects.
        read = fast_ibcmd._read
        sequence = []

        def save(*args, **options):
            target = args[3]
            if target is None and not sequence:
                self.assertIsNone(options.get("on_started"))
                first = read(*args, **options)
                sequence.append(("first", first.strip()))
                self.mode("saved")
                return first
            if target is not None:
                self.assertEqual(sequence, [("first", b"a" * 40)])
                sequence.append(("export", None))
                return read(*args, **options)
            second = read(*args, **options)
            sequence.append(("second", second.strip()))
            return second

        def run():
            with project_setup.export_projects(self.folder, self.base, self.root, {"": self.target}, self.activity):
                self.fail("a changed generation reached registration")

        with patch.object(fast_ibcmd, "_read", save), self.assertRaisesRegex(ValueError, "Повторите импорт"):
            self.activity.control.run(run)
        self.assertEqual(sequence, [("first", b"a" * 40), ("export", None), ("second", b"b" * 40)])
        self.assertFalse(self.target.exists())
        self.assertFalse(list(storage.temp_parent().iterdir()))
        self.assertEqual([args[2] for _, args in self.calls()], ["generation-id", "export", "generation-id"])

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
        self.assertEqual(len(list((ws.runtime / "imports").rglob("partial"))), 1)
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

    def test_certificate_before_login(self):
        self.cert.return_value = True
        with self.assertRaisesRegex(ValueError, "ibcmd-rs.*Доверять сертификату сервера"):
            project_setup.check_database(self.platform, self.base)
        self.assertFalse((self.root / "calls").exists())
        self.base["database"]["trustServerCertificate"] = True
        project_setup.check_database(self.platform, self.base)
        self.cert.assert_called_once_with("db,1433")
        self.assertIn("--trust-server-certificate", self.calls()[0][1])

    def test_missing_optional_reader(self):
        self.exe.unlink()
        with self.assertRaises(ValueError) as error:
            project_setup.check_database(self.platform, self.base)
        self.assertIn(f"скачайте ibcmd-rs {fast_ibcmd.VERSION}", str(error.exception))
        self.assertIn("пользователя 1С", str(error.exception))

    def test_memory_boundary(self):
        with patch.object(fast_ibcmd, "available_memory", return_value=(5 << 30) - 1):
            for operation in (project_setup.check_database, project_setup.list_extensions):
                with self.assertRaisesRegex(ValueError, "(?s)ibcmd-rs.*памяти.*ibcmd .*пользователя 1С"):
                    operation(self.platform, self.base)
            self.base.update(user="Jane")
            self.base["database"]["isolated"] = False
            with self.assertRaisesRegex(ValueError, "(?s)ibcmd-rs.*памяти.*ibcmd .*кластера"):
                self.export()
            self.assertIn("памяти", str(self.events))
            self.assertFalse((self.root / "calls").exists())
        with patch.object(fast_ibcmd, "available_memory", return_value=5 << 30):
            project_setup.check_database(self.platform, self.base)
        self.assertEqual(self.calls()[0][0], "ibcmd-rs")

    def test_without_stock(self):
        self.stock.unlink()
        project_setup.check_database(self.platform, self.base)
        self.assertEqual(project_setup.list_extensions(self.platform, self.base), ["Addon"])
        self.export()
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd-rs"] * 5)

    def test_unproven_build(self):
        self.folder = self.root / "8.5.4.2145"
        self.folder.mkdir()
        self.stock = self.folder / program("ibcmd")
        self.stock.touch(mode=0o755)
        self.base.update(version=self.folder.name, fastExport=True, user="Jane")
        project_setup.check_database(self.platform, self.base)
        self.assertEqual(project_setup.list_extensions(self.platform, self.base), ["Addon"])
        self.export()
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd"] * 5)
        self.cert.assert_not_called()

    def test_unavailable_version(self):
        self.base["version"] = "8.5.1"
        for operation in (project_setup.check_database, project_setup.list_extensions):
            with self.assertRaisesRegex(ValueError, "(?s)ibcmd-rs.*8.3.27.*ibcmd .*пользователя 1С"):
                operation(self.platform, self.base)
        self.assertFalse((self.root / "calls").exists())

    def test_existing_folder(self):
        self.target.mkdir()
        self.export()
        self.assertTrue((self.target / "Configuration.xml").is_file())
        self.assertEqual([tool for tool, _ in self.calls()], ["ibcmd-rs"] * 3)
        with self.assertRaisesRegex(ValueError, "пустую папку"):
            project_setup.export(self.folder, self.base, self.target)
        self.assertTrue((self.target / "Configuration.xml").is_file())

    def test_certificate(self):
        self.base["database"]["trustServerCertificate"] = True
        self.export()
        project_setup.list_extensions(self.platform, self.base)
        for tool, args in self.calls():
            self.assertEqual(tool, "ibcmd-rs")
            self.assertIn("--trust-server-certificate", args)
        self.assertNotIn("--trust-server-certificate", server_database.parameters(self.base)[0])

    def test_help_warning(self):
        base = dict(self.base, user="Jane", useStandalone=True, directRead=False)
        self.mode("help")
        warnings = standalone.run(self.folder, base, "config", "import")
        self.assertTrue(warnings)
        self.no_secrets(warnings)
        with self.assertRaisesRegex(ValueError, "ibcmd"):
            standalone.run(self.folder, base, "config", "apply")
        self.calls()

    def check_diagnostic(self, exc):
        for value in (str(exc), exc.output, exc.details):
            self.no_secrets(value)
            for private in ("Jane", "Read", "db,1433"):
                self.assertNotIn(private, value)
            self.assertIn("Ext/Form.xml:17", value)

    def test_diagnostic_keeps_file_names(self):
        base = dict(self.base, user="Jane")
        password = 'a"b\\c'
        output = "Read db,1433 Jane " + json.dumps(password) + " ReadOnly/Ext/Form.xml:17"
        self.assertEqual(server_database.diagnostic(base, output, passwords=(password.encode(),)),
                         '[…] […] […] "[…]" ReadOnly/Ext/Form.xml:17')

    def test_import_diagnostic(self):
        base = dict(self.base, user="Jane", useStandalone=True, directRead=False)
        catalog = "СертификатыКлючейТест"
        for name in (catalog, "Timeout", "Certificate"):
            path = f"Catalogs/{name}/Forms/Item/Ext/Form.xml:17"
            message = path + " invalid element"
            self.mode("error db,1433 Read Jane " + message)
            with self.subTest(name=name), self.assertRaisesRegex(PlatformFailure, "ibcmd .*Проверьте состояние") as caught:
                standalone.run(self.folder, base, "config", "import")
            self.check_diagnostic(caught.exception)
            self.assertIn(message, str(caught.exception))
            self.assertIsNone(server_database.problem(message.replace("/", "\\"), reading=False))
        self.assertIsNone(server_database.problem("Ошибка загрузки реквизита Сертификат", reading=False))
        self.calls()

    def test_recognized_write_failure_keeps_diagnostic(self):
        base = dict(self.base, user="Jane", useStandalone=True, directRead=False)
        self.mode("error permission denied\ndb,1433 Read Jane Ext/Form.xml:17 invalid element")
        with self.assertRaisesRegex(PlatformFailure, "Недостаточно прав в СУБД") as caught:
            standalone.run(self.folder, base, "config", "import")
        self.check_diagnostic(caught.exception)
        self.calls()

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

    def held_base(self):
        return command_connection(dict(self.base, user="Jane", useStandalone=True, keepConnection=True),
                                  {"command": "update"})

    def test_held_postgres(self):
        self.base["database"].update(dbms="PostgreSQL", server="pg:55433")
        connection, _ = self.held_connection([])
        connection.ensure(self.folder, self.held_base())
        connection.close()
        (tool, args), = self.calls()
        self.assertEqual(tool, "ibsrv")
        self.assertIn("--db-server=pg port=55433", args)

    def held_connection(self, commands):
        transport = Mock()
        transport.proc.poll.return_value = None

        def reply(*args, **options):
            if "probe" in options:
                (transport.root / "users" / options["probe"]).mkdir(parents=True)
            if "port" in options:
                self.assertEqual(options["user"], "Jane")
                self.assertEqual(options["password"], LOGIN_SECRET)
            command = options.get("command", "")
            if command:
                commands.append(command)
            if "dump-config" in command:
                return [{"type": "error", "message": "full export is required " + SQL_SECRET}]
            if "load-config" in command:
                if "--partial" in command:
                    return [{"type": "error", "message": "db,1433 Jane Read " + SQL_SECRET + LOGIN_SECRET,
                             "body": [{"type": "loading-issue", "body": {"message": "Ext/Form.xml:17 invalid element"}}]}]
                return [{"type": "error", "message": "exclusive access " + SQL_SECRET + LOGIN_SECRET}]
            return [{"type": "success", "body": "a" * 40}]

        transport.request.side_effect = reply

        def fake_ssh(root):
            transport.root = root
            return transport

        connection = WorkspaceConnection(Mock())
        self.addCleanup(connection.close)
        self.enterContext(patch("platform_session.DesignerTransport", fake_ssh))
        return connection, transport

    def test_held_server(self):
        base = self.held_base()
        commands = []
        connection, transport = self.held_connection(commands)
        session = connection.ensure(self.folder, base)
        self.assertIsNotNone(session)
        self.assertIs(connection.ensure(self.folder, base), session)
        for key in ("server", "name", "user", "protectedPassword"):
            other = dict(base, database=dict(base["database"], **{key: "other"}))
            self.assertFalse(session.matches(other))
        with session_scope(session):
            execution = current_execution(base)
            self.assertTrue(execution.ibsrv)
            common = ["/S", "cluster", "/N", "Jane"]
            for client, address in (("managed", ""), ("thin", "http://other:1550")):
                with self.assertRaisesRegex(ValueError, "ibsrv.*тонкий клиент"):
                    execution.debug_target(self.folder, client, common, address, "")
            self.assertEqual(execution.debug_target(self.folder, "thin", common, "", ""),
                             (session.debug_url, "BetterTools", session))
            self.assertEqual(common, ["/WS", session.client_url, "/N", "Jane"])
            for _ in range(2):
                self.assertEqual(project_setup.generation_id(self.folder, base, "", None, ""), "a" * 40)
            self.assertEqual(commands.count("config generation-id"), 3)
            session.execute(["/UpdateDBCfg", "-SessionTerminate", "force", "-Extension", "Addon"])
            self.assertIn("--dynamic-disable --session-terminate=disable --extension=Addon", commands[-1])
            source = session.root / "files"
            source.mkdir()
            with self.assertRaisesRegex(ValueError, "ibsrv.*занята") as caught:
                session.execute(["/LoadConfigFromFiles", source])
            self.no_secrets(caught.exception)
            source.mkdir()
            listing = session.root / "partial.txt"
            listing.write_text("CommonForms/Search.xml", "utf8")
            with self.assertRaisesRegex(PlatformFailure, "ibsrv") as caught:
                session.execute(["/LoadConfigFromFiles", source, "-listFile", listing])
            self.check_diagnostic(caught.exception)
            self.assertIn("CommonForms/Search.xml", caught.exception.details)
            update = Update.__new__(Update)
            update.baselines = {}
            args = (self.folder, base, session.root, 0, "", "", SimpleNamespace(text="<Index/>"), None)
            self.assertIsNone(update.agent_changes(*args))
            self.assertIn("--get-changes", commands[-1])
            with patch("infobase_sync.export") as full, patch("infobase_sync.VersionIndex.read") as index:
                self.assertIs(update.read_delta(*args), index.return_value)
                full.assert_called_once()
            self.assertIn("--update", commands[-1])

            def crash(*args, **kwargs):
                session.process.kill()
                session.process.wait()
                raise OSError("connection closed")

            transport.request.side_effect = crash
            source.mkdir()
            for flags, action in ((["/LoadConfigFromFiles", source], "загрузки"), (["/UpdateDBCfg"], "применения")):
                with self.assertRaisesRegex(ValueError, "ibsrv.*завершился во время " + action + ".*состояние базы"):
                    session.execute(flags)
            with self.assertRaisesRegex(ValueError, "ibsrv.*Держать соединение"):
                session.execute(["/GetConfigGenerationID"])
        connection.close()
        (tool, args), = self.calls()
        self.assertEqual(tool, "ibsrv")
        for value in ("--dbms=MSSQLServer", "--db-user=Read", "--db-name=Sample", "--db-server=db,1433",
                      "--request-db-pwd", "--schedule-jobs=no"):
            self.assertIn(value, args)
        self.assertFalse(any(a.startswith(("--db-path", "--user=")) for a in args))
        self.no_secrets(commands)

    def test_failed_held_connection(self):
        events = Mock()
        connection = WorkspaceConnection(events)
        self.addCleanup(connection.close)
        with patch("platform_session.PlatformSession", side_effect=OSError(SQL_SECRET)):
            with self.assertRaisesRegex(ValueError, "ibsrv.*Держать соединение") as error:
                connection.ensure(self.folder, self.held_base())
        self.no_secrets([error.exception, events.mock_calls])
        self.assertIsNone(connection.session)
        self.assertFalse((self.root / "calls").exists())

    def test_designer(self):
        for command in ("update", "debug", "extension"):
            base = command_connection(self.base, {"command": command})
            self.assertNotIn("database", base)
            self.assertNotIn("useStandalone", base)
        with self.assertRaises(ValueError):
            standalone.read_server(self.folder, self.base, "import")
        self.assertFalse((self.root / "calls").exists())
