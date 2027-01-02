"""Synthetic help data. No platform or analyzer installation required."""
from hashlib import sha256
import json
import multiprocessing
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

IDE = Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
import bsl_corpus as corpus
from bsl_documents import unchecked_names
from bsl_install import VERSION as ANALYZER_VERSION
from bsl_members import complete, surface_hash
from storage import workspace_scope

FORM = "ClientApplicationForm"
VERSION = "8.5.1.100"
TABLE = json.loads((IDE / "bsl_members.json").read_bytes())
EXPECTED = {
    FORM: dict(methods=[dict(name="Проба", english_name="Probe", parameters=[])],
               properties=[dict(name="Знак", english_name="Mark"), dict(name="Знак", english_name="OtherMark")],
               sha256=surface_hash(dict(methods=["Probe", "GetConversationAsync"],
                                        properties=["Mark", "OtherMark", "WindowOpeningMode", "FormWindowOpeningMode"]))),
    "Вещь": dict(properties=[dict(name="Поле", english_name="Field")],
                 sha256=surface_hash(dict(properties=["Field"]))),
}


def add_processor(data):
    owner = "Processor.&lt;Name&gt;"
    data["types"].append(dict(name="ОбработкаОбъект.&lt;Имя&gt;", english_name=owner))
    for i, name in enumerate(("Metadata", "GetTemplate", "CheckFilling", "GetForm"), 8):
        data["methods"].append(dict(id=i, type_name=owner, name=name, english_name=name))
    data["properties"].append(dict(id=43, type_name=owner, name="ЭтотОбъект", english_name="ThisObject"))


def fixture():
    return dict(types=[dict(name="Пример", english_name=FORM),
                       dict(name="Вещь.&lt;Имя&gt;", english_name="Thing.&lt;Name&gt;")],
                methods=[dict(id=7, type_name="Unknown", name="Чужой", english_name="Elsewhere")],
                properties=[dict(id=42, type_name=FORM, name="Знак", english_name="Mark", documentation="sample")],
                global_functions=[])


def package(folder, raw, version):
    folder.mkdir(parents=True)
    (folder / corpus.DATA).write_bytes(raw)
    info = dict(schema_version=1, platform_version=version, sha256=sha256(raw).hexdigest(),
                corpus_id="test", extractor_version="test")
    (folder / "manifest.json").write_text(json.dumps(info), encoding="ascii")


def prepare(local, executable=None, preparing=lambda: None):
    with workspace_scope(SimpleNamespace(runtime=local.parent)):
        return corpus.prepare(local, "0.4.11", executable, threading.Event(), lambda: None, preparing)


def concurrent_start(local, rendezvous, result):
    rendezvous.wait(timeout=20)
    built = []
    ready = prepare(local, preparing=lambda: built.append(True))
    with ready.lease:
        result.put((ready.folder, bool(built), (ready.folder / corpus.DATA).read_bytes()))


def hold_package(local, active, release):
    with prepare(local).lease:
        active.set()
        if not release.wait(40):
            raise TimeoutError


