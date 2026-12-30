"""Read-only file exports with a real child process and a stand-in for the platform."""

from hashlib import sha256
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import json
import os
import subprocess
import sys
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]

import app
from check_forms import descriptor
import fast_ibcmd
import ibcmd_auth
from infobase_sync import Update
from platform1c import command_connection, connection
from platform_execution import IbcmdBatch
from platform_paths import program
from process_log import ProcessLog
import project_setup
import reader_processes
import standalone
import storage


FORM = "Catalogs/Items/Forms/Edit/Ext/Form.xml"
KNOWN = b"fe115cc8-9e33-4684-a166-bd5136fe7a9f"
OTHER = b"019d7b0a-ddd5-4444-9fdd-111111111111"
EVENT = b'<Event name="' + KNOWN + b'">Handler</Event>'
CHILD = """
from pathlib import Path
import json, os, sys, time

root = Path(__file__).parent
args = sys.argv[2:]
with Path(sys.argv[1]).open("x", encoding="utf8") as out:
    print(json.dumps([args, os.getcwd(), dict(os.environ)]), file=out)
mode = (root / "mode").read_text()
if mode in ("pair", "abort", "cancel_pair"):
    (root / (args[2] + ".started")).touch()
    limit = time.monotonic() + 5
    while not all((root / (op + ".started")).exists() for op in ("export", "generation-id")):
        if time.monotonic() >= limit:
            sys.exit(51)
        time.sleep(0.01)
    if mode == "cancel_pair" or mode == "abort" and args[2] == "export":
        time.sleep(60)
    if mode == "abort":
        sys.exit(11)
if mode == "cancel" and args[2] == "export":
    (root / "sleeping").touch()
    time.sleep(60)
if args[2] == "generation-id":
    print("unknown" if mode == "format" else ("b" if mode == "change" and (root / "export").exists() else "a") * 40)
else:
    assert args[2] == "export"
    target = Path(args[-1])
    target.mkdir()
    (root / "export").touch()
    for name in ("Configuration.xml", "ConfigDumpInfo.xml"):
        if mode != name:
            (target / name).write_bytes((root / name).read_bytes())
    if (root / "Form.xml").exists():
        form = target / "Catalogs/Items/Forms/Edit/Ext/Form.xml"
        form.parent.mkdir(parents=True)
        form.write_bytes((root / "Form.xml").read_bytes())
    if mode == "error":
        print("[ERROR] cannot export", file=sys.stderr)
    if mode == "exit":
        sys.exit(2)
"""


