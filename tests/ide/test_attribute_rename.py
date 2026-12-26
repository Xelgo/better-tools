"""Rename from a saved card. Every source belongs to the disposable test workspace or to its attached project."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]
from check_forms import descriptor, expect, reader, sync_playwright, write
from clean_dump import field, wait_for_ide
import attribute_rename as rename
from incremental import PartialPlan, VersionIndex
from metadata import Dump, xml
import project_writes
from projects import Workspace, prefix
from properties import inspect_xml
from storage import project_data, workspace_scope

OBJ = "Documents/Заказ"
CARD, MODULE = OBJ + ".xml", OBJ + "/Ext/ObjectModule.bsl"
FORM = OBJ + "/Forms/Карточка"
LAYOUT, CODE = FORM + "/Ext/Form.xml", FORM + "/Ext/Form/Module.bsl"
SCHEMA = "Reports/Итоги/Templates/Схема"
COMMON = "CommonModules/Расчеты/Ext/Module.bsl"
OLD, NEW = "Сумма", "Стоимость"
QUERY = "ВЫБРАТЬ З.Сумма ИЗ Документ.Заказ КАК З"


def sources(root):
    write(root, "Configuration.xml", descriptor("Configuration", "Пример", "<Document>Заказ</Document>"))
    write(root, CARD, descriptor("Document", "Заказ", field(OLD) + "<Form>Карточка</Form>"))
    write(root, MODULE, "Сумма = ЭтотОбъект.Сумма; // Сумма\nИтог = Строка.Сумма;")
    write(root, FORM + ".xml", descriptor("Form", "Карточка"))
    write(root, LAYOUT, """<Form version="2.20" xmlns:v8="v8">
<ChildItems><InputField name="Сумма" id="1"><DataPath>Объект.Сумма</DataPath>
<ChoiceParameterLinks><Link><Name>Отбор</Name><DataPath>Объект.Сумма</DataPath></Link></ChoiceParameterLinks>
<TypeLink><DataPath>Объект.Сумма</DataPath></TypeLink></InputField></ChildItems>
<Attributes><Attribute name="Объект" id="1"><Type><v8:Type>cfg:DocumentObject.Заказ</v8:Type></Type>
<MainAttribute>true</MainAttribute><UseAlways><Field>Объект.Сумма</Field></UseAlways></Attribute></Attributes>
</Form>""")
    write(root, CODE, "Итог = Объект.Сумма;")
    write(root, "ConfigDumpInfo.xml", "Document.Заказ.Attribute.Сумма")


def request(root, key="main", path=CARD, old=OLD, new=NEW, parent="0.0"):
    raw = (root / path).read_bytes()
    nodes = inspect_xml(raw)["nodes"]
    node = next(n for n in nodes if n["name"] == old and n["parent"] == parent)
    return dict(projectId=key, fqn=nodes[0]["kind"] + "." + nodes[0]["name"], member=old,
                newName=new, ref=node["id"], revision=project_writes.digest(raw))


def content(root):
    return {rel: (root / rel).read_bytes() for rel, _ in rename.files(Dump(root))}


class Rename(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "source"
        sources(self.root)
        area = self.base / "workspace"
        area.mkdir()
        self.ws = Workspace(Dump(area), self.base / "profile/workspaces/test.json")
        self.addCleanup(self.ws.close)
        self.key = self.attach(self.root, "configuration")
        self.enterContext(workspace_scope(self.ws))

    def attach(self, root, kind, **options):
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind=kind, path=str(root), **options))
        return self.ws.state["projects"][-1]["id"]

    def preview(self, **options):
        return rename.preview(self.ws, request(self.root, self.key, **options))

    def apply(self, plan, selected=None):
        if selected is None:
            selected = [r["id"] for r in plan["rows"] if r["checked"] and not r["required"]]
        return rename.execute(self.ws, dict(op="apply", token=plan["token"], selected=selected))

    def undo(self, result):
        rename.execute(self.ws, dict(result, op="undo"))

    def test_one_review_byte_exact_undo_and_partial_load(self):
        before = content(self.root)
        root = xml(before[CARD])[0]
        uid, child = root.get("uuid"), root.find("ChildObjects/Attribute").get("uuid")
        form = xml(before[FORM + ".xml"])[0].get("uuid")
        index = VersionIndex(f"""<ConfigDumpInfo><ConfigVersions>
