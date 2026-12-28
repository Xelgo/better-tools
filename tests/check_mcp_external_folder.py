"""Verify external folder creation and build settings in MCP and IDE on disposable sources.

python -X utf8 -B tests/check_mcp_external_folder.py -v
Set BT_TEST_EXTERNAL_PARENT to a directory on another volume to test publication there.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
import unittest
from unittest.mock import patch

from check_external_build import create_base
from check_forms import descriptor, expect, sync_playwright, write
from check_mcp_external_build import ide, roundtrip, saved_module, snapshot, wait_for
from check_metadata_scenarios import APP, MCP, reader
from clean_dump import launch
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
                # These registry entries are only used to check application selection.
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

    def test_live_workspace(self):
        parent = Path(self.enterContext(TemporaryDirectory(dir=os.getenv("BT_TEST_EXTERNAL_PARENT")))).resolve()
        db = runtime(self.area) / "tmp" / "БазаПроверки"
        create_base(installed()[self.version], db)
        with workspace(self.area) as area:
            base = dict(kind="file", name="Проверка", version=self.version, folder=str(db))
            app = change(area, op="bind", owner=self.owner, base=base)["apps"][-1]
        args = dict(projectId=self.owner, applicationId=app["id"], name="Внешние", parentPath=str(parent))
        other = self.root / "Другая"
        with sync_playwright() as pw, reader(other) as second, reader(self.area) as url, stdio(url) as client:
            browser = launch(pw)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            expect(page.locator("#mcpStatus")).to_have_attribute("data-state", "ready")
            folder = call(client, CREATE, **args)
            page.wait_for_function("id => selected?.workspaceId === id", arg=folder["id"], timeout=5000)
            here = call(client, "get_current_workspace")
            self.assertEqual(here, call(client, "list_projects")["workspace"])
            self.assertEqual(here["path"], str(self.area))
            with stdio(second) as direct:
                there = call(direct, "get_current_workspace")
                self.assertIn(there, call(client, "list_workspaces")["workspaces"])
                self.assertEqual(there["path"], str(other))
                call(client, CREATE, **dict(args, name="Чужой"), workspaceId=there["id"], error="workspaceId")
                self.assertFalse((parent / "Чужой").exists())
                self.assertEqual(len(call(direct, "list_projects")["projects"]), 1)

            page.evaluate("ideSettings.open('interface')")
            page.locator("#wsInitGit").check()
            page.locator('#wsForm [type="submit"]').click()
            expect(page.locator("#wsDialog")).not_to_be_visible()
            managed = call(client, CREATE, **dict(args, name="Общие"), workspaceId=here["id"])
            repo = Path(managed["path"])

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=repo, encoding="utf8").strip()

            self.assertEqual(git("branch", "--show-current"), "main")
            self.assertIn("* -text", (repo / ".gitattributes").read_text("ascii"))
            self.assertFalse((Path(folder["path"]) / ".git").exists())
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            write(repo, "unrelated.txt", "outside")
            git("add", "unrelated.txt")
            member = call(client, "create_external_member", projectName=managed["name"], kind="processor",
                          name="Пример", initialCommit=True)
            name = member["projectName"]
            self.assertFalse((repo / name / ".git").exists())
            self.assertEqual(git("diff", "--cached", "--name-only"), "unrelated.txt")
            ignored = ["test.epf", "test.ERF", ".metadata/BetterTools/log", ".BetterTools/ui.json"]
            self.assertEqual(git("check-ignore", *ignored).splitlines(), ignored)
            self.assertTrue(git("rev-parse", "HEAD"))
            page.wait_for_function("id => selected?.workspaceId === id && selected.collection.open && selected.project.gitRoot",
                                   arg=member["projectId"])
            form = f"ExternalDataProcessor.{name}.Form.Основная"
            call(client, "create_metadata", projectName=name, fqn=form, setAsDefault=True)
            call(client, "open_in_editor", projectName=name, formPath=form)
            page.wait_for_function("active?.mode === 'form' && active.ready")
            call(client, "open_in_editor", projectName=name, modulePath=member["modulePath"])
            page.wait_for_function("active?.mode === 'bsl' && active.ready")
            self.assertTrue(git("diff", "--stat", "HEAD"))
            saved = saved_module(client, name, member["modulePath"], "// Изменение модуля")
            build = wait_for(client, name, saved["build"])
            page.wait_for_function("active.model.getValue().includes('Изменение модуля')")
            self.assertTrue(Path(build["outputPath"]).is_file())
            source = self.root / "Отдельная"
            write(source, "Configuration.xml", descriptor("Configuration", source.name))
            added = call(client, "add_project_to_workspace", kind="configuration", path=str(source))
            page.wait_for_function("id => selected?.workspaceId === id", arg=added["id"])
            self.assertFalse((source / ".git").exists())
            self.assertTrue(call(client, "refresh_workspace")["windows"])
            # Direct API changes do not emit MCP events. The revision in source-changes must suffice.
            ide(url, op="project", id=added["id"], kind="configuration", path=str(source), label="НовоеИмя")
            page.wait_for_function("projects.nodes.some(n => n.label === 'НовоеИмя')")
            ide(url, op="detach", id=added["id"])
            page.wait_for_function("id => !projects.nodes.some(n => n.workspaceId === id)", arg=added["id"])
            self.assertTrue((source / "Configuration.xml").is_file())
            self.assertFalse(errors)
            browser.close()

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

    def test_settings_reselect_rebound_build_application(self):
        db = runtime(self.area) / "tmp" / "ПроверкаПерепривязки"
        platform = installed()[self.version]
        create_base(platform, db)
        base = dict(kind="file", name="Проверка", version=self.version, folder=str(db))
        name, member = "Общая папка", "Отчёт"
        address = f"{member}/Ext/ObjectModule.bsl"
        with workspace(self.area) as area:
            original = change(area, op="bind", owner=self.owner, base=base)["apps"][-1]["id"]
            folder = change(area, op="newProject", label=name, kind="externalFolder", path=str(self.root),
                            owner=self.owner, applicationId=original)["projects"][-1]
            change(area, op="newExternalMember", id=folder["id"], kind="report", name=member)
        update = dict(op="project", id=folder["id"], path=folder["path"])
        output = Path(folder["path"]) / "bin" / f"{member}.erf"

        def settings(page, menu):
            page.wait_for_function("name => projects.roots.some(root => root.label === name)", arg=name)
            page.locator("#tree").evaluate("tree => { tree.scrollTop = tree.scrollHeight; }")
            page.locator("#tree .projectRow").get_by_text(name, exact=True).click(button="right")
            page.locator("#wsMenu").get_by_text(menu, exact=True).click()
            return page.locator("#wsBuildApplication")

        with sync_playwright() as pw:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1570, "height": 940})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            with reader(self.area) as url, stdio(url) as client:
                first = saved_module(client, member, address, "// Первая сборка")
                self.assertEqual(wait_for(client, member, first["build"])["outputPath"], str(output))
                original_output = snapshot(output)
                ide(url, op="unbind", id=original)
                failed = saved_module(client, member, address, "// Сохранено без приложения")
                status = wait_for(client, member, failed["build"], "error")
                self.assertEqual(status["lastSuccessfulPath"], str(output))
                self.assertEqual(snapshot(output), original_output)
                rebound = ide(url, op="bind", owner=self.owner, base=base)["apps"][-1]["id"]
                self.assertNotEqual(rebound, original)
                failed = saved_module(client, member, address, "// Сохранено до выбора нового приложения")
                wait_for(client, member, failed["build"], "error")
                self.assertEqual(snapshot(output), original_output)
                with self.assertRaises(HTTPError) as forbidden:
                    ide(url, **update, owner=self.owner, applicationId=self.foreign)
                with forbidden.exception as error:
                    self.assertEqual(error.code, 400)

                ide(url, "language", language="ru")
                page.goto(url)
                choice = settings(page, "Настроить папку…")
                expect(choice).to_have_value(original)
                expect(choice.locator("option:checked")).to_have_text("Недоступное приложение сборки")
                page.click("#wsCancel")
                ide(url, "language", language="en")
                page.reload()
                choice = settings(page, "Folder settings…")
                expect(choice.locator("option:checked")).to_have_text("Unavailable build application")
                page.select_option("#wsParent", self.other)
                expect(choice.locator(f'option[value="{rebound}"]')).to_have_count(0)
                expect(choice.locator(f'option[value="{self.foreign}"]')).to_have_count(1)
                expect(choice).to_have_value(original)
                page.select_option("#wsParent", self.owner)
                choice.select_option(rebound)
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                page.goto("about:blank")

            with reader(self.area) as url, stdio(url) as client:
                page.goto(url)
                choice = settings(page, "Folder settings…")
                expect(choice).to_have_value(rebound)
                page.click("#wsCancel")
                source = "// Сборка после повторного открытия"
                changed = saved_module(client, member, address, source)
                self.assertEqual(wait_for(client, member, changed["build"])["outputPath"], str(output))
                self.assertNotEqual(snapshot(output), original_output)
                descriptor = roundtrip(platform, output, db.parent / "ПроверкаВыгрузки")
                self.assertIn(source, (descriptor.parent / address).read_text("utf-8-sig"))

                choice = settings(page, "Folder settings…")
                page.select_option("#wsParent", self.other)
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                configured = next(p for p in ide(url)["projects"] if p["id"] == folder["id"])
                self.assertEqual((configured["owner"], configured["buildApplicationId"]), (self.other, rebound))
                choice = settings(page, "Folder settings…")
                expect(choice.locator("option:checked")).to_have_text("Unavailable build application")
                choice.select_option("")
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                configured = next(p for p in ide(url)["projects"] if p["id"] == folder["id"])
                self.assertNotIn("buildApplicationId", configured)
            self.assertEqual(errors, [])
            browser.close()


if __name__ == "__main__":
    unittest.main()
