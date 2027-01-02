"""Configuration report defaults and variant parameters through the stdio tools."""

from hashlib import sha256
import unittest
from uuid import UUID

from test_mcp_modules import McpArea, PURPOSE
from test_mcp_extension import configuration, snapshot, support
from test_mcp_attribute_rename import client
from test_mcp_external_report_dcs import STDIO
from metadata import xml


REPORT = "Report.Продажи"
SCHEMA = REPORT + ".Template.Схема"
MAIN = "MainDataCompositionSchema"
FILE = "Reports/Продажи.xml"
DCS = [dict(name="TemplateType", value="DataCompositionSchema")]
LIST = "variant:0/s|dataParameters"


def template(fqn=SCHEMA, **args):
    return dict(fqn=fqn, properties=DCS, **args)


def assign(value, fqn=REPORT, **args):
    return dict(fqn=fqn, properties=[dict(name=MAIN, value=value)], **args)


@unittest.skipUnless(STDIO, "The stdio tests need the desktop MCP SDK")
class ReportDcs(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "Учёт"
        configuration(self.root, self.root.name)
        self.attach("configuration", self.root)
        self.ext = self.folder / "Дополнение"
        configuration(self.ext, self.ext.name, PURPOSE + "<NamePrefix>Расш_</NamePrefix>")
        self.attach("extension", self.ext, owner="main")
        self.mcp = self.enterContext(client(self.origin, self.key))
        self.call_tool = self.mcp.call
        self.call_tool("create_metadata", fqn=REPORT)
        self.report = self.root / FILE

    def refused(self, tool, reason, **args):
        before = snapshot(self.root), snapshot(self.ext)
        result = self.mcp.request("tools/call", dict(name=tool, arguments=dict(projectName=self.root.name) | args))
        self.assertTrue(result.get("isError"), result)
        message = result["content"][0]["text"]
        self.assertIn(reason, message)
        self.assertEqual((snapshot(self.root), snapshot(self.ext)), before)
        return message

    def main(self, path=None):
        props = xml(path or self.report)[0].find("Properties")
        self.assertEqual(len(props.findall(MAIN)), 1)
        return props.findtext(MAIN)

    def test_modify_sparse_report_and_revisions(self):
        created = self.call_tool("create_metadata", **template())
        self.assertIn("Основная схема не задана", created["hint"])
        self.assertIn(SCHEMA, created["hint"])
        self.assertEqual(self.main(), "")
        self.report.write_bytes(self.report.read_bytes().replace(b"<MainDataCompositionSchema/>", b""))
        self.assertIsNone(xml(self.report)[0].find("Properties/" + MAIN))
        change = assign(SCHEMA)
        change["properties"].append(dict(name="Comment", value="Вместе со схемой"))
        saved = self.call_tool("modify_metadata", **change)
        self.assertEqual(saved["revision"], sha256(self.report.read_bytes()).hexdigest())
        self.assertEqual(self.main(), SCHEMA)
        props = xml(self.report)[0].find("Properties")
        tags = [p.tag for p in props]
        self.assertEqual(tags[tags.index(MAIN)-1:tags.index(MAIN)+2], ["AuxiliaryForm", MAIN, "DefaultSettingsForm"])
        self.assertEqual(props.findtext("Comment"), "Вместе со схемой")
        details, = self.call_tool("get_metadata_details", objectFqns=[REPORT])["objects"]
        self.assertEqual(details["properties"][MAIN], SCHEMA)
        other = SCHEMA + "2"
        second = self.call_tool("create_metadata", **template(other))
        self.assertNotIn("hint", second)
        self.assertEqual(self.main(), SCHEMA)
        self.refused("modify_metadata", "измен", **assign(other, revision=saved["revision"]))
        self.call_tool("modify_metadata", **assign(other, revision=second["ownerRevision"]))
        self.assertEqual(self.main(), other)
        self.call_tool("modify_metadata", **assign(""))
        self.assertEqual(self.main(), "")

    def test_wrong_report_wrong_type_and_support(self):
        other = "Report.Закупки"
        foreign = other + ".Template.Схема"
        sheet = REPORT + ".Template.Печать"
        self.call_tool("create_metadata", fqn=other)
        self.call_tool("create_metadata", **template(foreign, setAsDefault=True))
        self.call_tool("create_metadata", **template("CommonTemplate.Схема"))
        self.call_tool("create_metadata", fqn=sheet)
        self.refused("modify_metadata", "Подходящие макеты: нет", **assign(foreign))
        saved = self.call_tool("create_metadata", **template(setAsDefault=True))
        self.assertEqual(self.main(), SCHEMA)
        self.assertEqual(saved["ownerRevision"], sha256(self.report.read_bytes()).hexdigest())
        for bad in (foreign, sheet, "CommonTemplate.Схема", SCHEMA + "Нет", [SCHEMA], False):
            with self.subTest(bad=bad):
                message = self.refused("modify_metadata", SCHEMA, **assign(bad))
                self.assertNotIn(sheet, message)
                self.assertNotIn(foreign, message)
        self.refused("apply_metadata_changes", SCHEMA, operations=[
            template(SCHEMA + "2", action="create"), assign(sheet, action="modify")])
        self.refused("create_metadata", SCHEMA, fqn=sheet + "2", setAsDefault=True,
                     properties=[dict(name="TemplateType", value="SpreadsheetDocument")])
        self.refused("create_metadata", "изменилась", **template(SCHEMA + "2", revision="stale", setAsDefault=True))
        support(self.root, FILE, 0)
        self.refused("modify_metadata", "Выберите", **assign(""))
        self.refused("create_metadata", "Выберите", **template(SCHEMA + "2", setAsDefault=True))

    def test_schema_errors_before_first_write(self):
        self.call_tool("create_metadata", **template())
        first = dict(action="create", fqn="Report.Другой")
        report = "Report.Нет"
        change = assign(report + ".Template.Схема", report)
        message = self.refused("apply_metadata_changes", "Операция 2", operations=[
            first, dict(change, action="modify")])
        self.assertIn(report, message)
        self.assertIn("get_metadata_objects", message)
        message = self.refused("apply_metadata_changes", "Операция 2", operations=[
            first, dict(action="modify", fqn=SCHEMA, setAsDefault=True)])
        for part in (SCHEMA, "modify_metadata", MAIN):
            self.assertIn(part, message)
        for message in (
            self.refused("create_metadata", MAIN, **change),
            self.refused("apply_metadata_changes", "Операция 2", operations=[first, dict(change, action="create")]),
        ):
            for part in (report, MAIN, "макет СКД", "setAsDefault=true"):
                self.assertIn(part, message)

    def test_batch_and_warning(self):
        def findings():
            result = self.call_tool("check_object", fqn=REPORT)
            return [row for row in result["findings"] if row["code"] == "missing-main-dcs"]

        self.assertEqual(findings(), [])
        call = self.call_tool
        batch = call("apply_metadata_changes", operations=[template(action="create"), assign(SCHEMA, action="modify")])
        self.assertNotIn("hint", batch["completed"][0])
        self.assertEqual(self.main(), SCHEMA)
        self.assertEqual(findings(), [])
        call("apply_metadata_changes", operations=[template(SCHEMA + "2", action="create", setAsDefault=True)])
        self.assertEqual(self.main(), SCHEMA + "2")
        call("apply_metadata_changes", operations=[assign(SCHEMA, action="modify")])
        self.assertEqual(self.main(), SCHEMA)
        call("apply_metadata_changes", operations=[assign("", action="modify")])
        self.assertEqual(self.main(), "")
        warning, = findings()
        self.assertEqual((warning["severity"], warning["path"]), ("warning", FILE))
        self.assertIn(SCHEMA, warning["message"])
        call("create_metadata", fqn=REPORT + ".Form.Карточка", formType="OBJECT", setAsDefault=True)
        self.assertEqual(findings(), [])

    def test_warning_pagination_and_broken_report(self):
        self.call_tool("create_metadata", **template())
        self.call_tool("create_metadata", **template(SCHEMA + "2"))
        self.report.write_bytes(self.report.read_bytes().replace(b"</ChildObjects>", b"<Form>Missing</Form></ChildObjects>"))
        first = self.call_tool("check_object", fqn=REPORT, limit=1)
        self.assertEqual(first["nextOffset"], 1)
        self.assertEqual(first["findings"][0]["code"], "missing-file")
        last = self.call_tool("check_object", fqn=REPORT, offset=first["total"] - 1, limit=1)
        self.assertIsNone(last["nextOffset"])
        self.assertEqual(last["findings"][0]["code"], "missing-main-dcs")
        self.report.write_bytes(b"<broken")
        broken = self.call_tool("check_object", fqn=REPORT)
        self.assertEqual(broken["findings"][0]["code"], "xml")

    def test_extension_prefix_and_borrowed_owner(self):
        self.call_tool("create_metadata", **template(setAsDefault=True))
        before = snapshot(self.root)
        ext = self.ext.name
        local = REPORT.replace("Продажи", "Остатки")
        own = local + ".Template.Схема"
        result = self.call_tool("apply_metadata_changes", projectName=ext, operations=[
            dict(action="create", fqn=local), template(own, action="create"), assign(own, local, action="modify")])
        name = "Report.Расш_Остатки"
        path = self.ext / "Reports/Расш_Остатки.xml"
        self.assertEqual(result["completed"][-1]["fqn"], name)
        self.assertEqual(self.main(path), name + ".Template.Схема")
        self.call_tool("modify_metadata", projectName=ext, **assign("", name))
        self.assertEqual(self.main(path), "")
        self.call_tool("create_metadata", projectName=ext, **template(name + ".Template.Другая", setAsDefault=True))
        self.assertEqual(self.main(path), name + ".Template.Другая")
        self.call_tool("borrow_metadata", projectName=ext, fqn=REPORT)
        self.refused("modify_metadata", "заимствованного", projectName=ext, **assign(SCHEMA))
        self.refused("create_metadata", "заимствованного", projectName=ext, **template(SCHEMA + "2", setAsDefault=True))
        self.refused("apply_metadata_changes", "заимствованного", projectName=ext, operations=[
            template(SCHEMA + "2", action="create"), assign(SCHEMA + "2", action="modify")])
        self.assertEqual(snapshot(self.root), before)

    def test_direct_open_main_query_warning(self):
        root = self.folder / "Прямое"
        configuration(root, root.name)
        with client(root) as direct:
            for tool in ("edit_dcs", "check_object"):
                self.assertIn("dcs-autofill", direct.call("get_tool_guide", toolName=tool)["description"])
            direct.call("create_metadata", fqn=REPORT)
            direct.call("create_metadata", **template(setAsDefault=True))
            revision = direct.call("read_dcs", fqn=SCHEMA)["revision"]
            target = "set:НаборДанных1"
            saved = direct.call("edit_dcs", fqn=SCHEMA, revision=revision, operations=[
                dict(op="set", id=target, prop="autoFillFields", value=False),
                dict(op="add", id=target, what="field", value=dict(dataPath="Значение", field="Значение"))])
            warning, = saved["warnings"]
            result = direct.call("check_object", fqn=REPORT)
            finding, = [f for f in result["findings"] if f["code"] == "dcs-autofill"]
            self.assertEqual((finding["id"], finding["message"]), (target, warning["message"]))
            self.assertNotIn("missing-main-dcs", [f["code"] for f in result["findings"]])

    def test_direct_open_variant(self):
        root = self.folder / "Прямое"
        configuration(root, root.name)
        with client(root) as direct:
            for tool, text in (("modify_metadata", MAIN), ("apply_metadata_changes", MAIN),
                               ("create_metadata", "TemplateType=DataCompositionSchema"), ("edit_dcs", LIST),
                               ("read_dcs", LIST), ("check_object", "missing-main-dcs")):
                self.assertIn(text, direct.call("get_tool_guide", toolName=tool)["description"])
            direct.call("create_metadata", fqn=REPORT)
            direct.call("create_metadata", **template(setAsDefault=True))
            self.assertEqual(self.main(root / FILE), SCHEMA)
            revision = direct.call("read_dcs", fqn=SCHEMA)["revision"]
            value = dict(type="xs:dateTime", value="2026-12-31T00:00:00")
            operation = dict(op="add", what="param", id=LIST, value=dict(
                parameter="Дата", value=value, use=False, userSetting=dict(include=True, viewMode="Normal")))
            saved = direct.call("edit_dcs", fqn=SCHEMA, revision=revision, operations=[
                dict(op="add", what="param", value=dict(name="Дата", type="Дата")), operation])
            self.assertEqual(saved["ids"][-1], LIST + ":0")
        with client(root) as direct:
            row = direct.call("read_dcs", fqn=SCHEMA, id=LIST + ":0")
            self.assertEqual(row["revision"], saved["revision"])
            self.assertEqual(row["props"]["value"], value)
            self.assertFalse(row["props"]["use"])
            self.assertTrue(row["props"]["userSetting"]["include"])
            self.assertEqual(row["props"]["userSetting"]["viewMode"], "Normal")
            direct.call("modify_metadata", **assign(""))
            self.assertEqual(self.main(root / FILE), "")
        item = xml(root / "Reports/Продажи/Templates/Схема/Ext/Template.xml").find("settingsVariant/settings/dataParameters/item")
        self.assertEqual([c.tag for c in item], ["use", "parameter", "value", "viewMode", "userSettingID"])
        self.assertEqual(item.findtext("parameter"), "Дата")
        self.assertEqual(UUID(item.findtext("userSettingID")).version, 4)
