"""Every application keeps its own snapshot of each project. The base is a folder of sources and 1C never starts."""

import json
import os
import subprocess
import sys
import unittest
from hashlib import sha1, sha256
from pathlib import Path
from shutil import copyfile, copytree
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid4, uuid5
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import test_base_connection as connection
from check_forms import descriptor as metadata, write
from incremental import VersionIndex
from infobase_sync import Update, database_address
from metadata_merge import Comparison
from platform_execution import DesignerBatch
from process_log import PlatformFailure
from storage import project_data

COMPARE_ONLY = Update.compare_only
MODULE = "Catalogs/Товары/Ext/ObjectModule.bsl"
OTHER = "Catalogs/Склады/Ext/ObjectModule.bsl"
EXTENSION = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
ADDON = "Дополнение"
LOCAL, REMOTE = "// правка проекта", "// правка другого разработчика"


class Base:
    """What 1C would do with one base: versions, exports and loads of the main configuration and extensions."""

    def __init__(self, trees):
        self.trees = trees
        self.loads = []
        self.applies = []
        self.on_apply = None
        self.exports = []
        self.reads = 0
        self.exported = None

    def rows(self, name):
        tree, rows = self.trees[name], {}
        for path in sorted(p for p in tree.rglob("*") if p.is_file()):
            rel = path.relative_to(tree).as_posix()
            if rel.endswith(".xml"):
                item, = ET.parse(path).getroot()
                title, uid = item.tag + "." + item.findtext("Properties/Name"), item.get("uuid")
            else:
                title, uid = f"Catalog.{rel.split('/')[1]}.ObjectModule", str(uuid5(NAMESPACE_URL, rel))
            rows[rel] = (title, uid, sha1(path.read_bytes()).hexdigest())
        return rows

    def index(self, name):
        entries = "".join(f'<Metadata name="{title}" id="{uid}" configVersion="{version}"/>'
                          for title, uid, version in self.rows(name).values())
        return f"<ConfigDumpInfo><ConfigVersions>{entries}</ConfigVersions></ConfigDumpInfo>"

    def generation(self, folder, base, name, *args, **options):
        if name not in self.trees:
            raise PlatformFailure("missing", "An answer that the IDE does not recognise")
        return sha1(self.index(name).encode()).hexdigest()

    def export(self, folder, base, output, *, index=False, extension="", on_return=None):
        self.reads += 1
        if extension not in self.trees:
            raise PlatformFailure("missing", "", reason="ExtensionNotFound")
        if index:
            output.mkdir()
        else:
            copytree(self.trees[extension], output, dirs_exist_ok=True)
            self.exports.append(extension)
        (output / "ConfigDumpInfo.xml").write_text(self.index(extension), "utf-8-sig")
        if self.exported and not index:
            self.exported()
        on_return(0)

    def delta(self, folder, base, output, name, previous, on_return):
        self.reads += 1
        known = VersionIndex(previous).rows
        output.mkdir()
        for rel, (title, uid, version) in self.rows(name).items():
            if known.get(uid) != (title, version):
                (output / rel).parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.trees[name] / rel, output / rel)
        (output / "ConfigDumpInfo.xml").write_text(self.index(name), "utf-8-sig")
        on_return(0)

    def run(self, folder, base, common, title, flags, activity, event):
        if flags[0] == "/UpdateDBCfg":
            self.applies.append(flags)
            if self.on_apply:
                self.on_apply(flags, activity)
        if flags[0] == "/LoadConfigFromFiles":
            name = flags[flags.index("-Extension") + 1] if "-Extension" in flags else ""
            with ZipFile(flags[flags.index("-Archive") + 1]) as archive:
                self.loads.append((name, sorted(archive.namelist())))
                archive.extractall(self.trees.setdefault(name, self.trees[""].with_name("added")))
        if flags[0] == "/DumpCfg":
            Path(flags[1]).write_bytes(b"cf")
        activity.returned(0)
        return [title]


