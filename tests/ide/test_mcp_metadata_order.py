"""Reorder existing metadata through the IDE writer and, with the SDK installed, real MCP stdio."""

from contextlib import contextmanager
from pathlib import Path
import sys
import subprocess
import unittest
from uuid import uuid4
from xml.etree.ElementTree import tostring

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_forms import descriptor, write
from check_metadata_scenarios import APP, MCP
from metadata import xml
from test_mcp_extension import snapshot
from test_mcp_modules import McpArea, PURPOSE


TOOL = "reorder_enum_values"
COLUMN_TOOL = "reorder_tabular_section_columns"
ENUM = "ТД_ВидОперации"
FQN = "Enum." + ENUM
REL = "Enums/" + ENUM + ".xml"
MAIN, EXTENSION = "Учёт", "Прокат"
FIRST, SECOND, THIRD = "Поступление", "Выдача", "Возврат"
SDK = (APP.parents[2] / "node_modules/@modelcontextprotocol/server/package.json").is_file()


class McpMetadataOrder(McpArea):
    def setUp(self):
        super().setUp()
        self.client = None
        self.ids = {name: str(uuid4()) for name in (FIRST, SECOND, THIRD)}

    @contextmanager
    def stdio(self, *target):
        with subprocess.Popen(["node", APP / "mcp.mjs", *target], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, encoding="utf8") as process:
            try:
                yield MCP(process)
            finally:
                process.stdin.close()
                try:
                    self.assertEqual(process.wait(timeout=10), 0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise

    def call(self, *calls):
        if not SDK:
            return super().call(*calls)
        if self.client is None:
            self.client = self.enterContext(self.stdio(self.origin, self.key))
        replies = []
        for name, arguments in calls:
            self.assertIn(name, self.client.tools)
            reply = self.client.request("tools/call", dict(name=name, arguments=arguments))
            replies.append({"error": reply["content"][0]["text"]} if reply.get("isError")
                           else reply["structuredContent"])
        return replies

    def value_xml(self, name):
        return (f'<EnumValue uuid="{self.ids[name]}"><Properties><Name>{name}</Name>'
                f'<Synonym><v8:item><v8:lang>ru</v8:lang><v8:content>{name} товара</v8:content></v8:item>'
                f'<v8:item><v8:lang>en</v8:lang><v8:content>Value {name}</v8:content></v8:item></Synonym>'
                f'<Comment>Примечание к значению {name}</Comment></Properties></EnumValue>')

    def project(self, name, values=(), *, extension=False, register=True):
        root = self.folder / name
        properties = PURPOSE + "<NamePrefix>ТД_</NamePrefix>" if extension else ""
        write(root, "Configuration.xml", descriptor("Configuration", name, f"<Enum>{ENUM}</Enum>", properties))
        # Unrelated markup stays between the same slots after the move.
        separator = '\n<!-- Описание --><?fixture keep?><fixture:Note xmlns:fixture="urn:fixture"/>\n'
        children = separator.join(map(self.value_xml, values))
        write(root, REL, descriptor("Enum", ENUM, children))
        if register:
            if extension:
                self.attach("extension", root, owner="main")
            else:
                self.attach("configuration", root)
        return root

    def details(self, project, client=None, *, fqn=FQN):
        if client:
            result = client.call("get_metadata_details", projectName=project, objectFqns=[fqn])
        else:
            result = self.ask("get_metadata_details", project, objectFqns=[fqn])
        item, = result["objects"]
        return item

    def order(self, state):
        return [child["name"] for child in state["children"] if child["kind"] == "EnumValue"]

    def reorder(self, project, state, *values):
        return self.ask(TOOL, project, fqn=FQN, revision=state["orderRevision"], values=list(values))

    def expected_xml(self, raw, before, after):
        fragments = {name: self.value_xml(name).encode() for name in before}
        slots = [raw.index(fragments[name]) for name in before]
        for slot, old, new in reversed(list(zip(slots, before, after))):
            raw = raw[:slot] + fragments[new] + raw[slot + len(fragments[old]):]
        return raw

    def test_extension_swap_and_reopen(self):
        main = self.project(MAIN, [FIRST, THIRD])
        extension = self.project(EXTENSION, [FIRST, SECOND], extension=True)
        before_main, before_extension = snapshot(main), snapshot(extension)
        self.assertFalse(extension.is_relative_to(self.ws.runtime.parent.parent))
        guide, = self.call(("get_tool_guide", {"toolName": TOOL}))
        self.assertIn('"values":["Выдача","Поступление"]', guide["description"])
        self.assertEqual(set(guide["schema"]["required"]), {"projectName", "fqn", "revision", "values"})
        state = self.details(EXTENSION)
        self.assertEqual(self.order(state), [FIRST, SECOND])
        reply = self.reorder(EXTENSION, state, SECOND, FIRST)
        self.assertEqual(reply["order"], [SECOND, FIRST])
        if SDK:
            with self.stdio(self.origin, self.key) as reopened:
                fresh = self.details(EXTENSION, reopened)
        else:
            fresh = self.details(EXTENSION)
        self.assertEqual(self.order(fresh), [SECOND, FIRST])
        self.assertEqual(fresh["revision"], reply["revision"])
        self.assertEqual(fresh["orderRevision"], reply["orderRevision"])
        before_extension[REL] = self.expected_xml(before_extension[REL], [FIRST, SECOND], [SECOND, FIRST])
        self.assertEqual(snapshot(extension), before_extension)
        self.assertEqual(snapshot(main), before_main)

    def test_main_three_cycle_and_noop(self):
        main = self.project(MAIN, [FIRST, SECOND, THIRD])
        before = snapshot(main)
        state = self.details(MAIN)
        result = self.reorder(MAIN, state, THIRD, FIRST, SECOND)
        self.assertEqual(result["order"], [THIRD, FIRST, SECOND])
        state = self.details(MAIN)
        self.assertEqual(self.order(state), result["order"])
        before[REL] = self.expected_xml(before[REL], [FIRST, SECOND, THIRD], result["order"])
        self.assertEqual(snapshot(main), before)
        self.assertEqual(self.reorder(MAIN, state, *result["order"]), result)
        self.assertEqual(snapshot(main), before)

    def test_invalid_list_stale_revision_and_other_project(self):
        main = self.project(MAIN, [FIRST, SECOND, THIRD])
        extension = self.project(EXTENSION, [FIRST, SECOND, THIRD], extension=True)
        (extension / REL).write_bytes((main / REL).read_bytes())
        initial = self.details(MAIN)
        other = self.details(EXTENSION)
        self.assertEqual(initial["revision"], other["revision"])
        self.assertNotEqual(initial["orderRevision"], other["orderRevision"])
        before_main, before_extension = snapshot(main), snapshot(extension)
        for values, message in (([FIRST, SECOND, "Неизвестное"], "Неизвестное"),
                                ([FIRST, SECOND], THIRD), ([FIRST, FIRST, THIRD], "повторяется")):
            with self.subTest(values=values):
                self.assertIn(message, self.reorder(MAIN, initial, *values)["error"])
                self.assertEqual(snapshot(main), before_main)
        self.assertIn("orderRevision", self.reorder(EXTENSION, initial, THIRD, SECOND, FIRST)["error"])
        self.assertEqual(snapshot(extension), before_extension)
        self.assertEqual(snapshot(main), before_main)
        self.reorder(MAIN, initial, THIRD, FIRST, SECOND)
        before_main = snapshot(main)
        self.assertIn("orderRevision", self.reorder(MAIN, initial, SECOND, THIRD, FIRST)["error"])
        self.assertEqual(snapshot(main), before_main)

    def test_support_blocks_moved_value(self):
        main = self.project(MAIN, [FIRST, SECOND, THIRD])
        config = xml(main / "Configuration.xml")[0].get("uuid")
        locked = self.ids[SECOND]
        write(main, "Ext/ParentConfigurations.bin", f'{{6,0,1,{config},0,{config},"1.0","Vendor","Пример",2,'
              f'1,0,{config},{config},0,0,{locked},{locked},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')
        before = snapshot(main)
        state = self.details(MAIN)
        reason = self.reorder(MAIN, state, SECOND, FIRST, THIRD)["error"]
        self.assertIn("поддержки", reason)
        self.assertIn("Выберите", reason)
        self.assertEqual(snapshot(main), before)
        self.assertEqual(self.reorder(MAIN, state, THIRD, SECOND, FIRST)["order"], [THIRD, SECOND, FIRST])

    def test_editor_and_mcp_write_same_xml(self):
        main = self.project(MAIN, [FIRST, SECOND])
        extension = self.project(EXTENSION, [FIRST, SECOND], extension=True)
        (extension / REL).write_bytes((main / REL).read_bytes())
        self.assertEqual(self.reorder(EXTENSION, self.details(EXTENSION), SECOND, FIRST)["order"], [SECOND, FIRST])
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", REL)
            page.get_by_role("tab", name="Данные", exact=True).click()
            page.locator("#outline").get_by_text(SECOND, exact=True).click()
            page.locator("#moveUp").click()
            page.locator("#save").click()
            page.wait_for_function("!active.dirty && !active.saving")
        self.assertEqual((main / REL).read_bytes(), (extension / REL).read_bytes())

    def test_document_columns_in_extension(self):
        main = self.project(MAIN)
        extension = self.project(EXTENSION, extension=True)
        document = "Document.ТД_ОперацияПроката"
        path = "Documents/ТД_ОперацияПроката.xml"
        positions = document + ".TabularSection.Позиции"
        discounts = document + ".TabularSection.Скидки"
        price = positions + ".Attribute.Цена"
        operations = [dict(action="create", fqn=f) for f in (
            document, positions, positions + ".Attribute.Товар", positions + ".Attribute.Количество",
        )] + [dict(action="create", fqn=price, properties=[dict(name="Synonym", value="Цена проката"),
                                                           dict(name="Type", value="Number(15,2)")])]
        operations += [dict(action="create", fqn=f) for f in (discounts, discounts + ".Attribute.Процент")]
        created = self.ask("apply_metadata_changes", EXTENSION, operations=operations)
        self.assertNotIn("error", created)
        self.assertNotIn("error", self.ask("create_metadata", MAIN, fqn=document))

        guide, = self.call(("get_tool_guide", {"toolName": COLUMN_TOOL}))
        self.assertIn(positions, guide["description"])
        self.assertEqual(set(guide["schema"]["required"]), {"projectName", "fqn", "revision", "columns"})
        before_main, before_extension = snapshot(main), snapshot(extension)
        positions_state = self.details(EXTENSION, fqn=positions)
        discounts_state = self.details(EXTENSION, fqn=discounts)
        price_properties = self.details(EXTENSION, fqn=price)["properties"]
        self.assertEqual(price_properties["Synonym"], "Цена проката")
        self.assertEqual(positions_state["revision"], discounts_state["revision"])
        self.assertNotEqual(positions_state["orderRevision"], discounts_state["orderRevision"])
        self.assertEqual([n["name"] for n in positions_state["children"] if n["kind"] == "Attribute"],
                         ["Товар", "Количество", "Цена"])

        columns = ["Товар", "Цена", "Количество"]
        reorder = dict(fqn=positions, columns=columns)
        wrong_owner = self.ask(COLUMN_TOOL, EXTENSION, **reorder, revision=discounts_state["orderRevision"])
        self.assertIn("orderRevision", wrong_owner["error"])
        foreign_column = self.ask(COLUMN_TOOL, EXTENSION, fqn=positions, columns=["Товар", "Цена", "Процент"],
                                  revision=positions_state["orderRevision"])
        self.assertIn("Процент", foreign_column["error"])
        self.assertEqual(snapshot(extension), before_extension)

        saved = self.ask(COLUMN_TOOL, EXTENSION, **reorder, revision=positions_state["orderRevision"])
        self.assertEqual(saved["order"], columns)
        if SDK:
            with self.stdio(self.origin, self.key) as reopened:
                fresh = self.details(EXTENSION, reopened, fqn=positions)
        else:
            fresh = self.details(EXTENSION, fqn=positions)
        self.assertEqual([n["name"] for n in fresh["children"] if n["kind"] == "Attribute"], columns)
        self.assertEqual(fresh["orderRevision"], saved["orderRevision"])
        self.assertEqual(self.details(EXTENSION, fqn=price)["properties"], price_properties)

        expected = xml(before_extension[path])[0]
        wanted = expected.find("ChildObjects/TabularSection/ChildObjects")
        self.assertEqual([node.findtext("Properties/Name") for node in wanted], ["Товар", "Количество", "Цена"])
        tails = [node.tail for node in wanted]
        wanted[:] = [wanted[0], wanted[2], wanted[1]]
        for node, tail in zip(wanted, tails):
            node.tail = tail
        self.assertEqual(wanted[1].findtext("Properties/Type/NumberQualifiers/FractionDigits"), "2")
        self.assertEqual(tostring(xml(extension / path)[0]), tostring(expected))
        current = snapshot(extension)
        before_extension[path] = current[path]
        self.assertEqual(current, before_extension)
        self.assertEqual(snapshot(main), before_main)
        stale = self.ask(COLUMN_TOOL, EXTENSION, **reorder, revision=positions_state["orderRevision"])
        self.assertIn("orderRevision", stale["error"])
        self.assertEqual(snapshot(extension), current)

    @unittest.skipUnless(SDK, "Direct MCP stdio needs the desktop MCP SDK")
    def test_direct_open(self):
        root = self.project(MAIN, [FIRST, SECOND], register=False)
        original = (root / REL).read_bytes()
        with self.stdio(root) as client:
            state = self.details(MAIN, client)
            client.call(TOOL, fqn=FQN, revision=state["orderRevision"], values=[SECOND, FIRST])
        with self.stdio(root) as client:
            self.assertEqual(self.order(self.details(MAIN, client)), [SECOND, FIRST])
        self.assertEqual((root / REL).read_bytes(), self.expected_xml(original, [FIRST, SECOND], [SECOND, FIRST]))
        self.assertTrue((root / ".metadata/BetterTools").is_dir())
        self.assertFalse((root / ".build/BetterTools").exists())
