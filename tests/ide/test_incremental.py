"""Portable checks for index matching and the archives handed to 1C."""

import os
import re
import sys
import threading
import unittest
from contextlib import closing
from hashlib import sha256
from shutil import copytree
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
import project_writes
from base_status import changed_objects
from event_log import EventLog
from incremental import FullPlan, PartialPlan, VersionIndex, command_line_plan, module_plan, zip_steps
from incoming import Incomplete, selected_files, selection, template_files
from infobase_sync import Update
from metadata_merge import Comparison
from merge_support import RULES
from metadata import Dump, Support
from storage import project_data, runtime, workspace_scope
from platform1c import Platform, batch
from platform_execution import DesignerAgent, DesignerBatch, IbcmdBatch, IbsrvAgent, current_execution
from platform_session import PlatformSession, WorkspaceConnection, session_scope
from project_removal import SourceRemovals
from projects import Workspace
from process_log import PlatformFailure, ProcessLog
from project_setup import import_generation
from reader_processes import OperationStopped


INDEX = """<ConfigDumpInfo xmlns="urn:sample"><ConfigVersions>
<Metadata name="Catalog.Тест" id="object" configVersion="v1">
  <Metadata name="Catalog.Тест.Attribute.Поле" id="child"/>
</Metadata>
<Metadata name="Catalog.Тест.ObjectModule" id="different-id" configVersion="v2"/>
</ConfigVersions></ConfigDumpInfo>"""
XML = """<MetaDataObject><Catalog uuid="object"><Properties><Name>Тест</Name></Properties>
<ChildObjects><Attribute uuid="child"><Properties><Name>Поле</Name></Properties></Attribute>
</ChildObjects></Catalog></MetaDataObject>"""
MODULE = "Catalogs/Тест/Ext/ObjectModule.bsl"
DESCRIPTOR = "Catalogs/Тест.xml"
FORM_DESCRIPTOR = "Catalogs/Тест/Forms/Выбор.xml"
FORM_LAYOUT = "Catalogs/Тест/Forms/Выбор/Ext/Form.xml"
FORM_MODULE = "Catalogs/Тест/Forms/Выбор/Ext/Form/Module.bsl"
FORM_PICTURE = FORM_LAYOUT[:-4] + "/Items/Знак/Picture.png"
FORM_HEADER = FORM_LAYOUT[:-4] + "/Items/Поле/HeaderPicture.png"
FORM_FILES = {
    FORM_DESCRIPTOR: '<MetaDataObject><Form uuid="form"><Properties><Name>Выбор</Name></Properties></Form></MetaDataObject>'.encode(),
    FORM_LAYOUT: b"<Form/>",
}


class ExecutionModes(unittest.TestCase):
    def test_selection_follows_actual_connection_and_database(self):
        for standalone, batch_mode, held_mode in [(True, IbcmdBatch, IbsrvAgent), (False, DesignerBatch, DesignerAgent)]:
            base = dict(kind="file", folder="main", useStandalone=standalone)
            session = SimpleNamespace(autonomous=standalone, matches=lambda db: db == base)
            with session_scope(session):
                self.assertIsInstance(current_execution(base), held_mode)
                self.assertIsInstance(current_execution(dict(base, folder="secondary")), batch_mode)
            self.assertIsInstance(current_execution(base), batch_mode)

    def test_only_ibcmd_with_local_debug_client_changes_preflight(self):
        base = dict(kind="file", useStandalone=True)
        debug = Mock()
        debug.can_terminate.return_value = True
        for mode in [DesignerBatch(), DesignerAgent(Mock()), IbsrvAgent(Mock())]:
            self.assertIs(mode.inspection_base(base, debug), base)
        batch_mode = IbcmdBatch()
        self.assertFalse(batch_mode.inspection_base(base, debug)["useStandalone"])
        self.assertTrue(base["useStandalone"])
        remote = dict(base, kind="server")
        self.assertIs(batch_mode.inspection_base(remote, debug), remote)
        debug.can_terminate.return_value = False
        self.assertIs(batch_mode.inspection_base(base, debug), base)

    def test_agent_failure_never_retries_write_in_batch(self):
        for mode in [IbsrvAgent, DesignerAgent]:
            agent = Mock()
            agent.execute.side_effect = PlatformFailure("failed", "connection closed")
            activity = Mock()
            with self.assertRaises(PlatformFailure):
                mode(agent).run(None, {}, [], "", ["/UpdateDBCfg"], activity, None)
            agent.execute.assert_called_once_with(["/UpdateDBCfg"])
            activity.returned.assert_called_once_with(1)

    def test_xml_agent_error_reaches_workspace_log(self):
        for outside in (False, True):
            with self.subTest(outside=outside), TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                source = root / "source"
                source.mkdir()
                workspace = root / "workspace" if outside else source
                with closing(EventLog(workspace)) as events:
                    base = dict(name="Test", kind="file", folder=str(root / "db"))
                    agent = PlatformSession.__new__(PlatformSession)
                    agent.base = base
                    agent.matches = lambda db: db == base
                    agent.files = workspace / ".metadata/BetterTools/tmp"
                    agent.files.mkdir(parents=True)
                    agent.generations = {}
                    agent.autonomous = outside
                    agent.alive = lambda: True
                    agent.transport = Mock()
                    missing = "Catalogs/Тест/Templates/Пример.xml"

                    def request(timeout, command):
                        folder = next(agent.files.glob("bt-command-*"))
                        path = "local:///" + folder.name if outside else folder.as_posix()
                        issue = dict(message=f"Нет файла - {path}/input/{missing}", level="error", data="private")
                        body = [dict(type="loading-issue", body=issue), dict(type="unknown", body="private"),
                                dict(type="loading-issue", body=dict(message="Строка 42\nPassword=secret"))]
                        return [{"type": "error", "error-type": "ConfigFilesError", "message": "Ошибка",
                                 "body": body if detailed else []}]

                    agent.transport.request.side_effect = request
                    platform = Platform(events=events)
                    for detailed in (True, False):
                        stage = agent.files.parent / "stage"
                        stage.mkdir()
                        listing = stage.with_suffix(".txt")
                        listing.write_text(DESCRIPTOR + "\n" + MODULE, "utf-8-sig")
                        flags = ["/LoadConfigFromFiles", stage, "-Extension", "Добавка", "-listFile", listing, "-partial"]
                        with session_scope(agent):
                            platform.execute(root, base, [], [("Импорт", flags)])
                        entry = events.read(0)["entries"][-1]
                        self.assertEqual(entry["level"], "error")
                        details = entry["details"]
                        for value in ("ConfigFilesError", "Добавка", DESCRIPTOR, MODULE, "код 1"):
                            self.assertIn(value, details)
                        for value in ("private", "secret", "bt-command-", str(root), "local:///"):
                            self.assertNotIn(value, str(entry))
                        self.assertEqual(missing in details, detailed)
                        self.assertEqual("Строка 42" in details, detailed)
                        self.assertFalse(list(agent.files.iterdir()))
                    self.assertEqual(agent.transport.request.call_count, 2)
                    if outside:
                        self.assertFalse((source / ".metadata").exists())

    def test_only_ibsrv_uses_web_service_and_its_debug_server(self):
        agent = Mock(folder=Path("platform"), client_url="http://localhost/example",
                     debug_url="http://localhost/debug", debug_alias="db")
        common = ["/F", "main", "/N", "Tester"]
        for mode in [DesignerBatch(), IbcmdBatch(), DesignerAgent(agent)]:
            self.assertEqual(mode.debug_target(agent.folder, "managed", common, "", ""), ("", "", None))
            self.assertEqual(common[:2], ["/F", "main"])
        held = IbsrvAgent(agent)
        with self.assertRaises(ValueError):
            held.debug_target(agent.folder, "managed", common, "", "")
        self.assertEqual(held.debug_target(agent.folder, "thin", common, "", ""),
                         (agent.debug_url, agent.debug_alias, agent))
        self.assertEqual(common, ["/WS", agent.client_url, "/N", "Tester"])


