"""Rename a group over MCP stdio in disposable projects and reopen from disk."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_forms import project
from check_metadata_scenarios import APP, MCP, reader
from test_mcp_debug import TOOLS, ZOD
from metadata import Dump, xml
from projects import Workspace
from storage import is_service_path, runtime


OLD, NEW = "Копия", "КопияШапки"
TOOL = "rename_form_group"
CODE = ('&НаКлиенте\r\nПроцедура Изменить(Элемент)\r\n'
        '    Элементы.Копия.Видимость = Истина;\r\n'
        '    Сообщить("Копия");\r\nКонецПроцедуры\r\n')


def files(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and not is_service_path(path.relative_to(root))}


class ReaderClient(MCP):
    """Use the CI tool registry with the real workspace reader when the desktop SDK is absent."""

    def __init__(self, origin):
        self.origin = origin
        self.tools = self.invoke("get_server_status", {})["tools"]
        self.project = self.call("list_projects")["projects"][0]["name"]

    def invoke(self, name, args):
        result = subprocess.run(
            ["node", "--input-type=module", "-e", TOOLS, (APP / "mcpReader.mjs").as_uri(), self.origin,
             "", json.dumps(dict(calls=[[name, args]], zod=ZOD.as_uri()))],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        assert result.returncode == 0, result.stderr
        answer, = json.loads(result.stdout)
        return answer

    def request(self, method, params, notify=False):
        assert method == "tools/call" and not notify
        answer = self.invoke(params["name"], params["arguments"])
        if "error" in answer:
            return dict(isError=True, content=[dict(type="text", text=answer["error"])])
        return dict(structuredContent=answer)


class McpRenameGroup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {
            "ZCODE_DATA_BASE_DIR": str(self.root / "profile"), "ONEC_NO_LSP": "1",
        }))

    @contextmanager
    def client(self, target):
        if not (APP.parents[2] / "node_modules/@modelcontextprotocol/server/package.json").is_file():
            with reader(target) as origin:
                yield ReaderClient(origin)
            return
        with subprocess.Popen(["node", APP / "mcp.mjs", target], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, encoding="utf8") as proc:
            try:
                yield MCP(proc)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise

    def fixture(self, root, extension=False):
        data = project(root, f"""
          <InputField name="ДоГруппы" id="10"><DataPath>Объект.Number</DataPath></InputField>
          <UsualGroup name="{OLD}" id="20">
            <ExtendedTooltip name="{OLD}РасширеннаяПодсказка" id="21"/>
            <ChildItems>
              <InputField name="Поле" id="23"><DataPath>Объект.Number</DataPath>
                <Events><Event name="OnChange">Изменить</Event></Events></InputField>
              <Button name="Сохранить" id="24"><CommandName>Form.StandardCommand.Write</CommandName></Button>
            </ChildItems>
          </UsualGroup>
          <InputField name="ПослеГруппы" id="30">
            <DataPath>Items.{OLD}.Видимость</DataPath></InputField>""")
        config = root / "Configuration.xml"
        if extension:
            config.write_bytes(config.read_bytes().replace(
                b"</Properties>", b"<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
                b"</Properties>", 1))
        form = root / data["path"] / "Ext/Form.xml"
        module = form.with_suffix("") / "Module.bsl"
        module.write_bytes(CODE.encode("utf-8-sig"))
        resources = module.parent / "Items"
        both = {OLD: b"original resource", NEW: b"previous unrelated resource"}
        for name, content in both.items():
            folder = resources / name
            folder.mkdir(parents=True)
            (folder / "resource.bin").write_bytes(content)
        return f"Document.{data['doc']}.Form.{data['form']}", form, module, resources

    def args(self, client, fqn, name=OLD, **more):
        state = client.call("get_form_layout_snapshot", formPath=fqn)
        group = next(node for node in state["children"] if node["name"] == name)
        return dict(formPath=fqn, elementRef=group["ref"], revision=state["revision"], newName=NEW) | more

    def refused(self, client, root, args, message, tool=TOOL):
        before = files(root)
        reply = client.request("tools/call", dict(name=tool, arguments=dict(projectName=client.project) | args))
        self.assertTrue(reply.get("isError"), reply)
        self.assertIn(message, reply["content"][0]["text"])
        self.assertEqual(files(root), before)

    def test_workspace_extension_review_and_reopen(self):
        area, main, extension = (self.root / name for name in ("Область", "Основа", "Прокат"))
        area.mkdir()
        self.fixture(main)
        fqn, form, module, resources = self.fixture(extension, extension=True)
        workspace = Workspace(Dump(area))
        try:
            for kind, root, owner in (("configuration", main, ""), ("extension", extension, "main")):
                workspace.change(dict(op="project", revision=workspace.state["revision"],
                                      kind=kind, path=str(root), owner=owner))
        finally:
            workspace.close()

        before = files(extension)
        base = files(main)
        with self.client(area) as client:
            client.project = extension.name
            guide = client.call("get_tool_guide", toolName=TOOL)
            self.assertEqual(set(guide["schema"]["required"]), {"projectName", "formPath", "elementRef", "revision", "newName"})
            args = self.args(client, fqn)
            old_layout = client.call("get_form_layout_snapshot", formPath=fqn)
            review = client.call(TOOL, **args)
            self.assertFalse(review["locked"])
            self.assertEqual([(row["line"], row["certain"]) for row in review["rows"]], [(3, True), (4, False)])
            self.assertEqual(files(extension), before)
            result = client.call(TOOL, **args, reviewRevision=review["reviewRevision"], selected=[0])

        with self.client(area) as client:
            client.project = extension.name
            reopened = client.call("get_form_layout_snapshot", formPath=fqn)
        old_group = old_layout["children"][1]
        new_group = reopened["children"][1]
        self.assertEqual((result["elementRef"], result["name"]), (new_group["ref"], NEW))
        self.assertEqual((new_group["ref"], new_group["origin"]), (old_group["ref"], "own"))
        self.assertEqual(new_group["children"], old_group["children"])
        self.assertEqual((result["revision"], result["moduleRevision"]), (reopened["revision"], reopened["moduleRevision"]))
        self.assertEqual([node["name"] for node in reopened["children"]], ["ДоГруппы", NEW, "ПослеГруппы"])
        expected = before[form.relative_to(extension)].decode("utf-8-sig")
        self.assertEqual(form.read_bytes(), expected.replace(f'name="{OLD}', f'name="{NEW}')
                         .replace(f"Items.{OLD}.", f"Items.{NEW}.").encode("utf-8-sig"))
        self.assertEqual(module.read_bytes(), CODE.replace(f"Элементы.{OLD}.", f"Элементы.{NEW}.").encode("utf-8-sig"))
        self.assertFalse((resources / OLD).exists())
        self.assertEqual((resources / NEW / "resource.bin").read_bytes(), b"original resource")
        archived, = runtime(area).glob("projects/**/Removed/**/resource.bin")
        self.assertEqual(archived.read_bytes(), b"previous unrelated resource")
        self.assertFalse(runtime(extension).exists())
        self.assertFalse(runtime(main).exists())
        self.assertEqual(files(main), base)

    def test_direct_configuration_rejects_conflicts_and_renames_case(self):
        main = self.root / "Конфигурация"
        fqn, form, module, resources = self.fixture(main)
        with self.client(main) as client:
            args = self.args(client, fqn)
            for name, message in (("поле", "занято"), ("1_Имя", "начинаться"), (OLD, "новое имя")):
                with self.subTest(name=name):
                    self.refused(client, main, args | dict(newName=name), message)
            state = client.call("get_form_layout_snapshot", formPath=fqn)
            self.refused(client, main, args | dict(elementRef=state["children"][0]["ref"]), "UsualGroup")
            self.refused(client, main, dict(formPath=fqn, refs=[args["elementRef"]], revision=args["revision"],
                         changes=[dict(name="Name", value=NEW)]), "Недоступное общее свойство", "form_element_properties")

            review = client.call(TOOL, **args)
            confirm = dict(reviewRevision=review["reviewRevision"], selected=[0])
            self.refused(client, main, args | confirm | dict(selected=[100]), "выбранные места")
            self.refused(client, main, args | confirm | dict(newName="ДругаяГруппа"), "Повторите обзор")
            form.write_bytes(form.read_bytes() + b"\n")
            self.refused(client, main, args | confirm, "Версия формы изменилась")
            args = self.args(client, fqn)
            self.refused(client, main, args | confirm, "Повторите обзор")
            review = client.call(TOOL, **args)
            confirm["reviewRevision"] = review["reviewRevision"]
            module.write_bytes(module.read_bytes() + b"// new comment\r\n")
            self.refused(client, main, args | confirm, "Повторите обзор")
            review = client.call(TOOL, **args)
            confirm["reviewRevision"] = review["reviewRevision"]
            target = resources / NEW / "resource.bin"
            info = target.stat()
            target.write_bytes(target.read_bytes()[::-1])
            os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.refused(client, main, args | confirm, "Повторите обзор")

            review = client.call(TOOL, **args)
            client.call(TOOL, **args, reviewRevision=review["reviewRevision"], selected=[0])
            self.assertEqual((resources / NEW / "resource.bin").read_bytes(), b"original resource")
            case = NEW.lower()
            args = self.args(client, fqn, NEW, newName=case)
            review = client.call(TOOL, **args)
            previous_module = module.read_bytes()
            client.call(TOOL, **args, reviewRevision=review["reviewRevision"], selected=[])

        with self.client(main) as client:
            reopened = self.args(client, fqn, case)
        self.assertEqual(reopened["elementRef"], args["elementRef"])
        group = xml(form).find(f'ChildItems/UsualGroup[@name="{case}"]')
        self.assertEqual((group.get("id"), group.find("ExtendedTooltip").get("id")), ("20", "21"))
        self.assertEqual([node.get("id") for node in group.find("ChildItems")], ["23", "24"])
        self.assertEqual(module.read_bytes(), previous_module)
        self.assertIn(case, {folder.name for folder in resources.iterdir()})
        self.assertEqual((resources / case / "resource.bin").read_bytes(), b"original resource")


if __name__ == "__main__":
    unittest.main()