<Metadata name="Document.Заказ" id="{uid}" configVersion="1">
<Metadata name="Document.Заказ.Attribute.Сумма" id="{child}"/></Metadata>
<Metadata name="Document.Заказ.ObjectModule" id="module" configVersion="2"/>
<Metadata name="Document.Заказ.Form.Карточка" id="{form}" configVersion="3"/>
<Metadata name="Document.Заказ.Form.Карточка.Form" id="layout" configVersion="4"/>
</ConfigVersions></ConfigDumpInfo>""")
        plan = self.preview()
        self.assertEqual(before, content(self.root))
        hits = [r for r in plan["rows"] if r["path"] == prefix(self.key) + MODULE]
        self.assertEqual([(r["line"], r["checked"]) for r in hits], [(1, True), (1, True), (2, False)])
        self.assertTrue(hits[-1]["note"])
        with patch.object(rename.Search, "run", side_effect=AssertionError("second search")):
            result = self.apply(plan, [hits[1]["id"], hits[2]["id"]] +
                                [r["id"] for r in plan["rows"] if r["path"].endswith(CODE)])
        after = content(self.root)
        self.assertEqual(after[CARD], before[CARD].replace(OLD.encode(), NEW.encode()))
        self.assertEqual(after[LAYOUT], before[LAYOUT].replace(b"." + OLD.encode(), b"." + NEW.encode()))
        self.assertEqual(after[MODULE], before[MODULE].replace(b"." + OLD.encode(), b"." + NEW.encode()))
        self.assertEqual(after[CODE], before[CODE].replace(OLD.encode(), NEW.encode()))
        self.assertEqual(after["ConfigDumpInfo.xml"], before["ConfigDumpInfo.xml"])
        delta = index.plan(self.root, before, after)
        self.assertIsInstance(delta, PartialPlan)
        self.assertEqual(set(delta.files), {CARD, MODULE, FORM + ".xml", LAYOUT, CODE})
        self.assertIn(uid, delta.existing)
        self.assertTrue((project_data(self.root) / "merge" / result["token"] / "written.json").is_file())
        self.assertFalse((self.root / ".metadata").exists())
        self.undo(result)
        self.assertEqual(content(self.root), before)

    def test_qualified_links_dcs_query_and_other_owners(self):
        for name in ("Счет", "Счета"):
            write(self.root, f"Documents/{name}.xml", descriptor("Document", name, field(OLD)))
            write(self.root, f"Documents/{name}/Ext/ObjectModule.bsl", "ЭтотОбъект.Сумма = Сумма;")
        rights = "Roles/Чтение/Ext/Rights.xml"
        write(self.root, "Roles/Чтение.xml", descriptor("Role", "Чтение"))
        write(self.root, rights, """<Rights><object><name>Document.Заказ.Attribute.Сумма</name></object>
<object><name>Document.Счет.Attribute.Сумма</name></object></Rights>""")
        write(self.root, SCHEMA + ".xml", descriptor("Template", "Схема"))
        template = SCHEMA + "/Ext/Template.xml"
        write(self.root, template, f"""<DataCompositionSchema><dataSet><field><dataPath>Сумма</dataPath>
<field>Сумма</field><title><content>Сумма</content></title></field><query><![CDATA[{QUERY} ГДЕ З.Сумма > &Сумма И З.Сумма < 100]]></query></dataSet>
<totalField><dataPath>Сумма</dataPath><expression>Сумма(Сумма)</expression></totalField>
<calculatedField><expression>Сумма / 100</expression></calculatedField>
<settingsVariant><field>Сумма</field></settingsVariant></DataCompositionSchema>""")
        write(self.root, "CommonModules/Расчеты.xml", descriptor("CommonModule", "Расчеты"))
        write(self.root, COMMON, f"""З = "{QUERY}";
