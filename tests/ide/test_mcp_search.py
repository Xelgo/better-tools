"""Saved code search through the MCP schemas, adapter and workspace reader."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

from test_mcp_modules import COMMON, OUTER, PURPOSE, McpArea, app, descriptor, method, write
from check_metadata_scenarios import APP, MCP

SEARCH = "search_in_code"
MAIN = dict(projectName="Учёт")
OBJECT = "Documents/Заказ/Ext/ObjectModule.bsl"
MANAGER = "Documents/Заказ/Ext/ManagerModule.bsl"
FORM = "Documents/Заказ/Forms/Ввод/Ext/Form/Module.bsl"
COMMAND = "Documents/Заказ/Commands/Печать/Ext/CommandModule.bsl"


class RegexWorker(unittest.TestCase):
    def test_parent_killed_during_match(self):
        # Signal entry into the actual C call, then use EOF on the inherited pipe to observe exit.
        worker = """
import os, sys, mcp_regex
def trace(frame, event, fn):
    if event == "c_call" and fn.__name__ == "search" and getattr(fn.__self__, "pattern", "") == "(a+)+$":
        sys.setprofile(None)
        print(os.getpid(), file=sys.stderr, flush=True)
sys.setprofile(trace)
mcp_regex.worker()
"""
        parent = """
import sys, mcp_regex, reader_processes
start = reader_processes.start_service
def instrumented(command, **options):
    script = "import sys; sys.path.insert(0, sys.argv[1])\\n" + sys.argv[1]
    return start([*command[:-1], "-c", script, sys.argv[2]], stderr=sys.stdout, **options)
reader_processes.start_service = instrumented
with mcp_regex.matcher("(a+)+$", False, False) as find:
    find(["a" * 60 + "!"])