class SnapshotOwner(unittest.TestCase):
    for name in ("workspace", "change", "base", "until"):
        locals()[name] = getattr(connection.BaseConnection, name)
    del name

    def setUp(self):
        connection.BaseConnection.setUp(self)
        self.root = self.sources("Исходники", "")
        self.addon = self.sources("Расширение", EXTENSION)
        self.db = Base({"": copytree(self.root, self.folder / "tree"), ADDON: copytree(self.addon, self.folder / "addon")})
        for target, value in {
            "project_setup.generation_id": self.db.generation, "infobase_sync.generation_id": self.db.generation,
            "project_setup.export": self.db.export, "infobase_sync.export": self.db.export,
            "infobase_sync.export_delta": self.db.delta,
        }.items():
            self.enterContext(patch(target, value))
        self.enterContext(patch.object(DesignerBatch, "run", lambda _, *args: self.db.run(*args)))

    def sources(self, folder, properties):
        root = self.folder / folder
        write(root, "Configuration.xml", metadata("Configuration", ADDON if properties else "Основа",
                                                  "<Catalog>Товары</Catalog><Catalog>Склады</Catalog>", properties))
        for name in ("Товары", "Склады"):
            write(root, f"Catalogs/{name}.xml", metadata("Catalog", name))
            write(root, f"Catalogs/{name}/Ext/ObjectModule.bsl", "// 1")
        return root

    def bind(self, ws, name="Первое", owner="main"):
        return self.change(ws, op="bind", owner=owner, base=dict(self.base("db"), name=name))["apps"][-1]["id"]

    def finish(self, ws):
        self.until(lambda: not ws.busy())
        return ws.platform.progress

    def update(self, ws, key):
        """Returns the final state and what was loaded into the base."""
        self.db.loads.clear()
        self.db.exports.clear()
        self.change(ws, op="run", command="update", id=key, confirm=key)
        job = self.finish(ws)
        return job["state"], list(self.db.loads)

    def synchronized(self, ws, *names):
        keys = [self.bind(ws, name) for name in names or ("Первое",)]
        for key in keys:
            self.assertEqual(self.update(ws, key)[0], "done")
            self.assertEqual(self.update(ws, key), ("done", []))
        return keys

    def job(self, ws, key):
        return Update(ws, ws.require(ws.state["apps"], key), ws.state["projects"], {"command": "update"})

    def database(self, rel=MODULE, name=""):
        return (self.db.trees[name] / rel).read_text("utf-8-sig")

    def load(self, ws, **values):
        """Import from the base. Returns the new project."""
        target = self.folder / uuid4().hex
        target.mkdir()
        self.change(ws, **dict(dict(op="databaseImport", path=str(target), base=self.base("db"), extensions=[],
                                    label="Новый", bind=False), **values))
        job = self.finish(ws)
        self.assertEqual(job["state"], "done", job)
        return ws.state["projects"][-1]

    def test_import_into_another_project(self):
        for area, bind in ((self.outside, True), (self.outside, False), (None, False)):
            with self.subTest(outside=bool(area), bind=bind):
                write(self.db.trees[""], MODULE, "// 1")
                if area:
                    area = area / str(bind)
                    area.mkdir()
                ws = self.workspace(area)
                key, = self.synchronized(ws)
                write(self.db.trees[""], MODULE, REMOTE)
                self.load(ws, bind=bind)
                self.assertEqual(self.update(ws, key), ("review", []))
                self.assertEqual([row["file"] for row in ws.platform.review.rows], [MODULE])
                self.assertEqual(self.database(), REMOTE)
                if bind:
                    # У нового проекта свой снимок, и сверка ему не нужна.
                    self.assertEqual(self.update(ws, ws.state["apps"][-1]["id"]), ("done", []))
                ws.close()

    def test_update_in_another_way_than_the_import(self):
        ways, generation = [], self.db.generation

        def tracked(folder, base, *args, **options):
            ways.append(base.get("useStandalone", False))
            return generation(folder, base, *args, **options)

        for target in ("project_setup.generation_id", "infobase_sync.generation_id"):
            self.enterContext(patch(target, tracked))
        for standalone in (False, True):
            with self.subTest(standalone=standalone):
                write(self.db.trees[""], MODULE, "// 1")
                area = self.outside / str(standalone)
                area.mkdir()
                ws = self.workspace(area)
                ways.clear()
                self.load(ws, bind=True, base=self.base("db", useStandalone=standalone),
                          application=dict(useStandalone=not standalone, keepConnection=False))
                self.assertEqual(set(ways), {standalone})
                key = ws.state["apps"][-1]["id"]
                ways.clear()
                self.db.reads = 0
                # Снимок импорта годится: ни выгрузки, даже только индекса, ни загрузки.
                self.assertEqual(self.update(ws, key), ("done", []))
                self.assertEqual((set(ways), self.db.reads), ({not standalone}, 0))
                write(self.db.trees[""], MODULE, REMOTE)
                self.assertEqual(self.update(ws, key), ("review", []))
                self.assertEqual([row["file"] for row in ws.platform.review.rows], [MODULE])
                self.assertEqual(self.database(), REMOTE)
                ws.close()

    def test_server_crash_after_write_needs_apply(self):
        ws = self.workspace(self.outside)
        base = dict(kind="server", name="Demo", server="localhost", ref="Sample", user="Developer",
                    database=dict(dbms="PostgreSQL", name="copy", server="localhost", user="Tester", isolated=True))
        project = self.load(ws, bind=True, base=base, application=dict(useStandalone=True))
        key = ws.state["apps"][-1]["id"]
        write(Path(project["path"]), MODULE, LOCAL)
        operations = []

        def stock(folder, base, *flags, **options):
            operations.append(flags[:2])
            if flags[1] == "import":
                write(self.db.trees[""], MODULE, LOCAL)
                raise ValueError("ibcmd · 42")
            return []

        with patch("standalone.run", stock):
            self.assertEqual(self.update(ws, key)[0], "error")
            self.assertTrue(self.job(ws, key).saved("").get("pendingApply"))
            self.assertEqual(self.update(ws, key)[0], "done", ws.platform.progress)
            self.assertEqual(operations, [("config", "import"), ("config", "apply")])
            self.assertFalse(self.job(ws, key).saved("").get("pendingApply"))
        ws.close()

    def test_pending_apply_follows_server_application(self):
        ws = self.workspace(self.outside)
        base = dict(kind="server", name="Demo", server="localhost", ref="Sample", user="Developer",
                    database=dict(dbms="PostgreSQL", name="copy", server="localhost", user="Tester", isolated=True))
        self.load(ws, bind=True, base=base, application=dict(useStandalone=True))
        app = ws.state["apps"][-1]
        key = app["id"]
        other = Update(ws, dict(app, id=uuid4().hex), ws.state["projects"], {"command": "update"})
        other.loading("")
        other_mark = other.pending_file("")
        for standalone, host in ((False, "localhost"), (True, "localhost"), (True, "127.0.0.1")):
            with self.subTest(standalone=standalone, host=host):
                original = self.job(ws, key)
                self.assertFalse(original.saved("").get("pendingApply"))
                original.inputs[""] = original.file_hashes("", None)
                original.baselines[""] = original.saved("")
                original.loaded("")
                mark = original.pending_file("")
                app["base"]["useStandalone"] = standalone
                app["base"]["database"] = dict(app["base"]["database"], server=host)
                changed = self.job(ws, key)
                self.assertNotEqual(mark, changed.pending_file(""))
                self.assertTrue(changed.saved("")["pendingApply"])
                self.assertEqual(changed.saved("")["files"], {})
                self.db.applies.clear()
                with patch("standalone.run", return_value=[]) as stock:
                    self.assertEqual(self.update(ws, key), ("done", []), ws.platform.progress)
                self.assertIn("", self.db.exports)
                if standalone:
                    self.assertEqual([c.args[2:4] for c in stock.call_args_list], [("config", "apply")])
                else:
                    self.assertEqual(len(self.db.applies), 1)
                self.assertFalse(mark.exists())
                self.assertTrue(other_mark.is_file())
        ws.close()

    def test_pending_apply_stays_with_server_database(self):
        ws = self.workspace(self.outside)
        self.addCleanup(ws.close)
        base = dict(kind="server", name="Demo", server="localhost", ref="A", user="Developer")
        self.load(ws, bind=True, base=base)
        app = ws.state["apps"][-1]
        key = app["id"]
        original = self.job(ws, key)
        original.baselines[""] = original.saved("")
        original.inputs[""] = original.file_hashes("", None)
        original.loaded("")
        mark = original.pending_file("")
        for server, ref in (("localhost", "B"), ("another", "A")):
            with self.subTest(server=server, ref=ref):
                app["base"].update(server=server, ref=ref)
                other = self.job(ws, key)
                self.assertFalse(other.saved("").get("pendingApply"))
                other.loading("")
                self.assertEqual(self.update(ws, key), ("done", []), ws.platform.progress)
                self.assertFalse(other.pending_file("").exists())
                self.assertTrue(mark.is_file())
        app["base"].update(server="LOCALHOST", ref="a")
        self.assertTrue(self.job(ws, key).saved("")["pendingApply"])
        self.db.applies.clear()
        self.assertEqual(self.update(ws, key), ("done", []), ws.platform.progress)
        self.assertEqual(len(self.db.applies), 1)
        self.assertFalse(mark.exists())

    def test_server_rereads_after_load_failure(self):
        ws = self.workspace(self.outside)
        base = dict(kind="server", name="Demo", server="localhost", ref="Sample", user="Developer",
                    database=dict(dbms="PostgreSQL", name="copy", server="localhost", user="Tester", isolated=True))
        project = self.load(ws, bind=True, base=base, application=dict(useStandalone=True))
        key = ws.state["apps"][-1]["id"]
        write(Path(project["path"]), MODULE, LOCAL)
        with patch("standalone.run", side_effect=ValueError("ibcmd · 42")) as command:
            self.assertEqual(self.update(ws, key)[0], "error")
            self.assertEqual(command.call_args.args[2:4], ("config", "import"))
            self.assertEqual(command.call_count, 1)
            self.assertIn("42", ws.platform.progress["message"])
            self.assertFalse(ws.platform.progress.get("synchronized"))
            write(self.db.trees[""], MODULE, REMOTE)
            with patch("infobase_sync.generation_id", wraps=self.db.generation) as read:
                self.assertEqual(self.update(ws, key)[0], "review")
                self.assertTrue(read.called)
                self.assertEqual(read.call_args.args[1]["database"]["name"], "copy")
            self.assertEqual(command.call_count, 1)
            self.assertEqual(self.database(), REMOTE)
        ws.close()

    def test_stock_dump_and_delta_after_mac_import(self):
        import fast_ibcmd
        from process_log import ProcessLog

        ws = self.workspace(self.outside)
        tree = self.db.trees[""]
        obj = "Catalogs/Товары.xml"
        raw = self.database(obj).replace("<Comment/>", "<Comment/><Shortcut>Cmd+Option+F</Shortcut>")
        write(tree, obj, raw)

        def fast(folder, base, output, **options):
            self.db.export(folder, base, output, **options)
            write(output, obj, raw.replace("Cmd+Option+", "Ctrl+Alt+"))
            fast_ibcmd.normalize_xml(output, mac=True)

        with patch("project_setup.export", fast):
            project = self.load(ws, bind=True, base=self.base("db", useStandalone=True))
        self.assertEqual((Path(project["path"]) / obj).read_bytes(), (tree / obj).read_bytes())
        key = ws.state["apps"][-1]["id"]
        job = self.job(ws, key)
        self.db.exports.clear()
        self.assertIsNone(COMPARE_ONLY(job, self.folder, job.base, ProcessLog(lambda _: None, "compare", 1)))
        self.assertEqual(self.db.exports, [""])
        write(tree, MODULE, REMOTE)
        with patch("infobase_sync.export_delta", wraps=self.db.delta) as delta:
            self.assertEqual(self.update(ws, key), ("review", []))
        delta.assert_called_once()
        self.assertEqual([row["file"] for row in ws.platform.review.rows], [MODULE])

    def test_import_of_an_extension(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key, = self.synchronized(ws)
        targets = ws.state["apps"][0]["updates"]
        self.assertEqual(len(targets), 2)
        write(self.db.trees[ADDON], MODULE, REMOTE)
        self.load(ws, importConfiguration=False, owner="main", extensions=[dict(name=ADDON, label="Копия")])
        self.change(ws, op="updates", id=key, updates=targets)
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertCountEqual(ws.platform.review.view()["updateProjects"], targets)
        self.assertEqual({row["file"] for row in ws.platform.review.rows}, {MODULE})
        self.assertEqual(self.database(name=ADDON), REMOTE)

    def test_refused_partial_load_suggests_the_full_one(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        run = self.db.run
        for refused, mode, advised in (("/LoadConfigFromFiles", "auto", True), ("/LoadConfigFromFiles", "full", False),
                                       ("/UpdateDBCfg", "auto", False)):
            def answer(*args):
                if args[4][0] == refused:
                    raise PlatformFailure("Ошибка 1С", "Ошибка 1С")
                return run(*args)

            self.db.run = answer
            self.change(ws, op="run", command="update", id=key, confirm=key, syncMode=mode)
            job = self.finish(ws)
            self.assertEqual(job["state"], "error")
            self.assertIn("Ошибка 1С", job["message"])
            self.assertEqual("Полное обновление из проекта" in job["message"], advised, (refused, mode))

    def test_stopped_apply_survives_restart(self):
        ws = self.workspace(self.outside)
        first, second = self.synchronized(ws, "Первое", "Второе")
        write(self.root, MODULE, LOCAL)
        seen = []

        def stop(flags, activity):
            seen.append(self.job(ws, first).saved("").get("pendingApply"))
            activity.control.stop()
            activity.control.check()

        self.db.on_apply = stop
        self.assertEqual(self.update(ws, first), ("cancelled", [("", [MODULE])]))
        self.assertNotIn("synchronized", ws.platform.progress)
        self.assertEqual(seen, [True])
        self.assertFalse(self.job(ws, second).saved("").get("pendingApply"))
        self.db.on_apply = None
        ws = self.reopen(ws)
        self.assertEqual(self.update(ws, first), ("done", []))
        self.assertTrue(ws.platform.progress["synchronized"])
        self.assertFalse(self.job(ws, first).saved("").get("pendingApply"))
        self.db.reads = 0
        self.assertEqual(self.update(ws, first), ("done", []))
        self.assertEqual((self.db.applies, self.db.reads), ([["/UpdateDBCfg"]] * 2, 0))

    def test_failed_apply_with_new_edits(self):
        ws = self.workspace()
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)

        def refuse(flags, activity):
            raise PlatformFailure("Принять изменения?", "Принять изменения?")

        self.db.on_apply = refuse
        self.assertEqual(self.update(ws, key)[0], "error")
        self.assertIn("Принять изменения?", ws.platform.progress["message"])
        self.assertEqual(self.update(ws, key), ("error", []))
        self.assertNotIn("synchronized", ws.platform.progress)
        self.db.on_apply = None
        write(self.root, OTHER, LOCAL)
        self.assertEqual(self.update(ws, key), ("done", [("", [OTHER])]))
        self.assertEqual((self.database(), self.database(OTHER)), (LOCAL, LOCAL))
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(len(self.db.applies), 3)
        self.assertFalse((self.root / ".build").exists())

    def test_session_cancel_only_leaves_the_extension_to_apply(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        write(self.addon, MODULE, LOCAL)

        def busy(flags, activity):
            if "-Extension" in flags:
                raise PlatformFailure("Занято", "Активны сеансы: сеанс: 7")

        self.db.on_apply = busy
        self.change(ws, op="run", command="update", id=key, confirm=key, syncMode="full")
        self.until(lambda: ws.platform.progress["state"] != "running")
        self.assertEqual(ws.platform.progress["state"], "question", ws.platform.progress)
        self.change(ws, op="sessionDecision", token=ws.platform.progress["sessions"]["token"], decision="cancel")
        self.assertEqual(self.finish(ws)["state"], "cancelled")
        job = self.job(ws, key)
        self.assertFalse(job.saved("").get("pendingApply"))
        self.assertTrue(job.saved(ADDON).get("pendingApply"))
        self.db.on_apply = None
        self.db.applies.clear()
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.db.applies, [["/UpdateDBCfg", "-Extension", ADDON]])

    def stop_apply(self, ws, key):
        self.db.on_apply = lambda flags, activity: activity.control.stop() or activity.control.check()
        self.assertEqual(self.update(ws, key), ("cancelled", [("", [MODULE])]))
        self.db.on_apply = None
        return self.job(ws, key).pending_file("")

    def test_durable_apply_mark(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        job = self.job(ws, key)
        job.baselines[""] = job.saved("")
        job.inputs[""] = job.baselines[""]["files"]
        path = job.pending_file("")
        sizes = []

        def flush(fd):
            self.assertFalse(path.exists())
            sizes.append(os.fstat(fd).st_size)

        with patch("storage.os.fsync", flush):
            job.loaded("")
        self.assertEqual(sizes, [path.stat().st_size])

    def test_unknown_apply_mark(self):
        ws = self.workspace()
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        path = self.stop_apply(ws, key)
        for raw in (b"", b"\x00" * 16, b"[]", b'{"files": null}'):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                saved = self.job(ws, key).saved("")
                self.assertTrue(saved["pendingApply"])
                self.assertEqual(saved["files"], {})
        write(self.db.trees[""], OTHER, REMOTE)
        with patch("infobase_sync.open_shared", side_effect=PermissionError):
            self.assertEqual(self.update(ws, key), ("review", []))
        self.assertEqual([r["file"] for r in ws.platform.review.rows], [OTHER])
        self.assertTrue(path.exists())
        self.change(ws, op="cancelMerge", token=ws.platform.review.token)
        write(self.db.trees[""], OTHER, "// 1")
        path.write_bytes(b"")
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual((self.db.exports, len(self.db.applies)), ([""], 2))
        self.assertFalse(path.exists())

    def test_retry_after_lf_module_correction(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        (self.root / MODULE).write_bytes(b"// 1\n// 2\n")
        self.stop_apply(ws, key)
        (self.db.trees[""] / MODULE).write_bytes(b"\xef\xbb\xbf// 1\r\n// 2\r\n")
        (self.root / MODULE).write_bytes(b"// 1\n// 3\n")
        self.assertEqual(self.update(ws, key), ("done", [("", [MODULE])]))
        self.assertEqual(self.database(), "// 1\n// 3\n")
        self.assertEqual(self.db.exports, [""])
        steps = ws.platform.progress["process"]["steps"]
        self.assertTrue(any("Сверяем с полной выгрузкой" in step["title"] for step in steps))
        self.assertEqual(self.update(ws, key), ("done", []))

    def test_restore_before_apply_uses_previous_snapshot(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        path = self.stop_apply(ws, key)
        write(self.db.trees[""], MODULE, "// 1")
        self.assertEqual(self.update(ws, key), ("done", [("", [MODULE])]))
        self.assertEqual((self.database(), len(self.db.applies)), (LOCAL, 2))
        self.assertFalse(path.exists())
        self.assertEqual(self.update(ws, key), ("done", []))

    def test_newer_snapshot_is_not_a_rollback(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        job = self.job(ws, key)
        revision = sha256(job.state_file("").read_bytes()).hexdigest()
        path = self.stop_apply(ws, key)
        # Прежняя IDE увидела уже загруженные файлы и записала снимок без применения.
        job.record("", VersionIndex(self.db.index("")))
        self.assertEqual(self.job(ws, key).saved("")["files"], {})
        self.assertEqual(json.loads(path.read_bytes())["revision"], revision)
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual((self.db.exports, len(self.db.applies)), ([""], 2))
        self.assertFalse(path.exists())
        self.assertEqual(self.update(ws, key), ("done", []))

    def two_applications(self):
        """The first application updated the base. Then a colleague changed it and somebody imported that version."""
        ws = self.workspace(self.outside)
        first, second = self.synchronized(ws, "Первое", "Второе")
        write(self.root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, first), ("done", [("", [MODULE])]))
        write(self.db.trees[""], OTHER, REMOTE)
        self.load(ws)
        return ws, first, second

    def test_applications_of_one_project(self):
        ws, *keys = self.two_applications()
        for key in reversed(keys):
            self.assertEqual(self.update(ws, key), ("review", []))
            self.assertEqual([row["file"] for row in ws.platform.review.rows], [OTHER])
            self.change(ws, op="cancelMerge", token=ws.platform.review.token)
        self.assertEqual((self.database(), self.database(OTHER)), (LOCAL, REMOTE))

    def mcp_update(self, ws, **body):
        project = ws.state["projects"][0]
        ws.change(dict(op="databaseUpdate", projectName=project["label"], projectId=project["id"], **body))
        self.finish(ws)
        return ws.change(dict(op="databaseUpdate", action="status", projectName=project["label"],
                              operationId=ws.platform.update_ticket["operationId"]))

    def test_mcp_precheck_collects_changed_descriptors_before_import(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        process = "BusinessProcesses/Согласование.xml"
        register = "AccountingRegisters/Проводки.xml"
        write(self.root, process, metadata("BusinessProcess", "Согласование", properties="<Task/>"))
        write(self.root, register, metadata("AccountingRegister", "Проводки",
                                           properties="<ChartOfAccounts>ChartOfAccounts.План</ChartOfAccounts>"))
        for expected in ({"Task", "Resource"}, {"Resource"}):
            job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
            self.assertEqual(job["state"], "error", job)
            self.assertEqual(job["failure"]["stage"], "precheck", job)
            self.assertEqual({p["property"] for p in job["summary"]["precheck"]}, expected)
            self.assertEqual(self.db.loads, [])
            write(self.root, process, metadata("BusinessProcess", "Согласование", properties="<Task>Task.Задача</Task>"))

    def test_mcp_unknown_type_points_to_xml_instead_of_suggesting_full_update(self):
        ws = self.workspace()
        key, = self.synchronized(ws)
        rel = "Catalogs/Товары.xml"
        field = ('<Attribute uuid="{}"><Properties><Name>Адрес{}</Name>\n'
                 '<Type><v8:Type>cfg:CatalogRef.Адреса</v8:Type></Type></Properties></Attribute>')
        raw = self.database(rel).replace("<ChildObjects>", "<ChildObjects>" +
                                         "".join(field.format(uuid4(), i) for i in range(21)))
        write(self.root, rel, raw)
        message = "Неизвестное имя типа - CatalogRef.Адреса"

        def refuse(folder, base, common, title, flags, activity, event):
            self.assertIn("-partial", flags)
            raise PlatformFailure(message, message)

        self.db.run = refuse
        result = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(result["state"], "error", result)
        failure = result["failure"]
        self.assertEqual(failure["stage"], "import")
        self.assertIn(message, failure["message"])
        self.assertNotIn("Полное обновление из проекта", result["message"])
        self.assertIs(failure["exists"], False)
        self.assertEqual(failure["referenceCount"], 21)
        self.assertEqual(len(failure["references"]), 20)
        first = failure["references"][0]
        self.assertEqual((first["path"], first["object"], first["property"]), (rel, "Catalog.Товары", "Type"))
        self.assertEqual((first["element"], first["line"]), ("Адрес0", 2))

    def test_mcp_known_type_keeps_full_update_advice(self):
        ws = self.workspace()
        key, = self.synchronized(ws)
        rel = "Catalogs/Товары.xml"
        field = (f'<Attribute uuid="{uuid4()}"><Properties><Name>Склад</Name>'
                 '<Type><v8:Type>cfg:CatalogRef.Склады</v8:Type></Type></Properties></Attribute>')
        write(self.root, rel, self.database(rel).replace("<ChildObjects>", "<ChildObjects>" + field))
        message = "Неизвестное имя типа - CatalogRef.Склады"

        def refuse(folder, base, common, title, flags, activity, event):
            self.assertIn("-partial", flags)
            raise PlatformFailure(message, message)

        self.db.run = refuse
        result = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(result["state"], "error", result)
        self.assertIn("Полное обновление из проекта", result["message"])
        self.assertIs(result["failure"]["exists"], True)
        self.assertIs(result["failure"]["references"][0]["exists"], True)

    def test_mcp_poll_during_final_sync(self):
        from threading import Event
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        entered, release = Event(), Event()
        original = Update.after

        def wait(update, folder, base, activity):
            activity.step("Сверка")
            entered.set()
            if not release.wait(15):
                raise ValueError("Истекло время ожидания теста")
            original(update, folder, base, activity)

        args = dict(op="databaseUpdate", projectName=ws.state["projects"][0]["label"])
        with patch.object(Update, "after", wait):
            job = ws.change(dict(args, action="start", confirm=True, applicationId=key))
            progress = dict(args, action="status", operationId=job["operationId"])
            try:
                self.assertTrue(entered.wait(10))
                running = ws.change(progress)
                self.assertEqual(running["state"], "running")
                self.assertEqual(running["summary"]["databaseConfiguration"], "applied")
                self.assertEqual(running["summary"]["syncState"], "running")
            finally:
                release.set()
            self.finish(ws)
        done = ws.change(progress)
        self.assertEqual(done["summary"]["syncState"], "verified")
        self.assertEqual(len(self.db.loads), 1)

    def test_mcp_apply_failure_and_retry_do_not_repeat_import(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)

        def fail(flags, activity):
            raise ValueError("Не применено")

        self.db.on_apply = fail
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(job["state"], "error", job)
        self.assertEqual(job["failure"]["stage"], "apply")
        self.assertEqual(job["summary"]["mainConfiguration"], "imported")
        self.assertTrue(job["summary"]["needsApply"])
        self.assertEqual(job["summary"]["databaseConfiguration"], "error")
        self.db.on_apply = None
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["summary"]["databaseConfiguration"], "applied")
        self.assertEqual(job["summary"]["syncState"], "verified")
        self.assertEqual(job["summary"]["moduleCheck"], "notRun")
        self.assertFalse(job["summary"]["needsApply"])
        self.assertEqual(len(self.db.loads), 1)

    def test_applications_updated_through_mcp(self):
        ws, _, second = self.two_applications()
        self.db.loads.clear()
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=second)
        self.assertEqual((job["state"], job["applicationId"], self.db.loads), ("review", second, []))
        self.assertEqual([row["file"] for row in job["diffs"]], [OTHER])
        # Агент передаёт решение пользователя: принять изменение базы и закончить обновление.
        job = self.mcp_update(ws, action="resolve", operationId=job["operationId"], reviewToken=job["reviewToken"],
                              decision="update", confirm=True, selected=[job["diffs"][0]["id"]])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual((self.root / OTHER).read_text("utf-8-sig"), REMOTE)
        self.assertEqual((self.database(), self.database(OTHER)), (LOCAL, REMOTE))

    def test_first_mcp_update_keeps_full_load_for_unaccepted_file(self):
        ws = self.workspace(self.outside)
        key = self.bind(ws)
        self.assertFalse(self.job(ws, key).saved(""))
        write(self.db.trees[""], MODULE, REMOTE)
        write(self.db.trees[""], OTHER, "// 2")
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(job["state"], "review", job)
        rows = {row["file"]: row["id"] for row in job["diffs"]}
        self.assertEqual(set(rows), {MODULE, OTHER})
        job = self.mcp_update(ws, action="resolve", operationId=job["operationId"], reviewToken=job["reviewToken"],
                              decision="update", confirm=True, selected=[rows[MODULE]])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.db.loads, [("", sorted(self.db.rows("")))])
        self.assertEqual((self.root / MODULE).read_text("utf-8-sig"), REMOTE)
        self.assertEqual((self.database(), self.database(OTHER)), (REMOTE, "// 1"))
        self.assertEqual(self.update(ws, key), ("done", []))

    def test_first_mcp_update_records_extension_generation_without_load(self):
        ws = self.workspace()
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key = self.bind(ws)
        write(self.db.trees[ADDON], MODULE, REMOTE)
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(job["state"], "review", job)
        self.assertEqual([row["file"] for row in job["diffs"]], [MODULE])
        original = (self.addon / MODULE).read_bytes()
        args = dict(action="resolve", operationId=job["operationId"], reviewToken=job["reviewToken"],
                    decision="update", confirm=True, selected=[job["diffs"][0]["id"]])
        request = dict(op="databaseUpdate", projectName=job["projectName"], **args)
        preview = ws.change(request)
        self.assertTrue(preview["nothingStarted"])
        self.assertEqual([row["path"] for row in preview["files"]], [MODULE])
        self.assertEqual((self.addon / MODULE).read_text("utf-8-sig"), "// 1")
        with self.assertRaisesRegex(ValueError, "устарело"):
            ws.change(dict(request, selected=[], replacementToken=preview["replacementToken"]))
        preview = ws.change(request)
        job = self.mcp_update(ws, **args, replacementToken=preview["replacementToken"])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["summary"]["projectFilesWritten"], 1)
        self.assertEqual(job["summary"]["backupToken"], args["reviewToken"])
        backup = project_data(self.addon, ws) / "merge" / args["reviewToken"]
        self.assertEqual((backup / "0.copy").read_bytes(), original)
        self.assertFalse(self.db.loads)
        self.assertEqual((self.addon / MODULE).read_text("utf-8-sig"), REMOTE)
        for name in ("", ADDON):
            self.assertEqual(self.job(ws, key).saved(name)["generationId"], self.db.generation(None, None, name))
        reads = self.db.reads
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.db.reads, reads)

    def test_locked_row_does_not_hide_the_replacement(self):
        ws = self.workspace()
        key = self.bind(ws)
        # A file of no object cannot be taken from the base: its row is locked.
        write(self.root, "Catalogs/Товары/readme.txt", "Заметка")
        write(self.root, MODULE, LOCAL)
        write(self.db.trees[""], MODULE, REMOTE)
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(job["state"], "review", job)
        view = ws.platform.review
        free = [i for i, change in enumerate(view.changes) if not change.locked]
        self.assertEqual([view.rows[i]["file"] for i in free], [MODULE])
        self.assertGreater(len(view.rows), len(free))
        request = dict(op="databaseUpdate", projectName=job["projectName"], action="resolve",
                       operationId=job["operationId"], reviewToken=job["reviewToken"], decision="project",
                       confirm=True, selected=free)
        preview = ws.change(request)
        self.assertTrue(preview.get("nothingStarted"), preview)
        self.assertEqual([row["path"] for row in preview["files"]], [MODULE])
        self.assertEqual((self.root / MODULE).read_text("utf-8-sig"), LOCAL)
        self.mcp_update(ws, **{k: v for k, v in request.items() if k not in ("op", "projectName")},
                        replacementToken=preview["replacementToken"])
        self.assertEqual((self.root / MODULE).read_text("utf-8-sig"), REMOTE)

    def test_changed_address_of_the_base(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        # По новому адресу база с чужой правкой, которую получил только другой проект.
        write(self.db.trees[""], MODULE, REMOTE)
        self.load(ws, base=self.base("copy"))
        self.change(ws, op="bind", id=key, owner="main", base=dict(self.base("copy"), name="Первое"))
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertEqual([row["file"] for row in ws.platform.review.rows], [MODULE])
        self.assertEqual(self.database(), REMOTE)

    def test_equal_base_without_a_snapshot(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key = self.bind(ws)
        self.assertEqual(len(ws.state["apps"][0]["updates"]), 2)
        # База совпадает с проектом: одно полное сравнение, затем только проверка поколения.
        for exports in (["", ADDON], []):
            self.assertEqual(self.update(ws, key), ("done", []))
            self.assertEqual(sorted(self.db.exports), exports)
            self.assertIn("Нет изменений. Загрузка не требуется.", ws.platform.progress["message"])
        write(self.root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, key), ("done", [("", [MODULE])]))

    def take(self, ws, key):
        """Take every change of the base into the project only."""
        self.assertEqual(self.update(ws, key), ("review", []))
        review = ws.platform.review
        self.change(ws, op="merge", token=review.token, confirm=True, selected=[row["id"] for row in review.rows],
                    moduleResults=[], resume=False)
        job = self.finish(ws)
        self.assertEqual(job["state"], "done", job)

    def check_taken(self, ws, key):
        # Равенство доказано полным сравнением: ни загрузки, ни новой выгрузки.
        for exports in ([""], []):
            self.assertEqual(self.update(ws, key), ("done", []))
            self.assertEqual(self.db.exports, exports)

    def test_change_taken_after_a_full_comparison(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.db.trees[""], MODULE, REMOTE)
        # Так ibcmd и ibsrv отвечают на правку картинки, справки или макета.
        with patch("infobase_sync.selected_files", return_value=None):
            self.take(ws, key)
            self.check_taken(ws, key)
            # Правка проекта во время полного сравнения не считается известной базе.
            write(self.db.trees[""], MODULE, "// 3")
            self.take(ws, key)
            compare = Comparison.compare

            def edit(*args, **options):
                compare(*args, **options)
                write(self.root, OTHER, LOCAL)

            with patch.object(Comparison, "compare", edit):
                self.assertEqual(self.update(ws, key)[0], "done")
        self.assertEqual((self.database(), self.database(OTHER)), ("// 3", LOCAL))

    def test_removed_object_taken_after_a_full_comparison(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        tree = self.db.trees[""]
        cfg = tree / "Configuration.xml"
        cfg.write_text(cfg.read_text("utf-8-sig").replace("<Catalog>Склады</Catalog>", ""), "utf-8-sig")
        (tree / OTHER).unlink()
        (tree / "Catalogs/Склады.xml").unlink()
        self.take(ws, key)
        self.assertFalse((self.root / "Catalogs/Склады.xml").exists())
        self.check_taken(ws, key)

    def test_base_changed_during_the_first_comparison(self):
        ws = self.workspace(self.outside)
        key = self.bind(ws)
        self.db.exported = lambda: write(self.db.trees[""], MODULE, REMOTE)
        self.assertEqual(self.update(ws, key), ("error", []))
        self.assertIn("база изменилась", ws.platform.progress["message"])
        self.assertEqual(self.database(), REMOTE)

    def test_project_changed_during_the_first_comparison(self):
        ws = self.workspace(self.outside)
        key = self.bind(ws)
        compare = Comparison.compare

        def edit(*args, **options):
            compare(*args, **options)
            write(self.root, MODULE, LOCAL)

        with patch.object(Comparison, "compare", edit):
            self.assertEqual(self.update(ws, key)[0], "done")
        # Правку нельзя принять за уже известную базе.
        self.assertEqual(self.database(), LOCAL)

    def two_projects_with_one_incoming_change(self):
        """Входящая правка только в конфигурации: у обоих проектов есть ещё и локальные."""
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key = self.bind(ws)
        self.assertEqual(self.update(ws, key), ("done", []))
        write(self.db.trees[""], MODULE, REMOTE)
        write(self.root, OTHER, LOCAL)
        write(self.addon, MODULE, LOCAL)
        return ws, key

    def accept(self, ws, key, review, *files):
        """Решение пользователя "продолжить обновление" с переносом входящей правки в проект."""
        self.db.loads.clear()
        self.change(ws, op="merge", token=review.token, confirm=True, application=key,
                    selected=[row["id"] for row in review.rows if not files or row["file"] in files],
                    moduleResults=[], resume=True)
        return self.finish(ws)

    def snapshot_bytes(self, ws, key, *names):
        job = self.job(ws, key)
        return {name: job.state_file(name).read_bytes() for name in names}

    def generation_requests(self):
        """Запросы поколения, сделанные при построении плана обновления, по вызовам Update.prepare."""
        calls, stages = [], []

        def counted(folder, base, name, *args, **options):
            calls.append(name)
            return self.db.generation(folder, base, name, *args, **options)

        prepare = Update.prepare

        def counted_prepare(update, *args, **options):
            start = len(calls)
            try:
                return prepare(update, *args, **options)
            finally:
                stages.append(list(calls[start:]))

        self.enterContext(patch("infobase_sync.generation_id", counted))
        self.enterContext(patch.object(Update, "prepare", counted_prepare))
        return stages

    def test_extension_changed_in_base_while_the_review_is_open(self):
        ws, key = self.two_projects_with_one_incoming_change()
        self.assertEqual(self.update(ws, key), ("review", []))
        review = ws.platform.review
        self.assertEqual([row["file"] for row in review.rows], [MODULE])
        saved = self.snapshot_bytes(ws, key, "", ADDON)
        # Пока окно открыто, коллега правит тот же модуль расширения в базе.
        write(self.db.trees[ADDON], MODULE, REMOTE)
        job = self.accept(ws, key, review)
        self.assertEqual(job["state"], "error", job)
        self.assertIn("Во время сравнения база изменилась. Повторите синхронизацию.", job["message"])
        self.assertFalse(self.db.loads)
        self.assertEqual(self.snapshot_bytes(ws, key, "", ADDON), saved)
        self.assertEqual(self.database(MODULE, ADDON), REMOTE)

    def test_two_projects_load_when_the_base_is_unchanged(self):
        ws, key = self.two_projects_with_one_incoming_change()
        stages = self.generation_requests()
        self.assertEqual(self.update(ws, key), ("review", []))
        review = ws.platform.review
        self.assertEqual([row["file"] for row in review.rows], [MODULE])
        job = self.accept(ws, key, review)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.db.loads, [("", [OTHER]), (ADDON, [MODULE])])
        # Один запрос на проект, повторно после подтверждения не спрашиваем.
        self.assertEqual([sorted(stage) for stage in stages], [["", ADDON]])

    def test_full_dump_of_one_project_does_not_stop_the_other(self):
        ws, key = self.two_projects_with_one_incoming_change()
        # Платформа не даёт частичной выгрузки: конфигурация сравнивается целиком.
        with patch("infobase_sync.selected_files", return_value=None):
            self.assertEqual(self.update(ws, key), ("review", []))
            review = ws.platform.review
            # Полное сравнение показывает и локальную правку.
            self.assertEqual({row["file"] for row in review.rows}, {MODULE, OTHER})
            job = self.accept(ws, key, review, MODULE)
        self.assertEqual(job["state"], "done", job)
        # Полная выгрузка конфигурации не мешает загрузке расширения с локальной правкой.
        self.assertEqual([name for name, _ in self.db.loads], ["", ADDON])

    def test_old_snapshot_without_an_index_is_loaded_in_full(self):
        """Поколение не удалось узнать повторно, а индекса для частичной загрузки нет."""
        ws, key = self.two_projects_with_one_incoming_change()
        file = self.job(ws, key).state_file(ADDON)
        snapshot = json.loads(file.read_bytes())
        del snapshot["dump"]
        file.write_text(json.dumps(snapshot), "utf-8")
        self.assertEqual(self.update(ws, key), ("review", []))
        unknown = [ADDON]

        def generation(folder, base, name, *args, **options):
            if name in unknown:
                unknown.remove(name)
                return ""
            return self.db.generation(folder, base, name, *args, **options)

        with patch("infobase_sync.generation_id", generation):
            job = self.accept(ws, key, ws.platform.review)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.db.loads, [("", [OTHER]), (ADDON, sorted(self.db.rows(ADDON)))])
        self.assertEqual(self.database(MODULE, ADDON), LOCAL)

    def test_one_project_asks_for_its_generation_once(self):
        ws = self.workspace(self.outside)
        key = self.bind(ws)
        self.assertEqual(self.update(ws, key), ("done", []))
        write(self.db.trees[""], MODULE, REMOTE)
        write(self.root, OTHER, LOCAL)
        stages = self.generation_requests()
        self.assertEqual(self.update(ws, key), ("review", []))
        job = self.accept(ws, key, ws.platform.review)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.db.loads, [("", [OTHER])])
        self.assertEqual(stages, [[""]])

    def test_mcp_acceptance_checks_every_project_once(self):
        ws, key = self.two_projects_with_one_incoming_change()
        stages = self.generation_requests()
        job = self.mcp_update(ws, action="start", confirm=True, applicationId=key)
        self.assertEqual(job["state"], "review", job)
        self.assertEqual([row["file"] for row in job["diffs"]], [MODULE])
        self.db.loads.clear()
        job = self.mcp_update(ws, action="resolve", operationId=job["operationId"], reviewToken=job["reviewToken"],
                              decision="update", confirm=True, selected=[job["diffs"][0]["id"]])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual([sorted(stage) for stage in stages], [["", ADDON]])
        self.assertEqual(self.db.loads, [("", [OTHER]), (ADDON, [MODULE])])

    def test_first_load_of_an_extension(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key = self.bind(ws)
        del self.db.trees[ADDON]
        state, loads = self.update(ws, key)
        self.assertEqual((state, [name for name, _ in loads]), ("done", [ADDON]), ws.platform.progress)
        self.assertEqual(self.update(ws, key), ("done", []))

    def test_binding_after_import(self):
        ws = self.workspace(self.outside)
        project = self.load(ws)
        root = Path(project["path"])
        first, second = (self.bind(ws, name, project["id"]) for name in ("Первое", "Второе"))
        write(root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, first), ("done", [("", [MODULE])]))
        # База изменилась после импорта. Для второго приложения точкой отсчёта остаётся импорт.
        write(self.db.trees[""], OTHER, REMOTE)
        self.assertEqual(self.update(ws, second), ("review", []))
        self.assertEqual([row["file"] for row in ws.platform.review.rows], [OTHER])
        self.assertEqual(self.database(OTHER), REMOTE)

    def shared(self, ws, key, folder="folder", source=None):
        """Leave only the snapshot of an older version: one per base and extension name."""
        update = self.job(ws, key)
        own = update.state_file("")
        data = self.job(ws, source or key).state_file("").read_bytes()
        name = sha256(json.dumps([*database_address(update.base), ""]).encode()).hexdigest() + ".json"
        for path in {own, update.folder / name}:
            if path.is_file():
                path.replace(path.with_suffix(".old"))
        target = getattr(update, folder) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def check_older_snapshot(self, folder):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        self.shared(ws, key, folder)
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.db.exports, [])
        # Снимок обновил другой проект: версия базы в нём новая, а файлы проекта прежние.
        write(self.db.trees[""], MODULE, REMOTE)
        other = self.bind(ws, "Другое", self.load(ws)["id"])
        self.assertEqual(self.update(ws, other), ("done", []))
        self.shared(ws, key, folder, other)
        self.change(ws, op="unbind", id=other)
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertEqual(self.database(), REMOTE)

    def test_snapshot_of_an_older_version(self):
        self.check_older_snapshot("folder")

    def test_snapshot_of_an_older_version_in_the_profile(self):
        self.check_older_snapshot("previous_folder")

    def test_older_snapshot_of_two_applications(self):
        ws = self.workspace(self.outside)
        keys = self.synchronized(ws, "Первое", "Второе")
        for key in keys:
            self.shared(ws, key)
        # Чей это был снимок, неизвестно: каждое приложение один раз полностью сверяет базу и ничего не загружает.
        for exports in ([""], []):
            for key in keys:
                self.assertEqual(self.update(ws, key), ("done", []))
                self.assertEqual(self.db.exports, exports)

    def snapshots(self, ws):
        return {path.name for path in (ws.runtime / "sync").glob("*.json")}

    def clean(self, ws):
        """What the IDE does after opening the workspace."""
        ws.snapshots.start()
        ws.snapshots.worker.join()
        return self.snapshots(ws)

    def reopen(self, ws):
        ws.close()
        ws = self.workspace(self.outside)
        self.clean(ws)
        return ws

    def test_removed_application_and_project(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        addon = ws.state["projects"][-1]["id"]
        first, second = self.synchronized(ws, "Первое", "Второе")
        imported = self.load(ws)["id"]
        own = self.job(ws, second)
        kept = {own.state_file(name).name for name in ("", ADDON)}
        unbound, = (name for name in self.snapshots(ws) if imported in name)
        self.assertEqual(len(self.snapshots(ws)), 5)
        pending = own.state_file(ADDON).with_suffix(".apply")
        pending.write_text('{"files": {}}', encoding="utf8")
        self.change(ws, op="unbind", id=first)
        ws.snapshots.worker.join()
        self.assertTrue(pending.exists())
        self.assertEqual(self.snapshots(ws), kept | {unbound})
        self.change(ws, op="detach", id=addon)
        ws.snapshots.worker.join()
        self.assertFalse(pending.exists())
        self.assertEqual(self.snapshots(ws), {own.state_file("").name, unbound})
        self.assertEqual(self.update(ws, second), ("done", []))
        # Вместе с конфигурацией исчезает и её приложение.
        self.change(ws, op="detach", id="main")
        ws.snapshots.worker.join()
        self.assertEqual(self.snapshots(ws), {unbound})

    def test_unneeded_snapshots_of_an_opened_workspace(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        project = self.load(ws)["id"]
        kept = self.snapshots(ws)
        self.assertEqual(len(kept), 2)
        folder, legacy = ws.runtime / "sync", self.job(ws, key).legacy_folder
        legacy.mkdir(parents=True)
        unneeded = [folder / f"{owner}-{'0' * 16}.json" for owner in (
            f"{uuid4().hex}-main", f"{key}-{uuid4().hex}", f"import-{uuid4().hex}")]
        foreign = [folder / name for name in (
            "notes.json", f"{uuid4().hex}-main.json", f"{uuid4().hex}-main-{'0' * 16}.json.bak", "3" * 63 + ".json")]
        # По именам снимков прежних версий не понять, чьи они.
        foreign += [folder / ("1" * 64 + ".json"), legacy / ("2" * 64 + ".json"), folder / "file-cache" / ("4" * 64 + ".json"), legacy / "notes.json",
                    legacy.with_name("other") / ("5" * 64 + ".json")]
        for path in unneeded + foreign:
            path.parent.mkdir(exist_ok=True)
            # Содержимое не читается: решает только имя.
            path.write_bytes(b"\xff")
        named = folder / f"{uuid4().hex}-main-{'6' * 16}.json"
        named.mkdir()
        ws.close()
        with subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(connection.BASE / "ide/packages/desktop/one-c/app.py"),
                               str(self.outside), "--port", "0", "--stdio-parent"],
                              env=dict(os.environ), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as reader:
            self.assertIn(b"http://", reader.stdout.readline())
            self.until(lambda: not any(path.exists() for path in unneeded))
            reader.stdin.close()
            reader.wait(20)
        self.assertEqual([path for path in foreign if not path.is_file()], [])
        self.assertTrue(named.is_dir())
        ws = self.workspace(self.outside)
        self.assertLessEqual(kept, self.snapshots(ws))
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.update(ws, self.bind(ws, "Новое", project)), ("done", []))
        self.assertEqual(self.db.exports, [])

    def test_snapshot_named_by_the_previous_version(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        update = self.job(ws, key)
        older = update.state_file("", older=True)
        update.state_file("").replace(older)
        self.assertEqual(self.clean(ws), {older.name})
        write(self.root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, key), ("done", [("", [MODULE])]))
        self.assertEqual(self.db.exports, [])

    def test_older_snapshot_of_a_new_address(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        own = self.snapshots(ws)
        # У приложения есть свой снимок, но по новому адресу известен только снимок прежней версии.
        self.change(ws, op="bind", id=key, owner="main", base=dict(self.base("copy"), name="Первое"))
        self.assertEqual(self.update(ws, key), ("done", []))
        self.shared(ws, key)
        ws = self.reopen(ws)
        self.assertEqual(len(self.snapshots(ws) - own), 1)
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.db.exports, [])

    def test_return_to_the_previous_address(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key, = self.synchronized(ws)
        previous = self.snapshots(ws)
        self.change(ws, op="bind", id=key, owner="main", base=dict(self.base("copy"), name="Первое"))
        self.assertEqual(self.update(ws, key), ("done", []))
        ws = self.reopen(ws)
        self.assertEqual(len(self.snapshots(ws)), 4)
        self.assertLess(previous, self.snapshots(ws))
        # Пока приложение работало с другой базой, расширение из этой удалили. Без снимка IDE молча загрузила бы его.
        del self.db.trees[ADDON]

        def generation(folder, base, name, *args, **options):
            if name:
                # Ответ ibcmd 8.5.1: ни кода причины, ни имени.
                raise PlatformFailure("missing", "[ERROR] Расширение конфигурации не найдено.")
            return self.db.generation(folder, base, name)

        self.change(ws, op="bind", id=key, owner="main", base=dict(self.base("db"), name="Первое"))
        with patch("infobase_sync.generation_id", generation):
            self.assertEqual(self.update(ws, key), ("review", []))
        self.assertEqual([alert.split(" · ")[1] for alert in ws.platform.review.alerts], ["расширение удалено"])

    def test_application_added_by_a_closed_window(self):
        ws = self.workspace(self.outside)
        self.synchronized(ws)
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "other")):
            window = self.workspace(self.outside)
        self.synchronized(window, "Второе")
        window.close()
        saved = self.snapshots(ws)
        self.assertEqual((len(ws.state["apps"]), len(saved)), (1, 2))
        self.assertEqual(self.clean(ws), saved)
        # Без списка с диска владельцы неизвестны.
        lost = ws.runtime / "sync" / f"{uuid4().hex}-main-{'0' * 16}.json"
        lost.write_bytes(b"")
        registry = ws.file.read_bytes()
        for broken in (b"{", b"{}", b"[]"):
            ws.file.write_bytes(broken)
            self.assertEqual(self.clean(ws), saved | {lost.name})
        ws.file.write_bytes(registry)
        self.assertEqual(self.clean(ws), saved)

    def test_project_on_a_disconnected_disk(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key, = self.synchronized(ws)
        saved = self.snapshots(ws)
        self.assertEqual(len(saved), 2)
        ws.close()
        away = [(path, path.with_name(path.name + " диск")) for path in (self.root, self.addon)]
        for path, other in away:
            path.rename(other)
        ws = self.workspace(self.outside)
        self.assertEqual(self.clean(ws), saved)
        ws.close()
        for path, other in away:
            other.rename(path)
        ws = self.workspace(self.outside)
        self.assertEqual(self.update(ws, key), ("done", []))
        self.assertEqual(self.db.exports, [])

    def test_another_window(self):
        ws = self.workspace(self.outside)
        first, second = self.synchronized(ws, "Первое", "Второе")
        saved = self.snapshots(ws)
        # Окно с другим профилем открыто раньше и ещё показывает удалённое приложение.
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "other")):
            window = self.workspace(self.outside)
        self.assertEqual(window.state["apps"], ws.state["apps"])
        self.change(ws, op="unbind", id=first)
        ws.snapshots.worker.join()
        self.assertEqual(self.snapshots(ws), saved)
        self.assertEqual(self.update(window, first), ("done", []))
        self.assertEqual(self.db.exports, [])
        window.close()
        self.assertEqual(self.clean(ws), {self.job(ws, second).state_file("").name})

    def test_lost_snapshot(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        write(self.root, MODULE, LOCAL)
        write(self.db.trees[""], OTHER, REMOTE)
        own = self.job(ws, key).state_file("")
        own.replace(own.with_suffix(".lost"))
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertEqual(self.db.exports, [""])
        self.assertEqual({row["file"] for row in ws.platform.review.rows}, {MODULE, OTHER})
        self.assertEqual((self.database(), self.database(OTHER)), ("// 1", REMOTE))


if __name__ == "__main__":
    unittest.main()
