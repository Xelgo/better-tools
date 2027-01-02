"""Saved method declarations and complete bodies through the MCP adapter and IDE reader."""
import json
from hashlib import sha256
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

import test_mcp_modules
import module_methods
from test_mcp_modules import COMMON, EMPTY, PURPOSE, McpArea, app, descriptor, method, write
from check_metadata_scenarios import APP, MCP

OTHER = "CommonModules/Сервис/Ext/Module.bsl"
MAIN = dict(projectName="Учёт")
SEARCH = "search_methods"
READ = "read_methods"


def item(*names, path=COMMON, **fields):
    return dict(modulePath=path, methods=list(names), **fields)


class McpMethods(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / MAIN["projectName"]
        self.ext = self.folder / "Дополнение"
        for root, purpose in ((self.main, ""), (self.ext, PURPOSE)):
            write(root, "Configuration.xml", descriptor("Configuration", root.name,
                  "<CommonModule>Общий</CommonModule><CommonModule>Сервис</CommonModule><Catalog>Товары</Catalog>", purpose))
            for name in ("Общий", "Сервис"):
                write(root, f"CommonModules/{name}.xml", descriptor("CommonModule", name))
            write(root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        write(self.main, COMMON, method("ПечатьСписка") + method("Печать"))
        write(self.main, OTHER, method("Печать").replace(" Экспорт", ""))
        self.attach("configuration", self.main)
        self.attach("extension", self.ext, owner="main")

    @unittest.skipUnless((APP.parents[2] / "node_modules/@modelcontextprotocol/server/package.json").is_file(),
                         "Direct MCP stdio needs the desktop SDK")
    def test_direct_open_stdio(self):
        root = self.folder / "Демо"
        write(root, "Configuration.xml", descriptor("Configuration", "Демо", "<CommonModule>Общий</CommonModule>"))
        write(root, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))
        body = method("Пример", "    // строка\n" * 10).strip()
        write(root, COMMON, "\n" * 408 + body + "\n// Чужой комментарий")
        raw = (root / COMMON).read_bytes()
        with subprocess.Popen(["node", APP / "mcp.mjs", root], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              encoding="utf8") as proc:
            try:
                client = MCP(proc)
                self.assertTrue({SEARCH, READ} <= client.tools)
                tools = {t["name"]: t for t in client.request("tools/list", {})["tools"]}
                for name in (SEARCH, READ):
                    self.assertTrue(tools[name]["annotations"]["readOnlyHint"])
                code = client.call("search_in_code", query="пример|комментарий", regex=True, wholeWord=True,
                                   modulePath=COMMON, contextLines=1, skipComments=True, output="matches",
                                   objects=["CommonModule.Общий"], moduleTypes=["common"], offset=0)
                self.assertEqual(code["total"], 1)
                row, = [r for r in code["results"][0]["lines"] if r.get("match")]
                self.assertEqual((row["line"], row["method"]), (409, "Пример"))
                hit, = client.call(SEARCH, query="пример")["results"]
                self.assertEqual((hit["startLine"], hit["endLine"]), (409, 420))
                batch = client.call(READ, items=[item(hit["name"], revision=hit["revision"])])
                read, = batch["items"][0]["methods"]
                self.assertEqual(read["source"], body)
                self.assertEqual(client.call("read_module_source", modulePath=COMMON, startLine=409, endLine=420)["source"], body)
            finally:
                proc.stdin.close()
                try:
                    self.assertEqual(proc.wait(timeout=10), 0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
        self.assertEqual((root / COMMON).read_bytes(), raw)

    def test_names_export_order_and_paging(self):
        query = dict(MAIN, query="пЕчАть")
        full, first, rest, exact, public = self.call(
            (SEARCH, query), (SEARCH, dict(query, limit=1)), (SEARCH, dict(query, offset=1)),
            (SEARCH, dict(query, match="exact")), (SEARCH, dict(query, exportOnly=True)))
        rows = full["results"]
        self.assertEqual((full["projectName"], full["project"], full["total"]), ("Учёт", "configuration", 3))
        self.assertEqual([(r["modulePath"], r["name"], r["export"]) for r in rows],
                         [(COMMON, "Печать", True), (OTHER, "Печать", False), (COMMON, "ПечатьСписка", True)])
        self.assertEqual((first["nextOffset"], rest["nextOffset"]), (1, None))
        self.assertNotIn("revision", rows[2])
        self.assertNotIn("directives", rows[0])
        self.assertNotIn("annotations", rows[0])
        self.assertEqual(first["results"] + rest["results"], rows[:2] + [dict(rows[2], revision=rows[0]["revision"])])
        self.assertEqual(exact["results"], rows[:2])
        self.assertEqual(public["results"], [rows[0], rows[2]])
        self.assertNotIn("source", rows[0])
        self.assertEqual(self.ask(SEARCH, query="Печать")["results"], [])

    def test_filter_before_parsing(self):
        write(self.main, ".metadata/Hidden.bsl", method("ПечатьСписка"))
        write(self.main, OTHER, method("Вызвать", '    ПечатьСписка();\n'))
        with patch("mcp_methods.Module", wraps=module_methods.Module) as parse:
            hit, = self.ask(SEARCH, self.main.name, query="печатьсписка")["results"]
        self.assertEqual(hit["modulePath"], COMMON)
        parse.assert_called_once_with(self.text(self.main))

    def test_split_headers(self):
        text = ("// Procedure\r&НаСервере\rАсинх Процедура// имя\r// ещё\rПечать(\rА) Экспорт\rКонецПроцедуры\r"
                "Async Function\nStraße(\nVal X) Export\nEndFunction")
        (self.main / COMMON).write_bytes(text.encode())
        one, two = self.call((SEARCH, dict(MAIN, query="печать", modulePath=COMMON)),
                             (SEARCH, dict(MAIN, query="STRASSE", match="exact")))
        self.assertEqual([r["name"] for r in one["results"]], ["Печать"])
        self.assertEqual([r["name"] for r in two["results"]], ["Straße"])

    def test_inaccessible_folder(self):
        denied = (self.main / COMMON).parent
        scandir = os.scandir

        def listing(path):
            if str(path) == str(denied):
                raise PermissionError("denied")
            return scandir(path)

        args = dict(MAIN, query="Печать")
        with patch("os.scandir", listing), patch("bsl_service.core", None):
            code, methods = self.call(("search_in_code", args), (SEARCH, args))
        self.assertEqual(code, {"error": "denied"})
        self.assertEqual(methods, code)

    def test_index_skipped_folder(self):
        dump = app.Dump(self.main)
        dump.module_index = Mock()
        folder = COMMON.rsplit("/", 1)[0] + "/"
        dump.module_index.search.side_effect = lambda *args: args[-1](0, folder, "", [], "skipped")
        result = app.mcp_methods.search(dump, (), dict(query="Печать"))
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["unread"], [folder])
        self.assertEqual(result["unreadTotal"], 1)
        dump.module_index.search.side_effect = lambda *args: args[-1](0, "", "", [], "skipped")
        with self.assertRaisesRegex(ValueError, "Каталог проекта недоступен"):
            app.mcp_methods.search(dump, (), dict(query="Печать"))

    def test_stop_during_inventory_and_parse(self):
        dump = app.Dump(self.main)
        args = dict(query="Печать")
        handler = Mock()
        handler.server.workspace = self.ws
        with patch("mcp_methods.Module", wraps=module_methods.Module) as parse:
            handler.gone.side_effect = lambda: parse.called
            body = dict(args, action="search", path="Configuration.xml")
            self.assertIsNone(app.mcp_methods.request(handler, body))
            self.assertEqual(parse.call_count, 1)
            dump.module_index = Mock()
            dump.module_index.search.side_effect = lambda *a: a[-1](0, "", "", [], "")
            with self.assertRaises(ConnectionAbortedError):
                app.mcp_methods.search(dump, (), args, gone=lambda: True)
            self.assertEqual(parse.call_count, 1)

    def test_mcp_abort_stops_request(self):
        script = test_mcp_modules.TOOLS.replace("run(parsed.data, {})",
                                                "run(parsed.data, {mcpReq: {signal: AbortSignal.abort()}})")
        with patch.object(test_mcp_modules, "TOOLS", script), patch("mcp_methods.search", return_value={}) as search:
            result = self.ask(SEARCH, self.main.name, query="Печать")
        self.assertIn("abort", result["error"].lower())
        search.assert_not_called()

    def test_page_reuses_only_unchanged_matches(self):
        args = dict(MAIN, query="Печать", limit=1)
        with patch("mcp_methods.Module", wraps=module_methods.Module) as parse:
            first, second = self.call((SEARCH, args), (SEARCH, dict(args, offset=1)))
            self.assertEqual(parse.call_count, 2)
            self.assertEqual(second["results"][0]["modulePath"], OTHER)
            path = self.main / OTHER
            old = path.stat()
            path.write_bytes(path.read_bytes().replace("Печать".encode(), "Запуск".encode()))
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
            page, = self.call((SEARCH, dict(args, offset=1)))
        self.assertEqual((first["total"], page["total"]), (3, 2))
        self.assertEqual(page["results"][0]["name"], "ПечатьСписка")

    def test_headers_survive_another_query_within_byte_limit(self):
        args = dict(query="Печать", limit=1)
        methods = app.mcp_methods
        costs = []
        for rel in (COMMON, OTHER):
            raw = (self.main / rel).read_bytes()
            headers = methods.declarations(methods.normalized(raw.decode("utf-8-sig")), "печать", "contains")
            costs.append(methods.pack_headers(sha256(raw).hexdigest(), headers)[0])
        for bound, calls in ((sum(costs), 2), (sum(costs) - 1, 3), (1, 4)):
            dump = app.Dump(self.main)
            with self.subTest(bound=bound), patch.object(methods, "PAGE_BYTES", bound), \
                    patch("mcp_methods.Module", wraps=module_methods.Module) as parse:
                self.assertEqual(app.mcp_methods.search(dump, (), args)["total"], 3)
                result = app.mcp_methods.search(dump, (), dict(query="печать", exportOnly=True, match="exact"))
                self.assertEqual(result["total"], 1)
                self.assertEqual(parse.call_count, calls)

    def test_large_page_reuses_all_revisions(self):
        methods = app.mcp_methods
        dump = app.Dump(self.main)
        cache = methods.HeaderCache()
        paths = [(f"M{i:05}.bsl", sha256(str(i).encode()).hexdigest()) for i in range(10000)]
        headers = tuple(methods.Header(name.casefold(), True, name, "function", i, i + 1,
                                       f"Функция {name}(Ссылка, Дата) Экспорт", (), ())
                        for i in range(20) for name in [("Получить" if i % 8 == 0 else "Записать") + str(i)])
        args = dict(query="Получить", limit=100)
        with patch.object(methods, "_headers", cache), patch.object(methods, "Timer"), \
                patch.object(methods, "candidates", return_value=paths), \
                patch.object(methods, "declarations", return_value=headers) as parse, \
                patch.object(dump, "path") as path, patch.object(dump, "permission", return_value=(True, "")):
            path.return_value.read_bytes.side_effect = (str(i).encode() for i in range(len(paths)))
            first = methods.search(dump, (), args)
            self.assertEqual(first["total"], 30000)
            self.assertEqual(parse.call_count, 10000)
            self.assertEqual(len(cache.get(dump)), 10000)
            second = methods.search(dump, (), dict(args, offset=first["nextOffset"]))
            self.assertEqual(second["results"][0]["modulePath"], "M00033.bsl")
            self.assertEqual(second["results"][0]["name"], "Получить8")
            self.assertEqual(parse.call_count, 10000)
            self.assertEqual(path.return_value.read_bytes.call_count, 10000)
            self.assertLessEqual(sum(cost for cost, _ in cache.get(dump).values()), methods.PAGE_BYTES)

    def test_page_filter_and_expiry(self):
        dump = app.Dump(self.main)
        args = dict(query="Печать", limit=1)
        with patch("mcp_methods.monotonic", return_value=0):
            app.mcp_methods.search(dump, (), args)
            page = app.mcp_methods.search(dump, (), dict(args, offset=1, exportOnly=True))
            self.assertEqual(page["total"], 2)
            self.assertEqual(page["results"][0]["name"], "ПечатьСписка")
            app.mcp_methods.search(dump, (), args)
        with patch("mcp_methods.monotonic", return_value=31), patch("mcp_methods.Module", wraps=module_methods.Module) as parse:
            app.mcp_methods.search(dump, (), dict(args, offset=1))
            self.assertEqual(parse.call_count, 2)

    def test_idle_cleanup_and_global_limits(self):
        methods = app.mcp_methods
        write(self.ext, COMMON, method("Печать"))
        main, ext = app.Dump(self.main), app.Dump(self.ext)
        args = dict(query="Печать", modulePath=COMMON)
        cache = methods.HeaderCache()
        with patch.object(methods, "_headers", cache), patch.object(methods, "Timer") as timer, \
                patch.object(methods, "monotonic", return_value=0) as now:
            methods.search(main, (), args)
            now.return_value = 10
            methods.search(main, (), args)
            self.assertTrue(cache.get(main))
            cost, _ = next(iter(cache.get(main).values()))
            with patch.object(methods, "PAGE_BYTES", cost):
                methods.search(ext, (), args)
            self.assertFalse(cache.get(main))
            timer.assert_called_once_with(30, cache.expire)
            timer.return_value.start.assert_called_once()
            now.return_value = 30
            timer.call_args.args[1]()
            self.assertTrue(cache.get(ext))
            timer.assert_called_with(10, cache.expire)
            now.return_value = 40
            timer.call_args.args[1]()
            self.assertFalse(cache.pages)
            self.assertIsNone(cache.timer)
        self.assertLessEqual(methods.PAGE_BYTES, 24 * 1024 * 1024)

    def test_cache_charges_headers_instead_of_bodies(self):
        methods = app.mcp_methods
        write(self.main, COMMON, method("Печать", "    // строка\n" * 1000))
        write(self.ext, COMMON, method("Печать", "    // другое\n" * 1000))
        main, ext = app.Dump(self.main), app.Dump(self.ext)
        args = dict(query="Печать", modulePath=COMMON)
        cache = methods.HeaderCache()
        with patch.object(methods, "_headers", cache), patch.object(methods, "Timer"):
            methods.search(main, (), args)
            cost, _ = next(iter(cache.get(main).values()))
            self.assertLess(cost, 4096)
            with patch.object(methods, "PAGE_BYTES", cost):
                methods.search(ext, (), args)
                self.assertFalse(cache.get(main))
                self.assertTrue(cache.get(ext))

    def test_zero_hints(self):
        absent = dict(MAIN, query="Чужое")
        exact, part, bad = self.call((SEARCH, dict(absent, match="exact")), (SEARCH, absent),
                                     (SEARCH, dict(absent, modulePath="Catalogs/Нет/Ext/ObjectModule.bsl")))
        self.assertIn("match=contains", exact["hint"])
        self.assertNotIn("match=contains", part["hint"])
        for answer in (exact, part, bad):
            self.assertEqual(answer["total"], 0)
            self.assertIn("list_projects", answer["hint"])
            self.assertIn("find_usages", answer["hint"])
        self.assertIn("unread", bad["hint"])
        self.assertIn("list_modules", bad["hint"])
        self.assertIn("get_module_structure", bad["hint"])

    def test_extension_signature_and_exact_lines(self):
        doc = "// Документация\n// Вторая строка"
        signature = 'Асинх Функция Расш_Цена(Знач А = ")",\n    Б = 0) Экспорт'
        source = ('&НаСервере\n&Вместо("Цена")\n' + signature + '\n    Возврат Б;\nКонецФункции;')
        other = "Async Procedure Second(Val X) Export\nEndProcedure"
        text = ('#Область Цены\n' + doc + '\n' + source + '\n// Чужой комментарий\n#КонецОбласти\n'
                '// Процедура Ложная()\n' + other + '\nТ = "Функция Ложная()\n|Процедура Ложная()";')
        write(self.ext, COMMON, "")
        module = dict(projectName=self.ext.name, modulePath=COMMON)
        args = dict(projectName=self.ext.name, items=[item("расш_цена", "SecOnd", "Расш_Цна")])
        for eol in ("\r", "\n", "\r\n"):
            with self.subTest(eol=eol):
                raw = text.replace("\n", eol).encode("utf-8-sig")
                (self.ext / COMMON).write_bytes(raw)
                found, batch, docs, lines, structure, false, english = self.call(
                    (SEARCH, dict(module, query="цЕН")), (READ, args), (READ, dict(args, includeDocumentation=True)),
                    ("read_module_source", dict(module, startLine=4, endLine=9)), ("get_module_structure", module),
                    (SEARCH, dict(module, query="Ложная")), (SEARCH, dict(module, query="second")))
                self.assertEqual(false["results"], [])
                self.assertEqual(found["results"], [dict(modulePath=COMMON, name="Расш_Цена", kind="Функция",
                                 signature=signature, export=True, directives=["&НаСервере"], annotations=['&Вместо("Цена")'],
                                 startLine=4, endLine=9, revision=lines["revision"])])
                self.assertEqual(english["results"][0]["signature"], other.split("\n")[0])
                self.assertEqual(structure, dict(project="extension", methods=[
                    dict(name="Расш_Цена", kind="Функция", line=6, endLine=9),
                    dict(name="Second", kind="Procedure", line=13, endLine=14)]))
                saved, = batch["items"]
                self.assertEqual(saved["revision"], lines["revision"])
                self.assertFalse(saved["readOnly"])
                self.assertEqual(saved["tabs"], lines["tabs"])
                self.assertEqual(saved["textSha256"], lines["textSha256"])
                first, second, missing = saved["methods"]
                self.assertEqual(first, dict(name="Расш_Цена", status="ok", startLine=4, endLine=9, source=source))
                self.assertEqual(lines["source"], first["source"])
                self.assertEqual(second["source"], other)
                self.assertEqual(missing, dict(name="Расш_Цна", status="not_found", suggestions=["Расш_Цена"]))
                documented = docs["items"][0]["methods"][0]
                self.assertEqual((documented["startLine"], documented["source"]), (2, doc + "\n" + source))
                self.assertEqual((self.ext / COMMON).read_bytes(), raw)

    def test_conditional_branches_and_trailing_comment(self):
        first, second = method("Вариант").strip(), method("Вариант", "    Возврат;\n").strip()
        write(self.main, COMMON, f"#Если Сервер Тогда\n{first} // чужой\n#Иначе\n{second}\n#КонецЕсли")
        found, batch = self.call((SEARCH, dict(MAIN, query="вариант")), (READ, dict(MAIN, items=[item("вариант")])))
        self.assertEqual([(r["startLine"], r["endLine"]) for r in found["results"]], [(2, 3), (5, 7)])
        self.assertEqual([r["source"] for r in batch["items"][0]["methods"]], [first, second])

    def test_known_path_after_save_and_conflict(self):
        args = dict(MAIN, modulePath=COMMON)
        with patch("bsl_service._candidates", side_effect=AssertionError), patch.object(self.ws, "view", side_effect=AssertionError):
            prior = self.ask(SEARCH, self.main.name, query="Печать", modulePath=COMMON)["results"][0]
            new = method("Печать", "    Возврат;\n")
            saved = self.ask("edit_module_method", self.main.name, action="replace", modulePath=COMMON,
                             name="Печать", revision=prior["revision"], source=new)
            found, stale, fresh = self.call(
                (SEARCH, dict(args, query="печать", match="exact")),
                (READ, dict(MAIN, items=[item("Печать", revision=prior["revision"]), item("Печать", path=OTHER)])),
                (READ, dict(MAIN, items=[item("Печать", revision=saved["revision"])])))
        hit, = found["results"]
        for key in ("revision", "startLine", "endLine"):
            self.assertEqual(hit[key], saved[key])
        self.assertNotEqual(hit["revision"], prior["revision"])
        self.assertEqual(hit["endLine"], prior["endLine"] + 1)
        conflict, ok = stale["items"]
        self.assertEqual(conflict["status"], "conflict")
        self.assertEqual(conflict["revision"], saved["revision"])
        self.assertEqual(conflict["methods"], [dict(name="Печать", status="conflict")])
        self.assertEqual(ok["methods"][0]["source"], self.text(self.main, OTHER).strip())
        self.assertEqual(fresh["items"][0]["methods"][0]["source"], new.strip())

    def test_empty_absent_binary_invalid_and_locked(self):
        broken, corrupt = "Ext/SessionModule.bsl", "Ext/ExternalConnectionModule.bsl"
        closed = EMPTY.replace("ObjectModule", "ManagerModule")
        write(self.main, COMMON, "")
        write(self.main, broken, "Процедура Печать()\n")
        (self.main / corrupt).write_bytes(b"\xff")
        write(self.main, closed.replace(".bsl", ".bin"), "binary")
        paths = [COMMON, EMPTY, closed, broken, corrupt, OTHER]
        with patch.object(app.Dump, "permission", return_value=(0, "")):
            found, batch, structure = self.call(
                (SEARCH, dict(MAIN, query="Печать")), (READ, dict(MAIN, items=[item("Печать", path=p) for p in paths])),
                ("get_module_structure", dict(MAIN, modulePath=broken)))
        self.assertEqual(found["unreadTotal"], 3)
        self.assertCountEqual(found["unread"], [closed, broken, corrupt])
        self.assertTrue(found["results"][0]["readOnly"])
        self.assertEqual(structure["methods"], [dict(name="Печать", kind="Процедура", line=1)])
        self.assertEqual([i["methods"][0]["status"] for i in batch["items"]],
                         ["not_found", "missing", "unavailable", "parse_error", "unread", "ok"])
        empty, absent, *_, locked = batch["items"]
        self.assertTrue(empty["fileExists"])
        self.assertFalse(absent["fileExists"])
        self.assertTrue(absent["revision"].startswith("missing:"))
        self.assertTrue(locked["readOnly"])
        self.assertFalse((self.main / EMPTY).exists())
        self.assertFalse((self.main / closed).exists())

    def test_whole_answer_limit_and_continuation(self):
        body = "    // " + "я" * 35000 + "\n"
        write(self.main, COMMON, method("А", body))
        write(self.main, OTHER, method("Б", body) + method("В", body * 2))
        batch = self.ask(READ, self.main.name, items=[item("А"), item("Б", "В", path=OTHER)])
        self.assertLessEqual(len(json.dumps(batch, ensure_ascii=False, separators=(",", ":")).encode()), 128 * 1024)
        a, b = batch["items"]
        self.assertEqual(a["methods"][0]["source"], method("А", body).strip())
        self.assertEqual(b["methods"], [
            dict(name="Б", status="not_read", startLine=1, endLine=3, next=READ),
            dict(name="В", status="too_large", startLine=4, endLine=7, next="read_module_source")])
        self.assertIn("read_module_source", batch["hint"])
        retry = self.ask(READ, self.main.name, items=[item("Б", path=OTHER, revision=b["revision"])])
        self.assertEqual(retry["items"][0]["methods"][0]["source"], method("Б", body).strip())
        # Retrying by name would just return the first branch again.
        write(self.main, COMMON, "#Если Сервер Тогда\n" + method("А", body) + "#Иначе\n" + method("А", body) + "#КонецЕсли")
        batch = self.ask(READ, self.main.name, items=[item("А")])
        first, second = batch["items"][0]["methods"]
        self.assertEqual(first["source"], method("А", body).strip())
        self.assertEqual(second, dict(name="А", status="not_read", startLine=6, endLine=8, next="read_module_source"))

    def test_guide_and_limits(self):
        names = [SEARCH, READ, "read_module_source", "get_module_structure"]
        status, search, read, source, structure = self.call(
            ("get_server_status", {}), *(("get_tool_guide", dict(toolName=name)) for name in names))
        self.assertTrue(set(names) <= set(status["tools"]))
        self.assertIn(READ, source["description"])
        self.assertIn(SEARCH, structure["description"])
        self.assertIn("unread", search["description"])
        self.assertIn("десятки секунд", search["description"])
        self.assertIn("get_module_structure", search["description"])
        for guide in (search, read):
            self.assertIn("Пример", guide["description"])
            self.assertIn("projectName", guide["schema"]["required"])
        for result in self.call((READ, dict(MAIN, items=[item("А")] * 21)),
                                (READ, dict(MAIN, items=[item(*(["А"] * 26))] * 2)),
                                (READ, dict(MAIN, items=[item()])), (SEARCH, dict(MAIN, query=" ", limit=0))):
            self.assertIn("refused", result)