"""
        with ThreadPoolExecutor(1) as io, subprocess.Popen(
                [sys.executable, "-B", "-c", parent, worker, app.WEB.parent],
                cwd=app.WEB.parent, stdout=subprocess.PIPE) as proc:
            pid = None
            try:
                pid = int(io.submit(proc.stdout.readline).result(timeout=10))
                proc.kill()
                proc.wait(timeout=3)
                self.assertEqual(io.submit(proc.stdout.read).result(timeout=4), b"")
                pid = None
            finally:
                proc.kill()
                if pid:
                    try:
                        os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
                    except ProcessLookupError:
                        pass

    def test_startup_timeout(self):
        with patch("mcp_regex.START_SECONDS", 0), patch("mcp_regex.ThreadPoolExecutor") as pool:
            pool.return_value.__enter__.return_value.submit.return_value.result.side_effect = TimeoutError
            with self.assertRaisesRegex(ValueError, "запустить процесс поиска"):
                with app.mcp_search.mcp_regex.matcher("а", False, False):
                    self.fail("Started without a handshake")


class McpSearch(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / MAIN["projectName"]
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт",
              "<CommonModule>Общий</CommonModule><Document>Заказ</Document>"))
        write(self.main, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))
        write(self.main, "Documents/Заказ.xml", descriptor("Document", "Заказ"))
        write(self.main, COMMON, method("Показать", "    Ёж();\n"))
        self.attach("configuration", self.main)

    def test_context_and_pages(self):
        lines = ["Процедура Показать()", "    Ёж(); Ёж();", "    // Ёж", '    Т = "http://ёЖ";',
                 "    Ёж();", "    Ёж_2(); _Ёж(); АЁж(); Ёж2();", "КонецПроцедуры"]
        query = dict(MAIN, query="ёж", wholeWord=True, skipComments=True, contextLines=2)
        for eol in ("\r", "\n", "\r\n"):
            with self.subTest(eol=eol):
                (self.main / COMMON).write_bytes(eol.join(lines).encode("utf-8-sig"))
                legacy, full, first, last, source, sensitive = self.call(
                    (SEARCH, dict(MAIN, query="ёж", limit=1)), (SEARCH, query),
                    (SEARCH, dict(query, limit=1)), (SEARCH, dict(query, limit=2, offset=1)),
                    ("read_module_source", dict(MAIN, modulePath=COMMON)),
                    (SEARCH, dict(query, caseSensitive=True)))
                self.assertEqual(legacy, dict(project="configuration", truncated=True,
                                 results=[dict(modulePath=COMMON, text=lines[1], line=2)]))
                self.assertEqual((first["nextOffset"], last["nextOffset"], full["total"]), (1, None, 3))
                group, = full["results"]
                self.assertEqual((group["modulePath"], group["count"]), (COMMON, 3))
                rows = group["lines"]
                self.assertEqual(first["results"][0]["lines"] + last["results"][0]["lines"], rows)
                self.assertEqual([row["line"] for row in rows], list(range(1, 8)))
                self.assertEqual([row["text"] for row in rows], source["source"].split("\n"))
                self.assertEqual([(r["line"], r["method"]) for r in rows if r.get("match")],
                                 [(2, "Показать"), (4, "Показать"), (5, "Показать")])
                self.assertFalse(any("modulePath" in row for row in rows))
                self.assertEqual(sensitive["total"], 0)

    def test_late_page_only_parses_shown_modules(self):
        write(self.main, COMMON, method("Показать", "    Ёж();\n" * 1001))
        write(self.main, OBJECT, method("Другой", "    Ёж();\n"))
        args = dict(MAIN, query="ёж", offset=1001, limit=1)
        with patch("mcp_search.Module", wraps=app.mcp_methods.Module) as parse:
            count, files, page = self.call((SEARCH, dict(args, output="count")),
                                           (SEARCH, dict(args, output="files", offset=0)), (SEARCH, args))
            parse.assert_called_once_with(self.text(self.main, OBJECT))
        self.assertEqual(count, dict(project="configuration", total=1002, files=2))
        self.assertEqual(files["results"], [dict(modulePath=COMMON, count=1001)])
        self.assertEqual((page["total"], page["nextOffset"]), (1002, None))
        self.assertEqual(page["results"][0]["lines"][0]["method"], "Другой")

    def test_page_bytes_and_context(self):
        block = ["    Ёж(); // " + "я" * 85] + ["    // " + "я" * 85] * 7
        write(self.main, COMMON, method("Показать", "\n".join(block * 140) + "\n"))
        args = dict(MAIN, query="ёж", contextLines=5, limit=1000)
        first, = self.call((SEARCH, args))
        self.assertTrue(first["truncated"])
        rows = first["results"][0]["lines"]
        self.assertEqual(first["nextOffset"], sum(1 for row in rows if row.get("match")))
        last, = self.call((SEARCH, dict(args, offset=first["nextOffset"])))
        self.assertIsNone(last["nextOffset"])
        for page in (first, last):
            self.assertEqual(page["total"], 140)
            self.assertLessEqual(len(json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode()), 128 * 1024)
        rows += last["results"][0]["lines"]
        self.assertEqual([r["line"] for r in rows], list(range(1, 1120)))
        self.assertEqual([r["line"] for r in rows if r.get("match")], list(range(2, 1122, 8)))

    def test_files_page_bytes(self):
        write(self.main, OBJECT, "Ёж")
        write(self.main, MANAGER, "Ёж")
        args = dict(MAIN, query="ёж", output="files")
        with patch("mcp_search.MAX_BYTES", 270):
            first, = self.call((SEARCH, args))
            self.assertEqual(first["nextOffset"], 2)
            last, = self.call((SEARCH, dict(args, offset=first["nextOffset"])))
        self.assertIsNone(last["nextOffset"])
        self.assertEqual([r["modulePath"] for r in first["results"] + last["results"]], sorted([COMMON, OBJECT, MANAGER]))

    def test_comments_in_strings_and_cancellation(self):
        text = ('#Если Сервер Тогда // Ёж\nТ = "Ссылка\n|http://Ёж"; // Ёж\n'
                'Т = "Слово ""//Ёж"""; // Ёж\n#КонецЕсли')
        write(self.main, COMMON, text)
        found = self.ask(SEARCH, self.main.name, query="ёж", skipComments=True, contextLines=5)
        self.assertEqual([r["line"] for r in found["results"][0]["lines"] if r.get("match")], [3, 4])
        handler = Mock()
        handler.server.workspace = self.ws
        handler.gone.return_value = True
        self.assertIsNone(app.mcp_search.request(handler, dict(query="ёж", output="matches")))

    @unittest.skipUnless((APP.parents[2] / "node_modules/@modelcontextprotocol/server/package.json").is_file(),
                         "Direct MCP stdio needs the desktop SDK")
    def test_regex_disconnect_stops_before_second_module(self):
        write(self.main, OBJECT, method("Вторая"))
        root = Path(self.ws.state["workspacePath"])
        port = int(self.origin.rsplit(":", 1)[1])
        # The disposable reader already owns the port that the launcher must discover.
        with patch.object(app.workspace_mcp, "available_port", return_value=port):
            app.workspace_mcp.settings(root, port, True)
        launcher = [sys.executable, "-I", "-B", APP.parents[3] / "starter/workspace.py", "mcp", root]
        direct = ["node", APP / "mcp.mjs", self.origin, self.key]
        for command, how in [(direct, "eof"), (launcher, "eof"), (launcher, "terminate"), (launcher, "kill")]:
            with self.subTest(command=command[0], how=how):
                self.disconnect_search(command, how)

    def disconnect_search(self, command, how):
        between, stopped = Event(), Event()
        gone = app.Handler.gone
        stop = app.reader_processes.stop_service

        def wait_for_disconnect(handler):
            if read.called and not between.is_set():
                between.set()
                select.select([handler.connection], [], [], 6)
            return gone(handler)

        def observe_exit(worker):
            stop(worker)
            stopped.set()

        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as proc:
            try:
                client = MCP(proc)
                self.assertIn(SEARCH, client.tools)
                params = dict(name=SEARCH, arguments=dict(MAIN, query="Ёж|Вторая", regex=True, output="count"))
                with patch.object(app.Handler, "gone", wait_for_disconnect), \
                        patch.object(app.reader_processes, "stop_service", observe_exit), \
                        patch("mcp_search.normalized", wraps=app.mcp_search.normalized) as read:
                    proc.stdin.write(json.dumps(dict(jsonrpc="2.0", id=99, method="tools/call", params=params)) + "\n")
                    proc.stdin.flush()
                    self.assertTrue(between.wait(10))
                    if how == "eof":
                        proc.stdin.close()
                    else:
                        # Leave our write end open until the reader has reaped the regex worker.
                        getattr(proc, how)()
                    self.assertTrue(stopped.wait(4))
                    read.assert_called_once()
                proc.wait(timeout=5)
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.kill()

    def test_filters_and_totals(self):
        for path in (OBJECT, MANAGER, FORM, COMMAND, "Documents/Другой/Ext/ObjectModule.bsl",
                     "Ext/SessionModule.bsl", "InformationRegisters/Цены/Ext/RecordSetModule.bsl",
                     ".metadata/Hidden.bsl", ".BetterTools/Hidden.bsl"):
            write(self.main, path, method("Показать", "    Ёж();\n    Ёж();\n"))
        args = dict(MAIN, query=r"(?i)ё[жз]\s*\(", regex=True, wholeWord=True, skipComments=True,
                    objects=["Document.Заказ", "CommonModule"], moduleTypes=["common", "manager", "form", "command"])
        files, count, one, rest, exact, part, nested, others = self.call(
            (SEARCH, dict(args, output="files")), (SEARCH, dict(args, output="count")),
            (SEARCH, dict(args, output="files", limit=2)), (SEARCH, dict(args, output="files", offset=2)),
            (SEARCH, dict(args, modulePath=MANAGER, output="matches", contextLines=0)),
            (SEARCH, dict(args, objects=["Document"], modulePath="заказ/ext", moduleTypes=["object"])),
            (SEARCH, dict(args, objects=["Document.Заказ.Form.Ввод"])),
            (SEARCH, dict(MAIN, query="Ёж", moduleTypes=["session", "recordSet"], output="count")))
        self.assertEqual(files["results"], [dict(modulePath=p, count=1 if p == COMMON else 2)
                         for p in sorted([MANAGER, FORM, COMMAND, COMMON])])
        self.assertEqual(files["total"], 4)
        self.assertEqual((one["nextOffset"], rest["nextOffset"]), (2, None))
        self.assertEqual(one["results"] + rest["results"], files["results"])
        self.assertEqual(count, dict(project="configuration", total=7, files=4))
        self.assertEqual([r["line"] for r in exact["results"][0]["lines"]], [2, 3])
        self.assertEqual([g["modulePath"] for g in part["results"]], [OBJECT])
        self.assertEqual([g["modulePath"] for g in nested["results"]], [FORM])
        self.assertEqual(others, dict(project="configuration", total=4, files=2))

    def test_unknown_filters_and_aliases(self):
        write(self.main, OBJECT, "Ёж")
        write(self.main, FORM, "Ёж")
        args = dict(MAIN, query="ёж", output="count")
        aliases = ["Документ.Заказ", "Documents", "Документы", "Документы.Заказ.Форма.Ввод", "ОбщиеМодули"]
        replies = self.call(*[(SEARCH, dict(args, objects=[value])) for value in aliases])
        self.assertEqual([r["total"] for r in replies], [2, 2, 2, 1, 1])
        bad = [("objects", ["Doc"]), ("objects", ["Document.Заказ.ObjectModule"]),
               ("moduleTypes", ["object", "objekt"]), ("moduleTypes", ["Module"]), ("moduleTypes", ["http"])]
        for (key, values), reply in zip(bad, self.call(*[(SEARCH, dict(args, **{k: v})) for k, v in bad])):
            self.assertIn(key, reply["error"])
            self.assertIn(values[-1], reply["error"])
            self.assertIn("Document" if key == "objects" else "HTTPService", reply["error"])
        absent, mixed, path, empty, valid = self.call(
            (SEARCH, dict(args, objects=["Document.Закз"])),
            (SEARCH, dict(args, objects=["Document.Закз", "Document.Заказ"])),
            (SEARCH, dict(args, modulePath="Documents/Закз")),
            (SEARCH, dict(args, moduleTypes=["manager"])),
            (SEARCH, dict(args, query="Пусто", objects=["Document.Заказ"])))
        for reply in (absent, mixed):
            self.assertIn("objects", reply["hint"])
            self.assertIn("Document.Закз", reply["hint"])
            self.assertIn("Document.Заказ", reply["hint"])
        self.assertEqual(mixed["total"], 2)
        self.assertIn("modulePath", path["hint"])
        self.assertIn(OBJECT, path["hint"])
        self.assertIn("moduleTypes", empty["hint"])
        self.assertEqual(valid, dict(project="configuration", total=0, files=0))

    def test_filter_guide(self):
        guide, = self.call(("get_tool_guide", dict(toolName=SEARCH)))
        fields = guide["schema"]["properties"]
        self.assertIn("по строкам", fields["query"]["description"])
        self.assertIn("128 КиБ", fields["offset"]["description"])
        types = fields["moduleTypes"]["description"].rstrip(".").split(", ")
        self.assertCountEqual(types, app.mcp_search.MODULE_TYPES.values())

    def test_line_breaks(self):
        plain, grouped, escaped, literal = self.call(
            (SEARCH, dict(MAIN, query="Экспорт\n    Ёж")), (SEARCH, dict(MAIN, query="Экспорт\rЁж", offset=0)),
            (SEARCH, dict(MAIN, query=r"Экспорт\r?\n\s+Ёж", regex=True)),
            (SEARCH, dict(MAIN, query=r"\\n", regex=True)))
        for reply in (plain, grouped):
            self.assertIn("по строкам", reply["error"])
        self.assertIn("по строкам", escaped["hint"])
        self.assertNotIn("hint", literal)

    def test_linked_extensions_and_external(self):
        for name, owner in (("Дополнение", "main"), ("Отдельно", "")):
            root = self.main / name
            write(root, "Configuration.xml", descriptor("Configuration", name, "<CommonModule>Общий</CommonModule>", PURPOSE))
            write(root, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))
            write(root, COMMON, method("Расширение", "    Ёж();\n"))
            self.attach("extension", root, owner=owner)
        write(self.main, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        write(self.main, OUTER, method("Загрузить", "    Ёж();\n"))
        self.attach("external", self.main / "Обмен.xml", owner="main")
        args = dict(MAIN, query="ёж", includeExtensions=True, limit=1)
        first, last, local, external = self.call(
            (SEARCH, args), (SEARCH, dict(args, offset=1)), (SEARCH, dict(MAIN, query="ёж", output="count")),
            (SEARCH, dict(projectName="Обмен", query="ёж", objects=["ExternalDataProcessor.Обмен"], moduleTypes=["object"])))
        self.assertEqual(local["total"], 1)
        self.assertEqual((first["total"], first["nextOffset"], last["nextOffset"]), (2, 1, None))
        self.assertEqual([(g["projectName"], g["modulePath"]) for g in first["results"] + last["results"]],
                         [("Учёт", COMMON), ("Дополнение", COMMON)])
        self.assertEqual(external["project"], "external")
        self.assertEqual(external["results"][0]["modulePath"], OUTER)
        self.assertEqual(external["results"][0]["lines"][0]["method"], "Загрузить")
        for name in ("Дополнение", "Обмен"):
            error = self.ask(SEARCH, name, query="ёж", includeExtensions=True)["error"]
            self.assertIn("includeExtensions", error)

    def test_missing_and_unreadable_extension(self):
        for name in ("Пропало", "Доступно"):
            root = self.folder / name
            write(root, "Configuration.xml", descriptor("Configuration", name, "<CommonModule>Общий</CommonModule>", PURPOSE))
            write(root, COMMON, "Ёж")
            self.attach("extension", root, owner="main")
        missing = self.folder / "Пропало"
        args = dict(MAIN, query="ёж", includeExtensions=True)
        scandir = os.scandir

        def listing(path):
            if str(path) == str(missing):
                raise PermissionError("denied")
            return scandir(path)

        with patch("os.scandir", listing):
            denied, = self.call((SEARCH, dict(args, regex=True)))
        missing.rename(self.folder / "Перенесено")
        cached, = self.call((SEARCH, args))
        key = next(p["id"] for p in self.ws.state["projects"] if p["label"] == missing.name)
        self.ws.dumps.pop(key, None)
        fresh, = self.call((SEARCH, args))
        for reply in (denied, cached, fresh):
            self.assertTrue(reply["incomplete"])
            self.assertEqual(reply["unread"], [dict(projectName=missing.name, path="./")])
            self.assertEqual(reply["total"], 2)
            self.assertEqual([g["projectName"] for g in reply["results"]], ["Учёт", "Доступно"])

    def test_long_rows_and_support(self):
        write(self.main, OBJECT, " " * 600 + "Ёж();" + " " * 300)
        args = dict(MAIN, query="ёж", limit=1, output="matches")
        with patch.object(app.Dump, "permission", lambda _, rel, **kw: (rel == OBJECT, "")):
            first, second = self.call((SEARCH, args), (SEARCH, dict(args, offset=1)))
        group, = first["results"]
        self.assertEqual(group["modulePath"], OBJECT)
        snippet = group["lines"][0]["text"]
        self.assertTrue(snippet.startswith("…") and snippet.endswith("…") and "Ёж();" in snippet)
        self.assertLessEqual(len(snippet), 242)
        self.assertTrue(second["results"][0]["readOnly"])

    def test_incomplete(self):
        write(self.main, OBJECT, "Ёж")
        write(self.main, MANAGER, "")
        (self.main / MANAGER).write_bytes(b"\xff")
        scandir = os.scandir

        def listing(path):
            if str(path) == str((self.main / COMMON).parent):
                raise PermissionError("denied")
            return scandir(path)

        with patch("os.scandir", listing):
            reply = self.ask(SEARCH, self.main.name, query="Ёж", regex=True)
        self.assertTrue(reply["incomplete"])
        self.assertEqual(reply["unreadTotal"], 2)
        self.assertEqual(reply["unread"], ["CommonModules/Общий/Ext/", MANAGER])
        self.assertEqual(reply["results"][0]["modulePath"], OBJECT)

    def test_regex_errors_and_limits(self):
        write(self.main, OBJECT, "a" * 60 + "!")
        bad, slow, ok, long = self.call(
            (SEARCH, dict(MAIN, regex=True, query="[")), (SEARCH, dict(MAIN, regex=True, query="(a+)+$")),
            (SEARCH, dict(MAIN, regex=True, query="^a+!$", output="count")),
            (SEARCH, dict(MAIN, regex=True, query="x" * 513)))
        self.assertIn("регулярном выражении", bad["error"])
        self.assertIn("времени", slow["error"])
        self.assertIn(OBJECT, slow["error"])
        self.assertEqual(ok["total"], 1)
        self.assertIn("512", long["error"])
        for reply in self.call(*[(SEARCH, dict(MAIN, query="ёж", **params))
                                 for params in (dict(contextLines=-1), dict(contextLines=6), dict(offset=-1),
                                                dict(objects=[]), dict(moduleTypes="common"), dict(output="raw"))]):
            self.assertIn("refused", reply)
