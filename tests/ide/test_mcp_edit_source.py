"""Fragment writes and diagnostics through MCP stdio, the workspace server and the shared writer."""

import codecs
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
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
        self.assertEqual(whole["check"], dict(ordinary, shown=1, hiddenBySeverity=dict(error=0, warning=0, info=0, hint=0)))
        self.assertEqual(whole["check"]["diagnostics"][0]["code"], "AwaitOutsideAsync")
        replaced = self.mcp.call(METHOD, **self.address, revision=whole["revision"], check=True,
                                 name="Расчёт", action="replace", source=method("Расчёт", "\tБ(); // ВНИМАНИЕ\n"))
        self.assertTrue(replaced["saved"])
        self.assertTrue(replaced["check"]["diagnostics"][0]["changed"])
        result = self.change(dict(startLine=2, endLine=1, newText="\tЖдать Б();"), check=True)
        self.assertTrue(result["saved"])
        check = result["check"]
        self.assertEqual(check["revision"], result["revision"])
        self.assertEqual([(d["code"], d["line"], d.get("changed")) for d in check["diagnostics"]],
                         [("AwaitOutsideAsync", 2, True)])
        self.assertEqual((check["total"], check["shown"], check["hidden"]), (2, 1, 1))
        self.assertEqual(check["hiddenBySeverity"], dict(error=0, warning=1, info=0, hint=0))
        ordinary = self.mcp.call("check_module", **self.address)
        self.assertEqual([(d["code"], d["line"], d.get("changed")) for d in ordinary["diagnostics"]],
                         [("AwaitOutsideAsync", 2, None), ("ВНИМАНИЕ", 3, None)])
        page = self.mcp.call(WHOLE, **self.address, revision=result["revision"], check=True,
                             source="// СОВЕТ\n" * 101)["check"]
        self.assertEqual((len(page["diagnostics"]), page["total"], page["shown"]), (1, 101, 101))
        row, = page["diagnostics"]
        self.assertEqual((row["code"], row["severity"], row["changed"]), ("СОВЕТ", "hint", True))
        self.assertEqual(row["lines"], [[line, 4] for line in range(1, 102)])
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
            return dict(items=items, revision=sha256(self.file.read_bytes()).hexdigest())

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
            items.append(dict(items[1], severity=1, code="FarError", message="Ошибка"))
            reply = self.change(dict(oldText="edited", newText="edit"), check=True)
            self.assertLess(size(reply), 850)
            error, = reply["check"]["diagnostics"]
            self.assertEqual((error["code"], error["line"], error.get("changed")), ("FarError", 2, None))
            items.extend(dict(items[i], severity=1) for i in range(105))
            items.append(dict(items[0], range=dict(start=dict(line=900, character=0)), severity=3))
            check = self.change(dict(oldText="edit", newText=""), check=True)["check"]
            self.assertEqual((check["total"], check["shown"], check["hidden"]), (1007, 101, 906))
            self.assertEqual(check["hiddenBySeverity"], dict(error=6, warning=900, info=0, hint=0))
            self.assertEqual(check["diagnostics"][-1]["severity"], "info")
            self.assertTrue(check["diagnostics"][-1]["changed"])
            self.assertEqual(sum(len(d.get("lines", [None])) for d in check["diagnostics"][:-1]), 100)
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
                             [(2501, True), (2001, None), (2500, True)])
            page = self.mcp.call("check_module", **self.address)
            self.assertEqual(page["nextOffset"], 100)
            self.assertEqual([d["line"] for d in page["diagnostics"]], list(range(1, 101)))

    def retry_args(self, result):
        message = result["check"]["message"]
        self.assertIn("check_module(", message)
        return json.loads(message.split("check_module(", 1)[1].removesuffix(")."))

    def test_retry_for_disjoint_changes_and_deletions(self):
        self.file.write_bytes(b"// x\n// other\n" * 23)
        with patch.object(bsl_service.LanguageServer, "assist", return_value=dict(state="busy")):
            result = self.change(dict(oldText="x", newText="y", all=True), check=True)
            args = self.retry_args(result)
            self.assertEqual(args, dict(self.address, ranges=[[i, i] for i in range(1, 47, 2)]))
        items = [dict(range=dict(start=dict(line=i, character=0)), severity=2, message="Пример") for i in range(46)]
        with patch.object(bsl_service.LanguageServer, "assist", side_effect=[dict(state="ready"), dict(items=items)]):
            page = self.mcp.call("check_module", **args)
        self.assertEqual([d["line"] for d in page["diagnostics"]], list(range(1, 47, 2)))
        self.assertEqual(page["hiddenBySeverity"]["warning"], 23)
        with patch.object(bsl_service.LanguageServer, "assist", return_value=dict(state="busy")):
            source = self.read()["source"].replace("// y", "// z", 1)
            whole = self.mcp.call(WHOLE, **self.address, revision=result["revision"], source=source, check=True)
            self.assertEqual(self.retry_args(whole), dict(self.address, startLine=1, endLine=1))
            inserted = self.mcp.call(WHOLE, **self.address, revision=whole["revision"], check=True,
                                     source=source.replace("// other", "// a\n// b\n// other", 1))
            self.assertEqual(self.retry_args(inserted), dict(self.address, startLine=2, endLine=3))
            removed = self.change(dict(startLine=1, endLine=1, newText=""), check=True)
            self.assertEqual(self.retry_args(removed), dict(self.address, severity="error"))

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
        self.assertEqual(self.retry_args(result), dict(self.address, startLine=2, endLine=2))
        calls = [call.kwargs for call in send.call_args_list]
        self.assertEqual([c["method"] for c in calls], ["textDocument/didChange", "textDocument/diagnostic",
                                                       "$/cancelRequest", "textDocument/didChange"])
        self.assertEqual(calls[1]["id"], calls[2]["params"]["id"])
        self.assertFalse(server.pending)
        self.assertEqual(server.versions[uri][1], "// Черновик")

    def test_new_write_supersedes_push_report_without_queue(self):
        server = self.ws.language(self.ws.resolve(COMMON)[0])
        server.state, server.diagnostics = "ready", True
        uri = self.file.as_uri()
        newer = []

        def supersede(futures, timeout):
            self.assertEqual(list(server.reports.values()), futures)
            with client(self.origin, self.key) as other:
                revision = other.call("read_module_source", **self.address)["revision"]
                newer.append(other.call(EDIT, **self.address, revision=revision, check=True,
                                        edits=[dict(oldText="Цена", newText="Стоимость")]))

        with patch.object(server, "_send") as send, patch("bsl_documents.wait", side_effect=supersede) as waiting:
            result = self.change(dict(oldText="Сумма", newText="Цена"), check=True)
            waiting.assert_called_once()
        self.assertTrue(result["saved"] and newer[0]["saved"])
        self.assertEqual((result["check"]["state"], newer[0]["check"]["state"]), ("stale", "busy"))
        self.assertEqual(self.retry_args(newer[0]), dict(self.address, startLine=2, endLine=2))
        self.assertEqual([c.kwargs["method"] for c in send.call_args_list],
                         ["textDocument/didOpen", "textDocument/didClose"])
        self.assertNotIn(uri, server.versions)
        self.assertFalse(server.reports)
        self.assertEqual(self.read()["revision"], newer[0]["revision"])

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
            assert.ok(result.check.message.includes('check_module({"projectName":"Проект","modulePath":"Module.bsl","startLine":4,"endLine":9})'));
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
        self.assertEqual(self.retry_args(result), dict(self.address, startLine=2, endLine=2))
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