З = "ВЫБРАТЬ З.Сумма КАК Сумма ИЗ Документ.Счет КАК З";
З = "ВЫБРАТЬ ""Сумма"" КАК Заголовок ИЗ Документ.Заказ КАК З";
A = Метаданные.Документы.Заказ.Реквизиты.Сумма;
Б = Метаданные.Документы.Счет.Реквизиты.Сумма;
З = "ВЫБРАТЬ С.Сумма, З.Сумма ИЗ Документ.Счет КАК С СОЕДИНЕНИЕ Документ.Заказ КАК З ПО С.Код = З.Код";""")
        before = content(self.root)
        plan = self.preview()
        self.assertFalse(any("Счет" in row["path"] for row in plan["rows"]))
        self.apply(plan)
        after = content(self.root)
        self.assertEqual(after[template].decode("utf-8-sig").count(NEW), 9)
        self.assertIn("Сумма(Стоимость)", after[template].decode("utf-8-sig"))
        self.assertIn("З.Стоимость > &Сумма И З.Стоимость < 100", after[template].decode("utf-8-sig"))
        self.assertIn("<content>Сумма</content>", after[template].decode("utf-8-sig"))
        self.assertEqual(after[COMMON].decode("utf-8-sig").count(NEW), 3)
        self.assertIn('""Сумма"" КАК Заголовок', after[COMMON].decode("utf-8-sig"))
        self.assertIn("С.Сумма, З.Стоимость", after[COMMON].decode("utf-8-sig"))
        self.assertEqual(after[rights], before[rights].replace(OLD.encode(), NEW.encode(), 1))
        for rel in before:
            if "Счет" in rel:
                self.assertEqual(after[rel], before[rel])

    def test_sections_columns_and_generated_types(self):
        section = field("Строки", "TabularSection", field(OLD)).replace("<Properties>",
            '<InternalInfo><xr:GeneratedType name="DocumentTabularSection.Заказ.Строки" category="TabularSection"/>'
            '<xr:GeneratedType name="DocumentTabularSectionRow.Заказ.Строки" category="TabularSectionRow"/>'
            '</InternalInfo><Properties>', 1)
        write(self.root, CARD, descriptor("Document", "Заказ", field(OLD) + section +
              field("Прочие", "TabularSection", field(OLD)) + "<Form>Карточка</Form>"))
        write(self.root, LAYOUT, """<Form><ChildItems><Table name="Список"><DataPath>Данные.Строки</DataPath>