class Members(unittest.TestCase):
    def test_different_gaps_and_no_changes(self):
        for version, present in (("8.3.27", "Mark"), ("8.5.1", "OtherMark")):
            with self.subTest(version):
                data = fixture()
                original = data["properties"][0]
                original["english_name"] = present
                if version == "8.5.1":
                    data["methods"].append(dict(id=8, type_name=FORM, name="Проба", english_name="PROBE"))
                self.assertEqual(complete(data, EXPECTED), (True, []))
                self.assertEqual([m["id"] for m in data["methods"]], [7, 8])
                self.assertEqual(data["methods"][1]["english_name"].lower(), "probe")
                first, second, third = data["properties"]
                self.assertEqual((first["english_name"], first["documentation"]), (present, "sample"))
                self.assertEqual({first["english_name"], second["english_name"]}, {"Mark", "OtherMark"})
                self.assertEqual(second["id"], 43)
                self.assertEqual(second["documentation"], "sample")
                self.assertEqual(third, dict(id=44, name="Поле", english_name="Field", type_name="Thing.&lt;Name&gt;"))
                before = json.dumps(data)
                self.assertEqual(complete(data, EXPECTED), (False, []))
                self.assertEqual(json.dumps(data), before)

    def test_extra_member_remains(self):
        data = fixture()
        data["methods"][0]["type_name"] = FORM
        self.assertEqual(complete(data, EXPECTED), (True, [FORM]))
        self.assertEqual(data["methods"][0]["english_name"], "Elsewhere")

        self.assertEqual(len(data["methods"]), 1)
        self.assertEqual([r["english_name"] for r in data["properties"]], ["Mark", "Field"])

    def test_pinned_names_and_overlay(self):
        self.assertEqual(corpus.MEMBERS_VERSION, ANALYZER_VERSION)
        self.assertEqual(len(TABLE), 87)
        rows = [r for spec in TABLE.values() for section in ("methods", "properties") for r in spec.get(section, [])]
        self.assertEqual(len(rows), 28)
        for spec in TABLE.values():
            self.assertRegex(spec["sha256"], "^[0-9a-f]{64}$")
            self.assertLessEqual(spec.keys(), {"sha256", "methods", "properties"})
        for row in rows:
            self.assertLessEqual(row.keys(), {"name", "english_name", "parameters"})
            for param in row.get("parameters", ()):
                self.assertEqual(param.keys(), {"name", "is_optional"})
        data = fixture()
        add_processor(data)
        data["properties"][0].update(name="ОписаниеОповещенияОЗакрытии", english_name="CallbackDescriptionOnClose",
                                     property_types=["Type"], context={"server": True})
        # A small attestation with the real additions and implicit overlays.
        props = [m["english_name"] for m in TABLE[FORM]["properties"]]
        digest = surface_hash(dict(methods=["GetConversationAsync"], properties=props + [
            "FormWindowOpeningMode", "WindowOpeningMode", "CallbackDescriptionOnClose"]))
        specs = {FORM: dict(TABLE[FORM], sha256=digest), "ОбработкаОбъект": TABLE["ОбработкаОбъект"]}
        self.assertEqual(complete(data, specs), (True, []))
        props = [m["english_name"] for m in data["properties"] if m["type_name"] == FORM]
        self.assertEqual(props.count("CallbackDescriptionOnClose"), 1)
        self.assertIn("OnCloseNotifyDescription", props)
        self.assertIn("AttributeName", props)
        self.assertNotIn("WindowOpeningMode", props)
        self.assertNotIn("FormWindowOpeningMode", props)
        self.assertNotIn("GetConversationAsync", [m["english_name"] for m in data["methods"]])
        alias, = [r for r in data["properties"] if r["english_name"] == "OnCloseNotifyDescription"]
        self.assertEqual(alias, dict(data["properties"][0], english_name="OnCloseNotifyDescription", id=alias["id"]))
        self.assertNotEqual(alias["id"], data["properties"][0]["id"])
        self.assertIn("TabularSectionName", [m["english_name"] for m in data["properties"]
                                             if m["type_name"] == "Processor.&lt;Name&gt;"])

    def test_hash_of_unmodified_type(self):
        names = ["Open", "Read", "Close", "ReadLine"]
        self.assertEqual(TABLE["TextReader"], dict(sha256=surface_hash(dict(methods=names))))

    def test_predefined_item_requires_one_argument(self):
        owner = "СправочникМенеджер"
        data = fixture()
        data["types"].append(dict(name=owner + ".<Имя>", english_name="CatalogManager.<Name>"))
        names = ("CreateFolder CreateItem EmptyRef FindByAttribute FindByCode FindByDescription GetChoiceData "
                 "GetChoiceForm GetFolderChoiceForm GetForm GetListForm GetNewFolderForm GetNewItemForm "
                 "GetPredefinedDataInitialization GetPredefinedDataUpdate GetRef GetTemplate Select SelectByRefs "
                 "SelectHierarchically SetPredefinedDataInitialization SetPredefinedDataUpdate")
        for i, name in enumerate(names.split(), 8):
            data["methods"].append(dict(id=i, name=name, english_name=name, type_name="CatalogManager.<Name>"))
        self.assertEqual(complete(data, {owner: TABLE[owner]}), (True, []))
        method = data["methods"][-1]
        self.assertEqual(method["name"], "ПолучитьИмяПредопределенного")
        required = [dict(name="Ссылка", is_optional=False)]
        self.assertEqual(method["parameters"], required)
        for kind in ("ПланВидовХарактеристик", "ПланСчетов", "ПланВидовРасчета"):
            other, = TABLE[kind + "Менеджер"]["methods"]
            self.assertEqual(other["parameters"], required)
        optional, = TABLE["Client application form extension for reports"]["methods"]
        self.assertEqual(optional["parameters"], [dict(name="Область", is_optional=True)])

    def test_unknown_gap_duplicate_or_wrong_kind_leaves_type_intact(self):
        for change in ("missing", "duplicate", "alias", "kind", "ambiguous"):
            with self.subTest(change):
                data = fixture()
                add_processor(data)
                if change == "missing":
                    data["methods"].pop()
                elif change == "duplicate":
                    data["methods"].append(dict(data["methods"][-1], id=12))
                elif change == "alias":
                    data["methods"][-1]["name"] = "Metadata"
                elif change == "kind":
                    data["properties"].append(data["methods"].pop())
                else:
                    data["types"].append(dict(name="ОбработкаОбъект.<Другой>", english_name="Other.<Name>"))
                before = json.dumps(data)
                owner = "ОбработкаОбъект"
                self.assertEqual(complete(data, {owner: TABLE[owner]}), (False, [owner]))
                self.assertEqual(json.dumps(data), before)


