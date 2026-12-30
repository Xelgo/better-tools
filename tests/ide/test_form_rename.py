"""A control, its pictures and selected module references share one form draft."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import expect, project, reader, sync_playwright
from app import Conflict, commit, revision, save
from form_elements import DATA_PATHS, attribute_step, update_attribute
from form_rename import rename
from incremental import VersionIndex, zip_steps
from language import using
from metadata import Dump, xml
from properties import inspect_xml, patch_xml
from storage import runtime, workspace_scope
from test_form_elements import OUTSIDE, TABLE

ITEMS = TABLE.format(path="Объект.Строки").replace(
    "</SearchStringAddition>", '<ContextMenu name="СтрокиСтрокаПоискаКонтекстноеМеню" id="60"/></SearchStringAddition>'
) + OUTSIDE + """
<PictureDecoration name="Знак" id="61"><Picture><xr:Abs>Picture.png</xr:Abs></Picture>
<ExtendedTooltip name="ЗнакРасширеннаяПодсказка" id="62"/></PictureDecoration>"""
CODE = """Процедура СтрокиПриИзменении(Элемент)
    Элементы.Строки.Видимость = Истина;
    Элементы["Строки"].Доступность = Ложь;
    ThisObject.Items.Строки.SetFocus();
    ЭтотОбъект.Элементы.строки.Обновить();
    Сообщить("Строки");
    // Элементы.Строки
КонецПроцедуры
"""
# The owner descriptor gains a field: the form panes show the new composition of the related attribute.
OWNER_FIELDS = [('0b4b9f0c-5f4a-4b3b-9a9e-2f6a6f2a1c11', "Новый"),
                ('7d3e6a52-1c4f-4d9b-8f0a-6b5c2e1d4a73', "Ещё")]
# Two tables of the owner share the column name: a row is the same only by its full data path.
OWNER_TABLES = [("Первая", "3f0c1a7e-8b52-4d61-9c34-5a7e2b6d0f18", "8e5b2d41-6a97-4c03-b8f2-1d4e7a9c6b25"),
                ("Вторая", "6a1d9c24-7e30-4b85-a1f6-2c8d5e0b7a94", "c4e8f13a-2b76-4d90-8a5e-9f3c6b1d7e42")]


class RenameItem(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = temp / "Проект"
        self.form = project(self.root, ITEMS)["path"]
        self.rel = self.form + "/Ext/Form.xml"
        self.file = self.root / self.rel
        self.module = self.file.with_suffix("") / "Module.bsl"
        self.module.write_bytes(CODE.replace("\n", "\r\n").encode("utf-8-sig"))
        self.dump = Dump(self.root)
        self.steps = []
        self.body = dict(path=self.rel, revision=revision(self.file.read_bytes()),
                         changes={}, structure=dict(formSteps=self.steps))

    def review(self, name, new):
        spec = dict(name=name, newName=new)
        self.steps.append(dict(renameItem=spec))
        doc = save(self.dump, self.body, True)
        review = doc["renameReview"]
        spec.update(moduleRevision=review["revision"], selected=[])
        return spec, review

    def test_attribute_and_column_paths(self):
        def layout(owner, column):
            return f"""<Form xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:d="settings">
