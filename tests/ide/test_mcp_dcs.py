"""read_dcs and edit_dcs of the MCP adapter: every edit is compared with the whole file, byte for byte."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[2]
IDE = BASE / "ide/packages/desktop/one-c"
sys.path.insert(0, str(BASE / "tests"))
sys.path.insert(0, str(IDE))
import app
from check_forms import descriptor, write
from storage import root_key
from test_incoming_support import OBJ, rules

# The tools themselves need the SDK, which the CI does not install. The rest of the way is real.
REQUEST = """import { readFileSync } from "node:fs";
const { api } = await import(process.argv[1]);
const { editDcs, readDcs } = await import(new URL("mcpDcs.mjs", process.argv[1]));
const { checkObject } = await import(new URL("mcpCheck.mjs", process.argv[1]));
const answers = [];
for (const args of JSON.parse(readFileSync(process.argv[4], "utf8"))) {
  const { projectName, fqn, operations } = args;
  try {
    if (operations) args.revision ??= (await readDcs(api, { projectName, fqn })).revision;
    const call = args.check ? checkObject : operations ? editDcs : readDcs;
    delete args.check;
    answers.push(await call(api, args));
  } catch (error) {
    answers.push({ error: error.message });
  }
}
console.log(JSON.stringify(answers));"""
SCHEMA = "http://v8.1c.ru/8.1/data-composition-system/"
UNKNOWN = '<future kind="a>b" xmlns:n="urn:new">что-то   новое<n:x/></future>'
SUM = """
		<field xsi:type="DataSetFieldField">
			<dataPath>Сумма</dataPath>
			<field>Сумма</field>
		</field>"""
QUERY = """ВЫБРАТЬ П.Товар КАК Товар, П.Сумма КАК Сумма
ИЗ РегистрНакопления.Продажи КАК П
ГДЕ П.Сумма &gt; 0 И П.Дата &lt;= &amp;Период"""
CDATA = "ВЫБРАТЬ 1 КАК Товар ГДЕ 1 < 2 // &Период"
PERIOD = """
	<parameter>
		<name>Период</name>
		<valueType>
			<v8:Type>xs:dateTime</v8:Type>
			<v8:DateQualifiers>
				<v8:DateFractions>Date</v8:DateFractions>
			</v8:DateQualifiers>
		</valueType>
		<value xsi:type="xs:dateTime">0001-01-01T00:00:00</value>
		<useRestriction>false</useRestriction>
	</parameter>"""
INTERVAL = """
	<parameter>
		<name>Интервал</name>
		<valueType>
			<v8:Type>v8:StandardPeriod</v8:Type>
		</valueType>
		<value xsi:nil="true"/>
		<useRestriction>false</useRestriction>
	</parameter>"""
CALC = """
	<calculatedField>
		<dataPath>Доля</dataPath>
		<expression>Сумма / 100</expression>
	</calculatedField>"""
SELECTION = """
			<dcsset:selection>
				<dcsset:item xsi:type="dcsset:SelectedItemField">
					<dcsset:field>Товар</dcsset:field>
				</dcsset:item>
				<dcsset:item xsi:type="dcsset:SelectedItemAuto"/>
			</dcsset:selection>"""
ORDER = """
			<dcsset:order>
				<dcsset:item xsi:type="dcsset:OrderItemField">
					<dcsset:field>Товар</dcsset:field>
					<dcsset:orderType>Asc</dcsset:orderType>
				</dcsset:item>
			</dcsset:order>"""
TEXT = f"""<?xml version="1.0" encoding="UTF-8"?>
<DataCompositionSchema xmlns="{SCHEMA}schema" xmlns:dcscom="{SCHEMA}common" xmlns:dcscor="{SCHEMA}core" xmlns:dcsset="{SCHEMA}settings" xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:v8ui="http://v8.1c.ru/8.1/data/ui" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
	<!-- Не <dataSet>, а комментарий -->
	<dataSource>
		<name>ИсточникДанных1</name>
		<dataSourceType>Local</dataSourceType>
	</dataSource>
	<dataSet xsi:type="DataSetQuery">
		<name>Продажи</name>
		<field xsi:type="DataSetFieldField">
			<dataPath>Товар</dataPath>
			<field>Товар</field>
			<title xsi:type="v8:LocalStringType">
				<v8:item>
					<v8:lang>en</v8:lang>
					<v8:content>Goods</v8:content>
				</v8:item>
				<v8:item>
					<v8:lang>ru</v8:lang>
					<v8:content>Товар</v8:content>
				</v8:item>
			</title>
			<role>
				<dcscom:dimension>true</dcscom:dimension>
				<dcscom:novelty>1</dcscom:novelty>
			</role>
			{UNKNOWN}
		</field>{SUM}
		<dataSource>ИсточникДанных1</dataSource>
		<query>{QUERY}</query>
		{UNKNOWN}
	</dataSet>
	<dataSet xsi:type="DataSetUnion">
		<name>Все</name>
		<item xsi:type="DataSetQuery">
			<name>Часть</name>
			<dataSource>ИсточникДанных1</dataSource>
			<query><![CDATA[{CDATA}]]></query>
		</item>
	</dataSet>
	<dataSetLink>
		<sourceDataSet>Продажи</sourceDataSet>
		<destinationDataSet>Все</destinationDataSet>
		<sourceExpression>Товар</sourceExpression>
		<destinationExpression>Товар</destinationExpression>
	</dataSetLink>{CALC}
	<totalField>
		<dataPath>Сумма</dataPath>
		<expression>Сумма(Сумма)</expression>
	</totalField>{PERIOD}{INTERVAL}
	{UNKNOWN}
	<settingsVariant>
		<dcsset:name>Основной</dcsset:name>
		<dcsset:presentation xsi:type="xs:string">Основной</dcsset:presentation>
		<dcsset:settings xmlns:web="http://v8.1c.ru/8.1/data/ui/colors/web">{SELECTION}{ORDER}
			<dcsset:item xsi:type="dcsset:StructureItemGroup">
				<dcsset:selection>
					<dcsset:item xsi:type="dcsset:SelectedItemAuto"/>
				</dcsset:selection>
			</dcsset:item>
			<dcsset:novelty>да</dcsset:novelty>
		</dcsset:settings>
	</settingsVariant>
	<settingsVariant>
		<dcsset:name>Пустой</dcsset:name>
		<dcsset:settings xmlns:web="http://v8.1c.ru/8.1/data/ui/colors/web"/>
	</settingsVariant>