class HelpCache(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.local = self.root / "Область проекта/.metadata/BetterTools/platform-help"
        self.profile = self.root / "Профиль IDE"
        (self.profile / "one-c").mkdir(parents=True)
        self.platform = self.root / "Программа 1" / VERSION / "bin"
        self.platform.mkdir(parents=True)
        for name in ("shcntx", "shlang"):
            (self.platform / (name + "_ru.hbk")).write_bytes(b"fixture")
        self.enterContext(patch.dict(os.environ, BSL_PLATFORM_PATH=str(self.platform),
                                     ZCODE_DATA_BASE_DIR=str(self.profile)))
        data = fixture()
        data["properties"][0]["english_name"] = "CallbackDescriptionOnClose"
        add_processor(data)
        self.raw = json.dumps(data).encode()
        self.calls = []

    def start(self, cli="cli"):
        result = prepare(self.local, cli)
        self.addCleanup(result.lease.close)
        return result

    def cached(self):
        source = self.local / "auto" / ("a" * 64)
        package(source, self.raw, VERSION)
        value = sha256(b"fixture").hexdigest()
        (source / "source.json").write_text(json.dumps(dict(shcntx_sha256=value, shlang_sha256=value)))
        (source.parent / "current").write_text(source.name)
        return source

    def cli(self):
        run = corpus.run

        def invoke(args, stopped):
            if args[1] == "-I":
                return run(args, stopped)
            self.assertEqual(args[1:3], ["platform-help", "package"])
            option, path = args[3:5]
            self.calls.append(option)
            if option == "--hbk-dir":
                self.assertEqual(path, self.platform)
            else:
                self.assertEqual(option, "--corpus")
            package(args[args.index("-o") + 1], self.raw if option == "--hbk-dir" else path.read_bytes(), args[-1])

        self.enterContext(patch.object(corpus, "run", invoke))

    def test_target_is_checked_under_the_lock(self):
        self.cached()
        acquire, checked, locked, seen = corpus.acquire, corpus.checked, [], []

        def lock(*args):
            result = acquire(*args)
            locked.append(result)
            return result

        def check(path):
            if path.name == corpus.CORRECTION:
                seen.append(bool(locked))
            return checked(path)

        with patch.object(corpus, "acquire", lock), patch.object(corpus, "checked", check):
            self.start(None)
        self.assertTrue(seen and all(seen))

    def test_two_processes_one_publication(self):
        source = self.cached()
        context = multiprocessing.get_context("spawn")
        queue, rendezvous = context.Queue(), context.Barrier(2)
        self.addCleanup(queue.close)
        workers = [context.Process(target=concurrent_start, args=(self.local, rendezvous, queue)) for _ in range(2)]
        for worker in workers:
            worker.start()
        try:
            first, second = [queue.get(timeout=40) for _ in workers]
            for worker in workers:
                worker.join(20)
                self.assertEqual(worker.exitcode, 0)
        finally:
            for worker in workers:
                if worker.is_alive():
                    worker.terminate()
                    worker.join()
        self.assertNotEqual(first[1], second[1])
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[2], second[2])
        self.assertIn("TabularSectionName", first[2].decode())
        self.assertNotIn("OnCloseNotifyDescription", first[2].decode())
        self.assertEqual((source / corpus.DATA).read_bytes(), self.raw)

    def test_cache_hit_version_changes_and_damage(self):
        source = self.cached()
        self.cli()
        initial = self.start()
        self.assertEqual(self.calls, ["--corpus"])
        self.assertNotIn("ОбработкаОбъект", initial.incomplete)
        self.assertIn(FORM, initial.incomplete)
        self.assertTrue(initial.folder.is_relative_to(self.profile))
        with patch.object(corpus, "run", side_effect=AssertionError), patch.object(
                corpus, "base_package", side_effect=AssertionError):
            cached = self.start()
            self.assertEqual(cached, initial)
            cached.lease.close()
        with patch.object(corpus, "CORRECTION", "names-3"):
            self.assertNotEqual(self.start().folder, initial.folder)
        initial.lease.close()
        (source / corpus.DATA).write_bytes(b"bad")
        (initial.folder / corpus.DATA).write_bytes(b"bad")
        repaired = self.start()
        self.assertEqual(self.calls[-2:], ["--hbk-dir", "--corpus"])
        self.assertEqual(repaired.folder, initial.folder)
        self.assertIn("AttributeName", (repaired.folder / corpus.DATA).read_text("utf8"))
        (self.platform / "shcntx_ru.hbk").write_bytes(b"changed")
        self.assertNotEqual(self.start().folder, initial.folder)
        self.assertIsNone(corpus.prepare(self.local, "0.5.0", "cli", threading.Event(), None, None))

    def test_minimum_and_incomplete_help_warn(self):
        self.cli()
        server = SimpleNamespace(dump=SimpleNamespace(external=None))
        for version in ("8.3.26.9999", "8.3.27"):
            self.platform = self.root / version
            self.platform.mkdir()
            for name in ("shcntx", "shlang"):
                (self.platform / (name + "_ru.hbk")).write_bytes(b"fixture")
            with patch.dict(os.environ, BSL_PLATFORM_PATH=str(self.platform)):
                server.corpus = prepare(self.local, "cli")
            server.platform = dict(source="installed", version=version)
            if version == "8.3.26.9999":
                self.assertIsNone(server.corpus)
                self.assertEqual(self.calls, [])
            else:
                self.addCleanup(server.corpus.lease.close)
                self.assertEqual(server.corpus.version, version)
            self.assertTrue(unchecked_names(server, "CommonForms/A/Ext/Form/Module.bsl"))
            self.assertEqual(unchecked_names(server, "DataProcessors/A/Ext/ObjectModule.bsl"), not server.corpus)

    def test_same_size_and_mtime_damage_uses_auto_if_rebuild_fails(self):
        source = self.cached()
        self.cli()
        first = self.start()
        first.lease.close()
        path = first.folder / corpus.DATA
        stamp = path.stat()
        raw = path.read_bytes()
        path.write_bytes(b"!" + raw[1:])
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        server = Mock(provider="upstream", corpus=None, callers=SimpleNamespace(stopped=threading.Event()))
        server._own_settings.return_value = None
        with workspace_scope(SimpleNamespace(runtime=self.local.parent)), \
                patch.object(corpus, "run", side_effect=OSError("full")) as run:
            corpus.initialize(server, "cli", self.local, ANALYZER_VERSION)
        run.assert_called_once()
        server._initialize.assert_called_once_with("cli")
        self.assertIsNone(server.corpus)
        self.assertEqual(server.help_dir, self.local)
        self.assertEqual((source / corpus.DATA).read_bytes(), self.raw)
        self.assertEqual(self.start().folder, first.folder)
        self.assertEqual(path.read_bytes(), raw)

    def test_unreadable_record_is_rebuilt_and_stages_removed(self):
        self.cli()
        first = self.start()
        first.lease.close()
        raw = (first.folder / corpus.DATA).read_bytes()
        record = first.folder / "ready"
        for damage in (lambda: record.write_bytes(b""), lambda: record.rename(self.root / "moved")):
            with self.subTest(damage):
                stage = first.folder.parent / ("stage-" + "b" * 32)
                (stage / "old").mkdir(parents=True)
                (stage / "old" / corpus.DATA).write_bytes(raw)
                damage()
                again = self.start()
                again.lease.close()
                self.assertEqual(again.folder, first.folder)
                self.assertEqual((again.folder / corpus.DATA).read_bytes(), raw)
                self.assertFalse(stage.exists())

    def test_damaged_package_with_user_files_stays(self):
        self.cli()
        first = self.start()
        first.lease.close()
        (first.folder / "ready").write_bytes(b"")
        extra = first.folder / "other"
        extra.write_bytes(b"user")
        self.assertIsNone(prepare(self.local))
        self.assertEqual(extra.read_bytes(), b"user")

    def test_prune_skips_another_ide_and_unowned_files(self):
        source = self.cached()
        old = self.start(None)
        old.lease.close()
        foreign = old.folder.parent / "names-99"
        foreign.mkdir()
        (foreign / "ready").write_bytes((old.folder / "ready").read_bytes())
        (foreign / corpus.DATA).write_bytes(b"user")
        context = multiprocessing.get_context("spawn")
        active, release = context.Event(), context.Event()
        worker = context.Process(target=hold_package, args=(self.local, active, release))
        worker.start()
        try:
            self.assertTrue(active.wait(40))
            with patch.object(corpus, "CORRECTION", "names-3"):
                new = self.start(None)
            self.assertTrue((old.folder / corpus.DATA).is_file())
        finally:
            release.set()
            worker.join(45)
        self.assertEqual(worker.exitcode, 0)
        with patch.object(corpus, "CORRECTION", "names-3"):
            self.assertEqual(self.start(None), new)
        self.assertFalse(old.folder.exists())
        self.assertEqual((foreign / corpus.DATA).read_bytes(), b"user")
        self.assertEqual((source / corpus.DATA).read_bytes(), self.raw)

    def test_prune_on_archive_and_analyzer_change(self):
        self.cli()
        first = self.start()
        first.lease.close()
        (self.platform / "shcntx_ru.hbk").write_bytes(b"updated")
        second = self.start()
        self.assertNotEqual(first.folder.parent, second.folder.parent)
        self.assertFalse(first.folder.exists())
        second.lease.close()
        (second.folder / ("use-" + "a" * 32)).touch()  # Crashed reader.
        with patch.object(corpus, "MEMBERS_VERSION", "0.5.0"):
            self.assertIsNone(prepare(self.local))
        self.assertFalse(second.folder.exists())

    def test_prune_skips_unknown_content_and_links(self):
        self.cli()
        first = self.start()
        first.lease.close()
        extra = first.folder / "other"
        extra.write_bytes(b"user")
        corpus.prune(None)
        self.assertEqual(extra.read_bytes(), b"user")
        extra.rename(self.root / "other")
        link = self.root / "another"
        link.hardlink_to(first.folder / corpus.DATA)
        corpus.prune(None)
        self.assertTrue(link.samefile(first.folder / corpus.DATA))
        self.assertIsNone(corpus.ready(first.folder, "8.3.27"))

    def test_windows_staging_and_busy_rename(self):
        self.cli()
        modes, moves = [], []
        mkdir = Path.mkdir

        def create(path, mode=0o777, **kwargs):
            if path.name.startswith("stage-"):
                modes.append(mode)
            return mkdir(path, mode, **kwargs)

        def move(source, target):
            moves.append(target)
            if len(moves) == 1:
                error = PermissionError()
                error.winerror = 32
                raise error
            return os.replace(source, target)

        windows = SimpleNamespace(name="nt", replace=move)
        publish = corpus._publish_write

        def publish_windows(source, target):
            with patch("storage.os", windows), patch("storage.time.sleep") as pause:
                publish(source, target)
                pause.assert_called_once_with(0.01)

        with patch.object(corpus, "os", windows), patch.object(Path, "mkdir", create), \
                patch.object(corpus, "_publish_write", publish_windows):
            result = self.start()
        self.assertEqual(modes, [0o777])
        self.assertEqual(moves, [result.folder, result.folder])
        self.assertFalse(list(self.profile.rglob("stage-*")))

    def test_cold_start_and_open_target(self):
        self.cli()
        ready = self.start()
        self.assertEqual(self.calls, ["--hbk-dir", "--corpus"])
        if os.name != "nt":
            self.assertEqual((ready.folder / corpus.DATA).stat().st_mode & 0o077, 0)
        with (ready.folder / corpus.DATA).open("rb") as reader:
            self.assertEqual(self.start(None), ready)
            self.assertEqual(sha256(reader.read()).hexdigest(), corpus.manifest(ready.folder, VERSION)["sha256"])

    def test_module_can_extract_with_installed_cli(self):
        self.cli()
        install = Mock(path="cli")
        with workspace_scope(SimpleNamespace(runtime=self.local.parent)):
            ready = corpus.prepare(self.local, "0.4.11", None, threading.Event(), Mock(), Mock(), install=install)
        self.addCleanup(ready.lease.close)
        install.installed.assert_called_once()
        self.assertEqual(ready.version, VERSION)
        self.assertEqual(self.calls, ["--hbk-dir", "--corpus"])

    def test_long_paths_and_platform_switch(self):
        self.cli()
        first = self.start()
        self.profile = self.profile / ("Справка " * 12 + "1") / ("Справка " * 12 + "2")
        (self.profile / "one-c").mkdir(parents=True)
        self.platform = self.root / "8.3.27.200"
        self.platform.mkdir()
        for name in ("shcntx", "shlang"):
            (self.platform / (name + "_ru.hbk")).write_bytes(b"fixture")
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.profile), BSL_PLATFORM_PATH=str(self.platform)):
            other = self.start()
        self.assertGreater(len(str(other.folder / corpus.DATA)), 260)
        self.assertEqual(other.version, "8.3.27.200")
        self.assertEqual(self.start(None), first)

    def test_no_half_package_on_failure(self):
        source = self.cached()
        with patch.object(corpus, "run", side_effect=OSError("full")), self.assertRaises(OSError):
            self.start()
        self.assertFalse(list(self.profile.rglob(corpus.DATA)))
        self.assertFalse(list(self.profile.rglob("stage-*")))
        self.assertEqual((source / corpus.DATA).read_bytes(), self.raw)


