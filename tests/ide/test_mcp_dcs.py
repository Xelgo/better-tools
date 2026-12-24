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
IDE = BASE / "ZCode/packages/desktop/one-c"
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
const answers = [];
for (const args of JSON.parse(readFileSync(process.argv[4], "utf8"))) {
  const { projectName, fqn, operations } = args;
  try {
    if (operations) args.revision ??= (await readDcs(api, { projectName, fqn })).revision;
    answers.push(await (operations ? editDcs : readDcs)(api, args));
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
            (dict(op="set", id="param:Период", prop="value", value="31.12.2026"),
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
        expected = TEXT.replace("<name>Продажи<", "<name>Сбыт<").replace("<sourceDataSet>Продажи<", "<sourceDataSet>Сбыт<")
        expected = expected.replace(SUM, SUM.replace("<dataPath>Сумма", "<dataPath>Итог"))
        self.assertEqual(self.file.read_bytes(), packed(expected))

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
            dict(op="set", id="param:Интервал", prop="value", value=dict(variant="LastMonth")),
            dict(op="add", what="set", value=dict(name="Склады", kind="object")),
            dict(op="set", id="set:Склады", prop="objectName", value="ТаблицаСкладов"))
        self.assertEqual(answer["ids"], [empty + ".0", node + "|appearance:0", node + "|appearance:0", node + "|appearance:0",
                                         node + "|userFields:0", node + "|userFields:0", "param:Интервал", "set:Склады", "set:Склады"])
        look, field, period, added, group = self.ask(*(dict(id=key) for key in (
            node + "|appearance:0", node + "|userFields:0", "param:Интервал", "set:Склады", empty + ".0")))
        self.assertEqual(look["props"]["conditions"], [dict(use=True, field="Сумма", comparisonType="Less", value="5")])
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

    def test_autofill(self):
        self.serve()
        query = "ВЫБРАТЬ П.Товар, П.Сумма, П.Цена КАК Цена ИЗ РегистрНакопления.Продажи КАК П ГДЕ П.Склад = &Склад"
        answer = self.edit(dict(op="set", id="set:Продажи", prop="query", value=query), dict(op="autofill", id="set:Продажи"))
        self.assertEqual(answer["queries"], [dict(id="set:Продажи", syntax="ok")])
        self.assertEqual((answer["autofill"][0]["added"], answer["autofill"][0]["parameters"]), (["Цена"], ["Склад"]))
        self.assertIn("param:Склад", [row["id"] for row in self.read()["items"]])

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
            ("Ожидается дата", dict(op="set", id="param:Период", prop="value", value="завтра")),
            ("Дальше двигать некуда", dict(op="move", id="param:Период", value="up")),
        ]:
            with self.subTest(text):
                self.refused(text, fine, operation)
        self.file.write_bytes(packed(TEXT.replace(SUM, SUM + SUM)))
        self.refused("несколько раз", dict(op="remove", id="field:Продажи:Сумма"))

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