class Incremental(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.root = self.folder / "src"
        (self.root / MODULE).parent.mkdir(parents=True)
        (self.root / MODULE).write_bytes(b"// first")
        (self.root / DESCRIPTOR).write_text(XML, encoding="utf-8")
        (self.root / "Configuration.xml").write_bytes(b"<MetaDataObject><Configuration/></MetaDataObject>")
        (self.root / "ConfigDumpInfo.xml").write_text("stale", encoding="utf-8")
        (self.root / ".private").write_bytes(b"secret")
        self.workspace = SimpleNamespace(file=self.folder / "ws.json", state={"revision": 1})
        base = dict(name="Test", kind="file", folder=str(self.folder / "db"))
        self.app = dict(id="app", owner="main", updates=["main"], base=base)
        self.projects = [dict(id="main", owner="", label="Проект", kind="configuration", path=str(self.root))]
        self.activity = ProcessLog(lambda _: None, "Проект", 4)
        self.index = VersionIndex(INDEX)

    def prepare(self, mode, engine):
        body = dict(command="update", engine=engine, syncMode=mode, confirm="app")
        update = Update(self.workspace, self.app, self.projects, body)
        targets = batch(self.app, self.projects, body)
        update.indexes[""] = self.index
        update.baselines[""] = update.saved("")
        return update, update.prepare(targets, self.folder, self.activity)

    def test_zip_modes(self):
        first, steps = self.prepare("auto", "ibcmd")
        self.assertIn("нет проверенной версии проекта для сравнения", self.activity.current["title"])
        archive = self.folder / "project-0.zip"
        self.assertIn(archive, steps[0][1])
        with ZipFile(archive) as data:
            self.assertEqual(set(data.namelist()), {MODULE, DESCRIPTOR, "Configuration.xml"})
        archive.unlink()
        first.record("", self.index, first.inputs[""])
        self.assertEqual(self.prepare("auto", "designer")[1], [])
        _, full = self.prepare("full", "designer")
        self.assertIn("выбрано полное обновление", self.activity.current["title"])
        # Without a folder before the key, 1C on Linux reads the path of the archive as its own switches.
        source = "" if os.name == "nt" else self.folder
        self.assertEqual(full[0][1], ["/LoadConfigFromFiles", source, "-Archive", archive])
        self.assertNotIn("-partial", full[0][1])
        archive.unlink()
        (self.root / MODULE).write_bytes(b"// second")
        for engine, flag in [("ibcmd", "--partial"), ("designer", "-partial")]:
            update, steps = self.prepare("auto", engine)
            self.assertEqual(update.partial[""].files, [MODULE])
            self.assertIn(flag, steps[0][1])
            with ZipFile(archive) as data:
                self.assertEqual(data.namelist(), [MODULE])
                self.assertEqual(data.read(MODULE), b"// second")
            archive.unlink()

    def test_broken_xml_names_the_file(self):
        first, _ = self.prepare("auto", "ibcmd")
        first.record("", self.index, first.inputs[""])
        (self.folder / "project-0.zip").unlink()
        (self.root / DESCRIPTOR).write_text(XML[:-5], encoding="utf-8")
        with self.assertRaisesRegex(ValueError, DESCRIPTOR + r" · unclosed token: line \d+"):
            self.prepare("auto", "ibcmd")

    def configure_source(self):
        config = '<Metadata name="Configuration.Демо" id="cfg" configVersion="01"/>'
        self.index = VersionIndex(INDEX.replace("</ConfigVersions>", config + "</ConfigVersions>"))
        (self.root / "Configuration.xml").write_text(
            '<MetaDataObject><Configuration uuid="cfg"><Properties><Name>Демо</Name></Properties>'
            '<ChildObjects><Catalog>Тест</Catalog></ChildObjects></Configuration></MetaDataObject>', encoding="utf8")
        self.workspace.index = self.folder / "profile" / "workspaces" / "src.json"

    def sync_fixture(self):
        self.configure_source()
        update = Update(self.workspace, self.app, self.projects, {"command": "update", "engine": "ibcmd"})
        update.generations[""] = "a" * 40
        update.record("", self.index)
        return update

    def test_debug_before_pending_apply(self):
        update = self.sync_fixture()
        update.pending_file("").write_bytes(b"")
        with patch("infobase_sync.generation_id", return_value="a" * 40) as generation:
            reason = update.debug_status(self.folder, update.base, self.activity)
            self.assertIn("Загружено, но не применено к базе", reason)
            generation.assert_not_called()

    def check_queued_merge(self, *, resume=True, stale=False, fail_upload=False, reconnected=False):
        update = self.sync_fixture()
        update.body["confirm"] = "app"
        source = copytree(self.root, self.folder / "database")
        (source / MODULE).write_bytes(b"// incoming")
        view = Comparison(1, "Review")
        self.addCleanup(view.close)
        view.compare(self.projects[0], source, database=True)
        view.update = update
        update.indexes[""] = self.index
        update.baselines[""] = update.saved("")
        ws = Workspace.__new__(Workspace)
        ws.runtime = self.folder / "area/.metadata/BetterTools"
        ws.file = self.folder / "area/.BetterTools/test/workspace.json"
        ws.state = dict(revision=1, projects=self.projects, apps=[self.app], defaults={})
        ws.guard, ws.writer = threading.RLock(), threading.Lock()
        ws.parallel, ws.sources = [], None
        ws.external_builds = {}
        ws.analyzer = SimpleNamespace(activity=None)
        ws.removals = SourceRemovals(ws)
        self.addCleanup(ws.removals.close)
        ws.languages, ws.dumps = {}, {}
        platform = ws.platform = Platform(ws.guard)
        platform.review = view
        platform.progress = dict(state="review", review=view.token)
        command = dict(op="merge", revision=1, token=view.token, selected=[0],
                       confirm=True, resume=resume, application="app")
        started, release, done = threading.Event(), threading.Event(), threading.Event()
        apply = view.apply_selection

        def transfer(*args):
            started.set()
            if not release.wait(5):
                raise AssertionError("Admission waited for platform IO")
            return apply(*args)

        drain = platform.drain_builds

        def finish(result):
            drain(result)
            done.set()

        with patch.object(platform, "platform_folder", return_value=self.folder), \
                patch.object(platform, "drain_builds", side_effect=finish), \
                patch.object(view, "apply_selection", side_effect=transfer), patch("infobase_sync.generation_id") as check, \
                patch("metadata_merge.inventory", side_effect=AssertionError("duplicate inventory")), \
                patch("infobase_sync.export") as export, patch("infobase_sync.export_delta") as delta, \
                patch.object(update, "prepare", return_value=[]) as prepare:
            try:
                if fail_upload:
                    prepare.side_effect = ValueError("ZIP failure")
                if reconnected:
                    update.connection = Mock()
                    update.connection.ensure.return_value = Mock(autonomous=True)
                self.assertEqual(ws.change(command)["progress"]["state"], "running")
                if reconnected:
                    self.assertTrue(done.wait(5))
                    self.assertEqual(platform.progress["state"], "error")
                    self.assertIn("Сеанс базы изменился", platform.progress["message"])
                    self.assertFalse(started.is_set())
                    self.assertEqual((self.root / MODULE).read_bytes(), b"// first")
                    prepare.assert_not_called()
                    return
                self.assertTrue(started.wait(3))
                self.assertTrue(platform.busy())
                self.assertEqual(platform.updating, {"main"})
                self.assertTrue(ws.writer.acquire(blocking=False))
                ws.writer.release()
                with self.assertRaises(ValueError):
                    ws.change(command)
                self.assertEqual((self.root / MODULE).read_bytes(), b"// first")
                if stale:
                    (self.root / MODULE).write_bytes(b"// changed")
            finally:
                release.set()
            self.assertTrue(done.wait(5))
            result = platform.progress
            self.assertEqual(result["state"], "error" if stale or fail_upload else "done", result)
            check.assert_not_called()
            export.assert_not_called()
            delta.assert_not_called()
            self.assertEqual(prepare.called, resume and not stale)
            self.assertEqual(result.get("updated"), ["main"] if resume and result["state"] == "done" else None)
            self.assertEqual(result["process"].get("mergedProjects", []), [] if stale else ["main"])
            self.assertEqual((self.root / MODULE).read_bytes(), b"// changed" if stale else b"// incoming")
            self.assertFalse(platform.updating)
            self.assertFalse(view.folder.exists())

    def test_reconnected_agent_does_not_take_over_batch_review(self):
        self.check_queued_merge(reconnected=True)

    def test_queued_resume(self):
        self.check_queued_merge()

    def test_queued_project_only(self):
        self.check_queued_merge(resume=False)

    def test_compare_only_review(self):
        update = self.sync_fixture()
        update.mode = "compare"

        def export(folder, base, name, source, activity):
            copytree(self.root, source)
            (source / MODULE).write_bytes(b"// database")

        with patch.object(update, "export_for_review", side_effect=export), \
                closing(update.compare_only(self.folder, update.base, self.activity)) as view:
            response = view.view()
            self.assertFalse(response["database"])
            self.assertFalse(response["alerts"])
            self.assertEqual([r["file"] for r in response["rows"]], [MODULE])

    def test_stale_before_merge(self):
        self.check_queued_merge(stale=True)

    def test_upload_failure_after_merge(self):
        self.check_queued_merge(fail_upload=True)

    def test_move_project_and_switch_engine(self):
        first = self.sync_fixture()
        switched = Update(self.workspace, self.app, self.projects, {"command": "update", "engine": "designer"})
        self.assertEqual(first.state_file(""), switched.state_file(""))
        with patch("infobase_sync.generation_id", return_value="a" * 40), patch("infobase_sync.export") as export:
            self.assertIsNone(switched.before(self.folder, switched.base, self.activity))
            self.assertEqual(switched.prepare([("", self.root)], self.folder, self.activity), [])
            export.assert_not_called()
        other = copytree(self.root, self.folder / "clone")
        self.workspace.index = self.workspace.index.with_name("clone.json")
        self.workspace.file = other / "workspace.json"
        app = dict(self.app, id="new", owner="clone", updates=["clone"])
        project = dict(self.projects[0], id="clone", path=str(other))
        second = Update(self.workspace, app, [project], {"command": "update", "engine": "designer"})
        # У другого приложения и другого проекта свой снимок, даже если база та же.
        self.assertNotEqual(first.state_file(""), second.state_file(""))
        self.assertEqual(second.saved(""), {})
        (self.root / "Configuration.xml").write_text('<MetaDataObject><Configuration uuid="other"/></MetaDataObject>')
        self.assertEqual(switched.saved(""), {})

    def test_version_step_keeps_designer_command(self):
        with patch("project_setup.run"):
            for name in ("", "Дополнение"):
                with import_generation(self.folder, self.app["base"], name, self.activity):
                    step = self.activity.current
                    label = name or "Основная конфигурация"
                    self.assertEqual(step["title"], label + " · Проверка версии в базе")
                    self.assertEqual(step["command"], "1cv8 DESIGNER /GetConfigGenerationID" +
                                     (" -Extension" if name else ""))

    def test_import_checks_each_generation_before_accepting_sources(self):
        args = self.folder, self.app["base"], "Расширение", self.activity
        with patch("project_setup.generation_id", side_effect=["a" * 40, "b" * 40]) as read:
            with self.assertRaisesRegex(ValueError, "Повторите импорт"):
                with import_generation(*args):
                    self.assertEqual(read.call_count, 1)
            self.assertEqual([call.args[2] for call in read.call_args_list], ["Расширение"] * 2)
        with patch("project_setup.generation_id", return_value=None):
            with import_generation(*args) as generation:
                self.assertIsNone(generation)

    def test_empty_import_reuses_generation_only_for_unchanged_sources(self):
        update = self.sync_fixture()
        self.projects[0]["sourceUuid"] = "cfg"
        update.generations[""] = "0" * 40
        update.record("", VersionIndex("<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>"))
        with patch("infobase_sync.generation_id", return_value="0" * 40), patch("infobase_sync.export") as export:
            for changed in (False, True):
                if changed:
                    (self.root / MODULE).write_bytes(b"// changed")
                job = Update(self.workspace, self.app, self.projects, update.body)
                activity = ProcessLog(lambda _: None, "Test", 3)
                self.assertIsNone(job.before(self.folder, job.base, activity))
                plan = job.prepare([("", self.root)], self.folder, activity)
                self.assertEqual(bool(plan), changed)
            export.assert_not_called()
        (self.root / "Configuration.xml").write_text('<MetaDataObject><Configuration uuid="other"/></MetaDataObject>')
        self.assertEqual(update.saved(""), {})

    def test_changed_generation_during_export(self):
        update = self.sync_fixture()
        saved = update.state_file("").read_bytes()
        with patch("infobase_sync.generation_id", side_effect=["b", "c"]), \
                patch.object(update, "read_delta", return_value=self.index):
            with self.assertRaisesRegex(ValueError, "изменилась"):
                update.before(self.folder, update.base, self.activity)
        self.assertEqual(saved, update.state_file("").read_bytes())

    def test_first_object_module_requires_verified_owner_and_slot(self):
        empty = VersionIndex(INDEX.replace(
            '<Metadata name="Catalog.Тест.ObjectModule" id="different-id" configVersion="v2"/>', ''))
        previous = {DESCRIPTOR: "old"}
        current = {**previous, MODULE: "first"}
        plan = empty.partial(self.root, previous, current)
        self.assertEqual(plan.files, [MODULE])
        self.assertEqual(plan.existing, {"object"})
        self.assertEqual(plan.new_modules, {MODULE})
        empty.verify_partial(plan, self.index)
        with self.assertRaises(ValueError):
            empty.verify_partial(plan, empty)
        for rel in [MODULE.replace("ObjectModule", "Module"), MODULE.replace("Тест", "Другой")]:
            self.assertIsNone(empty.partial(self.root, previous, {**previous, rel: "new"}))
        (self.root / DESCRIPTOR).write_text(XML.replace('uuid="object"', 'uuid="new"'), encoding="utf8")
        self.assertIsNone(empty.partial(self.root, previous, current))

    def test_warm_selected_extensions_on_each_file_connection(self):
        ws = Workspace.__new__(Workspace)
        ws.state = dict(projects=self.projects, apps=[self.app], defaults={"main": "app"})
        for name in ["First", "Missing", "Second", "Disabled", "Foreign", "Offline"]:
            path = self.folder / name
            path.mkdir()
            if name != "Offline":
                (path / "Configuration.xml").write_text(
                    f"<MetaDataObject><Configuration><Properties><Name>{name}</Name></Properties>"
                    "</Configuration></MetaDataObject>")
            self.projects.append(dict(id=name, kind="extension", label="Label " + name, path=str(path),
                                      owner="other" if name == "Foreign" else "main"))
            if name != "Disabled":
                self.app["updates"].append(name)
        connection = WorkspaceConnection(Mock(), ws.connection_extension_paths)
        self.app["base"]["keepConnection"] = True
        base = ws.main_base()
        agent = Mock(autonomous=True, label="agent", generations={})

        def query(folder, base, name, *args, **kwargs):
            if name == "Missing":
                raise PlatformFailure("missing", "not found", reason="ExtensionNotFound")
            agent.generations[name] = "a" * 40

        with patch("platform_session.PlatformSession", return_value=agent), \
                patch("project_setup.generation_id", side_effect=query) as read:
            self.assertIs(connection.ensure(self.folder, base), agent)
            self.assertIs(connection.ensure(self.folder, base), agent)
            self.assertEqual([c.args[2] for c in read.call_args_list], ["", "First", "Missing", "Second"])
            self.assertEqual(set(agent.generations), {"", "First", "Second"})
            connection.pause()
            read.reset_mock()
            connection.ensure(self.folder, dict(base, kind="server"))
            self.assertEqual([c.args[2] for c in read.call_args_list], [""])
            connection.close()

    def test_generation_invalidation_targets_only_the_written_configuration(self):
        session = PlatformSession.__new__(PlatformSession)
        session.generations = {"": "a", "First": "b", "Second": "c"}
        session.invalidate_generation("")
        self.assertEqual(session.generations, {"First": "b", "Second": "c"})
        session.cache_generation("", "d" * 40)
        session.invalidate_generation("First")
        self.assertEqual(session.generations, {"": "d" * 40, "Second": "c"})

    def test_designer_nested_generation_after_apply(self):
        agent = PlatformSession.__new__(PlatformSession)
        agent.alive = lambda: True
        agent.transport = Mock()
        for values, expected in [(["a" * 40], "a" * 40), ([], None), (["bad"], None),
                                 (["a" * 40, "b" * 40], None)]:
            agent.generations = {"Example": "c" * 40}
            body = [{"type": "dbstru", "body": "d" * 40}]
            body.extend({"type": "generation-id", "body": value} for value in values)
            agent.transport.request.return_value = [{"type": "success", "body": body}]
            agent.execute(["/UpdateDBCfg", "-Extension", "Example"])
            self.assertEqual(agent.generations.get("Example"), expected)
        agent.transport.request.return_value = [{"type": "success", "body": "e" * 40}]
        agent.execute(["/UpdateDBCfg"])
        self.assertEqual(agent.generations[""], "e" * 40)

    def test_ibsrv_retains_returned_index_for_external_edit(self):
        first = self.sync_fixture()
        agent = SimpleNamespace(autonomous=True, label="ibsrv", generations={})

        def job():
            return Update(self.workspace, self.app, self.projects, first.body)

        with patch("platform_execution.active_session", return_value=agent), \
                patch("infobase_sync.generation_id", return_value="a" * 40) as generation, \
                patch("infobase_sync.export", side_effect=AssertionError("unexpected export")), \
                patch("infobase_sync.export_delta", side_effect=AssertionError("stale index")):
            for token in ["b", "c"]:
                (self.root / MODULE).write_text("// " + token)
                update = job()
                self.assertIsNone(update.before(self.folder, update.base, self.activity))
                directory = self.folder / token
                directory.mkdir()
                steps = update.prepare([("", self.root)], directory, self.activity)
                self.assertIn("-partial", steps[0][1])
                self.assertEqual(update.partial[""].files, [MODULE])
                self.assertIn("-UpdateConfigDumpInfo", steps[0][1])
                candidate = update.load_indexes[""]
                self.assertEqual(VersionIndex.read(steps[0][1][1]).version, update.indexes[""].version)
                (candidate / "ConfigDumpInfo.xml").write_text(self.index.text.replace("v2", token), encoding="utf8")
                self.assertNotEqual(update.saved("")["generationId"], token * 40)
                generation.return_value = token * 40
                agent.generations[""] = token * 40
                update.after(self.folder, update.base, self.activity)
                saved = update.saved("")
                self.assertEqual(saved["generationId"], token * 40)
                self.assertEqual(saved["files"], update.inputs[""])
                self.assertEqual(saved["index"].rows["different-id"][1], token)
                self.assertEqual(job().debug_status(self.folder, update.base, self.activity), "")
                check = job()
                self.assertIsNone(check.before(self.folder, check.base, self.activity))
                self.assertEqual(check.prepare([("", self.root)], directory, self.activity), [])

        def external(folder, base, dest, name, previous, callback):
            self.assertEqual(VersionIndex(previous).rows["different-id"][1], "c")
            (dest / MODULE).parent.mkdir(parents=True)
            (dest / MODULE).write_bytes(b"// remote")
            (dest / "ConfigDumpInfo.xml").write_text(self.index.text.replace("v2", "v3"), encoding="utf8")

        with patch("platform_execution.active_session", return_value=agent), \
                patch("infobase_sync.generation_id", return_value="d" * 40), \
                patch("infobase_sync.configuration_changes", return_value="Modified: Catalog.Тест.ObjectModule"), \
                patch("infobase_sync.export", side_effect=AssertionError("full export")), \
                patch("infobase_sync.export_delta", side_effect=external) as delta:
            self.assertTrue(job().debug_status(self.folder, first.base, self.activity))
            delta.assert_not_called()
            with closing(job().before(self.folder, first.base, self.activity)) as review:
                self.assertEqual([(r["file"], r["origin"]) for r in review.rows], [(MODULE, "База")])
            delta.assert_called_once()
        (self.root / "Configuration.xml").write_text('<MetaDataObject><Configuration uuid="other"/></MetaDataObject>')
        self.assertEqual(job().saved(""), {})

    def generation_fixture(self):
        update = self.sync_fixture()
        update.source_uuids[""] = "cfg"
        update.record("", None)
        self.agent = SimpleNamespace(autonomous=True, label="ibsrv", generations={})
        self.enterContext(patch("platform_execution.active_session", return_value=self.agent))
        self.generation = self.enterContext(patch("infobase_sync.generation_id", return_value="a" * 40))
        self.read_index = self.enterContext(patch.object(update, "read_index", return_value=self.index))
        return update

    def test_ibsrv_requests_fresh_index_for_structural_change(self):
        update = self.generation_fixture()
        (self.root / DESCRIPTOR).write_text(XML.replace("</Name>", "</Name><Comment/>", 1), encoding="utf8")
        self.assertIsNone(update.before(self.folder, update.base, self.activity))
        self.read_index.assert_not_called()
        update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder)
        self.assertEqual(update.partial[""].files, [DESCRIPTOR])
        self.generation.return_value = "b" * 40
        (update.load_indexes[""] / "ConfigDumpInfo.xml").write_text(self.index.text.replace("v1", "v4"), "utf8")
        update.after(self.folder, update.base, self.activity)
        self.read_index.assert_called_once()
        self.assertEqual(update.saved("")["index"].rows["object"][1], "v4")

    def test_ibsrv_generation_unavailable_after_apply(self):
        update = self.generation_fixture()
        (self.root / MODULE).write_bytes(b"// next")
        self.assertIsNone(update.before(self.folder, update.base, self.activity))
        update.prepare([("", self.root)], self.folder, self.activity)
        self.read_index.assert_not_called()
        self.generation.return_value = None
        (update.load_indexes[""] / "ConfigDumpInfo.xml").write_text(self.index.text.replace("v2", "v3"), "utf8")
        update.after(self.folder, update.base, self.activity)
        self.read_index.assert_not_called()
        saved = update.saved("")
        self.assertIsNone(saved["generationId"])
        self.assertEqual(saved["index"].rows["different-id"][1], "v3")

    def test_ibsrv_does_not_publish_before_checking_other_targets(self):
        update = self.generation_fixture()
        original = update.state_file("").read_bytes()
        (self.root / MODULE).write_bytes(b"// next")
        self.assertIsNone(update.before(self.folder, update.base, self.activity))
        update.prepare([("", self.root)], self.folder, self.activity)
        (update.load_indexes[""] / "ConfigDumpInfo.xml").write_text(self.index.text.replace("v2", "v3"), "utf8")
        update.projects["other"] = {"label": "Расширение"}
        update.baselines["other"] = update.baselines[""]
        update.indexes["other"] = None
        self.generation.return_value = "b" * 40
        with self.assertRaisesRegex(ValueError, "другой проект"):
            update.after(self.folder, update.base, self.activity)
        self.assertEqual(update.state_file("").read_bytes(), original)

    def check_server_agent(self, *, extension):
        self.configure_source()
        self.app["base"] = {"name": "Test", "kind": "server", "server": "localhost", "ref": "test",
                            "keepConnection": True}
        name = "Демо" if extension else ""
        if extension:
            self.projects[0]["kind"] = "extension"
        body = {"command": "extension", "extension": "main"} if extension else {"command": "update", "syncMode": "full"}
        update = Update(self.workspace, self.app, self.projects, body)
        update.generations[name] = "a" * 40
        update.record(name, self.index)
        (self.root / MODULE).write_bytes(b"// changed")
        updated = self.index.text.replace("v2", "v3")
        commands = []

        def request(timeout, *, command):
            commands.append(command.split()[1])
            self.assertEqual("--extension=Демо" in command, extension)
            if commands[-1] == "generation-id":
                result = "a" * 40 if len(commands) == 1 else "b" * 40
            elif commands[-1] == "load-config-from-files":
                self.assertIn("--update-config-dump-info", command)
                dest = agent.files / command.split("--dir=")[1].split()[0] / "ConfigDumpInfo.xml"
                if extension:
                    self.assertIn("--partial", command)
                    self.assertEqual(dest.read_text("utf-8-sig"), self.index.text)
                dest.write_text(updated, "utf8")
                result = ""
            else:
                self.assertEqual(commands[-1], "update-db-cfg")
                result = [{"type": "generation-id", "body": "b" * 40}]
            return [{"type": "success", "body": result}]

        # macOS 的系统临时路径 /var 含符号链接。与实际连接一样，在已解析的工作区内创建会话。
        workspace = SimpleNamespace(runtime=runtime(self.folder))
        with workspace_scope(workspace), patch.object(PlatformSession, "start"):
            agent = PlatformSession(self.folder, update.base)
        self.addCleanup(agent.close)
        self.assertEqual(agent.root.parent, workspace.runtime / "tmp")
        agent.files = agent.root
        agent.alive = lambda: True
        agent.transport = Mock()
        agent.transport.request.side_effect = request
        with session_scope(agent):
            self.assertIsNone(update.before(self.folder, update.base, self.activity))
            steps = update.prepare([(name, self.root)], self.folder, self.activity)
            for _, flags in steps:
                agent.execute(flags)
            update.after(self.folder, update.base, self.activity)
            self.assertEqual(commands, ["generation-id", "load-config-from-files", "update-db-cfg"])
            saved = update.saved(name)
            self.assertEqual(saved["generationId"], "b" * 40)
            self.assertEqual(saved["index"].text, updated)
            repeat = Update(self.workspace, self.app, self.projects, {"command": "update"})
            activity = ProcessLog(lambda _: None, "Повтор", 4)
            self.assertIsNone(repeat.before(self.folder, repeat.base, activity))
            self.assertEqual(repeat.prepare([(name, self.root)], self.folder, activity), [])
            self.assertEqual(commands[3:], ["generation-id"])

    def test_server_agent_partial_extension(self):
        self.check_server_agent(extension=True)

    def test_server_agent_full_configuration(self):
        self.check_server_agent(extension=False)

    def test_designer_success_does_not_recheck_generation_or_unchanged_index(self):
        update = self.sync_fixture()
        agent = SimpleNamespace(autonomous=False, label="Designer", base=update.base, generations={"": "b" * 40})
        (self.root / MODULE).write_bytes(b"// changed")
        with patch("platform_execution.active_session", return_value=agent), \
                patch("infobase_sync.generation_id", return_value="a" * 40) as generation, \
                patch("infobase_sync.configuration_changes", side_effect=AssertionError("unexpected changes query")), \
                patch.object(VersionIndex, "verify_partial", side_effect=AssertionError("unexpected XML check")):
            self.assertIsNone(update.before(self.folder, update.base, self.activity))
            update.prepare([("", self.root)], self.folder, self.activity)
            (update.load_indexes[""] / "ConfigDumpInfo.xml").write_text(self.index.text, "utf8")
            generation.reset_mock()
            update.after(self.folder, update.base, self.activity)
            generation.assert_not_called()
        self.assertEqual(update.saved("")["generationId"], "b" * 40)

    def test_ibsrv_legacy_external_edit_needs_only_one_full_export(self):
        update = self.generation_fixture()
        self.generation.return_value = "b" * 40
        self.assertTrue(update.debug_status(self.folder, update.base, self.activity))
        self.read_index.assert_not_called()
        with patch.object(update, "incoming_source", return_value=(self.root, None)), \
                patch.object(Comparison, "compare"):
            self.assertIsNone(update.before(self.folder, update.base, self.activity))
            self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity), [])
        self.read_index.assert_called_once()
        saved = update.saved("")
        self.assertEqual(saved["generationId"], "b" * 40)
        self.assertEqual(saved["index"].version, self.index.version)

    def test_ibsrv_rejects_unrelated_load_index(self):
        update = self.generation_fixture()
        original = update.state_file("").read_bytes()
        (self.root / MODULE).write_bytes(b"// next")
        self.assertIsNone(update.before(self.folder, update.base, self.activity))
        update.prepare([("", self.root)], self.folder, self.activity)
        (update.load_indexes[""] / "ConfigDumpInfo.xml").write_text(self.index.text.replace('"cfg"', '"other"'), "utf8")
        self.generation.return_value = "b" * 40
        with self.assertRaisesRegex(ValueError, "другой конфигурации"):
            update.after(self.folder, update.base, self.activity)
        self.assertEqual(update.state_file("").read_bytes(), original)

    def test_ibsrv_change_list_and_full_dump_request(self):
        update = self.sync_fixture()
        agent = SimpleNamespace(autonomous=True, label="ibsrv")
        with patch("platform_execution.active_session", return_value=agent), \
                patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.configuration_changes", return_value="") as changes, \
                patch.object(update, "read_index", return_value=self.index) as full, \
                patch("infobase_sync.export_delta") as delta:
            self.assertIsNone(update.before(self.folder, update.base, self.activity))
            full.assert_not_called()
            changes.return_value = "FullDump"
            self.assertIsNone(update.before(self.folder, update.base, self.activity))
            full.assert_called_once()
            changes.side_effect = PlatformFailure("locked", "Ошибка исключительной блокировки")
            with self.assertRaises(PlatformFailure):
                update.before(self.folder, update.base, self.activity)
            full.assert_called_once()
            delta.assert_not_called()

    def test_ibsrv_requests_missing_delta_files_by_metadata_name(self):
        update = self.sync_fixture()
        agent = SimpleNamespace(autonomous=True, label="ibsrv")
        changed = self.index.text.replace("v2", "v3")

        def incomplete(folder, base, output, name, previous, callback):
            output.mkdir()
            (output / "ConfigDumpInfo.xml").write_text(changed, "utf8")

        def supplement(folder, base, output, name, objects, callback):
            self.assertIn("Catalog.Тест.ObjectModule", objects)
            (output / MODULE).parent.mkdir(parents=True)
            (output / MODULE).write_bytes(b"// incoming")

        with patch("platform_execution.active_session", return_value=agent), \
                patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.configuration_changes", return_value="Modified: Catalog.Тест.ObjectModule"), \
                patch("infobase_sync.export_delta", side_effect=incomplete), \
                patch("infobase_sync.export_objects", side_effect=supplement) as selective, \
                patch("infobase_sync.export", side_effect=AssertionError("unexpected full export")), \
                closing(update.before(self.folder, update.base, self.activity)) as review:
            selective.assert_called_once()
            self.assertEqual([(row["file"], row["origin"]) for row in review.rows], [(MODULE, "База")])

    def test_delta_fallback_does_not_ignore_access_errors(self):
        update = self.sync_fixture()
        args = self.folder, update.base, self.folder, 0, "", "Тест", self.index, self.activity
        with patch("infobase_sync.export_delta") as change, patch("infobase_sync.export") as full, \
                patch.object(VersionIndex, "read", return_value=self.index):
            change.side_effect = PlatformFailure("locked", "Ошибка исключительной блокировки")
            with self.assertRaises(PlatformFailure):
                update.read_delta(*args)
            full.assert_not_called()
            change.side_effect = PlatformFailure("restore", "Требуется экспортировать конфигурацию полностью.")
            self.assertIs(update.read_delta(*args), self.index)
            full.assert_called_once()

    def test_incoming_single_xml_requires_owner_and_file(self):
        self.sync_fixture()
        for kind, name, slot, directory in [
            ("Document", "Заказ", "AdditionalIndexes", "Documents"),
            ("Role", "Чтение", "Rights", "Roles"),
            ("Catalog", "Товары", "Predefined", "Catalogs"),
        ]:
            with self.subTest(slot=slot):
                owner = f"{kind}.{name}"
                path = f"{directory}/{name}/Ext/{slot}.xml"
                entry = (f'<Metadata name="{owner}" id="owner" configVersion="a"/>'
                         f'<Metadata name="{owner}.{slot}" id="resource" configVersion="b"/>')
                previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
                current = VersionIndex(previous.text.replace('configVersion="b"', 'configVersion="c"'))
                self.assertIncomplete(selected_files(self.root, previous, current))
                (self.root / path).parent.mkdir(parents=True)
                (self.root / path).write_bytes(b"<Resource/>")
                self.assertEqual(selected_files(self.root, previous, current), {path})
                self.assertIn(owner, selection(previous, current).objects)
                current.descriptors.clear()
                self.assertIsNone(selected_files(self.root, previous, current))

    def test_incoming_command_with_owner_uses_delta(self):
        module, record = self.with_command()
        self.put(module, "// code")
        update = self.sync_fixture()
        entry = f'<Metadata name="{record}" id="cmd" configVersion="old"/>'
        previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
        update.record("", previous)
        changed = previous.text.replace("v1", "v3").replace('"old"', '"new"')
        description = (self.root / DESCRIPTOR).read_bytes().replace(
            b"</Properties>", b"<Comment>Updated</Comment></Properties>", 1)

        def delta(folder, base, output, name, baseline, callback):
            (output / module).parent.mkdir(parents=True)
            (output / module).write_bytes(b"// code")
            (output / DESCRIPTOR).write_bytes(description)
            (output / "ConfigDumpInfo.xml").write_text(changed, "utf8")

        with patch("infobase_sync.generation_id", return_value="b" * 40) as generation, \
                patch("infobase_sync.export_delta", side_effect=delta), \
                patch("infobase_sync.export", side_effect=AssertionError("full export")):
            with closing(update.before(self.folder, update.base, self.activity)) as review:
                self.assertEqual([row["file"] for row in review.rows], [DESCRIPTOR])
                review.apply([review.rows[0]["id"]])
                update.accept_review(review, self.activity)
            self.assertEqual((self.root / DESCRIPTOR).read_bytes(), description)
            generation.reset_mock()
            self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder), [])
            generation.assert_called_once()
            self.assertEqual(update.saved("")["version"], VersionIndex(changed).version)

    def test_incoming_nested_files_require_owner_and_exported_file(self):
        config = ("Configuration.Демо", "cfg", 1)
        for owner, suffix, path in [
            ("DataProcessor.Тест", "Command.Печать.CommandModule", "DataProcessors/Тест/Commands/Печать/Ext/CommandModule.bsl"),
            ("Document.Тест", "Command.Печать.CommandModule", "Documents/Тест/Commands/Печать/Ext/CommandModule.bsl"),
            ("CalculationRegister.А", "Recalculation.Б", "CalculationRegisters/А/Recalculations/Б.xml"),
            ("CalculationRegister.А", "Recalculation.Б.RecordSetModule", "CalculationRegisters/А/Recalculations/Б/Ext/RecordSetModule.bsl"),
            ("Report.А", "Template.Б", "Reports/А/Templates/Б.xml"),
            ("Subsystem.А", "Subsystem.Б", "Subsystems/А/Subsystems/Б.xml"),
            ("Subsystem.А", "Subsystem.Б.CommandInterface", "Subsystems/А/Subsystems/Б/Ext/CommandInterface.xml"),
            ("XDTOPackage.А", "Package", "XDTOPackages/А/Ext/Package.bin"),
        ]:
            with self.subTest(path=path):
                rows = [config, (owner, "owner", 1)]
                if suffix.count(".") == 2 and not suffix.startswith("Command."):
                    rows.append((owner + "." + suffix.rsplit(".", 1)[0], "part", 1))
                previous = self.index_with(*rows)
                current = self.index_with(*rows, (owner + "." + suffix, "new", 2))
                self.assertIncomplete(selected_files(self.root, previous, current))
                self.put(path, "data")
                self.assertEqual(selected_files(self.root, previous, current), {path})
                current.descriptors.clear()
                self.assertIsNone(selection(previous, current))
        for slot in ("CommandInterface", "HomePageWorkArea", "MainSectionCommandInterface", "ClientApplicationInterface"):
            current = self.index_with(config, (config[0] + "." + slot, "resource", 2))
            previous = self.index_with(config)
            path = f"Ext/{slot}.xml"
            self.assertIncomplete(selected_files(self.root, previous, current))
            self.put(path, "<Interface/>")
            self.assertEqual(selected_files(self.root, previous, current), {path})

    def assertIncomplete(self, paths):
        """The answer lacks a promised file, so asking for the object by name may complete it."""
        self.assertIsInstance(paths, Incomplete)
        self.assertFalse(paths)

    @staticmethod
    def template_description(kind):
        return ('<MetaDataObject><Template uuid="print"><Properties><Name>Печать</Name>'
                f"<TemplateType>{kind}</TemplateType></Properties></Template></MetaDataObject>")

    def snapshot_of(self, *rels):
        """Hashes of the project files as they were at the last synchronization."""
        return {rel: sha256((self.root / rel).read_bytes()).hexdigest() for rel in rels}

    def template_delta(self, kind="SpreadsheetDocument", content="Template.xml", body="<document/>", folder="delta"):
        """A data processor with one template whose content version changed in the base."""
        owner, template = "DataProcessors/Обработка", "DataProcessors/Обработка/Templates/Печать"
        self.put(owner + ".xml", '<MetaDataObject><DataProcessor uuid="owner"><Properties><Name>Обработка</Name>'
                                 '</Properties><ChildObjects><Template>Печать</Template></ChildObjects>'
                                 '</DataProcessor></MetaDataObject>')
        self.put(template + ".xml", self.template_description(kind))
        # Корень содержимого Template.xml называет тип макета, поэтому в проекте лежит настоящий XML.
        root = "DataCompositionSchema" if kind == "DataCompositionSchema" else "document"
        self.put(template + "/Ext/" + content, f"<{root}/>" if content == "Template.xml" else "old")
        rows = [("Configuration.Демо", "cfg", 1), ("DataProcessor.Обработка", "owner", 1),
                ("DataProcessor.Обработка.Template.Печать", "print", 1)]
        previous = self.index_with(*rows, ("DataProcessor.Обработка.Template.Печать.Template", "content", 1))
        current = self.index_with(*rows, ("DataProcessor.Обработка.Template.Печать.Template", "content", 2))
        output = self.folder / folder
        (output / template / "Ext").mkdir(parents=True)
        if body is not None:
            (output / template / "Ext" / content).write_text(body, encoding="utf-8")
        return previous, current, output, template + ".xml", template + "/Ext/" + content

    def test_template_content_comes_from_the_delta(self):
        for kind, content in (("SpreadsheetDocument", "Template.xml"), ("TextDocument", "Template.txt")):
            with self.subTest(content=content):
                previous, current, output, descriptor, rel = self.template_delta(kind, content, folder=kind)
                self.assertEqual(selection(previous, current).contents,
                                 {"DataProcessors/Обработка/Templates/Печать"})
                self.assertEqual(selected_files(output, previous, current, project=self.root,
                                                baseline=self.snapshot_of(descriptor, rel)), {rel})
                # Без снимка нельзя доказать ни тип макета, ни прежний файл.
                self.assertIsNone(selected_files(output, previous, current, project=self.root))

    def test_stale_template_descriptor_needs_a_full_dump(self):
        previous, current, output, descriptor, rel = self.template_delta()
        saved = self.snapshot_of(descriptor, rel)
        # Описание правили в проекте: его тип больше не описывает базу, а имя файла у многих типов совпадает.
        self.put(descriptor, self.template_description("DataCompositionSchema"))
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Описание пришло в выгрузке: тип берётся из базы, и правка проекта не мешает.
        (output / descriptor).write_text(self.template_description("SpreadsheetDocument"), encoding="utf-8")
        self.assertEqual(selected_files(output, previous, current, project=self.root, baseline=saved), {rel})

    def test_template_companions_need_a_full_dump(self):
        previous, current, output, descriptor, rel = self.template_delta()
        (output / rel).parent.joinpath("Template").mkdir()
        (output / rel).parent.joinpath("Template/ru.html").write_text("page", encoding="utf-8")
        self.assertIsNone(selected_files(output, previous, current, project=self.root,
                                         baseline=self.snapshot_of(descriptor, rel)))
        # Тип, у которого спутники бывают, не доказывает их отсутствие даже единственным файлом.
        previous, current, output, descriptor, rel = self.template_delta("HTMLDocument", folder="html")
        self.assertIsNone(selected_files(output, previous, current, project=self.root,
                                         baseline=self.snapshot_of(descriptor, rel)))

    def test_template_type_changed_with_the_same_file_name(self):
        previous, current, output, descriptor, rel = self.template_delta("HTMLDocument", folder="pages")
        pages = "DataProcessors/Обработка/Templates/Печать/Ext/Template/ru.html"
        self.put(pages, "page")
        saved = self.snapshot_of(descriptor, rel, pages)
        self.assertEqual(template_files(saved)["DataProcessors/Обработка/Templates/Печать"], {rel, pages})
        # Тип сменился на табличный документ: имя файла то же, а страницы прежнего типа остались бы в проекте.
        (output / descriptor).write_text(self.template_description("SpreadsheetDocument"), encoding="utf-8")
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Спутников в снимке не было, но описание из выгрузки другое, а в сравнение оно не попало:
        # подмену типа доказать нечем, и имя файла у многих типов совпадает.
        self.assertIsNone(selected_files(output, previous, current, project=self.root,
                                         baseline=self.snapshot_of(descriptor, rel)))

    def test_changed_template_descriptor_goes_to_the_comparison(self):
        previous, current, output, descriptor, rel = self.template_delta("DataCompositionSchema", folder="compared")
        rows = [("Configuration.Демо", "cfg", 1), ("DataProcessor.Обработка", "owner", 1),
                ("DataProcessor.Обработка.Template.Печать", "print", 2)]
        current = self.index_with(*rows, ("DataProcessor.Обработка.Template.Печать.Template", "content", 2))
        self.assertEqual(len(previous.differences(current)), 2)
        # В базе сменился и тип макета, и содержимое: имя файла прежнее, описание придёт в сравнение.
        (output / descriptor).write_text(self.template_description("SpreadsheetDocument"), encoding="utf-8")
        saved = self.snapshot_of(descriptor, rel)
        self.assertEqual(selection(previous, current).files, {descriptor})
        self.assertEqual(selected_files(output, previous, current, project=self.root, baseline=saved),
                         {descriptor, rel})

    def test_template_type_changed_leaves_no_stale_file(self):
        previous, current, output, descriptor, rel = self.template_delta("TextDocument", "Template.txt", folder="type")
        saved = self.snapshot_of(descriptor, rel)
        # В базе тип сменился: содержимое теперь Template.xml, а в проекте и снимке - прежний Template.txt.
        (output / rel).unlink()
        (output / rel).with_name("Template.xml").write_text("<document/>", encoding="utf-8")
        (output / descriptor).write_text(self.template_description("SpreadsheetDocument"), encoding="utf-8")
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))

    def test_template_content_root_tells_the_changed_type(self):
        previous, current, output, descriptor, rel = self.template_delta(folder="root")
        saved = self.snapshot_of(descriptor, rel)
        # В базе тип сменился на другой с тем же именем файла, а описание в выгрузку не попало:
        # прежнее описание в проекте молчит, и чужой тип выдаёт только корень содержимого.
        (output / rel).write_text('<DataCompositionSchema xmlns="urn:schema"/>', encoding="utf-8")
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Пространство имён - часть корня: одинаковое короткое имя тип не доказывает.
        (output / rel).write_text('<document xmlns="urn:other"/>', encoding="utf-8")
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Тот же корень: содержимое и прежний тип сходятся, файл берётся из выгрузки.
        (output / rel).write_text("<document><rows/></document>", encoding="utf-8")
        self.assertEqual(selected_files(output, previous, current, project=self.root, baseline=saved), {rel})

    def test_broken_template_content_needs_a_full_dump(self):
        previous, current, output, descriptor, rel = self.template_delta(folder="broken")
        saved = self.snapshot_of(descriptor, rel)
        # Содержимое в выгрузке не разобралось: корня нет, и частичная выгрузка не доказана.
        for body in ("<document", '<?xml version="1.0" encoding="unknown-539"?><document/>'):
            with self.subTest(body=body):
                (output / rel).write_text(body, encoding="utf-8")
                self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # То же с файлом в проекте: сравнивать нечего.
        (output / rel).write_text("<document/>", encoding="utf-8")
        self.put(rel, "old")
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))

    def test_template_content_without_the_file_asks_for_the_object(self):
        previous, current, output, descriptor, rel = self.template_delta(body=None)
        saved = self.snapshot_of(descriptor, rel)
        # Ответ неполный: файла нет вовсе, и запрос объекта по имени может его дополнить.
        self.assertIncomplete(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Отказ выгрузки запрос не исправит: лишний файл рядом с содержимым.
        (output / rel).parent.joinpath("Template").mkdir()
        (output / rel).parent.joinpath("Template/ru.html").write_text("page", encoding="utf-8")
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Пустая выгрузка не отменяет отказа: в снимке у макета были спутники, и их удаление не доказано.
        previous, current, output, descriptor, rel = self.template_delta(body=None, folder="pages")
        page = rel[:-4] + "/ru.html"
        self.put(page, "page")
        self.assertIsNone(selected_files(output, previous, current, project=self.root,
                                         baseline=self.snapshot_of(descriptor, rel, page)))

    def test_incomplete_answer_of_one_template_is_not_a_refusal(self):
        previous, current, output, descriptor, rel = self.template_delta()
        second = "DataProcessors/Обработка/Templates/Таблица"
        second_rel = second + "/Ext/Template.xml"
        self.put(second + ".xml", self.template_description("SpreadsheetDocument"))
        self.put(second_rel, "<document/>")
        rows = [("Configuration.Демо", "cfg", 1), ("DataProcessor.Обработка", "owner", 1),
                ("DataProcessor.Обработка.Template.Печать", "print", 1),
                ("DataProcessor.Обработка.Template.Таблица", "table", 1)]
        previous = self.index_with(*rows, ("DataProcessor.Обработка.Template.Печать.Template", "content", 1),
                                   ("DataProcessor.Обработка.Template.Таблица.Template", "second", 1))
        current = self.index_with(*rows, ("DataProcessor.Обработка.Template.Печать.Template", "content", 2),
                                  ("DataProcessor.Обработка.Template.Таблица.Template", "second", 2))
        self.assertEqual(len(previous.differences(current)), 2)
        saved = self.snapshot_of(descriptor, rel, second + ".xml", second_rel)
        # Один макет пришёл целиком, второго в ответе нет: ответ неполный, и запрос объекта уместен.
        self.assertIncomplete(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Ответ на запрос объекта дополнил выгрузку: оба макета доказаны, полная выгрузка не нужна.
        (output / second_rel).parent.mkdir(parents=True)
        (output / second_rel).write_text("<document><rows/></document>", encoding="utf-8")
        self.assertEqual(selected_files(output, previous, current, project=self.root, baseline=saved),
                         {rel, second_rel})

    def test_designer_keeps_the_export_inventory_for_template_content(self):
        previous, current, output, descriptor, rel = self.template_delta("HTMLDocument", folder="designer")
        (output / rel).parent.joinpath("Template").mkdir()
        (output / rel).parent.joinpath("Template/ru.html").write_text("page", encoding="utf-8")
        saved = self.snapshot_of(descriptor, rel)
        # Правило содержимого отказывает: рядом с файлом спутники.
        self.assertIsNone(selected_files(output, previous, current, project=self.root, baseline=saved))
        # Конфигуратор и раньше отдавал все файлы ответа: для него ничего не меняется.
        self.assertEqual(selected_files(output, previous, current, designer=True, project=self.root, baseline=saved),
                         {rel, rel.replace("Template.xml", "Template/ru.html")})

    def template_sync(self, kind="SpreadsheetDocument"):
        """A data processor with one template whose content version changed in the base."""
        self.configure_source()
        owner, template = "DataProcessors/Обработка", "DataProcessors/Обработка/Templates/Печать"
        self.put(owner + ".xml", '<MetaDataObject><DataProcessor uuid="owner"><Properties><Name>Обработка</Name>'
                                 '</Properties><ChildObjects><Template>Печать</Template></ChildObjects>'
                                 '</DataProcessor></MetaDataObject>')
        self.put(template + ".xml", self.template_description(kind))
        self.put(template + "/Ext/Template.xml", "<document/>")
        entries = ('<Metadata name="DataProcessor.Обработка" id="owner" configVersion="old"/>'
                   '<Metadata name="DataProcessor.Обработка.Template.Печать" id="print" configVersion="old"/>'
                   '<Metadata name="DataProcessor.Обработка.Template.Печать.Template" id="content" configVersion="old"/>')
        previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entries + "</ConfigVersions>"))
        update = Update(self.workspace, self.app, self.projects, dict(command="update", engine="ibcmd"))
        update.generations[""] = "a" * 40
        update.record("", previous)
        current = (previous.text.replace('id="owner" configVersion="old"', 'id="owner" configVersion="new"')
                   .replace('id="content" configVersion="old"', 'id="content" configVersion="new"'))
        description = (self.root / (owner + ".xml")).read_text(encoding="utf-8").replace(
            "<Name>Обработка</Name>", "<Name>Обработка</Name><Comment>New</Comment>")
        return update, owner + ".xml", description, template + "/Ext/Template.xml", current

    def ibsrv_session(self, delta):
        """An ibsrv base: the versions come from the delta, the files from the export."""
        agent = SimpleNamespace(autonomous=True, label="ibsrv")
        for target, value in {"platform_execution.active_session": dict(return_value=agent),
                              "infobase_sync.generation_id": dict(return_value="b" * 40),
                              "infobase_sync.configuration_changes": dict(
                                  return_value="Modified: DataProcessor.Обработка"),
                              "infobase_sync.export_delta": dict(side_effect=delta)}.items():
            self.enterContext(patch(target, **value))

    def test_ibsrv_completes_the_template_content_by_a_request(self):
        update, owner, description, content, current = self.template_sync()
        changed = "<document><rows/></document>"

        def delta(folder, base, output, name, previous, callback):
            # Ответ без файла содержимого: описание объекта есть, содержимого макета нет.
            (output / owner).parent.mkdir(parents=True, exist_ok=True)
            (output / owner).write_text(description, encoding="utf-8")
            (output / "ConfigDumpInfo.xml").write_text(current, encoding="utf-8")

        def supplement(folder, base, output, name, objects, callback):
            self.assertIn("DataProcessor.Обработка", objects)
            (output / content).parent.mkdir(parents=True, exist_ok=True)
            (output / content).write_text(changed, encoding="utf-8")

        self.ibsrv_session(delta)
        with patch("infobase_sync.export_objects", side_effect=supplement) as selective, \
                patch("infobase_sync.export", side_effect=AssertionError("unexpected full export")), \
                closing(update.before(self.folder, update.base, self.activity)) as review:
            selective.assert_called_once()
            self.assertEqual({row["file"] for row in review.rows}, {owner, content})
            review.apply([row["id"] for row in review.rows])
            update.accept_review(review, self.activity)
        self.assertEqual((self.root / content).read_text(encoding="utf-8"), changed)
        self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder), [])
        self.assertEqual(update.saved("")["files"][content], sha256(changed.encode()).hexdigest())

    def test_ibsrv_refusal_of_the_template_content_needs_no_request(self):
        update, owner, description, content, current = self.template_sync("HTMLDocument")
        changed = "<document><rows/></document>"
        page = content[:-4] + "/ru.html"

        def delta(folder, base, output, name, previous, callback):
            (output / owner).parent.mkdir(parents=True, exist_ok=True)
            (output / owner).write_text(description, encoding="utf-8")
            # Рядом с содержимым пришла папка спутников: такой ответ запрос не дополнит.
            (output / content).parent.mkdir(parents=True, exist_ok=True)
            (output / content).write_text(changed, encoding="utf-8")
            (output / content[:-4]).mkdir()
            (output / page).write_text("page", encoding="utf-8")
            (output / "ConfigDumpInfo.xml").write_text(current, encoding="utf-8")

        def full(folder, base, output, **kwargs):
            copytree(self.root, output)
            (output / owner).write_text(description, encoding="utf-8")
            (output / content).write_text(changed, encoding="utf-8")
            # Страница из первого ответа есть и в полной выгрузке: её нельзя потерять.
            (output / content[:-4]).mkdir(parents=True, exist_ok=True)
            (output / page).write_text("page", encoding="utf-8")
            (output / "ConfigDumpInfo.xml").write_text(current, encoding="utf-8")

        self.ibsrv_session(delta)
        with patch("infobase_sync.export_objects", side_effect=AssertionError("extra export")) as selective, \
                patch("infobase_sync.export", side_effect=full) as export, \
                closing(update.before(self.folder, update.base, self.activity)) as review:
            selective.assert_not_called()
            export.assert_called_once()
            self.assertEqual({row["file"] for row in review.rows}, {owner, content, page})
            review.apply([row["id"] for row in review.rows])
            update.accept_review(review, self.activity)
        self.assertEqual((self.root / page).read_text(encoding="utf-8"), "page")
        self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder), [])
        self.assertEqual(update.saved("")["files"][content], sha256(changed.encode()).hexdigest())
        self.assertEqual(update.saved("")["files"][page], sha256(b"page").hexdigest())

    def test_extension_template_content_comes_from_the_delta(self):
        folder = self.folder / "Расширение"
        (folder / "Configuration.xml").parent.mkdir(parents=True)
        (folder / "Configuration.xml").write_text(
            '<MetaDataObject><Configuration uuid="ext"><Properties><Name>Расширение</Name>'
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose></Properties>"
            "</Configuration></MetaDataObject>", encoding="utf-8")
        owner, template = "DataProcessors/Обработка", "DataProcessors/Обработка/Templates/Печать"
        content = template + "/Ext/Template.xml"
        for rel, data in {owner + ".xml": '<MetaDataObject><DataProcessor uuid="owner"><Properties>'
                                          '<Name>Обработка</Name></Properties><ChildObjects>'
                                          "<Template>Печать</Template></ChildObjects></DataProcessor></MetaDataObject>",
                          template + ".xml": self.template_description("SpreadsheetDocument"),
                          content: "<document/>"}.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text(data, encoding="utf-8")
        entries = ('<Metadata name="Configuration.Расширение" id="ext" configVersion="1"/>'
                   '<Metadata name="DataProcessor.Обработка" id="owner" configVersion="1"/>'
                   '<Metadata name="DataProcessor.Обработка.Template.Печать" id="print" configVersion="1"/>'
                   '<Metadata name="DataProcessor.Обработка.Template.Печать.Template" id="content" configVersion="1"/>')
        previous = VersionIndex("<ConfigDumpInfo><ConfigVersions>" + entries + "</ConfigVersions></ConfigDumpInfo>")
        current = VersionIndex(previous.text.replace('id="content" configVersion="1"', 'id="content" configVersion="2"'))
        project = dict(id="Расширение", owner="main", label="Расширение", kind="extension", path=str(folder))
        update = Update(self.workspace, dict(self.app, updates=["Расширение"]), [project],
                        dict(command="update", engine="ibcmd"))
        update.generations["Расширение"] = "a" * 40
        update.record("Расширение", previous)
        changed = "<document><rows/></document>"

        def delta(folder, base, output, name, previous, callback):
            (output / content).parent.mkdir(parents=True)
            (output / content).write_text(changed, encoding="utf-8")
            (output / "ConfigDumpInfo.xml").write_text(current.text, encoding="utf-8")

        for target, value in {"infobase_sync.generation_id": dict(return_value="b" * 40),
                              "infobase_sync.export_delta": dict(side_effect=delta),
                              "infobase_sync.export": dict(side_effect=AssertionError("full export"))}.items():
            self.enterContext(patch(target, **value))
        with closing(update.before(self.folder, update.base, self.activity)) as review:
            self.assertEqual({row["file"] for row in review.rows}, {content})
            review.apply([row["id"] for row in review.rows])
            update.accept_review(review, self.activity)
        self.assertEqual((folder / content).read_text(encoding="utf-8"), changed)
        self.assertEqual(update.prepare([("Расширение", folder)], self.folder, self.activity, folder=self.folder), [])
        self.assertEqual(update.saved("Расширение")["files"][content], sha256(changed.encode()).hexdigest())

    def full_dump_review(self, supplier=None, *, error_output="Full export is required"):
        update = self.sync_fixture()
        saved = update.state_file("").read_bytes()
        current = self.index.text.replace("v2", "v3")

        def full(folder, base, output, **kwargs):
            copytree(self.root, output)
            if supplier:
                (output / supplier).parent.mkdir(parents=True)
                (output / supplier).write_bytes(b"delivery")
            (output / MODULE).write_bytes(b"// incoming")
            (output / "ConfigDumpInfo.xml").write_text(current, "utf8")

        generation = self.enterContext(patch("infobase_sync.generation_id", return_value="b" * 40))
        self.enterContext(patch("infobase_sync.export_delta", side_effect=PlatformFailure("restore", error_output)))
        export = self.enterContext(patch("infobase_sync.export", side_effect=full))
        review = self.enterContext(closing(update.before(self.folder, update.base, self.activity)))
        export.assert_called_once()
        self.assertEqual([row["file"] for row in review.rows], [MODULE])
        return update, review, generation, saved

    def test_english_ibcmd_delta_error_opens_full_dump_comparison(self):
        error = ("Cannot perform the operation: errors occurred while exporting the configuration changes "
                 "to XML files. Export a full configuration.")
        update, _, _, saved = self.full_dump_review(error_output=error)
        self.assertEqual((self.root / MODULE).read_bytes(), b"// first")
        self.assertEqual(update.state_file("").read_bytes(), saved)

    def test_ibcmd_permission_error_does_not_trigger_full_dump(self):
        update = self.sync_fixture()
        error = PlatformFailure("denied", "Access denied: cannot export a full configuration.")
        with patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=error), patch("infobase_sync.export") as full:
            with self.assertRaises(PlatformFailure) as failure:
                update.before(self.folder, update.base, self.activity)
        self.assertIs(failure.exception, error)
        full.assert_not_called()

    def test_accept_full_dump_records_matching_files_without_upload(self):
        self.workspace.hash_threads = 2
        update, review, _, saved = self.full_dump_review()
        review.apply([review.rows[0]["id"]])
        update.accept_review(review, self.activity)
        step = self.activity.current
        self.assertEqual(step["title"], "Контрольные суммы выгрузки · Проект · SHA-256 · Потоков: 2")
        self.assertEqual((step["files"], step["fileCount"]), (3, 3))
        self.assertEqual(update.state_file("").read_bytes(), saved)
        with patch.object(update, "file_hashes", wraps=update.file_hashes) as hashes:
            self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder), [])
            hashes.assert_called_once_with("", self.activity)
        snapshot = update.saved("")
        self.assertEqual(snapshot["generationId"], "b" * 40)
        self.assertEqual(snapshot["files"][MODULE], sha256(b"// incoming").hexdigest())
        self.assertEqual(snapshot["index"].rows["different-id"][1], "v3")
        repeat = Update(self.workspace, self.app, self.projects, update.body)
        with patch("infobase_sync.export", side_effect=AssertionError("repeat export")):
            self.assertIsNone(repeat.before(self.folder, repeat.base, self.activity))
            self.assertEqual(repeat.prepare([("", self.root)], self.folder, self.activity), [])

    def test_full_dump_keeps_upload_for_unreviewed_supplier_file(self):
        supplier = "Ext/ParentConfigurations/Пример.cf"
        digest = self.enterContext(patch("infobase_sync.file_digest"))
        update, review, generation, saved = self.full_dump_review(supplier)
        review.apply([review.rows[0]["id"]])
        update.accept_review(review, self.activity)
        digest.assert_not_called()
        generation.reset_mock()
        steps = update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder)
        generation.assert_called_once()
        self.assertNotIn("--partial", steps[0][1])
        with ZipFile(self.folder / "project-0.zip") as archive:
            self.assertNotIn(supplier, archive.namelist())
            self.assertEqual(archive.read(MODULE), b"// incoming")
        self.assertEqual(update.state_file("").read_bytes(), saved)

    def test_full_dump_skips_hashes_when_file_sizes_differ(self):
        with patch("infobase_sync.file_digest") as digest:
            update, review, _, saved = self.full_dump_review()
            review.apply([])
            update.accept_review(review, self.activity)
            digest.assert_not_called()
        steps = update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder)
        self.assertNotIn("--partial", steps[0][1])
        with ZipFile(self.folder / "project-0.zip") as archive:
            self.assertEqual(archive.read(MODULE), b"// first")
        self.assertEqual(update.state_file("").read_bytes(), saved)

    def test_cancel_full_dump_review_skips_hashes(self):
        with patch("infobase_sync.file_digest") as digest:
            update, review, _, saved = self.full_dump_review()
            platform = Platform(versions=[])
            platform.review = review
            platform.discard_review()
            digest.assert_not_called()
        self.assertFalse(review.folder.exists())
        self.assertEqual(update.state_file("").read_bytes(), saved)

    def test_stop_full_dump_hashing_preserves_snapshot(self):
        self.workspace.hash_threads = 1
        update, review, _, saved = self.full_dump_review()
        review.apply([review.rows[0]["id"]])

        def stop_hashing(path, stop):
            self.assertIs(stop, self.activity.control.stopped)
            self.activity.control.stop()
            return sha256(path.read_bytes()).hexdigest()

        with patch("infobase_sync.file_digest", side_effect=stop_hashing) as digest, self.assertRaises(OperationStopped):
            update.accept_review(review, self.activity)
        digest.assert_called_once()
        self.assertEqual(update.state_file("").read_bytes(), saved)
        self.assertFalse(update.full_review_files)

    def test_full_dump_without_live_generation_still_loads(self):
        update, review, generation, saved = self.full_dump_review()
        review.apply([review.rows[0]["id"]])
        update.accept_review(review, self.activity)
        generation.return_value = None
        steps = update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder)
        self.assertNotIn("--partial", steps[0][1])
        self.assertEqual(update.state_file("").read_bytes(), saved)

    def test_accept_full_dump_detects_new_generation(self):
        update, review, generation, saved = self.full_dump_review()
        generation.return_value = "c" * 40
        review.apply([review.rows[0]["id"]])
        update.accept_review(review, self.activity)
        with self.assertRaisesRegex(ValueError, "база изменилась"):
            update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder)
        self.assertEqual(update.state_file("").read_bytes(), saved)
        self.assertFalse(update.inputs)

    def test_incoming_compound_resource_cannot_use_xml_alone(self):
        self.sync_fixture()
        entry = '<Metadata name="Catalog.Тест.Help" id="help" configVersion="a"/>'
        current = VersionIndex(self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
        (self.root / "Catalogs/Тест/Ext/Help.xml").write_bytes(b"<Help/>")
        self.assertIsNone(selected_files(self.root, self.index, current))

    def test_designer_delta_keeps_structural_checks(self):
        self.sync_fixture()
        entry = '<Metadata name="Catalog.Тест.Help" id="help" configVersion="a"/>'
        current = self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>")
        for invalid in (current.replace('"cfg"', '"other"'), current.replace("Тест", "Другой"),
                        current.replace('id="different-id"', 'id="new-id"')):
            self.assertIsNone(selected_files(self.root, self.index, VersionIndex(invalid), designer=True))

    def test_common_form_module_without_layout(self):
        self.sync_fixture()
        entry = '<Metadata name="CommonForm.Выбор.Form" id="common.0" configVersion="a"/>'
        current = VersionIndex(self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
        module = "CommonForms/Выбор/Ext/Form/Module.bsl"
        (self.root / module).parent.mkdir(parents=True)
        (self.root / module).write_bytes(b"// incoming")
        self.assertEqual(selected_files(self.root, self.index, current), {module})

    def test_file_manager_caches_do_not_trigger_a_load(self):
        update = self.sync_fixture()
        folder = (self.root / MODULE).parent
        for filename in ("THUMBS.DB", "Desktop.ini", ".DS_Store"):
            (folder / filename).write_bytes(b"ignore")
        before = update.saved("")["files"]
        after = update.file_hashes("", self.activity)
        edited = after | dict.fromkeys(after.keys() - before.keys(), "edited")
        for old, new in ((before, after), (after, before), (after, edited)):
            self.assertEqual(changed_objects(old, new), {})
            self.assertEqual(self.index.plan(self.root, old, new).files, [])
            self.assertEqual(module_plan(old, new).files, [])
        self.assertEqual(self.prepare("auto", "ibcmd")[1], [])
        with patch.object(update, "inspect", return_value={"": self.index.version}):
            self.assertEqual(update.debug_status(self.folder, update.base, self.activity), "")

    def test_designer_uses_returned_resource_without_another_export(self):
        update = self.sync_fixture()
        entry = '<Metadata name="Catalog.Тест.Help" id="help" configVersion="a"/>'
        current = self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>")
        rel = "Catalogs/Тест/Ext/Help.xml"

        def delta(folder, base, output, name, previous, callback):
            (output / rel).parent.mkdir(parents=True)
            (output / rel).write_bytes(b"<Help/>")
            (output / "ConfigDumpInfo.xml").write_text(current, "utf8")
            (output / "designer.log").write_bytes(b"ignored")

        with patch("platform_execution.active_session", return_value=SimpleNamespace(autonomous=False, label="Designer")), \
                patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=delta), \
                patch("infobase_sync.export", side_effect=AssertionError("unexpected full export")), \
                closing(update.before(self.folder, update.base, self.activity)) as review:
            self.assertEqual([r["file"] for r in review.rows], [rel])

    def test_designer_extension_compares_only_returned_form_files(self):
        self.configure_source()
        self.workspace.state["projects"] = self.projects
        self.projects[0]["kind"] = "extension"
        config = self.root / "Configuration.xml"
        config.write_text(config.read_text("utf8").replace(
            "</Properties>", "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose></Properties>"),
            encoding="utf8")
        entry = '<Metadata name="Catalog.Тест.Form.Выбор.Form" id="form.0" configVersion="old"/>'
        previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
        current = previous.text.replace('configVersion="old"', 'configVersion="new"')
        xml = "Catalogs/Тест/Forms/Выбор/Ext/Form.xml"
        module = xml[:-4] + "/Module.bsl"
        descriptor = self.root / "Catalogs/Тест/Forms/Выбор.xml"
        descriptor.parent.mkdir(parents=True)
        descriptor.write_bytes(b"<MetaDataObject><Form/></MetaDataObject>")
        original = {xml: b"<Form/>", module: b"\xef\xbb\xbf", FORM_PICTURE: b"before"}
        changed = {xml: b'<Form id="2"/>', module: b"// incoming", FORM_PICTURE: b"after"}
        agent = SimpleNamespace(autonomous=False, label="Designer")

        def delta(folder, base, output, name, baseline, callback):
            self.assertEqual(name, "Демо")
            for rel in returned:
                (output / rel).parent.mkdir(parents=True, exist_ok=True)
                (output / rel).write_bytes(changed[rel])
            (output / "ConfigDumpInfo.xml").write_text(current, "utf8")

        for direct in (True, False):
            workspace = self.root if direct else self.folder / "workspace"
            self.workspace.runtime = runtime(workspace)
            for returned in ({xml}, {module}, {xml, module}, {xml, FORM_PICTURE}):
                with self.subTest(direct=direct, returned=returned), workspace_scope(self.workspace):
                    for rel, data in original.items():
                        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
                        (self.root / rel).write_bytes(data)
                    update = Update(self.workspace, self.app, self.projects, dict(command="extension", extension="main"))
                    update.generations["Демо"] = "a" * 40
                    update.record("Демо", previous)
                    with patch("platform_execution.active_session", return_value=agent), \
                            patch("infobase_sync.generation_id", return_value="b" * 40), \
                            patch("infobase_sync.export_delta", side_effect=delta) as request, \
                            patch("infobase_sync.export_objects", side_effect=AssertionError("extra export")), \
                            patch("infobase_sync.export", side_effect=AssertionError("full export")), \
                            closing(update.before(self.folder, update.base, self.activity)) as review:
                        request.assert_called_once()
                        self.assertTrue(review.folder.is_relative_to(self.workspace.runtime))
                        gone = {FORM_PICTURE} - returned if xml in returned else set()
                        self.assertEqual({r["file"] for r in review.rows}, returned | gone)
                        self.assertEqual(review.apply([r["id"] for r in review.rows]), len(returned | gone))
                        for rel in gone:
                            self.assertFalse((self.root / rel).exists())
                            self.assertNotIn(rel, update.review_files["Демо"])
                        for rel in original.keys() - gone:
                            expected = changed[rel] if rel in returned else original[rel]
                            self.assertEqual((self.root / rel).read_bytes(), expected)
                            self.assertEqual(update.review_files["Демо"][rel], sha256(expected).hexdigest())

    def emptied_module_review(self, engine, agent, returned, module_text=b"// code", edit=None):
        """The base has the same form with an empty module, so the platform exports only the returned files."""
        return self.partial_review(engine, agent, {"Catalog.Тест.Form.Выбор": "form", "Catalog.Тест.Form.Выбор.Form": "form.0"},
                                   {**FORM_FILES, FORM_MODULE: module_text}, returned, edit)

    def partial_review(self, engine, agent, records, project, returned, edit=None):
        """These {name: id} changed in the base, and the platform exports only the returned files."""
        self.configure_source()
        entries = "".join(f'<Metadata name="{name}" id="{uid}" configVersion="old"/>' for name, uid in records.items())
        previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entries + "</ConfigVersions>"))
        for rel, data in project.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_bytes(data)
        update = Update(self.workspace, self.app, self.projects, dict(command="update", engine=engine))
        update.generations[""] = "a" * 40
        update.record("", previous)
        if edit:
            edit()

        def delta(folder, base, output, name, baseline, callback):
            for rel, data in returned.items():
                (output / rel).parent.mkdir(parents=True, exist_ok=True)
                (output / rel).write_bytes(data)
            (output / "ConfigDumpInfo.xml").write_text(previous.text.replace('"old"', '"new"'), "utf8")

        for target, value in {"platform_execution.active_session": dict(return_value=agent),
                              "infobase_sync.generation_id": dict(return_value="b" * 40),
                              "infobase_sync.configuration_changes": dict(return_value="Modified: " + next(iter(records))),
                              "infobase_sync.export_delta": dict(side_effect=delta),
                              "infobase_sync.export_objects": dict(side_effect=AssertionError("extra export")),
                              "infobase_sync.export": dict(side_effect=AssertionError("full export"))}.items():
            self.enterContext(patch(target, **value))
        return update, update.before(self.folder, update.base, self.activity)

    def test_only_layout_changed_and_export_proves_module_removal(self):
        records = {"Catalog.Тест.Form.Выбор.Form": "form.0"}
        for descriptor in (FORM_FILES[FORM_DESCRIPTOR], FORM_FILES[FORM_DESCRIPTOR] + b" "):
            returned = {FORM_DESCRIPTOR: descriptor, FORM_LAYOUT: b'<Form id="2"/>'}
            update, review = self.partial_review("ibcmd", None, records, FORM_FILES | {FORM_MODULE: b"// code"}, returned)
            with closing(review):
                proven = descriptor == FORM_FILES[FORM_DESCRIPTOR]
                self.assertEqual({r["file"] for r in review.rows}, {FORM_LAYOUT, FORM_MODULE} if proven else {FORM_LAYOUT})
                self.assertFalse(any(r["locked"] for r in review.rows))
                review.apply([r["id"] for r in review.rows])
                self.assertEqual((self.root / FORM_MODULE).exists(), not proven)
                self.assertEqual(FORM_MODULE in update.review_files[""], not proven)

    def test_emptied_form_module_is_removed_by_a_whole_form(self):
        layout = {**FORM_FILES, FORM_LAYOUT: b'<Form id="2"/>'}
        engines = [("ibcmd", None), ("designer", None), ("designer", SimpleNamespace(autonomous=False, label="Designer")),
                   ("ibcmd", SimpleNamespace(autonomous=True, label="ibsrv"))]
        for engine, agent in engines:
            for returned, files in ((FORM_FILES, {FORM_MODULE}), (layout, {FORM_MODULE, FORM_LAYOUT})):
                with self.subTest(engine=engine, agent=agent, files=files):
                    update, review = self.emptied_module_review(engine, agent, returned)
                    with closing(review):
                        self.assertEqual({row["file"] for row in review.rows}, files)
                        row, = (row for row in review.rows if row["file"] == FORM_MODULE)
                        self.assertEqual((row["kind"], row["origin"], row["locked"]), ("remove", "База", False))
                        # Без переноса код проекта считается правкой и вернётся в базу, как и предупреждает окно сравнения.
                        update.accept_review(review, self.activity)
                        update.prepare([("", self.root)], Path(self.enterContext(TemporaryDirectory())).resolve(), self.activity)
                        self.assertIn(FORM_MODULE, update.partial[""].files)
                        review.apply([row["id"] for row in review.rows])
                    self.assertFalse((self.root / FORM_MODULE).exists())
                    self.assertEqual((self.root / FORM_LAYOUT).read_bytes(), returned[FORM_LAYOUT])
                    self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity), [])

    def test_form_picture_conflict_uses_the_chosen_bytes(self):
        for take in (False, True):
            with self.subTest(take=take):
                update, review = self.partial_review(
                    "ibcmd", None, {"Catalog.Тест.Form.Выбор": "form", "Catalog.Тест.Form.Выбор.Form": "form.0"},
                    {**FORM_FILES, FORM_PICTURE: b"old"}, {**FORM_FILES, FORM_PICTURE: b"base"},
                    lambda: (self.root / FORM_PICTURE).write_bytes(b"local"))
                self.assertIsNotNone(review)
                with closing(review):
                    row, = review.rows
                    self.assertEqual((row["file"], row["kind"], row["origin"]), (FORM_PICTURE, "edit", "Обе стороны"))
                    self.assertEqual((self.root / FORM_PICTURE).read_bytes(), b"local")
                    review.apply([row["id"]] if take else [])
                    update.accept_review(review, self.activity)
                steps = update.prepare([("", self.root)], self.folder, self.activity)
                self.assertEqual(bool(steps), not take)
                self.assertEqual((self.root / FORM_PICTURE).read_bytes(), b"base" if take else b"local")
                if not take:
                    plan = update.partial[""]
                    self.assertEqual(set(plan.files), FORM_FILES.keys())
                    self.assertEqual(plan.dependencies, {FORM_PICTURE})
                    with ZipFile(self.folder / "project-0.zip") as archive:
                        self.assertEqual(archive.read(FORM_PICTURE), b"local")

    def test_form_pictures_follow_the_layout_without_a_descriptor(self):
        layout = b'<Form><InputField name="Field"><HeaderPicture><Abs>HeaderPicture.png</Abs></HeaderPicture></InputField></Form>'
        header = FORM_HEADER.replace("Поле", "Field")
        returned = {FORM_LAYOUT: layout, header: b"header", FORM_LAYOUT[:-4] + "/Items/Picture.png": b"command"}
        other = "CommonForms/Other/Ext/Form/Items/Picture.png"
        update, review = self.partial_review(
            "designer", None, {"Catalog.Тест.Form.Выбор.Form": "form.0"},
            {**FORM_FILES, FORM_PICTURE: b"gone", other: b"local"}, {**returned, other: b"outside"})
        with closing(review):
            rows = {row["file"]: row for row in review.rows}
            self.assertEqual(rows.keys(), returned.keys() | {FORM_PICTURE})
            self.assertEqual(rows[FORM_PICTURE]["kind"], "remove")
            self.assertEqual(rows[header]["kind"], "add")
            with self.assertRaises(ValueError):
                review.apply([rows[FORM_LAYOUT]["id"]])
            review.apply([row["id"] for row in review.rows])
            update.accept_review(review, self.activity)
        self.assertFalse((self.root / FORM_PICTURE).exists())
        self.assertEqual((self.root / other).read_bytes(), b"local")
        self.assertEqual({rel: (self.root / rel).read_bytes() for rel in returned}, returned)
        self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity), [])

    def test_missing_picture_still_named_by_the_form_is_kept(self):
        layout = b'<Form><Command><Picture><Abs>Picture.png</Abs></Picture></Command></Form>'
        command = FORM_LAYOUT[:-4] + "/Items/Picture.png"
        update, review = self.partial_review(
            "ibcmd", None, {"Catalog.Тест.Form.Выбор.Form": "form.0"},
            {**FORM_FILES, FORM_PICTURE: b"gone", command: b"keep", command + ".bak": b"backup"}, {FORM_LAYOUT: layout})
        with closing(review):
            self.assertEqual({row["file"] for row in review.rows}, {FORM_LAYOUT, FORM_PICTURE})
            self.assertIn(command, update.review_files[""])
            self.assertIn(command + ".bak", update.review_files[""])

    def test_unfamiliar_picture_link_does_not_stop_the_comparison(self):
        layout = b'<Form><Command><Picture><Abs>Picture.future</Abs></Picture></Command></Form>'
        _, review = self.partial_review(
            "ibcmd", None, {"Catalog.Тест.Form.Выбор.Form": "form.0"},
            {**FORM_FILES, FORM_PICTURE: b"kept"}, {FORM_LAYOUT: layout})
        with closing(review):
            self.assertEqual({row["file"] for row in review.rows}, {FORM_LAYOUT})

    def test_interrupted_picture_transfer_is_recoverable(self):
        self.configure_source()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        workspace = Workspace(Dump(self.root))
        self.addCleanup(workspace.close)
        with workspace_scope(workspace):
            old = {FORM_PICTURE: b"first", FORM_HEADER: b"second"}
            _, review = self.partial_review(
                "ibcmd", None, {"Catalog.Тест.Form.Выбор.Form": "form.0"},
                {**FORM_FILES, **old}, {FORM_LAYOUT: b"<Form/>", FORM_PICTURE: b"updated"})
            self.assertIsNotNone(review)
            put = project_writes.put
            written = []

            def interrupt(path, *args, **options):
                if written:
                    raise KeyboardInterrupt
                put(path, *args, **options)
                written.append(path)

            with closing(review), patch.object(project_writes, "put", interrupt), self.assertRaises(KeyboardInterrupt):
                review.apply([row["id"] for row in review.rows])
            entry, = project_writes.unfinished(workspace)
            self.assertEqual((entry["done"], entry["total"]), (1, 2))
            project_writes.finish(workspace, entry)
            self.assertEqual({rel: (self.root / rel).read_bytes() for rel in old}, old)
            self.assertFalse(project_writes.unfinished(workspace))

    def test_missing_form_module_without_proof_is_kept(self):
        changed = {FORM_LAYOUT: b'<Form id="2"/>'}
        # В ответе только изменённые файлы: он может быть неполным, и о модуле ничего не известно.
        for returned in (changed, {**changed, FORM_DESCRIPTOR: FORM_FILES[FORM_DESCRIPTOR] + b"\n"}):
            with self.subTest(returned=returned):
                update, review = self.emptied_module_review("designer", None, returned)
                with closing(review):
                    self.assertEqual({row["file"] for row in review.rows}, {FORM_LAYOUT})
                    review.apply([row["id"] for row in review.rows])
                self.assertEqual((self.root / FORM_MODULE).read_bytes(), b"// code")
                self.assertIn(FORM_MODULE, update.review_files[""])
        # Разметку изменили, сохранили, вернули и снова сохранили: она равна снимку, но модуль не очищен.
        same = {FORM_LAYOUT: FORM_FILES[FORM_LAYOUT]}
        for returned in (same, {**same, FORM_DESCRIPTOR: FORM_FILES[FORM_DESCRIPTOR] + b" "}):
            with self.subTest(returned=returned):
                update, review = self.emptied_module_review("designer", None, returned)
                if review:
                    with closing(review):
                        self.assertNotIn(FORM_MODULE, {row["file"] for row in review.rows})
                self.assertEqual(update.review_files[""][FORM_MODULE], sha256(b"// code").hexdigest())

    def test_module_removed_on_both_sides_beside_a_local_edit(self):
        def edit():
            (self.root / FORM_MODULE).unlink()
            (self.root / MODULE).write_bytes(b"// local edit")

        update, review = self.emptied_module_review("designer", None, FORM_FILES, edit=edit)
        self.assertIsNone(review)
        update.prepare([("", self.root)], self.folder, self.activity)
        self.assertEqual(update.partial[""].files, [MODULE])

    def test_missing_picture_is_removed_by_a_whole_object(self):
        def descriptor(kind, name):
            return f'<MetaDataObject><{kind} uuid="p"><Properties><Name>{name}</Name></Properties></{kind}></MetaDataObject>'.encode()

        picture, page = "CommonPictures/Logo", "CommonTemplates/Page"
        cases = [
            ({"CommonPicture.Logo": "p", "CommonPicture.Logo.Picture": "p.0"}, picture + ".xml", picture + "/Ext/Picture/Thumbs.db",
             {picture + ".xml": descriptor("CommonPicture", "Logo"), picture + "/Ext/Picture.xml": b"<P>png</P>"},
             {picture + "/Ext/Picture/Picture.png": b"png"},
             {picture + "/Ext/Picture.xml": b"<P>svg</P>", picture + "/Ext/Picture/Picture.svg": b"svg"}),
            ({"CommonTemplate.Page": "p", "CommonTemplate.Page.Template": "p.0"}, page + ".xml", page + "/Ext/Template/Thumbs.db",
             {page + ".xml": descriptor("CommonTemplate", "Page"), page + "/Ext/Template.xml": b"<P/>",
              page + "/Ext/Template/ru.html": b"1", page + "/Ext/Template/_files/b.png": b"b"},
             {page + "/Ext/Template/_files/a.png": b"a"}, {page + "/Ext/Template/ru.html": b"2"}),
        ]
        agent = SimpleNamespace(autonomous=False, label="Designer")
        for records, owner, foreign, kept, gone, changed in cases:
            for engine in (None, agent):
                for proof in (kept[owner], kept[owner] + b" "):
                    with self.subTest(owner=owner, engine=engine, proof=proof):
                        for rel in changed:
                            (self.root / rel).unlink(missing_ok=True)
                        returned = kept | changed | {owner: proof}
                        update, review = self.partial_review(
                            "designer", engine, records, kept | gone | {foreign: b"windows"}, returned)
                        whole = proof == kept[owner]
                        with closing(review):
                            rows = {row["file"]: row for row in review.rows}
                            self.assertEqual(rows.keys(), changed.keys() | (gone.keys() if whole else set()))
                            for rel in gone if whole else ():
                                self.assertEqual((rows[rel]["kind"], rows[rel]["locked"]), ("remove", False))
                            update.accept_review(review, self.activity)
                            review.apply([row["id"] for row in review.rows])
                        for rel in gone:
                            self.assertEqual((self.root / rel).exists(), not whole)
                        if whole:
                            self.assertEqual(update.prepare([("", self.root)], self.folder, self.activity), [])

    def test_module_empty_on_both_sides_is_not_a_change(self):
        for empty in (b"", b"\xef\xbb\xbf"):
            self.assertIsNone(self.emptied_module_review("designer", None, FORM_FILES, empty)[1])

    def test_incoming_indexes_and_form_use_existing_delta(self):
        update = self.sync_fixture()
        form = "Catalogs/Тест/Forms/Элемент"
        module = form + "/Ext/Form/Module.bsl"
        indexes = "Catalogs/Тест/Ext/AdditionalIndexes.xml"
        files = {DESCRIPTOR: XML, form + ".xml": "<Form/>", form + "/Ext/Form.xml": "<Form/>", module: "// old"}
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf8")
        entries = ('<Metadata name="Catalog.Тест.Form.Элемент" id="form" configVersion="v1"/>'
                   '<Metadata name="Catalog.Тест.Form.Элемент.Form" id="form.0" configVersion="v1"/>')
        previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entries + "</ConfigVersions>"))
        update.record("", previous)
        entry = '<Metadata name="Catalog.Тест.AdditionalIndexes" id="object.1d" configVersion="v3"/>'
        changed = previous.text.replace("v1", "v3")
        current = VersionIndex(changed.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
        self.assertEqual(len(previous.differences(current)), 4)

        def export_delta(folder, base, output, name, baseline, callback):
            for rel, text in files.items():
                (output / rel).parent.mkdir(parents=True, exist_ok=True)
                (output / rel).write_text("// new" if rel == module else text, encoding="utf8")
            self.assertIncomplete(selected_files(output, previous, current))
            (output / indexes).parent.mkdir(parents=True)
            (output / indexes).write_bytes(b"<AdditionalIndexes/>")
            (output / "ConfigDumpInfo.xml").write_text(current.text, encoding="utf8")

        with patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=export_delta), \
                patch("infobase_sync.export", side_effect=AssertionError("unexpected full export")), \
                closing(update.before(self.folder, update.base, self.activity)) as review:
            self.assertEqual({(row["file"], row["origin"]) for row in review.rows},
                             {(indexes, "База"), (module, "База")})
            self.assertFalse((self.root / indexes).exists())

    def test_selective_receive_and_conflict(self):
        update = self.sync_fixture()
        new = VersionIndex(self.index.text.replace("v2", "v3"))
        scope = selection(self.index, new)
        self.assertEqual(scope.files, {MODULE})
        self.assertIn("Catalog.Тест", scope.objects)
        self.assertIsNone(selection(self.index, VersionIndex(new.text.replace("different-id", "replacement"))))

        def export_delta(folder, base, output, name, previous, callback):
            (output / MODULE).parent.mkdir(parents=True)
            (output / MODULE).write_bytes(b"// remote")
            (output / DESCRIPTOR).write_bytes(b"unchanged dependency")
            (output / "ConfigDumpInfo.xml").write_text(new.text, encoding="utf8")
            callback(0)

        with patch("infobase_sync.generation_id", return_value="b" * 40), patch("infobase_sync.export"), \
                patch.object(VersionIndex, "read", return_value=new), \
                patch("infobase_sync.export_delta", side_effect=export_delta):
            (self.root / MODULE).write_bytes(b"// local")
            view = update.before(self.folder, update.base, self.activity)
            self.assertEqual([row["file"] for row in view.rows], [MODULE])
            self.assertEqual(view.rows[0]["origin"], "Обе стороны")
            resume = update
            resume.accept_review(view, self.activity)
            plan = resume.prepare([("", self.root)], self.folder, self.activity)
            self.assertIn("--partial", plan[0][1])
            self.assertEqual(resume.partial[""].files, [MODULE])
            view.close()
            (self.root / MODULE).write_bytes(b"// first")
            saved = update.state_file("").read_bytes()

            def review_incoming():
                incoming = Update(self.workspace, self.app, self.projects, update.body)
                view = incoming.before(self.folder, incoming.base, self.activity)
                self.assertIsNotNone(view, "A clean project still requires review")
                return view

            with closing(review_incoming()) as view:
                self.assertEqual([(r["file"], r["origin"]) for r in view.rows], [(MODULE, "База")])
            with closing(review_incoming()) as view:
                self.assertEqual((self.root / MODULE).read_bytes(), b"// first")
                self.assertEqual(update.state_file("").read_bytes(), saved)
                backup = project_data(self.root) / "merge" / view.token / "0.copy"
                self.assertFalse(backup.exists())
                view.apply([view.rows[0]["id"]])
                resume = view.update
            # Applying only to the project leaves the snapshot untouched until the next check.
            self.assertEqual(update.state_file("").read_bytes(), saved)
            repeat = Update(self.workspace, self.app, self.projects, update.body)
            self.assertIsNone(repeat.before(self.folder, repeat.base, self.activity))
            self.assertEqual(repeat.prepare([("", self.root)], self.folder, self.activity), [])
            update.state_file("").write_bytes(saved)
            resume.accept_review(view, self.activity)
            self.assertEqual(resume.prepare([("", self.root)], self.folder, self.activity), [])
            self.assertEqual((self.root / MODULE).read_bytes(), b"// remote")
            self.assertEqual((self.root / DESCRIPTOR).read_text(encoding="utf8"), XML)
            self.assertEqual(update.saved("")["generationId"], "b" * 40)
            self.assertEqual(backup.read_bytes(), b"// first")

    def test_new_common_module_and_external_edits(self):
        manager = MODULE.replace("ObjectModule", "ManagerModule")
        (self.root / manager).write_bytes(b"// initial")
        update = self.sync_fixture()
        entry = '<Metadata name="Catalog.Тест.ManagerModule" id="manager" configVersion="v1"/>'
        previous = VersionIndex(self.index.text.replace("</ConfigVersions>", entry + "</ConfigVersions>"))
        update.record("", previous)
        uid = "d9387acc-8baf-4f33-9e7b-ad027e35127e"
        entries = (f'<Metadata name="CommonModule.NewCode" id="{uid}" configVersion="v1"/>'
                   '<Metadata name="CommonModule.NewCode.Module" id="newcode" configVersion="v1"/>')
        new = previous.text.replace('configVersion="01"', 'configVersion="02"').replace(
            "</ConfigVersions>", entries + "</ConfigVersions>")
        root = (self.root / "Configuration.xml").read_text("utf8")
        incoming = root.replace("<Catalog>Тест</Catalog>",
                                "\n\t\t\t<CommonModule>NewCode</CommonModule>\n\t\t\t<Catalog>Тест</Catalog>\n\t\t")
        module = "CommonModules/NewCode/Ext/Module.bsl"

        def export_delta(folder, base, output, name, previous, callback):
            (output / module).parent.mkdir(parents=True)
            (output / module).write_bytes(b"// incoming")
            (output / "CommonModules/NewCode.xml").write_text(
                f'<MetaDataObject><CommonModule uuid="{uid}"><Properties><Name>NewCode</Name></Properties>'
                '</CommonModule></MetaDataObject>', encoding="utf8")
            (output / "Configuration.xml").write_bytes(incoming.encode())
            (output / "ConfigDumpInfo.xml").write_text(new, encoding="utf8")
            callback(0)

        for rel in (MODULE, manager):
            (self.root / rel).write_bytes(b"// external")
        with patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=export_delta):
            with closing(update.before(self.folder, update.base, self.activity)) as view:
                self.assertEqual(len(view.rows), 3)
                self.assertEqual({r["file"] for r in view.outgoing}, {MODULE, manager})
                view.apply([row["id"] for row in view.rows])
                update.accept_review(view, self.activity)
            update.prepare([("", self.root)], self.folder, self.activity)
            self.assertEqual((self.root / module).read_bytes(), b"// incoming")
            with ZipFile(self.folder / "project-0.zip") as data:
                self.assertEqual(set(data.namelist()), {MODULE, manager})
                self.assertTrue(all(data.read(rel) == b"// external" for rel in data.namelist()))

    def test_received_delta_does_not_force_full_zip_for_independent_local_edit(self):
        update = self.sync_fixture()
        new = VersionIndex(self.index.text.replace("v2", "v3"))
        saved = update.state_file("").read_bytes()
        (self.root / MODULE).write_bytes(b"// accepted")
        (self.root / DESCRIPTOR).write_text(XML.replace("<Name>Тест</Name>", "<Name>Тест</Name><Comment>1</Comment>"),
                                           encoding="utf8")

        def export_delta(folder, base, output, name, previous, callback):
            (output / MODULE).parent.mkdir(parents=True)
            (output / MODULE).write_bytes(b"// accepted")
            (output / "ConfigDumpInfo.xml").write_text(new.text, encoding="utf8")
            callback(0)

        with patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=export_delta):
            self.assertIsNone(update.before(self.folder, update.base, self.activity))
            update.prepare([("", self.root)], self.folder, self.activity)
            with ZipFile(self.folder / "project-0.zip") as data:
                self.assertEqual(data.namelist(), [DESCRIPTOR])
        self.assertEqual(saved, update.state_file("").read_bytes())

    def test_outgoing_files_outside_delta(self):
        update = self.sync_fixture()
        new = VersionIndex(self.index.text.replace("v2", "v3"))
        saved = update.state_file("").read_bytes()
        (self.root / MODULE).write_bytes(b"// both")
        (self.root / DESCRIPTOR).write_text(XML.replace("Поле", "Поле2"), encoding="utf8")
        added = "Catalogs/Тест/Ext/ManagerModule.bsl"
        (self.root / added).write_bytes(b"// added")

        def export_delta(folder, base, output, name, previous, callback):
            (output / MODULE).parent.mkdir(parents=True)
            (output / MODULE).write_bytes(b"// remote")
            (output / "ConfigDumpInfo.xml").write_text(new.text, encoding="utf8")
            callback(0)

        with patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=export_delta), \
                patch("infobase_sync.export") as full:
            for removed in (False, True):
                if removed:
                    (self.root / DESCRIPTOR).unlink()
                incoming = Update(self.workspace, self.app, self.projects, update.body)
                with closing(incoming.before(self.folder, incoming.base, self.activity)) as view:
                    self.assertEqual([(r["file"], r["origin"]) for r in view.rows], [(MODULE, "Обе стороны")])
                    outgoing = view.view()["outgoing"]
                    self.assertEqual({r["file"]: r["kind"] for r in outgoing},
                                     {DESCRIPTOR: "add" if removed else "edit", added: "remove"})
                    self.assertTrue(all("id" not in r for r in outgoing))
                    with self.assertRaises(ValueError):
                        view.apply([len(view.rows)])
            full.assert_not_called()
        self.assertEqual(saved, update.state_file("").read_bytes())

    def test_root_module_identity_and_verification(self):
        cfg = '<Metadata name="Configuration.Демо" id="config" configVersion="01"/>'
        module = '<Metadata name="Configuration.Демо.OrdinaryApplicationModule" id="app" configVersion="02"/>'
        rel = "Ext/OrdinaryApplicationModule.bsl"
        before = VersionIndex(INDEX.replace("</ConfigVersions>", module + cfg + "</ConfigVersions>"))
        after = VersionIndex(before.text.replace('configVersion="01"', 'configVersion="03"')
                             .replace('configVersion="02"', 'configVersion="04"'))
        plan = before.plan(self.root, {rel: "old"}, {rel: "new"})
        self.assertEqual(plan.files, [rel])
        self.assertEqual(plan.existing, {"config", "app"})
        before.verify_partial(plan, after)
        self.assertEqual(selection(before, after).files, {"Configuration.xml", rel})
        previous = {rel: "old", MODULE: "v2"}
        current = {rel: "new", MODULE: "v3"}
        mixed = before.plan(self.root, previous, current)
        self.assertEqual(mixed.files, sorted(current))
        before.verify_partial(mixed, VersionIndex(after.text.replace("v2", "v3")))
        unknown = "Ext/UnknownModule.bsl"
        self.assertIn(unknown, before.plan(self.root, previous, {**current, unknown: "new"}).reason)
        for invalid in [after.text.replace("v2", "v3"), after.text.replace('id="app"', 'id="other"')]:
            with self.assertRaises(ValueError):
                before.verify_partial(plan, VersionIndex(invalid))
        missing = VersionIndex(before.text.replace(module, ""))
        new = missing.plan(self.root, {}, {rel: "new"})
        self.assertEqual(new.files, [rel])
        missing.verify_partial(new, after)
        with self.assertRaises(ValueError):
            missing.verify_partial(new, missing)
        wrong_owner = VersionIndex(before.text.replace("Демо.Ordinary", "Другая.Ordinary"))
        fallback = wrong_owner.plan(self.root, {rel: "old"}, {rel: "new"})
        self.assertIn(rel, fallback.reason)

    def test_full_reason_published_before_packaging(self):
        self.sync_fixture()
        (self.root / MODULE).unlink()

        def stop_during_preparation(state):
            if "полная загрузка" in state["steps"][-1]["title"]:
                self.activity.control.stop()

        with closing(EventLog(self.folder)) as events:
            self.workspace.events = events
            self.activity.publish = stop_during_preparation
            with self.assertRaises(OperationStopped):
                self.prepare("auto", "designer")
            events.platform(dict(state="cancelled", process=self.activity.finish("cancelled")))
            entries = events.read(0)["entries"]
            self.assertEqual(entries[-2]["details"], "удалён файл " + MODULE)
            self.assertIn("отменена", entries[-1]["message"])
        title = self.activity.snapshot()["steps"][-1]["title"]
        self.assertIn("полная загрузка · удалён файл " + MODULE, title)
        self.assertNotIn(str(self.root), title)

    def test_attribute_changes_only_need_owner(self):
        start = XML.index("<Attribute ")
        end = XML.index("</Attribute>") + len("</Attribute>")
        attr = XML[start:end]
        for source in [
            XML.replace("Поле", "Новое"),
            XML.replace(attr, ""),
            XML.replace(attr, attr + attr.replace("child", "extra").replace("Поле", "Новое")),
        ]:
            with self.subTest(source=source):
                (self.root / DESCRIPTOR).write_text(source, encoding="utf-8")
                plan = self.index.plan(self.root, {DESCRIPTOR: "old"}, {DESCRIPTOR: "new"})
                self.assertEqual(plan.files, [DESCRIPTOR])
                self.assertFalse(plan.dependencies)

    def test_unconfirmed_owner_and_unsupported_structure_require_full_zip(self):
        previous = {DESCRIPTOR: "old"}
        current = {DESCRIPTOR: "new"}
        self.assertEqual(self.index.partial(self.root, previous, current).files, [DESCRIPTOR])
        for before, after in [('uuid="object"', 'uuid="other"'), ("Attribute", "Recalculation"), ("Тест", "Пример")]:
            (self.root / DESCRIPTOR).write_text(XML.replace(before, after), encoding="utf-8")
            self.assertIsNone(self.index.partial(self.root, previous, current))
        self.assertIsNone(self.index.partial(self.root, previous, {}))
        self.assertIsNone(self.index.partial(self.root, previous, {**previous, MODULE: "new"}))

    def test_support_change_includes_root_and_stages_supplier_and_forms(self):
        uid = "11111111-1111-1111-1111-111111111111"
        original = (f'{{6,0,1,{uid},0,{uid},"1.0","Поставщик","Пример",1,0,0,{uid},{uid},'
                    '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}').encode()
        rules = Support(original)
        backup = project_data(self.root) / "support" / (rules.revision + ".bin")
        backup.parent.mkdir(parents=True)
        backup.write_bytes(original)
        form = "Catalogs/Тест/Forms/Список.xml"
        supplier = "Ext/ParentConfigurations/Пример.cf"
        owner = XML.replace("</ChildObjects>", "<Form>Список</Form></ChildObjects>").replace("Поле", "Новое")
        cfg = '<Metadata name="Configuration.Демо" id="cfg" configVersion="1"/>'
        support = '<Metadata name="Configuration.Демо.ParentConfigurations" id="rules" configVersion="2"/>'
        linked = '<Metadata name="Catalog.Тест.Form.Список" id="form" configVersion="3"/>'
        index = VersionIndex(INDEX.replace("</ConfigVersions>", cfg + support + linked + "</ConfigVersions>"))
        files = {}
        for path, raw in [(RULES, original), (supplier, b"cf"), (form, b"form"), (DESCRIPTOR, owner.encode()),
                          ("Configuration.xml", b"<Configuration/>"), (MODULE, b"unchanged")]:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_bytes(raw)
            files[path] = sha256(raw).hexdigest()
        previous = {**files, DESCRIPTOR: "old"}
        for mode in (1, 2):
            data = rules.rewrite({uid: mode})
            (self.root / RULES).write_bytes(data)
            files[RULES] = sha256(data).hexdigest()
            plan = index.partial(self.root, previous, files)
            self.assertEqual(set(plan.files), {RULES, DESCRIPTOR, "Configuration.xml"})
            self.assertEqual(plan.dependencies, {supplier, form})
            self.assertEqual(plan.existing, {"cfg", "rules", "object"})
            only = index.partial(self.root, {**previous, DESCRIPTOR: files[DESCRIPTOR]}, files)
            self.assertEqual(set(only.files), {RULES, "Configuration.xml"})
            self.assertEqual(only.dependencies, {supplier})
            # 1C checks the module by the rules that are already in the base, see #238.
            module = index.plan(self.root, {**files, RULES: previous[RULES], MODULE: "old"}, files)
            self.assertEqual([(load.files, load.dependencies) for load in module.loads()],
                             [(["Configuration.xml", RULES], {supplier}), ([MODULE], set())])
            self.assertEqual(module.existing, {"cfg", "rules", "object", "different-id"})
            self.assertEqual((plan.loads(), only.loads()), ([plan], [only]))
            self.assertEqual(len(index.plan(self.root, {**files, MODULE: "old"}, files).loads()), 1)
            for execution in (DesignerBatch(), IbcmdBatch(), DesignerAgent(Mock())):
                target = self.folder / f"{type(execution).__name__}-{mode}.zip"
                steps, result = execution.upload(self.root, "", "Test", module, files, target, self.activity, index)
                self.assertEqual(len(steps), 3, "two loads, then one update of the base")
            first, second = steps[0][1], steps[1][1]
            # The agent returns the index into the folder of the next load, and the last one is recorded.
            self.assertEqual([first[-2:], second[-2:]],
                             [["-UpdateConfigDumpInfo", second[1]], ["-UpdateConfigDumpInfo", result]])
            self.assertTrue((first[1] / supplier).is_file())
            self.assertFalse((second[1] / "ConfigDumpInfo.xml").exists() or (second[1] / supplier).exists())
            archive = self.folder / f"support-{mode}.zip"
            steps = zip_steps(self.root, "", "Test", plan, files, True, archive, self.activity)
            self.assertEqual(steps[0][1][-3:], plan.files)
            with ZipFile(archive) as package:
                self.assertEqual(set(package.namelist()), set(files) - {MODULE})
            result = VersionIndex(index.text.replace('configVersion="3"', 'configVersion="4"'))
            index.verify_partial(plan, result)
            with self.assertRaises(ValueError):
                index.verify_partial(only, result)
            with self.assertRaises(ValueError):
                index.verify_partial(plan, VersionIndex(index.text.replace("v2", "v3")))
        self.assertIsNone(self.index.partial(self.root, previous, files))
        self.assertIsNone(index.partial(self.root, previous, {**files, supplier: "other"}))
        self.assertIsNone(index.partial(self.root, previous, {**files, "Configuration.xml": "other"}))
        for bad in [b"bad", data.replace(b"1.0", b"2.0"), data.replace(b"6,0,1", b"6,1,1")]:
            (self.root / RULES).write_bytes(bad)
            self.assertIsNone(index.partial(self.root, previous, {**files, RULES: sha256(bad).hexdigest()}))
        (self.root / RULES).write_bytes(data)
        backup.write_bytes(b"wrong")
        self.assertIsNone(index.partial(self.root, previous, files))
        backup.unlink()
        self.assertIsNone(index.partial(self.root, previous, files))

    def test_empty_delivery_record_is_optional(self):
        marker = sha256(b"\xef\xbb\xbf{6,0,0,0,1,0}").hexdigest()
        old = {MODULE: "old"}
        new = {MODULE: "new"}
        expected = self.index.plan(self.root, old, new)
        self.assertIsInstance(expected, PartialPlan)
        self.assertEqual(self.index.plan(self.root, old, {**new, RULES: marker}), expected)
        self.assertEqual(self.index.plan(self.root, {RULES: marker, **old}, new), expected)
        self.assertIsInstance(self.index.plan(self.root, {RULES: "old"}, {RULES: marker}), FullPlan)

    def test_reason_of_a_support_change(self):
        # The files are not on disk: the reason must not read them.
        supplier = "Ext/ParentConfigurations/Пример.cf"
        previous = {RULES: "old", DESCRIPTOR: "old"}
        attached = {**previous, supplier: "old"}
        outside = FullPlan('изменены настройки поддержки не в окне "Поддержка"')
        for before, after in [
            (previous, {**previous, RULES: "new"}),
            (previous, {**previous, supplier: "new"}),
            (previous, {**previous, RULES: "new", supplier: "new"}),
            (previous, {RULES: "new", supplier: "new"}),
            (previous, {DESCRIPTOR: "old"}),
            (attached, {**attached, supplier: "new"}),
            (attached, previous),
        ]:
            self.assertEqual(self.index.plan(self.root, before, after), outside, after)
        # The editor keeps a copy of the rules it has replaced.
        backup = project_data(self.root) / "support/old.bin"
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b"rules")
        own = {**previous, RULES: "new", supplier: "new"}
        self.assertEqual(self.index.plan(self.root, previous, own), FullPlan("изменены настройки поддержки"))
        for before, after in [(previous, {**previous, supplier: "new"}), (attached, own), (attached, {DESCRIPTOR: "old"})]:
            self.assertEqual(self.index.plan(self.root, before, after), outside, after)
        self.assertEqual(self.index.plan(self.root, attached, {RULES: "old", supplier: "old"}),
                         FullPlan("удалён файл " + DESCRIPTOR))

    def test_full_zip_preserves_attached_delivery(self):
        delivery = "Ext/ParentConfigurations/Пример.cf"
        (self.root / delivery).parent.mkdir(parents=True)
        (self.root / delivery).write_bytes(b"delivery")
        self.prepare("full", "ibcmd")
        with ZipFile(self.folder / "project-0.zip") as data:
            self.assertEqual(data.read(delivery), b"delivery")

    def test_new_object_with_form_and_existing_module_change(self):
        config = '<Metadata name="Configuration.Демо" id="cfg" configVersion="01"/>'
        before = VersionIndex(INDEX.replace("</ConfigVersions>", config + "</ConfigVersions>"))
        path = "Documents/Продажа.xml"
        form = "Documents/Продажа/Forms/Форма.xml"
        body = "Documents/Продажа/Forms/Форма/Ext/Form.xml"
        (self.root / path).parent.mkdir()
        data = """<MetaDataObject><Configuration uuid="cfg"><Properties><Name>Демо</Name></Properties>
        <ChildObjects><Catalog>Тест</Catalog><Document>Продажа</Document></ChildObjects>
        </Configuration></MetaDataObject>"""
        (self.root / "Configuration.xml").write_text(data, encoding="utf-8")
        descriptor = """<MetaDataObject><Document uuid="new"><Properties><Name>Продажа</Name></Properties>
        <ChildObjects><Form>Форма</Form></ChildObjects></Document></MetaDataObject>"""
        (self.root / path).write_text(descriptor, encoding="utf-8")
        previous = dict.fromkeys(["Configuration.xml", DESCRIPTOR, MODULE], "old")
        current = {**previous, **dict.fromkeys(["Configuration.xml", MODULE, path, form, body], "new")}
        plan = before.partial(self.root, previous, current)
        self.assertEqual(set(plan.files), {"Configuration.xml", MODULE, path, form, body})
        delta = """<Metadata name="Document.Продажа" id="new" configVersion="01"/>
        <Metadata name="Document.Продажа.Form.Форма" id="form" configVersion="01"/>"""
        after = VersionIndex(before.text.replace("</ConfigVersions>", delta + "</ConfigVersions>")
                             .replace('configVersion="01"', 'configVersion="02"'))
        before.verify_partial(plan, after)
        with self.assertRaises(ValueError):
            before.verify_partial(plan, before)
        with self.assertRaises(ValueError):
            before.verify_partial(plan, VersionIndex(after.text.replace('id="new"', 'id="different"')))
        for invalid in [{**current, "Catalogs/Лишний.xml": "new"}, {**current, "Configuration.xml": "old"}]:
            self.assertIsNone(before.partial(self.root, previous, invalid))
        (self.root / path).write_text(descriptor.replace('uuid="new"', 'uuid="object"'), encoding="utf-8")
        self.assertIsNone(before.partial(self.root, previous, current))

    def index_with(self, *rows):
        text = "".join(f'<Metadata name="{name}" id="{uid}" configVersion="{version}"/>' for name, uid, version in rows)
        return VersionIndex(INDEX.replace("</ConfigVersions>", text + "</ConfigVersions>"))

    def put(self, rel, body):
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_text(body, encoding="utf-8")

    def subsystem(self, rel, uid, *children, content=""):
        links = "".join(f"<Subsystem>{name}</Subsystem>" for name in children)
        self.put(rel, f'<MetaDataObject><Subsystem uuid="{uid}"><Properties><Name>{Path(rel).stem}</Name>'
                      f'<Content>{content}</Content></Properties><ChildObjects>{links}</ChildObjects></Subsystem></MetaDataObject>')

    def test_subsystem_with_nested_ones(self):
        top, middle, low = ("Subsystems/Верх.xml", "Subsystems/Верх/Subsystems/Середина.xml",
                            "Subsystems/Верх/Subsystems/Середина/Subsystems/Низ.xml")
        self.subsystem(top, "top", "Середина", content="Catalog.Тест")
        self.subsystem(middle, "middle", "Низ")
        self.subsystem(low, "low")
        rows = [("Configuration.Демо", "cfg", 1), ("Subsystem.Верх", "top", 2),
                ("Subsystem.Верх.Subsystem.Середина", "middle", 3),
                ("Subsystem.Верх.Subsystem.Середина.Subsystem.Низ", "low", 4)]
        index = self.index_with(*rows)
        previous = dict.fromkeys([top, middle, low, DESCRIPTOR, "Configuration.xml"], "old")
        for rel, uid in ((top, "top"), (middle, "middle"), (low, "low")):
            plan = index.plan(self.root, previous, {**previous, rel: "new"})
            self.assertEqual((plan.files, plan.existing, plan.dependencies), ([rel], {uid}, set()))
        index.verify_partial(plan, VersionIndex(index.text.replace('id="low" configVersion="4"', 'id="low" configVersion="9"')))
        with self.assertRaises(ValueError):
            index.verify_partial(plan, VersionIndex(index.text.replace('configVersion="3"', 'configVersion="9"')))
        # The root in the same package makes 1C read the descriptions below the listed subsystem.
        self.put("Configuration.xml", '<MetaDataObject><Configuration uuid="cfg"><Properties><Name>Демо</Name></Properties>'
                 "<ChildObjects><Subsystem>Верх</Subsystem><Catalog>Тест</Catalog></ChildObjects></Configuration></MetaDataObject>")
        plan = index.plan(self.root, previous, {**previous, top: "new", "Configuration.xml": "new"})
        self.assertEqual((plan.files, plan.dependencies), (["Configuration.xml", top], {middle, low}))
        index.verify_partial(plan, VersionIndex(index.text.replace('configVersion="4"', 'configVersion="9"')))
        # A new nested subsystem goes with its registered owner.
        extra = "Subsystems/Верх/Subsystems/Новая.xml"
        self.subsystem(extra, "extra")
        current = {**previous, top: "new", extra: "new"}
        self.assertIsInstance(index.plan(self.root, previous, current), FullPlan)
        self.subsystem(top, "top", "Середина", "Новая")
        plan = index.plan(self.root, previous, current)
        self.assertEqual((plan.files, plan.added), (sorted([top, extra]), {"extra": "Subsystem.Верх.Subsystem.Новая"}))
        index.verify_partial(plan, self.index_with(*rows, ("Subsystem.Верх.Subsystem.Новая", "extra", 5)))
        self.assertIsInstance(index.plan(self.root, previous, {**current, top: "old"}), FullPlan)
        # Nothing is guessed when the description does not match the base. The files of "Середина" and "Новая" stay.
        previous[extra] = "old"
        for uid, children in (("other", ["Середина"]), ("top", ["Нет"]), ("top", []), ("top", ["Середина", "Новая"])):
            self.subsystem(top, uid, *children)
            self.assertIsInstance(index.plan(self.root, previous, {**previous, top: "new"}), FullPlan, children)
        self.subsystem(top, "top", "Новая", "Середина")
        both = self.index_with(*rows, ("Subsystem.Верх.Subsystem.Новая", "extra", 5))
        self.assertEqual(both.plan(self.root, previous, {**previous, top: "new"}).files, [top])

    def test_new_parts_of_an_object_only_need_owner(self):
        for part in ("TabularSection", "Dimension", "Resource", "EnumValue", "Command"):
            added = f'<{part} uuid="extra"><Properties><Name>Новое</Name></Properties></{part}></ChildObjects>'
            self.put(DESCRIPTOR, XML.replace("</ChildObjects>", added))
            self.assertEqual(self.index.plan(self.root, {DESCRIPTOR: "old"}, {DESCRIPTOR: "new"}).files, [DESCRIPTOR], part)

    def test_copied_identifiers_need_full_load(self):
        def types(name, first, second):
            return (f'<InternalInfo><GeneratedType name="{name}"><TypeId>{first}</TypeId><ValueId>{second}</ValueId>'
                    "</GeneratedType></InternalInfo>")

        def part(kind, uid, name, inside=""):
            return f'<{kind} uuid="{uid}">{inside}<Properties><Name>{name}</Name></Properties></{kind}>'

        def described(kind, uid, name, *parts, inside=""):
            return "<MetaDataObject>" + part(kind, uid, name, inside).replace(
                f"</{kind}>", f"<ChildObjects>{''.join(parts)}</ChildObjects></{kind}>") + "</MetaDataObject>"

        def section(uid, owner, name="Строки", ids=("t3", "t4"), inner="column2"):
            return part("TabularSection", uid, name, types(f"CatalogTabularSection.{owner}.{name}", *ids)).replace(
                "</TabularSection>", f"<ChildObjects>{part('Attribute', inner, 'Вес')}</ChildObjects></TabularSection>")

        root, second, third = "Configuration.xml", "Catalogs/Второй.xml", "Catalogs/Третий.xml"
        rows = ('<Metadata name="Configuration.Демо" id="cfg" configVersion="1"/><Metadata name="Catalog.Второй" id="two" configVersion="1">'
                '<Metadata name="Catalog.Второй.TabularSection.Строки" id="rows"/>'
                '<Metadata name="Catalog.Второй.TabularSection.Строки.Attribute.Вес" id="column"/></Metadata>'
                '<Metadata name="Catalog.Второй.Template.Макет" id="text" configVersion="1"/>')
        index = VersionIndex(INDEX.replace("</ConfigVersions>", rows + "</ConfigVersions>"))
        self.put("Catalogs/Второй/Templates/Макет.xml", described("Template", "text", "Макет"))
        original = [section("rows", "Второй", ids=("t1", "t2"), inner="column"), "<Template>Макет</Template>"]
        head = types("CatalogRef.Третий", "t5", "t6")
        catalogs = [f"<Catalog>{name}</Catalog>" for name in ("Тест", "Второй")]

        def plan(parts=(), others=(), new=None, inside=head, touched=False):
            """New parts of two existing objects and a new object with its parts."""
            self.put(DESCRIPTOR, XML.replace("</ChildObjects>", "".join(parts) + "</ChildObjects>"))
            self.put(second, described("Catalog", "two", "Второй", *original, *others))
            before = dict.fromkeys([root, DESCRIPTOR, second, MODULE], "old")
            after = {**before, **({DESCRIPTOR: "new"} if parts else {}), **({second: "new"} if others or touched else {})}
            if new is not None:
                self.put(root, described("Configuration", "cfg", "Демо", *catalogs, "<Catalog>Третий</Catalog>"))
                self.put(third, described("Catalog", new[0], "Третий", *new[1:], inside=inside))
                after |= {root: "new", third: "new"}
            return index.plan(self.root, before, after)

        good = {
            "own identifiers": dict(parts=[section("rows2", "Тест")]),
            "list type of the object": dict(new=["three"], inside=types("CatalogList.Третий", "three", "three")),
            "new object": dict(new=["three", section("rows2", "Третий")]),
            "two objects": dict(parts=[section("rows2", "Тест")], others=[part("Attribute", "extra", "Код")]),
        }
        for name, edit in good.items():
            self.assertIsInstance(plan(**edit), PartialPlan, name)
        copies = {
            "section": dict(parts=[section("rows", "Тест")]),
            "attribute in a section": dict(parts=[section("rows2", "Тест", inner="column")]),
            "upper case": dict(parts=[part("Attribute", "COLUMN", "Код")]),
            "two new parts": dict(parts=[part("Attribute", "extra", "Код")], others=[part("Attribute", "extra", "Код")]),
            "names of types": dict(parts=[section("rows2", "Второй")]),
            "types inside one object": dict(others=[section("rows2", "Второй", "Новые", ("t1", "t7"))]),
            "types of a changed object": dict(parts=[section("rows2", "Тест", ids=("t7", "t2"))], touched=True),
            "part of a new object": dict(new=["three", section("rows", "Третий")]),
            "new object is a part elsewhere": dict(new=["column"]),
            "part of a new object is a template elsewhere": dict(new=["three", part("Attribute", "text", "Код")]),
            "new object and its part": dict(new=["three", part("Attribute", "three", "Код")]),
            "types of a new object": dict(new=["three", section("rows2", "Третий", ids=("t5", "t7"))]),
            "type names of a new object": dict(new=["three"], inside=types("CatalogRef.Второй", "t5", "t6")),
        }
        for kind in ("Attribute", "TabularSection", "Dimension", "Resource", "EnumValue", "Command"):
            copies[kind] = dict(parts=[part(kind, "column", "Новое")])
        for name, edit in copies.items():
            result = plan(**edit)
            self.assertIsInstance(result, FullPlan, name)
            self.assertIn("повторяются идентификаторы", result.reason, name)
        # A template with the identifier of the original one, then of a part of another object.
        self.put(DESCRIPTOR, XML.replace("</ChildObjects>", "<Template>Копия</Template></ChildObjects>"))
        copy, content = "Catalogs/Тест/Templates/Копия.xml", "Catalogs/Тест/Templates/Копия/Ext/Template.txt"
        self.put(copy, described("Template", "text", "Копия"))
        before = dict.fromkeys([DESCRIPTOR, second, MODULE], "old")
        self.assertIsInstance(index.plan(self.root, before, {**before, DESCRIPTOR: "new", copy: "new", content: "new"}), FullPlan)
        self.put(copy, described("Template", "column", "Копия"))
        self.assertIn("повторяются идентификаторы", index.plan(
            self.root, before, {**before, DESCRIPTOR: "new", copy: "new", content: "new"}).reason)

    def test_resources_with_their_own_versions(self):
        rights, command = "Roles/Чтение/Ext/Rights.xml", "Catalogs/Тест/Commands/Печать/Ext/CommandModule.bsl"
        page, image = "Catalogs/Тест/Ext/Help/ru.html", "CommonPictures/Знак/Ext/Picture/Picture.png"
        nested = "Subsystems/Верх/Subsystems/Низ/Ext/CommandInterface.xml"
        index = self.index_with(("Role.Чтение", "role", 1), ("Role.Чтение.Rights", "role.0", 1),
                                ("Catalog.Тест.Command.Печать.CommandModule", "command.2", 1), ("Catalog.Тест.Help", "help", 1),
                                ("CommonPicture.Знак", "sign", 1), ("CommonPicture.Знак.Picture", "sign.0", 1),
                                ("Subsystem.Верх", "top", 1), ("Subsystem.Верх.Subsystem.Низ", "low", 1),
                                ("Subsystem.Верх.Subsystem.Низ.CommandInterface", "low.1", 1))
        help_xml, picture = "Catalogs/Тест/Ext/Help.xml", "CommonPictures/Знак/Ext/Picture.xml"
        previous = dict.fromkeys([DESCRIPTOR, MODULE, rights, command, page, help_xml, image, picture, nested], "old")
        for rel in (rights, help_xml, picture, nested):
            self.put(rel, "<Content><Item>1</Item></Content>")
        for rel, files, existing, companions in (
                (rights, [rights], {"role", "role.0"}, set()), (command, [command], {"object", "command.2"}, set()),
                (nested, [nested], {"low", "low.1"}, set()), (page, [help_xml], {"object", "help"}, {page}),
                (image, [picture], {"sign", "sign.0"}, {image})):
            plan = index.plan(self.root, previous, {**previous, rel: "new"})
            self.assertEqual((plan.files, plan.existing, plan.dependencies), (files, existing, companions), rel)
            own = (existing - {"role", "object", "low", "sign"}).pop()
            changed = index.text.replace(f'id="{own}" configVersion="1"', 'id="x" configVersion="1"')
            with self.assertRaises(ValueError):
                index.verify_partial(plan, VersionIndex(changed))
        lost = {rel: "old" for rel in previous if rel != help_xml}
        self.assertIn("нет основного файла", index.plan(self.root, lost, {**lost, page: "new"}).reason)
        # The first content of a resource has no version in the base yet.
        first = "Catalogs/Тест/Ext/Predefined.xml"
        self.put(first, "<PredefinedData><Item>1</Item></PredefinedData>")
        plan = index.plan(self.root, previous, {**previous, first: "new"})
        self.assertEqual((plan.files, plan.new_resources), ([first], {"Catalog.Тест.Predefined"}))
        with self.assertRaises(ValueError):
            index.verify_partial(plan, index)
        row = '<Metadata name="Catalog.Тест.Predefined" id="object.7" configVersion="1"/></ConfigVersions>'
        index.verify_partial(plan, VersionIndex(index.text.replace("</ConfigVersions>", row)))
        foreign = '<Metadata name="Catalog.Чужой" id="foreign" configVersion="1"/>'
        with self.assertRaises(ValueError):
            index.verify_partial(plan, VersionIndex(index.text.replace("</ConfigVersions>", foreign + row)))
        for stray in ("Catalogs/Тест/Commands/Нет/Ext/CommandModule.bsl", "Catalogs/Нет/Ext/Help.xml", "Catalogs/Тест/Ext/Other.xml",
                      first + ".orig", "CommonPictures/Знак/Ext/Picture.bak"):
            self.assertIsInstance(index.plan(self.root, previous, {**previous, stray: "new"}), FullPlan, stray)
        self.put(DESCRIPTOR, XML.replace('uuid="object"', 'uuid="other"'))
        self.assertIsInstance(index.plan(self.root, previous, {**previous, first: "new"}), FullPlan)

    def test_resource_kinds_outside_objects(self):
        records = {"XDTOPackages/Пакет/Ext/Package.bin": "XDTOPackage.Пакет.Package",
                   "CommonTemplates/Макет/Ext/Template.txt": "CommonTemplate.Макет.Template"}
        for kind in ("HomePageWorkArea", "MainSectionCommandInterface", "ClientApplicationInterface"):
            records[f"Ext/{kind}.xml"] = "Configuration.Демо." + kind
        index = self.index_with(("Configuration.Демо", "cfg", 1), ("XDTOPackage.Пакет", "package", 1), ("CommonTemplate.Макет", "text", 1),
                                *((name, rel, 1) for rel, name in records.items()))
        previous = dict.fromkeys(records, "old")
        for rel in records:
            self.put(rel, "<Content><Item>1</Item></Content>")
            plan = index.plan(self.root, previous, {**previous, rel: "new"})
            self.assertIsInstance(plan, PartialPlan, rel)
            self.assertEqual(plan.files, [rel])
            self.assertIn(rel, plan.existing)

    def with_command(self):
        command = '<Command uuid="command"><Properties><Name>Печать</Name></Properties></Command></ChildObjects>'
        self.put(DESCRIPTOR, XML.replace("</ChildObjects>", command))
        return "Catalogs/Тест/Commands/Печать/Ext/CommandModule.bsl", "Catalog.Тест.Command.Печать.CommandModule"

    def test_file_without_content_may_have_no_record(self):
        first, (module, record) = "Catalogs/Тест/Ext/Predefined.xml", self.with_command()
        page, manager = "Catalogs/Тест/Ext/Help/ru.html", "Catalogs/Тест/Ext/ManagerModule.bsl"
        self.put("Catalogs/Тест/Ext/Help.xml", "<Help><Page>ru</Page></Help>")
        rows = [("Catalog.Тест.Predefined", "object.7", 1), (record, "command.2", 1), ("Catalog.Тест.Help", "object.5", 1),
                ("Catalog.Тест.ManagerModule", "object.3", 1)]
        owner = {DESCRIPTOR: "old", MODULE: "old"}
        files = {first: "old", module: "old", page: "old", "Catalogs/Тест/Ext/Help.xml": "old", manager: "old"}
        empty, child = sha256(b"").hexdigest(), '<Metadata name="Catalog.Тест.Command.Печать" id="command"/></Metadata>'

        def index_with(items):
            return VersionIndex(self.index_with(*items).text.replace("</Metadata>", child))

        cases = [(first, "new", rows[0], body, blank) for body, blank in (
            ("", True), ("<Section/>\n<Section> <Part/></Section>", True), ("<Item>1</Item>", False), ('<Item id="1"/>', False))]
        cases += [(rel, digest, row, "", digest == empty) for rel, row in ((module, rows[1]), (manager, rows[3])) for digest in (empty, "new")]
        cases += [(page, empty, rows[2], "", False)]
        for rel, digest, row, body, blank in cases:
            self.put(first, f'<PredefinedData version="2">{body}</PredefinedData>')
            without, full = index_with(item for item in rows if item != row), index_with(rows)
            for before, previous in ((full, owner | files), (without, {key: value for key, value in (owner | files).items() if key != rel})):
                with self.subTest(rel=rel, body=body, digest=digest, first=before is without):
                    plan = before.plan(self.root, previous, {**previous, rel: digest, DESCRIPTOR: "new"})
                    before.verify_partial(plan, full)
                    if blank:
                        before.verify_partial(plan, without)
                    else:
                        with self.assertRaises(ValueError):
                            before.verify_partial(plan, without)
        lost = VersionIndex(full.text.replace('<Metadata name="Catalog.Тест.ObjectModule" id="different-id" configVersion="v2"/>', ""))
        plan = full.plan(self.root, owner | files, {**owner, **files, module: empty})
        with self.assertRaises(ValueError):
            full.verify_partial(plan, lost)
        self.put(first, "<PredefinedData>")
        with self.assertRaisesRegex(ValueError, "Predefined.xml"):
            full.plan(self.root, owner | files, {**owner, **files, first: "new"})

    def test_files_older_than_their_registration(self):
        def described(kind, uid, name, children=""):
            return (f'<MetaDataObject><{kind} uuid="{uid}"><Properties><Name>{name}</Name></Properties>'
                    f"<ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>")

        def links(*items):
            return described("Configuration", "cfg", "Демо", "<Catalog>Тест</Catalog><Subsystem>Верх</Subsystem>" + "".join(items))

        root, top, item = "Configuration.xml", "Subsystems/Верх.xml", "Catalogs/Тест/"
        nested = "Subsystems/Верх/Subsystems/Новая"
        command = '<Command uuid="command"><Properties><Name>Печать</Name></Properties></Command>'
        base = [("Configuration.Демо", "cfg", 1), ("Subsystem.Верх", "top", 1)]
        form = {item + "Forms/Старая.xml": described("Form", "form", "Старая"), item + "Forms/Старая/Ext/Form.xml": "<Form/>"}
        template = {item + "Templates/Старый.xml": described("Template", "text", "Старый"), item + "Templates/Старый/Ext/Template.txt": "1"}
        form_module = {item + "Forms/Старая/Ext/Form/Module.bsl": "// code"}
        module = {item + "Commands/Печать/Ext/CommandModule.bsl": "// code"}
        new, added = {"Catalogs/Новый.xml": described("Catalog", "new", "Новый")}, {"Catalogs/Новый/Ext/ObjectModule.bsl": "// code"}
        middle = {nested + ".xml": described("Subsystem", "nested", "Новая", "<Subsystem>Низ</Subsystem>")}
        low = {nested + "/Subsystems/Низ.xml": described("Subsystem", "low", "Низ")}
        # The owner that is edited, files that may have been in the project before, files that come with the edit.
        cases = {
            "object": (root, links("<Catalog>Новый</Catalog>"), added, new),
            "form": (DESCRIPTOR, XML.replace("</ChildObjects>", "<Form>Старая</Form></ChildObjects>"), form, {}),
            "form module": (DESCRIPTOR, XML.replace("</ChildObjects>", "<Form>Старая</Form></ChildObjects>"), form_module, form),
            "template": (DESCRIPTOR, XML.replace("</ChildObjects>", "<Template>Старый</Template></ChildObjects>"), template, {}),
            "command": (DESCRIPTOR, XML.replace("</ChildObjects>", command + "</ChildObjects>"), module, {}),
            "nested": (top, described("Subsystem", "top", "Верх", "<Subsystem>Новая</Subsystem>"), low, middle),
        }
        index = self.index_with(*base)
        for name, (owner, text, early, late) in cases.items():
            with self.subTest(name):
                self.put(top, described("Subsystem", "top", "Верх"))
                self.put(DESCRIPTOR, XML)
                for rel, body in {**early, **late, owner: text}.items():
                    self.put(rel, body)
                before = dict.fromkeys([root, top, DESCRIPTOR, MODULE], "old")
                current = {**before, owner: "new", **dict.fromkeys([*early, *late], "file")}
                self.assertEqual(set(index.plan(self.root, before, current).files), {owner, *early, *late})
                for rel in early:
                    plan = index.plan(self.root, {**before, rel: "file"}, current)
                    self.assertIsInstance(plan, FullPlan, rel)
                self.assertIn("до регистрации", index.plan(self.root, {**before, **dict.fromkeys(early, "file")}, current).reason)
        # The owner does not name the part any more, but its files are still in the project.
        self.put(DESCRIPTOR, XML)
        known = {"form": [("Catalog.Тест.Form.Старая", "form", 1), ("Catalog.Тест.Form.Старая.Form", "form.0", 1)],
                 "template": [("Catalog.Тест.Template.Старый", "text", 1), ("Catalog.Тест.Template.Старый.Template", "text.0", 1)]}
        for name, rows in known.items():
            before = {DESCRIPTOR: "old", MODULE: "old", **dict.fromkeys(cases[name][2], "file")}
            self.assertIsInstance(self.index_with(*rows).plan(self.root, before, {**before, DESCRIPTOR: "new"}), FullPlan, name)
        # One name twice, and an owner that is not edited itself but names a form the base does not have.
        self.put(DESCRIPTOR, XML.replace("</ChildObjects>", "<Form>Старая</Form><Form>Старая</Form></ChildObjects>"))
        before = {DESCRIPTOR: "old", MODULE: "old", **dict.fromkeys(form, "file")}
        self.assertIsInstance(self.index_with(*known["form"]).plan(self.root, before, {**before, DESCRIPTOR: "new"}), FullPlan)
        self.put(DESCRIPTOR, cases["form"][1])
        manager = {**before, "Catalogs/Тест/Ext/ManagerModule.bsl": "new"}
        self.assertIsInstance(index.plan(self.root, before, manager), FullPlan)
        plan = self.index_with(*known["form"]).plan(self.root, before, manager)
        self.assertEqual(plan.files, ["Catalogs/Тест/Ext/ManagerModule.bsl"])
        with self.assertRaises(ValueError):
            # The record of another module has got the name of the new one.
            self.index_with(*known["form"]).verify_partial(plan, VersionIndex(
                self.index_with(*known["form"]).text.replace("Тест.ObjectModule", "Тест.ManagerModule")))
        self.put(DESCRIPTOR, XML)
        child = '<Metadata name="Catalog.Тест.Command.Печать" id="command"/>'
        with_command = VersionIndex(INDEX.replace("</Metadata>", child + "</Metadata>"))
        before = {DESCRIPTOR: "old", MODULE: "old"}
        self.assertEqual(with_command.plan(self.root, before, {**before, DESCRIPTOR: "new"}).files, [DESCRIPTOR])
        before |= dict.fromkeys(module, "file")
        self.assertIsInstance(with_command.plan(self.root, before, {**before, DESCRIPTOR: "new"}), FullPlan)
        # The files of an unknown kind cannot be found, so the base has to know the object already.
        self.put(root, links("<Unknown>Новый</Unknown>"))
        before = dict.fromkeys([root, top, DESCRIPTOR, MODULE], "old")
        self.assertIsInstance(index.plan(self.root, before, {**before, root: "new"}), FullPlan)
        index = self.index_with(*base, ("Unknown.Новый", "unknown", 1))
        self.assertEqual(index.plan(self.root, before, {**before, root: "new"}).files, [root])

    def deletion(self):
        """{case: (edited owner, its text without the part, files of the part, rows of the base, words that still name it)}"""
        def described(kind, uid, name, children=""):
            return (f'<MetaDataObject><{kind} uuid="{uid}"><Properties><Name>{name}</Name></Properties>'
                    f"<ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>")

        root, top, item = "Configuration.xml", "Subsystems/Верх.xml", "Catalogs/Тест/"
        parts = {"Form": "<Form>Старая</Form>", "Template": "<Template>Старый</Template>",
                 "Command": '<Command uuid="command"><Properties><Name>Печать</Name></Properties></Command>'}
        text = XML.replace("</ChildObjects>", "".join(parts.values()) + "</ChildObjects>")
        nested, registered = "<Subsystem>Сосед</Subsystem>", "<Catalog>Лишний</Catalog>"
        files = {
            root: described("Configuration", "cfg", "Демо", "<Catalog>Тест</Catalog>" + registered + "<Subsystem>Верх</Subsystem>"),
            top: described("Subsystem", "top", "Верх", nested), DESCRIPTOR: text, MODULE: "// first",
        }
        cases = {
            "object": (root, registered, {"Catalogs/Лишний.xml": described("Catalog", "extra", "Лишний", "<Form>Своя</Form>"),
                                          "Catalogs/Лишний/Ext/ObjectModule.bsl": "// code",
                                          "Catalogs/Лишний/Forms/Своя.xml": described("Form", "own", "Своя"),
                                          "Catalogs/Лишний/Forms/Своя/Ext/Form.xml": "<Form/>"},
                       {"Catalog.Лишний": "extra", "Catalog.Лишний.ObjectModule": "extra.0", "Catalog.Лишний.Form.Своя": "own",
                        "Catalog.Лишний.Form.Своя.Form": "own.0"}, ["cfg:CatalogRef.Лишний", "Catalog.Лишний.Form.Своя", "style:Лишний"]),
            "form": (DESCRIPTOR, parts["Form"], {item + "Forms/Старая.xml": described("Form", "form", "Старая"),
                                                 item + "Forms/Старая/Ext/Form.xml": "<Form/>"},
                     {"Catalog.Тест.Form.Старая": "form", "Catalog.Тест.Form.Старая.Form": "form.0"}, ["Catalog.Тест.Form.Старая"]),
            "template": (DESCRIPTOR, parts["Template"], {item + "Templates/Старый.xml": described("Template", "text", "Старый"),
                                                         item + "Templates/Старый/Ext/Template.txt": "1"},
                         {"Catalog.Тест.Template.Старый": "text", "Catalog.Тест.Template.Старый.Template": "text.0"},
                         ["Catalog.Тест.Template.Старый"]),
            "command": (DESCRIPTOR, parts["Command"], {item + "Commands/Печать/Ext/CommandModule.bsl": "// code"},
                        {"Catalog.Тест.Command.Печать.CommandModule": "command.2"}, ["Catalog.Тест.Command.Печать"]),
            "nested": (top, nested, {"Subsystems/Верх/Subsystems/Сосед.xml": described("Subsystem", "nested", "Сосед")},
                       {"Subsystem.Верх.Subsystem.Сосед": "nested"}, ["Subsystem.Верх.Subsystem.Сосед"]),
        }
        for _, _, own, _, _ in cases.values():
            files |= own
        for rel, body in files.items():
            self.put(rel, body)
        rows = {"Configuration.Демо": "cfg", "Subsystem.Верх": "top"}
        for _, _, _, own, _ in cases.values():
            rows |= own
        child = '<Metadata name="Catalog.Тест.Command.Печать" id="command"/></Metadata>'
        index = VersionIndex(self.index_with(*((name, uid, 1) for name, uid in rows.items())).text.replace("</Metadata>", child, 1))
        return index, files, cases

    def test_deleted_with_its_registration(self):
        index, files, cases = self.deletion()
        previous = dict.fromkeys(files, "old")
        other = "Roles/Чтение/Ext/Rights.xml"
        for name, (owner, mark, own, rows, words) in cases.items():
            with self.subTest(name):
                current = {**{rel: "old" for rel in files if rel not in own}, owner: "new", other: "old"}
                before = {**previous, other: "old"}
                self.put(owner, files[owner].replace(mark, ""))
                # The same name of something else is not a mention.
                self.put(other, "<Rights><name>Лишний</name><name>Catalog.Тест.Form.СтараяДругая</name></Rights>")
                plan = index.plan(self.root, before, current)
                self.assertEqual(plan.files, [owner])
                left = index.text
                for row in rows:
                    left = re.sub(f'<Metadata name="{re.escape(row)}"[^>]*/>', "", left)
                if name == "command":
                    # Its module has gone, but the owner still lists the command.
                    with self.assertRaisesRegex(ValueError, "не подтвердила удаление"):
                        index.verify_partial(plan, VersionIndex(left))
                    left = left.replace('<Metadata name="Catalog.Тест.Command.Печать" id="command"/>', "")
                index.verify_partial(plan, VersionIndex(left))
                with self.assertRaisesRegex(ValueError, "не подтвердила удаление"):
                    index.verify_partial(plan, index)
                with self.assertRaisesRegex(ValueError, "другие объекты"):
                    index.verify_partial(plan, VersionIndex(left.replace(' id="different-id"', ' id="another"')))
                full = FullPlan("удалён файл " + min(own))
                # A full load tells about a forgotten reference, a partial one erases it in the base.
                for word in words:
                    self.put(other, f"<Rights><name>{word}</name></Rights>")
                    self.assertEqual(index.plan(self.root, before, current), full, word)
                # Another program has written the last word with the numbers of its letters.
                self.put(other, "<Rights><name>" + word.encode("ascii", "xmlcharrefreplace").decode() + "</name></Rights>")
                self.assertEqual(index.plan(self.root, before, current), full)
                self.put(other, "<Rights/>")
                # A file of the deleted part is still in the project, or it is still registered.
                stray = min(own).replace(".xml", "") + "/Ext/Help.xml" if "/Ext/" not in min(own) else min(own).replace("CommandModule.bsl", "Help.xml")
                self.assertEqual(index.plan(self.root, before, {**current, stray: "new"}), full)
                self.put(owner, files[owner])
                self.assertEqual(index.plan(self.root, before, current), full)
                self.assertEqual(index.plan(self.root, before, {**current, owner: "old"}), full)
        # Another name with the same UUID is not a deletion, with a new one it is.
        owner, mark, own, _, _ = cases["object"]
        current = {**{rel: "old" for rel in files if rel not in own}, owner: "new", "Catalogs/Иной.xml": "new"}
        self.put(owner, files[owner].replace(mark, "<Catalog>Иной</Catalog>"))
        text = files["Catalogs/Лишний.xml"].replace("Лишний", "Иной").replace("<Form>Своя</Form>", "")
        self.put("Catalogs/Иной.xml", text)
        self.assertEqual(index.plan(self.root, previous, current), FullPlan("удалён файл Catalogs/Лишний.xml"))
        self.put("Catalogs/Иной.xml", text.replace('"extra"', '"other"'))
        plan = index.plan(self.root, previous, current)
        self.assertEqual((plan.files, plan.deleted), (["Catalogs/Иной.xml", owner], {"Catalog.Лишний"}))

    def test_object_deleted_here_and_changed_in_the_base(self):
        root, extra = "Configuration.xml", "Catalogs/Лишний.xml"
        described = '<MetaDataObject><{0} uuid="{1}"><Properties><Name>{2}</Name></Properties><ChildObjects>{3}</ChildObjects></{0}></MetaDataObject>'
        without = described.format("Configuration", "cfg", "Демо", "<Catalog>Тест</Catalog>")
        project = {root: without.replace("</ChildObjects>", "<Catalog>Лишний</Catalog></ChildObjects>").encode(),
                   extra: described.format("Catalog", "extra", "Лишний", "").encode()}

        def edit():
            (self.root / extra).unlink()
            self.put(root, without)

        for engine, agent in (("ibcmd", None), ("designer", None), ("designer", SimpleNamespace(autonomous=False, label="Designer")),
                              ("ibcmd", SimpleNamespace(autonomous=True, label="ibsrv"))):
            with self.subTest(engine=engine, agent=agent):
                update, review = self.partial_review(engine, agent, {"Catalog.Лишний": "extra"}, project,
                                                     {extra: project[extra] + b" "}, edit)
                # The base is not touched before the answer.
                with closing(review):
                    self.assertIn(extra, {row["file"] for row in review.rows})
                    self.assertEqual(update.partial, {})
                update.accept_review(review, self.activity)
                update.prepare([("", self.root)], Path(self.enterContext(TemporaryDirectory())).resolve(), self.activity)
                self.assertEqual((update.partial[""].files, update.partial[""].deleted), ([root], {"Catalog.Лишний"}))

    def test_agent_index_confirms_new_parts(self):
        update = self.generation_fixture()
        module, record = self.with_command()
        self.put(module, "// new")
        self.assertIsNone(update.before(self.folder, update.base, self.activity))
        update.prepare([("", self.root)], self.folder, self.activity, folder=self.folder)
        self.assertEqual(update.partial[""].files, sorted([DESCRIPTOR, module]))
        original = update.state_file("").read_bytes()
        self.agent.generations[""] = "b" * 40
        answer = update.load_indexes[""] / "ConfigDumpInfo.xml"
        answer.write_text(self.index.text, "utf8")
        with self.assertRaisesRegex(ValueError, record):
            update.after(self.folder, update.base, self.activity)
        self.assertEqual(update.state_file("").read_bytes(), original)
        row = f'<Metadata name="{record}" id="command.2" configVersion="1"/></ConfigVersions>'
        answer.write_text(self.index.text.replace("</ConfigVersions>", row), "utf8")
        update.after(self.folder, update.base, self.activity)
        self.assertEqual(update.saved("")["generationId"], "b" * 40)

    def test_agent_index_confirms_new_modules(self):
        manager, record = "Catalogs/Тест/Ext/ManagerModule.bsl", "Catalog.Тест.ManagerModule"
        # Without the edited owner the files are chosen before the index of the base is read.
        for owner in ("", DESCRIPTOR):
            for text, lost in (("// new", True), ("", False)):
                with self.subTest(owner=owner, text=text):
                    self.put(DESCRIPTOR, XML)
                    (self.root / manager).unlink(missing_ok=True)
                    update = self.generation_fixture()
                    self.put(manager, text)
                    if owner:
                        self.put(owner, XML + "\n")
                    self.assertIsNone(update.before(self.folder, update.base, self.activity))
                    folder = Path(self.enterContext(TemporaryDirectory())).resolve()
                    update.prepare([("", self.root)], folder, self.activity, folder=self.folder)
                    self.assertEqual(update.partial[""].files, sorted(filter(None, [owner, manager])))
                    self.assertEqual(self.read_index.called, bool(owner))
                    self.agent.generations[""] = "b" * 40
                    answer = update.load_indexes[""] / "ConfigDumpInfo.xml"
                    answer.write_text(self.index.text, "utf8")
                    if lost:
                        with self.assertRaisesRegex(ValueError, manager):
                            update.after(self.folder, update.base, self.activity)
                        row = f'<Metadata name="{record}" id="object.3" configVersion="1"/></ConfigVersions>'
                        answer.write_text(self.index.text.replace("</ConfigVersions>", row), "utf8")
                    update.after(self.folder, update.base, self.activity)
                    self.assertEqual(update.saved("")["generationId"], "b" * 40)

    def test_configuration_properties(self):
        self.configure_source()
        previous = dict.fromkeys(["Configuration.xml", DESCRIPTOR, MODULE], "old")
        plan = self.index.plan(self.root, previous, {**previous, "Configuration.xml": "new"})
        self.assertEqual((plan.files, plan.existing), (["Configuration.xml"], {"cfg"}))
        self.index.verify_partial(plan, VersionIndex(self.index.text.replace('configVersion="01"', 'configVersion="02"')))
        text = (self.root / "Configuration.xml").read_text("utf-8")
        for before, after in [("cfg", "other"), ("Демо", "Другая"), ("<Catalog>Тест</Catalog>", "")]:
            self.put("Configuration.xml", text.replace(before, after))
            self.assertIsInstance(self.index.plan(self.root, previous, {**previous, "Configuration.xml": "new"}), FullPlan)
        # An object is new when the base does not have it, even if its file has been in the project for a long time.
        extra = "Catalogs/Второй.xml"
        self.put(extra, '<MetaDataObject><Catalog uuid="second"><Properties><Name>Второй</Name></Properties></Catalog></MetaDataObject>')
        self.put("Configuration.xml", text.replace("</ChildObjects>", "<Catalog>Второй</Catalog></ChildObjects>"))
        current = {**previous, "Configuration.xml": "new", extra: "file"}
        self.assertEqual(self.index.plan(self.root, previous, current).files, [extra, "Configuration.xml"])
        self.assertIsInstance(self.index.plan(self.root, {**previous, extra: "file"}, current), FullPlan)

    def test_long_list_of_files_limits_only_the_command_line(self):
        rels = [f"CommonModules/Модуль{number:04}/Ext/Module.bsl" for number in range(700)]
        previous = {**dict.fromkeys(rels, "old"), **{rel.replace("/Ext/Module.bsl", ".xml"): "same" for rel in rels}}
        current = {**previous, **dict.fromkeys(rels, "new")}
        index = self.index_with(*((f"CommonModule.Модуль{number:04}.Module", f"m{number}", 1) for number in range(700)))
        for plan in (index.plan(self.root, previous, current), module_plan(previous, current)):
            self.assertEqual(plan.files, rels)
            self.assertIn("24 000", command_line_plan(plan).reason)
        few = index.plan(self.root, previous, {**previous, rels[0]: "new"})
        self.assertIs(command_line_plan(few), few)
        for rel in rels:
            self.put(rel, "// new")
        first, _ = self.prepare("auto", "ibcmd")
        self.index = index
        first.record("", index, {**first.inputs[""], **dict.fromkeys(rels, "old")})
        for engine, partial in (("designer", True), ("ibcmd", False)):
            (self.folder / "project-0.zip").unlink()
            update, _ = self.prepare("auto", engine)
            self.assertEqual("" in update.partial, partial, engine)

    def test_version_check(self):
        next_index = VersionIndex(INDEX.replace("v2", "v3"))
        self.assertEqual(self.index.differences(next_index), {"different-id"})
        self.index.verify_partial(self.index.partial(self.root, {MODULE: "old"}, {MODULE: "new"}), next_index)
        with self.assertRaises(ValueError):
            self.index.verify_partial(self.index.partial(self.root, {DESCRIPTOR: "old"}, {DESCRIPTOR: "new"}), next_index)
        with self.assertRaises(ValueError):
            VersionIndex(INDEX.replace("different-id", "object"))

    def test_partial_package_keeps_dependencies_out_of_the_change_list(self):
        template = "Catalogs/Тест/Templates/Печать.xml"
        form = "Catalogs/Тест/Forms/Элемент.xml"
        layout = "Catalogs/Тест/Forms/Элемент/Ext/Form.xml"
        extra = "Catalogs/Тест/Templates/Лишний.xml"
        owner = XML.replace("</ChildObjects>", "<Form>Элемент</Form><Template>Печать</Template></ChildObjects>")
        for rel, body in [(DESCRIPTOR, owner), (template, "<Template/>"), (form, "<Form/>"),
                          (layout, "<Form/>"), (extra, "<Template/>")]:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(body, encoding="utf-8")
        hashes = {rel: sha256((self.root / rel).read_bytes()).hexdigest()
                  for rel in (DESCRIPTOR, template, form, layout, extra, MODULE)}
        self.index = self.index_with(("Catalog.Тест.Form.Элемент", "form", 1), ("Catalog.Тест.Template.Печать", "template", 1))
        single = self.index.partial(self.root, {**hashes, DESCRIPTOR: "old"}, hashes)
        self.assertEqual(single.files, [DESCRIPTOR])
        self.assertFalse(single.dependencies)
        module_only = self.index.partial(self.root, {**hashes, MODULE: "old"}, hashes)
        self.assertEqual(module_only.files, [MODULE])
        self.assertFalse(module_only.dependencies)
        config = '<Metadata name="Configuration.Демо" id="cfg" configVersion="01"/>'
        before = VersionIndex(self.index.text.replace("</ConfigVersions>", config + "</ConfigVersions>"))
        extra_object = "Catalogs/Второй.xml"
        (self.root / extra_object).write_text(XML.replace("Тест", "Второй").replace("object", "new")
                                             .replace("child", "second"), encoding="utf-8")
        (self.root / "Configuration.xml").write_text(
            '<MetaDataObject><Configuration uuid="cfg"><Properties><Name>Демо</Name></Properties>'
            '<ChildObjects><Catalog>Тест</Catalog><Catalog>Второй</Catalog></ChildObjects></Configuration>'
            '</MetaDataObject>', encoding="utf-8")
        previous = {**hashes, DESCRIPTOR: "old", "Configuration.xml": "old"}
        for rel in ["Configuration.xml", extra_object]:
            hashes[rel] = sha256((self.root / rel).read_bytes()).hexdigest()
        plan = before.partial(self.root, previous, hashes)
        self.assertEqual(plan.dependencies, {template, form})
        expected = {DESCRIPTOR, template, form, "Configuration.xml", extra_object}
        for mode in ("agent", "designer", "ibcmd"):
            archive = self.folder / (mode + ".zip")
            steps = zip_steps(self.root, "Добавка", "Добавка", plan, hashes, mode == "ibcmd",
                              archive, self.activity, agent=mode == "agent")
            if mode == "agent":
                stage = archive.with_suffix("")
                self.assertEqual({p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}, expected)
            else:
                with ZipFile(archive) as z:
                    self.assertCountEqual(z.namelist(), expected)
            flags = steps[0][1]
            listing = ([arg for arg in flags if arg.endswith(".xml")] if mode == "ibcmd"
                       else archive.with_suffix(".txt").read_text("utf-8-sig").splitlines())
            self.assertCountEqual(listing, [DESCRIPTOR, "Configuration.xml", extra_object])
        with self.assertRaisesRegex(ValueError, "Печать.xml"):
            zip_steps(self.root, "", "cf", plan, {k: v for k, v in hashes.items() if k != template},
                      False, self.folder / "missing.zip", self.activity)
        (self.root / template).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Печать.xml"):
            zip_steps(self.root, "", "cf", plan, hashes, False, self.folder / "stale.zip", self.activity)

    def test_template_on_existing_processor(self):
        owner = "DataProcessors/Обработка.xml"
        prefix = owner[:-4] + "/Templates/Печать"
        descriptor = prefix + ".xml"
        body = prefix + "/Ext/Template.xml"
        (self.root / body).parent.mkdir(parents=True)
        (self.root / body).write_bytes(b"<document/>")
        description = ('<MetaDataObject><Template uuid="print"><Properties><Name>Печать</Name>'
                       '<TemplateType>SpreadsheetDocument</TemplateType></Properties></Template></MetaDataObject>')
        (self.root / descriptor).write_text(description, "utf-8")
        processor = ('<MetaDataObject><DataProcessor uuid="processor"><Properties><Name>Обработка</Name>'
                     '</Properties><ChildObjects><Template>Печать</Template></ChildObjects>'
                     '</DataProcessor></MetaDataObject>')
        (self.root / owner).write_text(processor, "utf-8")
        row = '<Metadata name="DataProcessor.Обработка" id="processor" configVersion="1"/>'
        before = VersionIndex(INDEX.replace("</ConfigVersions>", row + "</ConfigVersions>"))
        previous = {owner: "old", MODULE: "same", "Configuration.xml": "same"}
        current = {**previous, owner: "new", descriptor: "new", body: "new"}
        plan = before.plan(self.root, previous, current)
        self.assertEqual(set(plan.files), {owner, descriptor, body})
        self.assertFalse(plan.dependencies)
        self.assertEqual(plan.added, {"print": "DataProcessor.Обработка.Template.Печать"})
        delta = """<Metadata name="DataProcessor.Обработка.Template.Печать" id="print" configVersion="2"/>
        <Metadata name="DataProcessor.Обработка.Template.Печать.Template" id="content" configVersion="3"/>"""
        after = VersionIndex(before.text.replace("</ConfigVersions>", delta + "</ConfigVersions>"))
        before.verify_partial(plan, after)
        for rel in (descriptor, body):
            edited = after.plan(self.root, current, {**current, rel: "edited"})
            self.assertEqual(set(edited.files), {descriptor, body})
            self.assertFalse(edited.dependencies)
            after.verify_partial(edited, VersionIndex(after.text.replace('configVersion="3"', 'configVersion="4"')))
            with self.assertRaises(ValueError):
                after.verify_partial(edited, VersionIndex(after.text.replace("v2", "v3")))
        mixed = after.plan(self.root, current, {**current, body: "edited", MODULE: "edited"})
        self.assertEqual(set(mixed.files), {descriptor, body, MODULE})
        self.assertIsNone(before.partial(self.root, previous, {**current, owner: "old"}))
        self.assertIsNone(before.partial(self.root, previous, {k: v for k, v in current.items() if k != body}))
        (self.root / descriptor).write_text(description.replace('"print"', '"object"'), "utf-8")
        self.assertIsNone(before.partial(self.root, previous, current))
        self.assertIsNone(after.partial(self.root, current, {**current, body: "edited"}))
        (self.root / descriptor).write_text(description, "utf-8")
        (self.root / owner).write_text(processor.replace("<Template>Печать</Template>", ""), "utf-8")
        self.assertIsNone(before.partial(self.root, previous, current))

    def test_new_form_on_existing_owner(self):
        path = "Catalogs/Тест/Forms/Карточка"
        layout = path + "/Ext/Form.xml"
        (self.root / layout).parent.mkdir(parents=True)
        (self.root / layout).write_text("<Form/>")
        descriptor = '<MetaDataObject><Form uuid="extra"><Properties><Name>Карточка</Name></Properties></Form></MetaDataObject>'
        (self.root / (path + ".xml")).write_text(descriptor, encoding="utf-8")
        previous = {DESCRIPTOR: "old", MODULE: "same"}
        current = {**previous, DESCRIPTOR: "new", path + ".xml": "new", layout: "new"}
        self.assertIsNone(self.index.partial(self.root, previous, current))
        owner = XML.replace("</ChildObjects>", "<Form>Карточка</Form></ChildObjects>")
        (self.root / DESCRIPTOR).write_text(owner, encoding="utf-8")
        plan = self.index.partial(self.root, previous, current)
        self.assertEqual(set(plan.files), {DESCRIPTOR, path + ".xml", layout})
        self.assertFalse(plan.dependencies)
        self.assertEqual(plan.added, {"extra": "Catalog.Тест.Form.Карточка"})
        picture = path + "/Ext/Form/Items/Picture.png"
        with_picture = self.index.plan(self.root, previous, {**current, picture: "new"})
        self.assertEqual(with_picture.files, plan.files)
        self.assertEqual(with_picture.dependencies, {picture})
        delta = """<Metadata name="Catalog.Тест.Form.Карточка" id="extra" configVersion="01"/>
        <Metadata name="Catalog.Тест.Form.Карточка.Form" id="extra.0" configVersion="02"/>"""
        after = VersionIndex(INDEX.replace("</ConfigVersions>", delta + "</ConfigVersions>"))
        self.index.verify_partial(plan, after)
        module = path + "/Ext/Form/Module.bsl"
        edited = after.partial(self.root, current, {**current, module: "new"})
        self.assertEqual(set(edited.files), {path + ".xml", layout, module})
        after.verify_partial(edited, VersionIndex(after.text.replace('configVersion="02"', 'configVersion="03"')))

    def test_picture_alone_loads_its_form(self):
        for name, prefix, kind in (("CommonForm.F", "CommonForms/F", "CommonForm"),
                                   ("Catalog.Тест.Form.F", "Catalogs/Тест/Forms/F", "Form")):
            entries = (f'<Metadata name="{name}" id="form" configVersion="v1"/>'
                       f'<Metadata name="{name}.Form" id="layout" configVersion="v1"/>')
            index = VersionIndex(INDEX.replace("</ConfigVersions>", entries + "</ConfigVersions>"))
            descriptor = prefix + ".xml"
            layout = prefix + "/Ext/Form.xml"
            (self.root / descriptor).parent.mkdir(parents=True, exist_ok=True)
            (self.root / descriptor).write_text(
                f'<Object><{kind} uuid="form"><Properties><Name>F</Name></Properties></{kind}></Object>', "utf8")
            folder = layout[:-4] + "/Items/"
            command, header = folder + "Picture.png", folder + "Код/HeaderPicture.png"
            common = dict.fromkeys([descriptor, layout, header, folder + "Thumbs.db"], "same")
            for old, new in (({}, {command: "new"}), ({command: "old"}, {}), ({command: "old"}, {command: "new"})):
                with self.subTest(name=name, old=old, new=new):
                    plan = index.plan(self.root, common | old, common | new)
                    self.assertEqual(set(plan.files), {descriptor, layout})
                    self.assertEqual(plan.dependencies, {header} | new.keys())
                    self.assertEqual(plan.existing, {"form", "layout"})

    def test_check_modules_uses_designer(self):
        from platform1c import command_connection
        body = dict(command="checkModules")
        base = dict(kind="file", name="Test", folder=str(self.root), useStandalone=True)
        self.assertFalse(command_connection(base, body).get("useStandalone"))
        self.assertTrue(base["useStandalone"])
        (_, flags), = batch(self.app, self.projects, body)
        self.assertEqual(flags[0], "/CheckModules")
        self.assertTrue({"-ThinClient", "-WebClient", "-Server", "-ExternalConnection"} <= set(flags))

    def test_read_only_scope_and_confirmation(self):
        self.app["updates"] = []
        body = dict(command="update", syncMode="compare")
        self.assertEqual(batch(self.app, self.projects, body), [("", self.root)])
        for mode in ["full", "auto", "unsupported"]:
            with self.assertRaises(ValueError):
                batch(self.app, self.projects, dict(body, syncMode=mode))
        with self.assertRaises(ValueError):
            batch(self.app, self.projects, dict(body, command="restore"))