<ChildItems><Table name="Grid" id="1"><DataPath>{owner}</DataPath>
<RowPictureDataPath>~{owner}.{column}</RowPictureDataPath></Table>
<Table name="Вторая" id="2"><DataPath>{owner}</DataPath></Table>
<Table name="Другая" id="3"><DataPath>Другие</DataPath></Table>
<InputField name="Цвет" id="4"><DataPath>  ~{owner}[0].{column}[1].Код  </DataPath>
<ChoiceParameterLinks><Link><DataPath>Items.grid.CurrentData.{column}</DataPath></Link>
<Link><DataPath>Элементы.Вторая.ТекущиеДанные.{column}.Имя</DataPath></Link>
<Link><DataPath>Items.Другая.CurrentData.Цвет</DataPath></Link>
<Link><DataPath>Строки2.Цвет</DataPath></Link></ChoiceParameterLinks></InputField></ChildItems>
<Attributes><Attribute name="{owner}" id="1"><Type><Type>v8:ValueTable</Type></Type>
<Columns><Column name="{column}" id="1"><Type><Type>xs:string</Type></Type></Column>
<AdditionalColumns note="table='Строки.Иное'" table = '{owner}.Часть'/></Columns>
<UseAlways><Field>~{owner}.{column}</Field></UseAlways></Attribute>
<ConditionalAppearance><d:item><d:selection><d:field>Строки</d:field></d:selection>
<d:left xsi:type="d:Field">{owner}[2].{column}</d:left><d:right xsi:type="d:Field">{owner}</d:right>
<d:value xsi:type="d:Field">{owner}.{column}</d:value><d:value xsi:type="xs:string">Строки.Цвет</d:value>
<d:right xsi:type="xs:string">Строки.Цвет</d:right></d:item></ConditionalAppearance></Attributes>
<BaseForm><DataPath>Строки.Цвет</DataPath></BaseForm></Form>""".replace("\n", "\r\n").encode("utf-8-sig")

        raw = layout("Строки", "Цвет")
        for spec, expected in [(dict(name="Строки", newName="Данные"), layout("Данные", "Цвет")),
                               (dict(table="Строки", name="Цвет", newName="Тон"), layout("Строки", "Тон"))]:
            self.assertEqual(update_attribute(raw, spec, False, self.dump.support, 1)[0], expected)

    def test_schema_data_paths(self):
        schema = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c/form_schema.json"
        profiles = json.loads(schema.read_text(encoding="utf8"))
        paths = {key for profile in profiles.values() for _, fields in profile["types"].values()
                 for key, (kind, _) in fields.items() if kind == "LFEDataPath"}
        self.assertEqual(DATA_PATHS, paths)
        for key in paths:
            with self.subTest(key=key):
                raw = (f'<Form><{key}>итог</{key}><Attributes><Attribute name="Итог" id="1"/>'
                       '</Attributes><BaseForm><ReportResult>Итог</ReportResult></BaseForm></Form>').encode()
                spec = dict(name="Итог")
                with self.assertRaisesRegex(ValueError, key):
                    update_attribute(raw, spec, True, self.dump.support, 1)
                result, _ = update_attribute(raw, dict(spec, newName="Сводка"), False, self.dump.support, 1)
                self.assertEqual(result, raw.replace("итог".encode(), "Сводка".encode())
                                 .replace('name="Итог"'.encode(), 'name="Сводка"'.encode()))

    def test_entities_and_named_owner(self):
        raw = """<Form><ChildItems><Table name="Строки"><DataPath>&#1058;</DataPath></Table>
