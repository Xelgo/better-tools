"""Saved code search through the MCP schemas, adapter and workspace reader."""
import os
from unittest.mock import Mock, patch

from test_mcp_modules import COMMON, OUTER, PURPOSE, McpArea, app, descriptor, method, write

SEARCH = "search_in_code"
MAIN = dict(projectName="Учёт")
OBJECT = "Documents/Заказ/Ext/ObjectModule.bsl"
MANAGER = "Documents/Заказ/Ext/ManagerModule.bsl"
FORM = "Documents/Заказ/Forms/Ввод/Ext/Form/Module.bsl"
COMMAND = "Documents/Заказ/Commands/Печать/Ext/CommandModule.bsl"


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
        self.assertEqual(ok["total"], 1)
        self.assertIn("512", long["error"])
        for reply in self.call(*[(SEARCH, dict(MAIN, query="ёж", **params))
                                 for params in (dict(contextLines=-1), dict(contextLines=6), dict(offset=-1),
                                                dict(objects=[]), dict(moduleTypes="common"), dict(output="raw"))]):
            self.assertIn("refused", reply)
