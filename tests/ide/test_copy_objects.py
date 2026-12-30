"""Designer clipboard, including independent reader processes and journalled changes."""
from concurrent.futures import ThreadPoolExecutor
import base64
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ide/packages/desktop/one-c")]
from check_forms import descriptor, expect, project, reader, sync_playwright, write
import clipboard_data
import creation
import language
from designer_xml import namespaces
from metadata import Dump, object_path, xml
import object_check
from object_clipboard import CONFIG, execute
from projects import Workspace, prefix
import project_writes
import storage
from test_copy_attributes import field, link
from test_mcp_extension import support

CAT = "Catalogs/Товары.xml"
MOD = "CommonModules/Обмен/Ext/Module.bsl"
FORM = "Catalogs/Товары/Forms/Карточка/Ext/Form.xml"
COMMAND = "Catalogs/Товары/Commands/Печать/Ext/CommandModule.bsl"
PICTURE = FORM[:-4] + "/Items/Знак/Picture.png"
PREDEFINED = "Catalogs/Товары/Ext/Predefined.xml"
TEMPLATE = "Catalogs/Товары/Templates/Бланк/Ext/Template.bin"
ITEMS = [dict(kind="CommonModule", name="Обмен"), dict(kind="Catalog", name="Товары")]
JOURNAL = "DocumentJournals/Сводный.xml"
EXTENSION = ("<ObjectBelonging>Adopted</ObjectBelonging>"
             "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>")


def refs(*names):
    return "".join(f'<xr:Item xsi:type="xr:MDObjectRef">{n}</xr:Item>' for n in names)


def journal(root):
    order, refund = "Document.Заказ", "Document.Возврат"
    docs = f"<RegisteredDocuments>{refs(order, refund)}</RegisteredDocuments>"

    def column(name, *sources):
        items = refs(*(s + ".Attribute.Количество" for s in sources))
        return (f'<Column uuid="{uuid4()}"><Properties><Name>{name}</Name>'
                f'<References>{items}</References></Properties></Column>')

    columns = column("Объём", refund) + column("Всего", refund, order)
    write(root, JOURNAL, descriptor("DocumentJournal", "Сводный", columns, docs))
    write(root, "Documents/Заказ.xml", descriptor("Document", "Заказ", field("Количество")))


def configuration(root, entries=(), props="", version="2.20"):
    name = "Дополнение" if "ConfigurationExtensionPurpose" in props else "Учёт"
    text = descriptor("Configuration", name, "".join(f"<{k}>{n}</{k}>" for k, n in entries), props)
    spaces = namespaces("app cfg cmi ent lf style sys v8 v8ui web win xr xs xsi pal", version)
    write(root, CONFIG, f'<MetaDataObject version="{version}"{spaces}>' + text.partition(">")[2])
    return Dump(root)


def sample(root, extra="", types=""):
    dump = configuration(root, [(i["kind"], i["name"]) for i in ITEMS] + [("Catalog", "Заказы")])
    write(root, "CommonModules/Обмен.xml", descriptor("CommonModule", "Обмен"))
    write(root, MOD, "// Catalog.Товары")
    write(root, "Catalogs/Заказы.xml", descriptor("Catalog", "Заказы"))
    ref = "<v8:Type>cfg:CatalogRef.Товары</v8:Type>"
    command = f'<Command uuid="{uuid4()}"><Properties><Name>Печать</Name></Properties></Command>'
    parts = field("Копия", ref + types, link("Catalog.Товары.Attribute.Копия"))
    parts += "<Form>Карточка</Form><Template>Бланк</Template>" + command
    write(root, CAT, descriptor("Catalog", "Товары", parts,
          "<DefaultObjectForm>Catalog.Товары.Form.Карточка</DefaultObjectForm>" + extra))
    write(root, FORM.split("/Ext/")[0] + ".xml", descriptor("Form", "Карточка"))
    write(root, FORM, '<Form xmlns:xr="xr" version="2.20"><ChildItems><PictureDecoration name="Знак" id="1">'
          '<Picture><xr:Abs>Picture.png</xr:Abs></Picture></PictureDecoration></ChildItems>'
          '<Attributes><Attribute name="Объект" id="1"><Type><Type>cfg:CatalogObject.Товары</Type></Type>'
          '<MainAttribute>true</MainAttribute></Attribute></Attributes></Form>')
    write(root, COMMAND, "// Печать")
    write(root, PICTURE, "picture")
    write(root, TEMPLATE.split("/Ext/")[0] + ".xml", descriptor("Template", "Бланк"))
    write(root, TEMPLATE, "template")
    write(root, PREDEFINED, f'<CatalogPredefinedItems><Item id="{uuid4()}"><Name>Набор</Name></Item></CatalogPredefinedItems>')
    return dump


def post(url, route, **body):
    headers = {"Content-Type": "application/json", "Origin": url, "X-1C-Editor": "1"}
    with urlopen(Request(url + "/api/" + route, data=json.dumps(body).encode(), headers=headers), timeout=20) as result:
        return json.load(result)