<InputField name="Цена"><ChoiceParameterLinks><Link>
<DataPath> &#32;Т[&quot;а&amp;б&quot;].&#x41A;.Цена </DataPath>
<DataPath>Items.Строки.CurrentData.К</DataPath></Link></ChoiceParameterLinks></InputField></ChildItems>
<Attributes><Attribute name="Т" id="1"><Type><Type>v8:ValueTable</Type></Type>
<Columns><Column name="К" id="1"/></Columns></Attribute></Attributes></Form>""".encode()
        spec = dict(table="Т", name="К")
        with self.assertRaisesRegex(ValueError, '"Цена".*DataPath'):
            update_attribute(raw, spec, True, self.dump.support, 1)
        result, _ = update_attribute(raw, dict(spec, newName="Сумма"), False, self.dump.support, 1)
        self.assertEqual(result, raw.replace(b"&#x41A;", "Сумма".encode()).replace("К".encode(), "Сумма".encode()))
        result, _ = update_attribute(raw, dict(name="Т", newName="Данные"), False, self.dump.support, 1)
        self.assertEqual(result, raw.replace(b"&#1058;", "Данные".encode()).replace("Т".encode(), "Данные".encode()))

    def test_delete_only_when_no_reference_survives(self):
        attr = ('<Attribute name="Т" id="1"><Type><Type>v8:ValueTable</Type></Type>'
                '<Columns><Column name="К" id="1"/></Columns><UseAlways><Field>~Т.Поле</Field></UseAlways></Attribute>')
        for link, place, spec in [
            ("<DataPath>т[0]</DataPath>", "DataPath", dict(name="Т")),
            ("<RowPictureDataPath>~Т.К</RowPictureDataPath>", "RowPictureDataPath", dict(name="Т")),
            ('<ConditionalAppearance><right xsi:type="d:Field">Т</right></ConditionalAppearance>',
             "условное оформление", dict(name="Т")),
            ('<ConditionalAppearance><value xsi:type="d:Field">Т</value></ConditionalAppearance>',
             "условное оформление", dict(name="Т")),
            ('<Attribute name="Другой"><Columns><AdditionalColumns table="&#1058;.Часть"/></Columns></Attribute>',
             '"Другой".*дополнительные колонки', dict(name="Т")),
            ('<DataPath>Items.А.CurrentData.К</DataPath>', "Items.А.CurrentData.К", dict(name="К", table="Т")),
        ]:
            grid = '<ChildItems><Table name="А"><DataPath>Т</DataPath></Table></ChildItems>' if "table" in spec else ""
            raw = f'<Form xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">{grid}<Attributes>{attr}{link}</Attributes></Form>'
            with self.subTest(place=place), self.assertRaisesRegex(ValueError, place):
                update_attribute(raw.encode(), spec, True, self.dump.support, 1)
        raw = f"<Form><Attributes>{attr}</Attributes></Form>".encode()
        self.assertEqual(update_attribute(raw, dict(name="Т"), True, self.dump.support, 1)[0],
                         b"<Form><Attributes></Attributes></Form>")

    def test_english_error_keeps_attribute_path(self):
        raw = ('<Form><Attributes><Attribute name="Заказ" id="1"/>'
               '<Attribute name="Строки" id="2"><Columns><AdditionalColumns table="Заказ.Товары"/>'
               '</Columns></Attribute></Attributes></Form>').encode()
        with using("en"), self.assertRaises(ValueError) as error:
            update_attribute(raw, dict(name="Заказ"), True, self.dump.support, 1)
        self.assertEqual(str(error.exception), 'Attribute used on the form ("Строки", additional columns) — Заказ.Товары')

    def test_shorten_imported_names(self):
        old = "А" * 81
        raw = f'<Form><ChildItems><InputField name="{old}" id="1"/></ChildItems></Form>'.encode()
        spec = dict(name=old, newName="Поле")
        self.assertEqual(rename(self.dump, self.rel, raw, spec, self.dump.support, 1)[0],
                         raw.replace(old.encode(), "Поле".encode()))
        raw = (f'<Form><Attributes><Attribute name="{old}" id="1"><Type><Type>v8:ValueTree</Type></Type>'
               f'<Columns><Column name="{old}" id="1"/></Columns></Attribute></Attributes></Form>').encode()
        scalar = f'<Form><Attributes><Attribute name="{old}" id="1"><Type><Type>xs:string</Type></Type></Attribute></Attributes></Form>'
        changed, _ = attribute_step(scalar.encode(), dict(name=old, type="boolean"), None, True, self.dump.support, 1)
        self.assertEqual(xml(changed).findtext("Attributes/Attribute/Type/Type"), "xs:boolean")
        for args in (spec, dict(spec, table=old)):
            result, _ = update_attribute(raw, args, False, self.dump.support, 1)
            self.assertEqual(result.count(old.encode()), 1)
            with self.assertRaisesRegex(ValueError, "80"):
                update_attribute(raw, dict(args, newName=old + "Б"), False, self.dump.support, 1)

    def test_links_and_companions(self):
        raw = (f'<Form xmlns="urn:form" xmlns:xr="urn:xr"><ChildItems>{ITEMS}'
               '<InputField name="Ячейка" id="63"><DataPath>Items.Строки.CurrentData.Цена</DataPath>'
               '<ChoiceParameterLinks><Link><DataPath>Элементы.строки.ТекущиеДанные.Цена</DataPath></Link></ChoiceParameterLinks>'
               '<Events><Event name="OnChange">Строки</Event></Events></InputField></ChildItems>'
               '<Commands><Command name="Строки" id="1"><CurrentRowUse>Use</CurrentRowUse>'
               '<AssociatedTableElementId>Строки</AssociatedTableElementId></Command></Commands>'
               '<Attributes><Attribute name="Строки" id="1"><Settings><UserSettingsGroup>Строки</UserSettingsGroup>'
               '<CustomSettingsFolder>Строки</CustomSettingsFolder><GroupList>Строки</GroupList></Settings></Attribute></Attributes>'
               '</Form>').encode("utf-8-sig")
        result, _ = rename(self.dump, self.rel, raw, dict(name="Строки", newName="Состав"), self.dump.support, 1)
        expected = raw.decode().replace("Строки", "Состав").replace("строки", "Состав")
        for keep in ('Объект.Строки', '>Строки</Event>', 'Command name="Строки"', 'Attribute name="Строки"'):
            expected = expected.replace(keep.replace("Строки", "Состав"), keep)
        self.assertEqual(result, expected.encode())
        self.assertEqual(xml(result).findtext(".//CurrentRowUse"), "Use")

    def test_mobile_bar_and_conditional_appearance(self):
        raw = """<Form xmlns:xr="xr" xmlns:xsi="xsi" xmlns:dcsset="settings">
            <MobileDeviceCommandBarContent><xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>
            <xr:Value xsi:type="xs:string">Печать</xr:Value></xr:Item></MobileDeviceCommandBarContent>
            <ChildItems><Button name="Печать" id="27"><CommandName>Form.Command.Вывести</CommandName></Button>
            <InputField name="Код" id="4"/></ChildItems>
            <Attributes><ConditionalAppearance><dcsset:item><dcsset:selection>
            <dcsset:item><dcsset:field>Код</dcsset:field></dcsset:item>
            <dcsset:item><dcsset:field>КодТовара</dcsset:field></dcsset:item></dcsset:selection>
            <dcsset:filter><dcsset:item><dcsset:field>Код</dcsset:field></dcsset:item></dcsset:filter>
            </dcsset:item></ConditionalAppearance></Attributes></Form>""".encode("utf-8-sig")
        for name, new in (("Печать", "Выполнить"), ("Код", "Новый")):
            raw, _ = rename(self.dump, self.rel, raw, dict(name=name, newName=new), self.dump.support, 1)
        root = xml(raw)
        self.assertEqual(root.findtext("MobileDeviceCommandBarContent/Item/Value"), "Выполнить")
        self.assertEqual([f.text for f in root.iter("field")], ["Новый", "КодТовара", "Код"])
        refs = [n["id"] for n in inspect_xml(raw)["nodes"] if n.get("orderGroup")]
        result = xml(patch_xml(raw, {}, remove_items=refs))
        self.assertIsNone(result.find("MobileDeviceCommandBarContent"))
        self.assertEqual(len(result.findall(".//selection/item")), 1)
        self.assertEqual([f.text for f in result.iter("field")], ["КодТовара", "Код"])
        # Without fields the rule would paint the whole form.
        single = raw.replace("КодТовара".encode(), "Новый".encode())
        self.assertIsNone(xml(patch_xml(single, {}, remove_items=refs)).find("Attributes/ConditionalAppearance"))
        rule = "<dcsset:item><dcsset:selection/></dcsset:item></ConditionalAppearance>"
        both = xml(patch_xml(single.replace(b"</ConditionalAppearance>", rule.encode()), {}, remove_items=refs))
        self.assertEqual(len(both.findall("Attributes/ConditionalAppearance/item")), 1)

    def test_validation_and_extension(self):
        base = '<ChildItems><UsualGroup name="Основа" id="1"/></ChildItems>'
        raw = ('<Form>' + base.replace("</ChildItems>", '<Page name="Своя" id="2"/></ChildItems>') +
               '<BaseForm>' + base + '</BaseForm></Form>').encode()

        def change(name, new):
            return rename(self.dump, self.rel, raw, dict(name=name, newName=new), self.dump.support, 1)[0]
        with self.assertRaisesRegex(ValueError, "основной форме"):
            change("Основа", "Новое")
        for bad in ("основа", "1Номер", "а-б", "а" * 81, "../Имя"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                change("Своя", bad)
        self.assertEqual(change("Своя", "Своя_2"), raw.replace("Своя".encode(), "Своя_2".encode()))
        raw = self.file.read_bytes()
        for bad in ("знакрасширеннаяподсказка", "поле", "СтрокиСтрокаПоиска"):
            with self.assertRaisesRegex(ValueError, "занято"):
                change("Добавить", bad)
        raw = raw.replace("Поле".encode(), "НоваяСтрокаПоискаКонтекстноеМеню".encode())
        with self.assertRaisesRegex(ValueError, "занято"):
            change("Строки", "Новая")

    def test_locked_module(self):
        real = self.dump.permission
        original = self.file.read_bytes()
        with patch.object(self.dump, "permission", side_effect=lambda rel, *a: (0, "") if rel.endswith(".bsl") else real(rel, *a)):
            spec, review = self.review("Строки", "Состав")
            self.assertTrue(review["locked"])
            self.assertEqual(len(review["rows"]), 5)
            spec["selected"] = [0]
            with self.assertRaisesRegex(ValueError, "заблокирован"):
                save(self.dump, self.body)
            self.assertEqual(self.file.read_bytes(), original)
            spec["selected"] = []
            save(self.dump, self.body)
            self.assertIn("Элементы.Строки", self.module.read_text("utf-8-sig"))

    def test_module_changed_after_review(self):
        spec, _ = self.review("Строки", "Состав")
        spec["selected"] = [0, 1, 3]
        text = CODE.replace('    Элементы["Строки"].Доступность = Ложь;\n', '')
        text = text.replace("    Элементы.", "    Элементы.Строки.Обновить();\n    Элементы.")
        text = ("// правка\n" + text).replace("\n", "\r\n")
        self.module.write_bytes(text.encode("utf-8-sig"))
        self.review("Знак", "Логотип")
        saved = save(self.dump, self.body)
        self.assertEqual(saved["skippedReferences"], ['"Строки" (строка 3)'])
        expected = text.replace("Строки.Видимость", "Состав.Видимость").replace(".строки.", ".Состав.")
        self.assertEqual(self.module.read_bytes(), expected.encode("utf-8-sig"))
        self.assertIsNotNone(xml(self.file).find('ChildItems/Table[@name="Состав"]'))

    def test_changed_number_of_identical_lines(self):
        line = "Элементы.Строки.Обновить();\r\n"
        self.module.write_bytes((line * 2).encode("utf-8-sig"))
        spec, _ = self.review("Строки", "Состав")
        spec["selected"] = [0]
        self.module.write_bytes(line.encode("utf-8-sig"))
        saved = save(self.dump, self.body)
        self.assertEqual(saved["skippedReferences"], ['"Строки" (строка 1)'])
        self.assertEqual(self.module.read_bytes(), line.encode("utf-8-sig"))

    def test_possible_references(self):
        text = """Процедура Проверить(Элементы)
    Элементы.Строки.Обновить();
    ЭтаФорма.Элементы.Строки.Обновить();
