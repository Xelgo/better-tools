"""Synthetic interface names only. No platform or analyzer installation required."""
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
from bsl_members import complete
from storage import workspace_scope

FORM = "ClientApplicationForm"
VERSION = "8.5.1.100"
EXPECTED = {FORM: dict(methods=[["Проба", "Probe"]],
                       properties=[["Знак", "Mark"], ["Знак", "OtherMark"]]),
            "Вещь": dict(methods=[], properties=[["Поле", "Field"]])}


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
    result.put((ready.folder, bool(built), (ready.folder / corpus.DATA).read_bytes()))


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
                self.assertEqual(third, dict(id=44, name="Поле", english_name="Field", type_name="Thing.&lt;Name&gt;"))
                before = json.dumps(data)
                self.assertEqual(complete(data, EXPECTED), (False, []))
                self.assertEqual(json.dumps(data), before)

    def test_extra_member_remains(self):
        data = fixture()
        data["methods"][0]["type_name"] = FORM
        self.assertEqual(complete(data, EXPECTED), (True, [FORM]))
        self.assertEqual(data["methods"][0]["english_name"], "Elsewhere")

    def test_pinned_names_and_overlay(self):
        data = fixture()
        names = json.loads((IDE / "bsl_members.json").read_bytes())
        self.assertEqual(len(names), 87)
        data["properties"][0]["english_name"] = "CallbackDescriptionOnClose"
        data["types"].append(dict(name="ОбработкаОбъект.<Имя>", english_name="Processor.<Name>"))
        complete(data, names)
        props = [m["english_name"] for m in data["properties"] if m["type_name"] == FORM]
        self.assertEqual(props.count("CallbackDescriptionOnClose"), 1)
        self.assertIn("OnCloseNotifyDescription", props)
        self.assertIn("AttributeName", props)
        self.assertNotIn("WindowOpeningMode", props)
        self.assertNotIn("FormWindowOpeningMode", props)
        self.assertNotIn("GetConversationAsync", [m["english_name"] for m in data["methods"]])
        self.assertIn("TabularSectionName", [m["english_name"] for m in data["properties"]
                                             if m["type_name"] == "Processor.<Name>"])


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
        self.raw = json.dumps(data).encode()
        self.calls = []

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
        self.assertIn("OnCloseNotifyDescription", first[2].decode())
        self.assertEqual((source / corpus.DATA).read_bytes(), self.raw)

    def test_cache_hit_version_changes_and_damage(self):
        source = self.cached()
        self.cli()
        initial = prepare(self.local, "cli")
        self.assertEqual(self.calls, ["--corpus"])
        self.assertNotIn(FORM, initial.incomplete)
        self.assertTrue(initial.folder.is_relative_to(self.profile))
        with patch.object(corpus, "run", side_effect=AssertionError), patch.object(
                corpus, "base_package", side_effect=AssertionError):
            self.assertEqual(prepare(self.local, "cli"), initial)
        with patch.object(corpus, "CORRECTION", "names-2"):
            self.assertNotEqual(prepare(self.local, "cli").folder, initial.folder)
        (source / corpus.DATA).write_bytes(b"bad")
        (initial.folder / corpus.DATA).write_bytes(b"bad")
        repaired = prepare(self.local, "cli")
        self.assertEqual(self.calls[-2:], ["--hbk-dir", "--corpus"])
        self.assertEqual(repaired.folder, initial.folder)
        self.assertIn("AttributeName", (repaired.folder / corpus.DATA).read_text("utf8"))
        (self.platform / "shcntx_ru.hbk").write_bytes(b"changed")
        self.assertNotEqual(prepare(self.local, "cli").folder, initial.folder)
        self.assertIsNone(corpus.prepare(self.local, "0.5.0", "cli", threading.Event(), None, None))

    def test_cold_start_and_open_target(self):
        self.cli()
        ready = prepare(self.local, "cli")
        self.assertEqual(self.calls, ["--hbk-dir", "--corpus"])
        if os.name != "nt":
            self.assertEqual((ready.folder / corpus.DATA).stat().st_mode & 0o077, 0)
        with (ready.folder / corpus.DATA).open("rb") as reader:
            self.assertEqual(prepare(self.local), ready)
            self.assertEqual(sha256(reader.read()).hexdigest(), corpus.manifest(ready.folder, VERSION)["sha256"])

    def test_module_can_extract_with_installed_cli(self):
        self.cli()
        install = Mock(path="cli")
        with workspace_scope(SimpleNamespace(runtime=self.local.parent)):
            ready = corpus.prepare(self.local, "0.4.11", None, threading.Event(), Mock(), Mock(), install=install)
        install.installed.assert_called_once()
        self.assertEqual(ready.version, VERSION)
        self.assertEqual(self.calls, ["--hbk-dir", "--corpus"])

    def test_long_paths_and_platform_switch(self):
        self.cli()
        first = prepare(self.local, "cli")
        self.profile = self.profile / ("Справка " * 12 + "1") / ("Справка " * 12 + "2")
        (self.profile / "one-c").mkdir(parents=True)
        self.platform = self.root / "8.3.27.200"
        self.platform.mkdir()
        for name in ("shcntx", "shlang"):
            (self.platform / (name + "_ru.hbk")).write_bytes(b"fixture")
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.profile), BSL_PLATFORM_PATH=str(self.platform)):
            other = prepare(self.local, "cli")
        self.assertGreater(len(str(other.folder / corpus.DATA)), 260)
        self.assertEqual(other.version, "8.3.27.200")
        self.assertEqual(prepare(self.local), first)

    def test_no_half_package_on_failure(self):
        source = self.cached()
        with patch.object(corpus, "run", side_effect=OSError("full")), self.assertRaises(OSError):
            prepare(self.local, "cli")
        self.assertFalse(list(self.profile.rglob(corpus.DATA)))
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

    def test_standalone_external(self):
        server = SimpleNamespace(dump=SimpleNamespace(external="Example.xml"), base_dump=None,
                                 corpus=None, platform=dict(source="builtin"))
        for rel in ("Example/Ext/ObjectModule.bsl", "Example/Forms/A/Ext/Form/Module.bsl"):
            self.assertTrue(unchecked_names(server, rel))
            server.base_dump = object()
            self.assertFalse(unchecked_names(server, rel))
            server.base_dump = None
