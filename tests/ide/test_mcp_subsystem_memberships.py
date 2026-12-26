"""MCP subsystem membership on disposable exports.

Set BETTER_TOOLS_TEST_MCP_STDIO=1 to use the installed MCP SDK and stdio.
"""

from contextlib import contextmanager
import os
import subprocess
import unittest

from test_mcp_modules import McpArea, PURPOSE
from test_mcp_extension import configuration, snapshot, support
from test_subsystem_filter import configuration as fixture_configuration
from check_metadata_scenarios import APP, MCP
from metadata import xml
from storage import project_data, runtime


STDIO = os.environ.get("BETTER_TOOLS_TEST_MCP_STDIO") == "1"
GET = "get_subsystem_memberships"
SET = "set_subsystem_memberships"
PROJECT = "Конфигурация"
OBJECT = "Catalog.Сотрудники"
OBJECT_PATH = "Catalogs/Сотрудники.xml"
PARENT = "Учёт"
CHILD = "Учёт.Прокат"
PARENT_PATH = "Subsystems/Учёт.xml"
CHILD_PATH = "Subsystems/Учёт/Subsystems/Прокат.xml"
OTHER = "Catalog.Клиенты"


class McpSubsystemMemberships(McpArea):
    @contextmanager
    def stdio(self, *target):
        with subprocess.Popen(
            ["node", APP / "mcp.mjs", *target], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8"
        ) as proc:
            try:
                yield MCP(proc)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
                self.assertEqual(proc.returncode, 0)

    def call(self, *calls):
        if not STDIO:
            return super().call(*calls)
        if not hasattr(self, "client"):
            self.client = self.enterContext(self.stdio(self.origin, self.key))
        replies = []
        for name, args in calls:
            self.assertIn(name, self.client.tools)
            reply = self.client.request("tools/call", dict(name=name, arguments=args))
            replies.append(dict(error=reply["content"][0]["text"]) if reply.get("isError") else reply["structuredContent"])
        return replies

    def invoke(self, tool, project=PROJECT, **args):
        if tool == "get_tool_guide":
            reply = self.call((tool, args))[0]
        else:
            reply = self.ask(tool, project, **args)
        self.assertNotIn("error", reply, reply)
        self.assertNotIn("refused", reply, reply)
        return reply

    def read(self, project=PROJECT, fqn=OBJECT):
        result = self.invoke(GET, project, fqn=fqn)
        self.assertEqual(result["fqn"], fqn)
        return result, {row["name"]: row for row in result["subsystems"]}

    def changes(self, state, *choices):
        result, rows = state
        return dict(fqn=result["fqn"], revision=result["revision"], changes=[
            dict(name=name, include=include, revision=rows[name]["revision"]) for name, include in choices
        ])

    def members(self, name=CHILD, project=PROJECT):
        fqn = "Subsystem." + name.replace(".", ".Subsystem.")
        obj, = self.invoke("get_metadata_details", project, objectFqns=[fqn], full=True)["objects"]
        return next(prop["members"] for prop in obj["properties"] if prop["key"] == "Content")

    def main(self):
        root = self.folder / PROJECT
        configuration(root, PROJECT)
        self.attach("configuration", root)
        for fqn in ("Subsystem.Учёт", "Subsystem.Учёт.Subsystem.Прокат", OBJECT, OTHER):
            self.invoke("create_metadata", fqn=fqn)
        return root

    def test_add_remove_restore_and_preserve_other_members(self):
        root = self.main()
        for tool in (GET, SET):
            guide = self.invoke("get_tool_guide", toolName=tool)
            self.assertIn(OBJECT, guide["description"])
        self.invoke(SET, **self.changes(self.read(fqn=OTHER), (CHILD, True)))
        owner = (root / OBJECT_PATH).read_bytes()
        parent = (root / PARENT_PATH).read_bytes()
        initial, rows = self.read()
        self.assertTrue(initial["editable"])
        self.assertFalse(rows[CHILD]["direct"])
        for include in (True, False, True):
            result = self.invoke(SET, **self.changes(self.read(), (CHILD, include)))
            self.assertEqual(result["changedPaths"], [CHILD_PATH])
            _, rows = self.read()
            self.assertEqual((rows[CHILD]["direct"], rows[PARENT]["direct"], rows[PARENT]["viaDescendants"]),
                             (include, False, include))
            self.assertEqual(self.members(), [OTHER, OBJECT] if include else [OTHER])
            self.assertEqual(self.members(PARENT), [])
            listed = self.invoke("list_subsystems")["subsystems"]
            paths = ["Catalogs/Клиенты.xml"] + ([OBJECT_PATH] if include else [])
            self.assertEqual(listed, [dict(name=name, paths=paths) for name in (PARENT, CHILD)])

        child = root / CHILD_PATH
        previous = (child.read_bytes(), child.stat().st_mtime_ns)
        result = self.invoke(SET, **self.changes(self.read(), (CHILD, True)))
        self.assertEqual(result["changedPaths"], [])
        self.assertEqual((child.read_bytes(), child.stat().st_mtime_ns), previous)
        self.assertEqual((root / OBJECT_PATH).read_bytes(), owner)
        self.assertEqual((root / PARENT_PATH).read_bytes(), parent)
        self.assertTrue(list(project_data(root, self.ws).rglob("written.json")))
        self.assertFalse((root / ".metadata").exists())

    def test_stale_subsystem_or_object_revision_rejects_entire_batch(self):
        root = self.main()
        before = self.read()
        self.invoke(SET, **self.changes(before, (CHILD, True)))
        stale = self.changes(before, (PARENT, True), (CHILD, False))
        current = snapshot(root)
        result = self.ask(SET, PROJECT, **stale)
        self.assertIn("Подсистема изменена на диске", result.get("error", ""))
        self.assertEqual(snapshot(root), current)

        before = self.read()
        self.invoke("modify_metadata", fqn=OBJECT, properties=[dict(name="Comment", value="Изменение")])
        current = snapshot(root)
        result = self.ask(SET, PROJECT, **self.changes(before, (PARENT, True), (CHILD, False)))
        self.assertIn("Файл изменён на диске", result.get("error", ""))
        self.assertEqual(snapshot(root), current)

        result = self.invoke(SET, **self.changes(self.read(), (PARENT, True), (CHILD, False)))
        self.assertEqual(result["changedPaths"], [PARENT_PATH, CHILD_PATH])
        self.assertEqual((self.members(PARENT), self.members()), ([OBJECT], []))

    def test_extension_fixture_and_support(self):
        main = self.main()
        root = self.folder / "Дополнение"
        fixture_configuration(root, {PARENT: [], CHILD: ["Unresolved.Ref", OBJECT + ".Attribute.Имя"]},
                              {OBJECT}, PURPOSE)
        project_id = self.attach("extension", root, owner="main")
        project = next(row["label"] for row in self.ws.state["projects"] if row["id"] == project_id)
        original = snapshot(main)
        initial = self.read(project)
        _, rows = initial
        self.assertEqual(rows[CHILD]["path"], CHILD_PATH)
        self.assertEqual((rows[CHILD]["direct"], rows[CHILD]["viaOwn"], rows[PARENT]["viaDescendants"]),
                         (False, True, True))
        expected = ["Unresolved.Ref", OBJECT + ".Attribute.Имя"]
        for include in (True, False, True):
            result = self.invoke(SET, project, **self.changes(self.read(project), (CHILD, include)))
            self.assertEqual(result["changedPaths"], [CHILD_PATH])
            self.assertIs(self.read(project)[1][CHILD]["direct"], include)
            self.assertEqual(self.members(project=project), expected + ([OBJECT] if include else []))

        args = self.changes(self.read(project), (PARENT, True), (CHILD, False))
        support(root, CHILD_PATH, mode=0)
        self.assertIsNone(self.read(project)[1][CHILD]["revision"])
        current = snapshot(root)
        reply = self.ask(SET, project, **args)
        self.assertIn("по правилам поддержки", reply.get("error", ""))
        self.assertEqual(snapshot(root), current)
        support(root, OBJECT_PATH, mode=0)
        self.assertFalse(self.read(project)[0]["editable"])
        reply = self.ask(SET, project, **self.changes(self.read(project), (PARENT, True)))
        self.assertIn("по правилам поддержки", reply.get("error", ""))
        self.assertEqual(snapshot(main), original)
        self.assertFalse((root / ".metadata").exists())

    def test_own_enum_in_rental_extension(self):
        main = self.main()
        original = snapshot(main)
        project = "Прокат"
        root = self.folder / project
        configuration(root, project, PURPOSE + "<NamePrefix>ТД_</NamePrefix>")
        self.attach("extension", root, owner="main")
        enum = "Enum.ТД_ВидОперации"
        subsystem = "ТД_Прокат"
        path = "Subsystems/ТД_Прокат.xml"
        for address in (enum, "Subsystem." + subsystem):
            self.assertEqual(self.invoke("create_metadata", project, fqn=address)["origin"], "own")

        state = self.read(project, fqn=enum)
        self.assertFalse(state[1][subsystem]["direct"])
        self.assertEqual(self.members(subsystem, project), [])
        for include in (True, False, True):
            result = self.invoke(SET, project, **self.changes(state, (subsystem, include)))
            self.assertEqual(result["changedPaths"], [path])
            state = self.read(project, fqn=enum)
            self.assertIs(state[1][subsystem]["direct"], include)
            self.assertEqual(self.members(subsystem, project), [enum] if include else [])
            self.assertEqual(snapshot(main), original)

    @unittest.skipUnless(STDIO, "Direct opening uses the MCP SDK and stdio")
    def test_direct_open(self):
        root = self.folder / "Прямое открытие"
        fixture_configuration(root, {PARENT: [], CHILD: []}, {OBJECT})
        with self.stdio(root) as client:
            state = client.call(GET, fqn=OBJECT)
            rows = {row["name"]: row for row in state["subsystems"]}
            self.assertEqual(client.call(SET, **self.changes((state, rows), (CHILD, True)))["changedPaths"], [CHILD_PATH])
            self.assertTrue(client.call(GET, fqn=OBJECT)["subsystems"][1]["direct"])
        self.assertEqual(xml(root / CHILD_PATH)[0].findtext("Properties/Content/Item"), OBJECT)
        self.assertTrue(list(runtime(root).rglob("written.json")))