class FastExport(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.area = self.root / "workspace"
        self.area.mkdir()
        self.folder = self.root / "8.3.27.1000"
        self.folder.mkdir()
        (self.folder / program("ibcmd")).touch(mode=0o755)
        db = self.root / "file base"
        db.mkdir()
        (db / "1Cv8.1CD").write_bytes(b"fixture")
        self.base = dict(kind="file", folder=str(db), version=self.folder.name, name="Base", useStandalone=True, fastExport=True)
        self.out = self.root / "out"
        self.events = []
        self.activity = ProcessLog(lambda _: None, "import", 1, event=lambda *args: self.events.append(args))
        self.activity.importing = True
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / "profile"),
                                     IBCMD_RS_CONFIG="unwanted", IBCMD_RS_WORKERS="333", IBCMD_DB_PSW="test-only-secret"))
        self.enterContext(storage.workspace_scope(SimpleNamespace(runtime=storage.runtime(self.area))))
        self.exe = self.root / program("ibcmd-rs")
        self.exe.touch(mode=0o755)
        self.exe.write_bytes(b"fixture")
        (self.root / "child.py").write_text(CHILD, "utf8")
        (self.root / "Configuration.xml").write_text(descriptor("Configuration", "Fixture"), "utf8")
        (self.root / "ConfigDumpInfo.xml").write_text("<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>", "utf8")
        self.mode("ok")
        self.stock = []
        spawn = subprocess.Popen
        sequence = count()

        def fake(args, **options):
            if args[0] == self.exe:
                # Generation and export can start together. Separate records preserve launch order.
                record = self.root / f"call-{next(sequence):04d}.json"
                return spawn([sys.executable, "-I", "-B", self.root / "child.py", record, *args[1:]], **options)
            if args[0] != self.folder / program("ibcmd"):
                return spawn(args, **options)
            self.stock.append(args)
            if "objects" in args:
                target = Path(next(a[6:] for a in args[1:] if str(a).startswith("--out=")))
                (target / FORM).parent.mkdir(parents=True)
                (target / FORM).write_bytes(b'<Form><Event name="BeforeWrite">Other</Event></Form>')
                (target / "ConfigDumpInfo.xml").write_bytes(b"partial")
            elif "export" in args:
                target = next(item for item in args[1:] if isinstance(item, Path))
                self.assertFalse(target.exists())
                target.mkdir()
                (target / "stock").touch()
            text = "authentication failed" if "--user=incorrect" in args else "a" * 40
            return spawn([sys.executable, "-I", "-c", f"print({text!r})"], **options)

        self.enterContext(patch("subprocess.Popen", fake))
        self.enterContext(patch.object(fast_ibcmd, "BINARY", self.exe))
        self.enterContext(patch.object(fast_ibcmd, "available_memory", return_value=16 << 30))
        self.enterContext(patch("ibcmd_auth.password_bytes", side_effect=lambda b: b"test-only-secret" if b.get("user") else None))

    def mode(self, value):
        (self.root / "mode").write_text(value, "utf8")

    def calls(self):
        return [json.loads(path.read_text("utf8")) for path in sorted(self.root.glob("call-*.json"))]

    def read(self, name=""):
        def run():
            with project_setup.import_generation(self.folder, self.base, name, self.activity) as value:
                self.activity.step("Export", "ibcmd config export")
                project_setup.export(self.folder, self.base, self.out, extension=name, on_return=self.activity.returned)
            return value
        return self.activity.control.run(run)

    def test_read_without_login(self):
        self.assertEqual(self.read(), "a" * 40)
        self.assertFalse(self.stock)
        self.assertEqual([row[0][2] for row in self.calls()], ["generation-id", "export", "generation-id"])
        self.assertIn("ibcmd-rs · config export", [s["command"] for s in self.activity.steps])
        for args, cwd, env in self.calls():
            self.assertEqual(args[:2], ["infobase", "config"])
            self.assertEqual(args[3:5], ["--platform=8.3.27", "--db-path=" + self.base["folder"]])
            self.assertEqual(len(args), 6 if args[2] == "export" else 5)
            self.assertFalse(any(k.upper().startswith("IBCMD") for k in env))
            self.assertEqual(env["HOME"], cwd)
            self.assertEqual(env["APPDATA"], cwd)
            self.assertTrue(Path(cwd).is_relative_to(storage.temp_parent()))
            self.assertFalse(Path(cwd).exists())

    def test_saved_login_used_by_next_write(self):
        self.base.update(user="incorrect", protectedPassword="stored", keepConnection=True)
        self.assertEqual(self.read(), "a" * 40)
        self.assertFalse(self.stock)
        self.assertNotIn("incorrect", str(self.calls()))
        self.assertNotIn("test-only-secret", str(self.calls()))
        with self.assertRaisesRegex(ibcmd_auth.LoginError, "Проверьте логин"):
            standalone.run(self.folder, self.base, "config", "import", self.out)
        self.assertEqual(self.stock[0][1:3], ["config", "import"])
        self.assertNotIn("test-only-secret", str(self.stock))
        self.assertEqual(len(self.calls()), 3)

    def test_import_with_kept_connection(self):
        (self.root / "Form.xml").write_bytes(b"<Form>" + EVENT + b"</Form>")
        ws = app.Workspace(app.Dump(self.area))
        self.addCleanup(ws.close)
        ws.platform.versions = {self.folder.name: self.folder}
        outside = self.root / "outside"
        outside.mkdir()
        request = dict(op="databaseImport", revision=ws.state["revision"], path=str(outside),
                       base=dict(self.base, user="incorrect", password="test-only-secret", keepConnection=True),
                       extensions=[], label="Imported", bind=True)
        expected = b"<Form>" + EVENT.replace(KNOWN, b"OnChange") + b"</Form>"

        with patch("ibcmd_auth.set_password", side_effect=lambda b, _: b.update(protectedPassword="stored")), \
                patch("project_setup.rename_new") as rename, \
                patch.object(ws, "start_main_connection") as connect:
            ws.change(request)
            deadline = time.monotonic() + 10
            while ws.busy() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(ws.platform.progress["state"], "done", ws.platform.progress)
            rename.assert_not_called()
            connect.assert_not_called()
        self.assertFalse(self.stock)
        self.assertTrue((outside / "Imported/cf/Configuration.xml").is_file())
        binding, = ws.state["apps"]
        self.assertEqual((outside / "Imported/cf" / FORM).read_bytes(), expected)
        snapshot = Update(ws, binding, ws.state["projects"], {"command": "update"}).saved("")
        self.assertEqual(snapshot["files"][FORM], sha256(expected).hexdigest())
        self.assertTrue(binding["base"]["keepConnection"])
        self.assertEqual(binding["base"]["protectedPassword"], "stored")
        self.assertIn("Логин и пароль проверит 1С", str(ws.events.read(0)))
        key = binding["id"]
        with patch("platform_session.PlatformSession", side_effect=ibcmd_auth.LoginError(1)) as session:
            ws.change(dict(op="run", revision=ws.state["revision"], command="update", id=key, confirm=key))
            deadline = time.monotonic() + 10
            while ws.busy() and time.monotonic() < deadline:
                time.sleep(0.02)
            session.assert_called_once()
        self.assertEqual(ws.platform.progress["state"], "error", ws.platform.progress)
        self.assertIn("Проверьте логин и пароль 1С в свойствах приложения", ws.platform.progress["message"])
        self.assertTrue(self.stock)
        self.assertEqual([row[0][2] for row in self.calls()], ["generation-id", "export", "generation-id"])

    def test_event_preserves_bytes(self):
        before = b'\xef\xbb\xbf<Form>\r\n<!--' + EVENT + b'--><![CDATA[' + EVENT + b']]><Table>\r\n'
        after = b'</Table><Other name="' + KNOWN + b'"/></Form>\r\n'
        (self.root / "Form.xml").write_bytes(before + EVENT + EVENT.replace(KNOWN, KNOWN.upper()) + after)
        self.read()
        self.assertEqual((self.out / FORM).read_bytes(), before + EVENT.replace(KNOWN, b"OnChange") * 2 + after)
        self.assertFalse(self.stock)
        self.assertFalse(self.events)

    def test_unknown_event_without_login(self):
        unknown = EVENT.replace(KNOWN, OTHER)
        (self.root / "Form.xml").write_bytes(b"<Form>" + EVENT + unknown + b"</Form>")
        self.read()
        self.assertEqual((self.out / FORM).read_bytes(), b"<Form>" + EVENT.replace(KNOWN, b"OnChange") + unknown + b"</Form>")
        self.assertFalse(self.stock)
        (level, message), = self.events
        self.assertEqual(level, "warning")
        self.assertIn(FORM, message)
        self.assertIn(OTHER.decode(), message)
        self.assertIn("логин 1С", message)

    def test_unknown_event_with_login(self):
        self.base.update(user="Tester")
        (self.root / "Form.xml").write_bytes(b"<Form>" + EVENT.replace(KNOWN, OTHER) * 2 + b"</Form>")
        self.read()
        args, = self.stock
        self.assertEqual(args[1:4], ["config", "export", "objects"])
        self.assertIn("Catalog.Items.Form.Edit", args)
        self.assertIn("--user=Tester", args)
        self.assertEqual((self.out / FORM).read_bytes(), b'<Form><Event name="BeforeWrite">Other</Event></Form>')
        self.assertEqual((self.out / "ConfigDumpInfo.xml").read_bytes(), (self.root / "ConfigDumpInfo.xml").read_bytes())
        self.assertEqual([row[0][2] for row in self.calls()], ["generation-id", "export", "generation-id"])
        self.assertFalse(self.activity.fast_exported)

    def test_import_after_stock_form_recovery(self):
        self.base.update(user="Tester")
        (self.root / "Form.xml").write_bytes(b"<Form>" + EVENT.replace(KNOWN, OTHER) + b"</Form>")
        target = self.root / "New"
        hashes = {}

        def publish():
            with project_setup.export_projects(self.folder, self.base, self.root, {"": target / "cf"},
                                               self.activity, hashes=hashes):
                self.assertTrue((target / "cf" / FORM).is_file())

        with patch("project_setup.publication_inventory", wraps=project_setup.publication_inventory) as walk:
            self.activity.control.run(publish)
        data = (target / "cf" / FORM).read_bytes()
        self.assertEqual(data, b'<Form><Event name="BeforeWrite">Other</Event></Form>')
        count = sum(args[2] == "generation-id" for args, _, _ in self.calls())
        if hasattr(project_setup.core, "export_tree"):
            walk.assert_not_called()
            self.assertEqual(count, 3)
            self.assertEqual(hashes[""][FORM][1], sha256(data).hexdigest())
            self.assertEqual(set(hashes[""]), {"Configuration.xml", FORM})
        else:
            self.assertEqual(count, 2)
            self.assertFalse(hashes)

    def test_import_plan(self):
        def run():
            self.activity.step("Import", "ibcmd config export")
            return IbcmdBatch().run(self.folder, self.base, [], "Import", standalone.export_args(self.out),
                                    self.activity, self.activity.event)

        self.assertEqual(self.activity.control.run(run), ["ibcmd-rs · Import"])
        self.assertTrue((self.out / "Configuration.xml").is_file())
        self.assertFalse(self.stock)

    def test_generation_changed(self):
        self.mode("change")
        with self.assertRaisesRegex(ValueError, "Повторите импорт"):
            self.read()
        self.assertFalse(self.stock)

    def paired_export(self):
        with storage.temporary_directory() as work:
            family = fast_ibcmd.check_reader(self.folder, self.base)
            return self.activity.control.run(fast_ibcmd.parallel_export, family, self.base, work, self.out, self.activity)

    def test_export_and_generation_overlap(self):
        self.mode("pair")
        with patch.object(reader_processes, "run_batch", wraps=reader_processes.run_batch) as run:
            self.assertEqual(self.paired_export(), "a" * 40)
            first, export = run.call_args_list
            self.assertEqual(first.kwargs["timeout"], 120)
            self.assertIsNone(export.kwargs["timeout"])
        self.assertTrue((self.out / "Configuration.xml").is_file())
        step = self.activity.current
        self.assertEqual(step["engine"], "ibcmd-rs")
        self.assertTrue(step["exporting"])
        self.assertEqual(step["files"], sum(file.is_file() for file in self.out.rglob("*")))
        self.assertIn("Проверка версии в базе", self.activity.steps[0]["title"])
        self.assertEqual(sorted(row[0][2] for row in self.calls()), ["export", "generation-id"])

    def test_generation_while_hashing_shares_disk_bandwidth(self):
        with patch.object(reader_processes, "run_batch", wraps=reader_processes.run_batch) as run:
            self.activity.control.run(project_setup.prepare_export, self.folder, self.base, self.root,
                                      self.out, "", self.activity, 2)
        limits = [call.kwargs["timeout"] for call in run.call_args_list if "generation-id" in call.args[0]]
        self.assertEqual(limits, [120, 120] if hasattr(project_setup.core, "export_tree") else [60, 60])

    def test_memory_for_one_reader_keeps_fast_export_sequential(self):
        with (patch.object(fast_ibcmd, "available_memory", return_value=2 << 30),
              patch.object(reader_processes, "run_batch", wraps=reader_processes.run_batch) as run):
            self.assertTrue(fast_ibcmd.ready(self.folder, self.base, self.activity))
            self.assertEqual(self.paired_export(), "a" * 40)
            first, export = run.call_args_list
            self.assertIsNone(first.kwargs.get("on_started"))
            self.assertEqual(first.kwargs["timeout"], 60)
            self.assertIsNone(export.kwargs["timeout"])
        self.assertEqual([args[2] for args, *_ in self.calls()], ["generation-id", "export"])
        self.assertFalse(self.stock)

    def test_first_query_failure_stops_export(self):
        self.mode("abort")
        with self.assertRaisesRegex(fast_ibcmd.Unavailable, "11"):
            self.paired_export()
        self.assertTrue((self.root / "export.started").exists())
        self.assertFalse(self.out.exists())
        self.activity.control.check()
        self.assertIsNone(self.activity.control.child)
        self.assertFalse(list(storage.temp_parent().iterdir()))

    def test_stop_both_commands(self):
        self.mode("cancel_pair")
        stopped = []

        def cancel():
            until = time.monotonic() + 8
            while time.monotonic() < until:
                if all((self.root / (op + ".started")).exists() for op in ("export", "generation-id")):
                    control = self.activity.control
                    stopped.extend([control.process, control.child.process])
                    break
                time.sleep(0.01)
            self.activity.control.stop()

        thread = threading.Thread(target=cancel)
        thread.start()
        try:
            with self.assertRaises(reader_processes.OperationStopped):
                self.paired_export()
        finally:
            thread.join()
        self.assertEqual(len(stopped), 2)
        self.assertTrue(all(process.poll() is not None for process in stopped))
        self.assertFalse(self.stock)

    def test_cancel(self):
        self.mode("cancel")
        stopped = []
        def cancel():
            until = time.monotonic() + 8
            while time.monotonic() < until and not (self.root / "sleeping").exists():
                time.sleep(0.01)
            stopped.append(self.activity.control.process)
            self.activity.control.stop()
        thread = threading.Thread(target=cancel)
        thread.start()
        with self.assertRaises(reader_processes.OperationStopped):
            self.read()
        thread.join()
        self.assertIsNotNone(stopped[0].poll())
        self.assertFalse(self.stock)

    def test_fast_export_failure(self):
        for mode in ("error", "exit", "Configuration.xml", "ConfigDumpInfo.xml", "format"):
            with self.subTest(mode=mode):
                self.mode(mode)
                self.stock.clear()
                self.events.clear()
                self.out = self.root / ("output-" + mode)
                self.activity = ProcessLog(lambda _: None, "read", 1, event=lambda *args: self.events.append(args))
                self.assertEqual(self.read(), "a" * 40)
                self.assertTrue((self.out / "stock").is_file())
                self.assertIn("ibcmd-rs", str(self.events))
                self.assertEqual(self.stock[-1][1:3], ["config", "generation-id"])
                self.assertEqual(list(storage.temp_parent().iterdir()), [])

    def test_extension_stays_stock(self):
        self.read("Addon")
        self.assertFalse(self.calls())
        self.assertTrue(all("--extension=Addon" in args for args in self.stock))
        self.assertEqual(len(self.stock), 3)

    def test_missing_setting_keeps_stock_reader(self):
        self.base.pop("fastExport")
        self.base = command_connection(self.base, {"command": "update"})
        with patch.object(fast_ibcmd, "check_reader", side_effect=AssertionError):
            self.assertEqual(self.read(), "a" * 40)
        self.assertFalse(self.calls())
        self.assertEqual(len(self.stock), 3)

    def test_explicit_preference_survives_command_selection(self):
        self.base = command_connection(connection(self.base), {"command": "update"})
        self.assertIs(self.base["fastExport"], True)
        self.read()
        self.assertEqual([args[2] for args, *_ in self.calls()], ["generation-id", "export", "generation-id"])
        self.assertFalse(self.stock)

    def test_setting(self):
        self.base = connection(dict(self.base, fastExport=False))
        self.assertFalse(command_connection(self.base, {"command": "update"})["fastExport"])
        self.read()
        self.assertFalse(self.calls())
        self.assertEqual(len(self.stock), 3)

    def test_without_stock(self):
        (self.folder / program("ibcmd")).unlink()
        self.assertEqual(self.read(), "a" * 40)
        self.assertEqual([row[0][2] for row in self.calls()], ["generation-id", "export", "generation-id"])
        self.assertFalse(self.stock)

    def test_unproven_build(self):
        self.folder = self.root / "8.5.4.2145"
        self.folder.mkdir()
        (self.folder / program("ibcmd")).touch(mode=0o755)
        self.base.update(version=self.folder.name, fastExport=True)
        self.read()
        self.assertFalse(self.calls())
        self.assertEqual(len(self.stock), 3)
        self.assertTrue((self.out / "stock").is_file())

    def test_platform(self):
        self.base["version"] = "8.5.1"
        self.read()
        self.assertFalse(self.calls())
        self.assertIn("8.3.27", str(self.events))

    def test_libc(self):
        with patch.object(sys, "platform", "linux"), patch("platform.machine", return_value="x86_64"), \
                patch("platform.libc_ver", return_value=("glibc", "2.33")):
            self.assertFalse(fast_ibcmd.ready(self.folder, self.base, self.activity))
        self.assertIn("glibc 2.34", str(self.events))

    def test_memory(self):
        with patch.object(fast_ibcmd, "available_memory", return_value=1024):
            self.read()
        self.assertFalse(self.calls())
        self.assertIn("памяти", str(self.events))

    def test_missing(self):
        self.exe.unlink()
        self.read()
        self.assertFalse(self.calls())
        self.assertTrue(any(level == "warning" and f"обновите стартер и скачайте ibcmd-rs {fast_ibcmd.VERSION}" in text
                            for level, text, *_ in self.events))

    def test_empty_reader_and_missing_stock(self):
        self.exe.write_bytes(b"")
        (self.folder / program("ibcmd")).unlink()
        with self.assertRaises(ValueError) as error:
            self.read()
        self.assertIn(f"скачайте ibcmd-rs {fast_ibcmd.VERSION}", str(error.exception))
        self.assertIn("нет ibcmd", str(error.exception))

    def test_system(self):
        with patch("platform.machine", return_value="other"):
            self.read()
        self.assertFalse(self.calls())
        self.assertIn("ibcmd-rs", str(self.events))

    def test_local_settings(self):
        (self.exe.parent / "ibcmd-rs.toml").touch()
        self.read()
        self.assertFalse(self.calls())
        self.assertIn("ibcmd-rs.toml", str(self.events))

    def test_mac_shortcuts(self):
        self.out.mkdir()
        path = self.out / "Object.xml"
        other = b"\xef\xbb\xbf<MetaDataObject>\r\n<Comment>Ctrl+P</Comment><![CDATA[<Shortcut>Ctrl+P</Shortcut>]]>"
        raw = b"<Shortcut>Ctrl+Alt+F</Shortcut><Shortcut>Ctrl+Shift+S</Shortcut><Shortcut>Ctrl+P</Shortcut></MetaDataObject>\r\n"
        path.write_bytes(other + raw)
        template = self.out / "Templates/Example/Ext/Template.xml"
        template.parent.mkdir(parents=True)
        template.write_bytes(other + raw)
        fast_ibcmd.normalize_xml(self.out, mac=True)
        self.assertEqual(template.read_bytes(), other + raw)
        stock = other + raw.replace(b"Ctrl+", b"Cmd+").replace(b"Alt+", b"Option+")
        self.assertEqual(path.read_bytes(), stock)
