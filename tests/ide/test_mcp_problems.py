"""Whole-project BSL reports through the MCP schema, reader and panel protocol."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest.mock import patch

from test_mcp_edit_source import configuration, remark
from test_mcp_modules import COMMON, EMPTY, OUTER, PURPOSE, McpArea, app, bsl_service, descriptor, method, write
from projects import prefix
from bsl_corpus import Corpus
from bsl_problems import Report, Snapshot, inventory, pack
from bsl_documents import Documents
from sync_hashes import project_hashes

TOOL = "get_project_problems"
MAIN = "Учёт"


def finish(server):
    with server.problems.lock:
        worker = server.problems.worker
    if worker:
        worker.join(15)
        if worker.is_alive():
            raise AssertionError("The scan has not finished")


class Problems(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / MAIN
        configuration(self.root)
        write(self.root, COMMON, method("Показать"))
        write(self.root, EMPTY, "// Каталог")
        self.attach("configuration", self.root)
        self.server = self.ws.language(self.ws.resolve(COMMON)[0])
        self.server.state, self.server.diagnostics, self.server.pull = "ready", True, True
        self.enterContext(patch.object(self.server, "_send"))
        self.rows = {COMMON: [remark(5, "Style", 4), remark(4, "Style", 3), remark(1, "ParseError", 3),
                              remark(3, "Warning"), remark(2, "Warning")],
                     EMPTY: [remark(1, "Fatal", 1)]}
        self.diagnose = self.enterContext(patch.object(
            self.server, "_collect_diagnostics", side_effect=lambda uri, rel, *_: dict(items=self.rows[rel])))

    def query(self, **args):
        return self.ask(TOOL, MAIN, **args)

    def start(self):
        result = self.query()
        self.assertEqual(result["state"], "running", result)
        self.assertNotIn("total", result)
        finish(self.server)

    def watcher(self):
        # Deliver the exact batch synchronously, without an OS watcher or a cache worker.
        with patch("source_guard.SourceGuard.observe"), patch("source_guard.SourceGuard.run"), patch("projects.BaseStatus"):
            self.ws.start_guard()
        return self.ws.sources

    def test_saved_calls_do_not_walk_project(self):
        self.start()
        revision = self.ask("read_module_source", MAIN, modulePath=COMMON)["revision"]
        with patch("bsl_problems.inventory", wraps=inventory) as inventories, \
                patch.object(bsl_service, "_candidates", wraps=bsl_service._candidates) as walks:
            result = self.ask("write_module_source", MAIN, modulePath=COMMON, revision=revision,
                              source=method("Показать", "    // edited\n"), check=True)
            self.assertEqual(result["check"]["state"], "checked")
            self.assertEqual((inventories.call_count, walks.call_count), (0, 0))
            self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON)["state"], "checked")
            self.assertEqual((inventories.call_count, walks.call_count), (0, 0))

    def test_manual_xml_keeps_reports_until_agent_check(self):
        self.start()
        self.settings()
        watcher = self.watcher()
        scan = self.server.problems
        old = scan.reports[COMMON]
        xml = "Catalogs/Товары/Forms/Карточка/Ext/Form.xml"
        write(self.root, xml, "<Form/>")
        self.diagnose.reset_mock()
        with patch("bsl_problems.inventory", wraps=inventory) as inventories, \
                patch.object(scan.metadata, "reload") as reload:
            watcher.publish("main", {xml})
            self.assertEqual(self.server.assist(dict(action="diagnostic", path=EMPTY, text="// draft"))["items"],
                             self.rows[EMPTY])
            self.assertCountEqual(self.server.assist(dict(action="projectFiles"))["paths"], [COMMON, EMPTY])
            self.assertIs(scan.reports[COMMON], old)
            self.assertIsNone(scan.worker)
            reload.assert_not_called()
            self.diagnose.assert_called_once()
            result = self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)
            self.assertEqual((result["reason"], result["retryAfterSeconds"]), ("metadataReload", 2))
            finish(self.server)
            reload.assert_called_once()
            watcher.publish("main", {xml})
            self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)["state"], "checked")
            reload.assert_called_once()
            inventories.assert_not_called()

    def test_name_check_modules_counted_once_per_report(self):
        with patch("bsl_documents.unchecked_names", side_effect=lambda server, rel: rel == COMMON) as names:
            self.start()
            self.assertEqual(self.query(summaryOnly=True)["nameCheckModules"], 1)
            self.assertEqual(self.query(modulePath=EMPTY)["nameCheckModules"], 0)
            page = self.query(modulePath=COMMON, limit=1)
            self.assertEqual(page["nameCheckModules"], 1)
            self.assertEqual(self.query(modulePath=COMMON, snapshot=page["snapshot"], offset=1)["nameCheckModules"], 1)
            self.assertCountEqual([c.args[1] for c in names.call_args_list], [COMMON, EMPTY])

    def test_form_name_check_waits_for_agent(self):
        form = "Catalogs/Товары/Forms/Карточка/Ext/Form"
        rel = form + "/Module.bsl"
        write(self.root, form + ".xml", "<Form><BaseForm/></Form>")
        write(self.root, rel, "// saved")
        self.rows[rel] = []
        self.server.problems.metadata.since = time.time_ns()
        self.server.platform = dict(source="installed", version="8.5.1.100")
        self.server.corpus = Corpus(self.folder, "8.5.1.100", frozenset({"Form"}))
        from bsl_documents import unchecked_form
        with patch("bsl_documents.unchecked_form", wraps=unchecked_form) as parse:
            self.server.assist(dict(action="checkFile", path=rel))
            for text in ("// first", "// second"):
                self.server.assist(dict(action="diagnostic", path=rel, text=text))
            parse.assert_not_called()
            self.start()
            self.assertEqual(self.query(summaryOnly=True)["nameCheckModules"], 1)
            self.assertEqual(self.query(modulePath=rel)["nameCheckModules"], 1)
            parse.assert_called_once()

    def test_filters_grouping_and_profile(self):
        self.start()
        all_rows = self.query()
        self.assertEqual((all_rows["state"], all_rows["total"], all_rows["checkedModules"],
                          all_rows["uncheckedModules"]), ("checked", 6, 2, 0))
        self.assertEqual(all_rows["bySeverity"], dict(error=1, warning=2, info=2, hint=1))
        selected = self.query(objects=["CommonModule.Общий"], modulePath="общий/EXT", severity="warning",
                              code="Warning", text="РИМ")
        self.assertEqual(selected["byCode"], {"Warning": 2})
        self.assertEqual(selected["diagnostics"], [dict(modulePath=COMMON, source="saved", severity="warning",
                          code="Warning", message="Пример", lines=[[2, 1], [3, 1]])])
        for options, count in [(dict(objects=["Catalog"]), 1), (dict(modulePath="objectmodule"), 1),
                               (dict(text="Нет"), 0), (dict(code="Other"), 0), (dict(severity="hint"), 1)]:
            self.assertEqual(self.query(**options)["total"], count)
        summary = self.query(important=True, summaryOnly=True)
        self.assertNotIn("diagnostics", summary)
        self.assertEqual(summary["byCode"], {"ParseError": 1, "Warning": 2, "Fatal": 1})
        self.assertEqual(self.diagnose.call_count, 2)
        self.assertTrue(self.server.update_local_rules({}, {"ParseError": 1}))
        self.start()
        self.assertEqual(self.query(code="ParseError")["bySeverity"]["error"], 1)

    def test_pages_survive_disk_and_agent_writes(self):
        self.start()
        first = self.query(limit=2)
        self.assertEqual((first["shown"], first["nextOffset"]), (2, 2))
        self.assertEqual([row["code"] for row in first["diagnostics"]], ["Fatal", "ParseError"])
        self.diagnose.reset_mock()
        write(self.root, EMPTY, "// Исправлено")
        self.rows[EMPTY] = []
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY])
        self.assertEqual(self.query()["total"], 5)
        second = self.query(snapshot=first["snapshot"], offset=first["nextOffset"], limit=2)
        self.assertEqual(second["state"], "snapshot")
        self.assertEqual(second["diagnostics"][0]["lines"], [[2, 1], [3, 1]])
        self.assertEqual(second["nextOffset"], 4)
        self.diagnose.reset_mock()
        revision = self.ask("read_module_source", MAIN, modulePath=COMMON)["revision"]
        saved = self.ask("write_module_source", MAIN, modulePath=COMMON, revision=revision,
                         source=method("Показать", "    // Исправлено\n"))
        self.assertNotEqual(saved["revision"], revision)
        self.rows[COMMON] = []
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [COMMON])
        self.assertEqual(self.query()["total"], 0)
        third = self.query(snapshot=first["snapshot"], offset=second["nextOffset"])
        self.assertEqual([row["line"] for row in third["diagnostics"]], [4, 5])
        self.assertIsNone(third["nextOffset"])
        self.assertEqual(self.query(offset=1)["state"], "expired")
        self.assertEqual(self.query(snapshot=first["snapshot"], offset=2, important=True)["state"], "expired")

    def test_block_boundary_and_size(self):
        self.rows[COMMON] = [remark(i, "Warning", message="Ж" * 2300) for i in range(1, 261)]
        self.start()
        first = self.query(code="Warning", limit=1000)
        self.assertLess(len(json.dumps(first, ensure_ascii=False)), 20000)
        self.assertTrue(first["diagnostics"][0]["truncated"])
        self.assertEqual(first["nextOffset"], first["shown"])
        self.assertGreater(first["shown"], 1)
        for offset, lines in ((127, [[128, 1], [129, 1]]), (128, [[129, 1], [130, 1]])):
            page = self.query(snapshot=first["snapshot"], code="Warning", offset=offset, limit=2)
            self.assertEqual(page["diagnostics"][0]["lines"], lines)

    def test_large_inventory_shares_blocks(self):
        blocks = tuple(pack([remark(i, "Warning") for i in range(1, 41)], False))
        report = Report((), "saved", blocks, 1, "")
        reports = {f"{i:05}.bsl": report for i in range(10000)}
        snapshot = Snapshot(self.server.dump, reports, {})
        self.assertEqual(len(snapshot.blocks), 10000)
        self.assertTrue(all(chunk is blocks[0] for _, _, chunk in snapshot.blocks))
        page = snapshot.page(dict(offset=399999), "test", "snapshot")
        self.assertEqual((page["total"], page["shown"], page["nextOffset"]), (400000, 1, None))
        self.assertEqual(page["diagnostics"][0]["modulePath"], "09999.bsl")

    def hold(self, path):
        entered, release = Event(), Event()

        def collect(uri, rel, *_):
            if rel == path:
                entered.set()
                self.assertTrue(release.wait(15))
            return dict(items=self.rows[rel])

        self.diagnose.side_effect = collect
        return entered, release

    def test_two_agents_and_panel_join_one_scan(self):
        entered, release = self.hold(COMMON)
        try:
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda _: self.query(), range(2)))
            self.assertEqual([r["state"] for r in results], ["running", "running"])
            self.assertTrue(entered.wait(5))
            progress = self.query()
            self.assertEqual((progress["checkedModules"], progress["uncheckedModules"]), (1, 1))
            panel = self.server.assist(dict(action="projectFiles"))
            first = self.server.assist(dict(action="checkFile", path=EMPTY, scanId=panel["scanId"]))
            self.assertEqual(first["items"], self.rows[EMPTY])
        finally:
            release.set()
        finish(self.server)
        last = self.server.assist(dict(action="checkFile", path=COMMON, scanId=panel["scanId"]))
        self.assertEqual(len(last["items"]), 5)
        self.assertEqual(self.query()["total"], 6)
        self.assertEqual(self.diagnose.call_count, 2)
        # A separate explicit check from the panel must still run.
        again = self.server.assist(dict(action="projectFiles"))
        self.server.assist(dict(action="checkFile", path=EMPTY, scanId=again["scanId"]))
        self.assertEqual(self.diagnose.call_count, 3)

    def test_panel_first_and_edit_during_analysis(self):
        entered, release = self.hold(EMPTY)
        with ThreadPoolExecutor(1) as pool:
            panel = pool.submit(self.server.assist, dict(action="checkFile", path=EMPTY))
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.query()["state"], "running")
            finally:
                release.set()
            self.assertEqual(panel.result()["items"], self.rows[EMPTY])
        finish(self.server)
        self.assertEqual(self.query()["total"], 6)
        self.assertEqual(self.diagnose.call_count, 2)
        entered, release = self.hold(COMMON)
        write(self.root, COMMON, method("Показать", "    // Первое изменение\n"))
        try:
            self.assertEqual(self.query()["state"], "running")
            self.assertTrue(entered.wait(5))
            write(self.root, COMMON, method("Показать", "    // Следующее изменение\n"))
        finally:
            release.set()
        finish(self.server)
        stale = self.query()
        self.assertEqual((stale["state"], stale["staleCount"], stale["staleModules"]), ("stale", 1, [COMMON]))
        self.assertNotIn("total", stale)

    def test_draft_and_preview(self):
        self.start()
        text = "// Закрытый черновик"
        self.rows[COMMON] = [remark(1, "ParseError", 1, message=text)]
        self.server.assist(dict(action="diagnostic", path=COMMON, text=text, track=True))
        self.server.assist(dict(action="diagnostic", path=COMMON, text="// Подмена", preview=True))
        data = self.query(modulePath=COMMON)
        row, = data["diagnostics"]
        self.assertEqual((data["draftModules"], row["source"], row["message"]), (1, "draft", None))
        self.assertNotIn(text, json.dumps(data, ensure_ascii=False))
        self.assertEqual(self.query(text="Закрытый")["total"], 0)
        self.assertEqual(self.server.versions[(self.root / COMMON).as_uri()][1], text)
        self.server.assist(dict(action="close", path=COMMON, track=True))
        self.rows[COMMON] = [remark(1, "Warning")]
        self.start()
        self.assertEqual(self.query(modulePath=COMMON)["diagnostics"][0]["source"], "saved")

    def test_failure_is_not_a_clean_result(self):
        self.diagnose.side_effect = TimeoutError("private")
        self.start()
        answer = self.query()
        self.assertEqual((answer["state"], answer["checkedModules"], answer["uncheckedModules"]), ("failed", 0, 2))
        self.assertNotIn("private", str(answer))
        self.assertNotIn("total", answer)
        for state in ("missing", "failed", "cancelled"):
            self.server.state = state
            self.assertEqual(self.query()["state"], state)

    def test_changed_interface_reaches_both_consumers(self):
        write(self.root, EMPTY, "Общий.Показать();")
        self.start()
        self.diagnose.reset_mock()
        write(self.root, COMMON, method("Показать", "    // Только тело\n"))
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [COMMON])
        write(self.root, COMMON, method("Другое"))
        self.diagnose.reset_mock()
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [COMMON, EMPTY])
        self.assertEqual(self.server.assist(dict(action="dependents", path=COMMON))["paths"], [EMPTY])

    def panel(self):
        scan = self.server.assist(dict(action="projectFiles"))
        for path in scan["paths"]:
            self.server.assist(dict(action="checkFile", path=path, scanId=scan["scanId"]))
        self.diagnose.reset_mock()

    def test_removed_before_first_call(self):
        write(self.root, EMPTY, "Общий.Показать();")
        self.rows[EMPTY] = []
        self.panel()
        (self.root / COMMON).rename(self.folder / "removed.bsl")
        self.rows[EMPTY] = [remark(1, "Missing", 1)]
        self.start()
        self.assertEqual(self.query()["byCode"], {"Missing": 1})
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY])

    def test_created_before_first_call_builds_caller_index(self):
        write(self.root, EMPTY, "Новый.Два();")
        self.panel()
        self.assertIsNone(self.server.callers.disk)
        added = "CommonModules/Новый/Ext/Module.bsl"
        write(self.root, added, method("Два"))
        self.rows[EMPTY] = self.rows[added] = []
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [added, EMPTY])
        self.assertEqual(self.query()["bySeverity"]["error"], 0)

    def test_renamed_before_first_call(self):
        write(self.root, EMPTY, "Общий.Показать();")
        self.rows[EMPTY] = []
        self.panel()
        renamed = COMMON.replace("Общий", "Новый")
        (self.root / "CommonModules/Общий").rename(self.root / "CommonModules/Новый")
        self.rows[renamed] = []
        self.rows[EMPTY] = [remark(1, "Missing", 1)]
        self.start()
        result = self.query()
        self.assertEqual((result["checkedModules"], result["byCode"]), (2, {"Missing": 1}))

    def test_new_module_already_seen_in_panel_still_invalidates_caller(self):
        write(self.root, EMPTY, "Новый.Два();")
        self.start()
        added = "CommonModules/Новый/Ext/Module.bsl"
        write(self.root, added, method("Два"))
        self.rows[EMPTY] = self.rows[added] = []
        self.server.assist(dict(action="checkFile", path=added))
        self.diagnose.reset_mock()
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY])
        self.assertEqual(self.query()["bySeverity"]["error"], 0)

    def test_checkout_invalidates_unchanged_modules(self):
        write(self.root, ".git/HEAD", "ref: refs/heads/main")
        self.panel()
        write(self.root, ".git/HEAD", "ref: refs/heads/feature")
        self.rows[COMMON] = [remark(1, "Branch", 1)]
        self.start()
        self.assertEqual(self.query()["byCode"], {"Branch": 1, "Fatal": 1})
        self.assertEqual(self.diagnose.call_count, 2)

    def settings(self):
        self.server.analysis_dir = TemporaryDirectory(dir=self.folder)
        path = Path(self.server.analysis_dir.name) / "bsl-analyzer.toml"
        path.write_text("[source]\n")
        self.enterContext(patch("bsl_reload.QUIET", 0))
        return path

    def signal(self, kind, token="bslAnalyzer/Loading"):
        self.server.problems.metadata.progress(dict(token=token, value=dict(kind=kind)))

    def reload_xml(self):
        settings = self.settings()
        sent = Event()

        def send(method, params):
            if method == "workspace/didChangeWatchedFiles":
                sent.set()

        self.server._send.side_effect = send
        try:
            reload = self.query()
            self.assertEqual((reload["state"], reload["reason"]), ("running", "metadataReload"))
            self.assertTrue(sent.wait(5))
            self.server._send.assert_any_call(method="workspace/didChangeWatchedFiles", params=dict(
                changes=[dict(uri=settings.as_uri(), type=2)]))
            self.signal("end")
            self.signal("begin")
            self.signal("end", "other")
            self.assertFalse(self.server.problems.metadata.finished.is_set())
            for args in ({}, {"retry": True}):
                pending = self.query(**args)
                self.assertEqual((pending["state"], pending["reason"], pending["checkedModules"],
                                  pending["uncheckedModules"]), ("running", "metadataReload", 0, 2))
                self.assertNotIn("total", pending)
            self.assertEqual(settings.read_text(), "[source]\n\n# reload 1\n")
        finally:
            self.signal("begin")
            self.signal("end")
            finish(self.server)
        self.assertEqual(self.query()["state"], "checked")

    def test_common_module_flag_before_first_call(self):
        path = "CommonModules/Общий.xml"
        self.panel()
        write(self.root, path, descriptor("CommonModule", "Общий", "", "<Server>false</Server>"))
        self.watcher().publish("main", {path})
        self.reload_xml()
        self.assertEqual(self.diagnose.call_count, 2)

    def test_first_inventory_without_watcher_then_late_echo(self):
        rel = "CommonModules/Общий.xml"
        self.panel()
        write(self.root, rel, descriptor("CommonModule", "Общий", "", "<Server>false</Server>"))
        path = self.root / rel
        os.utime(path, (1, 1))
        # The copy preserved mtime. Put the simulated load just before the change.
        self.server.problems.metadata.since = path.stat().st_ctime_ns - 1
        self.reload_xml()
        self.assertEqual(self.diagnose.call_count, 2)
        watcher = self.watcher()
        watcher.publish("main", {rel})
        self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)["state"], "checked")
        self.assertEqual(self.server.problems.metadata.serial, 1)

    def test_first_inventory_is_not_proof_of_loading(self):
        rel = "CommonModules/Общий.xml"
        write(self.root, rel, descriptor("CommonModule", "Общий", "", "<Server>false</Server>"))
        # A coarse clock can give a write and the load the same timestamp.
        info = (self.root / rel).stat()
        self.server.problems.metadata.since = max(info.st_mtime_ns, info.st_ctime_ns)
        self.start()
        watcher = self.watcher()
        self.settings()
        with patch.object(self.server.problems.metadata, "reload") as reload:
            watcher.publish("main", {rel})
            self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)["reason"], "metadataReload")
            finish(self.server)
            watcher.publish("main", {rel})
            self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)["state"], "checked")
            reload.assert_called_once()

    def test_first_hashes_without_watcher_mark_metadata(self):
        self.start()
        failed, marked = Event(), Event()

        def hashes(*args, **kwargs):
            if not failed.is_set():
                failed.set()
                raise OSError("busy")
            return project_hashes(*args, **kwargs)

        with patch("source_guard.SourceGuard.observe"), patch("projects.BaseStatus"), \
                patch("source_guard.project_hashes", hashes), \
                patch.object(self.server.problems, "metadata_changed", side_effect=lambda paths: marked.set()) as changed:
            self.ws.start_guard()
            self.ws.sources.enqueue("main", None)
            self.assertTrue(failed.wait(10))
            self.ws.sources.enqueue("main", None)
            self.assertTrue(marked.wait(10))
            changed.assert_called_with([])

    def test_overflow_before_hashes_and_during_reload(self):
        self.settings()
        watcher = self.watcher()
        entered, release = Event(), Event()

        def load():
            entered.set()
            self.assertTrue(release.wait(5))

        watcher.notify("main", None)
        self.assertIsNone(self.server.problems.worker)
        with patch.object(self.server.problems.metadata, "reload", side_effect=load) as reload, \
                patch("bsl_problems.inventory", wraps=inventory) as inventories:
            try:
                reply = self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)
                self.assertEqual((reply["state"], reply["reason"]), ("starting", "metadataReload"))
                self.assertTrue(entered.wait(5))
                watcher.notify("main", None)
            finally:
                release.set()
                finish(self.server)
            self.assertEqual(reload.call_count, 2)
            self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON)["state"], "checked")
            revision = self.ask("read_module_source", MAIN, modulePath=COMMON)["revision"]
            watcher.notify("main", None)
            saved = self.ask("write_module_source", MAIN, modulePath=COMMON, revision=revision,
                             source=method("Показать", "    // edited\n"), check=True)
            self.assertTrue(saved["saved"])
            self.assertEqual(saved["check"]["reason"], "metadataReload")
            finish(self.server)
            self.assertEqual(reload.call_count, 3)
            inventories.assert_not_called()

    def test_removed_attribute_and_excluded_metadata(self):
        path = "Catalogs/Товары.xml"
        write(self.root, path, descriptor("Catalog", "Товары", "<Attribute>Код</Attribute>"))
        self.server.problems.metadata.since = time.time_ns()
        self.start()
        write(self.root, ".metadata/BetterTools/ignored.xml", "<test/>")
        self.assertEqual(self.query()["state"], "checked")
        write(self.root, path, descriptor("Catalog", "Товары"))
        self.rows[EMPTY] = [remark(1, "UnresolvedName", 1)]
        self.reload_xml()
        self.assertEqual(self.query(modulePath=EMPTY)["byCode"], {"UnresolvedName": 1})

    def test_saved_panel_and_write_join_reload_with_draft(self):
        self.start()
        self.settings()
        draft = "// unsaved"
        self.server.assist(dict(action="diagnostic", path=EMPTY, text=draft, track=True))
        self.diagnose.reset_mock()
        sent = Event()
        self.server._send.side_effect = lambda **kw: sent.set() if kw["method"] == "workspace/didChangeWatchedFiles" else None
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        self.watcher().publish("main", {"Catalogs/Товары.xml"})
        try:
            reply = self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)
            self.assertEqual((reply["state"], reply["reason"]), ("starting", "metadataReload"))
            self.assertNotIn("total", reply)
            self.assertTrue(sent.wait(5))
            revision = self.ask("read_module_source", MAIN, modulePath=COMMON)["revision"]
            result = self.ask("write_module_source", MAIN, modulePath=COMMON, revision=revision,
                              source=method("Показать", "    // new\n"), check=True)
            self.assertTrue(result["saved"])
            check = result["check"]
            self.assertEqual(check["reason"], "metadataReload")
            self.assertIn("afterWrite", check["message"])
            self.assertNotIn("total", check)
            for body in [dict(action="checkFile", path=COMMON), dict(action="projectFiles"),
                         dict(action="diagnostic", path=EMPTY, text=draft, track=True)]:
                self.assertEqual(self.server.assist(body)["reason"], "metadataReload")
            with patch.object(self.server, "_request", return_value={"contents": "hover"}):
                hover = self.server.assist(dict(action="hover", path=EMPTY, text=draft, line=0, character=1))
            self.assertEqual(hover["result"]["contents"], "hover")
            self.assertEqual(self.query()["reason"], "metadataReload")
            self.diagnose.assert_not_called()
        finally:
            self.signal("begin")
            self.signal("end")
            finish(self.server)
        self.assertEqual(self.server.versions[(self.root / EMPTY).as_uri()][1], draft)
        self.assertEqual(self.query()["draftModules"], 1)
        self.assertEqual(self.ask("check_module", MAIN, modulePath=COMMON)["state"], "checked")

    def test_burst_resets_the_quiet_period(self):
        self.start()
        settings = self.settings()
        metadata = self.server.problems.metadata
        entered, release = Event(), Event()

        def wait(seconds):
            if entered.is_set():
                return False
            entered.set()
            self.assertTrue(release.wait(5))
            return metadata.changed.is_set()

        def send(method, params):
            if method == "workspace/didChangeWatchedFiles":
                self.signal("begin")
                self.signal("end")

        self.server._send.side_effect = send
        self.server.problems.metadata_changed()
        with patch.object(metadata.changed, "wait", side_effect=wait) as quiet:
            try:
                self.assertEqual(self.query()["reason"], "metadataReload")
                self.assertTrue(entered.wait(5))
                write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
                self.server.problems.metadata_changed()
            finally:
                release.set()
                finish(self.server)
            self.assertEqual(quiet.call_count, 2)
        self.assertEqual(settings.read_text().count("# reload"), 1)
        self.assertEqual(self.query()["state"], "checked")

    def test_new_xml_and_draft_while_loading(self):
        self.start()
        self.settings()
        self.server.assist(dict(action="diagnostic", path=EMPTY, text="// old", track=True))
        self.diagnose.reset_mock()
        sent = [Event(), Event()]
        metadata = self.server.problems.metadata

        def send(method, params):
            if method == "workspace/didChangeWatchedFiles":
                sent[metadata.serial - 1].set()

        self.server._send.side_effect = send
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        try:
            self.assertEqual(self.query()["reason"], "metadataReload")
            self.assertTrue(sent[0].wait(5))
            self.signal("begin")
            write(self.root, "Catalogs/Виды.xml", descriptor("Catalog", "Виды"))
            self.server.problems.metadata_changed()
            reply = self.server.assist(dict(action="diagnostic", path=EMPTY, text="// new", track=True))
            self.assertEqual(reply["reason"], "metadataReload")
            self.signal("end")
            self.assertTrue(sent[1].wait(5))
            self.diagnose.assert_not_called()
        finally:
            self.signal("begin")
            self.signal("end")
            finish(self.server)
        self.assertEqual(self.query()["draftModules"], 1)
        self.assertEqual(self.server.versions[(self.root / EMPTY).as_uri()][1], "// new")
        self.assertEqual([c.args[2] for c in self.diagnose.call_args_list if c.args[1] == EMPTY], ["// new"])

    def test_caller_from_panel_inside_notification_window_is_rechecked(self):
        write(self.root, EMPTY, "Общий.Показать();")
        self.start()
        (self.root / COMMON).rename(self.folder / "removed.bsl")
        entered, release = Event(), Event()

        def wait(seconds):
            entered.set()
            self.assertTrue(release.wait(5))
            return False

        with patch.object(self.server.callers.stopped, "wait", side_effect=wait):
            try:
                self.assertEqual(self.query()["state"], "running")
                self.assertTrue(entered.wait(5))
                self.server.assist(dict(action="checkFile", path=EMPTY))
                self.rows[EMPTY] = [remark(1, "Missing", 1)]
                self.assertEqual(self.query()["state"], "running")
            finally:
                release.set()
                finish(self.server)
        self.assertEqual(self.query()["byCode"], {"Missing": 1})

    def test_changed_inputs_while_assembling_snapshot(self):
        self.start()
        entered, release = Event(), Event()
        match = Snapshot.matches

        def block(snapshot, chunk):
            entered.set()
            self.assertTrue(release.wait(10))
            return match(snapshot, chunk)

        with patch.object(Snapshot, "matches", block), ThreadPoolExecutor(1) as pool:
            answer = pool.submit(self.query)
            try:
                self.assertTrue(entered.wait(5))
                write(self.root, EMPTY, "// edited")
            finally:
                release.set()
            self.assertEqual(answer.result(5)["state"], "stale")
        self.start()
        self.assertEqual(self.query()["state"], "checked")

    def test_xml_changed_while_assembling_snapshot_marks_saved_check(self):
        self.start()
        self.settings()
        before = inventory(self.server, set())
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        with patch("bsl_problems.inventory", side_effect=[before, inventory(self.server, set())]):
            self.assertEqual(self.query()["reason"], "inputsChanged")
        with patch.object(self.server.problems.metadata, "reload") as reload:
            reply = self.ask("check_module", MAIN, modulePath=COMMON, waitSeconds=0)
            self.assertEqual(reply["reason"], "metadataReload")
            finish(self.server)
            reload.assert_called_once()

    def test_bad_filters_do_not_claim_an_empty_result(self):
        for options in (dict(objects=["Catalog.Нет"]), dict(objects=["Catalog.Нет", "Catalog.Товары"]),
                        dict(modulePath="Catalogs/Нет")):
            reply = self.query(**options)
            self.assertIn("list_modules", reply["error"])
            self.assertIn("Нет", reply["error"])
            self.assertNotIn("total", reply)
        self.diagnose.assert_not_called()
        self.start()
        valid = self.query(objects=["Catalog.Товары"], code="Absent")
        self.assertEqual((valid["matchedModules"], valid["total"]), (1, 0))

    def test_selected_module_first_and_totals_before_end(self):
        entered, release = self.hold(EMPTY)
        try:
            self.assertEqual(self.query(objects=["CommonModule.Общий"])["state"], "running")
            self.assertTrue(entered.wait(5))
            self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [COMMON, EMPTY])
            selected = self.query(modulePath=COMMON, severity="warning", limit=1)
            self.assertEqual((selected["state"], selected["matchedComplete"], selected["total"],
                              selected["uncheckedModules"]), ("running", True, 2, 1))
            self.assertEqual(selected["diagnostics"][0]["line"], 2)
            all_rows = self.query(summaryOnly=True)
            self.assertEqual((all_rows["bySeverity"]["hint"], all_rows["total"], all_rows["matchedComplete"]),
                             (1, 5, False))
            self.assertNotIn("diagnostics", all_rows)
        finally:
            release.set()
            finish(self.server)
        page = self.query(modulePath=COMMON, severity="warning", snapshot=selected["snapshot"], offset=1)
        self.assertEqual(page["diagnostics"][0]["line"], 3)
        self.assertEqual(self.query()["total"], 6)

    def test_disappearing_file_during_inventory_and_snapshot(self):
        def stale(result):
            self.assertEqual((result["state"], result["reason"], result["retryAfterSeconds"]),
                             ("stale", "inputsChanged", 2))
            self.assertNotIn("total", result)

        with patch("bsl_problems.inventory", side_effect=FileNotFoundError):
            stale(self.query())
        self.start()
        baseline = inventory(self.server, set())
        with patch("bsl_problems.inventory", side_effect=[baseline, FileNotFoundError]):
            stale(self.query())
        with patch.object(self.server, "_check_file", side_effect=FileNotFoundError):
            stale(self.ask("check_module", MAIN, modulePath=COMMON))
        self.assertEqual(self.query()["state"], "checked")
        (self.root / COMMON).rename(self.folder / "moved.bsl")
        stale(self.ask("check_module", MAIN, modulePath=COMMON))
        missing = self.ask("check_module", MAIN, modulePath=COMMON)
        self.assertIn("нет файла", missing["error"])
        self.assertNotIn("retryAfterSeconds", missing)

    def test_permission_denied_during_inventory_snapshot_and_reload(self):
        def denied():
            result = self.query()
            self.assertEqual((result["state"], result["reason"]), ("failed", "permissionDenied"))
            self.assertNotIn("retryAfterSeconds", result)
            self.assertNotIn("total", result)
            self.assertNotIn("private", str(result))

        with patch.object(bsl_service, "_candidates", side_effect=PermissionError("private")):
            denied()
        self.start()
        baseline = inventory(self.server, set())
        with patch("bsl_problems.inventory", side_effect=[baseline, PermissionError("private")]):
            denied()
        self.settings()
        self.server.problems.metadata_changed()
        with patch("bsl_problems.inventory", side_effect=[baseline, PermissionError("private")]):
            self.start()
        denied()

    def test_disappearing_module_during_scan(self):
        entered, release = self.hold(EMPTY)
        try:
            self.assertEqual(self.query()["state"], "running")
            self.assertTrue(entered.wait(5))
            (self.root / EMPTY).rename(self.folder / "moved.bsl")
        finally:
            release.set()
            finish(self.server)
        result = self.query()
        self.assertEqual((result["state"], result["reason"], result["retryAfterSeconds"]),
                         ("stale", "inputsChanged", 2))
        self.assertNotIn("total", result)
        self.start()
        self.assertEqual(self.query()["checkedModules"], 1)

    def test_disappearing_file_during_reload(self):
        self.start()
        self.settings()
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        current = inventory(self.server, set())
        with patch("bsl_problems.inventory", side_effect=[current, FileNotFoundError]):
            self.assertEqual(self.query()["reason"], "metadataReload")
            finish(self.server)
        stale = self.query()
        self.assertEqual((stale["state"], stale["reason"], stale["retryAfterSeconds"]), ("stale", "inputsChanged", 2))
        with patch.object(self.server.problems.metadata, "reload") as reload:
            self.start()
            reload.assert_called_once()
        self.assertEqual(self.query()["state"], "checked")

    def test_failed_restart_ends_saved_check(self):
        self.settings()
        self.server.problems.metadata_changed()
        with patch("bsl_reload.LOAD_TIMEOUT", 0), patch.object(self.server.problems.metadata, "restart",
                                                              side_effect=RuntimeError("private")) as restart:
            result = self.ask("check_module", MAIN, modulePath=COMMON)
            self.assertEqual((result["state"], result["reason"]), ("failed", "metadataReloadFailed"))
            self.assertNotIn("private", str(result))
            restart.assert_called_once()

    def test_ignore_dump_info(self):
        self.start()
        write(self.root, "ConfigDumpInfo.xml", "<test/>")
        self.assertEqual(self.query()["state"], "checked")
        self.assertEqual(self.diagnose.call_count, 2)

    def test_two_editor_interruptions_defer_the_busy_file(self):
        entered = [Event(), Event()]
        order = []

        def pull(uri, rel, text, check):
            order.append(rel)
            if len(order) <= 2:
                entered[len(order) - 1].set()
                check.cancel.result(5)
                check.remaining()
            return dict(items=[])

        self.diagnose.side_effect = pull
        self.assertEqual(self.query()["state"], "running")
        for event in entered:
            self.assertTrue(event.wait(5))
            self.server.assist(dict(action="close", path=COMMON))
        finish(self.server)
        self.assertEqual(order, [EMPTY, EMPTY, COMMON, EMPTY])
        self.assertEqual(self.query()["state"], "checked")

    def test_only_transient_lsp_errors_get_one_more_attempt(self):
        def failure(code):
            error = RuntimeError("private")
            error.code = code
            return error

        self.diagnose.side_effect = [failure(-32801), dict(items=[]), failure(-32800), failure(-32800)]
        self.start()
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY, EMPTY, COMMON, COMMON])
        self.assertEqual(self.query()["failedModules"], [dict(modulePath=COMMON, reason="diagnostics")])
        self.diagnose.side_effect = failure(-32603)
        self.assertEqual(self.query(retry=True)["state"], "running")
        finish(self.server)
        self.assertEqual(self.diagnose.call_count, 5)

    def test_recently_read_pages_survive_eight_other_filters(self):
        self.start()
        first = self.query(limit=1)
        for code in range(7):
            self.query(code=str(code))
        second = self.query(snapshot=first["snapshot"], offset=1, limit=1)
        self.assertEqual(second["nextOffset"], 2)
        self.query(code="8")
        self.assertEqual(self.query(snapshot=first["snapshot"], offset=2)["shown"], 4)

    def test_invalid_utf8_then_fixed(self):
        (self.root / COMMON).write_bytes(b"\xff")
        self.start()
        for _ in range(2):
            answer = self.query()
            self.assertEqual((answer["state"], answer["uncheckedModules"], answer["checkedModules"]),
                             ("partial", 1, 1))
            self.assertEqual(answer["failedModules"], [dict(modulePath=COMMON, reason="encoding")])
            self.assertEqual(answer["byCode"], {"Fatal": 1})
            self.assertEqual(answer["diagnostics"][0]["modulePath"], EMPTY)
        write(self.root, COMMON, method("Исправлено"))
        self.start()
        self.assertEqual(self.query()["state"], "checked")

    def test_failed_module_needs_one_explicit_retry(self):
        self.diagnose.side_effect = [TimeoutError("private"), dict(items=self.rows[COMMON]), dict(items=[])]
        self.start()
        for _ in range(2):
            result = self.query(modulePath=EMPTY)
            self.assertEqual(result["state"], "partial")
            self.assertEqual(result["matchedModules"], 1)
            self.assertEqual(result["failedModules"], [dict(modulePath=EMPTY, reason="timeout")])
            self.assertNotIn("private", str(result))
        self.assertEqual(self.diagnose.call_count, 2)
        self.assertEqual(self.query(retry=True)["state"], "running")
        finish(self.server)
        self.assertEqual(self.query()["state"], "checked")
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY, COMMON, EMPTY])

    def test_three_consecutive_timeouts_stop_the_run(self):
        for n in range(5):
            write(self.root, f"Extra{n}.bsl", "// extra")
        self.diagnose.side_effect = [TimeoutError(), dict(items=self.rows[COMMON])] + [TimeoutError()] * 5
        self.start()
        for _ in range(2):
            result = self.query()
            self.assertEqual((result["state"], result["reason"], result["failedCount"], result["uncheckedModules"]),
                             ("partial", "timeouts", 4, 6))
            self.assertEqual(result["total"], 5)
        self.assertEqual(self.diagnose.call_count, 5)

    def test_failed_editor_refresh_keeps_old_markers_out_of_mcp(self):
        self.start()
        body = dict(action="diagnostic", path=COMMON, text="// draft", track=True)
        self.diagnose.side_effect = RuntimeError("private")
        with self.assertRaises(RuntimeError):
            self.server.assist(body)
        self.start()
        result = self.query()
        self.assertEqual(result["failedModules"], [dict(modulePath=COMMON, reason="open")])
        self.assertEqual(result["byCode"], {"Fatal": 1})
        self.diagnose.side_effect = None
        self.diagnose.return_value = dict(items=[])
        self.server.assist(dict(body, force=True))
        self.assertEqual(self.query()["state"], "checked")

    def test_file_changed_under_draft_only_blocks_that_module(self):
        self.start()
        self.server.assist(dict(action="diagnostic", path=COMMON, text="// editor", track=True))
        write(self.root, COMMON, "// disk")
        self.start()
        for _ in range(2):
            result = self.query()
            self.assertEqual((result["state"], result["byCode"]), ("partial", {"Fatal": 1}))
            self.assertEqual(result["failedModules"], [dict(modulePath=COMMON, reason="open")])
        self.server.assist(dict(action="close", path=COMMON, track=True))
        self.start()
        self.assertEqual(self.query()["state"], "checked")

    def test_idle_pauses_then_resumes_from_same_file(self):
        with patch("bsl_problems.time") as clock:
            clock.monotonic.return_value = 10

            def expire(uri, rel, *_):
                clock.monotonic.return_value = 311
                return dict(items=self.rows[rel])

            self.diagnose.side_effect = expire
            self.start()
            self.assertEqual(self.diagnose.call_count, 1)
            self.start()
            self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY, COMMON])
            self.assertEqual(self.query()["state"], "checked")

    def blocked_pull(self):
        server = self.server
        entered, cancelled = Event(), Event()
        self.diagnose.side_effect = Documents._collect_diagnostics.__get__(server)

        def send(method, params, **kwargs):
            if method == "$/cancelRequest":
                cancelled.set()
            if method == "textDocument/diagnostic":
                if not entered.is_set():
                    self.blocked = server.pending[kwargs["id"]]
                    entered.set()
                else:
                    server.pending[kwargs["id"]].set_result(dict(items=[]))
            if method == "textDocument/completion":
                server.pending[kwargs["id"]].set_result([])

        server._send.side_effect = send
        self.assertEqual(self.query()["state"], "running")
        self.assertTrue(entered.wait(5))
        return cancelled

    def test_completion_interrupts_same_file_pull(self):
        cancelled = self.blocked_pull()
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(self.server.assist, dict(action="completion", path=EMPTY, text="// editor",
                                                       line=0, character=0))
            try:
                self.assertTrue(cancelled.wait(5))
                self.assertEqual(task.result(5), dict(result=[]))
            finally:
                self.blocked.set_result(dict(items=[]))
        finish(self.server)
        methods = [c.kwargs["method"] for c in self.server._send.call_args_list]
        self.assertLess(methods.index("$/cancelRequest"), methods.index("textDocument/completion"))
        self.assertEqual(self.query()["failedModules"], [dict(modulePath=EMPTY, reason="open")])

    def test_write_keeps_baseline_during_background_pull(self):
        cancelled = self.blocked_pull()
        try:
            result = self.server.assist(dict(action="checkFile", saved=True, path=COMMON,
                revision=app.revision((self.root / COMMON).read_bytes()), before=dict(text="// previous"),
                checkDeadline=time.time() * 1000 + 20000))
            self.assertTrue(result["baseline"], result)
            self.assertTrue(cancelled.wait(5))
        finally:
            self.blocked.set_result(dict(items=[]))
        finish(self.server)
        self.assertEqual(self.query()["state"], "checked")
        self.assertEqual(self.server.buffer_users, 0)

    def test_panel_interrupts_push_and_gets_the_next_turn(self):
        server = self.server
        server.pull = False
        self.diagnose.side_effect = Documents._collect_diagnostics.__get__(server)
        started, closed = Event(), Event()
        pending = []

        def send(method, params):
            if method == "textDocument/didOpen":
                doc = params["textDocument"]
                future = server.reports[doc["uri"], doc["version"]]
                if not pending:
                    pending.append(future)
                    started.set()
                else:
                    future.set_result([])
            elif method == "textDocument/didClose":
                closed.set()

        server._send.side_effect = send
        self.assertEqual(self.query()["state"], "running")
        self.assertTrue(started.wait(5))
        with ThreadPoolExecutor(1) as pool:
            panel = pool.submit(server.assist, dict(action="checkFile", path=EMPTY))
            try:
                self.assertTrue(closed.wait(5))
                self.assertIn("items", panel.result(5))
            finally:
                pending[0].set_result([])
        finish(server)
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [EMPTY, EMPTY, COMMON])

    def test_background_waits_for_foreground_in_another_module(self):
        server = self.server
        started, release = self.hold(COMMON)
        waiting = Event()
        wait = server.buffer_gate.wait

        def observe(timeout=None):
            waiting.set()
            return wait(timeout)

        with ThreadPoolExecutor(1) as pool, patch.object(server.buffer_gate, "wait", observe):
            panel = pool.submit(server.assist, dict(action="checkFile", path=COMMON))
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.query()["state"], "running")
                self.assertTrue(waiting.wait(5))
                self.assertEqual(self.diagnose.call_count, 1)
            finally:
                release.set()
            self.assertIn("items", panel.result(5))
        finish(server)
        self.assertEqual([c.args[1] for c in self.diagnose.call_args_list], [COMMON, EMPTY])

    def test_stop_in_processes_only_cancels_mcp(self):
        with self.page() as page:
            page.evaluate("projects.showProcesses()")
            cancelled = self.blocked_pull()
            stop = page.locator('[data-chain="bsl-mcp-main"] .chainStop')
            try:
                stop.click()
                self.assertTrue(cancelled.wait(5))
            finally:
                self.blocked.set_result(dict(items=[]))
            finish(self.server)
            self.assertEqual(self.query()["state"], "cancelled")
            self.assertEqual(self.server.state, "ready")
            self.assertEqual(self.query(retry=True)["state"], "running")
            finish(self.server)
            self.assertEqual(self.query()["state"], "checked")

    def test_stop_while_server_starts_leaves_startup_alone(self):
        server = self.server
        server.state = "starting"
        self.assertEqual(self.query()["state"], "starting")
        scan, = self.ws.progress()["bslProcesses"]
        self.ws.stop_operation(scan["process"]["stopToken"])
        finish(server)
        self.assertFalse(server.problems.started.is_set())
        self.assertEqual(server.state, "starting")
        self.assertEqual(self.query()["state"], "cancelled")
        server.state = "ready"
        self.assertEqual(self.query(retry=True)["state"], "running")
        finish(server)
        self.assertEqual(self.query()["state"], "checked")


class Projects(McpArea):
    def test_agent_adds_attribute_then_checks_panel_before_watcher(self):
        from test_mcp_extension import configuration as configure, created
        root = self.folder / MAIN
        configure(root, MAIN)
        self.attach("configuration", root)
        self.assertNotIn("error", self.ask("create_metadata", MAIN, fqn="Catalog.Товары"))
        write(root, EMPTY, method("Показать"))
        server = self.ws.language(self.ws.resolve(EMPTY)[0])
        server.state, server.diagnostics, server.pull = "ready", True, True
        result = self.ask("apply_metadata_changes", MAIN, operations=[created("Catalog.Товары.Attribute.Цена",
                                                                              "Number(15,2)")])
        self.assertNotIn("error", result)
        self.assertIs(self.ws.language(server.dump), server)
        with patch("bsl_reload.QUIET", 0), patch.object(server.problems.metadata, "reload") as reload, \
                patch.object(server, "_send"), patch.object(server, "_collect_diagnostics", return_value=dict(items=[])), \
                patch("bsl_problems.inventory", wraps=inventory) as inventories:
            self.assertEqual(server.assist(dict(action="checkFile", path=EMPTY))["items"], [])
            reload.assert_not_called()
            self.assertIsNone(server.problems.worker)
            answer = self.ask("check_module", MAIN, modulePath=EMPTY, waitSeconds=0)
            self.assertEqual((answer["reason"], answer["retryAfterSeconds"]), ("metadataReload", 2))
            self.assertNotIn("total", answer)
            finish(server)
            reload.assert_called_once()
            self.assertEqual(self.ask("check_module", MAIN, modulePath=EMPTY)["state"], "checked")
            self.assertNotIn("error", self.ask("create_metadata", MAIN, fqn="Catalog.Цены"))
            self.assertEqual(self.ask("check_module", MAIN, modulePath=EMPTY)["state"], "checked")
            finish(server)
            self.assertEqual(reload.call_count, 2)
            inventories.assert_not_called()

    def test_no_loading_signal_restarts_and_reopens_editor(self):
        self.enterContext(patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=sys.executable))
        fake = Path(__file__).with_name("fake_analyzer.py")
        self.enterContext(patch.object(bsl_service, "command",
                                       lambda exe: [str(exe), "-X", "utf8", str(fake), str(self.folder)]))
        root = self.folder / MAIN
        configuration(root)
        write(root, COMMON, "// saved")
        self.attach("configuration", root)
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        self.ask(TOOL, MAIN)
        finish(server)
        draft = "// ОШИБКА"
        server.assist(dict(action="diagnostic", path=COMMON, text=draft, track=True))
        write(root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        with patch("bsl_reload.QUIET", 0), patch("bsl_reload.LOAD_TIMEOUT", 0):
            self.assertEqual(self.ask(TOOL, MAIN)["reason"], "metadataReload")
            finish(server)
        replacement = self.ws.language(server.dump)
        self.assertIsNot(server, replacement)
        self.assertTrue(replacement.problems.started.wait(10))
        self.assertEqual(replacement.versions[(root / COMMON).as_uri()][1], draft)
        self.assertEqual(self.ask(TOOL, MAIN)["state"], "running")
        finish(replacement)
        result = self.ask(TOOL, MAIN)
        self.assertEqual((result["draftModules"], result["byCode"]), (1, {"ОШИБКА": 1}))

    def test_extension_rechecks_base_module_and_reloads_base_xml(self):
        root, extra = self.folder / MAIN, self.folder / "Дополнение"
        configuration(root)
        configuration(extra, PURPOSE)
        self.attach("configuration", root)
        key = self.attach("extension", extra, owner="main")
        write(extra, COMMON, method("Показать"))
        server = self.ws.language(self.ws.resolve(prefix(key) + "Configuration.xml")[0])
        server.state, server.diagnostics, server.pull = "ready", True, True
        with patch.object(server, "_send") as send, patch.object(server, "_collect_diagnostics", return_value=dict(items=[])):
            self.assertEqual(self.ask(TOOL, extra.name)["state"], "running")
            finish(server)
            self.assertEqual(self.ask(TOOL, extra.name)["state"], "checked")
            write(root, COMMON, method("Изменить"))
            self.assertEqual(self.ask(TOOL, extra.name)["state"], "running")
            finish(server)
            send.assert_any_call(method="workspace/didChangeWatchedFiles",
                                 params=dict(changes=[dict(uri=(root / COMMON).as_uri(), type=1)]))
            self.assertEqual(self.ask(TOOL, extra.name)["state"], "checked")
            write(root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
            with patch("bsl_reload.QUIET", 0), patch.object(server.problems.metadata, "reload") as reload:
                self.assertEqual(self.ask(TOOL, extra.name)["reason"], "metadataReload")
                finish(server)
                reload.assert_called_once()
            result = self.ask(TOOL, extra.name)
            self.assertEqual((result["state"], result["uncheckedModules"]), ("checked", 0))
            with patch("source_guard.SourceGuard.observe"), patch("source_guard.SourceGuard.run"), patch("projects.BaseStatus"):
                self.ws.start_guard()
            self.ws.sources.notify("main", None)
            self.assertTrue(server.problems.metadata.dirty)
            self.assertIsNone(server.problems.worker)

    def test_unavailable_analyzer(self):
        root = self.folder / MAIN
        configuration(root)
        write(root, COMMON, "// Модуль")
        self.attach("configuration", root)
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.status()
        self.assertTrue(server.problems.started.wait(5))
        answer = self.ask(TOOL, MAIN)
        self.assertEqual(answer["state"], "missing")
        self.assertIn("ONEC_NO_LSP", answer["reason"])
        self.assertNotIn("total", answer)

    def test_extension_and_external_with_analyzer(self):
        self.enterContext(patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=sys.executable))
        fake = Path(__file__).with_name("fake_analyzer.py")
        self.enterContext(patch.object(bsl_service, "command",
                                       lambda exe: [str(exe), "-X", "utf8", str(fake), str(self.folder)]))
        root = self.folder / MAIN
        configuration(root)
        self.attach("configuration", root)
        extra = root / "Дополнение"
        configuration(extra, PURPOSE)
        write(extra, COMMON, "// ОШИБКА")
        extension = self.attach("extension", extra, owner="main")
        outer = root / "Обработки"
        write(outer, OUTER, "// ВНИМАНИЕ")
        write(outer, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        external = self.attach("external", outer / "Обмен.xml", owner="main")
        for key, project, code in (("main", MAIN, None), (extension, extra.name, "ОШИБКА"),
                                   (external, "Обмен", "ВНИМАНИЕ")):
            data = self.ask(TOOL, project)
            self.assertIn(data["state"], ("starting", "running"))
            finish(self.ws.language(self.ws.resolve(prefix(key) + "Configuration.xml")[0]))
            result = self.ask(TOOL, project)
            self.assertEqual(result["state"], "checked", result)
            self.assertEqual(result["byCode"], {code: 1} if code else {})

    def test_direct_open(self):
        root = self.folder / "Прямая"
        configuration(root)
        write(root, COMMON, "// Модуль")
        write(root, ".metadata/BetterTools/cache.bsl", "// Служебный файл")
        with patch.object(bsl_service.LanguageServer, "_send"):
            server = bsl_service.LanguageServer(app.Dump(root))
            self.addCleanup(server.close)
            server.state, server.diagnostics, server.pull = "ready", True, True
            with patch.object(server, "_collect_diagnostics", return_value=dict(items=[])):
                self.assertEqual(server.problems.request({}, set())["state"], "running")
                finish(server)
                data = server.problems.request({}, set())
                self.assertEqual((data["state"], data["checkedModules"], data["total"]), ("checked", 1, 0))