class Objects(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.src, self.dst = self.folder / "Источник", self.folder / "Цель"

    def area(self, dump):
        workspace = Workspace(dump)
        self.addCleanup(workspace.close)
        return workspace

    def copy(self, ws, items=ITEMS, path=CONFIG):
        return execute(ws, dict(op="copy", path=path, items=items))["paste"]

    def paste(self, ws, data, path=CONFIG, **extra):
        body = dict(paste=data, path=path, **extra)
        view = execute(ws, dict(body, op="preview"))
        self.assertEqual(view["blocked"], [])
        return execute(ws, dict(body, op="paste", digest=view["digest"]))

    def test_all_wizard_kinds(self):
        source = configuration(self.src, version="2.21")
        items = [dict(kind=k, name="Тест" + k) for k in creation.KINDS]
        for item in items:
            creation.create(source, dict(item, revision=project_writes.digest((self.src / CONFIG).read_bytes())), ValueError)
        registers = ("AccumulationRegister", "AccountingRegister", "CalculationRegister")
        moves = "".join(f'<xr:Item xsi:type="xr:MDObjectRef">{k}.Тест{k}</xr:Item>' for k in registers)
        doc = self.src / "Documents/ТестDocument.xml"
        doc.write_bytes(re.sub(rb"<RegisterRecords\s*/>", f"<RegisterRecords>{moves}</RegisterRecords>".encode(),
                               doc.read_bytes()))
        log = self.src / "DocumentJournals/ТестDocumentJournal.xml"
        docs = "<RegisteredDocuments>" + refs("Document.ТестDocument") + "</RegisteredDocuments>"
        log.write_bytes(re.sub(rb"<RegisteredDocuments\s*/>", docs.encode(), log.read_bytes()))
        ws = self.area(source)
        data = self.copy(ws, items)
        for dest, suffix in ((source, "1"), (configuration(self.dst, version="2.21"), "")):
            target = ws if suffix else self.area(dest)
            result = self.paste(target, data)
            self.assertFalse(result["missing"])
            for item in items:
                kind, name = item["kind"], item["name"]
                with self.subTest(kind=kind, suffix=suffix):
                    old = xml(self.src / object_path(kind, name))[0]
                    new = xml(dest.root / object_path(kind, name + suffix))[0]
                    self.assertNotEqual(old.get("uuid"), new.get("uuid"))
                    for tag in ("TypeId", "ValueId", "ThisNode"):
                        self.assertFalse({e.text for e in old.iter(tag)} & {e.text for e in new.iter(tag)})
                    result = object_check.check(dest, {"fqn": kind + "." + name + suffix})
                    self.assertEqual(result["errors"], 0, result["findings"])

        addon = self.folder / "Расширение"
        props = EXTENSION + "<NamePrefix>Пр_</NamePrefix>" + (
            "<ConfigurationExtensionCompatibilityMode>Version8_5_1</ConfigurationExtensionCompatibilityMode>")
        configuration(addon, props=props, version="2.21")
        ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", owner="main", path=str(addon)))
        path = prefix(ws.state["projects"][-1]["id"]) + CONFIG
        refused = {"Language", "Interface", "CommonAttribute", "WebSocketClient", "SettingsStorage", "Bot",
                   "PaletteColor", "Sequence"}
        plan = execute(ws, dict(op="preview", path=path, paste=data))
        for kind in refused:
            self.assertIn("Тест" + kind, " ".join(plan["blocked"]))
        with self.assertRaisesRegex(ValueError, "8.5.1"):
            execute(ws, dict(op="paste", path=path, paste=data, digest=plan["digest"]))
        self.assertFalse(list(addon.glob("*/*.xml")))
        selected = [i for i in items if i["kind"] not in refused]
        result = self.paste(ws, self.copy(ws, selected), path)
        self.assertEqual(result["names"], ["Пр_" + i["name"] for i in selected])
        for kind, tag, suffix in (("HTTPService", "RootURL", ""), ("WebService", "DescriptorFileName", ".1cws")):
            name = "Пр_Тест" + kind
            self.assertEqual(xml(addon / object_path(kind, name)).findtext(".//" + tag), name + suffix)

    def test_service_publication_conflict(self):
        ws = self.area(configuration(self.src, [("HTTPService", "Обмен")]))
        rel = object_path("HTTPService", "Обмен")
        write(self.src, rel, descriptor("HTTPService", "Обмен", properties="<RootURL>api</RootURL>"))
        data = self.copy(ws, [dict(kind="HTTPService", name="Обмен")])
        target = self.area(configuration(self.dst))
        self.paste(target, data)
        self.assertEqual(xml(self.dst / rel).findtext(".//RootURL"), "api")
        plan = execute(target, dict(op="preview", path=CONFIG, paste=data))
        self.assertRegex(" ".join(plan["blocked"]), "Обмен.*api")
        self.assertFalse((self.dst / object_path("HTTPService", "Обмен1")).exists())

    def test_duplicate_service_address(self):
        for kind, prop, suffix in (("HTTPService", "RootURL", ""), ("WebService", "DescriptorFileName", ".1cws")):
            with self.subTest(kind=kind):
                root = self.folder / kind
                ws = self.area(configuration(root, [(kind, "Заявки"), (kind, "Склад")]))
                for name, value in (("Заявки", "api"), ("Склад", "заявки1")):
                    props = f"<{prop}>{value}{suffix}</{prop}>"
                    write(root, object_path(kind, name), descriptor(kind, name, properties=props))
                body = dict(path=CONFIG, duplicate=dict(kind=kind, name="Заявки"))
                plan = execute(ws, dict(body, op="preview"))
                self.assertEqual(plan["blocked"], [])
                address = "Заявки11" + suffix
                self.assertIn(address, plan["publication"])
                with language.using("en"):
                    english = execute(ws, dict(body, op="preview"))
                label = "Publication file" if suffix else "Root URL"
                self.assertEqual(english["publication"], f'{label} "{address}"')
                self.assertEqual(english["digest"], plan["digest"])
                execute(ws, dict(body, op="paste", digest=plan["digest"]))
                for name, value in (("Заявки", "api" + suffix), ("Заявки1", address)):
                    self.assertEqual(xml(root / object_path(kind, name)).findtext(".//" + prop), value)

    def test_whole_and_parts(self):
        ws = self.area(sample(self.src))
        data = self.copy(ws)
        result = self.paste(ws, data)
        self.assertEqual(result["names"], ["Обмен1", "Товары1"])
        for rel in (COMMAND, PICTURE, TEMPLATE):
            self.assertEqual((self.src / rel).read_bytes(), (self.src / rel.replace("Товары", "Товары1")).read_bytes())
        self.assertEqual((self.src / MOD.replace("Обмен", "Обмен1")).read_bytes(), (self.src / MOD).read_bytes())
        new = xml(self.src / "Catalogs/Товары1.xml")
        self.assertEqual(new.findtext(".//DefaultObjectForm"), "Catalog.Товары1.Form.Карточка")
        self.assertEqual(new.findtext(".//Type/Type"), "cfg:CatalogRef.Товары1")
        self.assertEqual(new.findtext(".//DataPath"), "Catalog.Товары1.Attribute.Копия")
        fresh = xml(self.src / PREDEFINED.replace("Товары", "Товары1"))[0]
        self.assertNotEqual(fresh.get("id"), xml(self.src / PREDEFINED)[0].get("id"))
        self.assertEqual(fresh.findtext("Name"), "Набор")
        execute(ws, dict(op="undo", path=CONFIG, token=result["token"]))
        self.assertFalse((self.src / "Catalogs/Товары1").exists())
        parts = [dict(kind=k, name=n) for k, n in (("Form", "Карточка"), ("Template", "Бланк"), ("Command", "Печать"))]
        target = "Catalogs/Заказы.xml"
        before = (self.src / target).read_bytes()
        data = self.copy(ws, parts, CAT)
        with self.assertRaises(ValueError):
            execute(ws, dict(op="preview", path="CommonModules/Обмен.xml", paste=data))
        result = self.paste(ws, data, target)
        self.assertEqual(xml(self.src / FORM.replace("Товары", "Заказы")).findtext(".//Type/Type"), "cfg:CatalogObject.Заказы")
        self.assertTrue((self.src / COMMAND.replace("Товары", "Заказы")).is_file())
        self.assertEqual(xml(self.src / target).findtext(".//Command/Properties/Name"), "Печать")
        execute(ws, dict(op="undo", path=target, token=result["token"]))
        self.assertEqual((self.src / target).read_bytes(), before)

    def test_characteristics(self):
        chart, table = "ChartOfCharacteristicTypes.Свойства", "Catalog.Товары.TabularSection.ДопРеквизиты"
        props = (f'<Characteristics><xr:Characteristic><xr:CharacteristicTypes from="{chart}">'
                 f'<xr:KeyField>{chart}.StandardAttribute.Ref</xr:KeyField></xr:CharacteristicTypes>'
                 f'<xr:CharacteristicValues from="{table}"><xr:ObjectField>{table}.StandardAttribute.Ref</xr:ObjectField>'
                 f'<xr:TypeField>{table}.Attribute.Свойство</xr:TypeField><xr:ValueField>{table}.Attribute.Значение</xr:ValueField>'
                 '</xr:CharacteristicValues></xr:Characteristic></Characteristics>')
        children = (f'<TabularSection uuid="{uuid4()}"><Properties><Name>ДопРеквизиты</Name></Properties>'
                    f'<ChildObjects>{field("Свойство")}{field("Значение")}</ChildObjects></TabularSection>')
        items = [ITEMS[1], dict(kind="ChartOfCharacteristicTypes", name="Свойства")]
        ws = self.area(configuration(self.src, [(i["kind"], i["name"]) for i in items]))
        write(self.src, CAT, descriptor("Catalog", "Товары", children, props))
        write(self.src, object_path(*chart.split(".")), descriptor(*chart.split(".")))
        self.paste(ws, self.copy(ws, items))
        new = xml(self.src / "Catalogs/Товары1.xml")
        self.assertEqual(new.find(".//CharacteristicTypes").get("from"), chart + "1")
        self.assertEqual(new.find(".//CharacteristicValues").get("from"), table.replace("Товары", "Товары1"))
        self.assertEqual(new.findtext(".//ObjectField"), new.find(".//CharacteristicValues").get("from") + ".StandardAttribute.Ref")
        other = self.area(configuration(self.dst))
        result = self.paste(other, self.copy(ws, items[:1]))
        self.assertIn(chart, result["missing"])
        self.assertEqual(len(xml(self.dst / CAT).find(".//Characteristics")), 0)

    def test_extension_of_source(self):
        ws = self.area(configuration(self.src, [("CommonModule", "Обмен"), ("CommonModule", "доп_Обмен")]))
        for name in ("Обмен", "доп_Обмен"):
            write(self.src, object_path("CommonModule", name), descriptor("CommonModule", name))
        props = EXTENSION + "<NamePrefix>Доп_</NamePrefix>"
        configuration(self.dst, [("CommonModule", "Доп_Обмен1")], props)
        write(self.dst, "CommonModules/Доп_Обмен1.xml", descriptor("CommonModule", "Доп_Обмен1"))
        ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", owner="main", path=str(self.dst)))
        path = prefix(ws.state["projects"][-1]["id"]) + CONFIG
        data = self.copy(ws, ITEMS[:1])
        self.assertEqual(self.paste(ws, data, path)["names"], ["Доп_Обмен2"])
        with self.assertRaisesRegex(ValueError, "уже существует"):
            execute(ws, dict(op="preview", paste=data, path=path, name="Доп_Обмен"))

    def adopted(self, ws, children="", name_prefix="Пр_", kind="Catalog", name="Товары", extra=()):
        props = EXTENSION + f"<NamePrefix>{name_prefix}</NamePrefix>"
        configuration(self.dst, [(kind, name), *extra], props)
        rel = object_path(kind, name)
        uid = xml(self.src / rel)[0].get("uuid")
        adopted = f"<ObjectBelonging>Adopted</ObjectBelonging><ExtendedConfigurationObject>{uid}</ExtendedConfigurationObject>"
        write(self.dst, rel, descriptor(kind, name, children, adopted))
        ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", owner="main", path=str(self.dst)))
        return prefix(ws.state["projects"][-1]["id"]) + rel

    def test_adopted_part_names(self):
        ws = self.area(sample(self.src))
        text = (self.src / CAT).read_text("utf-8-sig")
        write(self.src, CAT, text.replace("<Template>Бланк", "<Template>пр_Бланк</Template><Template>Бланк"))
        path = self.adopted(ws, "<Template>Пр_Бланк1</Template>")
        parts = [dict(kind=k, name=n) for k, n in (("Form", "Карточка"), ("Template", "Бланк"), ("Command", "Печать"))]
        data = self.copy(ws, parts, CAT)
        self.assertEqual(self.paste(ws, data, path)["names"], ["Пр_Карточка", "Пр_Бланк2", "Пр_Печать"])
        for rel, name in ((FORM, "Карточка"), (TEMPLATE, "Бланк"), (COMMAND, "Печать")):
            new = "Пр_" + name + ("2" if name == "Бланк" else "")
            self.assertTrue((self.dst / rel.replace(name, new)).is_file())
        with self.assertRaisesRegex(ValueError, "уже существует"):
            execute(ws, dict(op="preview", path=path, paste=self.copy(ws, parts[1:2], CAT), name="Пр_Бланк"))

    def test_adopted_empty_prefix(self):
        ws = self.area(sample(self.src))
        path = self.adopted(ws, name_prefix="")
        data = self.copy(ws, [dict(kind="Command", name="Печать")], CAT)
        self.assertEqual(self.paste(ws, data, path)["names"], ["Печать1"])

    def test_adopted_without_base(self):
        ws = self.area(sample(self.src))
        target = self.area(configuration(self.dst, [("Catalog", "Товары")],
                           "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        uid = xml(self.src / CAT)[0].get("uuid")
        props = f"<ObjectBelonging>Adopted</ObjectBelonging><ExtendedConfigurationObject>{uid}</ExtendedConfigurationObject>"
        write(self.dst, CAT, descriptor("Catalog", "Товары", properties=props))
        data = self.copy(ws, [dict(kind="Template", name="Бланк")], CAT)
        with self.assertRaisesRegex(ValueError, "основную конфигурацию.*Товары"):
            execute(target, dict(op="preview", path=CAT, paste=data))

    def test_form_needs_borrowed_fields(self):
        ws = self.area(sample(self.src))
        section = (f'<TabularSection uuid="{uuid4()}"><Properties><Name>Строки</Name></Properties>'
                   f'<ChildObjects>{field("Цена")}</ChildObjects></TabularSection>')
        children = field("Артикул") + section
        write(self.src, CAT, descriptor("Catalog", "Товары", children + "<Form>Карточка</Form>"))
        write(self.src, FORM, '<Form xmlns:v8="v8" version="2.20"><ChildItems>'
              '<InputField name="Артикул" id="1"><DataPath>Объект.Артикул</DataPath></InputField>'
              '<Table name="Строки" id="2"><DataPath>Объект.Строки</DataPath><ChildItems>'
              '<InputField name="Цена" id="3"><DataPath>Объект.Строки.Цена</DataPath></InputField>'
              '</ChildItems></Table></ChildItems><Attributes><Attribute name="Объект" id="1">'
              '<Type><v8:Type>cfg:CatalogObject.Товары</v8:Type></Type><MainAttribute>true</MainAttribute>'
              '<Save><Field>Объект.Код</Field></Save></Attribute></Attributes></Form>')
        path = self.adopted(ws)
        data = self.copy(ws, [dict(kind="Form", name="Карточка")], CAT)
        before = (self.dst / CAT).read_text("utf-8-sig")
        for members, missing in (("", ["Артикул", "Строки"]), (children.replace("Цена", "Сумма"), ["Цена"])):
            with self.subTest(missing=missing):
                write(self.dst, CAT, before.replace("</ChildObjects>", members + "</ChildObjects>"))
                body = dict(path=path, paste=data)
                plan = execute(ws, dict(body, op="preview"))
                for name in missing:
                    self.assertIn(name, " ".join(plan["blocked"]))
                with self.assertRaisesRegex(ValueError, "заимствуйте"):
                    execute(ws, dict(body, op="paste", digest=plan["digest"]))
                self.assertFalse((self.dst / "Catalogs/Товары/Forms").exists())
        write(self.dst, CAT, before.replace("</ChildObjects>", children + "</ChildObjects>"))
        self.assertEqual(self.paste(ws, data, path)["names"], ["Пр_Карточка"])

    def form_source(self, kind, name, attr, datatype, column, settings="", children="", extra=()):
        ws = self.area(configuration(self.src, [(kind, name), *extra]))
        rel = object_path(kind, name)
        write(self.src, rel, descriptor(kind, name, children + "<Form>Вид</Form>"))
        form = rel[:-4] + "/Forms/Вид"
        write(self.src, form + ".xml", descriptor("Form", "Вид"))
        item = (f'<Table name="Таблица" id="2"><DataPath>{attr}</DataPath>'
                f'<RowPictureDataPath>{attr}.{column}</RowPictureDataPath></Table>' if column == "DefaultPicture" else
                f'<LabelField name="Значение" id="2"><DataPath>{attr}.{column}</DataPath></LabelField>')
        write(self.src, form + "/Ext/Form.xml",
              '<Form xmlns:v8="v8" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="2.20">'
              f'<ChildItems>{item}</ChildItems><Attributes><Attribute name="{attr}" id="1">'
              f'<Type><v8:Type>cfg:{datatype}</v8:Type></Type><MainAttribute>true</MainAttribute>'
              f'{settings}</Attribute></Attributes></Form>')
        return ws, self.copy(ws, [dict(kind="Form", name="Вид")], rel)

    def test_adopted_list_and_record_set(self):
        for kind, name, attr, datatype, tag in (
                ("Catalog", "Товары", "Список", "DynamicList", "Attribute"),
                ("DocumentJournal", "Доставка", "Список", "DynamicList", "Column"),
                ("InformationRegister", "Цены", "Список", "DynamicList", "Dimension"),
                ("InformationRegister", "Цены", "Набор", "InformationRegisterRecordSet.Цены", "Resource")):
            with self.subTest(kind=kind, attr=attr):
                self.src, self.dst = self.folder / (kind + attr), self.folder / ("Пр_" + kind + attr)
                settings = ('<Settings xsi:type="DynamicList"><ManualQuery>false</ManualQuery>'
                            f'<DynamicDataRead>true</DynamicDataRead><MainTable>{kind}.{name}</MainTable>'
                            '</Settings>') if datatype == "DynamicList" else ""
                member = field("Марка", kind=tag)
                ws, data = self.form_source(kind, name, attr, datatype, "Марка", settings, member)
                path = self.adopted(ws, kind=kind, name=name)
                rel = self.dst / object_path(kind, name)
                before = rel.read_text("utf-8-sig")
                view = execute(ws, dict(op="preview", paste=data, path=path))
                self.assertIn(attr + ".Марка", " ".join(view["blocked"]))
                with self.assertRaisesRegex(ValueError, 'заимствуйте поле "Марка"'):
                    execute(ws, dict(op="paste", paste=data, path=path, digest=view["digest"]))
                self.assertEqual(before, rel.read_text("utf-8-sig"))
                self.assertFalse(rel.with_suffix("").exists())
                write(self.dst, rel, before.replace("</ChildObjects>", member + "</ChildObjects>"))
                self.assertEqual(self.paste(ws, data, path)["names"], ["Пр_Вид"])

    def test_adopted_platform_paths(self):
        for kind, name, columns in (
                ("Catalog", "Маршруты", ["DefaultPicture", "SettingsComposer.Settings.Filter", "Filter", "Расчёт"]),
                ("AccountingRegister", "Платежи", ["AccountDr", "ВалютаCr", "ВалютаDr"]),
                ("CalculationRegister", "Тарифы", ["CalculationType", "RegistrationPeriod", "ActionPeriod", "ReversingEntry"])):
            for column in columns:
                with self.subTest(kind=kind, column=column):
                    self.src, self.dst = self.folder / column, self.folder / ("Пр_" + column)
                    settings = ('<Settings xsi:type="DynamicList"><ManualQuery>false</ManualQuery>'
                                '<CalculatedField><dataPath>Расчёт</dataPath></CalculatedField>'
                                f'<MainTable>{kind}.{name}</MainTable></Settings>')
                    ws, data = self.form_source(kind, name, "Строки", "DynamicList", column, settings)
                    path = self.adopted(ws, kind=kind, name=name)
                    self.assertEqual(self.paste(ws, data, path)["names"], ["Пр_Вид"])

    def test_adopted_record_set_paths(self):
        for column in ("ExtDimensionDr1", "НеизвестноеПоле"):
            with self.subTest(column=column):
                self.src, self.dst = self.folder / column, self.folder / ("Пр_" + column)
                ws, data = self.form_source("AccountingRegister", "Счета", "Строки", "AccountingRegisterRecordSet.Счета", column)
                path = self.adopted(ws, kind="AccountingRegister", name="Счета")
                self.assertEqual(self.paste(ws, data, path)["names"], ["Пр_Вид"])

    def test_list_field_of_another_source(self):
        settings = '<Settings xsi:type="DynamicList"><ManualQuery>false</ManualQuery><MainTable>Catalog.Прайс</MainTable></Settings>'
        _, data = self.form_source("Catalog", "Прайс", "Ряды", "DynamicList", "Cost", settings, field("Cost"))
        self.src = self.folder / "База"
        ws = self.area(sample(self.src))
        path = self.adopted(ws)
        plan = execute(ws, dict(op="preview", path=path, paste=data))
        self.assertIn("Ряды.Cost", " ".join(plan["blocked"]))

    def test_list_common_attribute(self):
        common = [("CommonAttribute", "Участок")]
        settings = '<Settings xsi:type="DynamicList"><MainTable>Catalog.Товары</MainTable></Settings>'
        ws, data = self.form_source("Catalog", "Товары", "Ряды", "DynamicList", "Участок", settings, extra=common)
        path = self.adopted(ws, extra=common)
        view = execute(ws, dict(op="preview", paste=data, path=path))
        self.assertIn("Ряды.Участок", " ".join(view["blocked"]))

    def test_adopted_manual_query(self):
        settings = ('<Settings xsi:type="DynamicList"><ManualQuery>true</ManualQuery>'
                    '<QueryText>ВЫБРАТЬ Код КАК Метка ИЗ Справочник.Товары</QueryText>'
                    '<MainTable>Catalog.Товары</MainTable></Settings>')
        ws, data = self.form_source("Catalog", "Товары", "Список", "DynamicList", "Метка", settings)
        self.assertEqual(self.paste(ws, data, self.adopted(ws))["names"], ["Пр_Вид"])

    def test_adopted_report_settings(self):
        ws, data = self.form_source("Report", "Продажи", "Отчет", "ReportObject.Продажи",
                                    "SettingsComposer.Settings.Filter")
        path = self.adopted(ws, kind="Report", name="Продажи")
        self.assertEqual(self.paste(ws, data, path)["names"], ["Пр_Вид"])

    def test_adopted_report_attribute(self):
        ws, data = self.form_source("Report", "Продажи", "Отчет", "ReportObject.Продажи",
                                    "Amount", children=field("Amount"))
        path = self.adopted(ws, kind="Report", name="Продажи")
        plan = execute(ws, dict(op="preview", path=path, paste=data))
        self.assertIn('заимствуйте поле "Amount"', " ".join(plan["blocked"]))

    def test_adopted_common_attribute(self):
        common = [("CommonAttribute", "Зона")]
        ws, data = self.form_source("Catalog", "Товары", "Объект", "CatalogObject.Товары", "Зона", extra=common)
        path = self.adopted(ws, extra=common)
        view = execute(ws, dict(op="preview", paste=data, path=path))
        self.assertIn("Объект.Зона", " ".join(view["blocked"]))
        self.assertNotIn("заимствуйте", " ".join(view["blocked"]))

    def test_journal_loses_a_column(self):
        entries = [("DocumentJournal", "Сводный"), ("Document", "Заказ"), ("Document", "Возврат")]
        ws = self.area(configuration(self.src, entries))
        journal(self.src)
        write(self.src, "Documents/Возврат.xml", descriptor("Document", "Возврат", field("Количество")))
        target = self.area(configuration(self.dst))
        data = self.copy(ws, [dict(kind=k, name=n) for k, n in entries[:2]])
        plan = execute(target, dict(op="preview", path=CONFIG, paste=data))
        self.assertEqual(plan["removedColumns"], ["Сводный.Объём"])
        self.assertFalse((self.dst / JOURNAL).exists())
        self.paste(target, data)
        root = xml(self.dst / JOURNAL)
        self.assertEqual([n.text for n in root.iter("Name")], ["Сводный", "Всего"])
        self.assertEqual(root.findtext(".//References/Item"), "Document.Заказ.Attribute.Количество")
        self.assertEqual(len(root.find(".//References")), 1)

    def test_removed_column_is_missing_for_other_objects(self):
        entries = [("Subsystem", "Продажи"), ("DocumentJournal", "Сводный"), ("Document", "Заказ")]
        ws = self.area(configuration(self.src, entries))
        journal(self.src)
        rel = "Subsystems/Продажи.xml"
        column = "DocumentJournal.Сводный.Column.Объём"
        write(self.src, rel, descriptor("Subsystem", "Продажи", properties=f"<Content>{refs(column)}</Content>"))
        data = self.copy(ws, [dict(kind=k, name=n) for k, n in entries])
        result = self.paste(self.area(configuration(self.dst)), data)
        self.assertIn(column, result["missing"])
        self.assertIsNone(xml(self.dst / rel).find(".//Content/Item"))

    def test_empty_journal(self):
        ws = self.area(configuration(self.src, [("DocumentJournal", "Сводный")]))
        write(self.src, JOURNAL, descriptor("DocumentJournal", "Сводный", properties="<RegisteredDocuments/>"))
        plan = execute(ws, dict(op="preview", path=CONFIG, duplicate=dict(kind="DocumentJournal", name="Сводный")))
        self.assertIn("Сводный", " ".join(plan["blocked"]))

    def test_partial_content(self):
        ws = self.area(configuration(self.src, [("FunctionalOption", "Скидки")]))
        rel = "FunctionalOptions/Скидки.xml"
        props = ("<Location>Constant.Флаг</Location><Content><xr:Object>Catalog.Товары</xr:Object>"
                 "<xr:Object>Catalog.Группы</xr:Object></Content>")
        write(self.src, rel, descriptor("FunctionalOption", "Скидки", properties=props))
        target = self.area(configuration(self.dst, [("Constant", "Флаг"), ("Catalog", "Товары")]))
        write(self.dst, "Constants/Флаг.xml", descriptor("Constant", "Флаг"))
        write(self.dst, CAT, descriptor("Catalog", "Товары"))
        data = self.copy(ws, [dict(kind="FunctionalOption", name="Скидки")])
        self.assertEqual(self.paste(target, data)["missing"], ["Catalog.Группы"])
        self.assertEqual([n.text for n in xml(self.dst / rel).iter("Object")], ["Catalog.Товары"])

    def test_optional_collections(self):
        ref = "Catalog.Группы"
        cases = [
            ("Catalog", "Owners", ref, "<CodeSeries>WithinOwnerSubordination</CodeSeries>"),
            ("FilterCriterion", "Content", ref + ".Attribute.Метка", "<Type><v8:Type>xs:string</v8:Type></Type>"),
            ("FunctionalOption", "Content", ref, "<Location>Constant.Флаг</Location>"),
            ("Sequence", "RegisterRecords", "InformationRegister.Цены", "<Documents>" + refs("Document.Чек") + "</Documents>"),
        ]
        ws = self.area(configuration(self.src, [(kind, "Новый") for kind, *_ in cases]))
        target = self.area(configuration(self.dst, [("Constant", "Флаг"), ("Document", "Чек")]))
        write(self.dst, "Constants/Флаг.xml", descriptor("Constant", "Флаг"))
        write(self.dst, "Documents/Чек.xml", descriptor("Document", "Чек"))
        for kind, tag, label, props in cases:
            with self.subTest(kind=kind):
                item = f"<xr:Object>{label}</xr:Object>" if kind == "FunctionalOption" else refs(label)
                rel = object_path(kind, "Новый")
                write(self.src, rel, descriptor(kind, "Новый", properties=props + f"<{tag}>{item}</{tag}>"))
                data = self.copy(ws, [dict(kind=kind, name="Новый")])
                self.assertEqual(self.paste(target, data)["missing"], [label])
                self.assertEqual(len(xml(self.dst / rel).find(".//" + tag)), 0)

    def test_catalog_form_needs_one_owner(self):
        owners = "<Owners>" + refs("Catalog.Страны", "Catalog.Округа") + "</Owners>"
        ws = self.area(sample(self.src, owners))
        form = (self.src / FORM).read_text("utf-8-sig")
        item = '<InputField name="Группа" id="4"><DataPath>Объект.Owner</DataPath></InputField>'
        write(self.src, FORM, form.replace("</ChildItems>", item + "</ChildItems>"))
        data = self.copy(ws, ITEMS[1:])
        target = self.area(configuration(self.dst))
        plan = execute(target, dict(op="preview", path=CONFIG, paste=data))
        self.assertIn("Объект.Owner", " ".join(plan["blocked"]))
        with self.assertRaisesRegex(ValueError, "Карточка"):
            execute(target, dict(op="paste", path=CONFIG, paste=data, digest=plan["digest"]))
        self.assertFalse((self.dst / CAT).exists())
        other = self.folder / "СВладельцем"
        target = self.area(configuration(other, [("Catalog", "Округа")]))
        write(other, "Catalogs/Округа.xml", descriptor("Catalog", "Округа"))
        self.assertEqual(self.paste(target, data)["missing"], ["Catalog.Страны"])
        self.assertEqual(xml(other / FORM).findtext(".//DataPath"), "Объект.Owner")

    def test_required_collections(self):
        cases = [
            ("DefinedType", "<Type><v8:TypeSet>cfg:DefinedType.Код</v8:TypeSet></Type>", "DefinedType.Код"),
            ("FunctionalOptionsParameter", "<Use>" + refs("InformationRegister.Цены.Dimension.Товар")
             + "</Use>", "InformationRegister.Цены.Dimension.Товар"),
            ("ChartOfCalculationTypes", "<BaseCalculationTypes>" + refs("ChartOfCalculationTypes.База")
             + "</BaseCalculationTypes>", "ChartOfCalculationTypes.База"),
            ("Sequence", "<Documents>" + refs("Document.Чек") + "</Documents>", "Document.Чек"),
        ]
        ws = self.area(configuration(self.src, sorted({(kind, "Новый") for kind, _, _ in cases})))
        target = self.area(configuration(self.dst))
        for kind, props, label in cases:
            with self.subTest(kind=kind, label=label):
                rel = object_path(kind, "Новый")
                write(self.src, rel, descriptor(kind, "Новый", properties=props))
                body = dict(path=CONFIG, paste=self.copy(ws, [dict(kind=kind, name="Новый")]))
                plan = execute(target, dict(body, op="preview"))
                self.assertEqual(plan["blocked"], [label])
                with self.assertRaisesRegex(ValueError, label):
                    execute(target, dict(body, op="paste", digest=plan["digest"]))
                self.assertFalse((self.dst / rel).exists())

    def test_journal_needs_a_document(self):
        rel = "DocumentJournals/Журнал.xml"
        ws = self.area(configuration(self.src, [("DocumentJournal", "Журнал"), ("Document", "Заказ")]))
        write(self.src, "Documents/Заказ.xml", descriptor("Document", "Заказ"))
        docs = "".join(f'<xr:Item xsi:type="xr:MDObjectRef">Document.{name}</xr:Item>' for name in ("Заказ", "Чек"))
        write(self.src, rel, descriptor("DocumentJournal", "Журнал", properties=f"<RegisteredDocuments>{docs}</RegisteredDocuments>"))
        data = self.copy(ws, [dict(kind="DocumentJournal", name="Журнал")])
        target = self.area(configuration(self.dst))
        body = dict(path=CONFIG, paste=data)
        plan = execute(target, dict(body, op="preview"))
        self.assertCountEqual(plan["blocked"], ["Document.Заказ", "Document.Чек"])
        with self.assertRaisesRegex(ValueError, "Document.Заказ"):
            execute(target, dict(body, op="paste", digest=plan["digest"]))
        self.assertFalse((self.dst / rel).exists())
        self.assertEqual(self.paste(ws, data)["missing"], ["Document.Чек"])
        new = xml(self.src / "DocumentJournals/Журнал1.xml")
        self.assertEqual([e.text for e in new.findall(".//RegisteredDocuments/Item")], ["Document.Заказ"])

    def test_f9_needs_a_recorder(self):
        kinds = ("InformationRegister", "AccumulationRegister", "AccountingRegister", "CalculationRegister")
        ws = self.area(configuration(self.src, [(k, "Остатки") for k in kinds]))
        for kind in kinds:
            with self.subTest(kind=kind):
                mode = "<WriteMode>RecorderSubordinate</WriteMode>" if kind == "InformationRegister" else ""
                write(self.src, object_path(kind, "Остатки"), descriptor(kind, "Остатки", properties=mode))
                body = dict(path=CONFIG, duplicate=dict(kind=kind, name="Остатки"))
                plan = execute(ws, dict(body, op="preview"))
                message = 'Скопируйте регистр "Остатки" вместе с документом'
                self.assertIn(message, " ".join(plan["blocked"]))
                with self.assertRaisesRegex(ValueError, message):
                    execute(ws, dict(body, op="paste", digest=plan["digest"]))
                self.assertFalse((self.src / object_path(kind, "Остатки1")).exists())

    def test_register_needs_a_recorder(self):
        ws = self.area(configuration(self.src, [("AccumulationRegister", "Остатки")]))
        write(self.src, "AccumulationRegisters/Остатки.xml", descriptor("AccumulationRegister", "Остатки"))
        data = self.copy(ws, [dict(kind="AccumulationRegister", name="Остатки")])
        plan = execute(ws, dict(path=CONFIG, op="preview", paste=data))
        self.assertIn("Остатки", " ".join(plan["blocked"]))

    def test_form_and_template_links(self):
        ws = self.area(sample(self.src))
        write(self.src, FORM, '<Form xmlns:xr="xr"><ChildItems><InputField name="Поле" id="1">'
              '<TextColor>style:Акцент</TextColor><BackColor>style:FormBackColor</BackColor>'
              '<Font ref="style:Шрифт" kind="StyleItem"/><UserVisible><xr:Common>true</xr:Common>'
              '<xr:Value name="Role.Чтение">false</xr:Value></UserVisible></InputField></ChildItems>'
              '<CommandInterface><CommandBar><Item><Command>CommonCommand.Печать</Command></Item>'
              '<Item><Command>Catalog.Товары.StandardCommand.OpenList</Command></Item></CommandBar></CommandInterface></Form>')
        template = TEMPLATE.replace(".bin", ".xml")
        write(self.src, template, '<DataCompositionSchema xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
              '<parameter><value xsi:type="cfg:CatalogRef.Товары"/></parameter><query>Catalog.Товары</query></DataCompositionSchema>')
        result = self.paste(ws, self.copy(ws, ITEMS[1:]))
        self.assertCountEqual(result["missing"], ["Role.Чтение", "style:Акцент", "style:Шрифт", "CommonCommand.Печать"])
        new = xml(self.src / FORM.replace("Товары", "Товары1"))
        self.assertEqual([n.tag for n in new.find(".//InputField")], ["BackColor", "UserVisible"])
        self.assertEqual([n.text for n in new.iter("Command")], ["Catalog.Товары1.StandardCommand.OpenList"])
        content = (self.src / template.replace("Товары", "Товары1")).read_text("utf-8-sig")
        self.assertIn('xsi:type="cfg:CatalogRef.Товары1"', content)
        self.assertIn("<query>Catalog.Товары</query>", content)

    def test_large_duplicate(self):
        ws = self.area(sample(self.src))
        file = self.src / TEMPLATE
        with file.open("r+b") as stream:
            stream.truncate(30 * 1024 * 1024)
        with self.assertRaisesRegex(ValueError, "24 МБ"):
            self.copy(ws, ITEMS[1:])
        body = dict(path=CONFIG, duplicate=ITEMS[1])
        plan = execute(ws, dict(body, op="preview"))
        with file.open("r+b") as stream:
            stream.truncate(65 * 1024 * 1024)
        with self.assertRaisesRegex(ValueError, "изменился"):
            execute(ws, dict(body, op="paste", digest=plan["digest"]))
        plan = execute(ws, dict(body, op="preview"))
        result = execute(ws, dict(body, op="paste", digest=plan["digest"]))
        new = self.src / TEMPLATE.replace("Товары", "Товары1")
        self.assertEqual(new.stat().st_size, file.stat().st_size)
        execute(ws, dict(path=CONFIG, op="undo", token=result["token"]))
        self.assertFalse(new.exists())
        with file.open("r+b") as stream:
            stream.truncate(128 * 1024 * 1024)
        with self.assertRaisesRegex(ValueError, "128 МБ"):
            execute(ws, dict(body, op="preview"))

    def test_long_exported_names(self):
        name = "Вариант" * 13
        ws = self.area(configuration(self.src, [("Enum", name)]))
        member = f'<EnumValue uuid="{uuid4()}"><Properties><Name>{name}</Name></Properties></EnumValue>'
        write(self.src, object_path("Enum", name), descriptor("Enum", name, member))
        target = self.area(configuration(self.dst))
        data = self.copy(ws, [dict(kind="Enum", name=name)])
        self.assertEqual(self.paste(target, data)["names"], [name])
        with self.assertRaises(ValueError):
            execute(ws, dict(path=CONFIG, op="preview", paste=data, name="К" + name))

    def test_extension_and_workspace(self):
        source = self.area(sample(self.src))
        data = self.copy(source)
        area = self.folder / "Область"
        area.mkdir()
        ws = self.area(Dump(area))
        configuration(self.dst, props=EXTENSION)
        ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", path=str(self.dst)))
        path = prefix(ws.state["projects"][-1]["id"]) + CONFIG
        result = self.paste(ws, data, path)
        self.assertIsNone(xml(self.dst / CAT).find(".//ObjectBelonging"))
        self.assertFalse((self.dst / ".metadata").exists())
        self.assertTrue(list(ws.runtime.rglob("written.json")))
        write(self.dst, MOD, "// changed")
        with self.assertRaises(ValueError):
            execute(ws, dict(op="undo", path=path, token=result["token"]))
        self.assertTrue((self.dst / CAT).exists())

    def test_missing_and_required(self):
        extra = ("<BasedOn><xr:Item>Document.Заказ</xr:Item></BasedOn>"
                 "<Picture><xr:Ref>CommonPicture.Значок</xr:Ref></Picture>"
                 "<FunctionalOptions><xr:Item>FunctionalOption.Цвет</xr:Item></FunctionalOptions>")
        ws = self.area(sample(self.src, extra, "<v8:Type>cfg:CatalogRef.Города</v8:Type>"))
        target = self.area(configuration(self.dst))
        data = self.copy(ws)
        request = dict(path=CONFIG, paste=data)
        plan = execute(target, dict(request, op="preview"))
        self.assertCountEqual(plan["missing"], ["CommonPicture.Значок", "Document.Заказ",
                                                 "FunctionalOption.Цвет", "CatalogRef.Города"])
        self.assertFalse((self.dst / CAT).exists())
        with self.assertRaises(ValueError):
            execute(target, dict(request, op="paste", digest="stale"))
        self.paste(target, data)
        self.assertEqual([t.text for t in xml(self.dst / CAT).findall(".//Type/Type")], ["cfg:CatalogRef.Товары"])
        self.assertIsNone(xml(self.dst / CAT).find(".//Picture/Ref"))
        write(self.src, CAT, (self.src / CAT).read_text("utf-8-sig").replace("<v8:Type>cfg:CatalogRef.Товары</v8:Type>", ""))
        request.update(paste=self.copy(ws, ITEMS[1:]))
        plan = execute(target, dict(request, op="preview"))
        self.assertIn("CatalogRef.Города", plan["blocked"])
        with self.assertRaisesRegex(ValueError, "Города"):
            execute(target, dict(request, op="paste", digest=plan["digest"]))

    def test_linked_files(self):
        entries = [("Role", "Чтение"), ("ExchangePlan", "Узлы"), ("ScheduledJob", "Задание"),
                   ("CommonModule", "Обмен"), ("Queue", "Почта")]
        ws = self.area(configuration(self.src, entries))
        for kind, name in entries:
            props = "<MethodName>CommonModule.Обмен.Запуск</MethodName>" if kind == "ScheduledJob" else ""
            write(self.src, object_path(kind, name), descriptor(kind, name, properties=props))
        rights = "Roles/Чтение/Ext/Rights.xml"
        content = "ExchangePlans/Узлы/Ext/Content.xml"
        schedule = "ScheduledJobs/Задание/Ext/Schedule.xml"
        write(self.src, rights, "<Rights><object><name>Catalog.Товары</name></object>"
              "<object><name>CommonModule.Обмен</name></object></Rights>")
        write(self.src, content, "<ExchangePlanContent><Item><Metadata>Document.Заказ</Metadata></Item></ExchangePlanContent>")
        write(self.src, schedule, "<Schedule><RepeatPeriodInDay>1</RepeatPeriodInDay></Schedule>")
        write(self.src, "CommonModules/Обмен/Ext/Help.xml", "<Help><Page>ru</Page></Help>")
        page = "CommonModules/Обмен/Ext/Help/ru.html"
        write(self.src, page, "<html>CommonModule.Обмен</html>")
        write(self.src, MOD, "// CommonModule.Обмен")
        data = self.copy(ws, [dict(kind=k, name=n) for k, n in entries])
        result = self.paste(ws, data)
        self.assertCountEqual(result["missing"], ["Catalog.Товары", "Document.Заказ"])
        self.assertEqual([e.text for e in xml(self.src / rights.replace("Чтение", "Чтение1")).iter("name")],
                         ["CommonModule.Обмен1"])
        self.assertEqual(len(xml(self.src / content.replace("Узлы", "Узлы1"))), 0)
        self.assertEqual(xml(self.src / "ScheduledJobs/Задание1.xml").findtext(".//MethodName"), "CommonModule.Обмен1.Запуск")
        for path, name in ((schedule, "Задание"), (page, "Обмен"), (MOD, "Обмен")):
            self.assertEqual((self.src / path).read_bytes(), (self.src / path.replace(name, name + "1")).read_bytes())

    def test_paste_queue_into_empty_configuration(self):
        kind, name = "Queue", "Почта"
        source = configuration(self.src, [(kind, name)])
        path = object_path(kind, name)
        write(self.src, path, descriptor(kind, name))
        data = self.copy(self.area(source), [dict(kind=kind, name=name)])

        destination = configuration(self.dst)
        self.assertNotIn(kind, [group["type"] for group in destination.tree()["children"][0]["children"]])
        result = self.paste(self.area(destination), data)
        self.assertIn(path, result["paths"])
        common = destination.tree()["children"][0]["children"]
        queue = next(group for group in common if group["type"] == kind)
        self.assertEqual([node["path"] for node in queue["children"]], [path])

    def test_settings_and_read_only(self):
        mode = "<CompatibilityMode>Version8_3_27</CompatibilityMode>"
        ws = self.area(configuration(self.src, [("Catalog", "Товары")], mode))
        literal = '<Comment>name="Catalog.Товары"</Comment><FillValue xsi:type="xs:string">Catalog.Товары</FillValue>'
        write(self.src, CAT, descriptor("Catalog", "Товары", properties=literal))
        data = self.copy(ws, ITEMS[1:])
        self.paste(ws, data)
        self.assertIn(literal, (self.src / "Catalogs/Товары1.xml").read_text("utf-8-sig"))
        target = self.area(configuration(self.dst, version="2.21"))
        request = dict(op="preview", path=CONFIG, paste=data)
        with self.assertRaisesRegex(ValueError, "XML"):
            execute(target, request)
        configuration(self.dst, props=mode.replace("_27", "_26"))
        with self.assertRaisesRegex(ValueError, "совместимости"):
            execute(target, request)
        for newer in ("Version8_5_1", "DontUse"):
            configuration(self.dst, props=mode.replace("Version8_3_27", newer))
            self.assertEqual(execute(target, request)["blocked"], [])
        configuration(self.dst, props=mode)
        config = self.dst / CONFIG
        config.chmod(0o444)
        try:
            with self.assertRaisesRegex(ValueError, "чтения"):
                execute(target, request)
        finally:
            config.chmod(0o644)

    def test_refusals_and_rollback(self):
        ws = self.area(sample(self.src))
        target = self.area(configuration(self.dst))
        data = self.copy(ws)
        original = (self.dst / CONFIG).read_bytes()
        for value in (data + ".", data):
            if value == data:
                write(self.dst, CONFIG, descriptor("Configuration", "Проверка", properties="<ScriptVariant>English</ScriptVariant>"))
            with self.assertRaises(ValueError):
                execute(target, dict(path=CONFIG, op="preview", paste=value))
        (self.dst / CONFIG).write_bytes(original)
        for key, bad in (("../oops", b"x"), ("CommonModules/Обмен.xml", b"<!DOCTYPE a><a/>"),
                         ("CommonModules/Обмен/Ext/../bad", b"x")):
            obj = clipboard_data.unpack("objects", data)
            obj["items"][0]["files"][key] = base64.b64encode(bad).decode()
            with self.assertRaises(ValueError):
                execute(target, dict(op="preview", path=CONFIG, paste=clipboard_data.pack("objects", obj)))
        write(self.src, MOD.replace(".bsl", ".bin"), "binary")
        write(self.src, "CommonModules/Обмен/Ext/ManagerModule.bin", "binary")
        with self.assertRaisesRegex(ValueError, "Обмен.*ManagerModule.bin"):
            execute(target, dict(op="preview", path=CONFIG, paste=self.copy(ws)))
        original_put = project_writes.put

        def fail(path, old, new, **opts):
            if path.name == CONFIG:
                raise OSError("interrupted")
            original_put(path, old, new, **opts)

        with patch.object(project_writes, "put", fail), self.assertRaises(OSError):
            self.paste(target, data)
        self.assertEqual((self.dst / CONFIG).read_bytes(), original)
        self.assertFalse((self.dst / CAT).exists())
        self.assertFalse((self.dst / MOD).exists())
        support(self.src, CAT, 0)
        with self.assertRaisesRegex(ValueError, "поддержки"):
            execute(ws, dict(op="preview", path=CAT, paste=self.copy(ws, [dict(kind="Form", name="Карточка")], CAT)))

    def test_interrupted_paste_title(self):
        data = self.copy(self.area(sample(self.src)))
        target = self.area(configuration(self.dst))
        original_put = project_writes.put

        def interrupt(path, old, new, **opts):
            if path.name == CONFIG:
                raise KeyboardInterrupt
            original_put(path, old, new, **opts)

        with patch.object(project_writes, "put", interrupt), self.assertRaises(KeyboardInterrupt):
            self.paste(target, data)
        with language.using("en"):
            self.assertEqual(project_writes.unfinished(target)[0]["title"], "Paste objects")
        self.assertEqual(project_writes.unfinished(target)[0]["title"], "Вставка объектов")

    def test_profile(self):
        with ThreadPoolExecutor(8) as pool:
            values = list(pool.map(lambda _: clipboard_data.pack("objects", {}), range(24)))
        self.assertEqual(len(set(values)), 1)
        with patch("socket.gethostname", return_value="new-network"):
            self.assertEqual(clipboard_data.unpack("objects", values[0]), {})
        if os.name != "nt":
            self.assertEqual((storage.profile() / "clipboard.key").stat().st_mode & 0o777, 0o600)
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "other")), self.assertRaisesRegex(ValueError, "профиле"):
            clipboard_data.unpack("objects", values[0])
        with patch.object(clipboard_data, "LIMIT", 2), self.assertRaises(ValueError):
            clipboard_data.unpack("objects", values[0])

    @unittest.skipUnless(os.name == "nt", "Only Windows refuses a file that another process has open")
    def test_busy_profile_key(self):
        rename, refused = os.rename, []

        def busy(*args):
            if not refused:
                refused.append(args)
                raise PermissionError
            rename(*args)

        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "busy")), patch.object(clipboard_data.os, "rename", busy):
            self.assertEqual(clipboard_data.unpack("objects", clipboard_data.pack("objects", {})), {})
        self.assertEqual(len(refused), 1)

    def test_two_servers(self):
        controls = '<PictureDecoration name="Знак" id="1"><Picture><xr:Abs>Picture.png</xr:Abs></Picture></PictureDecoration>'
        left, right = project(self.src, controls), project(self.dst)
        origin = left["path"] + "/Ext/Form.xml"
        form = right["path"] + "/Ext/Form.xml"
        picture = "/Items/Знак/Picture.png"
        write(self.src, origin[:-4] + picture, "picture")
        old, new = (f'Documents/{case["doc"]}.xml' for case in (left, right))
        with reader(self.dst) as url:
            with reader(self.src) as source:
                def snapshot(rel, **args):
                    return post(source, "preview", path=rel, changes={}, revision=project_writes.digest(
                        (self.src / rel).read_bytes()), **args)
                items = snapshot(old, copyMembers=["0.0.1.0"])["items"]
                control = snapshot(origin, copyItems=["Знак"])["paste"]
                data = post(source, "objects", op="copy", path=CONFIG, items=[dict(kind="Document", name=left["doc"])])
            rev = lambda rel: project_writes.digest((self.dst / rel).read_bytes())
            post(url, "save", path=new, revision=rev(new), changes={}, structure=dict(
                add=[dict(items[0], parent="0.0", token=str(uuid4()))]))
            self.assertIn(left["attr"], (self.dst / new).read_text("utf-8-sig"))
            post(url, "save", path=form, revision=rev(form), changes={},
                 structure=dict(formSteps=[dict(element=dict(paste=control))]))
            self.assertTrue((self.dst / (form[:-4] + picture)).is_file())
        with reader(self.dst) as restarted:
            request = dict(path=CONFIG, paste=data["paste"])
            view = post(restarted, "objects", op="preview", **request)
            post(restarted, "objects", op="paste", digest=view["digest"], **request)
        self.assertEqual((self.src / (origin[:-4] + picture)).read_bytes(), (self.dst / (origin[:-4] + picture)).read_bytes())

    def test_f9_warnings(self):
        configuration(self.src, [("DocumentJournal", "Сводный"), ("Document", "Заказ"),
                                 ("AccumulationRegister", "Остатки"), ("HTTPService", "Выгрузка")])
        write(self.src, object_path("HTTPService", "Выгрузка"),
              descriptor("HTTPService", "Выгрузка", properties="<RootURL>api</RootURL>"))
        journal(self.src)
        write(self.src, "AccumulationRegisters/Остатки.xml", descriptor("AccumulationRegister", "Остатки"))
        url = self.enterContext(reader(self.src))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport=dict(width=1120, height=720))
        page.goto(url)
        tree = page.locator("#tree")
        for name, message in (("Сводный", "Сводный1.Объём"), ("Остатки", "вместе с документом"),
                              ("Выгрузка", "Выгрузка1")):
            page.fill("#filter", name)
            tree.get_by_text(name, exact=True).first.click()
            page.click("#locate")
            tree.focus()
            page.keyboard.press("F9")
            expect(page.locator("#wsFields")).to_contain_text(message)
            if name == "Сводный":
                expect(page.locator("#wsApply")).to_have_text("Вставить без них")
            elif name == "Выгрузка":
                expect(page.locator("#wsFields")).to_contain_text("Корневой URL")
                page.fill("#treeCopyName", "Доставка")
                page.click("#wsApply")
                expect(page.locator("#wsFields")).to_contain_text("Доставка")
                self.assertFalse((self.src / object_path("HTTPService", "Доставка")).exists())
            else:
                expect(page.locator("#wsApply")).to_be_hidden()
                expect(page.locator("#wsFields")).not_to_contain_text("Нельзя удалить")
                expect(page.locator("#wsFields")).not_to_contain_text("Остатки1")
            if shots := os.getenv("BT_COPY_SHOTS"):
                for theme in ("light", "dark"):
                    page.evaluate("theme => ideTheme.set(theme)", theme)
                    page.screenshot(path=Path(shots) / f"{name}-{theme}.png")
            if name == "Выгрузка":
                page.click("#wsApply")
                expect(tree.get_by_text("Доставка", exact=True)).to_be_visible()
                self.assertEqual(xml(self.src / object_path("HTTPService", "Доставка")).findtext(".//RootURL"), "Доставка")
            else:
                page.click("#wsCancel")

    def test_navigator(self):
        sample(self.src, "<BasedOn><xr:Item>Document.Заказ</xr:Item></BasedOn>")
        url = self.enterContext(reader(self.src))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport=dict(width=1320, height=830), permissions=["clipboard-read", "clipboard-write"])
        page.goto(url)
        tree = page.locator("#tree")

        def open_result(name):
            tree.get_by_text(name, exact=True).first.click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=MOD if name == "Обмен" else CAT)
            page.click("#locate")
            tree.focus()

        def select(name):
            page.fill("#filter", name)
            open_result(name)

        select("Товары")
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов")
        page.keyboard.press("ControlOrMeta+v")
        expect(page.locator("#wsApply")).to_have_text("Вставить без них")
        expect(page.locator("#wsFields")).to_contain_text("Document.Заказ")
        if shots := os.getenv("BT_COPY_SHOTS"):
            for theme in ("light", "dark"):
                page.evaluate("theme => ideTheme.set(theme)", theme)
                page.screenshot(path=Path(shots) / (theme + ".png"))
        page.click("#wsCancel")
        self.assertFalse((self.src / "Catalogs/Товары1.xml").exists())
        tree.get_by_text("Товары", exact=True).first.click(button="right")
        page.locator("#context").get_by_role("menuitem", name="Вставить", exact=True).click()
        page.click("#wsApply")
        expect(tree.get_by_text("Товары1", exact=True)).to_be_visible()
        tree.get_by_text("Товары1", exact=True).click(button="right")

        # Start the next search while undo is still waiting for the server.
        def search_before_reply(route):
            response = route.fetch()
            page.fill("#filter", "Обмен")
            route.fulfill(response=response)

        page.route("**/api/objects", search_before_reply, times=1)
        page.locator("#context").get_by_role("menuitem", name="Отменить вставку").click()
        expect(page.locator("#status")).to_contain_text("Вставка отменена")
        self.assertEqual(page.input_value("#filter"), "Обмен")
        self.assertFalse((self.src / "Catalogs/Товары1.xml").exists())
        expect(tree.get_by_text("Товары1", exact=True)).to_have_count(0)
        open_result("Обмен")
        requests = []
        page.on("request", lambda req: requests.append(req.post_data_json) if req.url.endswith("/api/objects") else None)
        page.keyboard.press("F9")
        page.fill("#treeCopyName", "ОбменДанными")
        page.click("#wsApply")
        expect(tree.get_by_text("ОбменДанными", exact=True)).to_be_visible()
        self.assertEqual(requests[0]["op"], "preview")
        self.assertTrue(all("paste" not in req and req["duplicate"] == ITEMS[0] for req in requests))
        select("Обмен")
        tree.get_by_text("ОбменДанными", exact=True).first.click(modifiers=["ControlOrMeta"])
        tree.focus()
        page.keyboard.press("ControlOrMeta+c")
        page.keyboard.press("ControlOrMeta+v")
        expect(page.locator("#wsFields")).to_contain_text("Обмен1")
        expect(page.locator("#wsFields")).to_contain_text("ОбменДанными1")
        page.click("#wsCancel")
        select("Товары")
        # Only the visible rows are drawn, and an open branch of the catalog moves the next one below them.
        tree.evaluate("node => { node.scrollTop = node.scrollHeight; }")
        tree.get_by_text("Заказы", exact=True).first.click(modifiers=["ControlOrMeta"])
        tree.focus()
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 2")
        tree.get_by_text("Справочники", exact=True).first.click(button="right")
        page.locator("#context").get_by_role("menuitem", name="Вставить", exact=True).click()
        expect(page.locator("#wsFields")).to_contain_text("Заказы1")
        page.click("#wsApply")
        expect(tree.get_by_text("Заказы1", exact=True)).to_be_visible()
        expect(tree.get_by_text("Товары1", exact=True)).to_be_visible()
        # Undo with an open copy closes its tab, makes the neighbouring one active and still returns to the owner.
        self.assertTrue(page.evaluate("tabs.some(t => t.path === 'CommonModules/Обмен/Ext/Module.bsl')"))
        tree.get_by_text("Заказы1", exact=True).click()
        page.wait_for_function("() => active?.ready && active.path === 'Catalogs/Заказы1.xml'")
        tree.get_by_text("Заказы1", exact=True).click(button="right")
        page.locator("#context").get_by_role("menuitem", name="Отменить вставку").click()
        expect(page.locator("#status")).to_contain_text("Вставка отменена")
        expect(tree.get_by_text("Заказы1", exact=True)).to_have_count(0)
        self.assertFalse(page.evaluate("tabs.some(t => t.path === 'Catalogs/Заказы1.xml')"))
        # The tab to the left becomes active, as on ordinary closing of a tab.
        page.wait_for_function("path => active?.ready && active.path === path", arg=MOD)
        self.assertTrue(page.evaluate("""() => {
            const project = pathOf(selected)[0];
            return selected === (project.byPath.get('Configuration.xml') || project);
        }"""))
        # With the tree linked to the editor the neighbouring tab must not clear a search started during undo.
        page.evaluate("$('linkWithEditor').click()")
        self.assertEqual(page.evaluate("$('linkWithEditor').ariaPressed"), "true")
        select("Товары")
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов")
        page.keyboard.press("ControlOrMeta+v")
        page.click("#wsApply")
        tree.get_by_text("Товары1", exact=True).click()
        page.wait_for_function("() => active?.ready && active.path === 'Catalogs/Товары1.xml'")
        tree.get_by_text("Товары1", exact=True).click(button="right")
        page.route("**/api/objects", search_before_reply, times=1)
        page.locator("#context").get_by_role("menuitem", name="Отменить вставку").click()
        expect(page.locator("#status")).to_contain_text("Вставка отменена")
        page.wait_for_function("() => active?.ready && active.path !== 'Catalogs/Товары1.xml'")
        self.assertEqual(page.input_value("#filter"), "Обмен")
