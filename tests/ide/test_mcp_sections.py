"""MCP tools by sections: the catalogue, and the tools that the person has turned off."""

import json
import shutil
import subprocess
import unittest
from unittest.mock import patch

from test_mcp_debug import ZOD
from test_mcp_modules import McpArea
import app
import workspace_mcp
from workspace_mcp import settings_db

CATALOGUE = json.loads((app.WEB.parent / "mcp_tools.json").read_text("utf-8"))
ALWAYS = {"get_current_workspace", "list_projects", "get_tool_guide", "get_server_status"}
# The tools without the mark "изменяет". A new tool gets into this list only by a decision.
READING = set("""
    list_workspaces refresh_workspace open_in_editor get_extension_properties get_external_build_status
    get_metadata_catalog get_metadata_objects get_metadata_details get_configuration_properties
    review_object_removal review_attribute_removal review_attribute_rename get_common_picture
    list_modules get_module_structure search_methods read_methods read_module_source
    search_in_code find_definition find_usages get_syntax_help
    get_project_problems check_module check_object validate_configuration get_configuration_validation
    get_form_layout_snapshot read_dcs read_sheet_template get_role_rights list_subsystems get_subsystem_memberships
    get_infobase_import get_database_update get_database_difference get_configuration_dump
""".split())
# The names that mcp.mjs registers, each with its readOnlyHint.
NAMES = """import { registerHooks } from "node:module";
const [reader, , , , zod] = process.argv.slice(1);
const tools = [];
globalThis.register = (name, readOnly) => tools.push([name, readOnly]);
const stub = "data:text/javascript," + encodeURIComponent(
  "export class McpServer { registerTool(name, { annotations }) { register(name, annotations?.readOnlyHint === true); }"
  + " connect() {} } export class StdioServerTransport {}");
registerHooks({ resolve(name, context, next) {
  if (name.startsWith("@modelcontextprotocol/")) return { url: stub, shortCircuit: true };
  return next(name, name === "zod" ? { ...context, parentURL: zod } : context);
} });
await import(new URL("mcp.mjs", reader));
console.log(JSON.stringify(tools));"""


@unittest.skipUnless(shutil.which("node") and ZOD.is_file(), "The MCP adapter needs Node.js and the packages of ci")
class McpSections(McpArea):
    def registered(self, mode=""):
        result = subprocess.run(
            ["node", "--input-type=module", "-e", NAMES, (app.WEB.parent / "mcpReader.mjs").as_uri(), self.origin,
             self.key, mode, ZOD.as_uri()], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def names(self, mode=""):
        return [name for name, _ in self.registered(mode)]

    def turn_off(self, *names, key=None):
        with settings_db(self.ws.home) as db:
            db.executemany("INSERT INTO mcp_permissions VALUES (?, ?, 0)",
                           [(key or self.key, "tool:" + name) for name in names])

    def test_catalogue_is_every_registered_tool(self):
        tools = self.registered()
        sections = CATALOGUE["sections"]
        listed = [row for section in sections for row in section["tools"]]
        self.assertEqual(sorted(CATALOGUE["always"] + [row["name"] for row in listed]),
                         sorted(name for name, _ in tools))
        self.assertEqual(set(CATALOGUE["always"]), ALWAYS)
        read_only = {name for name, hint in tools if hint}
        self.assertEqual([row["name"] for row in listed if row["name"] in read_only and row.get("changes")], [])
        self.assertEqual({row["name"] for row in listed if not row.get("changes")}, READING)
        # The dialog looks for "needs" inside one section, and one step of them is all that is followed.
        for section in sections:
            rows = {row["name"]: row for row in section["tools"]}
            for row in rows.values():
                for name in row.get("needs", ()):
                    self.assertIn(name, rows, row["name"])
                    self.assertLessEqual(set(rows[name].get("needs", ())), set(row["needs"]), name)
                    # With every marked tool turned off, no marked one stays because of another tool.
                    if rows[name].get("changes"):
                        self.assertTrue(row.get("changes"), name)
        for item in sections + listed:
            self.assertTrue(item["title"].strip() and item["en"].strip(), item)
        self.assertEqual(sorted(s["permission"] for s in sections if "permission" in s),
                         ["debugStart", "terminateSessions"])

    def test_a_tool_turned_off_is_absent_in_every_mode(self):
        modes = ("", "--proxy-full", "--proxy-metadata")
        before = {mode: self.names(mode) for mode in modes}
        off = ["write_module_source", "get_metadata_objects", "debug_breakpoints", "add_form_element", "update_database"]
        self.turn_off(*off, "get_server_status", "list_projects", "a_later_tool")
        self.turn_off("search_in_code", key="other")
        for mode in modes:
            self.assertEqual(self.names(mode), [name for name in before[mode] if name not in off], mode)
        status, guide = self.call(("get_server_status", {}), ("get_tool_guide", dict(toolName="debug_breakpoints")))
        self.assertEqual(sorted(status["disabledTools"]), sorted(off))
        self.assertIn("Инструменты MCP", status["toolsNotice"])
        self.assertFalse(set(off) & set(status["tools"]))
        self.assertIn("get_server_status", guide["error"])

    def test_a_started_operation_keeps_the_tools_that_finish_it(self):
        starting = ["validate_configuration", "import_infobase", "update_database", "dump_configuration",
                    "debug_start", "debug_control"]
        finishing = ["get_configuration_validation", "get_infobase_import", "get_database_update",
                     "resolve_database_update", "get_configuration_dump", "debug_read", "debug_stop"]
        everything = self.names()
        self.turn_off(*finishing)
        self.assertEqual(self.names(), everything)
        status, = self.call(("get_server_status", {}))
        self.assertNotIn("disabledTools", status)
        self.turn_off(*starting)
        self.assertEqual(self.names(), [name for name in everything if name not in starting + finishing])

    def test_a_service_older_than_the_choice_offers_every_tool(self):
        everything = self.names()
        self.turn_off("write_module_source")
        api = app.Handler.api

        def older(handler, path, rel):
            return api(handler, "/api/unknown" if path == "/api/mcp-tools" else path, rel)

        with patch.object(app.Handler, "api", older):
            self.assertEqual(self.names(), everything)
            status, = self.call(("get_server_status", {}))
        self.assertIn("не поддерживает список отключённых инструментов", status["toolsNotice"])
        self.assertNotIn("disabledTools", status)

    def test_an_unread_choice_leaves_only_the_permanent_tools(self):
        with patch.object(workspace_mcp, "disabled_tools", side_effect=ValueError("Настройки заняты.")):
            self.assertEqual(sorted(self.names()), sorted(ALWAYS))
            status, = self.call(("get_server_status", {}))
        self.assertIn("Настройки заняты.", status["toolsNotice"])
        self.assertNotIn("disabledTools", status)


if __name__ == "__main__":
    unittest.main()
