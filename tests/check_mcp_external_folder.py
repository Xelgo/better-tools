"""Verify external folder creation using actual MCP stdio on disposable sources.

python -X utf8 -B tests/check_mcp_external_folder.py -v
Set BT_TEST_EXTERNAL_PARENT to a directory on another volume to test publication there.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from check_metadata_scenarios import APP, MCP
from check_forms import descriptor, write
from metadata import Dump
from platform_paths import installed
from projects import Workspace
from sources import external_folder
from storage import runtime


CREATE = "create_external_folder"


@contextmanager
def stdio(root):
    with subprocess.Popen(["node", APP / "mcp.mjs", root], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8") as process:
        try:
            yield MCP(process)
        finally:
            process.stdin.close()
            try:
                assert process.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                raise


def call(client, tool, *, error=None, **args):
    reply = client.request("tools/call", dict(name=tool, arguments=args))
    if error is not None:
        assert reply.get("isError") and error in reply["content"][0]["text"], reply
        return
    assert not reply.get("isError"), reply
    return reply["structuredContent"]


@contextmanager
def workspace(root):
    area = Workspace(Dump(root))
    try:
        yield area
    finally:
        area.close()


def change(area, **data):
    return area.change(dict(revision=area.state["revision"], **data))


class ExternalFolderMcp(unittest.TestCase):
    def setUp(self):
        self.version = next(iter(installed()), None)
        if not self.version:
            self.skipTest("Для версии маркера нужна установленная платформа 1С")
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / "profile"), ONEC_NO_LSP="1"))
        self.area = self.root / "Область"
        self.area.mkdir()
        self.sources = {}
        self.bases = {}
        with workspace(self.area) as area:
            for name, kind in (("Учёт", "configuration"), ("Другая", "configuration"), ("Расширение", "extension")):
                source = self.root / name
                props = "<ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose>" if kind == "extension" else ""
                write(source, "Configuration.xml", descriptor("Configuration", name, properties=props))
                self.sources[source / "Configuration.xml"] = (source / "Configuration.xml").read_bytes()
                change(area, op="project", kind=kind, path=str(source))
            main, other, extension = area.state["projects"]
            self.owner, self.other, self.extension = main["id"], other["id"], extension["id"]
            for name, owner, version in (("Основное", self.owner, self.version), ("Сборка", self.owner, ""),
                                         ("Чужое", self.other, self.version)):
                # The registry checks the path. No Designer command should run in these tests.
                base = runtime(self.area) / "tmp" / name / "1Cv8.1CD"
                write(base.parent, base.name, name)
                self.bases[base] = base.read_bytes()
                change(area, op="bind", owner=owner,
                       base=dict(kind="file", folder=str(base.parent), name=name, version=version))
            self.application, self.selected, self.foreign = [app["id"] for app in area.state["apps"]]

    def tearDown(self):
        self.assertTrue(all(path.read_bytes() == content for path, content in (self.sources | self.bases).items()))

    def test_stdio_creation_and_restart(self):
        parent = Path(self.enterContext(TemporaryDirectory(prefix="bt-334-", dir=os.getenv("BT_TEST_EXTERNAL_PARENT")))).resolve()
        occupied = self.area / "Занято"
        write(occupied, "данные.txt", "не перезаписывать")
        with stdio(self.area) as client:
            guide = call(client, "get_tool_guide", toolName=CREATE)
            self.assertEqual(set(guide["schema"]["required"]), {"projectId", "applicationId", "name"})
            projects = call(client, "list_projects")["projects"]
            main = next(p for p in projects if p["id"] == self.owner)
            self.assertEqual([(a["id"], a["default"]) for a in main["applications"]],
                             [(self.application, True), (self.selected, False)])
            args = dict(projectId=main["id"], applicationId=main["applications"][1]["id"], name="Внешние")
            call(client, CREATE, error="applicationId", projectId=main["id"], name="Внешние")
            for inputs, error in (
                ({"projectId": "unknown"}, "id основной конфигурации"),
                ({"projectId": self.extension}, "id основной конфигурации"),
                ({"applicationId": self.foreign}, "приложения этой конфигурации"),
                ({"applicationId": "unknown"}, "приложения этой конфигурации"),
                ({"parentPath": "relative"}, "полный путь"),
                ({"parentPath": str(self.area / "Нет папки")}, "полный путь"),
                ({"name": "Занято"}, "Папка уже существует"),
            ):
                with self.subTest(inputs=inputs):
                    call(client, CREATE, error=error, **dict(args, **inputs))
            self.assertEqual(call(client, "list_projects")["projects"], projects)
            self.assertFalse((self.area / "Внешние").exists())
            self.assertEqual([p.name for p in occupied.iterdir()], ["данные.txt"])
            self.assertEqual((occupied / "данные.txt").read_text("utf-8-sig"), "не перезаписывать")

            folder = call(client, CREATE, **args)
            outside = call(client, CREATE, projectId=self.other, applicationId=self.foreign,
                           name="За пределами", parentPath=str(parent))
            call(client, CREATE, error="Папка уже существует", **args)

        self.assertEqual(folder, dict(id=folder["id"], name="Внешние", kind="externalFolder",
                                     configurationId=main["id"], configuration=main["name"],
                                     path=str(self.area / "Внешние"),
                                     buildApplication=dict(id=self.selected, name="Сборка")))
        self.assertEqual(outside["configurationId"], self.other)
        for result in (folder, outside):
            target = Path(result["path"])
            self.assertEqual(external_folder(target), {"format": 1, "version": self.version})
            self.assertEqual({item.name for item in target.iterdir()}, {".BetterTools", ".gitignore"})
            self.assertIn("/bin/", (target / ".gitignore").read_text("ascii"))
        self.assertEqual(Path(outside["path"]).parent, parent)
        self.assertFalse(list((runtime(self.area) / "tmp").glob("bt-external-folder-*")))

        with workspace(self.area) as area:
            group = area.require(area.state["projects"], folder["id"])
            member = dict(id="fixture", kind="external", owner=self.owner, externalFolder=group["id"],
                          path=str(Path(group["path"]) / "fixture.xml"))
            area.state["projects"].append(member)
            try:
                with patch.object(area.platform, "enqueue_build") as enqueue:
                    area.build_external(member["id"])
                    self.assertEqual(enqueue.call_args.args[1]["name"], "Сборка")
                    self.assertTrue(enqueue.call_args.kwargs["bound"])
            finally:
                area.state["projects"].remove(member)
        with stdio(self.area) as client:
            projects = call(client, "list_projects")["projects"]
            for result in (folder, outside):
                self.assertIn(dict(result, applications=[]), projects)
        with stdio(Path(outside["path"])) as client:
            direct, = call(client, "list_projects")["projects"]
            self.assertEqual((direct["path"], direct["kind"], direct["configurationId"], direct["buildApplication"]),
                             (outside["path"], "externalFolder", None, None))

        with workspace(self.area) as area:
            change(area, op="unbind", id=self.selected)
            group = area.require(area.state["projects"], folder["id"])
            self.assertIsNone(area.external_build_application(group))
        with stdio(self.area) as client:
            listed = call(client, "list_projects")["projects"]
            self.assertIn(dict(folder, applications=[], buildApplication=dict(id=self.selected, name=None)), listed)

    def test_registration_error_rolls_back_the_folder(self):
        with workspace(self.area) as area:
            before = area.view()
            with patch("projects.save_registry", side_effect=OSError("Ошибка записи реестра")):
                with self.assertRaisesRegex(OSError, "Ошибка записи реестра"):
                    change(area, op="newProject", kind="externalFolder", label="Откат", path=str(self.area),
                           owner=self.owner, applicationId=self.selected)
            self.assertEqual(area.view(), before)
            self.assertFalse((self.area / "Откат").exists())
            result = change(area, op="newProject", kind="externalFolder", label="Папка из IDE", path=str(self.area),
                            owner=self.owner, version=self.version)
            self.assertEqual(area.external_build_application(result["projects"][-1])["id"], self.application)
        self.assertFalse((self.area / "Откат").exists())


if __name__ == "__main__":
    unittest.main()
