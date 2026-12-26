"""Role rights through the shared writer and, with the MCP SDK installed, the real stdio server."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

IDE = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
from app import Conflict, save
from metadata import Dump, object_path
from projects import Workspace
from rights import Rights, empty
from storage import process_env, runtime, workspace_scope


def descriptor(kind, name, children="", properties="", uid=None):
    return (
        f'<MetaDataObject version="2.20"><{kind} uuid="{uid or uuid4()}">'
        f'<Properties><Name>{name}</Name>{properties}</Properties><ChildObjects>{children}</ChildObjects>'
        f'</{kind}></MetaDataObject>'
    )


def write(root, rel, contents):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents.encode("utf-8-sig") if isinstance(contents, str) else contents)
    return path


def flag(object_fqn, right, value=True):
    return dict(objectFqn=object_fqn, right=right, value=value)


def object_rights(key, entries):
    return f'<object><name>{key}</name>{entries}</object>'


def entry(right, value, other=""):
    return f'<right><name>{right}</name><value>{value}</value>{other}</right>'


class RoleRightsTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.role = "Роль" + uuid4().hex[:8]
        self.catalog, self.document, self.accumulation, self.information = self.names(prefix="Т_")
        self.external = self.folder / "Дополнение"
        self.main = self.folder / "Основа"
        self.main_objects = self.names()
        self.rel = f"Roles/{self.role}/Ext/Rights.xml"
        self.source = self.seed(self.external, [self.catalog, self.document, self.accumulation, self.information],
                                '<ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose><NamePrefix>Т_</NamePrefix>')
        self.seed(self.main, self.main_objects)
        self.dump = Dump(self.external)

    @staticmethod
    def names(prefix=""):
        return tuple(f"{kind}.{prefix}{kind}{uuid4().hex[:8]}" for kind in (
            "Catalog", "Document", "AccumulationRegister", "InformationRegister",
        ))

    def seed(self, root, objects, config_props=""):
        registrations = []
        for fqn in [*objects, "Role." + self.role]:
            kind, name = fqn.split(".")
            registrations.append(f"<{kind}>{name}</{kind}>")
            write(root, object_path(kind, name), descriptor(kind, name))
        write(root, "Configuration.xml", descriptor("Configuration", root.name, "".join(registrations), config_props))
        return root / self.rel

    def existing(self):
        rls = "<restrictionByCondition><condition>ГДЕ &amp;Параметр</condition></restrictionByCondition>"
        template = "<restrictionTemplate><name>Шаблон</name><condition>&lt;Шаблон&gt;</condition></restrictionTemplate>"
        field = object_rights(self.catalog + ".Attribute.Идентификатор", entry("Edit", "false"))
        foreign = object_rights(self.main_objects[0], entry("Read", "true"))
        catalog = object_rights(self.catalog, entry("Read", "true", rls) + entry("FutureRight", "false"))
        extra = f'{catalog}{field}{foreign}{template}<!-- сохранить --><future k="1"><nested/></future>'
        raw = empty("2.20").replace(b"</Rights>", extra.encode() + b"</Rights>")
        write(self.external, self.rel, raw)
        return raw

    def role_document(self):
        return Rights(self.dump, self.rel).document()

    def edit(self, *changes, revision=None):
        return save(self.dump, dict(path=self.rel, revision=revision or self.role_document()["revision"],
                                    roleRightChanges=list(changes)))

    def test_lossless_patch_and_restore(self):
        raw = self.existing()
        revision = self.role_document()["revision"]
        off = self.edit(flag(self.catalog, "Read", False))
        self.assertEqual(self.source.read_bytes(), raw.replace(b"<value>true</value>", b"<value>false</value>", 1))
        self.assertIs(off["rights"]["assigned"][self.catalog]["Read"], False)
        on = self.edit(flag(self.catalog, "Read"), revision=off["revision"])
        self.assertEqual(self.source.read_bytes(), raw)
        self.assertEqual(on["revision"], revision)
        self.assertEqual(self.edit(flag(self.catalog, "Read"))["revision"], revision)
        self.assertEqual(self.source.read_bytes(), raw)

    def test_refused_batches_never_write(self):
        raw = self.existing()
        revision = self.role_document()["revision"]
        for invalid, message in [
            ([flag(self.catalog, "FutureRight")], "Неизвестное право"),
            ([flag(self.accumulation, "Posting")], "Неизвестное право"),
            ([flag(self.main_objects[0], "Read")], "Объект не зарегистрирован"),
            ([flag(self.document, "Read"), flag(self.document, "Read", False)], "Повторное"),
            ([flag(self.information, "Read", "true")], "true или false"),
            ([flag(self.document, "InteractivePosting")], "требует Posting"),
        ]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, message):
                self.edit(flag(self.catalog, "Read", False), *invalid, revision=revision)
            self.assertEqual(self.source.read_bytes(), raw)
        self.source.write_bytes(raw + b"\n")
        with self.assertRaises(Conflict):
            self.edit(flag(self.catalog, "Read", False), revision=revision)
        self.assertEqual(self.source.read_bytes(), raw + b"\n")
        revision = self.role_document()["revision"]
        role = self.external / object_path("Role", self.role)
        role.write_bytes(role.read_bytes() + b"\n")
        with self.assertRaises(Conflict):
            self.edit(flag(self.catalog, "Read", False), revision=revision)
        self.assertEqual(self.source.read_bytes(), raw + b"\n")

    def test_absent_file_and_dependencies(self):
        before = self.role_document()
        self.assertFalse(before["exists"])
        self.assertFalse(self.source.exists())
        first = self.edit(flag(self.document, "Update"), flag(self.document, "Read"))
        self.assertTrue(first["exists"])
        self.assertNotEqual(first["revision"], before["revision"])
        raw = self.source.read_bytes()
        with self.assertRaisesRegex(ValueError, "требует Read"):
            self.edit(flag(self.document, "Read", False))
        self.assertEqual(self.source.read_bytes(), raw)
        last = self.edit(flag(self.document, "Read", False), flag(self.document, "Update", False))
        self.assertEqual(last["rights"]["assigned"][self.document], dict(Read=False, Update=False))

    def test_unregistered_and_protected_roles(self):
        config = self.external / "Configuration.xml"
        old = config.read_bytes()
        config.write_bytes(old.replace(f"<Role>{self.role}</Role>".encode(), b""))
        self.assertFalse(self.role_document()["roleRegistered"])
        with self.assertRaisesRegex(ValueError, "Роль не зарегистрирована"):
            self.edit(flag(self.catalog, "Read"))
        self.assertFalse(self.source.exists())
        config.write_bytes(old)
        from test_incoming_support import OBJ, rules

        write(self.external, object_path("Role", self.role), descriptor("Role", self.role, uid=OBJ))
        write(self.external, "Ext/ParentConfigurations.bin", rules())
        self.assertEqual(self.role_document()["support"], 0)
        with self.assertRaisesRegex(ValueError, "правилам поддержки"):
            self.edit(flag(self.catalog, "Read"))
        self.assertFalse(self.source.exists())

    def stdio(self, root):
        env = dict(os.environ, ONEC_PYTHON=sys.executable)
        with workspace_scope(SimpleNamespace(runtime=runtime(root))):
            env = process_env(env)
        return McpClient(self, root, env)

    def test_stdio_project_selection_and_direct_open(self):
        node = shutil.which("node")
        probe = ["node", "--input-type=module", "-e", "import '@modelcontextprotocol/server'; import 'zod';"]
        if not node or subprocess.run(probe, cwd=IDE, capture_output=True, timeout=20).returncode:
            self.skipTest("Install the desktop package's MCP SDK to run stdio")

        area = self.folder / "Область"
        area.mkdir()
        workspace = Workspace(Dump(area))
        try:
            for kind, root in [("configuration", self.main), ("extension", self.external)]:
                workspace.change(dict(op="project", revision=workspace.state["revision"], kind=kind, path=str(root)))
        finally:
            workspace.close()

        raw = self.existing()
        with self.stdio(area) as client:
            tools = client.request("tools/list")["tools"]
            self.assertIn("get_role_rights", {tool["name"] for tool in tools})
            guide = client.call("get_tool_guide", toolName="edit_role_rights")
            self.assertIn("revision", guide["schema"]["required"])

            args = dict(projectName=self.external.name, roleFqn="Role." + self.role)

            def get(**kwargs):
                return client.call("get_role_rights", **(args | kwargs))

            def edit(revision, changes, **kwargs):
                return client.call("edit_role_rights", revision=revision, changes=changes, **(args | kwargs))

            before = get(objectFqn=self.catalog)
            self.assertEqual(before["assigned"][self.catalog + ".Attribute.Идентификатор"], {"Edit": False})
            self.assertEqual(len(before["conditions"]), 2)
            self.assertNotIn(self.main_objects[0], before["assigned"])
            self.assertEqual(self.source.read_bytes(), raw)

            on = [flag(self.catalog, "Read"), flag(self.document, "Read"), flag(self.document, "Update"),
                  flag(self.document, "Posting"), flag(self.document, "InteractivePosting"),
                  flag(self.accumulation, "Read"), flag(self.information, "Read")]
            revision = edit(before["revision"], on)["revision"]
            self.assertEqual(get()["revision"], revision)
            stale = edit(before["revision"], [flag(self.catalog, "Read", False)], error=True)
            self.assertIn("изменён на диске", stale)
            failed = edit(revision, [flag(self.information, "Read", False), flag(self.main_objects[0], "Read")], error=True)
            self.assertIn("Объект не зарегистрирован", failed)
            self.assertEqual(get()["revision"], revision)
            off = [item | {"value": False} for item in on]
            revision = edit(revision, off)["revision"]
            snapshot = get()["assigned"]
            self.assertTrue(all(snapshot[item["objectFqn"]][item["right"]] is False for item in on))
            revision = edit(revision, on)["revision"]
            snapshot = get()["assigned"]
            self.assertTrue(all(snapshot[item["objectFqn"]][item["right"]] is True for item in on))
            self.assertTrue(self.source.read_bytes().endswith(b'<!-- ' + "сохранить".encode()
                                                              + b' --><future k="1"><nested/></future></Rights>'))
            main = get(projectName=self.main.name)
            self.assertFalse(main["exists"])
            edit(main["revision"], [flag(self.main_objects[0], "Read")], projectName=self.main.name)
            self.assertTrue(get(projectName=self.main.name)["assigned"][self.main_objects[0]]["Read"])
            self.assertEqual(get()["revision"], revision)
        self.assertTrue(runtime(area).is_dir())
        for root in (self.external, self.main):
            self.assertFalse((root / ".metadata").exists())
            self.assertFalse((root / ".build").exists())

        with self.stdio(self.external) as client:
            self.assertEqual(client.call("get_role_rights", **args)["revision"], revision)
            result = client.call("edit_role_rights", **args, revision=revision, changes=[flag(self.catalog, "Read", False)])
            self.assertEqual(result["changes"], [flag(self.catalog, "Read", False)])


class McpClient:
    def __init__(self, case, root, env):
        self.case, self.root, self.env = case, root, env
        self.seq = 0

    def __enter__(self):
        self.proc = subprocess.Popen(
            ["node", IDE / "mcp.mjs", self.root],
            env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
        )
        try:
            self.request("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                            clientInfo=dict(name="role-rights-test", version="1")))
            self.send("notifications/initialized", {})
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
            raise
        finally:
            self.proc.stdout.close()

    def send(self, method, params, **fields):
        self.proc.stdin.write(json.dumps(dict(jsonrpc="2.0", method=method, params=params, **fields)) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self.seq += 1
        self.send(method, params or {}, id=self.seq)
        while line := self.proc.stdout.readline():
            answer = json.loads(line)
            if answer.get("id") == self.seq:
                self.case.assertIn("result", answer)
                return answer["result"]
        self.case.fail("MCP stdio closed before replying")

    def call(self, name, *, error=False, **args):
        answer = self.request("tools/call", dict(name=name, arguments=args))
        self.case.assertEqual(bool(answer.get("isError")), error, answer)
        return answer["content"][0]["text"] if error else answer["structuredContent"]


if __name__ == "__main__":
    unittest.main()