КонецПроцедуры
Процедура Обновить()
    Перем Items;
    Items["Строки"].Refresh();
    Форма.Элементы.Строки.Обновить();
    Элементы.Группа.ПодчиненныеЭлементы.Строки.Обновить();
КонецПроцедуры"""
        self.module.write_bytes(text.encode("utf-8-sig"))
        _, review = self.review("Строки", "Состав")
        self.assertEqual([r["certain"] for r in review["rows"]], [False, True, False, False, False])

    def test_sequential_edits_and_strings(self):
        text = ('// Элементы.Строки\nДругая.Элементы.Строки = Items . Строки;\r\n'
                'Элементы.СтрокиСтрокаПоиска; Сообщить("Строки и ""Строки""");\n'
                'Элементы.Строки2; Items [ "Строки" ];')
        self.module.write_bytes(text.encode("utf-8-sig"))
        step, review = self.review("Строки", "Состав")
        self.assertEqual([r["certain"] for r in review["rows"]], [False, True, True, False, False, True])
        step["selected"] = [1, 2, 4, 5]
        second, review = self.review("Состав", "Данные")
        self.assertEqual(len(review["rows"]), 4)
        second["selected"] = [0, 3]
        save(self.dump, self.body)
        expected = (text.replace("Items . Строки", "Items . Данные").replace("СтрокиСтрока", "СоставСтрока")
                    .replace('""Строки""', '""Состав""').replace('[ "Строки"', '[ "Данные"'))
        self.assertEqual(self.module.read_bytes(), expected.encode("utf-8-sig"))

    def test_picture_and_module_rollback(self):
        workspace = self.root.parent / "РабочаяОбласть"
        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(workspace), state={"projects": []})))
        folder = self.module.parent / "Items" / "Знак"
        folder.mkdir(parents=True)
        picture = folder / "Picture.png"
        picture.write_bytes(b"image")
        (folder / ".DS_Store").write_bytes(b"extra")
        self.module.write_bytes("Элементы.Знак".encode())
        spec, _ = self.review("Знак", "Логотип")
        spec["selected"] = [0]
        target = folder.with_name("Логотип")
        target.mkdir()
        (target / picture.name).write_bytes(b"old")

        def fail_form(dump, rel, *args):
            if rel == self.rel:
                raise Conflict("Изменение формы")
            commit(dump, rel, *args)

        with patch("app.commit", side_effect=fail_form), self.assertRaises(Conflict):
            save(self.dump, self.body)
        self.assertEqual(self.module.read_text("utf8"), "Элементы.Знак")
        self.assertEqual(picture.read_bytes(), b"image")
        self.assertEqual((target / picture.name).read_bytes(), b"old")
        saved = save(self.dump, self.body)
        self.assertEqual(list(saved["pictureStamps"]), [(target / picture.name).relative_to(self.root).as_posix()])
        self.assertEqual((target / picture.name).read_bytes(), b"image")
        self.assertEqual((target / ".DS_Store").read_bytes(), b"extra")
        archived, = runtime(workspace).glob("projects/**/Removed/**/Логотип/Picture.png")
        self.assertEqual(archived.read_bytes(), b"old")
        self.assertFalse(folder.exists())
        self.assertFalse((self.root / ".metadata").exists())
        self.assertEqual(self.module.read_text("utf8"), "Элементы.Логотип")

    def test_partial_load(self):
        descriptor = self.form + ".xml"
        uid = xml(self.root / descriptor)[0].get("uuid")
        _, doc, _, form = self.form.split("/")
        name = f"Document.{doc}.Form.{form}"
        index = VersionIndex('<ConfigDumpInfo><ConfigVersions>'
                             f'<Metadata name="{name}" id="{uid}" configVersion="1"/>'
                             f'<Metadata name="{name}.Form" id="layout" configVersion="1"/>'
                             '</ConfigVersions></ConfigDumpInfo>')
        folder = self.module.parent / "Items"
        for path in ("Знак/Picture.png", "Поле/HeaderPicture.png", "Колонка/FooterPicture.png"):
            file = folder / path
            file.parent.mkdir(parents=True)
            file.write_bytes(path.encode())

        def snapshot():
            return {file.relative_to(self.root).as_posix(): revision(file.read_bytes())
                    for file in [self.root / descriptor, self.file, self.module, *folder.glob("*/*.png")]}

        previous = snapshot()
        self.review("Знак", "Значок")
        self.review("Поле", "Поле2")
        save(self.dump, self.body)
        current = snapshot()
        plan = index.plan(self.root, previous, current)
        self.assertEqual(set(plan.files), {descriptor, self.rel, self.rel[:-4] + "/Module.bsl"})
        self.assertEqual(plan.dependencies, current.keys() - set(plan.files))
        archive = runtime(self.root) / "tmp" / "partial.zip"
        archive.parent.mkdir(parents=True, exist_ok=True)
        zip_steps(self.root, "", doc, plan, current, True, archive, Mock())
        with ZipFile(archive) as packed:
            self.assertEqual(set(packed.namelist()), set(current))
            for old, new in (("Знак/Picture.png", "Значок/Picture.png"), ("Поле/HeaderPicture.png", "Поле2/HeaderPicture.png")):
                self.assertEqual(packed.read(self.rel[:-4] + "/Items/" + new), old.encode())

    def test_existing_handlers(self):
        source = """&НаКлиенте
Асинх Процедура Выбрать(Элемент, Данные, СтандартнаяОбработка)
КонецПроцедуры

&AtClient
Async Procedure Run()
EndProcedure
""".encode("utf-8-sig")
        self.module.write_bytes(source)
        self.file.write_bytes(self.file.read_bytes().replace(
            b'<Commands>', b'<Commands><Command name="Go" id="2"><Action>Run</Action></Command>'))
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.dispatch_event("#panelToggle", "click")
        self.assertIsNone(page.evaluate("""formPropertyGroups.parameters(
            {context: "НаСервере", args: "Отказ, СтандартнаяОбработка"},
            {context: "НаСервере", count: 2, async: true})"""))
        page.select_option("#event-StartChoice", "use:Выбрать")
        expect(page.locator("#bindingMethods option[value='Выбрать']")).to_have_count(1)
        expect(page.locator("#bindCreate")).to_be_disabled()
        expect(page.locator("#bindSignature")).to_contain_text("ДанныеВыбора, СтандартнаяОбработка)")
        expect(page.locator("#bindSignature")).to_contain_text("Асинх")
        expect(page.locator("#bindSignature")).to_contain_text("не вернутся в форму")
        page.click("#wsApply")
        expect(page.locator("#event-StartChoice option").first).to_have_text("Выбрать")
        page.evaluate('formBindings.launch(active, "place", "Go")')
        expect(page.locator("#bindMethod")).to_have_value("Run")
        expect(page.locator("#bindCreate")).to_be_disabled()
        expect(page.locator("#bindSignature")).to_contain_text("Run()")
        page.click("#wsApply")
        expect(page.locator("#outline .part").get_by_text("КнопкаGo", exact=True)).to_be_visible()
        self.assertEqual(self.module.read_bytes(), source)

    def test_focus_after_module_change(self):
        self.file.write_bytes(self.file.read_bytes().replace(
            b'<Commands>', b'<Commands><Command name="Go" id="2"/>'))
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        page.set_default_timeout(8000)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")

        def refresh(row):
            before = row.element_handle()
            source = self.module.read_bytes() + b"\r\n"
            self.module.write_bytes(source)
            page.wait_for_function("""([row, version]) => !row.isConnected &&
                active.doc.bindingInfo.moduleRevision === version""", arg=[before, revision(source)])

        item = page.locator("#outline [data-ref]").first
        item.click()
        item.focus()
        refresh(item)
        expect(item).to_be_focused()
        search = page.locator("#filterOutline")
        search.focus()
        refresh(item)
        expect(search).to_be_focused()
        page.click('#dataTabs [data-pane="Команды"]')
        command = page.locator("#formData [data-field]").filter(has_text="Go")
        command.click()
        expect(command).to_be_focused()
        refresh(command)
        expect(command).to_be_focused()
        page.keyboard.press("Alt+Shift+Delete")
        page.click(".question .yes")
        expect(command).to_have_count(0)

    def owner_form(self):
        """The form and the card of its owner: the branch read after the change reaches the form panes."""
        rel = self.rel.split("/Forms/")[0] + ".xml"
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        page.set_default_timeout(8000)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", rel)
        page.wait_for_function("path => tabs.some(t => t.mode === 'object' && t.path === path && t.ready)",
                               arg=rel)
        page.evaluate("path => window.openReference(path)", self.form + ".xml")
        page.wait_for_function("active?.mode === 'form' && active.ready")
        return page, self.root / rel

    def change_owner(self, page, owner, row, uid, name):
        """The owner descriptor gains a field and the panes wait for it to appear."""
        before = row.element_handle()
        attribute = (f'<Attribute uuid="{uid}"><Properties><Name>{name}</Name><Comment/>'
                     '<Type><Type>xs:string</Type></Type></Properties><ChildObjects/></Attribute>')
        owner.write_bytes(owner.read_bytes().replace(
            b"<ChildObjects>", b"<ChildObjects>" + attribute.encode(), 1))
        page.wait_for_function("""([row, name]) => !row.isConnected &&
            Object.keys(active.doc.formPaths).some(path => path.endsWith('.' + name)) &&
            !!$('formData').querySelector('[data-field="' + row.dataset.field + '"]')""",
                               arg=[before, name])

    def test_focus_after_owner_change(self):
        page, owner = self.owner_form()
        item = page.locator("#formData [data-field]").first
        item.click()
        expect(item).to_be_focused()
        self.change_owner(page, owner, item, *OWNER_FIELDS[0])
        expect(item).to_be_focused()

    def test_filter_keeps_focus_after_owner_change(self):
        page, owner = self.owner_form()
        item = page.locator("#formData [data-field]").first
        search = page.locator("#dataFilter")
        search.focus()
        expect(search).to_be_focused()
        self.change_owner(page, owner, item, *OWNER_FIELDS[1])
        expect(search).to_be_focused()

    def test_focus_after_column_removal(self):
        owner = self.root / (self.rel.split("/Forms/")[0] + ".xml")

        def section(name, uid, column):
            return (f'<TabularSection uuid="{uid}"><Properties><Name>{name}</Name><Comment/></Properties>'
                    f'<ChildObjects><Attribute uuid="{column}"><Properties><Name>Количество</Name>'
                    '<Comment/><Type><Type>xs:string</Type></Type></Properties><ChildObjects/></Attribute>'
                    '</ChildObjects></TabularSection>')

        removed = section(*OWNER_TABLES[0])
        owner.write_bytes(owner.read_bytes().replace(
            b"<ChildObjects>", ("<ChildObjects>" + removed + section(*OWNER_TABLES[1])).encode(), 1))
        page, owner = self.owner_form()
        # The fields of the owner appear when the attribute and its tables are expanded.
        page.evaluate("""() => {
            const open = active.openFields ??= new Set();
            const main = active.doc.nodes.find(node => node.kind === "Attribute" && node.parent === "0").name;
            open.add(main);
            for (const name of ["Первая", "Вторая"]) open.add(main + "." + name);
            paintOutline(active);
        }""")
        row = page.locator('#formData [data-form-path$=".Первая.Количество"] button[data-field]')
        other = page.locator('#formData [data-form-path$=".Вторая.Количество"] button[data-field]')
        expect(row).to_have_count(1)
        expect(other).to_have_count(1)
        self.assertTrue(page.evaluate(
            "name => Object.keys(active.doc.formPaths).some(path => path.endsWith(name))",
            ".Первая.Количество"))
        row.click()
        expect(row).to_be_focused()
        before = row.element_handle()
        owner.write_bytes(owner.read_bytes().replace(removed.encode(), b""))
        page.wait_for_function("""([row, name]) => !row.isConnected &&
            !Object.keys(active.doc.formPaths).some(path => path.endsWith(name))""",
                               arg=[before, ".Первая.Количество"])
        expect(row).to_have_count(0)
        expect(other).to_have_count(1)
        expect(other).not_to_be_focused()
        self.assertTrue(page.evaluate("document.activeElement === document.body"))

    def test_command_action_and_removal(self):
        self.file.write_bytes(self.file.read_bytes().replace(
            b'<Commands>', b'<Commands><Command name="Go" id="2"><Action>Gone</Action></Command>').replace(
            b'<ChildItems>', b'<ChildItems><Button name="RunButton" id="95"><CommandName>Form.Command.Go</CommandName></Button>', 1))
        self.module.write_text("&AtClient\nProcedure Run(Command)\nEndProcedure\n"
                               "&AtServer\nProcedure Server(Command)\nEndProcedure\n", "utf-8-sig")
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        page.set_default_timeout(8000)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")
        page.click('#dataTabs [data-pane="Команды"]')
        command = page.locator("#formData [data-field]").get_by_text("Go", exact=True)
        page.click('#formData [data-handler="Gone"]')
        expect(page.locator("#questionText")).to_contain_text("Gone")
        self.assertEqual(page.evaluate("active.mode"), "form")
        page.click(".question .yes")
        command.click()
        page.keyboard.press("F2")
        field = page.locator('#palette [data-key="Action"] input')
        expect(field).to_be_focused()
        field.fill("")
        field.press("Enter")
        expect(page.locator('#formData [data-handler="Gone"]')).to_have_count(0)
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertIsNone(xml(self.file.read_bytes()).find("Commands/Command[@name='Go']/Action"))
        picker = page.locator('#palette [data-key="Action"] select')
        expect(picker.locator("option[value=Server]")).to_have_count(0)
        row_picker = page.get_by_label("Выбрать обработчик · Go", exact=True).and_(page.locator("#formData select"))
        row_picker.focus()
        row_picker.select_option("Run")
        expect(page.locator('#formData [data-handler="Run"]')).to_be_visible()
        command.dblclick()
        page.wait_for_function("active.mode==='bsl' && editor.getPosition().lineNumber===2")
        page.evaluate("editor.setValue(editor.getValue().replace('Run(', 'Next('))")
        page.click("#formDesign")
        command.click()
        page.keyboard.press("F12")
        expect(page.locator("#questionText")).to_contain_text("Run")
        page.click(".question .yes")
        picker.select_option("Next")
        expect(page.locator('#formData [data-handler="Next"]')).to_be_visible()
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving && !active.moduleTab.dirty")
        self.assertEqual(xml(self.file.read_bytes()).findtext("Commands/Command[@name='Go']/Action"), "Next")
        source = self.module.read_bytes()
        command.click(button="right")
        page.locator("#context button").filter(has_text="Удалить").click()
        expect(page.locator("#questionText")).to_contain_text("RunButton")
        page.keyboard.press("Escape")
        command.click()
        page.keyboard.press("Alt+Shift+Delete")
        page.click(".question .yes")
        expect(command).to_have_count(0)
        page.click("#undoDraft")
        expect(command).to_be_visible()
        page.click("#redoDraft")
        expect(command).to_have_count(0)
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        root = xml(self.file.read_bytes())
        self.assertIsNone(root.find("Commands/Command[@name='Go']"))
        self.assertEqual(root.findtext(".//Button[@name='RunButton']/CommandName"), "0")
        self.assertEqual(self.module.read_bytes(), source)
        page.reload()
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")
        page.click('#dataTabs [data-pane="Команды"]')
        expect(command).to_have_count(0)

    def test_editor(self):
        self.check_editor(from_module=False)

    def test_save_from_module(self):
        self.check_editor(from_module=True)

    def check_editor(self, from_module):
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        part("Строки").click()
        page.keyboard.press("F2")
        page.fill("#formItemName", "Состав")
        page.click("#wsApply")
        uses = page.locator("#formItemUses input")
        expect(uses).to_have_count(5)
        self.assertEqual([u.is_checked() for u in uses.all()], [True] * 4 + [False])
        expect(page.locator("#formItemUses")).to_contain_text("возможно")
        uses.nth(1).uncheck()
        page.click("#wsApply")
        expect(part("Состав")).to_be_visible()
        page.click("#undoDraft")
        expect(part("Строки")).to_be_visible()
        self.assertFalse(page.evaluate("active.dirty"))
        self.assertEqual(self.module.read_text("utf-8-sig"), CODE)
        page.click("#redoDraft")
        expect(part("Состав")).to_be_visible()
        part("Добавить").click()
        if not page.locator("#palette").is_visible():
            page.dispatch_event("#panelToggle", "click")
        page.locator('button[title="Переименовать"]').filter(has_text="Добавить").click()
        page.fill("#formItemName", "Вставить")
        page.click("#wsApply")
        expect(part("Вставить")).to_be_visible()
        page.click("#formModule")
        page.wait_for_function("active?.ready && active.mode === 'bsl'")
        edited = "// правка\n" + CODE.replace("    ThisObject.Items.Строки.SetFocus();\n", "")
        page.evaluate("text => active.model.setValue(text)", edited)
        page.wait_for_function("active.dirty")
        if not from_module:
            page.click("#formDesign")
            expect(part("Вставить")).to_be_visible()
        # An external form can return build progress alongside the skipped references.
        progress = page.evaluate('api("progress")')

        def with_progress(route):
            response = route.fetch()
            route.fulfill(response=response, json={**response.json(), "build": progress})

        page.route("**/api/save", with_progress, times=2)
        page.click("#save")
        page.wait_for_function("saveTargets(active).every(t => !t.dirty && !t.saving)")
        self.assertEqual(page.evaluate("active.mode"), "bsl" if from_module else "form")
        warning = '"Строки" (строка 4)'
        status = page.locator("#status")
        expect(status).to_contain_text(warning)
        page.evaluate("mark(active)" if from_module else "paintDocument(active)")
        expect(status).to_contain_text(warning)
        # The build of an external form ends after the warning is shown.
        page.evaluate("""() => {
            const job = {chainId: "build", build: true, message: "Сборка"};
            projects.progress({...job, state: "running"});
            projects.progress({...job, state: "done", message: "Файл собран"});
        }""")
        expect(page.locator("#wsProgress")).to_have_attribute("title", "Файл собран")
        self.assertIn(warning, status.text_content())
        self.assertEqual(xml(self.file.read_bytes()).findtext('ChildItems/Button[@name="Вставить"]/CommandName'),
                         "Form.Item.Состав.StandardCommand.Add")
        expected = edited.replace(".Строки.", ".Состав.").replace(".строки.", ".Состав.")
        self.assertEqual(self.module.read_text("utf-8-sig"), expected)
        if not from_module:
            page.click("#formModule")
        page.wait_for_function("active.mode === 'bsl' && active.ready")
        expect(status).to_contain_text(warning)
        # Reloading a changed file triggers the same Monaco callback as editing the module.
        page.evaluate("""async () => {
            const doc = await api("document", active.path);
            window.reloadModule(active, {...doc, text: "// reload\\n" + doc.text});
            window.reloadModule(active, doc);
        }""")
        expect(status).to_contain_text(warning)
        page.evaluate("text => active.model.setValue(text)", CODE)
        expect(status).not_to_contain_text(warning)
        expect(status).to_contain_text("Есть изменения")
        page.click("#formDesign")
        expect(part("Вставить")).to_be_visible()
        expect(status).not_to_contain_text(warning)
        page.click("#save")
        page.wait_for_function("!active.moduleTab.dirty")
        self.assertEqual(self.module.read_text("utf-8-sig"), CODE)
