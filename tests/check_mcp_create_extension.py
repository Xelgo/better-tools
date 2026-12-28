"""Run the actual MCP stdio adapter against disposable workspaces.

python -B tests/check_mcp_create_extension.py -v
Set BT_TEST_EXTENSION_DESTINATION to an existing directory on another volume to test publication there.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from check_metadata_scenarios import APP, MCP, standalone
from check_forms import descriptor, write
from metadata import Dump, xml
from platform_paths import available, installed, program
from project_setup import publish_project_tree
from projects import Workspace
from storage import runtime, temporary_directory, workspace_scope


CREATE = "create_extension_project"
READ = "get_extension_properties"
EXTENSION = dict(name="Прокат", namePrefix="ТД_", purpose="Customization")
COMPATIBILITY = "Version8_3_27"


def call(client, tool, *, error=None, **args):
    result = client.request("tools/call", dict(name=tool, arguments=args))
    if error is not None:
        assert result.get("isError") and error in result["content"][0]["text"], result
        return
    assert not result.get("isError"), result
    return result["structuredContent"]


@contextmanager
def stdio(root):
    with subprocess.Popen(["node", APP / "mcp.mjs", root], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                assert proc.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def attach(root, sources, kind, **values):
    workspace = Workspace(Dump(root))
    try:
        workspace.change(dict(op="project", revision=workspace.state["revision"],
                              kind=kind, path=str(sources), **values))
    finally:
        workspace.close()


def sources(root):
    return {file.relative_to(root): file.read_bytes() for file in root.rglob("*") if file.is_file()
            and not {".metadata", ".BetterTools"}.intersection(file.relative_to(root).parts)}


class CreateExtension(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.area = self.folder / "Область"
        self.area.mkdir()
        self.main = self.folder / "Учёт"

    def test_publication_rolls_back_on_registration_error_and_preserves_occupied_target(self):
        output = self.enterContext(TemporaryDirectory(prefix="bt-314-", dir=os.getenv("BT_TEST_EXTENSION_DESTINATION")))
        with workspace_scope(SimpleNamespace(runtime=runtime(self.area))), temporary_directory() as temp:
            staged, target = Path(temp), Path(output).resolve() / "Результат"
            write(staged, "Configuration.xml", "prepared")
            write(staged, ".BetterTools/.gitignore", "settings")

            def registration_error(_):
                self.assertEqual(sources(target), sources(staged))
                raise ValueError("Контрольный отказ регистрации")

            with self.assertRaisesRegex(ValueError, "Контрольный отказ"):
                publish_project_tree(staged, target, register=registration_error)
            self.assertFalse(target.exists())
            publish_project_tree(staged, target)
            before = sources(target)
            self.assertEqual(before, sources(staged))
            write(staged, "Configuration.xml", "replacement")
            with self.assertRaises(FileExistsError):
                publish_project_tree(staged, target)
            self.assertEqual(sources(target), before)

    def test_stdio_refusals_and_restart_with_existing_extension(self):
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт", "<Catalog>Сотрудники</Catalog>",
              f"<CompatibilityMode>{COMPATIBILITY}</CompatibilityMode>"))
        write(self.main, "Catalogs/Сотрудники.xml", descriptor("Catalog", "Сотрудники"))
        attach(self.area, self.main, "configuration")
        existing = self.folder / "Подключённое"
        write(existing, "Configuration.xml", descriptor("Configuration", "Архив", properties=
              "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>АР_</NamePrefix>"
              f"<ConfigurationExtensionCompatibilityMode>{COMPATIBILITY}</ConfigurationExtensionCompatibilityMode>"))
        attach(self.area, existing, "extension", owner="main")
        write(self.area, "Занято/marker.txt", "keep")
        original = [sources(path) for path in (self.area, self.main, existing)]
        versions = installed()
        without_ibcmd = next((v for v, d in versions.items() if not available(d / program("ibcmd"))), None)
        with stdio(self.area) as client:
            projects = call(client, "list_projects")["projects"]
            owner, extension = projects
            guide = call(client, "get_tool_guide", toolName=CREATE)
            self.assertIn('"namePrefix":"ТД_"', guide["description"])
            self.assertEqual(set(guide["schema"]["required"]),
                             {"projectId", "name", "namePrefix", "purpose", "platformVersion"})
            args = dict(EXTENSION, projectId=owner["id"], platformVersion=without_ibcmd or "0.0.0.0")
            for inputs, error in (
                ({"projectId": "unknown"}, "id основной конфигурации"),
                ({"projectId": extension["id"]}, "id основной конфигурации"),
                ({"name": "Занято"}, "Папка уже существует"),
                ({"name": "уЧёТ"}, "уже есть в рабочей области"),
                ({"name": "аРхИв"}, "уже подключено"),
                ({"name": "не имя"}, "Имя должно"),
                ({"parentPath": str(self.main)}, "вне исходников"),
                ({"parentPath": "relative"}, "полный путь"),
                ({"purpose": "Invalid"}, "AddOn"),
                ({"platformVersion": "0.0.0.0"}, "не найдена"),
            ):
                with self.subTest(inputs=inputs):
                    call(client, CREATE, error=error, **dict(args, **inputs))
            if versions:
                call(client, CREATE, error="Имя должно", **dict(args, namePrefix="1ТД_", platformVersion=next(iter(versions))))
            if without_ibcmd:
                call(client, CREATE, error="нет ibcmd", **args)
            call(client, READ, error="расширение из list_projects", projectName=owner["name"])
        with stdio(self.area) as client:
            self.assertEqual(call(client, "list_projects")["projects"], projects)
            self.assertEqual(extension["configuration"], owner["name"])
            props = call(client, READ, projectName=extension["name"])["properties"]
            self.assertEqual([props[key] for key in ("Name", "NamePrefix", "ConfigurationExtensionPurpose",
                                                    "ConfigurationExtensionCompatibilityMode")],
                             ["Архив", "АР_", "Patch", COMPATIBILITY])
        self.assertEqual([sources(path) for path in (self.area, self.main, existing)], original)
        self.assertFalse(list((runtime(self.area) / "tmp").glob("bt-*")))
        with stdio(self.area) as client:
            borrowed = call(client, "borrow_metadata", projectName=extension["name"], fqn="Catalog.Сотрудники")
            own = call(client, "create_metadata", projectName=extension["name"], fqn="Catalog.Инструменты")
            self.assertTrue(borrowed["created"])
            self.assertEqual(own["fqn"], "Catalog.АР_Инструменты")
        self.assertEqual(sources(self.main), original[1])

    def test_stdio_direct_open(self):
        # On 8.3 this saved mode is rejected before the temporary database is created.
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт", properties=
              "<CompatibilityMode>Version8_5_1</CompatibilityMode>"))
        version_83 = next((version for version in installed() if version.startswith("8.3.")), None)
        before = sources(self.main)
        with stdio(self.main) as client:
            owner, = call(client, "list_projects")["projects"]
            args = dict(EXTENSION, projectId=owner["id"], platformVersion=version_83 or "0.0.0.0")
            call(client, CREATE, error="вне исходников", **args)
            if version_83:
                call(client, CREATE, error="Режим совместимости", parentPath=str(self.folder), **args)
        self.assertEqual(sources(self.main), before)
        self.assertFalse((self.folder / EXTENSION["name"]).exists())
        self.assertFalse(list((runtime(self.main) / "tmp").glob("bt-*")))

    def test_create_restart_and_load_on_installed_platform(self):
        platform = next(((version, folder) for version, folder in installed().items()
                         if available(folder / program("ibcmd"))), None)
        if not platform:
            self.skipTest("Нет установленной платформы с ibcmd. Реальное создание и загрузка не проверены.")
        version, folder = platform
        with workspace_scope(SimpleNamespace(runtime=runtime(self.area))), temporary_directory() as temp:
            base = dict(kind="file", folder=str(Path(temp) / "db"))
            standalone.run(folder, base, "infobase", "create")
            standalone.export(folder, base, self.main)
            attach(self.area, self.main, "configuration")
            with stdio(self.area) as client:
                owner = call(client, "list_projects")["projects"][0]
                call(client, "create_metadata", projectName=owner["name"], fqn="Catalog.Сотрудники")
            compatibility = xml(self.main / "Configuration.xml")[0].findtext("Properties/CompatibilityMode")
            self.assertTrue(compatibility)
            for direct in (False, True):
                with self.subTest(direct=direct):
                    root, parent = (self.main, self.folder) if direct else (self.area, self.area)
                    before = sources(self.main)
                    with stdio(root) as client:
                        owner = call(client, "list_projects")["projects"][0]
                        args = dict(EXTENSION, projectId=owner["id"], platformVersion=version, initGit=direct)
                        if direct:
                            args["parentPath"] = str(parent)
                        result = call(client, CREATE, **args)
                        self.assertEqual(result["configurationId"], owner["id"])
                        target = Path(result["path"])
                        self.assertEqual(target, parent / EXTENSION["name"])
                        self.assertEqual((target / ".git").is_dir(), direct)
                        call(client, CREATE, error="Папка уже существует", **args)
                    with stdio(root) as client:
                        extension = call(client, "list_projects")["projects"][1]
                        self.assertEqual((extension["id"], extension["configuration"]), (result["id"], owner["name"]))
                        props = call(client, READ, projectName=extension["name"])["properties"]
                        self.assertEqual([props[key] for key in ("Name", "NamePrefix", "ConfigurationExtensionPurpose",
                                                                "ConfigurationExtensionCompatibilityMode")],
                                         [EXTENSION["name"], EXTENSION["namePrefix"], EXTENSION["purpose"], compatibility])
                        obj = call(client, "create_metadata", projectName=extension["name"], fqn="CommonModule.Расчёты")
                        self.assertEqual(obj["fqn"], "CommonModule.ТД_Расчёты")
                        borrowed = call(client, "borrow_metadata", projectName=extension["name"], fqn="Catalog.Сотрудники")
                        self.assertTrue(borrowed["created"])
                    self.assertEqual(sources(self.main), before)
                    self.assertFalse(list((runtime(root) / "tmp").glob("bt-*")))
                    validation = dict(base, folder=str(Path(temp) / f"verify-{direct}"))
                    standalone.run(folder, validation, "infobase", "create")
                    standalone.load(folder, validation, self.main, lambda *_: None)
                    standalone.run(folder, validation, "extension", "create", "--name=" + EXTENSION["name"],
                                   "--name-prefix=" + EXTENSION["namePrefix"])
                    for _, command in standalone.load_steps(target, EXTENSION["name"]):
                        standalone.run(folder, validation, *command)
                    self.assertEqual(standalone.run(folder, validation, "config", "extension", "list"), [EXTENSION["name"]])


if __name__ == "__main__":
    if not shutil.which("node"):
        raise SystemExit("Для MCP stdio требуется Node.js")
    unittest.main()
