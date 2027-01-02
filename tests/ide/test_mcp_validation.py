"""A real MCP request and reader, with ibcmd and Designer replaced at the process boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
import os
from pathlib import Path
from shutil import copytree
import socket
import subprocess
from subprocess import CompletedProcess, TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request, urlopen

from test_mcp_modules import McpArea, PURPOSE
from test_mcp_debug import IDE, TOOLS, ZOD
from check_forms import descriptor, write
from configuration_validation import MODULE_TIMEOUT
from platform1c import batch
from platform_paths import program
from reader_processes import BatchControl, OperationStopped, check_batch, run_batch


VERSION = "8.5.1.1000"
UNKNOWN = "[ERROR] Неизвестное имя типа - CatalogRef.Склады"
FIELD = ('<Attribute><Properties><Name>Склад</Name>\n'
         '<Type><v8:Type>cfg:CatalogRef.Склады</v8:Type></Type></Properties></Attribute>')


class McpValidation(McpArea):
    def setUp(self):
        self.enterContext(patch("projects.connections", return_value=[]))
        super().setUp()
        self.root = self.folder / "Учёт"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт", "<Document>Заказ</Document>"))
        write(self.root, "Documents/Заказ.xml", descriptor("Document", "Заказ"))
        self.attach("configuration", self.root)
        self.bin = self.folder / VERSION
        self.bin.mkdir()
        self.ws.platform.versions = {VERSION: self.bin}
        self.calls = []
        self.output = b""
        self.on_designer = None
        self.code, self.log, self.load_error = 0, "", ""
        self.enterContext(patch("standalone.available", return_value=True))
        self.designer = self.enterContext(patch("configuration_validation.available", return_value=True))
        self.enterContext(patch("reader_processes.run_batch", self.run_batch))

    def run_batch(self, args, **options):
        self.calls.append(args)
        if args[1] == "DESIGNER":
            self.assertEqual(args[:4], [self.bin / program("1cv8"), "DESIGNER", "/F", self.db])
            self.assertEqual(options["client_base"], {"folder": self.db, "kind": "file"})
            self.assertEqual(options["timeout"], MODULE_TIMEOUT)
            self.assertEqual(options["tree_output"], args[-1].parent)
            self.assertNotIn("capture_output", options)
            self.assertNotIn("env", options)
            (_, flags), = batch({}, [], {"command": "checkModules"})
            self.assertEqual(args[args.index("/CheckModules"):-2], flags)
            self.assertTrue(Path(self.db).is_dir())
            if self.on_designer:
                self.on_designer()
            if self.log == "timeout":
                raise TimeoutExpired(args, options["timeout"])
            if self.log is None:
                return CompletedProcess(args, self.code, b"", b"")
            if self.log == "stop":
                self.post("validate-stop", validationId="this-check")
                check_batch()
                self.fail("The stop did not reach the active batch")
            args[-1].write_bytes(self.log if isinstance(self.log, bytes) else self.log.encode("utf-8-sig"))
            return CompletedProcess(args, self.code, self.output, b"")

        self.assertTrue(self.ws.writer.locked())
        self.assertEqual(args[0], self.bin / program("ibcmd"))
        db = next(arg.split("=", 1)[1] for arg in args if str(arg).startswith("--db-path="))
        if args[1:3] == ["infobase", "create"]:
            self.db = db
            self.assertTrue(Path(db).is_relative_to(self.ws.runtime / "tmp"))
            Path(db).mkdir()
        elif args[1:3] == ["config", "import"]:
            self.assertEqual(args[3], self.root)
            if self.load_error:
                return CompletedProcess(args, 1, b"", self.load_error.encode())
        elif args[1:3] == ["config", "export"]:
            copytree(self.root, args[3])
        else:
            self.assertEqual(args[1:3], ["config", "apply"])
        self.assertEqual(db, self.db)
        return CompletedProcess(args, 0, b"", b"")

    def post(self, route, **body):
        headers = {"Content-Type": "application/json", "Origin": self.origin, "X-1C-Editor": "1",
                   "X-Better-Tools-Workspace": self.key}
        req = Request(self.origin + "/api/" + route, json.dumps(body).encode(), headers)
        with urlopen(req, timeout=5) as response:
            return json.load(response)

    def validate(self, **options):
        return self.ask("validate_configuration", "Учёт", **options)

    def test_default_preserves_load_fields_and_explains_scope(self):
        result = self.validate()
        expected = dict(platform=VERSION, objects=1, total=1, imported=True, applied=True, exported=True, warnings=[])
        self.assertEqual({key: result[key] for key in expected}, expected)
        self.assertEqual(result["moduleCheck"], "notRun")
        self.assertIn("не компилировались", result["moduleCheckMessage"])
        self.assertIn("checkModules: true", result["moduleCheckMessage"])
        self.assertEqual([args[2] for args in self.calls], ["create", "import", "apply", "export"])
        self.designer.assert_not_called()
        self.assertFalse(Path(self.db).exists())

    def test_check_uses_the_same_temporary_database(self):
        result = self.validate(checkModules=True, version="8.5")
        self.assertEqual((result["moduleCheck"], result["moduleErrors"], result["moduleErrorCount"]), ("passed", [], 0))
        self.assertIn("не сообщил об ошибках", result["moduleCheckMessage"])
        self.assertEqual([args[1] for args in self.calls], ["infobase", "config", "config", "config", "DESIGNER"])
        self.assertFalse(Path(self.db).exists())

    def test_module_errors_even_on_zero_exit_and_before_the_log_tail(self):
        self.log = ('{Документ.Заказ.МодульОбъекта(3, 12)}: Ожидается символ ";"\r\n' +
                    "\n".join("{ОбщийМодуль.Обмен.Модуль(%d,1)}: Процедура не определена" % n
                              for n in range(1, 24)) + "\n" + "x" * 3000)
        for self.code in (1, 0):
            reply = json.loads(self.validate(checkModules=True)["error"])
            self.assertEqual(reply["failure"]["stage"], "modules")
            self.assertEqual((reply["moduleCheck"], reply["moduleErrorCount"]), ("failed", 24))
            self.assertEqual(len(reply["moduleErrors"]), 20)
            self.assertEqual(reply["moduleErrors"][0], dict(module="Документ.Заказ.МодульОбъекта", line=3,
                                                           text='Ожидается символ ";"'))
            self.assertTrue(reply["applied"])
            self.assertFalse(Path(self.db).exists())

    def test_ibcmd_only_installation(self):
        self.ws.platform.versions = {}
        self.designer.return_value = False
        with patch("configuration_validation.installed", return_value={VERSION: self.bin}) as builds:
            reply = self.validate(checkModules=True)
        builds.assert_called_once_with("ibcmd")
        self.assertTrue(reply["applied"])
        self.assertEqual(reply["moduleCheck"], "notRun")
        self.assertIn("Не найден Конфигуратор", reply["moduleCheckMessage"])
        self.assertEqual(len(self.calls), 4)

    def test_zero_exit_requires_known_output(self):
        clean = "Синтаксических ошибок не обнаружено!"
        for self.output in (b"", b"(1cv8): dbind-WARNING **: AT-SPI"):
            for self.log in (clean, "No syntax errors found!"):
                self.assertEqual(self.validate(checkModules=True)["moduleCheck"], "passed")
        for text in ("База данных заблокирована для конфигурирования", "Ошибка открытия конфигурации",
                     "ОбщийМодуль.А: Модуль не может быть скомпилирован", "No license"):
            self.log = clean + "\n" + text
            result = self.validate(checkModules=True)
            self.assertEqual(result["moduleCheck"], "unproven")
            self.assertIn(text, result["moduleCheckMessage"])
            self.assertNotIn("Ошибок нет", result["moduleCheckMessage"])
            self.assertTrue(result["applied"])
            self.assertTrue(result["exported"])
            self.assertNotIn("moduleErrorCount", result)
            self.assertFalse(Path(self.db).exists())
        self.log, self.output = "", b"cannot open display"
        result = self.validate(checkModules=True)
        self.assertEqual(result["moduleCheck"], "unproven")
        self.assertIn("cannot open display", result["moduleCheckMessage"])

    def test_nonzero_without_location_is_an_error(self):
        for self.code, self.log in ((101, "Ошибка модуля"), (1, "База занята"), (1, "Лицензия не обнаружена"), (101, None)):
            result = json.loads(self.validate(checkModules=True)["error"])
            self.assertTrue(result["exported"])
            self.assertFalse(Path(self.db).exists())
            self.assertEqual(result["moduleCheck"], "failed")
            self.assertEqual(result["failure"]["stage"], "modules")
            self.assertIn(str(self.code), result["failure"]["message"])
            if self.log:
                self.assertIn(self.log, result["moduleCheckMessage"])
            self.assertNotIn("moduleErrorCount", result)

    def test_distinct_errors_before_limit_and_log_encodings(self):
        repeated = "\n".join("{Модуль(1,%s)}: Ошибка (Проверка: Режим%s)" % (n, n) for n in range(30))
        text = repeated + "\n{Модуль(1)}: Другая ошибка\n{Второй(2)}: Ошибка"
        for encoding in ("utf-16", "cp1251"):
            self.log = text.encode(encoding)
            result = json.loads(self.validate(checkModules=True)["error"])
            self.assertEqual(result["moduleErrorCount"], 3)
            self.assertEqual(result["moduleErrors"], [dict(module="Модуль", line=1, text="Ошибка"),
                                                      dict(module="Модуль", line=1, text="Другая ошибка"),
                                                      dict(module="Второй", line=2, text="Ошибка")])

    def test_platform_failure_before_load(self):
        self.ws.platform.versions = {}
        with patch("configuration_validation.installed", return_value={}):
            result = json.loads(self.validate(checkModules=True)["error"])
        self.assertEqual(result["failure"]["stage"], "platform")
        self.assertNotIn("Исправьте", result["moduleCheckMessage"])
        self.assertFalse(self.calls)

    def test_cleanup_failure_preserves_module_result(self):
        from storage import temporary_directory

        def locked(**kwargs):
            directory = temporary_directory(**kwargs)
            cleanup = directory.cleanup

            def report_lock():
                cleanup()
                raise PermissionError("locked")

            directory.cleanup = report_lock
            return directory

        with patch("configuration_validation.temporary_directory", locked):
            result = self.validate(checkModules=True)
        self.assertEqual(result["moduleCheck"], "passed")
        self.assertTrue(result["applied"])
        self.assertIn("locked", result["cleanupWarning"])

    def test_timeout_and_missing_log_preserve_load(self):
        for self.log, reason in (("timeout", "600"), (None, "не создал журнал")):
            reply = self.validate(checkModules=True)
            self.assertEqual(reply["moduleCheck"], "notRun")
            self.assertIn(reason, reply["moduleCheckMessage"])
            self.assertNotIn("moduleErrorCount", reply)
            self.assertTrue(reply["exported"])
            self.assertFalse(Path(self.db).exists())

    def test_stop_reaches_designer_without_waiting_for_writer(self):
        self.log = "stop"
        reply = self.post("validate", checkModules=True, validationId="this-check")
        self.assertEqual(reply["moduleCheck"], "notRun")
        self.assertIn("отменена", reply["moduleCheckMessage"])
        self.assertTrue(reply["imported"])
        self.assertFalse(Path(self.db).exists())
        self.post("validate-stop", validationId="late-check")
        self.assertEqual(self.post("validate", validationId="late-check")["state"], "cancelled")
        self.assertEqual(len(self.calls), 5)

    def test_load_error_and_search_for_an_absent_catalog(self):
        self.load_error = UNKNOWN
        write(self.root, "Documents/Заказ.xml", descriptor("Document", "Заказ", FIELD,
              "<!--cfg:CatalogRef.Склады--><Comment>cfg:CatalogRef.Склады</Comment>"))
        write(self.root, "Documents/Заказ/Forms/Ввод/Ext/Form.xml",
              '<Form><Attribute name="Выбор">\r<Type>cfg:CatalogRef.Склады</Type></Attribute>'
              '<Type>cfg:CatalogRef.Склады2</Type></Form>')
        write(self.root, ".metadata/BetterTools/Catalogs/Копия.xml", FIELD)
        result = json.loads(self.validate(checkModules=True)["error"])
        self.assertEqual(result["moduleCheck"], "notRun")
        failure = result["failure"]
        self.assertIn(UNKNOWN, failure["message"])
        self.assertIs(failure["exists"], False)
        self.assertEqual(failure["referenceCount"], 2)
        first, second = failure["references"]
        self.assertEqual(first, dict(object="Document.Заказ", element="Склад", name="CatalogRef.Склады",
                                     path="Documents/Заказ.xml", line=2, property="Type", target="Catalog.Склады", exists=False))
        self.assertEqual((second["object"], second["line"], second["property"]), ("Document.Заказ", 2, "Type"))
        self.assertEqual(second["element"], "Выбор")
        self.assertEqual(len(self.calls), 2)
        search = self.ask("find_usages", "Учёт", fqn=first["target"], limit=1)
        self.assertFalse(search["exists"])
        self.assertIn("Проверьте имя", search["message"])
        self.assertIn("тип реквизита", search["kinds"])
        page = self.ask("find_usages", "Учёт", searchId=search["searchId"], offset=search["nextOffset"])
        self.assertFalse(page["exists"])
        self.assertIn("не найден", self.ask("find_usages", "Учёт", fqn="NoSuchKind.Склады")["error"])
        self.assertNotIn("exists", self.ask("find_usages", "Учёт", fqn="Document.Заказ"))

    def test_extension_can_use_unborrowed_main_object(self):
        extension = self.folder / "Дополнение"
        write(extension, "Configuration.xml", descriptor("Configuration", extension.name, "", PURPOSE))
        self.attach("extension", extension, owner="main")
        result = self.ask("find_usages", extension.name, fqn="Document.Заказ")
        self.assertIs(result["exists"], True)
        self.assertEqual(result["definedIn"], "Учёт")
        typo = self.ask("find_usages", extension.name, fqn="Document.Закааз")
        self.assertEqual(typo["total"], 0)
        self.assertIs(typo["exists"], False)
        self.assertIn("Проверьте имя", typo["message"])

    def operation(self, action):
        # One persistent adapter owns the connection between tool calls.
        script = TOOLS.split("const answers = [];")[0] + """
