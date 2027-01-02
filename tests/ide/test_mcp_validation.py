"""A real MCP request and reader, with ibcmd and Designer replaced at the process boundary."""
import json
from pathlib import Path
from shutil import copytree
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import patch
from urllib.request import Request, urlopen

from test_mcp_modules import McpArea
from check_forms import descriptor, write
from configuration_validation import MODULE_TIMEOUT
from platform1c import batch
from platform_paths import program
from reader_processes import check_batch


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
            self.assertNotIn("env", options)
            (_, flags), = batch({}, [], {"command": "checkModules"})
            self.assertEqual(args[args.index("/CheckModules"):-2], flags)
            self.assertTrue(Path(self.db).is_dir())
            if self.log == "timeout":
                raise TimeoutExpired(args, options["timeout"])
            if self.log is None:
                return CompletedProcess(args, self.code, b"", b"")
            if self.log == "stop":
                self.post("validate-stop", validationId="this-check")
                check_batch()
                self.fail("The stop did not reach the active batch")
            args[-1].write_text(self.log, "utf-8-sig")
            return CompletedProcess(args, self.code, b"", b"")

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

    def test_license_timeout_and_open_failure_preserve_load(self):
        for self.code, self.log, reason in ((1, "Лицензия не обнаружена", "лицензии"), (0, "No license", "лицензии"),
                                           (1, "База занята", "База занята"), (0, "timeout", "600"),
                                           (0, None, "не создал журнал")):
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
        self.assertEqual(failure["referenceCount"], 2)
        first, second = failure["references"]
        self.assertEqual(first, dict(object="Document.Заказ", element="Склад", name="CatalogRef.Склады",
                                     path="Documents/Заказ.xml", line=2, property="Type", target="Catalog.Склады"))
        self.assertEqual((second["object"], second["line"], second["property"]), ("Document.Заказ", 2, "Type"))
        self.assertEqual(second["element"], "Выбор")
        self.assertEqual(len(self.calls), 2)
        search = self.ask("find_usages", "Учёт", fqn=first["target"], limit=1)
        self.assertFalse(search["exists"])
        self.assertIn("тип реквизита", search["kinds"])
        page = self.ask("find_usages", "Учёт", searchId=search["searchId"], offset=search["nextOffset"])
        self.assertFalse(page["exists"])
        self.assertIn("не найден", self.ask("find_usages", "Учёт", fqn="NoSuchKind.Склады")["error"])
        self.assertNotIn("exists", self.ask("find_usages", "Учёт", fqn="Document.Заказ"))