<InputField name="Сумма"><DataPath>Данные.Строки.Сумма</DataPath>
<TypeLink><DataPath>Items.Список.CurrentData.Сумма</DataPath></TypeLink></InputField></Table>
<InputField name="Прочие"><DataPath>Данные.Прочие.Сумма</DataPath></InputField></ChildItems>
<Attributes><Attribute name="Данные"><Type><Type>cfg:DocumentObject.Заказ</Type></Type></Attribute></Attributes></Form>""")
        write(self.root, MODULE, 'З = "ВЫБРАТЬ Т.Сумма ИЗ Документ.Заказ.Строки КАК Т";')
        parent = next(n["id"] for n in inspect_xml((self.root / CARD).read_bytes())["nodes"] if n["name"] == "Строки")
        self.apply(self.preview(parent=parent))
        self.assertEqual((self.root / CARD).read_text("utf-8-sig").count("<Name>Сумма"), 2)
        self.assertEqual((self.root / LAYOUT).read_text("utf-8-sig").count(NEW), 2)
        self.apply(self.preview(old="Строки", new="Позиции"))
        self.assertEqual((self.root / CARD).read_text("utf-8-sig").count("Позиции"), 3)
        self.assertEqual((self.root / LAYOUT).read_text("utf-8-sig").count("Данные.Позиции"), 2)
        self.assertIn("Т.Стоимость ИЗ Документ.Заказ.Позиции", (self.root / MODULE).read_text("utf-8-sig"))

    def test_typed_form_members_query_aliases_and_shadows(self):
        layout = (self.root / LAYOUT).read_text("utf-8-sig").replace("Объект", "Данные")
        write(self.root, LAYOUT, layout.replace("</Attributes>",
              '<Attribute name="Объект" id="2"><Type><Type>cfg:DocumentObject.Счет</Type></Type></Attribute></Attributes>'))
        write(self.root, CODE, "А = Объект.Сумма + Данные.Сумма;")
        text = ('Процедура Подсчитать(Сумма)\r\n    А = Сумма + ЭтотОбъект.Сумма;\r\nКонецПроцедуры\r\n'
                'З = "ВЫБРАТЬ Сумма.Сумма КАК Сумма ИЗ Документ.Заказ КАК Сумма";')
        (self.root / MODULE).write_bytes(text.encode("utf-16"))
        self.apply(self.preview())
        self.assertEqual((self.root / CODE).read_text("utf-8-sig"), "А = Объект.Сумма + Данные.Стоимость;")
        self.assertEqual((self.root / MODULE).read_bytes(), text.replace(".Сумма", ".Стоимость").encode("utf-16"))

    def test_register_fields_and_collisions(self):
        reg = "InformationRegisters/Цены.xml"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример",
              "<Document>Заказ</Document><InformationRegister>Цены</InformationRegister>"))
        write(self.root, reg, descriptor("InformationRegister", "Цены", field("Товар", "Dimension") +
              field("Цена", "Resource") + field("Тип", properties="<LinkByType><xr:Link>"
              "InformationRegister.Цены.Dimension.Товар</xr:Link></LinkByType>")))
        for name in ("цЕНА", "Период", "алло!", "1тип"):
            with self.assertRaises(ValueError):
                self.preview(path=reg, old="Товар", new=name)
        self.apply(self.preview(path=reg, old="Товар", new="Товары"))
        self.apply(self.preview(path=reg, old="Цена"))
        self.assertIn("Dimension.Товары", (self.root / reg).read_text("utf-8-sig"))
        self.assertIn("<Name>Стоимость", (self.root / reg).read_text("utf-8-sig"))

    def test_stale_preview_failure_in_middle_and_foreign_edit_before_undo(self):
        plan = self.preview()
        write(self.root, MODULE, "ЭтотОбъект.Сумма = 1;")
        before = content(self.root)
        with self.assertRaisesRegex(ValueError, "изменились"):
            self.apply(plan)
        plan = self.preview()
        calls, real = [], project_writes.put

        def fail(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 3:
                raise OSError("сбой")
            real(path, *args, **kwargs)

        with patch.object(project_writes, "put", fail), self.assertRaisesRegex(OSError, "сбой"):
            self.apply(plan)
        self.assertEqual(len(calls), 5)
        self.assertEqual(before, content(self.root))
        result = self.apply(self.preview())
        write(self.root, CODE, "Итог = 0;")
        after = content(self.root)
        with self.assertRaisesRegex(ValueError, "изменились"):
            self.undo(result)
        self.assertEqual(after, content(self.root))

    def test_locked_code_is_skipped_locked_xml_stops_all(self):
        write(self.root, "CommonModules/Расчеты.xml", descriptor("CommonModule", "Расчеты"))
        write(self.root, COMMON, f'З = "{QUERY}";')
        dump = self.ws.resolve(prefix(self.key) + CARD)[0]
        rules = dump.support.rules
        for path in ("CommonModules/Расчеты.xml", FORM + ".xml"):
            rules[dump.owner_id(path)] = (0, 0, None)
        before = content(self.root)
        plan = self.preview()
        self.assertIn(LAYOUT, plan["blocked"])
        with self.assertRaises(ValueError):
            self.apply(plan)
        self.assertEqual(before, content(self.root))
        del rules[dump.owner_id(FORM + ".xml")]
        plan = self.preview()
        hit = next(r for r in plan["rows"] if r["path"].endswith(COMMON))
        self.assertTrue(hit["locked"])
        self.assertFalse(hit["checked"])
        self.apply(plan)
        self.assertEqual(before[COMMON], (self.root / COMMON).read_bytes())

    def test_locked_sibling_does_not_block_the_open_field(self):
        write(self.root, CARD, descriptor("Document", "Заказ", field(OLD) + field("Валюта") + "<Form>Карточка</Form>"))
        dump = self.ws.resolve(prefix(self.key) + CARD)[0]
        target, sibling = xml(self.root / CARD)[0].findall("ChildObjects/Attribute")
        dump.support.rules[sibling.get("uuid")] = (0, 0, None)
        before = content(self.root)
        self.undo(self.apply(self.preview()))
        self.assertEqual(before, content(self.root))
        dump.support.rules[target.get("uuid")] = (0, 0, None)
        plan = self.preview()
        self.assertIn(OLD, plan["blocked"])
        with self.assertRaises(ValueError):
            self.apply(plan)
        self.assertEqual(before, content(self.root))

    def test_extension_in_same_journal_and_adopted_attribute_refused(self):
        ext = self.base / "extension"
        write(ext, "Configuration.xml", descriptor("Configuration", "Расширение", "<CommonModule>Расчеты</CommonModule>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(ext, "CommonModules/Расчеты.xml", descriptor("CommonModule", "Расчеты"))
        write(ext, COMMON, f'З = "{QUERY}";')
        self.attach(ext, "extension", owner=self.key)
        before = content(ext)
        result = self.apply(self.preview())
        self.assertIn(NEW, (ext / COMMON).read_text("utf-8-sig"))
        self.undo(result)
        self.assertEqual(before, content(ext))
        uid = xml(self.root / CARD)[0].find("ChildObjects/Attribute").get("uuid")
        write(ext, CARD, descriptor("Document", "Заказ", field(OLD, properties="<ObjectBelonging>Adopted</ObjectBelonging>"
              f"<ExtendedConfigurationObject>{uid}</ExtendedConfigurationObject>")))
        with self.assertRaisesRegex(ValueError, "заимствован"):
            self.preview()
        write(ext, CARD, (ext / CARD).read_text("utf-8-sig").replace(OLD, "ИноеИмя"))
        with self.assertRaisesRegex(ValueError, "заимствовано"):
            self.preview()

    def test_two_hundred_occurrences_in_sixty_modules(self):
        for i in range(60):
            write(self.root, f"CommonModules/М{i}.xml", descriptor("CommonModule", f"М{i}"))
            write(self.root, f"CommonModules/М{i}/Ext/Module.bsl", f'З = "{QUERY}";\n' * (4 if i < 20 else 3))
        start = perf_counter()
        plan = self.preview()
        shown = perf_counter()
        self.assertEqual(len([r for r in plan["rows"] if r["kind"] == "запрос"]), 200)
        self.apply(plan)
        print(f"200/60 preview {shown - start:.3f}s apply {perf_counter() - shown:.3f}s")
        self.assertEqual(sum(p.read_text("utf-8-sig").count(NEW) for p in (self.root / "CommonModules").rglob("*.bsl")), 200)


class Interface(unittest.TestCase):
    def test_card_navigator_preview_drafts_and_undo(self):
        with TemporaryDirectory() as tmp, sync_playwright() as pw:
            root = Path(tmp).resolve() / "source"
            sources(root)
            before = content(root)
            with reader(root) as url:
                browser = pw.chromium.launch()
                context = browser.new_context(viewport={"width": 1420, "height": 900})
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url)
                wait_for_ide(page)
                page.evaluate("""async path => {
                    const owner = await resolveFileNode(path);
                    await expand(owner);
                    locate(walkTree(owner.children, n => n.label === "Сумма"));
                }""", CARD)
                page.locator("#tree").focus()
                page.keyboard.press("F2")
                name = page.locator("#renameField")
                expect(name).to_have_value(OLD)
                page.keyboard.press("Escape")
                page.locator('.property[data-key="Name"] button[title="Переименовать"]:visible').first.click()
                name.fill(NEW)
                apply = page.locator("#wsApply")
                apply.click()
                page.wait_for_selector("#renamePlaces, #wsError:not(:empty)")
                self.assertEqual(page.locator("#wsError").inner_text(), "")
                review = page.locator("#renamePlaces")
                expect(review.locator("summary")).to_have_text(["Будут изменены · 5", "Код и запросы · 3", "Возможно · 1"])
                expect(review.locator("code").first).to_have_text(OLD)
                expect(review).to_contain_text("параметр выбора")
                expect(review).to_contain_text("связь по типу")
                expect(review.locator("input:checked")).to_have_count(3)
                expect(review.locator("input:not(:checked)")).to_have_count(1)
                self.assertEqual(before, content(root))
                for theme in ("light", "dark"):
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
                    self.assertTrue(review.evaluate("el => el.scrollWidth <= el.clientWidth"))
                    if os.environ.get("RENAME_SHOTS"):
                        page.screenshot(path=f"shots/{theme}.png")
                # A different window can edit a form or module while the modal is open.
                other = context.new_page()
                other.goto(url)
                wait_for_ide(other)
                other.evaluate("""async ([code, form]) => {
                    const t = await show(await resolveFileNode(code), "bsl");
                    t.model.setValue("Итог = 1;");
                    const f = await show(await resolveFileNode(form), "form");
                    f.changes.test = "1";
                    mark(f);
                }""", [MODULE, FORM + ".xml"])
                apply.click()
                expect(page.locator("#wsError")).to_contain_text(MODULE)
                expect(page.locator("#wsError")).to_contain_text(LAYOUT)
                self.assertEqual(before, content(root))
                other.close()
                review.locator("input:checked").first.uncheck()
                apply.click()
                page.wait_for_function("() => $('wsApply').textContent === 'Отменить переименование' || $('wsError').textContent")
                self.assertEqual(page.locator("#wsError").inner_text(), "")
                expect(apply).to_have_text("Отменить переименование")
                self.assertIn(NEW, (root / CARD).read_text("utf-8-sig"))
                self.assertIn(OLD, (root / MODULE).read_text("utf-8-sig"))
                apply.click()
                expect(page.locator("#wsDialog")).to_be_hidden()
                self.assertEqual(before, content(root))
                self.assertEqual(errors, [])
                browser.close()
