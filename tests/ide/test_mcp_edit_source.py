"""Fragment writes and diagnostics through MCP stdio, the workspace server and the shared writer."""

import codecs
import json
import os
from pathlib import Path
import sys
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
        self.assertIn("Пересечение", self.reject(revision, [dict(oldText="aa", newText="x", all=True)]))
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
        self.assertEqual(whole["check"], self.mcp.call("check_module", **self.address))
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
                         [("AwaitOutsideAsync", 2, True), ("ВНИМАНИЕ", 3, None)])
        for item in check["diagnostics"]:
            item.pop("changed", None)
        self.assertEqual(check, self.mcp.call("check_module", **self.address))
        page = self.mcp.call(WHOLE, **self.address, revision=result["revision"], check=True,
                             source="// СОВЕТ\n" * 101)["check"]
        self.assertEqual((len(page["diagnostics"]), page["total"], page["nextOffset"]), (100, 101, 100))
        self.assertEqual(page, self.mcp.call("check_module", **self.address))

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