class Warning(unittest.TestCase):
    def test_unknown_source(self):
        server = SimpleNamespace(dump=SimpleNamespace(external=None), platform=dict(version="8.3.25"))
        self.assertFalse(unchecked_names(server, "CommonForms/A/Ext/Form/Module.bsl"))

    def test_only_affected_modules(self):
        server = SimpleNamespace(platform=dict(source="installed"), dump=SimpleNamespace(external=None), corpus=None)
        for rel in ("Catalogs/A/Ext/ManagerModule.bsl", "Constants/A/Ext/ValueManagerModule.bsl",
                    "Reports/R/Ext/ObjectModule.bsl", "DataProcessors/P/Ext/ObjectModule.bsl",
                    "CommonForms/A/Ext/Form/Module.bsl"):
            self.assertTrue(unchecked_names(server, rel), rel)
            server.corpus = corpus.Corpus(None, VERSION, frozenset({"ОтчетОбъект"}))
            self.assertEqual(unchecked_names(server, rel), rel.startswith("Reports/"))
            server.corpus = None
        for rel in ("Documents/A/Ext/ObjectModule.bsl", "Documents/A/Ext/ManagerModule.bsl",
                    "CommonModules/A/Ext/Module.bsl"):
            self.assertFalse(unchecked_names(server, rel), rel)

    def test_incomplete_type_in_a_new_archive(self):
        server = SimpleNamespace(platform=dict(source="installed", version=VERSION),
                                 dump=SimpleNamespace(external=None), corpus=None)
        paths = ("Documents/A/Ext/ManagerModule.bsl", "AccountingRegisters/A/Ext/RecordSetModule.bsl")
        for i, owner in enumerate(("ДокументМенеджер", "РегистрБухгалтерииНаборЗаписей")):
            server.corpus = corpus.Corpus(None, VERSION, frozenset({owner}))
            self.assertTrue(unchecked_names(server, paths[i]))
            self.assertFalse(unchecked_names(server, paths[1 - i]))
        server.corpus = None
        server.platform["version"] = "8.3.26"
        self.assertTrue(all(unchecked_names(server, path) for path in paths))

    def test_incomplete_form_extension(self):
        missing = frozenset({"Client application form extension for reports"})
        server = SimpleNamespace(platform=dict(source="installed"), dump=Mock(external=None),
                                 corpus=corpus.Corpus(None, VERSION, missing))
        rel = "Reports/A/Forms/B/Ext/Form/Module.bsl"
        for kind in ("ReportObject", "ExternalReportObject", "DocumentObject"):
            server.dump.path.return_value = (
                "<Form><Attributes><Attribute><MainAttribute>true</MainAttribute>"
                f"<Type><Type>cfg:{kind}.A</Type></Type></Attribute></Attributes></Form>").encode()
            self.assertEqual(unchecked_names(server, rel), kind != "DocumentObject")
            server.dump.path.assert_called_with("Reports/A/Forms/B/Ext/Form.xml")

    def test_standalone_external(self):
        server = SimpleNamespace(dump=SimpleNamespace(external="Example.xml"), base_dump=None,
                                 corpus=None, platform=dict(source="builtin"))
        for rel in ("Example/Ext/ObjectModule.bsl", "Example/Forms/A/Ext/Form/Module.bsl"):
            self.assertTrue(unchecked_names(server, rel))
            server.base_dump = object()
            self.assertFalse(unchecked_names(server, rel))
            server.base_dump = None
