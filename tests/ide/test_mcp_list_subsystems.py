"""Read subsystem composition from the selected XML export through MCP."""

import json
from pathlib import Path
import sys
import subprocess
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_forms import descriptor, write
from test_mcp_modules import McpArea, PURPOSE
from test_mcp_debug import IDE

MAIN = "Конфигурация"
EXTENSION = "Прокат"
PARENT, CHILD, EMPTY = "ТД_Прокат", "ТД_Операции", "ТД_Пустая"
PARENT_XML = f"Subsystems/{PARENT}.xml"
CHILD_XML = f"Subsystems/{PARENT}/Subsystems/{CHILD}.xml"
TOOL = "list_subsystems"
SDK = IDE.parents[2] / "node_modules/@modelcontextprotocol/server/package.json"


def enum_paths(root, subsystem):
    refs = ElementTree.parse(root / subsystem).findall("Subsystem/Properties/Content/{xr}Item")
    return sorted(f"Enums/{ref.text.split('.')[1]}.xml" for ref in refs)


def snapshot(root, pattern="*"):
    return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob(pattern) if p.is_file()}


class McpListSubsystems(McpArea):
    def setUp(self):
        super().setUp()
        self.main, self.extension = (self.folder / name for name in (MAIN, EXTENSION))
        self.make_project(self.main, "ВидДокумента")
        self.make_project(self.extension, "ТД_ВидОперации", extension=True)
        main_id = self.attach("configuration", self.main)
        self.attach("extension", self.extension, owner=main_id)

    def make_project(self, root, enum, *, extension=False):
        config_children = f"<Subsystem>{PARENT}</Subsystem><Enum>{enum}</Enum>"
        properties = PURPOSE + "<NamePrefix>ТД_</NamePrefix>" if extension else ""
        write(root, "Configuration.xml", descriptor("Configuration", root.name, config_children, properties))
        write(root, f"Enums/{enum}.xml", descriptor("Enum", enum))
        content = f'<Content><xr:Item xsi:type="xr:MDObjectRef">Enum.{enum}</xr:Item></Content>'
        children = f"<Subsystem>{CHILD}</Subsystem><Subsystem>{EMPTY}</Subsystem>"
        write(root, PARENT_XML, descriptor("Subsystem", PARENT, children if extension else "",
                                           "" if extension else content))
        if extension:
            write(root, CHILD_XML, descriptor("Subsystem", CHILD, properties=content))
            empty_xml = f"Subsystems/{PARENT}/Subsystems/{EMPTY}.xml"
            write(root, empty_xml, descriptor("Subsystem", EMPTY, properties="<Content/>"))

    def extension_result(self):
        paths = enum_paths(self.extension, CHILD_XML)
        self.assertEqual(paths, ["Enums/ТД_ВидОперации.xml"])
        return {"subsystems": [dict(name=PARENT, paths=paths), dict(name=f"{PARENT}.{CHILD}", paths=paths),
                               dict(name=f"{PARENT}.{EMPTY}", paths=[])]}

    def check_workspace(self, call):
        before = {root: snapshot(root) for root in (self.main, self.extension)}
        revision = self.ws.state["revision"]
        main_before, extension, invalid, main_after, guide = call(
            (TOOL, {"projectName": MAIN}), (TOOL, {"projectName": EXTENSION}),
            (TOOL, {"projectName": "НетТакогоПроекта"}), (TOOL, {"projectName": MAIN}),
            ("get_tool_guide", {"toolName": TOOL}),
        )
        main = {"subsystems": [dict(name=PARENT, paths=enum_paths(self.main, PARENT_XML))]}
        self.assertEqual(main_before, main)
        self.assertEqual(extension, self.extension_result())
        self.assertEqual(main_after, main)
        self.assertIn("projectName", invalid["error"])
        self.assertEqual(guide["schema"]["required"], ["projectName"])
        self.assertEqual({root: snapshot(root) for root in before}, before)
        self.assertEqual(self.ws.state["revision"], revision)
        self.assertTrue((self.ws.runtime / "tmp").is_dir())
        self.assertFalse(any((root / ".metadata").exists() for root in before))

    def test_selected_project(self):
        self.check_workspace(self.call)

    def stdio(self, target, *calls):
        if not SDK.is_file():
            self.skipTest("Install the desktop MCP SDK to exercise the real stdio transport")
        requests = [
            {"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                         "clientInfo": {"name": "bt-subsystems-test", "version": "1"}}},
            {"method": "notifications/initialized"},
        ]
        requests.extend({"id": index, "method": "tools/call", "params": {"name": name, "arguments": args}}
                        for index, (name, args) in enumerate(calls, 1))
        result = subprocess.run(["node", str(IDE / "mcp.mjs"), *target],
                                input="".join(json.dumps(dict(jsonrpc="2.0", **r)) + "\n" for r in requests),
                                capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        replies = {row["id"]: row for row in map(json.loads, result.stdout.splitlines()) if "id" in row}
        self.assertEqual(set(replies), set(range(len(calls) + 1)), (replies, result.stderr))
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "better-tools-1c")
        answers = [replies[index]["result"] for index in range(1, len(calls) + 1)]
        return [{"error": answer["content"][0]["text"]} if answer.get("isError") else answer["structuredContent"]
                for answer in answers]

    def test_workspace_over_stdio(self):
        self.check_workspace(lambda *calls: self.stdio((self.origin, self.key), *calls))

    def test_direct_open_over_stdio(self):
        before = snapshot(self.extension, "*.xml")
        reply, = self.stdio((str(self.extension),), (TOOL, {"projectName": EXTENSION}))
        self.assertEqual(reply, self.extension_result())
        self.assertEqual(snapshot(self.extension, "*.xml"), before)