const invoke = async (name, args, signal) => {
  const { run, inputSchema } = tools.get(name);
  const reply = await run(inputSchema.parse({ projectName: "Учёт", ...args }), signal ? { mcpReq: { signal } } : {});
  if (reply.isError) throw Error(reply.content[0].text);
  return reply.structuredContent;
};
const start = await invoke("validate_configuration", { checkModules: true, waitSeconds: 0 });
const action = await new Promise(resolve => process.stdin.once("data", data => resolve(data.toString().trim())));
const query = { operationId: start.operationId, waitSeconds: 0 };
const current = await invoke(start.next, query);
await new Promise(resolve => process.stdout.write(JSON.stringify([start, current]) + "\\n", resolve));
if (action === "disconnect") process.exit(0);
const controller = new AbortController();
const pending = invoke(start.next, { ...query, waitSeconds: 5 }, controller.signal);
if (action === "abort") controller.abort();
console.log(JSON.stringify(await pending));
"""
        entered, release, finished = Event(), Event(), Event()

        def hold():
            from reader_processes import _current
            entered.set()
            try:
                event = release if action == "finish" else _current.get().stopped
                self.assertTrue(event.wait(10))
                check_batch()
            finally:
                finished.set()

        self.on_designer = hold
        args = ["node", "--input-type=module", "-e", script, (IDE / "mcpReader.mjs").as_uri(),
                self.origin, self.key, json.dumps(dict(zod=ZOD.as_uri()))]
        with ThreadPoolExecutor(1) as pool, subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf8") as adapter:
            try:
                self.assertTrue(entered.wait(10))
                self.assertTrue(self.ws.writer.acquire(blocking=False))
                self.ws.writer.release()
                self.assertTrue(Path(self.db).is_dir())
                adapter.stdin.write(action + "\n")
                adapter.stdin.flush()
                start, current = json.loads(pool.submit(adapter.stdout.readline).result(timeout=10))
                self.assertEqual((start["state"], start["next"]), ("running", "get_configuration_validation"))
                self.assertEqual((current["state"], current["stage"]), ("running", "modules"))
                self.assertEqual(current["operationId"], start["operationId"])
                release.set()
                stdout, stderr = adapter.communicate(timeout=10)
                self.assertEqual(adapter.returncode, 0, stderr)
                self.assertTrue(finished.wait(5))
            finally:
                release.set()
                if adapter.poll() is None:
                    adapter.kill()
        result = self.ask(start["next"], "Учёт", operationId=start["operationId"])
        if action != "disconnect":
            self.assertEqual(json.loads(stdout), result)
        self.assertEqual(len(self.calls), 5)
        self.assertTrue(result["applied"])
        self.assertFalse(Path(self.db).exists())
        return result

    def test_poll_without_writer_or_second_launch(self):
        result = self.operation("finish")
        self.assertEqual((result["state"], result["moduleCheck"]), ("done", "passed"))
        other = self.ask("get_configuration_validation", "Другой", operationId=result["operationId"])
        self.assertIn("другому проекту", other["error"])

    def test_adapter_abort(self):
        self.assertEqual(self.operation("abort")["state"], "cancelled")

    def test_adapter_disconnect_between_polls(self):
        self.assertEqual(self.operation("disconnect")["state"], "cancelled")


class DesignerStop(TestCase):
    def test_normal_exit_preserves_status_and_streams(self):
        with TemporaryDirectory() as tmp:
            script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(101)"
            result = run_batch([sys.executable, "-c", script], tree_output=Path(tmp), timeout=5)
            self.assertEqual((result.returncode, result.stdout.strip(), result.stderr.strip()), (101, b"out", b"err"))

    def test_python_without_waitid(self):
        missing = patch.object(os, "waitid") if hasattr(os, "waitid") else nullcontext()
        with TemporaryDirectory() as tmp, missing:
            if hasattr(os, "waitid"):
                del os.waitid
            result = run_batch([sys.executable, "-c", "import sys; sys.exit(3)"], tree_output=Path(tmp), timeout=5)
            self.assertEqual(result.returncode, 3)

    def test_stop_and_timeout_close_descendant_stdout(self):
        with TemporaryDirectory() as tmp, socket.socket() as server, ThreadPoolExecutor(1) as pool:
            server.bind(("127.0.0.1", 0))
            server.listen()
            server.settimeout(5)
            child = ("import socket; s = socket.create_connection(%r, timeout=10); s.recv(1)" % (server.getsockname(),))
            parent = "import subprocess, sys; subprocess.run([sys.executable, '-c', %r])" % child
            args = [sys.executable, "-c", parent]
            for cancel in (True, False):
                control = BatchControl()
                task = pool.submit(control.run, run_batch, args, tree_output=Path(tmp), timeout=10 if cancel else 2)
                with server.accept()[0] as connection:
                    connection.settimeout(2)
                    if cancel:
                        control.stop()
                    with self.assertRaises(OperationStopped if cancel else TimeoutExpired):
                        task.result(timeout=4)
                    try:
                        self.assertEqual(connection.recv(1), b"")
                    except ConnectionResetError:
                        pass  # Termination on Windows can reset the socket instead of sending EOF.
