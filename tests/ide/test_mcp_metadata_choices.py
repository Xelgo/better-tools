"""MCP checks the choice fields of the entire batch before writing its first object."""

import subprocess
import unittest
from unittest.mock import patch

from test_mcp_extension import configuration, snapshot
from test_mcp_modules import McpArea, PURPOSE
from check_metadata_scenarios import APP, MCP
from metadata import xml
import xml_schema


REGISTER = "AccumulationRegister.ПродажиТоваров"


def operation(fqn, name, value, action="create"):
    return dict(action=action, fqn=fqn, properties=[dict(name=name, value=value)])


class MetadataChoices(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "Учёт"
        configuration(self.root, self.root.name)
        self.attach("configuration", self.root)

    def batch(self, *steps):
        return self.ask("apply_metadata_changes", self.root.name, operations=steps)

    def test_invalid_seventh_choice_leaves_no_files_then_turnovers_are_saved(self):
        before = snapshot(self.root)
        steps = [dict(action="create", fqn=f"Catalog.Справочник{i}") for i in range(6)]
        register = operation(REGISTER, "RegisterType", "Turnover")
        register["properties"].append(dict(name="Synonym", value="Продажи товаров"))
        steps.extend([register, dict(action="create", fqn="Document.Продажа")])
        error = self.batch(*steps)["error"]
        self.assertEqual(before, snapshot(self.root))
        for part in ("Операция 7", REGISTER, "RegisterType", "Вид регистра", '"Turnover"',
                     "Balance — Остатки", "Turnovers — Обороты", "Выполнено: 0"):
            self.assertIn(part, error)
        register["properties"][0]["value"] = "Turnovers"
        saved = self.batch(*steps)["completed"][6]
        self.assertEqual(saved["properties"], [dict(name="RegisterType", value="Turnovers", display="Обороты")])
        self.assertEqual(xml(self.root / saved["path"])[0].findtext("Properties/RegisterType"), "Turnovers")
        details, = self.ask("get_metadata_details", self.root.name, objectFqns=[REGISTER])["objects"]
        self.assertEqual(details["properties"]["RegisterType"], "Turnovers")

    @unittest.skipUnless((APP.parents[2] / "node_modules/@modelcontextprotocol/server").is_dir(), "real MCP SDK")
    def test_partial_failure_resume_and_replay(self):
        process = self.enterContext(subprocess.Popen(
            ["node", APP / "mcp.mjs", self.origin, self.key], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, encoding="utf-8",
        ))
        self.addCleanup(process.wait, timeout=10)
        self.addCleanup(process.stdin.close)
        client = MCP(process)
        tool = "apply_metadata_changes"

        def send(**args):
            return client.request("tools/call", dict(name=tool, arguments=dict(projectName=self.root.name, **args)))

        for prefix in ("Повтор", "Конфликт"):
            steps = [dict(action="create", fqn=f"Catalog.{prefix}{i}") for i in range(1, 10)]
            valid = steps[6]
            steps[6] = dict(valid, revision="stale")
            original = send(operations=steps, requestId=prefix)
            self.assertTrue(original["isError"])
            failed = original["structuredContent"]
            self.assertEqual(failed["failure"]["step"], 7)
            self.assertEqual(failed["notStarted"], {"first": 8, "last": 9})
            self.assertEqual(len(failed["completed"]), 6)
            self.assertEqual(send(operations=steps, requestId=prefix), original)
            correction = dict(operations=[valid], resumeToken=failed["resumeToken"])
            if prefix == "Конфликт":
                file = self.root / failed["completed"][1]["path"]
                file.write_bytes(file.read_bytes() + b"\n")
                error = send(**correction)
                self.assertTrue(error["isError"])
                self.assertIn("шага 2", error["content"][0]["text"])
                self.assertFalse((self.root / "Catalogs/Конфликт7.xml").exists())
                continue
            answer = send(**correction)
            self.assertFalse(answer.get("isError"), answer)
            completed = answer["structuredContent"]["completed"]
            self.assertEqual(len(completed), 9)
            self.assertEqual(completed[:6], failed["completed"])
            self.assertEqual(send(**correction), answer)

    def test_modify_is_checked_even_when_create_precedes_it(self):
        before = snapshot(self.root)
        error = self.batch(operation(REGISTER, "RegisterType", "Balance"),
                           operation(REGISTER, "registertype", "TurnoverRegister", "modify"))["error"]
        self.assertIn("Операция 2", error)
        self.assertIn("TurnoverRegister", error)
        self.assertEqual(before, snapshot(self.root))

    def test_schema_without_turnovers_is_explicit(self):
        with patch.dict(xml_schema._OBJECT_CHOICES, RegisterType="Balance"):
            error = self.batch(operation(REGISTER, "RegisterType", "Turnovers"))["error"]
        self.assertIn("«Обороты» не поддерживаются", error)
        self.assertNotIn("Turnovers — Обороты", error)
        self.assertIn("Balance — Остатки", error)

    def test_extension_uses_choices_for_the_nested_kind(self):
        root = self.folder / "Дополнение"
        configuration(root, root.name, PURPOSE + "<NamePrefix>Расш_</NamePrefix>")
        self.attach("extension", root, owner="main")
        steps = [dict(action="create", fqn="Catalog.Товары"),
                 operation("Catalog.Товары.Attribute.КодПоставщика", "CreateOnInput", "Auto"),
                 operation("Catalog.Товары", "CreateOnInput", "Auto", "modify")]
        before = snapshot(root)
        error = self.ask("apply_metadata_changes", root.name, operations=steps)["error"]
        self.assertIn("Операция 3", error)
        self.assertIn("CreateOnInput", error)
        self.assertEqual(snapshot(root), before)


if __name__ == "__main__":
    unittest.main()
