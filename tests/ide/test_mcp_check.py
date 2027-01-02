"""check_module and check_object of the MCP adapter: diagnostics of saved modules, apart from the drafts in the editor."""

import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tomllib
import unittest
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import urlsplit
from urllib.request import url2pathname

BASE = Path(__file__).resolve().parents[2]
IDE = BASE / "ide/packages/desktop/one-c"
sys.path.insert(0, str(BASE / "tests"))
sys.path.insert(0, str(IDE))
import app
import bsl_corpus
import bsl_service
import check_forms
from projects import prefix
from storage import exclusive_lock, root_key

FAKE = Path(__file__).with_name("fake_analyzer.py")
# The tool itself needs the SDK, which the CI does not install. The rest of the way is real.
REQUEST = """const { api } = await import(process.argv[1]);
const { checkModule, checkObject } = await import(new URL("mcpCheck.mjs", process.argv[1]));
const defaults = { includeAll: false, offset: 0, limit: 100, waitSeconds: 10 };
const answers = [];
for (const args of JSON.parse(process.argv[4]))
  answers.push(await (args.fqn ? checkObject(api, args) : checkModule(api, { ...defaults, ...args })).catch((error) => ({ error: error.message })));
console.log(JSON.stringify(answers));"""
# The real host of Electron starts Node.js instead of the analyzer: the file "lsp" of the current folder.
HOST = """const { createBslHost } = await import(process.argv[1]);
const { translator } = await import(new URL("language.ts", process.argv[1]));
const [folder, temp, start] = process.argv.slice(2);
const output = { on() {}, write(line) { process.stdout.write(line); return true; } };
createBslHost(output, folder, temp, translator).receive(
  "1 " + start);"""


@unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
class McpCheck(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        empty = self.folder / "empty"
        empty.mkdir()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"),
                                     BSL_PLATFORM_PATH=str(empty), BSL_PLATFORM_HELP_CORPUS="", ONEC_NO_LSP=""))
        self.control = self.folder / "control"
        self.control.mkdir()
        fake_args = ["-X", "utf8", str(FAKE), str(self.control)]
        self.enterContext(patch.dict(os.environ, ONEC_BSL_ANALYZER=sys.executable))
        self.enterContext(patch.object(bsl_service, "command", lambda executable: [str(executable), *fake_args]))
        self.root = self.folder / "Проект"
        doc = check_forms.project(self.root, extra="<Catalog>Товары</Catalog>")["doc"]
        # The catalog has no module files, as in an export with empty modules.
        check_forms.write(self.root, "Catalogs/Товары.xml", check_forms.descriptor("Catalog", "Товары"))
        self.module = f"Documents/{doc}/Ext/ObjectModule.bsl"
        self.other = f"Documents/{doc}/Ext/ManagerModule.bsl"

    def serve(self, area=None):
        """The project lies outside the workspace unless its own folder is opened."""
        if not area:
            area = self.folder / "Область"
            area.mkdir()
        self.ws = ws = app.Workspace(app.Dump(area))
        self.server = server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(ws.close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(area), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        if area != self.root:
            self.attach("configuration", self.root)
        self.name = ws.state["projects"][0]["label"]

    def attach(self, kind, path, **values):
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind=kind, path=str(path), **values))

    def ask(self, *calls):
        calls = [dict(projectName=self.name, modulePath=self.module) | call for call in calls]
        result = subprocess.run(
            ["node", "--input-type=module", "-e", REQUEST, (IDE / "mcpReader.mjs").as_uri(),
             f"http://127.0.0.1:{self.server.server_port}", self.server.workspace_key, json.dumps(calls)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def check(self, **call):
        return self.ask(call)[0]

    def codes(self, reply):
        self.assertEqual(reply.get("state"), "checked", reply)
        return [d["code"] for d in reply["diagnostics"]]

    def refused(self, reply, state):
        self.assertEqual(reply.get("state"), state, reply)
        self.assertTrue(reply["message"])
        self.assertFalse({"total", "diagnostics"} & set(reply))

    def write(self, text, path=None):
        check_forms.write(self.root, path or self.module, text)

    @property
    def language(self):
        return self.ws.language(self.ws.resolve(self.module)[0])

    def draft(self, text):
        """What the editor does after a pause in typing."""
        reply = self.language.assist(dict(action="diagnostic", path=self.module, text=text))
        return [d["code"] for d in reply["items"]]

    def turn(self, name, value="on"):
        (self.control / name).write_text(value)
        if value == "on":
            self.addCleanup(self.turn, name, "off")

    def log(self):
        file = self.control / "log"
        return [json.loads(line) for line in file.read_text("utf-8").splitlines()] if file.exists() else []

    def test_disabled_checks(self):
        import bsl_settings
        self.serve()
        self.write("Чисто")
        project = self.ws.state["projects"][0]
        for rules in (dict(LineLength=False), dict.fromkeys(bsl_settings.RULES, False)):
            data = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[dict(name="Test", rules=rules)]))
            request = dict(op="read", revision=self.ws.state["revision"])
            stamps = bsl_settings.command(self.ws, request).get("stamps")
            bsl_settings.command(self.ws, dict(request, op="save", changes={project["id"]: data}, stamps=stamps))
            result = self.check()
            with self.subTest(count=len(rules)):
                if len(rules) == 1:
                    self.assertEqual(result["state"], "checked")
                    self.assertEqual(result.get("disabledByIDE"), ["LineLength"])
                else:
                    self.refused(result, "skipped")
                    self.assertIn("выключены", result["message"])

    def test_saved_module(self):
        self.serve()
        self.write("\n  СОВЕТ\n  ВНИМАНИЕ\nОШИБКА СВЕДЕНИЯ")
        raw = (self.root / self.module).read_bytes()
        brief, full, first, last = self.ask(
            {}, dict(includeAll=True), dict(limit=1), dict(limit=1, offset=1))
        self.assertEqual(self.codes(brief), ["ВНИМАНИЕ", "ОШИБКА"])
        self.assertEqual([(d["line"], d["column"], d["severity"]) for d in brief["diagnostics"]],
                         [(3, 3, "warning"), (4, 1, "error")])
        self.assertEqual((brief["total"], brief["hidden"], brief["nextOffset"]), (2, 2, None))
        self.assertEqual(brief["revision"], sha256(raw).hexdigest())
        self.assertEqual(self.codes(full), ["СОВЕТ", "ВНИМАНИЕ", "ОШИБКА", "СВЕДЕНИЯ"])
        self.assertEqual((self.codes(first), first["nextOffset"]), (["ВНИМАНИЕ"], 1))
        self.assertEqual((self.codes(last), last["nextOffset"]), (["ОШИБКА"], None))
        self.assertEqual((self.root / self.module).read_bytes(), raw)
        self.write("Чисто")
        self.assertEqual(self.codes(self.check()), [])

    def test_saved_method_and_line_filters(self):
        self.serve(self.root)
        text = ("// ОШИБКА\r\n&НаСервере // СОВЕТ\rПроцедура Проверка()\n"
                "\t// ВНИМАНИЕ СВЕДЕНИЯ\nКонецПроцедуры // ВНИМАНИЕ\n// ОШИБКА")
        (self.root / self.module).write_bytes(text.encode("utf-8-sig"))
        self.assertEqual(self.check()["state"], "checked")
        self.assertEqual(self.draft("// Черновик"), [])
        method = dict(method="проверка", includeAll=True)
        full, selected, lines, first, second, errors = self.ask(
            dict(includeAll=True), method, dict(startLine=2, endLine=5, includeAll=True),
            dict(method, severity="warning", limit=1), dict(method, severity="warning", limit=1, offset=1),
            dict(severity="error"))
        self.assertNotIn("hiddenBySeverity", full)
        self.assertEqual(self.codes(full), ["ОШИБКА", "СОВЕТ", "ВНИМАНИЕ", "СВЕДЕНИЯ", "ВНИМАНИЕ", "ОШИБКА"])
        self.assertEqual(selected, lines)
        self.assertEqual(self.codes(selected), self.codes(full)[1:-1])
        self.assertEqual(selected["hiddenBySeverity"], dict(error=2, warning=0, info=0, hint=0))
        self.assertEqual((first["total"], first["hidden"], first["nextOffset"]), (2, 4, 1))
        self.assertEqual(first["hiddenBySeverity"], dict(error=2, warning=0, info=1, hint=1))
        self.assertEqual([p["diagnostics"][0]["line"] for p in (first, second)], [4, 5])
        self.assertIsNone(second["nextOffset"])
        self.assertEqual([d["line"] for d in errors["diagnostics"]], [1, 6])
        self.assertLess(len(json.dumps(first)), len(json.dumps(full)) // 2)
        self.assertIn("не найден", self.check(method="Отсутствует")["error"])
        self.assertIn("method", self.check(method="Проверка", startLine=2)["error"])
        self.assertIn("диапазона", self.check(startLine=4, endLine=3)["error"])
        self.assertEqual(self.codes(self.check(endLine=7, includeAll=True)), self.codes(full))
        self.assertEqual(self.codes(self.check(ranges=[[1, 2], [6, 7]], includeAll=True)),
                         ["ОШИБКА", "СОВЕТ", "ОШИБКА"])
        for args in (dict(startLine=9000), dict(ranges=[[1, 2], [7, 8]])):
            self.assertIn("конец модуля", self.check(**args)["error"])
        self.write("Процедура Проверка()\nКонецПроцедуры\n" * 2)
        self.assertIn("несколько раз", self.check(method="Проверка")["error"])
        self.write("Процедура Проверка()")
        self.assertIn("нет окончания", self.check(method="Проверка")["error"])

    def test_own_rules(self):
        """The editor and MCP show them next to the report of the analyzer, also if the module is broken."""
        self.serve()
        text = ('Процедура А()\nЗапрос = Новый Запрос("ВЫБРАТЬ &Б");\nЗапрос.Выполнить();\n'
                "КонецПроцедуры // ВНИМАНИЕ")
        self.write(text)
        reply = self.check()
        self.assertEqual(self.codes(reply), ["QueryParameterNotSet", "ВНИМАНИЕ"])
        self.assertEqual([reply["diagnostics"][0][k] for k in ("line", "column", "severity")], [2, 32, "warning"])
        self.assertEqual(self.draft(text), ["ВНИМАНИЕ", "QueryParameterNotSet"])
        self.assertEqual(self.draft(text + "\nПроцедура"), ["ВНИМАНИЕ"])
        self.write("Процедура А()\n\tЖдать Б();\nКонецПроцедуры")
        self.language.assist(dict(action="close", path=self.module))
        reply = self.check()
        self.assertEqual([[d[k] for k in ("code", "line", "column", "severity")] for d in reply["diagnostics"]],
                         [["AwaitOutsideAsync", 2, 2, "error"]])

    def test_external_form_data_method(self):
        self.serve()
        root = self.folder / "Внешние"
        form = "Проба/Forms/Карточка/Ext/Form/Module.bsl"
        check_forms.write(root, "Проба.xml", check_forms.descriptor("ExternalDataProcessor", "Проба", "<Form>Карточка</Form>"))
        check_forms.write(root, "Проба/Forms/Карточка.xml", check_forms.descriptor("Form", "Карточка"))
        check_forms.write(root, "Проба/Forms/Карточка/Ext/Form.xml", '<Form><Attributes><Attribute name="Объект">'
                          '<Type><Type>cfg:ExternalDataProcessorObject.Проба</Type></Type>'
                          '<MainAttribute>true</MainAttribute></Attribute></Attributes></Form>')
        check_forms.write(root, "Проба/Ext/ObjectModule.bsl", "Функция НайтиДубли() Экспорт\nВозврат 1;\nКонецФункции")
        text = "&НаСервере\nПроцедура Чтение()\n    Объект.НайтиДубли();\nКонецПроцедуры"
        check_forms.write(root, form, text)
        self.attach("external", root / "Проба.xml", owner=self.ws.state["projects"][0]["id"])
        project = self.ws.state["projects"][-1]
        answer = self.check(projectName=project["label"], modulePath=form)
        self.assertEqual(self.codes(answer), ["FormDataObjectMethod"])
        self.assertEqual([answer["diagnostics"][0][k] for k in ("severity", "line", "column")], ["error", 3, 12])
        server = self.ws.language(self.ws.resolve(prefix(project["id"]) + form)[0])

        def draft(code):
            response = server.assist(dict(action="diagnostic", path=form, text=code))
            return [d["code"] for d in response["items"]]

        self.assertEqual(draft(text), ["FormDataObjectMethod"])
        fixed = text.replace("Объект.Найти", 'Значение = РеквизитФормыВЗначение("Объект"); Значение.Найти')
        self.assertEqual(draft(fixed), [])

    def test_external_form_builtin(self):
        self.serve()
        root = self.folder / "Обработки"
        form = "Проба/Forms/Карточка/Ext/Form/Module.bsl"
        check_forms.write(root, "Проба.xml", check_forms.descriptor("ExternalDataProcessor", "Проба", "<Form>Карточка</Form>"))
        check_forms.write(root, "Проба/Forms/Карточка.xml", check_forms.descriptor("Form", "Карточка"))
        check_forms.write(root, "Проба/Forms/Карточка/Ext/Form.xml", "<Form/>")
        check_forms.write(root, form, "&НаКлиенте\nПроцедура Открыть(Команда)\nКонецПроцедуры")
        self.attach("external", root / "Проба.xml", owner=self.ws.state["projects"][0]["id"])
        options = dict(projectName=self.ws.state["projects"][-1]["label"], modulePath=form)
        brief, full, obj = self.ask(options, dict(options, includeAll=True),
                                    dict(options, fqn="ExternalDataProcessor.Проба"))
        for reply in (brief, full):
            self.assertEqual(self.codes(reply), ["BuiltinMethodConflict"])
            self.assertEqual([reply["diagnostics"][0][k] for k in ("line", "column", "severity")], [2, 11, "error"])
        self.assertEqual([(f["path"], f["line"]) for f in obj["findings"] if f["code"] == "BuiltinMethodConflict"],
                         [(form, 2)])

    def test_builtin_in_direct_draft(self):
        self.serve(self.root)
        self.check()
        self.assertEqual(self.draft("Procedure Write()\nEndProcedure"), ["BuiltinMethodConflict"])
        self.assertEqual(self.codes(self.check()), [])

    def test_draft_is_kept(self):
        self.serve()
        self.write("ОШИБКА")
        self.check()
        self.assertEqual(self.draft("ВНИМАНИЕ"), ["ВНИМАНИЕ"])
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertEqual(self.language.versions[(self.root / self.module).as_uri()][1], "ВНИМАНИЕ")
        with patch.object(bsl_service.LanguageServer, "_diagnose", side_effect=TimeoutError()):
            self.refused(self.check(), "failed")
        self.assertEqual(self.language.versions[(self.root / self.module).as_uri()][1], "ВНИМАНИЕ")
        self.assertEqual(self.draft("ВНИМАНИЕ"), ["ВНИМАНИЕ"])
        self.assertEqual(sum(row["method"] == "initialize" for row in self.log()), 1)

    def test_rename_preview_restores_analyzer_buffer(self):
        self.serve()
        self.check()
        server = self.language
        uri = (self.root / self.module).as_uri()
        preview = dict(action="diagnostic", path=self.module, preview=True, text="ОШИБКА")
        self.assertEqual([d["code"] for d in server.assist(preview)["items"]], ["ОШИБКА"])
        self.assertNotIn(uri, server.versions)
        self.assertEqual(self.draft("ВНИМАНИЕ"), ["ВНИМАНИЕ"])
        self.assertEqual([d["code"] for d in server.assist(preview)["items"]], ["ОШИБКА"])
        self.assertEqual(server.versions[uri][1], "ВНИМАНИЕ")
        with patch.object(server, "_diagnose", side_effect=TimeoutError()), self.assertRaises(TimeoutError):
            server.assist(preview)
        self.assertEqual(server.versions[uri][1], "ВНИМАНИЕ")
        with patch.object(server, "_request", return_value={"contents": "type"}):
            server.assist(dict(preview, action="hover", line=0, character=1))
        self.assertEqual(server.versions[uri][1], "ВНИМАНИЕ")

    def test_open_tab_without_changes(self):
        self.serve()
        self.write("Чисто", self.other)
        # The file has the line ends of Windows, the tab those of the editor.
        (self.root / self.module).write_bytes("ЗОВЁТ\r\nВНИМАНИЕ".encode())
        self.check()
        self.assertEqual(self.draft("ЗОВЁТ\nВНИМАНИЕ"), ["НетМетода", "ВНИМАНИЕ"])
        # The other module gets the method, so the report of the open tab is out of date.
        self.language.assist(dict(action="diagnostic", path=self.other, text="ЦЕЛЬ"))
        self.assertEqual(self.codes(self.check()), ["ВНИМАНИЕ"])
        # The tab stays open with its text.
        self.assertEqual(self.language.versions[(self.root / self.module).as_uri()][1], "ЗОВЁТ\nВНИМАНИЕ")

    def test_no_result_is_not_a_clean_module(self):
        self.serve()
        self.write("ОШИБКА")
        dump = self.ws.resolve(self.module)[0]
        with patch.dict(os.environ, ONEC_BSL_ANALYZER=str(self.folder / "missing")):
            self.refused(self.check(), "missing")
        self.ws.release_indexer(dump)
        self.turn("loading")
        for reply in self.ask(dict(waitSeconds=0), dict(waitSeconds=1)):
            self.refused(reply, "starting")
        self.turn("loading", "off")
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        process = self.language.process
        with patch.object(app.Dump, "permission", lambda *args, **kwargs: (0, "")):
            self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.ws.release_indexer(dump)
        self.assertTrue(process.stdin.closed and process.stdout.closed)
        self.turn("crash")
        self.refused(self.check(), "failed")
        process = self.language.process
        self.ws.release_indexer(dump)
        self.assertTrue(process.stdin.closed and process.stdout.closed)

    def test_wait_ends_with_loading(self):
        self.serve()
        self.write("ОШИБКА")
        self.turn("loading")
        timer = threading.Timer(1.5, self.turn, ("loading", "off"))
        timer.start()
        self.addCleanup(timer.join)
        started = time.monotonic()
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertLess(time.monotonic() - started, 9)

    def test_projects(self):
        self.serve()
        extension = self.folder / "Расширение"
        inner = "CommonModules/Общий/Ext/Module.bsl"
        check_forms.write(extension, "Configuration.xml", check_forms.descriptor(
            "Configuration", "Расширение", "<CommonModule>Общий</CommonModule>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        check_forms.write(extension, "CommonModules/Общий.xml", check_forms.descriptor("CommonModule", "Общий"))
        check_forms.write(extension, inner, "ОШИБКА")
        self.attach("extension", extension, owner=self.ws.state["projects"][0]["id"])
        self.write("Чисто")
        main, own, foreign, unknown, empty = self.ask(
            {}, dict(projectName="Расширение", modulePath=inner), dict(modulePath=inner),
            dict(projectName="Нет"), dict(modulePath="Catalogs/Товары/Ext/ObjectModule.bsl"))
        self.assertEqual((self.codes(main), self.codes(own)), ([], ["ОШИБКА"]))
        self.assertEqual((main["project"], own["project"]), ("configuration", "extension"))
        self.assertIn("error", foreign)
        self.assertIn("Расширение", unknown["error"])
        self.assertIn("нет файла", empty["error"])

    def test_object(self):
        self.serve()
        extension = self.folder / "Расширение"
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        check_forms.write(extension, "Configuration.xml", check_forms.descriptor(
            "Configuration", "Расширение", "<Catalog>Свой</Catalog>", purpose))
        check_forms.write(extension, "Catalogs/Свой.xml", check_forms.descriptor(
            "Catalog", "Свой", "", "<Owners><xr:Item>Catalog.Товары</xr:Item></Owners>"))
        self.attach("extension", extension, owner=self.ws.state["projects"][0]["id"])
        clean, own, foreign, unknown = self.ask(
            dict(fqn="Catalog.Товары", limit=1), dict(fqn="Catalog.Свой", projectName="Расширение"),
            dict(fqn="Catalog.Свой"), dict(fqn="Catalog.Товары", projectName="Нет"))
        self.assertEqual((clean["state"], clean["project"], clean["findings"]), ("checked", "configuration", []))
        self.assertEqual((own["project"], [f["code"] for f in own["findings"]]), ("extension", ["reference"]))
        self.assertEqual((own["findings"][0]["path"], own["findings"][0]["severity"]), ("Catalogs/Свой.xml", "warning"))
        self.assertIn("не найден", foreign["error"])
        self.assertIn("Расширение", unknown["error"])

    def test_electron_shutdown_is_not_an_analyzer_error(self):
        for shutdown in (True, False):
            with self.subTest(shutdown=shutdown):
                host = app.ElectronHost()
                events = Mock()
                language = bsl_service.LanguageServer(app.Dump(self.root), host, events=events)
                with patch.object(host, "send"):
                    channel = host.open("override", sys.executable)
                language.process = channel
                host.closed = shutdown
                host.finish(channel.key, reason="" if shutdown else "unexpected exit")
                language._read()
                language.close()
                if shutdown:
                    events.add.assert_not_called()
                else:
                    events.add.assert_called_once_with("error", "BSL", "unexpected exit", "")

    def test_analyzer_fails_during_check(self):
        self.serve()
        self.write("ВНИМАНИЕ")
        self.check()
        for error in (TimeoutError(), RuntimeError("BSL Analyzer closed")):
            with patch.object(bsl_service.LanguageServer, "_diagnose", side_effect=error):
                self.refused(self.check(), "failed")
        self.assertEqual(self.codes(self.check()), ["ВНИМАНИЕ"])
        # The project scan of the IDE still gets an error and leaves an open tab alone.
        scan = dict(action="checkFile", path=self.module)
        with patch.object(bsl_service.LanguageServer, "_diagnose", side_effect=TimeoutError()):
            self.assertRaises(TimeoutError, self.language.assist, dict(scan))
        self.draft("ВНИМАНИЕ")
        self.assertEqual(self.language.assist(dict(scan)), dict(open=True))

    def test_direct_opening(self):
        self.serve(self.root)
        self.write("ОШИБКА")
        before = {p for p in self.root.rglob("*") if ".metadata" not in p.parts}
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertEqual({p for p in self.root.rglob("*") if ".metadata" not in p.parts}, before)

    def test_semicolon_in_direct_draft_and_saved_module(self):
        self.serve(self.root)
        start = 'Вывести("😀")'
        column = len(start.encode("utf-16-le")) // 2
        text = start + " // комментарий\r\nДля Номер = 1 По 2 Цикл\r\nКонецЦикла;"
        self.write(text)

        def report(*args):
            return dict(items=[dict(code="SemicolonPresence", message=";", severity=3, quickFix=True,
                                    range=dict(start=dict(line=0, character=column - 1),
                                               end=dict(line=0, character=column)))])

        with patch.object(bsl_service.LanguageServer, "_collect_diagnostics", side_effect=report):
            self.assertEqual(self.codes(self.check(severity="error")), ["SemicolonPresence"])
            draft = dict(action="diagnostic", path=self.module, text=text)
            item, = self.language.assist(draft)["items"]
            self.assertEqual((item["severity"], item["quickFix"]), (1, True))
            for tail in ("", " // конец", "\nИначеЕсли А Тогда", "\nКонецЕсли;", "\nEndProcedure",
                         "\nExcept", "\nEndDo;", "\n#Если Клиент Тогда\nА();\n#КонецЕсли"):
                with self.subTest(tail=tail):
                    item, = self.language.assist(dict(draft, text=start + tail))["items"]
                    self.assertEqual(item["severity"], 3)
            with patch.object(self.language, "severity", {"SemicolonPresence": 4}):
                self.assertEqual(self.language.assist(draft)["items"][0]["severity"], 4)

    def start(self, version="", project=0, module=None):
        """Check the module in a new analyzer. Return its folder and the settings written for it, if any."""
        projects = self.ws.state["projects"]
        projects[0]["version"] = version
        module = module or self.module
        dump = self.ws.resolve(prefix(projects[project]["id"]) + module)[0]
        self.ws.release_indexer(dump)
        self.reply = self.check(projectName=projects[project]["label"], modulePath=module)
        self.assertEqual(self.codes(self.reply), ["ОШИБКА"])
        uri = [row["root"] for row in self.log() if row["method"] == "initialize"][-1]
        root = Path(url2pathname(urlsplit(uri).path))
        if root == dump.root:
            return root, None
        self.assertTrue(root.is_relative_to(self.ws.runtime / "tmp"), root)
        return root, tomllib.loads((root / "bsl-analyzer.toml").read_text("utf-8"))

    def test_settings_of_a_configuration(self):
        self.serve()
        self.write("ОШИБКА")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        # A short version would give false reports, so the analyzer does not get it.
        for version in ("", "8.3"):
            settings = self.start(version)[1]
            self.assertNotIn("min_platform_version", settings)
            self.assertEqual(settings["diagnostics"]["parameters"], dict(UnresolvedName=True))
        for version in ("8.3.27.1786", "8.3.17"):
            root, settings = self.start(version)
            self.assertEqual(settings["min_platform_version"], version)
            self.assertEqual(settings["source"]["root"], self.root.as_posix())
            self.assertEqual({(root / path).resolve() for path in settings["source"]["exclude"]},
                             {self.root / name for name in (".git", "build", ".vscode")})
            self.assertEqual(settings["diagnostics"]["parameters"], dict(UnresolvedName=True))
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, before)

    def test_json_rules_exclude_service_folders(self):
        import bsl_settings
        self.serve()
        self.write("ОШИБКА")
        project = self.ws.state["projects"][0]
        config = self.root / ".bsl-analyzer.json"
        config.write_bytes(b'{"diagnostics":{"parameters":{"MagicNumber":false}}}')
        for name in (".git", "build", ".vscode"):
            check_forms.write(self.root, name + "/hidden.bsl", "ОШИБКА")
        profile = dict(name="Local", rules={"LineLength": False})
        prefs = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[profile]))
        request = dict(op="read", revision=self.ws.state["revision"])
        stamps = bsl_settings.command(self.ws, request).get("stamps")
        bsl_settings.command(self.ws, dict(request, op="save", changes={project["id"]: prefs}, stamps=stamps))
        root, settings = self.start()
        self.assertEqual({(root / path).resolve() for path in settings["source"]["exclude"]},
                         {self.root / name for name in (".git", "build", ".vscode")})
        self.assertEqual(settings["diagnostics"]["parameters"], dict(MagicNumber=False, LineLength=False))
        self.assertEqual(json.loads(config.read_bytes())["diagnostics"]["parameters"], dict(MagicNumber=False))

    def settings_page(self):
        import bsl_settings
        return bsl_settings.command(self.ws, dict(op="read", revision=self.ws.state["revision"]))

    def json_override(self, original, *, direct=False, ignored=None):
        import bsl_settings
        self.serve(self.root if direct else None)
        self.write("ОШИБКА")
        check_forms.write(self.root, "build/hidden.bsl", "ОШИБКА")
        config = self.root / (".bsl-language-server.json" if direct else ".bsl-analyzer.json")
        config.write_bytes(json.dumps(original).encode())
        profile = dict(name="Local", rules=dict(MagicNumber=True), parameters=dict(LineLength=dict(maxLineLength=155)))
        prefs = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[profile]))
        request = dict(op="read", revision=self.ws.state["revision"])
        stamps = bsl_settings.command(self.ws, request)["stamps"]
        bsl_settings.command(self.ws, dict(request, op="save", changes={"": prefs}, stamps=stamps))
        reply = self.check()
        self.assertEqual(self.codes(reply), ["ОШИБКА"])
        uri = next(row["root"] for row in self.log() if row["method"] == "initialize")
        root = Path(url2pathname(urlsplit(uri).path))
        self.assertEqual(json.loads(config.read_bytes()), original)
        self.assertFalse((root / "configuration").exists())
        if direct:
            data = tomllib.loads((root / "bsl-analyzer.toml").read_text("utf8"))
            self.assertEqual(Path(data["source"]["root"]), self.root)
            self.assertIn(self.ws.runtime, {(root / path).resolve() for path in data["source"]["exclude"]})
        else:
            data = json.loads((root / config.name).read_bytes())
            self.assertEqual(Path(data["configurationRoot"]), self.root)
        self.assertEqual(reply.get("ignoredJsonFields"), ignored)
        key = self.ws.state["projects"][0]["id"]
        self.assertEqual(self.settings_page()["ignoredJsonFields"].get(key), ignored)
        self.assertEqual(data["diagnostics"]["parameters"], dict(MagicNumber=True, LineLength=dict(maxLineLength=155)))
        return data

    def test_json_fields_with_exclusions(self):
        original = dict(language="en", targetPlatformVersion="8.3.27", minPlatformVersion="8.3.21",
                        compatibilityMode="Version8_3_21", platformHelp=dict(source="bundled"), features={})
        data = self.json_override(original)
        self.assertEqual({k: data[k] for k in original}, original)

    def test_json_fields_direct(self):
        data = self.json_override(dict(language="ru", targetPlatformVersion="8.3.27", minPlatformVersion="8.3.21",
            compatibilityMode="Version8_3_21", platformHelp=dict(source="external", path="help"),
            diagnostics=dict(ordinaryAppSupport=False), analysis=dict(diffBase="main"),
            features=dict(mapKeyTypes=False)), direct=True, ignored=[
                "analysis.diffBase", "diagnostics.ordinaryAppSupport", "features.mapKeyTypes", "language",
                "platformHelp.path", "platformHelp.source"])
        self.assertEqual(data["target_platform_version"], "8.3.27")
        self.assertEqual(data["min_platform_version"], "8.3.21")
        self.assertEqual(data["compatibility_mode"], "Version8_3_21")
        self.assertFalse({"platform_help", "analysis", "features"} & data.keys())
        self.assertNotIn("ordinaryAppSupport", data["diagnostics"])

    def test_direct_json_inputs(self):
        self.serve(self.root)
        self.write("ОШИБКА")
        config = self.root / ".bsl-analyzer.json"
        for data, field in [
            (dict(externals=[dict(name="E", path="epf/E", configurationRoot=".")]), "externals"),
            (dict(analysis=dict(note=1)), "analysis.note"),
        ]:
            with self.subTest(field=field):
                config.write_text(json.dumps(data))
                settings = self.start()[1]
                self.assertNotIn("externals", settings["source"])
                self.assertNotIn("analysis", settings)
                self.assertEqual(self.reply["ignoredJsonFields"], [field])

    def test_direct_json_parameters(self):
        self.serve(self.root)
        self.write("ОШИБКА")
        params = dict(MagicNumber=False, Unknown=True, LineLength=dict(maxLineLength=145, extra=2),
                      CognitiveComplexity=dict(complexityThreshold=False))
        config = dict(configurationRoot=".", minPlatformVersion=42, compatibility_mode="DontUse",
                      diagnostics=dict(parameters=params, baseline=dict(path="baseline.json")))
        (self.root / ".bsl-analyzer.json").write_text(json.dumps(config))
        settings = self.start()[1]
        self.assertNotIn("min_platform_version", settings)
        self.assertEqual(settings["compatibility_mode"], "DontUse")
        self.assertEqual(settings["diagnostics"], dict(parameters=dict(
            MagicNumber=False, LineLength=dict(maxLineLength=145), CognitiveComplexity={})))
        self.assertEqual(self.reply["ignoredJsonFields"], [
            "diagnostics.baseline", "diagnostics.parameters.CognitiveComplexity.complexityThreshold",
            "diagnostics.parameters.LineLength.extra", "diagnostics.parameters.Unknown", "minPlatformVersion"])

    def test_json_relative_paths(self):
        data = self.json_override(dict(
            extensions=[dict(path="ext", configuration_root=".")],
            externals=[dict(name="E", path="epf/E", configurationRoot=".")],
            analysis=dict(diffBase="main"), diagnostics=dict(baseline=dict(path="base.json"))),
            ignored=["analysis.diffBase", "diagnostics.baseline"])
        self.assertEqual(data["extensions"][0]["configuration_root"], self.root.as_posix())
        self.assertEqual(data["externals"][0]["configurationRoot"], self.root.as_posix())
        self.assertEqual(data["externals"][0]["path"], (self.root / "epf/E").as_posix())

    def test_json_rules_other_volume(self):
        with patch.object(bsl_service, "same_volume", return_value=False):
            self.json_override(dict(diagnostics=dict(parameters=dict(MagicNumber=False))))

    def test_own_settings_stay_in_force(self):
        self.serve()
        self.write("ОШИБКА")
        for name in ("bsl-analyzer.toml", ".bsl-analyzer.json", ".bsl-language-server.json"):
            with self.subTest(name=name):
                file = self.root / name
                file.write_text("{}" if name.endswith("json") else "")
                self.assertEqual(self.start("8.3.27.1786"), (self.root, None))
                self.assertEqual(self.reply["platform"]["source"], "builtin")
                file.write_text('{"platformHelp": {}}' if name.endswith("json") else "[platform_help]")
                self.start("8.3.27.1786")
                self.assertIsNone(self.reply["platform"])
                self.assertNotIn("message", self.reply)
                file.unlink()

    def extension(self, attached=True):
        self.serve()
        extension = self.folder / "Расширение"
        module = "CommonModules/Общий/Ext/Module.bsl"
        check_forms.write(extension, "Configuration.xml", check_forms.descriptor(
            "Configuration", "Расширение", "<CommonModule>Общий</CommonModule>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        check_forms.write(extension, "CommonModules/Общий.xml", check_forms.descriptor("CommonModule", "Общий"))
        check_forms.write(extension, module, "ОШИБКА")
        self.attach("extension", extension, owner=self.ws.state["projects"][0]["id"] if attached else "")
        return extension, module

    def test_extension_without_owner(self):
        import bsl_settings
        extension, module = self.extension(attached=False)
        (extension / ".bsl-analyzer.json").write_bytes(b'{"language":"en"}')
        key = self.ws.state["projects"][1]["id"]
        page = self.settings_page()
        self.assertNotIn(key, page["ignoredJsonFields"])
        profile = dict(name="Local", rules=dict(MagicNumber=False))
        prefs = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[profile]))
        bsl_settings.command(self.ws, dict(op="save", revision=self.ws.state["revision"],
                                          stamps=page["stamps"], changes={"": prefs}))
        self.start(project=1, module=module)
        self.assertEqual(self.reply["ignoredJsonFields"], ["language"])
        self.assertEqual(self.settings_page()["ignoredJsonFields"][key], ["language"])

    def test_extension_json_fallback(self):
        extension, module = self.extension()
        key = self.ws.state["projects"][1]["id"]
        config = extension / ".bsl-analyzer.json"
        for raw in ('{"language":"en",}', '[]', '{"diagnostics":false}', '{"diagnostics":{"parameters":[]}}',
                    '{"diagnostics":{"parameters":null}}'):
            with self.subTest(raw=raw):
                config.write_text(raw)
                settings = self.start(project=1, module=module)[1]
                self.assertNotIn("diagnostics", settings)
                warning = self.reply.get("jsonSettingsError")
                if "null" in raw:
                    self.assertIsNone(warning)
                else:
                    self.assertIn(config.name, warning)
                    self.assertTrue(warning.split(config.name)[-1].strip(". "))
                self.assertEqual(self.settings_page()["jsonSettingsError"].get(key), warning)
                self.assertEqual(config.read_text(), raw)

    def test_settings_of_an_extension(self):
        extension, module = self.extension()
        # The version of the main configuration counts for its extension.
        settings = self.start("8.3.27.1786", 1, module)[1]
        self.assertEqual(settings["min_platform_version"], "8.3.27.1786")
        self.assertEqual(settings["source"]["root"], self.root.as_posix())
        self.assertNotIn("exclude", settings["source"])
        (extension / ".bsl-analyzer.json").write_bytes(b'{"language":"en","diagnostics":{"parameters":{"MagicNumber":false}}}')
        settings = self.start(project=1, module=module)[1]
        self.assertEqual(settings["diagnostics"]["parameters"], dict(MagicNumber=False))
        self.assertEqual(self.reply.get("ignoredJsonFields"), ["language"])
        (extension / "bsl-analyzer.toml").write_text("")
        settings = self.start("8.3.27.1786", 1, module)[1]
        self.assertFalse({"min_platform_version", "diagnostics"} & set(settings))

    def test_settings_of_an_external_object(self):
        """An external object sees its main configuration even without any visible extensions."""
        self.serve()
        reports = self.folder / "Отчёты"
        module, form = "Продажи 1.2/Ext/ObjectModule.bsl", "Продажи 1.2/Forms/Форма/Ext/Form/Module.bsl"
        check_forms.write(reports, "Продажи 1.2.xml", check_forms.descriptor("ExternalReport", "Продажи"))
        check_forms.write(reports, module, "ОШИБКА")
        check_forms.write(reports, form, "ОШИБКА")
        self.attach("external", reports / "Продажи 1.2.xml", owner=self.ws.state["projects"][0]["id"])
        root, settings = self.start("8.3.17", 1, module)
        self.assertEqual(settings["min_platform_version"], "8.3.17")
        self.assertTrue(settings["diagnostics"]["parameters"]["UnresolvedName"])
        self.assertEqual(settings["source"], dict(
            root=self.root.as_posix(), extensions=[], externals=[dict(name="external", path=(root / "external").as_posix())]))
        self.assertEqual((root / "external" / form).read_text("utf-8-sig"), "ОШИБКА")
        # A saved change of another module reaches the copy too.
        check_forms.write(reports, form, "Чисто")
        with patch.object(bsl_service, "_candidates", wraps=bsl_service._candidates) as walks:
            self.check(projectName="Продажи 1.2", modulePath=module)
            walks.assert_not_called()
        self.assertEqual((root / "external" / form).read_text("utf-8-sig"), "Чисто")
        own = reports / "Продажи 1.2/bsl-analyzer.toml"
        own.write_text("")
        root, settings = self.start("8.3.17", 1, module)
        self.assertEqual(settings["extends"], own.as_posix())
        self.assertEqual(settings["source"]["root"], self.root.as_posix())
        self.assertFalse({"min_platform_version", "diagnostics"} & set(settings))

    def test_sources_on_another_volume(self):
        """Settings in the workspace cannot exclude the folders that the analyzer skips in its own root."""
        self.serve()
        self.write("ОШИБКА")
        with patch.object(bsl_service, "same_volume", return_value=False):
            settings = self.start("8.3.17")[1]
            self.assertEqual(settings["min_platform_version"], "8.3.17")
            self.assertNotIn("exclude", settings["source"])
            (self.root / "build").mkdir()
            self.assertEqual(self.start("8.3.17"), (self.root, None))

    def test_module_of_a_nested_project(self):
        self.serve()
        module = "Обмен/Ext/ObjectModule.bsl"
        check_forms.write(self.root, "Обработки/Обмен.xml", check_forms.descriptor("ExternalDataProcessor", "Обмен"))
        check_forms.write(self.root, "Обработки/" + module, "ОШИБКА")
        self.attach("external", self.root / "Обработки/Обмен.xml", owner=self.ws.state["projects"][0]["id"])
        outer, own = self.ask(dict(modulePath="Обработки/" + module), dict(projectName="Обмен", modulePath=module))
        self.assertIn("другому проекту", outer["error"])
        self.assertEqual(self.codes(own), ["ОШИБКА"])

    def test_settings_of_a_direct_opening(self):
        self.serve(self.root)
        self.write("ОШИБКА")
        root, settings = self.start("8.3.27.1786")
        self.assertEqual(settings["min_platform_version"], "8.3.27.1786")
        self.assertIn(self.ws.runtime, {(root / path).resolve() for path in settings["source"]["exclude"]})
        self.assertNotIn("min_platform_version", self.start()[1])

    def test_slow_help_extraction(self):
        self.turn("extract")
        self.serve()
        self.write("ОШИБКА")
        cache = self.ws.runtime / "platform-help"
        other = cache / "work/.hbk-extract-existing"
        other.mkdir(parents=True)
        with patch.object(bsl_service, "INITIALIZE_IDLE", 2, create=True), \
                patch.object(bsl_service, "INITIALIZE_POLL", 0.1, create=True):
            reply = self.check(waitSeconds=3)
            self.refused(reply, "starting")
            self.assertIn("справка платформы", reply["message"])
            self.assertIn("справка платформы", self.language.status()["reason"])
            self.assertGreaterEqual(reply["elapsedSeconds"], 2)
            self.turn("extract", "off")
            self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertTrue(other.is_dir())
        self.assertFalse((self.root / ".metadata").exists())

    def test_stalled_help_and_cleanup(self):
        self.serve(self.root)
        self.write("ОШИБКА")
        self.turn("extract")
        self.turn("stalled")
        work = self.ws.runtime / "platform-help/work"
        live, empty, stale = (work / f".hbk-extract-1-0-{i}" for i in range(3))
        for folder in (live, empty, stale):
            folder.mkdir(parents=True)
            (folder / ".lock").write_bytes(b"" if folder == empty else b"locked")
        with exclusive_lock(live / ".lock", ""), patch.object(bsl_service, "INITIALIZE_IDLE", 1), \
                patch.object(bsl_service, "INITIALIZE_POLL", 0.1):
            self.refused(self.check(waitSeconds=5), "failed")
            self.assertIn("Истекло время", self.language.status()["reason"])
            self.ws.release_indexer(self.ws.resolve(self.module)[0])
            self.turn("extract", "off")
            self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
            self.assertEqual(set(work.iterdir()), {live, empty})

    def test_two_projects_prepare_one_cache(self):
        self.serve()
        self.write("ОШИБКА")
        other = self.folder / "Второй"
        doc = check_forms.project(other)["doc"]
        self.attach("configuration", other)
        request = dict(projectName=self.ws.state["projects"][-1]["label"],
                       modulePath=f"Documents/{doc}/Ext/ObjectModule.bsl")
        self.turn("extract")
        self.refused(self.check(waitSeconds=1), "starting")
        self.assertIn("Другой проект", self.check(waitSeconds=1, **request)["reason"])
        self.assertEqual(len(self.log()), 1)
        self.turn("extract", "off")
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.codes(self.check(**request))
        starts = [r["help"] for r in self.log() if r["method"] == "initialize"]
        self.assertEqual(starts, [str(self.ws.runtime / "platform-help")] * 2)

    def test_cancel_only_the_waiting_launch(self):
        self.serve()
        self.write("ОШИБКА")
        with exclusive_lock(self.ws.runtime / "platform-help/initialize.lock", ""):
            reply = self.check(waitSeconds=1)
            self.assertIn("Другой проект", reply["reason"])
            self.assertIsNone(self.language.process)
            token = self.language.activity.snapshot["process"]["stopToken"]
            self.ws.change(dict(op="stopOperation", token=token, revision=self.ws.state["revision"]))
            self.refused(self.check(), "cancelled")
        self.ws.retry_analyzer(False)
        self.assertEqual(self.codes(self.check()), ["ОШИБКА"])
        self.assertFalse(self.language.cancel_start(token))

    def test_platform_data(self):
        self.serve()
        self.write("ОШИБКА")
        self.start()
        self.assertEqual(self.reply["platform"], dict(version="8.5.1", source="builtin"))
        self.assertIn("8.5.1", self.reply["message"])
        cache = self.ws.runtime / "platform-help"
        self.assertEqual([row["help"] for row in self.log() if row["method"] == "initialize"], [str(cache)])
        # The analyzer leaves this after it has read the help of an installed platform.
        package = cache / "auto" / ("a" * 64)
        package.mkdir(parents=True)
        (package / "manifest.json").write_text('{"platform_version": "8.5.1.100"}')
        (cache / "auto/current").write_text(package.name)
        self.start()
        self.assertEqual(self.reply["platform"], dict(version="8.5.1.100", source="installed"))
        self.assertNotIn("message", self.reply)
        with patch.dict(os.environ, BSL_PLATFORM_HELP_CORPUS="other"):
            self.start()
        self.assertIsNone(self.reply["platform"])
        # Nothing is known about the data of another release.
        with patch.object(bsl_service, "VERSION", "0.5.0"):
            self.start()
        self.assertIsNone(self.reply["platform"])

    def test_help_cache_is_not_a_link(self):
        self.serve()
        self.write("ОШИБКА")
        outside = self.folder / "outside"
        outside.mkdir()
        try:
            (self.ws.runtime / "platform-help").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Links need a privilege on Windows")
        self.refused(self.check(), "failed")

    def installed_help(self, *, upstream=True):
        # This LSP fixture only implements the old auto extractor.
        self.enterContext(patch.object(bsl_corpus, "run", side_effect=ValueError))
        if upstream:
            self.enterContext(patch.object(bsl_service.AnalyzerInstall, "select", return_value=("upstream", sys.executable)))
        self.turn("package")
        platform = self.folder / "8.5.1.100"
        platform.mkdir()
        for name in ("shcntx_ru.hbk", "shlang_ru.hbk"):
            (platform / name).write_bytes(b"fixture")
        self.enterContext(patch.dict(os.environ, BSL_PLATFORM_PATH=str(platform)))
        self.write("ОШИБКА")
        return self.folder / "profile/one-c/tools/bsl-analyzer/platform-help"

    def test_corrected_help_and_rejected_package(self):
        shared = self.installed_help()
        self.serve()
        corrected = bsl_corpus.Corpus(shared / "Исправленная справка", "8.5.1.100", frozenset())
        with patch.object(bsl_corpus, "prepare", return_value=corrected):
            self.start()
            self.assertEqual(self.reply["platform"], dict(source="installed", version=corrected.version))
            self.assertEqual(self.language.corpus, corrected)
            self.turn("reject")
            self.start()
        self.assertIsNone(self.language.corpus)
        self.assertEqual(self.reply["platform"]["source"], "installed")
        starts = [row["corpus"] for row in self.log() if row["method"] == "initialize"]
        self.assertEqual(starts, [str(corrected.folder), str(corrected.folder), ""])
        messages = [row["message"] for row in self.ws.events.read(0)["entries"]]
        self.assertEqual(messages.count("BSL Analyzer запустится без дополнений к справке 1С."), 1)

    def test_module_first_launch_without_cli_warns(self):
        self.installed_help(upstream=False)
        self.serve()
        manager = "Catalogs/Товары/Ext/ManagerModule.bsl"
        self.write("ОШИБКА", manager)
        with patch.object(bsl_service.AnalyzerInstall, "select", return_value=("module", sys.executable)), \
                patch.object(bsl_service.AnalyzerInstall, "installed", return_value=False):
            self.start(module=manager)
        self.assertEqual(self.reply["platform"]["source"], "installed")
        self.assertIsNone(self.language.corpus)
        self.assertIn("неизвестные имена", self.reply["nameCheckWarning"])
        self.assertEqual([r["corpus"] for r in self.log() if r["method"] == "initialize"], [""])

    def test_user_help_wins(self):
        self.installed_help()
        self.serve()
        with patch.object(bsl_corpus, "prepare", side_effect=AssertionError):
            with patch.dict(os.environ, BSL_PLATFORM_HELP_CORPUS="custom"):
                self.start()
                self.assertIsNone(self.reply["platform"])
            for name in ("bsl-analyzer.toml", ".bsl-analyzer.json", ".bsl-language-server.json"):
                file = self.root / name
                settings = '{"platformHelp":{"source":"installed"}}' if name.endswith("json") else "[platform_help]"
                file.write_text(settings)
                self.start()
                self.assertIsNone(self.reply["platform"])
                self.assertEqual(file.read_text(), settings)
                file.unlink()
        self.assertEqual([r["corpus"] for r in self.log() if r["method"] == "initialize"], ["custom", "", "", ""])

    def test_shared_help_direct_and_external(self):
        shared = self.installed_help()
        self.serve()
        self.codes(self.check())
        self.assertFalse((self.root / ".metadata").exists())
        self.assertEqual(self.language.help_dir, self.ws.runtime / "platform-help")
        self.assertTrue((self.language.help_dir / "auto/current").is_file())
        self.serve(self.root)
        with patch.object(bsl_service.AnalyzerInstall, "select", return_value=("module", sys.executable)):
            self.codes(self.check())
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)
        self.assertTrue(self.language.help_dir.is_relative_to(shared))
        self.assertFalse((self.language.help_dir / "work").exists())
        self.assertEqual(self.language.platform["version"], "8.5.1.100")

    def test_shared_help_concurrent(self):
        self.installed_help()
        self.serve()
        self.turn("extract")
        self.refused(self.check(waitSeconds=1), "starting")
        self.serve(self.root)
        self.assertIn("Другой проект", self.check(waitSeconds=1).get("reason", ""))
        self.assertIsNone(self.language.process)
        self.turn("extract", "off")
        self.codes(self.check())
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)

    def test_shared_help_killed_owner(self):
        self.installed_help()
        self.serve(self.root)
        self.turn("extract")
        self.refused(self.check(waitSeconds=1), "starting")
        owner = self.language.process
        self.serve()
        self.assertIn("Другой проект", self.check(waitSeconds=1).get("reason", ""))
        owner.kill()
        owner.wait(5)
        self.turn("extract", "off")
        self.codes(self.check())
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)

    def test_shared_help_unwritable(self):
        shared = self.installed_help()
        self.serve()
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_bytes(b"unavailable")
        self.codes(self.check())
        self.assertEqual(self.log()[0]["help"], str(self.ws.runtime / "platform-help"))
        self.assertEqual(shared.read_bytes(), b"unavailable")
        shared.unlink()
        self.start()
        self.assertTrue(list(shared.glob("*/ready")))
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)
        self.serve(self.root)
        self.start()
        self.assertTrue(list(shared.glob("*/ready")))

    def test_shared_help_full_during_publication(self):
        shared = self.installed_help()
        self.serve()
        with patch("bsl_help.atomic_write", side_effect=OSError(errno.ENOSPC, "full")) as publish:
            for _ in range(3):
                self.start()
            self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)
            self.assertEqual(sum(call.args[0].name == "manifest.json" for call in publish.call_args_list), 3)
        self.assertTrue((self.ws.runtime / "platform-help/auto/current").is_file())
        self.assertFalse(list(shared.glob("*/ready")))

    def test_shared_help_profile_permissions(self):
        shared = self.installed_help()
        self.serve()
        with patch("storage.os.replace", wraps=os.replace) as replace:
            self.start()
        copies = [(Path(src), Path(dst)) for (src, dst), _ in replace.call_args_list if Path(dst).is_relative_to(shared)]
        self.assertEqual({dst.name for _, dst in copies},
                         {"archives", "manifest.json", "source.json", "platform_data.json", "current", "ready"})
        for src, dst in copies:
            self.assertEqual(src.parent, dst.parent)

    def test_shared_help_without_profile_locks(self):
        shared = self.installed_help()
        self.serve()
        local = self.ws.runtime / "platform-help"
        stale = local / "work/.hbk-extract-123-0-1"
        stale.mkdir(parents=True)
        (stale / ".lock").write_bytes(b"locked")

        def lock(file, message):
            if file.is_relative_to(shared):
                raise ValueError(message) from OSError(errno.ENOTSUP, "unsupported")
            return exclusive_lock(file, message)

        with patch("bsl_help.exclusive_lock", lock):
            with exclusive_lock(local / "initialize.lock", ""):
                self.assertIn("Другой проект", self.check(waitSeconds=1).get("reason", ""))
                self.assertTrue(stale.exists())
            self.codes(self.check())
        self.assertFalse(stale.exists())
        self.assertFalse(list(shared.glob("*/ready")))

    def test_shared_help_cancel_owner_and_clean_on_return(self):
        shared = self.installed_help()
        self.serve()
        session = self.ws, self.server, self.name
        local = self.ws.runtime / "platform-help"
        self.turn("extract")
        self.refused(self.check(waitSeconds=1), "starting")
        scratch = next(self.language.help_dir.glob("work/.hbk-extract-*"))
        token = self.language.activity.snapshot["process"]["stopToken"]
        # Electron may still hold the scratch lock after cancellation.
        with exclusive_lock(scratch / ".lock", ""):
            self.assertTrue(self.language.cancel_start(token))
            self.turn("extract", "off")
            self.serve(self.root)
            self.start()
            self.assertTrue(list(shared.glob("*/ready")))
            self.assertTrue(scratch.exists())
        self.ws, self.server, self.name = session
        self.ws.retry_analyzer(False)
        with exclusive_lock(local / "initialize.lock", ""):
            self.codes(self.check())
            self.assertTrue(self.language.help_dir.is_relative_to(shared))
            self.assertTrue(scratch.exists())
        self.start()
        self.assertFalse(scratch.exists())
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)

    def test_shared_help_unknown_build_stays_local(self):
        shared = self.installed_help(upstream=False)
        self.serve()
        self.start()
        self.assertEqual(self.language.help_dir, self.ws.runtime / "platform-help")
        self.assertFalse(shared.exists())

    def test_shared_help_cancel_waiter(self):
        self.installed_help()
        self.serve()
        self.turn("extract")
        self.refused(self.check(waitSeconds=1), "starting")
        owner = self.language
        self.serve(self.root)
        self.assertIn("Другой проект", self.check(waitSeconds=1).get("reason", ""))
        token = self.language.activity.snapshot["process"]["stopToken"]
        self.ws.change(dict(op="stopOperation", token=token, revision=self.ws.state["revision"]))
        self.refused(self.check(), "cancelled")
        self.assertIsNone(self.language.process)
        self.assertIsNone(owner.process.poll())
        self.turn("extract", "off")
        self.ws.retry_analyzer(False)
        self.codes(self.check())
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 1)

    def test_shared_help_version_switch(self):
        shared = self.installed_help()
        first, second = self.folder / "8.5.1.100", self.folder / "8.5.2.200"
        shutil.copytree(first, second)
        self.serve()
        self.start()
        with patch.dict(os.environ, BSL_PLATFORM_PATH=str(second)):
            self.start()
            self.assertEqual(self.language.platform["version"], second.name)
        self.start()
        self.assertEqual(self.language.platform["version"], first.name)
        self.assertEqual([r["version"] for r in self.log() if r["method"] == "unpack"], [first.name, second.name])
        self.assertEqual(len(list(shared.glob("*/auto/current"))), 2)

    def test_shared_help_damage_and_archive_change(self):
        shared = self.installed_help()
        self.serve()
        self.start()
        sources = list(shared.glob("*/auto/*/source.json"))
        self.assertEqual(len(sources), 1)
        source = sources[0]
        source.write_bytes(b"bad")
        self.serve(self.root)
        self.start()
        self.assertEqual(json.loads(source.read_bytes())["shlang_sha256"], sha256(b"fixture").hexdigest())
        archive = self.folder / "8.5.1.100/shlang_ru.hbk"
        archive.write_bytes(b"updated")
        self.start()
        archive.write_bytes(b"fixture")
        self.start()
        self.assertEqual(sum(r["method"] == "unpack" for r in self.log()), 3)
        self.assertEqual(len(list(shared.glob("*/auto/current"))), 2)

    def test_electron_uses_the_same_help_cache(self):
        self.serve()
        (self.folder / "lsp").write_text("process.stdout.write(process.env.BSL_PLATFORM_HELP_CACHE_DIR)")
        cache = self.folder / "profile" / "Справка"
        self.electron_cache(cache, cache)
        self.electron_cache(None, self.ws.runtime / "platform-help")
        (self.folder / "lsp").write_text("process.stdout.write(process.env.BSL_PLATFORM_HELP_CORPUS)")
        corpus = cache / "Пакет 1"
        self.electron_cache(cache, corpus, corpus=corpus)
        with patch.dict(os.environ, BSL_PLATFORM_HELP_CORPUS="custom"):
            self.electron_cache(cache, "custom", corpus=corpus)

    def test_analyzer_threads(self):
        self.serve()
        names = ["BSL_VFS_READERS", "BSL_LSP_WORKERS", "RAYON_NUM_THREADS"]
        (self.folder / "lsp").write_text(
            f"process.stdout.write({json.dumps(names)}.map(name => process.env[name]).join(','))")
        for cores, expected in [(1, "2,1,1"), (8, "2,3,3"), (9, "4,3,3"), (16, "4,7,7"), (32, "4,8,8"),
                                (4, "5,6,7")]:
            with self.subTest(cores=cores), patch.dict(os.environ), patch("os.cpu_count", return_value=cores):
                for i, name in enumerate(names):
                    os.environ.pop(name, None)
                    if cores == 4:
                        os.environ[name] = str(i + 5)
                env = bsl_service.analyzer_environment(None)
                self.assertEqual(",".join(env[k] for k in names), expected)
                mock_cpu = f"""import os from 'node:os';
                    import {{syncBuiltinESMExports}} from 'node:module';
                    os.availableParallelism = () => {cores};
                    syncBuiltinESMExports();
                """
                self.electron_cache(None, expected, mock_cpu + HOST)

    def electron_cache(self, cache, expected, script=HOST, corpus=None):
        pipe = app.ElectronHost()
        with patch.object(pipe, "send") as send:
            pipe.open("override", shutil.which("node"), cache, corpus)
        frame = send.call_args.args[1].decode()
        host = BASE / "ide/packages/desktop/src/main/oneC/bslHost.ts"
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script, host.as_uri(), str(self.folder), str(self.ws.runtime / "tmp"), frame],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        data = [line.split()[2] for line in result.stdout.splitlines() if line.startswith("1 data ")]
        self.assertEqual(b64decode("".join(data)).decode(), str(expected), result.stderr)
        self.assertTrue(any(line.startswith("1 pid ") for line in result.stdout.splitlines()))
        exits = [line.split()[2] for line in result.stdout.splitlines() if line.startswith("1 exit ")]
        self.assertEqual([json.loads(b64decode(data)) for data in exits], [["BSL Analyzer", "0", None]])


if __name__ == "__main__":
    unittest.main()
