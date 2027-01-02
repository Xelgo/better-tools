"""Fragment writes and diagnostics through MCP stdio, the workspace server and the shared writer."""

import codecs
from concurrent.futures import Future, ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
import time
from urllib.parse import quote
import unittest
from unittest.mock import patch

from test_mcp_attribute_rename import APP, client
from test_mcp_modules import COMMON, OUTER, PURPOSE, McpArea, app, bsl_service, descriptor, method, write

EDIT = "edit_module_source"
WHOLE = "write_module_source"
METHOD = "edit_module_method"


def configuration(root, purpose=""):
    write(root, "Configuration.xml", descriptor("Configuration", root.name, "<CommonModule>Общий</CommonModule>", purpose))
    write(root, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))


def remark(line, code, severity=2, end=None, message="Пример"):
    return dict(code=code, message=message, severity=severity, range=dict(
        start=dict(line=line - 1, character=0), end=dict(line=(end or line) - 1, character=1)))


class CheckAfterWrite(McpArea):
    def setUp(self):
        super().setUp()
        root = self.folder / "Учёт"
        configuration(root)
        self.file = root / COMMON
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.attach("configuration", root)
        self.address = dict(projectName=root.name, modulePath=COMMON)
        self.server = self.ws.language(self.ws.resolve(COMMON)[0])
        self.server.state, self.server.diagnostics = "ready", True
        self.uri = self.file.as_uri()
        self.enterContext(patch.object(self.server, "_send"))
        self.diagnose = self.enterContext(patch.object(self.server, "_diagnose"))

    def save(self, tool, **args):
        revision = self.ask("read_module_source", self.address["projectName"], modulePath=COMMON)["revision"]
        reply, = self.call((tool, dict(self.address, revision=revision, check=True, **args)))
        self.assertTrue(reply["saved"])
        self.assertEqual(reply["revision"], reply["check"]["revision"])
        self.assertNotIn("before", reply)
        self.assertNotIn("lineMap", reply)
        return reply["check"]

    def test_deleted_method_declaration_and_semicolon(self):
        caller = method("Вызов", "\tРасчёт();\n")
        for tool, old, args, code, line, severity in [
            (METHOD, method("Расчёт") + caller, dict(action="delete", name="Расчёт"), "UnresolvedBareCall", 2, 2),
            (EDIT, "Перем А;\n" + method("Вызов", "\tБ = А;\n"),
             dict(edits=[dict(startLine=1, endLine=1, newText="")]), "UnresolvedName", 2, 2),
            (WHOLE, "А = 1\n;\nБ = 2;", dict(source="А = 1\nБ = 2;"), "SemicolonPresence", 1, 3),
        ]:
            with self.subTest(code=code):
                self.file.write_bytes(old.encode("utf-8-sig"))
                self.diagnose.reset_mock()
                self.diagnose.side_effect = [dict(items=[remark(line, code, severity)]), dict(items=[])]
                result = self.save(tool, **args)
                self.assertTrue(result["baseline"])
                row, = result["diagnostics"]
                self.assertEqual((row["code"], row["line"], row["new"]), (code, line, True))
                self.assertNotIn("changed", row)
                self.assertEqual([c.args[2] for c in self.diagnose.call_args_list],
                                 [self.file.read_text("utf-8-sig"), old])
                self.assertNotIn(self.uri, self.server.versions)

    def test_shift_duplicates_and_draft(self):
        self.file.write_bytes(b"a\nb\nc")
        self.server.versions[self.uri] = (1, "// draft")
        self.diagnose.side_effect = [
            dict(items=[remark(2, "Unused"), remark(4, "Unused"), remark(4, "Unused")]),
            dict(items=[remark(3, "Unused")]),
            dict(items=[remark(3, "Unused"), remark(5, "Unused"), remark(5, "Unused")]),
            dict(items=[remark(2, "Unused"), remark(4, "Unused"), remark(4, "Unused")]),
        ]
        result = self.save(WHOLE, source="first\na\nb\nc")
        group, = result["diagnostics"]
        self.assertEqual((group["new"], group["lines"], result["hidden"]), (True, [[2, 1], [4, 1]], 1))
        self.assertEqual(self.server.versions[self.uri][1], "// draft")
        result = self.save(EDIT, edits=[dict(startLine=1, endLine=0, newText="// extra")])
        self.assertEqual((result["baseline"], result["shown"], result["hidden"]), (True, 0, 3))
        self.assertEqual(self.diagnose.call_count, 4)
        self.assertEqual(self.diagnose.call_args.args[2], "first\na\nb\nc")
        self.assertEqual(self.server.versions[self.uri][1], "// draft")

    def test_changed_ranges_are_always_visible(self):
        for tool, args in [
            (METHOD, dict(action="replace", name="Расчёт", source=method("Расчёт", "А();\nБ();\nВ()\n"))),
            (EDIT, dict(edits=[dict(startLine=2, endLine=4, newText="А();\nБ();\nВ()")])),
            (WHOLE, dict(source=method("Расчёт", "А();\nБ();\nВ()\n"))),
        ]:
            with self.subTest(tool=tool):
                self.file.write_bytes(method("Расчёт", "А()\nБ();\nВ();\n").encode())
                rows = [remark(1, "Spans", 4, end=2), remark(4, "SemicolonPresence", 3),
                        remark(4, "Style", 3), remark(4, "Warning")]
                previous = [remark(2, "SemicolonPresence", 3), rows[0], *rows[2:]]
                self.diagnose.side_effect = [dict(items=rows), dict(items=previous)]
                result = self.save(tool, **args)
                self.assertTrue(result["baseline"])
                self.assertEqual(result["shown"], 4)
                self.assertEqual({d["code"]: d["line"] for d in result["diagnostics"]},
                                 {"Spans": 1, "SemicolonPresence": 4, "Style": 4, "Warning": 4})
                self.assertTrue(all(d["changed"] and "new" not in d for d in result["diagnostics"]))

    def test_changed_semicolon_before_old_errors_at_limit(self):
        for count in (100, 101):
            with self.subTest(errors=count):
                prefix = "// old\n" * 499
                self.file.write_bytes((prefix + method("Расчёт", "А()\nБ();\n")).encode())
                errors = [remark(i, "OldError", 1) for i in range(1, count + 1)]
                self.diagnose.side_effect = [
                    dict(items=[*errors, remark(502, "SemicolonPresence", 3)]),
                    dict(items=[*errors, remark(501, "SemicolonPresence", 3)]),
                ]
                result = self.save(METHOD, action="replace", name="Расчёт", source=method("Расчёт", "А();\nБ()\n"))
                self.assertTrue(result["baseline"])
                self.assertEqual((result["shown"], result["hidden"]), (100, count - 99))
                self.assertEqual(result["hiddenBySeverity"], dict(error=count - 99, warning=0, info=0, hint=0))
                self.assertNotIn("hiddenChanged", result)
                row, old = result["diagnostics"]
                self.assertEqual((row["code"], row["line"], row["changed"]), ("SemicolonPresence", 502, True))
                self.assertNotIn("new", row)
                self.assertEqual(old["lines"], [[i, 1] for i in range(1, 100)])

    def test_hidden_changed_and_new_overlap(self):
        self.file.write_bytes(b"old\n" + b"same\n" * 100)
        self.diagnose.side_effect = [
            dict(items=[remark(1, "SemicolonPresence", 3), remark(1, "Style", 4),
                        *(remark(i, "NewError", 1) for i in range(2, 102))]),
            dict(items=[remark(1, "SemicolonPresence", 3)]),
        ]
        result = self.save(EDIT, edits=[dict(oldText="old", newText="new")])
        self.assertEqual((result["shown"], result["hidden"]), (100, 2))
        self.assertEqual((result["hiddenNew"], result["hiddenChanged"]), (1, 2))
        self.assertEqual(result["hiddenBySeverity"], dict(error=0, warning=0, info=1, hint=1))
        row, = result["diagnostics"]
        self.assertEqual((row["code"], row["new"]), ("NewError", True))

    def test_distant_edits_and_repeated_messages(self):
        for tool in (EDIT, WHOLE):
            with self.subTest(tool=tool):
                lines = [str(i) for i in range(1, 601)]
                if tool == EDIT:
                    lines[10:589] = ["same"] * 579
                self.file.write_bytes("\n".join(lines).encode())
                lines[9] = "ten"
                lines.insert(589, "extra")
                self.diagnose.side_effect = [
                    dict(items=[remark(i, "Same") for i in (401, 501, 600)]),
                    dict(items=[remark(i, "Same") for i in (501, 599)]),
                ]
                args = dict(source="\n".join(lines)) if tool == WHOLE else dict(edits=[
                    dict(startLine=590, endLine=589, newText="extra"), dict(oldText="10\n", newText="ten\n")])
                result = self.save(tool, **args)
                row, = result["diagnostics"]
                self.assertEqual((row["line"], row["new"], result["hidden"]), (401, True, 2))
                self.assertNotIn("changed", row)

    def test_all_maps_repeated_lines_beyond_the_first_twenty_ranges(self):
        self.file.write_bytes(b"M\ncall\n" * 100)
        self.diagnose.side_effect = [dict(items=[remark(270, "Same"), remark(273, "Same")]),
                                     dict(items=[remark(182, "Same")])]
        result = self.save(EDIT, edits=[dict(oldText="M", newText="x\ny", all=True)])
        row, = result["diagnostics"]
        self.assertEqual((row["line"], row["new"], result["hidden"]), (270, True, 1))
        self.assertNotIn("changed", row)

    def test_deleted_method_with_separator_keeps_the_right_occurrence(self):
        self.file.write_bytes((method("Первый", "А();\n") + "\n" + method("Второй", "А();\n")
                               + "\n" + method("Третий", "А();\n")).encode())
        self.diagnose.side_effect = [dict(items=[remark(2, "Same"), remark(6, "Same")]),
                                     dict(items=[remark(6, "Same"), remark(10, "Same")])]
        result = self.save(METHOD, action="delete", name="Второй")
        row, = result["diagnostics"]
        self.assertEqual((row["line"], row["new"], result["hidden"]), (2, True, 1))

    def test_whole_write_cannot_choose_between_duplicate_lines(self):
        for before, after, old, copies in [
            ("call\nx\na", "call\ncall\nx\nb", 1, [1, 2]),
            ("a\nx\ncall", "b\nx\ncall\ncall", 3, [3, 4]),
        ]:
            with self.subTest(before=before):
                self.file.write_bytes(before.encode())
                self.diagnose.side_effect = [dict(items=[remark(i, "Same") for i in copies]),
                                             dict(items=[remark(old, "Same")])]
                result = self.save(WHOLE, source=after)
                group, = result["diagnostics"]
                self.assertTrue(group["changed"])
                self.assertEqual(group["lines"], [[i, 1] for i in copies])
                self.assertEqual(result["hidden"], 0)

    def test_only_measurement_text_is_ignored_at_the_same_place(self):
        self.file.write_bytes(b"a\nb\nc")
        codes = ("MethodSize", "CognitiveComplexity", "CyclomaticComplexity", "UnresolvedName")
        previous = [remark(1, code, message="Value 250") for code in codes]
        current = [remark(1, code, message="Value 251") for code in codes]
        moved = remark(1, "MethodSize", message="Value 251")
        moved["range"]["start"]["character"] = 1
        self.diagnose.side_effect = [dict(items=[moved, *current]), dict(items=previous)]
        result = self.save(EDIT, edits=[dict(startLine=2, endLine=1, newText="extra")])
        self.assertEqual([(d["code"], d["column"], d["new"]) for d in result["diagnostics"]],
                         [("UnresolvedName", 1, True), ("MethodSize", 2, True)])
        self.assertEqual(result["hidden"], 3)

    def test_other_file_can_invalidate_a_disk_report(self):
        self.file.write_bytes(b"Call()\n// old")
        other = self.file.with_name("Other.bsl")
        other.write_bytes(b"Call")

        def report(*args):
            return dict(items=[] if other.read_bytes() == b"Call" else [remark(1, "UnresolvedBareCall")])

        self.diagnose.side_effect = report
        page, = self.call(("check_module", self.address))
        self.assertEqual(page["total"], 0)
        other.write_bytes(b"Other")
        result = self.save(EDIT, edits=[dict(oldText="old", newText="new")])
        self.assertEqual((result["baseline"], result["shown"], result["hidden"]), (True, 0, 1))
        self.assertEqual(self.diagnose.call_args.args[2], "Call()\n// old")

    def test_settings_change_during_comparison(self):
        self.file.write_bytes(b"a\nb")

        def report(uri, rel, text, check):
            if text == "a\nb":
                setattr(self.server, field, value)
            return dict(items=[remark(1, "Warning")])

        self.diagnose.side_effect = report
        for field, value in [("disabled", frozenset({"Style"})), ("severity", {"Style": 2}),
                             ("platform", dict(version="8.3.25"))]:
            with self.subTest(field=field):
                self.file.write_bytes(b"a\nb")
                result = self.save(WHOLE, source="a\nc")
                self.assertEqual((result["baseline"], result["shown"]), (False, 1))

    def test_deleted_occurrence_does_not_mask_another(self):
        self.file.write_bytes(b"a\nb")
        self.diagnose.side_effect = [
            dict(items=[remark(1, "Same"), remark(1, "Other"), remark(1, "Level", 3)]),
            dict(items=[remark(1, "Same"), remark(2, "Before"), remark(2, "Level", 2)]),
        ]
        result = self.save(WHOLE, source="b\nc")
        self.assertEqual([d["code"] for d in result["diagnostics"]], ["Same", "Other", "Level"])
        self.assertTrue(all(d["new"] and "changed" not in d for d in result["diagnostics"]))

    def test_no_base_and_range_intersection(self):
        self.server.versions[self.uri] = (1, "// draft")
        items = [remark(1, "UnresolvedName"), remark(2, "SemicolonPresence", 3), remark(2, "Other", 3),
                 remark(2, "Spans", 4, end=5), remark(1, "OldHint", 4)]
        self.diagnose.side_effect = [dict(items=items), dict(items=items), TimeoutError(), dict(items=items)]
        created = self.save(WHOLE, source="a\nb\nc\nd\ne")
        self.assertEqual((created["baseline"], created["shown"]), (False, 5))
        # The old text times out. Keep the completed check and restore the draft.
        self.file.write_bytes(b"a\nb\nc\nx\ne")
        result = self.save(EDIT, edits=[dict(oldText="e", newText="f")])
        self.assertFalse(result["baseline"])
        self.assertEqual({d["code"]: d.get("changed") for d in result["diagnostics"]},
                         {"UnresolvedName": None, "SemicolonPresence": None, "Spans": True})
        self.assertFalse(any("new" in d for d in result["diagnostics"]))
        self.assertEqual(result["hiddenBySeverity"], dict(error=0, warning=0, info=1, hint=1))
        self.assertEqual(self.server.versions[self.uri][1], "// draft")
        page, = self.call(("check_module", dict(self.address, ranges=[[5, 5]])))
        self.assertEqual([d["code"] for d in page["diagnostics"]], ["Spans"])

    def test_character_limit(self):
        self.file.write_bytes(b"old")
        items = [remark(i, "Large", 3, message=str(i) + '"' * 500) for i in range(1, 4001)]
        self.diagnose.side_effect = [dict(items=items), dict(items=[])]
        result = self.save(WHOLE, source="new\n" * 4000)
        self.assertLess(len(json.dumps(result, ensure_ascii=False)), 20000)
        self.assertGreater(result["shown"], 0)
        self.assertLess(result["shown"], 20)
        self.assertEqual(result["total"], 4000)
        self.assertEqual(result["hiddenNew"], 4000 - result["shown"])
        self.assertEqual(result["hiddenChanged"], result["hiddenNew"])
        self.assertEqual(result["hiddenBySeverity"]["info"], result["hiddenNew"])
        self.assertIn("check_module", result["hint"])

    def test_long_message_in_the_middle_does_not_stop_the_list(self):
        self.file.write_bytes(b"old")
        rows = [remark(i, "Warning", message="x" * 30000 if i == 2 else str(i)) for i in range(1, 53)]
        self.diagnose.side_effect = [dict(items=rows), dict(items=[]), dict(items=rows)]
        result = self.save(WHOLE, source="a\n" * 52)
        self.assertEqual((result["shown"], result["hidden"]), (52, 0))
        self.assertEqual(result["diagnostics"][-1]["line"], 52)
        self.assertTrue(result["diagnostics"][1]["truncated"])
        self.assertEqual(len(result["diagnostics"][1]["message"]), 2000)
        self.assertIn("check_module", result["hint"])
        page, = self.call(("check_module", self.address))
        self.assertEqual(len(page["diagnostics"][1]["message"]), 30000)

    def test_busy_project_check_can_finish_before_the_baseline(self):
        self.file.write_bytes(b"a\nb")
        self.diagnose.return_value = dict(items=[remark(1, "Same")])
        other = self.server._buffers()
        other.__enter__()

        def finish(predicate, timeout):
            self.assertFalse(predicate())
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, 1)
            with self.server._buffers(wait=False) as admitted:
                self.assertFalse(admitted)
            other.__exit__(None, None, None)
            return predicate()

        with patch.object(self.server.buffer_gate, "wait_for", side_effect=finish) as waiting:
            result = self.save(WHOLE, source="a\nc")
            waiting.assert_called_once()
        self.assertEqual((result["baseline"], result["shown"]), (True, 0))
        self.assertEqual(self.server.buffer_users, 0)

    def test_two_active_writes_take_turns_comparing(self):
        other = self.file.with_name("Other.bsl")
        server = self.server
        first_ready, second_ready, reserving = Event(), Event(), Event()
        wait = server.buffer_gate.wait
        previews = []

        def observe(timeout):
            reserving.set()
            return wait(timeout)

        def report(uri, rel, text, check):
            if text == "first":
                first_ready.set()
                self.assertTrue(second_ready.wait(5))
            elif text == "second":
                second_ready.set()
                self.assertTrue(reserving.wait(5))
            else:
                self.assertEqual(server.buffer_users, 1)
                previews.append(text)
            return dict(items=[])

        def check(file, text):
            file.write_bytes(text.encode())
            return server.assist(dict(action="checkFile", saved=True, path=Path(COMMON).with_name(file.name).as_posix(),
                                      revision=app.revision(file.read_bytes()), before=dict(text="old " + text),
                                      checkDeadline=time.time() * 1000 + 20000))

        self.diagnose.side_effect = report
        with patch.object(server.buffer_gate, "wait", observe), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(check, self.file, "first")
            self.assertTrue(first_ready.wait(5))
            second = pool.submit(check, other, "second")
            self.assertTrue(first.result(10)["baseline"])
            self.assertTrue(second.result(10)["baseline"])
        self.assertEqual(previews, ["old first", "old second"])
        self.assertEqual(server.buffer_users, 0)
        self.assertIsNone(server.cancel_baseline)

    def test_comparison_wait_reserves_time_for_the_saved_report(self):
        self.file.write_bytes(b"new")
        server = self.server
        other = Future()
        self.addCleanup(server._release_baseline)

        def report(*args):
            server.cancel_baseline = other
            return dict(items=[remark(1, "Warning")])

        def expire(predicate, timeout):
            self.assertFalse(predicate())
            self.assertEqual(timeout, 0.25)
            self.assertEqual(server.buffer_users, 0)
            clock.monotonic.return_value = timeout
            return False

        self.diagnose.side_effect = report
        with patch("bsl_documents.time") as clock, patch.object(server.buffer_gate, "wait_for", side_effect=expire) as wait:
            clock.time.return_value = 100
            clock.monotonic.return_value = 0
            result = server.assist(dict(action="checkFile", saved=True, path=COMMON, revision=app.revision(b"new"),
                                        before=dict(text="old"), checkDeadline=101250))
            wait.assert_called_once()
        self.assertFalse(result["baseline"])
        self.assertEqual(result["items"], [remark(1, "Warning")])
        self.assertIs(server.cancel_baseline, other)
        self.assertEqual(server.buffer_users, 0)

    def overlapping_writes(self, outcome="complete"):
        other = self.file.with_name("Other.bsl")
        self.file.write_bytes(b"old")
        other.write_bytes(b"before")
        server = self.server
        server.pull = True
        server.versions[self.uri] = (1, "// draft")
        server.versions[other.as_uri()] = (2, "// other draft")
        comparing, waiting = Event(), Event()
        wait = server.buffer_gate.wait

        def observe_wait(timeout):
            waiting.set()
            return wait(timeout)

        def report(uri, rel, text, check):
            if text == "old":
                return server._request("textDocument/diagnostic", {}, check=check)
            if uri != self.uri:
                self.assertNotEqual(server.versions[self.uri][1], "old")
            return dict(items=[] if text == "before" else [remark(1, "Warning")])

        def save(file, text):
            args = dict(self.address, modulePath=Path(COMMON).with_name(file.name).as_posix(),
                        revision=app.revision(file.read_bytes()), source=text, check=True)
            reply, = self.call((WHOLE, args))
            self.assertTrue(reply["saved"], reply)
            self.assertEqual(reply["revision"], app.revision(file.read_bytes()))
            return reply["check"]

        self.diagnose.side_effect = report
        server._send.side_effect = lambda **msg: comparing.set() if "id" in msg else None
        # Starting the second MCP process must not consume the first comparison's two seconds.
        with patch("bsl_documents.time") as clock, patch.object(server.buffer_gate, "wait", observe_wait), \
                ThreadPoolExecutor(max_workers=2) as pool:
            clock.time.side_effect = time.time
            clock.monotonic.return_value = 0
            first = pool.submit(save, self.file, "new")
            self.assertTrue(comparing.wait(10))
            pending, = server.pending.values()
            try:
                second = pool.submit(save, other, "after")
                self.assertTrue(waiting.wait(10))
                self.assertFalse(server.documents[other.as_uri()].locked())
                self.assertEqual(server.buffer_users, 1)
            finally:
                if outcome == "fail":
                    server._fail("Analyzer closed")
                    pending.set_exception(RuntimeError("Analyzer closed"))
                elif outcome == "interrupt":
                    server.assist(dict(action="close", path=Path(COMMON).with_name("Editor.bsl").as_posix()))
                else:
                    pending.set_result(dict(items=[]))
            checks = first.result(10), second.result(10)
        self.assertEqual(server.versions[self.uri][1], "// draft")
        self.assertEqual(server.versions[other.as_uri()][1], "// other draft")
        self.assertFalse(server.pending)
        self.assertIsNone(server.cancel_baseline)
        self.assertEqual(server.buffer_users, 0)
        self.assertFalse(any(lock.locked() for lock in server.documents.values()))
        return checks

    def test_two_writes_compare_different_modules(self):
        for check in self.overlapping_writes():
            self.assertEqual(check["state"], "checked")
            self.assertTrue(check["baseline"])
            row, = check["diagnostics"]
            self.assertTrue(row["new"] and row["changed"])

    def test_same_module_editor_then_waiting_write_then_next_reader(self):
        server = self.server
        self.file.write_bytes(b"disk")
        read = dict(action="checkFile", saved=True, path=COMMON)
        write = dict(read, checkDeadline=time.time() * 1000 + 20000, revision=app.revision(b"disk"))
        editor = dict(action="diagnostic", path=COMMON, text="draft")
        order = []
        started, release, waiting = Event(), Event(), Event()
        wait = server.buffer_gate.wait

        def observe(timeout=None):
            waiting.set()
            return wait(timeout)

        def report(uri, rel, text, check=None):
            order.append("write" if check else text)
            if len(order) == 1:
                started.set()
                self.assertTrue(release.wait(10))
            self.assertEqual(server.versions[uri][1], text)
            return dict(items=[remark(1, text)])

        self.diagnose.side_effect = report
        with patch.object(server.buffer_gate, "wait", observe), ThreadPoolExecutor(max_workers=4) as pool:
            first = pool.submit(server.assist, read.copy())
            queued = []
            try:
                self.assertTrue(started.wait(10))
                for request in (write, editor, read):
                    waiting.clear()
                    queued.append(pool.submit(server.assist, request))
                    self.assertTrue(waiting.wait(5))
                self.assertEqual(server.buffer_users, 1)
            finally:
                release.set()
            results = [task.result(10) for task in [first, *queued]]
        self.assertEqual(order, ["disk", "draft", "write", "disk"])
        self.assertEqual([r["items"][0]["code"] for r in results], ["disk", "disk", "draft", "disk"])
        self.assertEqual(server.versions[self.uri][1], "draft")
        self.assertEqual(server.buffer_users, 0)

    def test_same_module_wait_uses_remaining_deadline(self):
        self.file.write_bytes(b"disk")
        body = dict(action="checkFile", saved=True, path=COMMON, revision=app.revision(b"disk"), checkDeadline=100250)
        with self.server._buffers(self.uri), patch("bsl_documents.time") as clock, \
                patch.object(self.server.buffer_gate, "wait_for", return_value=False) as waiting:
            clock.time.return_value = 100
            clock.monotonic.return_value = 0
            self.assertEqual(self.server.assist(body), dict(state="timeout"))
            waiting.assert_called_once()
            self.assertEqual(waiting.call_args.kwargs["timeout"], 0.25)
            self.assertEqual(self.server.buffer_users, 1)
            self.assertFalse(self.server.documents[self.uri].checks)
        self.diagnose.assert_not_called()

    def test_waiting_write_compares_after_editor_interrupts(self):
        first, second = self.overlapping_writes("interrupt")
        self.assertFalse(first["baseline"])
        self.assertTrue(second["baseline"])
        self.assertIn("$/cancelRequest", [call.kwargs["method"] for call in self.server._send.call_args_list])

    def test_analyzer_stops_while_another_write_waits(self):
        first, second = self.overlapping_writes("fail")
        self.assertFalse(first["baseline"])
        self.assertEqual(second["state"], "failed")
        self.assertEqual(self.diagnose.call_count, 2)

    def test_write_deadline_expires_waiting_for_comparison(self):
        self.file.write_bytes(b"new")
        body = dict(path=COMMON, action="checkFile", saved=True, revision=app.revision(b"new"),
                    before=dict(text="old"), checkDeadline=100250)
        self.server.cancel_baseline = Future()
        self.addCleanup(self.server._release_baseline)
        with patch("bsl_documents.time") as clock, patch.object(self.server.buffer_gate, "wait_for") as waiting:
            clock.time.return_value = 100
            clock.monotonic.return_value = 0

            def expire(predicate, timeout):
                self.assertFalse(predicate())
                self.assertEqual(timeout, 0.25)
                clock.monotonic.return_value = timeout
                return False

            waiting.side_effect = expire
            self.assertEqual(self.server.assist(body), dict(state="timeout"))
            waiting.assert_called_once()
        self.assertFalse(self.server.cancel_baseline.done())
        self.assertEqual(self.server.buffer_users, 0)
        self.server._send.assert_not_called()
        self.diagnose.assert_not_called()

    def test_editor_interrupts_only_the_optional_check(self):
        self.file.write_bytes(b"old")
        self.server.versions[self.uri] = (1, "// draft")
        readers = []

        other = self.file.with_name("Other.bsl")
        other.write_bytes(b"editor")

        def editor():
            return self.server.assist(dict(action="completion", path=Path(COMMON).with_name(other.name).as_posix(),
                                           text="editor", line=0, character=0))["result"]

        def report(uri, rel, text, check):
            if text == "old":
                readers.append(pool.submit(editor))
                with self.assertRaises(TimeoutError):
                    check.result(Future())
                self.assertTrue(check.cancel.done())
                raise TimeoutError
            return dict(items=[remark(1, "Warning")])

        self.diagnose.side_effect = report
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(
                self.server, "_request", side_effect=lambda *args: self.server.versions[self.uri][1]):
            result = self.save(WHOLE, source="new")
        self.assertEqual((result["baseline"], result["shown"]), (False, 1))
        self.assertIn(readers[0].result(), ("new", "// draft"))
        self.assertEqual(self.server.versions[self.uri][1], "// draft")
        self.assertEqual(self.server.buffer_users, 0)

    def test_local_rules_run_after_the_temporary_buffer_is_restored(self):
        self.file.write_bytes(b"old")
        self.server.pull = True
        self.diagnose.side_effect = self.server._collect_diagnostics
        buffers = []

        def local(text, *args, **kwargs):
            with self.server._buffers(wait=False) as available:
                buffers.append((text, self.server.versions[self.uri][1], available))
            return []

        with patch.object(self.server, "_request", return_value=dict(items=[])), patch("module_rules.check", local):
            self.assertTrue(self.save(WHOLE, source="new")["baseline"])
        self.assertEqual(buffers, [("new", "new", True), ("old", "new", True)])

    def test_previous_text_is_private_and_cancelled_within_deadline(self):
        self.file.write_bytes(b"old")
        self.server.pull = True
        self.server.versions[self.uri] = (1, "// draft")
        clocks = []

        def report(uri, rel, text, check):
            clocks.append(check.deadline)
            if text == "old":
                # Even another document cannot start a check against the temporary buffer.
                with self.server._buffers(wait=False) as available:
                    self.assertFalse(available)
                return self.server._request("textDocument/diagnostic", {}, check=check)
            return dict(items=[remark(1, "SemicolonPresence", 3)])

        self.diagnose.side_effect = report
        with patch("bsl_documents.time") as clock, patch("bsl_documents.wait") as waiting:
            clock.time.side_effect = time.time
            clock.monotonic.return_value = 0

            def expire(*args, **kwargs):
                clock.monotonic.return_value = clocks[-1]

            waiting.side_effect = expire
            result = self.save(WHOLE, source="new")
            waiting.assert_called_once()
        self.assertLess(clocks[1], clocks[0])
        self.assertLessEqual(clocks[1], 2)
        self.assertLessEqual(clocks[0], 20)
        self.assertEqual([c.kwargs["method"] for c in self.server._send.call_args_list],
                         ["textDocument/didChange", "textDocument/didChange", "textDocument/diagnostic",
                          "$/cancelRequest", "textDocument/didChange", "textDocument/didChange"])
        self.assertFalse(result["baseline"])
        self.assertEqual(result["diagnostics"][0]["code"], "SemicolonPresence")
        self.assertEqual(self.server.versions[self.uri][1], "// draft")
        self.assertFalse(self.server.pending)

    def test_retry_limit_and_older_reader(self):
        self.file.write_bytes(b"x")
        items = [remark(1, "Info", 3), remark(1, "Warning"), remark(1, "SemicolonPresence", 3)]
        with patch.object(app, "module_update", return_value=(b"y", {})), \
                patch.object(self.server, "assist", side_effect=[dict(state="ready"), dict(
                    items=items, revision=sha256(b"y").hexdigest())]):
            result = self.save(WHOLE, source="y")
        self.assertFalse(result["changesKnown"])
        self.assertFalse(result["baseline"])
        self.assertEqual(result["shown"], 3)
        self.assertEqual(result["diagnostics"][0]["code"], "SemicolonPresence")
        self.assertFalse(any("changed" in d or "new" in d for d in result["diagnostics"]))
        ranges = [dict(count=1, ranges=[dict(startLine=1, endLine=1)])]
        self.diagnose.return_value = dict(items=items)
        with patch.object(app, "module_update", return_value=(b"z", {"edits": ranges})):
            legacy = self.save(EDIT, edits=[dict(oldText="y", newText="z")])
        self.assertFalse(legacy["baseline"])
        self.assertEqual(legacy["shown"], 3)
        self.diagnose.assert_called_once()
        self.diagnose.return_value = dict(items=[remark(1, "ParseError", 1, message="x" * 21000)] + items)
        options = dict(self.address, important=True)
        full, page, tail = self.call(("check_module", options), ("check_module", dict(options, limit=1)),
                                     ("check_module", dict(options, offset=1)))
        self.assertEqual([d["code"] for d in full["diagnostics"]], ["ParseError", "SemicolonPresence", "Warning"])
        self.assertIsNone(full["nextOffset"])
        self.assertLess(len(json.dumps(page)), 20000)
        self.assertTrue(page["diagnostics"][0]["truncated"])
        self.assertEqual(page["nextOffset"], 1)
        self.assertEqual([d["code"] for d in tail["diagnostics"]], ["SemicolonPresence", "Warning"])
        self.assertIsNone(tail["nextOffset"])

    def test_large_middle_does_not_use_quadratic_matcher(self):
        from module_edits import changed_lines
        from base64 import b64decode
        lines = [str(i) for i in range(20000)]
        edited = [line if i % 2 else "x" for i, line in enumerate(lines)]
        with patch("difflib.SequenceMatcher", side_effect=AssertionError):
            bits = b64decode(changed_lines("\n".join(lines).encode(), "\n".join(edited + ["end"])))
        self.assertEqual(sum(b.bit_count() for b in bits), 10001)
        self.assertTrue(all(bool(bits[i // 8] & (1 << (i % 8))) == bool(i % 2) for i in range(1, 20002)))


@unittest.skipUnless(all(any((p / "node_modules" / package / "package.json").is_file() for p in (APP, *APP.parents))
                         for package in ("@modelcontextprotocol/server", "zod")), "Requires the MCP SDK")
class EditModuleSource(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "Учёт"
        configuration(self.root)
        write(self.root, COMMON, method("Расчёт", "\tСумма = 1;\n"))
        self.file = self.root / COMMON
        self.attach("configuration", self.root)
        self.mcp = self.enterContext(client(self.origin, self.key))
        self.address = dict(projectName=self.root.name, modulePath=COMMON)

    def read(self):
        return self.mcp.call("read_module_source", **self.address)

    def change(self, *edits, check=False):
        return self.mcp.call(EDIT, **self.address, revision=self.read()["revision"], edits=edits, check=check)

    def reject(self, revision, edits):
        args = dict(self.address, revision=revision, edits=edits, check=True)
        reply = self.mcp.request("tools/call", dict(name=EDIT, arguments=args))
        self.assertTrue(reply["isError"], reply)
        return reply["content"][0]["text"]

    def test_tools_and_guide(self):
        status = self.mcp.call("get_server_status")
        self.assertEqual(set(status["tools"]), self.mcp.tools)
        for name in (EDIT, METHOD, WHOLE):
            self.assertIn(name, self.mcp.tools)
            guide = self.mcp.call("get_tool_guide", toolName=name)
            self.assertIn("Пример", guide["description"])
            example = json.loads(guide["description"].split("Пример ", 1)[1].removesuffix("."))
            if name == METHOD:
                self.assertEqual(example["action"], "add")
            if name != EDIT:
                self.assertIn("КонецПроцедуры", example["source"])
            self.assertIn("check", guide["schema"]["properties"])
            self.assertNotIn("check", guide["schema"]["required"])
            if name == EDIT:
                edits = guide["schema"]["properties"]["edits"]
                self.assertEqual((edits["minItems"], edits["maxItems"]), (1, 50))
                self.assertIn("endLine", guide["description"])
            if name == WHOLE:
                self.assertIn(EDIT, guide["description"])

    def test_batch_uses_one_revision_and_returns_final_lines(self):
        self.file.write_bytes("один\r\nдва\nтри\rчетыре\nпять".encode("utf-8-sig"))
        with patch.object(app, "commit", wraps=app.commit) as publish:
            result = self.change(dict(startLine=5, endLine=5, newText="конец"),
                                 dict(oldText="один", newText="пять\nдва"),
                                 dict(startLine=2, endLine=3, newText="новая\n"),
                                 dict(startLine=4, endLine=3, newText="вставка"))
            publish.assert_called_once()
        self.assertEqual(self.file.read_bytes(), "пять\r\nдва\r\nновая\rвставка\nчетыре\nконец".encode("utf-8-sig"))
        self.assertEqual(set(result), {"project", "modulePath", "revision", "edits"})
        self.assertEqual(result["revision"], self.read()["revision"])
        self.assertEqual(result["edits"], [dict(count=1, ranges=[dict(startLine=a, endLine=b)])
                                            for a, b in ((6, 6), (1, 2), (3, 3), (4, 4))])
        deleted = self.change(dict(startLine=2, endLine=3, newText=""))
        self.assertEqual(deleted["edits"][0]["ranges"], [dict(startLine=2, endLine=1)])
        self.assertEqual(self.file.read_bytes(), "пять\r\nвставка\nчетыре\nконец".encode("utf-8-sig"))

    def test_exact_bytes(self):
        for endings in [("\r\n",) * 4, ("\n",) * 4, ("\r",) * 4, ("\r", "\r\n", "\n", "\r")]:
            a, b, c, d = endings
            for encoding in ("utf-8", "utf-8-sig"):
                with self.subTest(endings=endings, encoding=encoding):
                    before = f"\t// 😀  {a}\tА = 1;{b}\tБ = 2;  {c}\t// хвост {d}Я"
                    self.file.write_bytes(before.encode(encoding))
                    self.change(dict(oldText="1;\n\tБ = 2;", newText="3;\n\tВ = 4;\n\tГ = 5;"),
                                dict(oldText="Я", newText="Я\n🙂"))
                    after = f"\t// 😀  {a}\tА = 3;{b}\tВ = 4;{b}\tГ = 5;  {c}\t// хвост {d}Я{d}🙂"
                    self.assertEqual(self.file.read_bytes(), after.encode(encoding))

    def test_method_scope_and_all(self):
        first = method("Один", "\tЦена = 1;\n")
        second = method("Два", "\tЦена = 1;\n\tЦена = 1;\n")
        self.file.write_bytes((first + second).encode())
        result = self.change(dict(method="один", oldText="Цена", newText="Цена1"),
                             dict(method="Два", all=True, oldText="Цена", newText="Цена2"))
        self.assertEqual(result["edits"][1], dict(count=2, ranges=[dict(startLine=i, endLine=i) for i in (5, 6)]))
        self.assertEqual(self.file.read_bytes(), (first.replace("Цена", "Цена1") + second.replace("Цена", "Цена2")).encode())
        result = self.change(dict(oldText="Цена", newText="Сумма", all=True))
        self.assertEqual(result["edits"][0]["count"], 3)
        self.assertNotIn("Цена", self.read()["source"])

    def test_separate_cr_and_lf_at_edit_boundaries(self):
        for before, edits, after, ranges in [
            ("й\rb;😀\nа", [dict(startLine=2, endLine=1, newText="\nx")],
             "й\r\r\nx\nb;😀\nа", [(2, 3)]),
            ("а\rб\nв", [dict(oldText="б", newText="")], "а\r\r\nв", [(2, 1)]),
            ("а\rб\nв", [dict(oldText="а\nб", newText="я\n")], "я\r\r\nв", [(1, 1)]),
            ("а\rб\nв", [dict(startLine=1, endLine=2, newText="я\n\n")], "я\r\r\nв", [(1, 2)]),
            ("а\rб\nв", [dict(oldText="а\n", newText="я\n"), dict(oldText="б", newText="\nx")],
             "я\r\r\nx\nв", [(1, 1), (2, 3)]),
        ]:
            with self.subTest(edits=edits):
                self.file.write_bytes(before.encode("utf-8-sig"))
                result = self.change(*edits)
                self.assertEqual(self.file.read_bytes(), after.encode("utf-8-sig"))
                self.assertEqual([e["ranges"] for e in result["edits"]],
                                 [[dict(startLine=a, endLine=b)] for a, b in ranges])

    def test_first_different_line(self):
        for actual, expected, reason in [
            ("\tБ = 2;", "    Б = 2;", "пробелы"),
            ("А\u00a0Б", "А Б", "пробелы"),
            ("й", "и\u0306", "состав символов"),
            ("я" * 200 + "1", "я" * 200 + "2", "…"),
        ]:
            self.file.write_bytes(("А\nБ\nА\nВ\n" + actual).encode())
            message = self.reject(self.read()["revision"], [dict(oldText="А\nВ\n" + expected, newText="")])
            self.assertIn("строка 5", message)
            self.assertIn(reason, message)
            self.assertIn("В oldText", message)
            self.assertIn("в модуле", message)
            self.assertLess(len(message), 400)
        self.assertIn('1"', message)
        self.assertIn('2"', message)
        self.file.write_bytes(b"A\nB")
        message = self.reject(self.read()["revision"], [dict(oldText="A\nB\nC", newText="")])
        self.assertIn("строка 2", message)
        self.assertIn("нет переноса", message)
        self.assertIn('"B\\n"', message)
        message = self.reject(self.read()["revision"], [dict(oldText="X\nB", newText="")])
        self.assertIn('строка 1. В oldText "X", в модуле "A"', message)

    def test_specific_refusals(self):
        self.file.write_bytes(("// Комментарий\n" + method("Проба")).rstrip().encode())
        revision = self.read()["revision"]
        for change, reason in [
            (dict(oldText="// Комментарий", method="Проба"), "не включает комментарий"),
            (dict(oldText="Проба", all="true"), "без кавычек"),
            (dict(oldText="Проба", newText="\ud800"), "суррогат"),
            (dict(startLine=4, endLine=3), "дописать в конец"),
        ]:
            self.assertIn(reason, self.reject(revision, [{"newText": "x", **change}]))
        self.assertEqual(self.read()["revision"], revision)

    def test_invalid_batch_never_publishes(self):
        before = (method("А", "\tЦена = 1;\n") + method("Б", "\tЦена = 1;\n")).encode("utf-8-sig")
        self.file.write_bytes(before)
        revision = self.read()["revision"]
        first = dict(oldText="А()", newText="Новый()")
        with patch.object(app, "commit", wraps=app.commit) as publish:
            for bad, reason in (
                (dict(oldText="\tЦена = 2;", newText=""), "Похожая строка 2"),
                (dict(oldText="Новый()", newText="", all=True), "oldText — 0"),
                (dict(oldText="", newText=""), "непустой oldText"),
                (dict(startLine=1, endLine=0, newText=""), "для вставки"),
                (dict(oldText="Цена", newText="0"), "oldText — 2. Строки 2, 5"),
                (dict(oldText="Цена", newText="0", method="Нет"), "не найден"),
                (dict(oldText="()", newText="", all=True), "edits[0]"),
                (dict(startLine=1, endLine=2, newText=""), "Пересечение"),
                (dict(startLine=0, endLine=1, newText=""), "от 1 до 7"),
                (dict(startLine=3, endLine=1, newText=""), "от 1 до 7"),
                (dict(startLine=7, endLine=8, newText=""), "от 1 до 7"),
                (dict(startLine=2, endLine=2, newText="\0"), "newText"),
            ):
                with self.subTest(edit=bad):
                    message = self.reject(revision, [first, bad])
                    self.assertIn("edits[1]", message)
                    self.assertIn(reason, message)
                    self.assertEqual(self.file.read_bytes(), before)
            insert = dict(startLine=1, endLine=0, newText="//")
            self.assertIn("Пересечение", self.reject(revision, [insert, insert]))
            self.assertIn("Пересечение", self.reject(revision, [dict(startLine=1, endLine=3, newText=""),
                                                                dict(insert, startLine=2, endLine=1)]))
            publish.assert_not_called()

    def test_batch_limits_and_overlapping_matches(self):
        self.file.write_bytes(b"aaa" + b"\n." * 50)
        revision = self.read()["revision"]
        self.assertIn("Пересечение совпадений oldText", self.reject(revision, [dict(oldText="aa", newText="x", all=True)]))
        self.assertIn("32 МБ", self.reject(revision, [dict(oldText=".", newText="x" * 700000, all=True)]))
        changes = [dict(startLine=i, endLine=i, newText=str(i)) for i in range(2, 52)]
        for invalid in ([], changes + [dict(oldText="aaa", newText="1")]):
            self.mcp.call(EDIT, error=True, **self.address, revision=revision, edits=invalid)
        result = self.mcp.call(EDIT, **self.address, revision=revision, edits=changes)
        self.assertEqual(len(result["edits"]), 50)
        self.assertEqual(self.read()["source"].split("\n"), ["aaa", *map(str, range(2, 52))])

    def test_direct_open_missing_then_stale(self):
        root = self.folder / "Отдельно"
        configuration(root)
        with client(root) as direct:
            doc = direct.call("read_module_source", modulePath=COMMON)
            self.assertFalse(doc["fileExists"])
            args = dict(modulePath=COMMON, revision=doc["revision"], edits=[dict(startLine=1, endLine=0, newText="а\nб")])
            saved = direct.call(EDIT, **args)
            direct.call(EDIT, error=True, **args)
            self.assertEqual(saved["revision"], direct.call("read_module_source", modulePath=COMMON)["revision"])
            self.assertEqual((root / COMMON).read_bytes(), codecs.BOM_UTF8 + "а\r\nб".encode())

    def test_empty_and_support(self):
        self.file.write_bytes(b"")
        edit = dict(startLine=1, endLine=1, newText="// всё")
        with patch.object(app.Dump, "permission", return_value=(0, "")):
            doc = self.read()
            self.assertTrue(doc["readOnly"])
            self.assertIn("правилам поддержки", self.reject(doc["revision"], [edit]))
            self.assertEqual(self.file.read_bytes(), b"")
        self.change(edit)
        self.assertEqual(self.file.read_bytes(), "// всё".encode())

    def test_revision_and_draft(self):
        edit = dict(oldText="Сумма", newText="Цена")
        with self.page() as page:
            self.open_module(page, COMMON)
            page.evaluate("setAutosave(600); editor.setValue('// Черновик')")
            page.wait_for_function("active.dirty")
            details = json.loads(self.reject("old", [edit]))
            self.assertEqual(details["suppliedRevision"], "old")
            self.assertEqual(details["currentRevision"], self.read()["revision"])
            self.assertEqual([tab["state"] for tab in details["tabs"]], ["edited"])
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.change(edit)
            page.wait_for_function("!active.dirty && editor.getValue().includes('Цена = 1;')")
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            page.wait_for_function("active.dirty && editor.getValue() === '// Черновик'")
            self.assertIn("Цена = 1;", self.read()["source"])

    def test_edits_around_draft_report_replacement(self):
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        reloaded = Event()
        assist = server.assist

        def after_reload(body):
            if body["action"] == "checkFile" and body.get("saved"):
                self.assertTrue(reloaded.wait(10))
            return assist(body)

        with self.page() as page:
            self.open_module(page, COMMON)
            page.evaluate("setAutosave(600); editor.setValue(editor.getValue().replace('Сумма', 'МойЧерновик'))")
            page.wait_for_function("active.dirty")
            draft = page.evaluate("editor.getValue()")
            with patch.object(server, "assist", side_effect=after_reload), ThreadPoolExecutor(max_workers=1) as pool:
                saved = pool.submit(self.change, dict(oldText="Расчёт", newText="Итог"),
                                    dict(oldText="КонецПроцедуры", newText="КонецПроцедуры // конец"), check=True)
                try:
                    page.wait_for_function("active.replacedDraft && !active.dirty")
                finally:
                    reloaded.set()
                result = saved.result(10)
            tab, = result["check"]["tabs"]
            self.assertEqual(tab["state"], "replaced")
            self.assertIn("Ctrl+Z", tab["message"])
            self.assertNotIn("МойЧерновик", json.dumps(result, ensure_ascii=False))
            self.assertEqual(self.read()["tabs"], [tab])
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            page.wait_for_function("text => active.dirty && editor.getValue() === text", arg=draft)
            self.assertEqual(self.read()["tabs"][0]["state"], "edited")

    def test_extension_and_external_processor(self):
        before = self.file.read_bytes()
        ext, outer = self.folder / "Дополнение", self.folder / "Внешние"
        configuration(ext, PURPOSE)
        write(ext, COMMON, method("Расчёт"))
        self.attach("extension", ext, owner="main")
        write(outer, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        write(outer, OUTER, method("Расчёт"))
        self.attach("external", outer / "Обмен.xml", owner="main")
        for name, kind, root, path in [(ext.name, "extension", ext, COMMON), ("Обмен", "external", outer, OUTER)]:
            self.address = dict(projectName=name, modulePath=path)
            result = self.change(dict(oldText="Расчёт", newText="Отправить"))
            self.assertEqual((result["project"], result["modulePath"]), (kind, path))
            self.assertEqual(self.text(root, path), method("Отправить"))
            self.assertEqual(self.file.read_bytes(), before)

    def test_check_in_all_three_writes(self):
        fake = Path(__file__).with_name("fake_analyzer.py")
        self.enterContext(patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=sys.executable))
        self.enterContext(patch.object(bsl_service, "command", lambda exe: [str(exe), "-X", "utf8", str(fake), str(self.folder)]))
        source = method("Расчёт", "\tЖдать Б();\n")
        whole = self.mcp.call(WHOLE, **self.address, source=source, revision=self.read()["revision"], check=True)
        self.assertTrue(whole["saved"])
        ordinary = self.mcp.call("check_module", **self.address)
        self.assertIsNone(ordinary.pop("nextOffset"))
        ordinary["diagnostics"][0]["changed"] = True
        ordinary["diagnostics"][0]["new"] = True
        self.assertEqual(whole["check"], dict(ordinary, baseline=True, shown=1,
                                              hiddenBySeverity=dict(error=0, warning=0, info=0, hint=0)))
        self.assertEqual(whole["check"]["diagnostics"][0]["code"], "AwaitOutsideAsync")
        replaced = self.mcp.call(METHOD, **self.address, revision=whole["revision"], check=True,
                                 name="Расчёт", action="replace", source=method("Расчёт", "\tБ(); // ВНИМАНИЕ\n"))
        self.assertTrue(replaced["saved"])
        self.assertTrue(replaced["check"]["diagnostics"][0]["changed"])
        result = self.change(dict(startLine=2, endLine=1, newText="\tЖдать Б();"), check=True)
        self.assertTrue(result["saved"])
        check = result["check"]
        self.assertEqual(check["revision"], result["revision"])
        # The fake analyzer uses the entire text as its message, so the shifted warning changed too.
        self.assertEqual([(d["code"], d["line"], d.get("changed"), d["new"]) for d in check["diagnostics"]],
                         [("AwaitOutsideAsync", 2, True, True), ("ВНИМАНИЕ", 3, None, True)])
        self.assertEqual((check["total"], check["shown"], check["hidden"]), (2, 2, 0))
        self.assertEqual(check["hiddenBySeverity"], dict(error=0, warning=0, info=0, hint=0))
        ordinary = self.mcp.call("check_module", **self.address)
        self.assertEqual([(d["code"], d["line"], d.get("changed")) for d in ordinary["diagnostics"]],
                         [("AwaitOutsideAsync", 2, None), ("ВНИМАНИЕ", 3, None)])
        page = self.mcp.call(WHOLE, **self.address, revision=result["revision"], check=True,
                             source="// СОВЕТ\n" * 101)["check"]
        self.assertEqual((len(page["diagnostics"]), page["total"], page["shown"]), (1, 101, 100))
        self.assertEqual((page["hiddenNew"], page["hiddenBySeverity"]["hint"]), (1, 1))
        row, = page["diagnostics"]
        self.assertEqual((row["code"], row["severity"], row["changed"]), ("СОВЕТ", "hint", True))
        self.assertEqual(row["lines"], [[line, 4] for line in range(1, 101)])
        ordinary = self.mcp.call("check_module", **self.address)
        self.assertEqual((ordinary["nextOffset"], ordinary["total"], len(ordinary["diagnostics"])), (100, 101, 100))
        self.assertEqual([(d["line"], d["column"]) for d in ordinary["diagnostics"]], [(i, 4) for i in range(1, 101)])
        self.assertEqual(row["message"], ordinary["diagnostics"][0]["message"])
        self.assertLess(len(json.dumps(page)) * 10, len(json.dumps(ordinary)))

    def test_short_check_and_error_cap(self):
        self.file.write_bytes(b"// x\n" * 900 + b"// edit")
        items = [dict(range=dict(start=dict(line=i, character=1)), severity=2, code="ExampleWarning",
                      message="Пример предупреждения в сохранённом модуле до исправления строки.") for i in range(900)]

        def respond(body):
            if body["action"] == "status":
                return dict(state="ready")
            return dict(items=items, baseline=True, revision=sha256(self.file.read_bytes()).hexdigest())

        def size(answer):
            return len(json.dumps(answer, ensure_ascii=False, separators=(",", ":")))

        with patch.object(bsl_service.LanguageServer, "assist", side_effect=respond):
            reply = self.change(dict(oldText="edit", newText="edited"), check=True)
            check = reply["check"]
            self.assertEqual((check["total"], check["shown"], check["hidden"], check["diagnostics"]), (900, 0, 900, []))
            self.assertEqual(check["hiddenBySeverity"], dict(error=0, warning=900, info=0, hint=0))
            self.assertIn("check_module", check["hint"])
            ordinary = self.mcp.call("check_module", **self.address)
            self.assertGreater(size(ordinary), 14000)
            self.assertLess(size(reply), 800)
            items.append(dict(items[1], severity=1, code="FarError", message="Ошибка", new=True))
            reply = self.change(dict(oldText="edited", newText="edit"), check=True)
            self.assertLess(size(reply), 850)
            error, = reply["check"]["diagnostics"]
            self.assertEqual((error["code"], error["line"], error.get("changed")), ("FarError", 2, None))
            items.extend(dict(items[i], severity=1) for i in range(105))
            items.append(dict(items[0], range=dict(start=dict(line=900, character=0)), severity=3, new=True))
            check = self.change(dict(oldText="edit", newText=""), check=True)["check"]
            self.assertEqual((check["total"], check["shown"], check["hidden"]), (1007, 100, 907))
            self.assertEqual(check["hiddenBySeverity"], dict(error=7, warning=900, info=0, hint=0))
            self.assertEqual(check["diagnostics"][1]["severity"], "info")
            self.assertTrue(check["diagnostics"][1]["changed"])
            self.assertEqual(sum(len(d.get("lines", [None])) for d in check["diagnostics"]), 100)
            errors = self.mcp.call("check_module", **self.address, severity="error", offset=100)
            self.assertEqual((errors["total"], len(errors["diagnostics"])), (106, 6))

    def test_places_and_priority_before_limit(self):
        self.file.write_bytes(b"x\n" * 7000)
        edit = dict(oldText="x", newText="y")
        message = self.reject(self.read()["revision"], [edit])
        self.assertIn("oldText — 7000. Строки " + ", ".join(map(str, range(1, 21))) + " и другие", message)
        self.assertLess(len(message), 300)
        markers = [(i, 4) for i in range(150)] + [(2000, 1), (2499, 2), (2500, 1)]
        items = [dict(range=dict(start=dict(line=i, character=0)), severity=severity, message=str(i))
                 for i, severity in markers]

        def respond(body):
            if body["action"] == "status":
                return dict(state="ready")
            return dict(items=items, revision=sha256(self.file.read_bytes()).hexdigest())

        with patch.object(bsl_service.LanguageServer, "assist", side_effect=respond):
            self.file.write_bytes(b".\n" * 2100 + b"x\n" * 4900)
            result = self.change(dict(edit, all=True), check=True)
            self.assertEqual(result["edits"], [dict(count=4900, ranges=[
                dict(startLine=i, endLine=i) for i in range(2101, 2121)])])
            self.assertNotIn("changedLines", result)
            check = result["check"]
            self.assertEqual((check["total"], check["shown"], len(check["diagnostics"])), (153, 3, 3))
            self.assertEqual(check["hiddenBySeverity"], dict(error=0, warning=0, info=0, hint=150))
            self.assertNotIn("nextOffset", check)
            self.assertEqual([(d["line"], d.get("changed")) for d in check["diagnostics"]],
                             [(2501, True), (2500, True), (2001, None)])
            page = self.mcp.call("check_module", **self.address)
            self.assertEqual(page["nextOffset"], 100)
            self.assertEqual([d["line"] for d in page["diagnostics"]], list(range(1, 101)))

    def retry_args(self, result):
        message = result["check"]["message"]
        self.assertIn("check_module(", message)
        args = json.loads(message.split("check_module(", 1)[1].removesuffix(")."))
        self.assertEqual(args, dict(self.address, important=True, afterWrite=result["revision"]))
        return args

    def test_changed_remarks_first_without_comparison(self):
        self.file.write_bytes(b"// old\n" * 150 + b"// edit")
        items = [remark(i, "OldError", 1) for i in range(1, 151)]
        items.extend([remark(151, "Style", 4), remark(151, "SemicolonPresence", 3)])

        def respond(body):
            if body["action"] == "status":
                return dict(state="ready")
            return dict(items=items, revision=app.revision(self.file.read_bytes()))

        with patch.object(bsl_service.LanguageServer, "assist", side_effect=respond):
            full = self.change(dict(oldText="edit", newText="first"), check=True)["check"]
        with patch.object(bsl_service.LanguageServer, "assist", return_value=dict(state="busy")):
            args = self.retry_args(self.change(dict(oldText="first", newText="second"), check=True))
        with patch.object(bsl_service.LanguageServer, "assist", side_effect=respond):
            brief = self.mcp.call("check_module", **args)
        for result in (full, brief):
            self.assertFalse(result["baseline"])
            self.assertEqual([d["code"] for d in result["diagnostics"]], ["SemicolonPresence", "Style", "OldError"])
            self.assertNotIn("hiddenChanged", result)
            self.assertEqual(result["hiddenBySeverity"]["error"], 52)

    def test_retry_after_two_unfinished_writes(self):
        original = self.read()["source"]
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.state, server.diagnostics = "ready", True
        with patch.object(server, "assist", return_value=dict(state="busy")):
            self.retry_args(self.change(dict(oldText="Сумма", newText="Цена"), check=True))
            args = self.retry_args(self.change(dict(oldText="Расчёт", newText="Итог"), check=True))
        for state in ("busy", "timeout"):
            with patch.object(server, "assist", return_value=dict(state=state)):
                again = self.mcp.call("check_module", **args)
            self.assertEqual(again["state"], state)
            self.assertEqual(self.retry_args(dict(check=again, revision=args["afterWrite"])), args)

        def report(uri, rel, text, check):
            self.assertNotIn("lineMap", check.before)
            return dict(items=[remark(2, "Warning")] if "Цена" in text else [])

        with patch.object(server, "_send"), patch.object(server, "_diagnose", side_effect=report) as diagnose:
            result = self.mcp.call("check_module", **args)
        self.assertEqual(diagnose.call_args.args[2], original)
        row, = result["diagnostics"]
        self.assertEqual((row["line"], row["code"], row["new"]), (2, "Warning", True))

    def test_checked_write_after_an_unchecked_one(self):
        original = self.read()["source"]
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.state, server.diagnostics = "ready", True
        with patch.object(server, "assist", return_value=dict(state="busy")):
            self.retry_args(self.change(dict(oldText="Сумма", newText="Цена"), check=True))

        def report(uri, rel, text, check):
            return dict(items=[remark(2, "Warning")] if "Цена" in text else [])

        with patch.object(server, "_send"), patch.object(server, "_diagnose", side_effect=report) as diagnose:
            check = self.change(dict(oldText="Расчёт", newText="Итог"), check=True)["check"]
        self.assertEqual(diagnose.call_args.args[2], original)
        self.assertEqual([(d["line"], d["code"], d["new"]) for d in check["diagnostics"]], [(2, "Warning", True)])

    def test_retry_compares_only_own_saved_revision(self):
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.state, server.diagnostics = "ready", True
        before = self.file.read_text("utf-8-sig")
        with patch.object(server, "assist", return_value=dict(state="busy")):
            saved = self.change(dict(oldText="Сумма", newText="Цена"), check=True)
        args = self.retry_args(saved)
        old = [remark(1, "Old", message=str(i) * 50) for i in range(915)]
        new = [remark(3, "New"), remark(2, "SemicolonPresence", 3)]

        def report(uri, rel, text, check):
            return dict(items=old if "Сумма" in text else old + new)

        with patch.object(server, "_send"), patch.object(server, "_diagnose", side_effect=report) as diagnose:
            result = self.mcp.call("check_module", **args)
            self.assertTrue(result["baseline"])
            self.assertEqual(diagnose.call_args.args[2], before)
            self.assertEqual([(d["code"], d["new"]) for d in result["diagnostics"]],
                             [("SemicolonPresence", True), ("New", True)])
            self.assertTrue(result["diagnostics"][0]["changed"])
            self.assertEqual(result["topHiddenCodes"], {"Old": 915})
            self.assertLess(len(json.dumps(result)), 2000)
            with client(self.origin, self.key) as other:
                fallback = other.call("check_module", **args)
            self.assertFalse(fallback["baseline"])
            self.assertFalse(fallback["changesKnown"])
            self.assertEqual(fallback["diagnostics"][0]["code"], "SemicolonPresence")
            self.assertEqual(fallback["hiddenBySeverity"]["warning"], 917 - fallback["shown"])
            self.assertLess(len(json.dumps(fallback)), 6000)
            self.file.write_bytes(b"another revision")
            self.assertEqual(self.mcp.call("check_module", **args)["state"], "stale")
            self.assertEqual(diagnose.call_count, 3)

    def test_important_counts_errors_beyond_the_short_page(self):
        items = [remark(1, "Old") for _ in range(417)] + [
            remark(2, "ParseError", 1, message=str(i) * 200) for i in range(50)]
        revision = self.read()["revision"]
        replies = [dict(state="ready"), dict(items=items, revision=revision)] * 2
        with patch.object(bsl_service.LanguageServer, "assist", side_effect=replies):
            page = self.mcp.call("check_module", **self.address, important=True)
            retry = self.mcp.call("check_module", **self.address, important=True, afterWrite=revision)
        self.assertLess(len(json.dumps(page)), 6000)
        self.assertEqual(page["nextOffset"], len(page["diagnostics"]))
        self.assertEqual(page["remainingBySeverity"]["error"], 50 - page["nextOffset"])
        self.assertEqual(page["topRemainingCodes"], {"Old": 417, "ParseError": 50 - page["nextOffset"]})
        self.assertEqual(retry["hiddenBySeverity"]["error"], 50 - retry["shown"])
        self.assertEqual(retry["topHiddenCodes"], {"Old": 417, "ParseError": 50 - retry["shown"]})

    def test_retry_for_disjoint_changes_and_deletions(self):
        self.file.write_bytes(b"// x\n// other\n" * 4000)
        with patch.object(bsl_service.LanguageServer, "assist", return_value=dict(state="busy")):
            result = self.change(dict(oldText="x", newText="y", all=True), check=True)
            args = self.retry_args(result)
            self.assertNotIn("этим модулем", result["check"]["message"])
            self.assertFalse(result["check"]["baseline"])
            self.assertLess(len(result["check"]["message"]), 250)
        items = [remark(1, "Style", 3), remark(2, "UnresolvedName"), remark(500, "SemicolonPresence", 3),
                 remark(8000, "ParseError", 1), remark(8, "OtherWarning")]
        replies = [dict(state="ready"), dict(items=items, revision=result["revision"])]
        with patch.object(bsl_service.LanguageServer, "assist", side_effect=replies), client(self.origin, self.key) as other:
            page = other.call("check_module", **args)
        self.assertEqual([d["line"] for d in page["diagnostics"]], [8000, 2, 500, 8])
        self.assertEqual(page["hiddenBySeverity"], dict(error=0, warning=0, info=1, hint=0))
        with patch.object(bsl_service.LanguageServer, "assist", return_value=dict(state="busy")):
            source = self.read()["source"].replace("// y", "// z", 1)
            whole = self.mcp.call(WHOLE, **self.address, revision=result["revision"], source=source, check=True)
            self.retry_args(whole)
            inserted = self.mcp.call(WHOLE, **self.address, revision=whole["revision"], check=True,
                                     source=source.replace("// other", "// a\n// b\n// other", 1))
            self.retry_args(inserted)
            removed = self.change(dict(startLine=1, endLine=1, newText=""), check=True)
            self.retry_args(removed)

    def test_inflight_check_expires_and_restores_draft(self):
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.state, server.diagnostics, server.pull = "ready", True, True
        uri = self.file.as_uri()
        server.versions[uri] = (1, "// Черновик")
        with patch.object(server, "_send") as send, patch("bsl_documents.time") as clock, \
                patch("bsl_documents.wait") as waiting:
            clock.time.side_effect = time.time
            clock.monotonic.return_value = 0

            def expire(futures, timeout):
                self.assertEqual(list(server.pending.values()), futures)
                clock.monotonic.return_value = 20

            waiting.side_effect = expire
            result = self.change(dict(oldText="Сумма", newText="Цена"), check=True)
            waiting.assert_called_once()
        self.assertTrue(result["saved"])
        self.assertEqual(result["check"]["state"], "timeout")
        self.retry_args(result)
        calls = [call.kwargs for call in send.call_args_list]
        self.assertEqual([c["method"] for c in calls], ["textDocument/didChange", "textDocument/diagnostic",
                                                       "$/cancelRequest", "textDocument/didChange"])
        self.assertEqual(calls[1]["id"], calls[2]["params"]["id"])
        self.assertFalse(server.pending)
        self.assertEqual(server.versions[uri][1], "// Черновик")

    def test_new_write_supersedes_push_report_and_checks_latest(self):
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.state, server.diagnostics = "ready", True
        uri = self.file.as_uri()
        checking, queued = Event(), Event()
        wait = server.buffer_gate.wait

        def hold(futures, timeout):
            self.assertEqual(list(server.reports.values()), futures)
            checking.set()
            self.assertTrue(queued.wait(10))

        def admit(timeout=None):
            queued.set()
            return wait(timeout)

        def publish(**message):
            if message["method"] in ("textDocument/didOpen", "textDocument/didChange") and queued.is_set():
                server.reports[uri, message["params"]["textDocument"]["version"]].set_result([])

        with patch.object(server, "_send", side_effect=publish) as send, \
                patch.object(server.buffer_gate, "wait", admit), patch("bsl_documents.wait", side_effect=hold) as waiting, \
                ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.change, dict(oldText="Сумма", newText="Цена"), check=True)
            self.assertTrue(checking.wait(10))
            with client(self.origin, self.key) as other:
                revision = other.call("read_module_source", **self.address)["revision"]
                newer = other.call(EDIT, **self.address, revision=revision, check=True,
                                   edits=[dict(oldText="Цена", newText="Стоимость")])
            result = first.result(10)
            waiting.assert_called_once()
        self.assertTrue(result["saved"] and newer["saved"])
        self.assertEqual((result["check"]["state"], newer["check"]["state"]), ("stale", "checked"))
        self.assertEqual(newer["check"]["revision"], newer["revision"])
        self.assertEqual([c.kwargs["method"] for c in send.call_args_list],
                         ["textDocument/didOpen", "textDocument/didClose", "textDocument/didOpen",
                          "textDocument/didChange", "textDocument/didChange", "textDocument/didClose"])
        self.assertNotIn(uri, server.versions)
        self.assertFalse(server.reports)
        self.assertEqual(self.read()["revision"], newer["revision"])

    def test_startup_has_its_own_deadline(self):
        script = """
            import assert from "node:assert/strict";
            const {checkSaved} = await import(process.argv[1]);
            let now = 0;
            Date.now = () => now;
            const actions = [];
            const result = await checkSaved(async (route, path, body) => {
              actions.push(body.action);
              now += 15000;
              return {state: "starting"};
            }, "Module.bsl", {revision: "saved", modulePath: "Module.bsl", startLine: 4, endLine: 9},
               "replace", undefined, "Проект");
            assert.deepEqual(actions, ["status", "checkFile"]);
            assert.equal(result.check.state, "starting");
            assert.match(result.check.message, /запускается/);
            assert.equal(result.check.baseline, false);
            assert.ok(result.check.message.includes('check_module({"projectName":"Проект","modulePath":"Module.bsl","important":true,"afterWrite":"saved"})'));
        """
        subprocess.run(["node", "--input-type=module", "-e", script, (APP / "mcpCheck.mjs").as_uri()], check=True)

    def test_timeout_cancels_only_the_check(self):
        # Expire the Node HTTP signal immediately, without delaying the server or the test.
        script = "const timeout=AbortSignal.timeout;AbortSignal.timeout=ms=>ms===20000?AbortSignal.abort():timeout(ms)"
        with patch.dict(os.environ, NODE_OPTIONS="--import=data:text/javascript," + quote(script)), \
                client(self.origin, self.key) as timed:
            result = timed.call(EDIT, **self.address, revision=self.read()["revision"], check=True,
                                edits=[dict(oldText="Сумма", newText="Цена")])
        self.assertTrue(result["saved"])
        self.assertEqual(result["check"]["state"], "timeout")
        self.assertIn("check_module", result["check"]["message"])
        self.retry_args(result)
        self.assertEqual(result["revision"], self.read()["revision"])
        self.assertIn("Цена", self.read()["source"])

    def test_missing_analyzer_does_not_undo_save(self):
        with patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=str(self.folder / "absent")):
            result = self.change(dict(oldText="Сумма", newText="Цена"), check=True)
        self.assertTrue(result["saved"])
        self.assertEqual(result["revision"], self.read()["revision"])
        self.assertIn("Цена", self.read()["source"])
        self.assertEqual(result["check"]["state"], "missing")
        self.assertIn("не найден", result["check"]["message"])
        self.assertNotIn("total", result["check"])

    def test_broken_check_or_newer_revision(self):
        for response, state in [(RuntimeError("failure"), "failed"), (dict(items=[], revision="later"), "stale")]:
            with self.subTest(state=state), patch.object(bsl_service.LanguageServer, "assist",
                                                        side_effect=[dict(state="ready"), response]):
                result = self.change(dict(startLine=1, endLine=0, newText="// " + state), check=True)
                self.assertTrue(result["saved"])
                self.assertEqual(result["check"]["state"], state)
                self.assertTrue(result["check"]["message"])
                self.assertNotIn("diagnostics", result["check"])
                self.assertTrue(self.read()["source"].startswith("// " + state))