</DataCompositionSchema>"""
FQN = "Report.Продажи.Template.Схема"
FILE = "Reports/Продажи/Templates/Схема/Ext/Template.xml"
EXTENSION = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"


def date(day, time="00:00:00"):
    return dict(type="xs:dateTime", value=f"{day}T{time}")


def packed(text):
    return b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode()


@unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
class McpDcs(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.root = self.folder / "Проект"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Проект", "<Report>Продажи</Report>"))
        self.report(self.root / "Reports", "Report")
        self.file = self.root / FILE

    def report(self, folder, kind):
        write(folder, "Продажи.xml", descriptor(kind, "Продажи", "<Template>Схема</Template>"))
        own = descriptor("Template", "Схема", properties="<TemplateType>DataCompositionSchema</TemplateType>")
        write(folder, "Продажи/Templates/Схема.xml", re.sub(' uuid="[^"]*"', f' uuid="{OBJ}"', own, count=1))
        file = folder / "Продажи/Templates/Схема/Ext/Template.xml"
        file.parent.mkdir(parents=True)
        file.write_bytes(packed(TEXT))
        return file

    def serve(self):
        """The project lies outside the workspace."""
        area = self.folder / "Область"
        area.mkdir()
        self.ws = ws = app.Workspace(app.Dump(area))
        self.server = server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(ws.close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(area), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.attach("configuration", self.root)

    def attach(self, kind, path, **values):
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind=kind, path=str(path), **values))

    def ask(self, *calls):
        file = self.folder / "calls.json"
        file.write_text(json.dumps([dict(projectName="Проект", fqn=FQN) | call for call in calls]), "utf-8")
        result = subprocess.run(
            ["node", "--input-type=module", "-e", REQUEST, (IDE / "mcpReader.mjs").as_uri(),
             f"http://127.0.0.1:{self.server.server_port}", self.server.workspace_key, str(file)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def read(self, **call):
        answer, = self.ask(call)
        self.assertNotIn("error", answer)
        return answer

    def edit(self, *operations, **call):
        answer, = self.ask(dict(operations=operations, **call))
        self.assertNotIn("error", answer)
        self.assertEqual(answer["revision"], sha256(self.file.read_bytes()).hexdigest())
        return answer

    def refused(self, text, *operations, **call):
        raw = self.file.read_bytes()
        answer, = self.ask(dict(operations=operations, **call))
        self.assertRegex(answer.get("error", str(answer)), text)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_read(self):
        self.serve()
        whole, first, field, node, prop, group, unknown, other = self.ask(
            {}, dict(limit=2), dict(id="field:Продажи:Товар"), dict(id="variant:0/s"),
            dict(id="variant:0/s|order:0", prop="orderType"), dict(id="set:Все"), dict(id="set:Нет"),
            dict(fqn="Report.Продажи.Template.Нет"))
        ids = ["set:Продажи", "set:Все", "set:Все/Часть", "link:0", "calc:0", "total:0", "param:Период",
               "param:Интервал", "variant:0", "variant:0/s", "variant:0/s.0", "variant:1", "variant:1/s"]
        self.assertEqual([row["id"] for row in whole["items"]], ids)
        self.assertEqual((whole["revision"], whole["editable"], whole["total"], whole["nextOffset"]),
                         (sha256(packed(TEXT)).hexdigest(), True, len(ids), None))
        self.assertEqual((len(first["items"]), first["nextOffset"]), (2, 2))
        self.assertEqual((whole["items"][0]["fields"], whole["items"][0]["queryLength"]),
                         (2, len(QUERY) - len("&gt;&lt;&amp;") + 3))
        self.assertEqual((field["props"]["title"], field["props"]["role"]["dimension"], field["props"]["restrict.group"]),
                         ("Товар", True, False))
        self.assertNotIn("query", field["props"])
        self.assertEqual([row["id"] for row in node["items"]],
                         ["variant:0/s|selection:0", "variant:0/s|selection:1", "variant:0/s|order:0", "variant:0/s.0"])
        self.assertEqual((prop["text"], group["items"][0]["id"]), ("Asc", "set:Все/Часть"))
        self.assertIn("set:Нет", unknown["error"])
        self.assertIn("Макет не найден", other["error"])
        self.assertEqual(self.file.read_bytes(), packed(TEXT))

    def test_operations(self):
        """What is outside the changed place stays, with the comment, the unknown elements and the line ends."""
        self.serve()
        variant = "variant:0/s"
        cases = [
            (dict(op="set", id="set:Продажи", prop="query", value='ВЫБРАТЬ "<а>" КАК Товар,\n&Б КАК Сумма\n'),
             QUERY, 'ВЫБРАТЬ "&lt;а&gt;" КАК Товар,\n&amp;Б КАК Сумма\n'),
            (dict(op="set", id="set:Все/Часть", prop="query", value="ВЫБРАТЬ 2 КАК Товар"),
             f"<![CDATA[{CDATA}]]>", "ВЫБРАТЬ 2 КАК Товар"),
            (dict(op="set", id="field:Продажи:Товар", prop="title", value="Номенклатура"),
             "<v8:content>Товар<", "<v8:content>Номенклатура<"),
            (dict(op="set", id="field:Продажи:Сумма", prop="dataPath", value="Итог"),
             "<dataPath>Сумма</dataPath>\n\t\t\t<field>", "<dataPath>Итог</dataPath>\n\t\t\t<field>"),
            (dict(op="set", id="field:Продажи:Сумма", prop="restrict.condition", value=True),
             SUM, SUM.replace("\n\t\t</field>", """
			<useRestriction>
				<condition>true</condition>
			</useRestriction>
		</field>""")),
            (dict(op="set", id="field:Продажи:Сумма", prop="role", value=dict(periodNumber=1)),
             SUM, SUM.replace("\n\t\t</field>", """
			<role>
				<dcscom:periodNumber>1</dcscom:periodNumber>
				<dcscom:periodType>Main</dcscom:periodType>
			</role>
		</field>""")),
            (dict(op="add", what="field", id="set:Продажи", value=dict(dataPath="Цена")),
             SUM, SUM + SUM.replace("Сумма", "Цена")),
            (dict(op="remove", id="field:Продажи:Сумма"), SUM, ""),
            (dict(op="set", id="calc:0", prop="expression", value="Сумма < 5"),
             "Сумма / 100", "Сумма &lt; 5"),
            (dict(op="copy", id="calc:0"), CALC, CALC + CALC.replace("Доля", "Доля1")),
            (dict(op="set", id="total:0", prop="groups", value=["Товар"]),
             "Сумма(Сумма)</expression>", "Сумма(Сумма)</expression>\n\t\t<group>Товар</group>"),
            (dict(op="set", id="param:Период", prop="value", value=date("2026-12-31")),
             "0001-01-01T00:00:00", "2026-12-31T00:00:00"),
            (dict(op="move", id="param:Период", value="down"), PERIOD + INTERVAL, INTERVAL + PERIOD),
            (dict(op="add", what="param", value=dict(name="Склад", type="Строка(50)")), INTERVAL, INTERVAL + """
	<parameter>
		<name>Склад</name>
		<valueType>
			<v8:Type>xs:string</v8:Type>
			<v8:StringQualifiers>
				<v8:Length>50</v8:Length>
				<v8:AllowedLength>Variable</v8:AllowedLength>
			</v8:StringQualifiers>
		</valueType>
		<value xsi:nil="true"/>
		<useRestriction>false</useRestriction>
	</parameter>"""),
            (dict(op="set", id=variant + "|order:0", prop="orderType", value="Desc"), ">Asc<", ">Desc<"),
            (dict(op="add", what="filter", id=variant + "|filter",
                  value=dict(field="Сумма", comparisonType="Greater", value=100)), SELECTION, SELECTION + """
			<dcsset:filter>
				<dcsset:item xsi:type="dcsset:FilterItemComparison">
					<dcsset:left xsi:type="dcscor:Field">Сумма</dcsset:left>
					<dcsset:comparisonType>Greater</dcsset:comparisonType>
					<dcsset:right xsi:type="xs:decimal">100</dcsset:right>
				</dcsset:item>
			</dcsset:filter>"""),
            (dict(op="set", id=variant, prop="outputParameters", value=[dict(parameter="Заголовок", value="Отчёт")]),
             ORDER, ORDER + """
			<dcsset:outputParameters>
				<dcscor:item xsi:type="dcsset:SettingsParameterValue">
					<dcscor:parameter>Заголовок</dcscor:parameter>
					<dcscor:value xsi:type="v8:LocalStringType">
						<v8:item>
							<v8:lang>ru</v8:lang>
							<v8:content>Отчёт</v8:content>
						</v8:item>
					</dcscor:value>
				</dcscor:item>
			</dcsset:outputParameters>"""),
        ]
        for operation, old, new in cases:
            with self.subTest(op=operation["op"], id=operation.get("id"), prop=operation.get("prop")):
                self.assertEqual(TEXT.count(old), 1)
                self.file.write_bytes(packed(TEXT))
                self.assertTrue(self.edit(operation)["changed"])
                self.assertEqual(self.file.read_bytes().decode("utf-8-sig"), packed(TEXT.replace(old, new)).decode("utf-8-sig"))
                self.assertTrue(self.file.read_bytes().startswith(b"\xef\xbb\xbf<?xml"))

    def test_rename_set(self):
        self.serve()
        answer = self.edit(dict(op="set", id="set:Продажи", prop="name", value="Сбыт"),
                           dict(op="set", id="field:Сбыт:Сумма", prop="dataPath", value="Итог"))
        self.assertEqual(answer["ids"], ["set:Сбыт", "field:Сбыт:Итог"])
        self.assertEqual(answer["queries"], [dict(id="set:Сбыт", syntax="ok")])
        expected = TEXT.replace("<name>Продажи<", "<name>Сбыт<").replace("<sourceDataSet>Продажи<", "<sourceDataSet>Сбыт<")
        expected = expected.replace(SUM, SUM.replace("<dataPath>Сумма", "<dataPath>Итог"))
        self.assertEqual(self.file.read_bytes(), packed(expected))

    def test_rename_union(self):
        self.serve()
        self.edit(dict(op="set", id="set:Все/Часть", prop="query", value="ВЫБРАТЬ ("))
        answer = self.edit(dict(op="set", id="set:Все", prop="name", value="Итоги"))
        self.assertEqual([(q["id"], q["syntax"]) for q in answer["queries"]], [("set:Итоги/Часть", "error")])

    def test_settings(self):
        """Operations of one call see the result of the previous ones."""
        self.serve()
        node, empty = "variant:0/s", "variant:1/s"
        answer = self.edit(
            dict(op="add", what="group", id=empty, value=dict(field="Товар")),
            dict(op="add", what="appearance", id=node + "|appearance", value=dict(
                fields=["Сумма"], conditions=[dict(field="Сумма", comparisonType="Less", value=0)],
                appearance=[dict(parameter="ЦветТекста", value="web:Red")])),
            dict(op="set", id=node + "|appearance:0", prop="userSetting", value=dict(include=True)),
            dict(op="set", id=node + "|appearance:0", prop="conditions", value=[dict(field="Сумма", comparisonType="Less", value=5)]),
            dict(op="add", what="userField", id=node + "|userFields", value=dict(title="Наценка", detail="Сумма", total="Сумма(Сумма)")),
            dict(op="set", id=node + "|userFields:0", prop="detail", value="Сумма * 2"),
            dict(op="set", id="param:Интервал", prop="value", value=dict(type="v8:StandardPeriod", variant="LastMonth")),
            dict(op="add", what="set", value=dict(name="Склады", kind="object")),
            dict(op="set", id="set:Склады", prop="objectName", value="ТаблицаСкладов"))
        self.assertEqual(answer["ids"], [empty + ".0", node + "|appearance:0", node + "|appearance:0", node + "|appearance:0",
                                         node + "|userFields:0", node + "|userFields:0", "param:Интервал", "set:Склады", "set:Склады"])
        look, field, period, added, group = self.ask(*(dict(id=key) for key in (
            node + "|appearance:0", node + "|userFields:0", "param:Интервал", "set:Склады", empty + ".0")))
        self.assertEqual(look["props"]["conditions"], [dict(use=True, field="Сумма", comparisonType="Less", value=5)])
        self.assertEqual((look["props"]["fields"], look["props"]["appearance"][0]["value"]), ([dict(field="Сумма")], "web:Red"))
        self.assertTrue(look["props"]["userSetting"]["include"])
        self.assertEqual((field["props"]["detail"], field["props"]["total"]), ("Сумма * 2", "Сумма(Сумма)"))
        self.assertEqual(period["props"]["value"]["variant"], "LastMonth")
        self.assertEqual(added["props"]["objectName"], "ТаблицаСкладов")
        self.assertEqual(group["items"][0]["path"], "Товар")
        text = self.file.read_bytes().decode("utf-8-sig")
        self.assertEqual(text.count(UNKNOWN), TEXT.count(UNKNOWN))
        self.assertIn("<dcsset:novelty>да</dcsset:novelty>", text)
        self.assertNotRegex(text, r"[^\r]\n")

    def test_total_and_group_examples(self):
        self.put(SUM, SUM + SUM.replace("Сумма", "Количество"))
        self.serve()
        root = "variant:1/s"
        examples = {op["what"]: op for op in self.read(id=root, examples=True)["addExamples"]}
        result = self.edit(examples["total"], examples["group"])
        self.assertEqual(result["ids"], ["total:1", root + ".0"])
        total, group = self.ask(*(dict(id=key) for key in result["ids"]))
        self.assertEqual(total["item"]["dataPath"], "Количество")
        self.assertEqual(total["props"]["expression"], "Сумма(Количество)")
        self.assertEqual(group["items"][0]["path"], "Товар")

    def test_selection_example_for_wrong_parent_and_retry(self):
        self.serve()
        root = "variant:1/s"
        self.edit(dict(op="add", what="filter", id=root + "|filter", value=dict(field="Сумма", value=1)))
        previous = self.read(id=root + "|filter")
        for value in ("Сумма", dict(dataPath="Сумма", field="Сумма")):
            self.refused(r'variant:1/s\|selection.*"field"', dict(op="add", what="field", id=root, value=value))
        example = next(op for op in self.read(id=root, examples=True)["addExamples"] if op["what"] == "selection")
        self.assertEqual(example["id"], root + "|selection")
        example["value"]["field"] = "Сумма"
        added = self.edit(example)
        retry = self.edit(example)
        self.assertFalse(retry["changed"])
        self.assertEqual(retry["ids"], added["ids"])
        self.assertEqual([row["path"] for row in self.read(id=example["id"])["items"]], ["Сумма"])
        self.assertEqual(self.read(id=root + "|filter")["items"], previous["items"])

    def test_preview_autofill_without_writing(self):
        register = "ОстаткиПартий"
        members = "".join(f"<{kind}><Properties><Name>{name}</Name></Properties></{kind}>"
                          for kind, name in [("Dimension", "Товар"), ("Resource", "Количество")])
        write(self.root, "AccumulationRegisters/" + register + ".xml",
              descriptor("AccumulationRegister", register, members, "<RegisterType>Balance</RegisterType>"))
        self.serve()
        args = dict(id="set:Продажи", previewAutofill=True)
        query = ("ВЫБРАТЬ Ост.Товар КАК Товар, Ост.КоличествоОстаток КАК Количество "
                 "ИЗ РегистрНакопления.ОстаткиПартий.Остатки(&Дата, ) КАК Ост")
        before = self.file.read_bytes()
        preview = self.read(**args, query=query)
        self.assertTrue(preview["autoFillFields"])
        self.assertEqual(preview["stage"], "columnsRead")
        self.assertEqual(preview["columns"], ["Товар", "Количество"])
        self.assertEqual(preview["missing"], ["Количество"])
        self.assertEqual(preview["sources"][0]["alias"], "Ост")
        self.assertEqual(preview["model"]["state"], "directColumnsChecked")
        unknown = self.read(**args, query=query.replace("КоличествоОстаток", "НетПоля"))
        self.assertEqual(unknown["model"]["unknown"], ["Ост.НетПоля"])
        absent = self.read(**args, query=query.replace(register, "Другой"))
        self.assertEqual(absent["model"]["state"], "unavailable")
        self.assertEqual(self.read(**args, query="ВЫБРАТЬ (")["stage"], "parse")
        self.assertEqual(before, self.file.read_bytes())
        empty = TEXT[:TEXT.index("<field ")] + TEXT[TEXT.index("<dataSource>ИсточникДанных1"):]
        self.file.write_bytes(packed(empty))
        self.assertEqual(self.read(**args, query=query)["missing"], ["Товар", "Количество"])
        self.assertEqual(self.file.read_bytes(), packed(empty))
        self.file.write_bytes(packed(TEXT.replace("<query>", "<autoFillFields>false</autoFillFields><query>", 1)))
        self.assertEqual(self.read(**args)["stage"], "disabled")
        self.refused("отключено autoFillFields", dict(op="set", id=args["id"], prop="query", value=query),
                     dict(op="autofill", id=args["id"]))

    def test_autofill(self):
        self.serve()
        query = "ВЫБРАТЬ П.Товар, П.Сумма, П.Цена КАК Цена ИЗ РегистрНакопления.Продажи КАК П ГДЕ П.Склад = &Склад"
        answer = self.edit(dict(op="set", id="set:Продажи", prop="query", value=query), dict(op="autofill", id="set:Продажи"))
        self.assertEqual(answer["queries"], [dict(id="set:Продажи", syntax="ok")])
        self.assertEqual((answer["autofill"][0]["added"], answer["autofill"][0]["parameters"]), (["Цена"], ["Склад"]))
        self.assertIn("param:Склад", [row["id"] for row in self.read()["items"]])

    def test_autofill_parameter_visibility(self):
        self.serve()
        query = "ВЫБРАТЬ П.Товар, П.Сумма ИЗ РегистрНакопления.Продажи КАК П ГДЕ П.Склад = &Склад"
        target = "variant:0/s|dataParameters"
        add = dict(op="add", what="param", id=target,
                   value=dict(parameter="Склад", value=None, userSetting=dict(include=True)))
        answer = self.edit(dict(op="set", id="set:Продажи", prop="query", value=query),
                           dict(op="autofill", id="set:Продажи"), add)
        warning, = answer["warnings"]
        self.assertEqual(warning["operation"], 3)
        self.assertIn("Склад", warning["message"])
        self.assertIn("useRestriction=true", warning["message"])
        self.assertEqual(warning["fix"], dict(op="set", id="param:Склад", prop="useRestriction", value=False))
        self.assertTrue(self.read(id="param:Склад")["props"]["useRestriction"])
        self.assertTrue(self.read(id=target + ":0")["props"]["userSetting"]["include"])
        hidden = dict(add, id="variant:1/s|dataParameters", value=dict(parameter="Склад", value=None))
        self.assertNotIn("warnings", self.edit(hidden))
        self.edit(warning["fix"])
        self.assertFalse(self.read(id="param:Склад")["props"]["useRestriction"])
        self.assertTrue(self.read(id=target + ":0")["props"]["userSetting"]["include"])

    def test_nested_parameter_value_list(self):
        self.serve()
        nested = """
    <nestedSchema>
        <name>Детали</name>
        <schema>
            <parameter>
                <name>Период</name>
                <valueType><v8:Type>xs:boolean</v8:Type></valueType>
                <value xsi:nil="true"/>
                <useRestriction>true</useRestriction>
                <valueListAllowed>true</valueListAllowed>
            </parameter>
            <settingsVariant>
                <dcsset:name>Вариант</dcsset:name>
                <dcsset:settings/>
            </settingsVariant>
        </schema>
    </nestedSchema>"""
        self.put(INTERVAL, INTERVAL + nested)
        target = "variant:Детали/0/s|dataParameters"
        add = dict(op="add", what="param", id=target)
        self.refused("не подходит к типу Булево", dict(add, value=dict(parameter="Период", value=date("2026-12-31"))))
        values = [True, False]
        saved = self.edit(dict(add, value=dict(parameter="Период", value=values, userSetting=dict(include=True))))
        warning, = saved["warnings"]
        self.assertEqual(warning["fix"]["id"], "param:Детали/Период")
        self.edit(warning["fix"])
        self.assertFalse(self.read(id="param:Детали/Период")["props"]["useRestriction"])
        self.assertEqual(self.read(id=target + ":0")["props"]["value"], values)
        self.assertIn(packed(PERIOD)[3:], self.file.read_bytes())

    def test_long_query(self):
        self.serve()
        lines = "".join(f'\tТ.Поле{i} КАК Поле{i}, // "<{i}>" & 📦\n' for i in range(7000))
        query = f"\n\nВЫБРАТЬ\n{lines}\tТ.Ссылка КАК Ссылка\nИЗ Справочник.Товары КАК Т\n\n"
        size = len(query.encode("utf-16-le")) // 2
        self.assertGreater(size, 200 * 1024)
        answer = self.edit(dict(op="set", id="set:Продажи", prop="query", value=query))
        self.assertEqual(answer["queries"], [dict(id="set:Продажи", syntax="ok")])
        self.assertLess(len(json.dumps(answer)), 500)
        escaped = query.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.assertEqual(self.file.read_bytes(), packed(TEXT.replace(QUERY, escaped)))
        parts, offset = [], 0
        while offset is not None:
            page = self.read(id="set:Продажи", prop="query", offset=offset, limit=99991)
            self.assertEqual((page["length"], page["offset"]), (size, offset))
            parts.append(page["text"])
            offset = page["nextOffset"]
        self.assertGreater(len(parts), 2)
        self.assertEqual("".join(parts), query)
        self.assertEqual(self.read(id="set:Продажи")["props"]["query"], dict(length=size))
        # The text that was read can be written back without a change.
        self.assertFalse(self.edit(dict(op="set", id="set:Продажи", prop="query", value=query))["changed"])

    def test_cdata(self):
        self.serve()
        self.assertEqual(self.read(id="set:Все/Часть", prop="query")["text"], CDATA)

    def test_stale_revision(self):
        self.serve()
        change = dict(op="set", id="calc:0", prop="expression", value="1")
        revision = self.read()["revision"]
        self.file.write_bytes(packed(TEXT.replace("Сумма / 100", "Сумма / 200")))
        self.refused("изменена на диске", change, revision=revision)
        # The reader compares the revision once more under the lock of writers.
        with patch.object(app, "revision", side_effect=[self.read()["revision"], "другая"]):
            raw = self.file.read_bytes()
            answer, = self.ask(dict(operations=[change], revision=sha256(raw).hexdigest()))
        self.assertIn("изменён на диске", answer.get("error", str(answer)))
        self.assertEqual(self.file.read_bytes(), raw)

    def test_failed_write(self):
        self.serve()
        with patch.object(app.creation, "replace_checked", side_effect=OSError("Диск недоступен")):
            self.refused("Диск недоступен", dict(op="set", id="calc:0", prop="expression", value="1"))
        self.assertEqual([p.name for p in self.file.parent.iterdir()], ["Template.xml"])

    def test_refusals(self):
        self.serve()
        fine = dict(op="set", id="calc:0", prop="expression", value="1")
        for text, operation in [
            ("Операция 2 .*Нет элемента", dict(op="remove", id="field:Продажи:Нет")),
            ("нет изменяемого свойства query", dict(op="set", id="calc:0", prop="query", value="ВЫБРАТЬ 1")),
            ("нет изменяемого свойства query", dict(op="set", id="set:Все", prop="query", value="ВЫБРАТЬ 1")),
            ("неизвестный элемент novelty", dict(op="set", id="field:Продажи:Товар", prop="role", value=dict(balance=True))),
            ("comparisonType", dict(op="add", what="filter", id="variant:0/s|filter", value=dict(field="Сумма", comparisonType="Больше"))),
            ("Недопустимое значение", dict(op="set", id="variant:0/s|order:0", prop="orderType", value="Вниз")),
            ("неизвестные поля query", dict(op="add", what="set", value=dict(name="Новый", query="ВЫБРАТЬ 1"))),
            ("kind", dict(op="add", what="set", value=dict(name="Новый", kind="таблица"))),
            ("уже есть", dict(op="add", what="param", value=dict(name="Период"))),
            ("недопустимый в XML", dict(op="set", id="set:Продажи", prop="query", value="ВЫБРАТЬ \x01")),
            ("true или false", dict(op="set", id="field:Продажи:Сумма", prop="restrict.field", value="да")),
            ("не подходит к типу Дата", dict(op="set", id="param:Период", prop="value", value="завтра")),
            ("Дальше двигать некуда", dict(op="move", id="param:Период", value="up")),
            ("нельзя переместить", dict(op="move", id="variant:0/s", value="up")),
            ("только для набора данных с запросом", dict(op="autofill", id="param:Период")),
            ("Недопустимое значение orderType.*Asc, Desc", dict(op="set", id="variant:0/s|order:0", prop="orderType", value="Вниз")),
        ]:
            with self.subTest(text):
                self.refused(text, fine, operation)
        self.file.write_bytes(packed(TEXT.replace(SUM, SUM + SUM)))
        self.refused("несколько раз", dict(op="remove", id="field:Продажи:Сумма"))

    def put(self, old, new, count=1):
        """Write the schema with one place changed and return its text."""
        self.assertEqual(TEXT.count(old), count)
        text = TEXT.replace(old, new, 1)
        self.file.write_bytes(packed(text))
        return text

    def check(self, text, old, new, operation):
        self.assertEqual(text.count(old), 1)
        answer = self.edit(operation)
        self.assertEqual(self.file.read_bytes().decode("utf-8-sig"), packed(text.replace(old, new)).decode("utf-8-sig"))
        return answer

    def test_data_parameter_example_and_siblings(self):
        self.serve()
        root = "variant:0/s"
        target = root + "|dataParameters"
        self.refused(r'add param.*"parameter":"Период"', dict(op="set", id=root, prop="dataParameters", value=[]))
        operation, = self.read(id=target, examples=True)["addExamples"]
        self.assertEqual((operation["what"], operation["value"]["parameter"]), ("param", "Период"))
        operation["value"]["value"] = date("2026-12-31")
        first = self.edit(operation)
        self.assertNotIn("warnings", first)
        self.assertEqual(first["ids"], [target + ":0"])
        original = self.file.read_bytes()
        ids = re.findall(rb"userSettingID>([0-9a-f-]{36})<", original)
        self.assertEqual(len(ids), 1)
        self.assertNotIn(b"viewMode", original)  # QuickAccess is implicit in 1C.
        self.assertLess(original.index(b"<dcsset:selection>"), original.index(b"<dcsset:dataParameters>"))
        self.assertLess(original.index(b"</dcsset:dataParameters>"), original.index(b"<dcsset:order>"))
        self.assertEqual(original[:original.index(b"<dcsset:dataParameters>")].rstrip() +
                         original[original.index(b"</dcsset:dataParameters>") + len(b"</dcsset:dataParameters>"):], packed(TEXT))
        next_op = next(op for op in self.read(id=root, examples=True)["addExamples"] if op["what"] == "param")
        self.assertEqual(next_op["value"]["parameter"], "Интервал")
        next_op["value"]["value"] = dict(type="v8:StandardPeriod", variant="LastMonth")
        self.assertEqual(self.edit(next_op)["ids"], [target + ":1"])
        self.assertEqual([r["path"] for r in self.read(id=target)["items"]], ["Период", "Интервал"])
        self.assertEqual(self.read(id=target + ":0")["props"]["value"], date("2026-12-31"))
        self.assertEqual(self.read(id=target + ":1")["props"]["value"], next_op["value"]["value"])
        both = re.findall(rb"userSettingID>([0-9a-f-]{36})<", self.file.read_bytes())
        self.assertEqual((both[0], len(set(both))), (ids[0], 2))
        self.assertEqual(self.read(id="variant:1/s|dataParameters")["items"], [])
        self.refused("уже есть", operation)
        update = dict(op="set", id=target + ":0")
        self.edit(update | dict(prop="use", value=False),
                  update | dict(prop="value", value=date("2027-01-01")),
                  update | dict(prop="userSetting", value=dict(viewMode="Normal")))
        props = self.read(id=target + ":0")["props"]
        self.assertFalse(props["use"])
        self.assertEqual(props["value"], date("2027-01-01"))
        self.assertEqual(props["userSetting"]["viewMode"], "Normal")
        self.assertEqual(re.findall(rb"userSettingID>([0-9a-f-]{36})<", self.file.read_bytes()), both)

    def test_data_parameter_refusals(self):
        self.serve()
        target = "variant:0/s|dataParameters"
        value = dict(parameter="Период", value=date("2026-12-31"))
        operation = dict(op="add", what="param", id=target, value=value)
        self.refused("корне варианта", operation | dict(id="variant:0/s.0|dataParameters"))
        for reason, change in (("Период", dict(parameter="Чужой")), ("не подходит", dict(value="утром")),
                               ("use", dict(use="false")), ("viewMode", dict(userSetting=dict(viewMode="Bad"))),
                               ("userSettingID", dict(userSettingID="any"))):
            with self.subTest(change=change):
                self.refused(reason, dict(op="add", what="param", value=dict(name="Новый")),
                             operation | dict(value=value | change))

    def test_add_filter_use(self):
        self.serve()
        node = "variant:0/s|filter"

        def add(**options):
            return dict(op="add", what="filter", id=node, value=dict(field="Сумма", value=100, **options))

        for wrong in ("false", 0, None, [], {}):
            with self.subTest(use=wrong):
                self.refused("use: нужно true или false", add(use=wrong))
        self.edit(add(use=False), add(use=True), add())
        rows = self.ask(*(dict(id=f"{node}:{i}") for i in range(3)))
        self.assertEqual([row["props"]["use"] for row in rows], [False, True, True])
        self.assertEqual(rows[0]["props"]["right"], 100)
        self.assertEqual(self.file.read_bytes().count(b"<dcsset:use>false</dcsset:use>"), 1)

    def test_filter_values(self):
        """Every value keeps its type, and a list keeps all its values."""
        self.serve()
        values = ["001", "Да", "а,б", "  x ", "", 5, -1.5, True, None, date("2026-12-31", "10:20:30"),
                  dict(type="dcscor:DesignTimeValue", value="Перечисление.Виды.Опт"), dict(type="dcscor:Field", value="Цена"),
                  dict(type="ent:AccountType", value="Active"),
                  dict(type="v8:StandardBeginningDate", variant="Custom", date="2026-12-31T00:00:00")]
        node = "variant:0/s|filter"
        self.edit(*(dict(op="add", what="filter", id=node, value=dict(field="Сумма", value=value)) for value in values),
                  dict(op="add", what="filter", id=node, value=dict(field="Сумма", comparisonType="InList", value=values)))
        text = self.file.read_bytes().decode("utf-8-sig")
        self.assertIn('<dcsset:right xsi:type="xs:string">001</dcsset:right>', text)
        self.assertIn('<dcsset:right xsi:type="xs:decimal">-1.5</dcsset:right>', text)
        self.assertRegex(text, r'<dcsset:right xmlns:(\w+)="http://v8.1c.ru/8.1/data/enterprise" xsi:type="\1:AccountType">Active<')
        answers = self.ask(*(dict(id=f"{node}:{i}", prop="right") for i in range(len(values) + 1)))
        self.assertEqual([answer["value"] for answer in answers], [*values, values])
        # One value of the list changes, the others keep their bytes.
        last = f"{node}:{len(values)}"
        self.edit(dict(op="set", id=last, prop="right", value=["002", *values[1:]]))
        at = text.rindex(">001<")
        self.assertEqual(self.file.read_bytes().decode("utf-8-sig"), text[:at] + ">002<" + text[at + 5:])
        for wrong in (dict(a=1), dict(type="нет", value="1"), date("2026-13-31"), [["а"]]):
            with self.subTest(wrong):
                self.refused("Операция 1", dict(op="set", id=last, prop="right", value=wrong))

    def test_incomplete_value(self):
        """What is not read completely says so and cannot be changed."""
        self.serve()
        right = '<dcsset:right xsi:type="v8:ValueListType"><v8:valueType/><v8:lastId xsi:type="xs:decimal">-1</v8:lastId></dcsset:right>'
        condition = f'''<dcsset:item xsi:type="dcsset:FilterItemComparison">
						<dcsset:left xsi:type="dcscor:Field">Сумма</dcsset:left>
						<dcsset:comparisonType>InList</dcsset:comparisonType>
						{right}
					</dcsset:item>'''
        text = self.put(SELECTION, SELECTION + f"""
			<dcsset:filter>
				{condition}
			</dcsset:filter>
			<dcsset:conditionalAppearance>
				<dcsset:item>
					<dcsset:selection/>
					<dcsset:filter>
						{condition}
					</dcsset:filter>
					<dcsset:appearance/>
				</dcsset:item>
			</dcsset:conditionalAppearance>""")
        look = "variant:0/s|appearance:0"
        one, rows = self.ask(dict(id="variant:0/s|filter:0", prop="right"), dict(id=look, prop="conditions"))
        self.assertEqual(one["value"], dict(type="v8:ValueListType", incomplete=True))
        self.assertTrue(rows["value"][0]["incomplete"])
        more = dict(field="Товар", value="а")
        self.refused("не полностью", dict(op="set", id="variant:0/s|filter:0", prop="right", value="а"))
        self.refused("не полностью", dict(op="set", id=look, prop="conditions", value=[more]))
        self.edit(dict(op="set", id=look, prop="conditions", value=[*rows["value"], more]))
        self.assertEqual(self.file.read_bytes().decode("utf-8-sig").count(right), text.count(right))

    def test_condition_list(self):
        """Conditions that stay keep all the values of their lists."""
        self.serve()
        look = "variant:0/s|appearance:0"
        first = dict(field="Товар", comparisonType="InList", value=["001", "002", "003"])
        self.edit(dict(op="add", what="appearance", id="variant:0/s|appearance", value=dict(fields=["Сумма"], conditions=[first])))
        rows = self.read(id=look, prop="conditions")["value"]
        self.assertEqual(rows, [dict(first, use=True)])
        self.edit(dict(op="set", id=look, prop="conditions", value=[*rows, dict(field="Сумма", value=1)]))
        text = self.file.read_bytes().decode("utf-8-sig")
        self.assertEqual(re.findall(r'<dcsset:right xsi:type="(.*?)">(.*?)<', text),
                         [("xs:string", "001"), ("xs:string", "002"), ("xs:string", "003"), ("xs:decimal", "1")])
        self.assertNotRegex(text, r"[^\r]\n|\r\r")

    def test_languages(self):
        self.serve()
        node, both = "variant:0/s", dict(type="v8:LocalStringType", value=dict(en="Sales", ru="Продажи"))
        title = dict(op="set", id=node, prop="outputParameters")
        self.edit(title | dict(value=[dict(parameter="Заголовок", value=both), dict(parameter="ВыводитьЗаголовок", value="Output")]))
        self.assertEqual(self.read(id=node, prop="outputParameters")["value"],
                         [dict(use=True, parameter="Заголовок", value=both), dict(use=True, parameter="ВыводитьЗаголовок", value="Output")])
        self.refused("нескольких языках", title | dict(value=[dict(parameter="Заголовок", value="Отчёт")]))
        self.edit(title | dict(value=[dict(parameter="Заголовок", value=both | dict(value=dict(en="Sales", ru="Отчёт")))]))
        text = self.file.read_bytes().decode("utf-8-sig")
        self.assertIn("<v8:content>Sales<", text)
        self.assertIn("<v8:content>Отчёт<", text)
        self.assertEqual(self.read(id="field:Продажи:Товар")["otherLanguages"], dict(title=["en"]))

    def test_type_clears_values(self):
        self.serve()
        nil = '<value xsi:nil="true"/>'
        value = '<value xsi:type="dcscor:DesignTimeValue">Перечисление.Виды.{}</value>'
        listed = PERIOD.replace('<value xsi:type="xs:dateTime">0001-01-01T00:00:00</value>',
                                f"{value.format('А')}\n\t\t{nil}\n\t\t{value.format('Б')}")
        text = self.put(PERIOD, listed)
        kind = dict(op="set", id="param:Период", prop="type", value="Дата")
        self.assertFalse(self.edit(kind)["changed"])
        answer = self.check(text, listed, PERIOD.replace('<value xsi:type="xs:dateTime">0001-01-01T00:00:00</value>', nil)
                            .replace(">Date<", ">DateTime<"), kind | dict(value="ДатаВремя"))
        self.assertEqual(answer["also"], [dict(operation=1, elements=["value"])])
        self.edit(dict(op="set", id="param:Период", prop="availableValue", value=[dict(value=date("2026-12-31"), presentation="Конец")]))
        self.refused("availableValue", kind)

    def test_types(self):
        """A type is read with all its qualifiers and is written back to the same bytes."""
        self.serve()
        types = ["Дата", "ДатаВремя", "Время", "Строка(0)", "Строка(9, фикс.)", "Число(10, 3)", "Число(5, 0; неотрицательное)",
                 "Булево", "СправочникСсылка.Товары, Строка(50)"]
        self.edit(*(dict(op="add", what="param", value=dict(name=f"П{i}", type=kind)) for i, kind in enumerate(types)))
        raw = self.file.read_bytes()
        self.assertEqual([row["props"]["type"] for row in self.ask(*(dict(id=f"param:П{i}") for i in range(len(types))))], types)
        for name in ("DateFractions>DateTime", "DateFractions>Time", "AllowedLength>Fixed", "AllowedSign>Nonnegative"):
            self.assertIn(name.encode(), raw)
        for i, kind in enumerate(types):
            self.edit(dict(op="set", id=f"param:П{i}", prop="type", value="УникальныйИдентификатор"),
                      dict(op="set", id=f"param:П{i}", prop="type", value=kind))
        self.assertEqual(self.file.read_bytes(), raw)
        self.put("<v8:Type>xs:dateTime</v8:Type>", "<v8:TypeId>87f483a1-47e6-4e76-ac2a-94a24efa3ed9</v8:TypeId>")
        self.assertTrue(self.read(id="param:Период")["props"]["type"]["incomplete"])
        self.refused("не полностью", dict(op="set", id="param:Период", prop="type", value="Дата"))

    def test_move_template(self):
        """Templates of all kinds share one numbering, a move stays among the templates of one kind."""
        self.serve()
        layout = "".join(f"\n\t<template>\n\t\t<name>Макет{i}</name>\n\t</template>" for i in (1, 2, 3))
        bound = "".join(f"\n\t<fieldTemplate>\n\t\t<field>Поле{i}</field>\n\t\t<template>Макет{i}</template>\n\t</fieldTemplate>" for i in (1, 2))
        text = self.put(INTERVAL, INTERVAL + layout + bound)
        rows = [row for row in self.read()["items"] if row["id"].startswith("tpl:")]
        target = next(row for row in rows if row.get("name") == "Макет1")
        answer = self.edit(dict(op="move", id=target["id"], value="down"))
        moved = self.read(id=answer["ids"][0])["item"]
        self.assertEqual(moved["name"], "Макет1")
        self.assertNotEqual(moved["id"], target["id"])
        self.edit(dict(op="move", id=answer["ids"][0], value="up"))
        self.assertEqual(self.file.read_bytes(), packed(text))

    def test_properties_by_kind(self):
        self.serve()
        self.edit(dict(op="add", what="set", value=dict(name="Склады", kind="object")),
                  dict(op="add", what="field", id="set:Продажи", value=dict(dataPath="Папка", kind="folder")))
        for key, names in {"set:Продажи": {"name", "query", "autoFillFields", "useQueryGroupIfPossible"}, "set:Все": {"name"},
                           "set:Склады": {"name", "objectName"},
                           "field:Продажи:Папка": {"dataPath", "title", *("restrict." + k for k in ("field", "condition", "group", "order"))}}.items():
            with self.subTest(key):
                self.assertEqual(set(self.read(id=key)["props"]), names)
        self.refused("нет изменяемого свойства", dict(op="set", id="set:Все", prop="autoFillFields", value=False))
        self.refused("нет изменяемого свойства", dict(op="set", id="field:Продажи:Папка", prop="presentationExpression", value="1"))

    def test_nested_object_output(self):
        self.serve()
        node = '<dcsset:item xsi:type="dcsset:StructureItemGroup">'
        self.put(node, '<dcsset:item xsi:type="dcsset:StructureItemNestedObject"><dcsset:objectID>А</dcsset:objectID><dcsset:settings/></dcsset:item>' + node)
        self.refused("нет изменяемого свойства outputParameters", dict(
            op="set", id="variant:0/s.0", prop="outputParameters", value=[dict(parameter="Заголовок", value="Я")]))

    def test_copy_identifiers(self):
        self.serve()
        node = "variant:0/s|filter"
        self.edit(dict(op="add", what="filter", id=node, value=dict(field="Сумма", value=1)),
                  dict(op="set", id=node + ":0", prop="userSetting", value=dict(include=True)))
        answer = self.edit(dict(op="copy", id=node + ":0"), dict(op="copy", id="set:Все"))
        self.assertEqual(answer["ids"], [node + ":1", "set:Все1"])
        found = re.findall("userSettingID>([\\w-]{36})<", self.file.read_bytes().decode("utf-8-sig"))
        self.assertEqual((len(found), len(set(found))), (2, 2))
        self.assertIn("set:Все1/Часть1", [row["id"] for row in self.read()["items"]])

    def test_neighbours(self):
        """An edit that would touch something beside its place is refused."""
        self.serve()
        self.put(SUM, SUM.replace("\n\t\t</field>", "\n\t\t\t<role><!-- важно --><dcscom:dimension>true</dcscom:dimension></role>\n\t\t</field>"))
        self.edit(dict(op="add", what="appearance", id="variant:0/s|appearance", value=dict(fields=["Сумма"])))
        text = self.file.read_bytes().decode("utf-8-sig")
        self.assertEqual(text.count("<dcsset:appearance/>"), 1)
        self.file.write_bytes(packed(text.replace("\r\n", "\n").replace("<dcsset:appearance/>", "<!-- своё --><dcsset:appearance/>")))
        self.refused("рядом", dict(op="set", id="field:Продажи:Сумма", prop="role", value=dict(required=True)))
        self.refused("рядом", dict(op="set", id="variant:0/s|appearance:0", prop="presentation", value="Красный"))

    def link(self, *rows):
        """The schema whose link has these elements at the end."""
        last = "<destinationExpression>Товар</destinationExpression>"
        self.assertEqual(TEXT.count(last), 1)
        return packed(TEXT.replace(last, "\n\t\t".join([last, *rows])))

    def test_link_required_read(self):
        """1C takes a link without "required" for a required one."""
        self.serve()
        for rows, value in ([], True), (["<required>true</required>"], True), (["<required>false</required>"], False):
            with self.subTest(rows):
                self.file.write_bytes(self.link(*rows))
                answer, whole = self.ask(dict(id="link:0"), {})
                row = next(row for row in whole["items"] if row["id"] == "link:0")
                self.assertEqual([part.get("required") for part in (answer["props"], answer["item"], row)], [value] * 3)

    def test_link_required_write(self):
        self.serve()
        change = dict(op="set", id="link:0", prop="required")
        for before, value, after in [([], False, "false"), (["<required>true</required>"], False, "false"),
                                     (["<required>false</required>"], True, None), ([], True, None)]:
            with self.subTest(before=before, value=value):
                self.file.write_bytes(self.link(*before))
                self.edit(change | dict(value=value))
                self.assertEqual(self.file.read_bytes(), self.link(*([f"<required>{after}</required>"] if after else [])))

    def test_link_order(self):
        self.serve()
        values = dict(startExpression='"А"', linkConditionExpression="1 < 2", parameter="Период", parameterListAllowed=True)
        self.edit(*(dict(op="set", id="link:0", prop=prop, value=value) for prop, value in values.items()))
        self.assertEqual(self.file.read_bytes(), self.link(
            "<parameter>Период</parameter>", "<parameterListAllowed>true</parameterListAllowed>",
            "<linkConditionExpression>1 &lt; 2</linkConditionExpression>", '<startExpression>"А"</startExpression>'))

    def test_link_parameter(self):
        """1C drops a list of parameters without a parameter."""
        self.serve()
        many = dict(op="set", id="link:0", prop="parameterListAllowed", value=True)
        self.refused("Сначала задайте parameter", many)
        self.edit(dict(op="set", id="link:0", prop="parameter", value="Период"), many)
        answer = self.edit(dict(op="set", id="link:0", prop="parameter", value=""))
        self.assertEqual(answer["also"], [dict(operation=1, elements=["parameterListAllowed"])])
        self.assertEqual(self.file.read_bytes(), self.link())

    def test_view_mode(self):
        """1C takes every setting without the element for QuickAccess, not for Auto."""
        self.serve()
        node = "variant:0/s"
        self.edit(dict(op="add", what="filter", id=node + "|filter", value=dict(field="Сумма", value=1)))
        text = self.file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
        right = '<dcsset:right xsi:type="xs:decimal">1</dcsset:right>'
        auto = "\n\t\t\t\t\t<dcsset:viewMode>Auto</dcsset:viewMode>"
        change = dict(op="set", id=node + "|filter:0", prop="userSetting")
        for part in ("|filter:0", "|filter", "|selection", "|order", "|appearance", ".0"):
            with self.subTest(part):
                self.assertEqual(self.read(id=node + part)["props"]["userSetting"]["viewMode"], "QuickAccess")
                one = change | dict(id=node + part)
                self.assertFalse(self.edit(one | dict(value=dict(viewMode="QuickAccess")))["changed"])
                self.edit(one | dict(value=dict(viewMode="Auto")))
                self.assertEqual(self.file.read_bytes().decode("utf-8-sig").count("viewMode>Auto<"), 1)
                self.edit(one | dict(value=dict(viewMode="QuickAccess")))
                self.assertEqual(self.file.read_bytes(), packed(text))
        self.edit(*(change | dict(id=node + part, value=dict(presentation="Сумма")) for part in ("|filter:0", "|selection")))
        named = self.file.read_bytes().decode("utf-8-sig")
        self.assertEqual((named.count("<dcsset:userSettingPresentation"), named.count("viewMode")), (2, 0))
        self.file.write_bytes(packed(text))
        self.check(text, right, right + auto, change | dict(value=dict(viewMode="Auto")))
        self.edit(change | dict(value=dict(presentation="Сумма")))
        self.assertIn(auto.strip(), self.file.read_bytes().decode("utf-8-sig"))
        quick = auto.replace("Auto", "QuickAccess")
        self.file.write_bytes(packed(text.replace(right, right + quick)))
        self.edit(change | dict(value=dict(presentation="Сумма")))
        self.assertIn(quick.strip(), self.file.read_bytes().decode("utf-8-sig"))
        self.edit(change | dict(value=dict(viewMode="Normal")), change | dict(value=dict(viewMode="Auto")),
                  dict(op="set", id=node + "|selection", prop="userSetting", value=dict(viewMode="Auto")))
        self.assertEqual(self.file.read_bytes().decode("utf-8-sig").count(auto.strip()), 2)

    def test_autofill_warning_for_explicit_fields(self):
        self.serve()
        target = "set:Продажи"
        flag = dict(op="set", id=target, prop="autoFillFields", value=False)
        saved = self.edit(flag)
        self.assertTrue(saved["changed"])
        self.assertNotIn("queries", saved)
        self.assertFalse(self.read(id=target)["props"]["autoFillFields"])
        warning, = saved["warnings"]
        self.assertEqual((warning["id"], warning["code"]), (target, "dcs-autofill"))
        for part in ("1С", "Поле не найдено", "autoFillFields=true", "{ВЫБРАТЬ"):
            self.assertIn(part, warning["message"])
        self.assertNotIn("warnings", self.edit(dict(op="set", id="calc:0", prop="expression", value="1")))
        self.assertNotIn("warnings", self.edit(dict(flag, value=True)))

    def test_autofill_query_edits(self):
        self.serve()
        target = "set:Все/Часть"
        flag = dict(op="set", id=target, prop="autoFillFields", value=False)
        query = dict(op="set", id=target, prop="query")
        for clause, fake in (
            ("{выбрать Товар}", 'ВЫБРАТЬ "текст ""{ВЫБРАТЬ Товар}""" КАК Товар'),
            ("{ // comment\n SeLeCt Товар }", "SELECT 1 AS Товар // {SELECT Товар}"),
        ):
            with self.subTest(clause):
                saved = self.edit(flag, dict(query, value="ВЫБРАТЬ 1 КАК Товар " + clause))
                self.assertNotIn("warnings", saved)
                changed = self.edit(dict(query, value=fake))
                warning, = changed["warnings"]
                self.assertEqual(warning["id"], target)
                self.assertEqual(self.read(id=target, prop="query")["text"], fake)
                self.assertNotIn("warnings", self.edit(dict(flag, value=True)))

    def test_autofill_last_query_of_batch(self):
        self.serve()
        target = "set:Продажи"
        self.edit(dict(op="set", id=target, prop="autoFillFields", value=False))
        first = "ВЫБРАТЬ 1 КАК А {ВЫБРАТЬ А} ПОМЕСТИТЬ В"
        last = "ВЫБРАТЬ В.А КАК А ИЗ В КАК В"
        query = dict(op="set", id=target, prop="query")
        warning, = self.edit(dict(query, value=first + "; " + last))["warnings"]
        self.assertEqual(warning["code"], "dcs-autofill")
        self.assertNotIn("warnings", self.edit(dict(query, value=first + "; " + last + " {ВЫБРАТЬ А};")))

    def test_report_autofill_pagination(self):
        self.serve()
        report = dict(check=True, fqn="Report.Продажи")
        union = "<name>Все</name>"
        self.file.write_bytes(packed(TEXT.replace(union, union + "<autoFillFields>false</autoFillFields>")))
        before = self.read(**report)
        self.assertNotIn("dcs-autofill", [f["code"] for f in before["findings"]])
        self.edit(dict(op="set", id="set:Продажи", prop="autoFillFields", value=False))
        last = self.read(**report, offset=before["total"], limit=1)
        self.assertEqual(last["warnings"], before["warnings"] + 1)
        self.assertEqual(last["total"], before["total"] + 1)
        self.assertIsNone(last["nextOffset"])
        finding, = last["findings"]
        self.assertEqual((finding["severity"], finding["code"], finding["path"], finding["id"]),
                         ("warning", "dcs-autofill", FILE, "set:Продажи"))
        self.edit(dict(op="set", id="set:Продажи", prop="query", value="SELECT 1 AS A {SELECT A}"))
        self.assertNotIn("dcs-autofill", [f["code"] for f in self.read(**report)["findings"]])

    def test_query_from_another_set(self):
        self.serve()
        query = "ВЫБРАТЬ\n(П.Товар КАК Товар ИЗ"
        self.edit(dict(op="set", id="set:Все/Часть", prop="query", value=query))
        answer = self.edit(dict(op="set", id="set:Продажи", prop="query", value=query))
        self.assertEqual([(q["id"], q["syntax"]) for q in answer.get("queries", [])], [("set:Продажи", "error")])

    def test_query_syntax(self):
        self.serve()
        answer = self.edit(dict(op="set", id="set:Продажи", prop="query", value="ВЫБРАТЬ\n(П.Товар КАК Товар ИЗ"))
        self.assertEqual((answer["changed"], answer["queries"][0]["syntax"], answer["queries"][0]["line"]), (True, "error", 2))
        self.assertNotIn("queries", self.edit(dict(op="set", id="calc:0", prop="expression", value="1")))

    def test_read_only(self):
        (self.root / "Ext").mkdir()
        (self.root / "Ext/ParentConfigurations.bin").write_bytes(rules())
        self.serve()
        self.assertFalse(self.read()["editable"])
        self.refused("поддержк", dict(op="set", id="calc:0", prop="expression", value="1"))

    def test_external_report_autofill(self):
        self.serve()
        external = self.folder / "Внешние"
        file = self.report(external, "ExternalReport")
        file.write_bytes(packed(TEXT.replace("<query>", "<autoFillFields>false</autoFillFields><query>", 1)))
        self.attach("external", external / "Продажи.xml")
        result = self.read(check=True, projectName="Продажи", fqn="ExternalReport.Продажи")
        finding, = [f for f in result["findings"] if f["code"] == "dcs-autofill"]
        self.assertEqual(finding["path"], file.relative_to(external).as_posix())
        self.assertNotIn("missing-main-dcs", [f["code"] for f in result["findings"]])

    def test_other_projects(self):
        self.serve()
        extension, external = self.folder / "Расширение", self.folder / "Внешние"
        write(extension, "Configuration.xml", descriptor("Configuration", "Расширение", "<Report>Продажи</Report>", EXTENSION))
        files = [("Расширение", FQN, self.report(extension / "Reports", "Report")),
                 ("Продажи", "External" + FQN, self.report(external, "ExternalReport"))]
        self.attach("extension", extension, owner=self.ws.state["projects"][0]["id"])
        self.attach("external", external / "Продажи.xml")
        change = [dict(op="set", id="calc:0", prop="expression", value="1")]
        for project, fqn, file in files:
            with self.subTest(project):
                answer, foreign = self.ask(dict(projectName=project, fqn=fqn, operations=change),
                                           dict(projectName=project, fqn=fqn.replace("Продажи", "Чужой")))
                self.assertEqual(answer.get("ids"), ["calc:0"], answer)
                self.assertEqual(file.read_bytes(), packed(TEXT.replace("Сумма / 100", "1")))
                self.assertIn("не найден", foreign["error"])
        self.assertEqual(self.file.read_bytes(), packed(TEXT))


if __name__ == "__main__":
    unittest.main()
