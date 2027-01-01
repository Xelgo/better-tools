"""Both directions use a checked preview over temporary XML projects, without 1C."""

from unicodedata import normalize
from unittest.mock import patch
from uuid import uuid4

from test_mcp_modules import McpArea
from check_forms import descriptor, expect, write
from metadata import xml
from project_setup import create_external_folder
from projects import prefix
from storage import workspace_scope

FORM = "Forms/Форма/Ext/Form.xml"
MODULE = "Forms/Форма/Ext/Form/Module.bsl"
CODE = '''Процедура Сформировать(Команда)
    // Пропустить.Вызов();
    Текст = "Строка.Вызов()";
    СервисПечати.Печать();
КонецПроцедуры
'''


class ExternalCopy(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / "Учёт"
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт", "<CommonModule>СервисПечати</CommonModule>"))
        write(self.main, "CommonModules/СервисПечати.xml", descriptor("CommonModule", "СервисПечати"))
        self.attach("configuration", self.main)
        self.outer = self.folder / "Внешние"
        props = "<DefaultForm>ExternalDataProcessor.Проба.Form.Форма</DefaultForm>"
        fields = (f'<Attribute uuid="{uuid4()}"><Properties><Name>ДатаОтбора</Name></Properties></Attribute>'
                  f'<TabularSection uuid="{uuid4()}"><Properties><Name>Данные</Name></Properties></TabularSection>'
                  "<Form>Форма</Form><Template>Печать</Template>")
        write(self.outer, "Проба.xml", descriptor("ExternalDataProcessor", "Проба", fields, props))
        write(self.outer, "Проба/Forms/Форма.xml", descriptor("Form", "Форма"))
        write(self.outer, "Проба/" + FORM, '''<Form version="2.20" xmlns:v8="v8">
<Attributes><Attribute name="Объект" id="1"><Type><v8:Type>cfg:ExternalDataProcessorObject.Проба</v8:Type>
</Type></Attribute></Attributes><Commands><Command name="Сформировать" id="1">
<Action>Сформировать</Action></Command></Commands></Form>''')
        write(self.outer, "Проба/" + MODULE, CODE)
        write(self.outer, "Проба/Ext/ObjectModule.bsl", "// Без изменений")
        write(self.outer, "Проба/Templates/Печать.xml", descriptor("Template", "Печать", "",
                                                                  "<TemplateType>SpreadsheetDocument</TemplateType>"))
        write(self.outer, "Проба/Templates/Печать/Ext/Template.xml", "<document/>")
        self.key = self.attach("external", self.outer / "Проба.xml", owner="main")
        self.request = dict(path=prefix(self.key) + "Проба.xml", target="main")

    def transfer(self, request, plan=None):
        return self.ws.change(dict(request, revision=self.ws.state["revision"],
                                   op="copyObject" if plan else "previewObjectCopy", digest=plan and plan["digest"]))

    def test_round_trip(self):
        before = (self.outer / "Проба.xml").read_bytes()
        plan = self.transfer(self.request)
        self.assertEqual((plan["calls"], plan["blocked"], plan["missing"]), ([], [], []))
        self.assertIn("Команда формы · Форма.Сформировать", plan["items"])
        self.assertFalse((self.main / "DataProcessors").exists())
        self.transfer(self.request, plan)
        base = self.main / "DataProcessors/Проба"
        self.assertEqual(self.text(base, MODULE), CODE)
        self.assertIn("cfg:DataProcessorObject.Проба", self.text(base, FORM))
        self.assertEqual(xml(base / FORM).findtext("Commands/Command/Action"), "Сформировать")
        obj = xml(base.with_suffix(".xml"))[0]
        self.assertEqual(obj.findtext("Properties/DefaultForm"), "DataProcessor.Проба.Form.Форма")
        self.assertEqual(obj.findtext("ChildObjects/Attribute/Properties/Name"), "ДатаОтбора")
        self.assertEqual(obj.findtext("ChildObjects/TabularSection/Properties/Name"), "Данные")
        self.assertNotEqual(obj.get("uuid"), xml(before)[0].get("uuid"))
        self.assertEqual(self.transfer(self.request)["names"], ["ПробаКопия"])
        with self.assertRaisesRegex(ValueError, "уже существует"):
            self.transfer(dict(self.request, name="Проба"))
        request = dict(path="DataProcessors/Проба.xml", name="Новая", folder=str(self.outer))
        plan = self.transfer(request)
        self.assertFalse((self.outer / "Новая").exists())
        result = self.transfer(request, plan)
        dump, _, _ = self.ws.resolve(prefix(result["projectId"]) + "Новая.xml")
        self.assertEqual(xml(dump.path("Новая.xml"))[0].findtext("Properties/DefaultForm"),
                         "ExternalDataProcessor.Новая.Form.Форма")
        self.assertEqual(self.text(dump.root, "Новая/" + MODULE), CODE)
        self.assertIn("cfg:ExternalDataProcessorObject.Новая", self.text(dump.root, "Новая/" + FORM))
        self.assertEqual((self.outer / "Проба.xml").read_bytes(), before)

    def test_missing_dependency_stale_preview_and_missing_file(self):
        other = self.folder / "База"
        write(other, "Configuration.xml", descriptor("Configuration", "База"))
        key = self.attach("configuration", other)
        request = dict(self.request, target=key)
        plan = self.transfer(request)
        self.assertEqual(plan["calls"], ["Проба/" + MODULE + ", строка 4 — СервисПечати"])
        write(self.outer, "Проба/" + MODULE, CODE + "// Изменение")
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.transfer(request, plan)
        (self.outer / "Проба" / FORM).unlink()
        plan = self.transfer(request)
        self.assertTrue(plan["blocked"])
        with self.assertRaises(ValueError):
            self.transfer(request, plan)
        self.assertFalse((other / "DataProcessors").exists())

    def test_ordinary_form_names_the_blocked_form(self):
        (self.outer / "Проба" / FORM).rename(self.outer / "Проба/Forms/Форма/Ext/Form.bin")
        plan = self.transfer(self.request)
        self.assertIn('Обычные формы не переносятся. Форма "Форма".', plan["blocked"])
        with self.assertRaisesRegex(ValueError, "Обычные формы"):
            self.transfer(self.request, plan)
        self.assertFalse((self.main / "DataProcessors").exists())

    def test_same_project_under_another_spelling(self):
        self.transfer(self.request, self.transfer(self.request))
        alias = self.folder / "учёт"
        parent = alias / "Внутри"
        parent.mkdir(parents=True)
        request = dict(path="DataProcessors/Проба.xml", folder=str(parent))
        with patch("external_copy.os.path.samefile", side_effect=lambda a, b: a == alias and b == self.main):
            with self.assertRaisesRegex(ValueError, "вне проекта"):
                self.transfer(request)

    def test_external_folder_inside_configuration(self):
        self.transfer(self.request, self.transfer(self.request))
        folder = self.main / "external"
        with workspace_scope(self.ws):
            create_external_folder(folder, "8.3.27.2130")
        target = self.attach("externalFolder", folder, owner="main")
        request = dict(path="DataProcessors/Проба.xml", target=target)
        self.transfer(request, self.transfer(request))
        self.assertTrue((folder / "Проба/Проба.xml").is_file())
        plain = self.main / "plain"
        plain.mkdir()
        with self.assertRaisesRegex(ValueError, "вне проекта"):
            self.transfer(dict(path="DataProcessors/Проба.xml", folder=str(plain)))

    def test_decomposed_form_and_existing_destination(self):
        name = normalize("NFD", "Май")
        write(self.outer, "Проба.xml", self.text(self.outer, "Проба.xml").replace(
            "<Form>Форма</Form>", "<Form>Форма</Form><Form>Май</Form>"))
        write(self.outer, f"Проба/Forms/{name}.xml", descriptor("Form", "Май"))
        write(self.outer, f"Проба/Forms/{name}/Ext/Form.xml", '<Form version="2.20"/>')
        self.transfer(self.request, self.transfer(self.request))
        forms = self.main / "DataProcessors/Проба/Forms"
        self.assertTrue((forms / "Май/Ext/Form.xml").is_file())
        if not (forms / name).exists():
            (forms / "Май").rename(forms / name)
            (forms / "Май.xml").rename(forms / (name + ".xml"))
        request = dict(path="DataProcessors/Проба.xml", folder=str(self.outer), name="Май")
        self.assertEqual(self.transfer(request)["blocked"], [])
        (self.outer / name).mkdir()
        with self.assertRaisesRegex(ValueError, "уже существует"):
            self.transfer(request)

    def test_older_external_folder_platform(self):
        self.transfer(self.request, self.transfer(self.request))
        folder = self.folder / "Группа"
        with workspace_scope(self.ws):
            create_external_folder(folder, "8.3.10.1000")
        target = self.attach("externalFolder", folder, owner="main")
        with self.assertRaisesRegex(ValueError, "формата XML"):
            self.transfer(dict(path="DataProcessors/Проба.xml", target=target))
        self.assertFalse((folder / "Проба").exists())

    def test_report_folder_and_variants(self):
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт", "<Report>Продажи</Report>"))
        props = ("<MainDataCompositionSchema>Report.Продажи.Template.Схема</MainDataCompositionSchema>"
                 "<UseStandardCommands>true</UseStandardCommands>")
        write(self.main, "Reports/Продажи.xml", descriptor("Report", "Продажи", "<Template>Схема</Template>", props))
        write(self.main, "Reports/Продажи/Templates/Схема.xml", descriptor("Template", "Схема", "",
                                                                            "<TemplateType>DataCompositionSchema</TemplateType>"))
        template = "Templates/Схема/Ext/Template.xml"
        schema = ('<DataCompositionSchema><settingsVariant><name>Все</name><settings/></settingsVariant>'
                  '<settingsVariant><name>Дни</name><settings><field>Дата</field></settings></settingsVariant>'
                  '</DataCompositionSchema>')
        write(self.main, "Reports/Продажи/" + template, schema)
        folder = self.folder / "Группа"
        with workspace_scope(self.ws):
            create_external_folder(folder, "8.3.27.2130")
        target = self.attach("externalFolder", folder, owner="main")
        request = dict(path="Reports/Продажи.xml", name="Анализ", target=target)
        plan = self.transfer(request)
        self.assertIn("UseStandardCommands · true", plan["omitted"])
        result = self.transfer(request, plan)
        self.assertEqual(self.text(folder, "Анализ/Анализ/" + template), schema)
        obj = xml(folder / "Анализ/Анализ.xml")[0]
        self.assertEqual(obj.findtext("Properties/MainDataCompositionSchema"), "ExternalReport.Анализ.Template.Схема")
        request = dict(path=prefix(result["projectId"]) + "Анализ.xml", target="main", name="ПоДням")
        self.transfer(request, self.transfer(request))
        self.assertEqual(self.text(self.main, "Reports/ПоДням/" + template), schema)
        obj = xml(self.main / "Reports/ПоДням.xml")[0]
        self.assertEqual(obj.findtext("Properties/MainDataCompositionSchema"), "Report.ПоДням.Template.Схема")

    def test_registration_rollback_and_blocked_files(self):
        self.transfer(self.request, self.transfer(self.request))
        request = dict(path="DataProcessors/Проба.xml", name="Отмена", folder=str(self.outer))
        plan = self.transfer(request)
        revision = self.ws.state["revision"]
        with patch("projects.save_registry", side_effect=OSError), self.assertRaises(OSError):
            self.transfer(request, plan)
        self.assertEqual(self.ws.state["revision"], revision)
        self.assertFalse((self.outer / "Отмена").exists())
        write(self.main, "DataProcessors/Проба/Ext/ManagerModule.bsl", "// Не потерять")
        self.assertIn("Ext/ManagerModule.bsl", self.transfer(request)["blocked"])
        with self.assertRaises(ValueError):
            self.transfer(request, plan)
        self.assertFalse((self.outer / "Отмена").exists())
        with self.assertRaises(ValueError):
            self.transfer(dict(request, folder=str(self.main)))

    def test_wizard(self):
        with self.page() as page:
            menu = "Скопировать в конфигурацию…"
            root = page.locator("#tree .projectRow").filter(has_text="Проба")
            root.click(button="right")
            page.locator("#wsMenu").get_by_text(menu, exact=True).click()
            page.click("#wsApply")
            expect(page.locator("#wsFields")).to_contain_text("Сформировать")
            page.click("#wsBack")
            page.fill("#wsCopyName", "Проверка")
            page.click("#wsApply")
            expect(page.locator("#wsFields")).to_contain_text("Проверка")
            page.click("#wsCancel")
            self.assertFalse((self.main / "DataProcessors").exists())
            page.locator("#tree .row").filter(has_text="Проба").last.click(button="right")
            page.locator("#context").get_by_text(menu, exact=True).click()
            page.fill("#wsCopyName", "Проверка")
            page.click("#wsApply")
            expect(page.locator("#wsFields")).to_contain_text("Сформировать")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.locator("#tree .row").filter(has_text="Проверка").last.click(button="right")
            page.locator("#context").get_by_text("Скопировать в проект внешних отчётов и обработок…", exact=True).click()
            page.fill("#wsCopyFolder", str(self.outer))
            page.fill("#wsCopyName", "Итог")
            page.click("#wsApply")
            expect(page.locator("#wsFields")).to_contain_text("ДатаОтбора")
            page.click("#wsApply")
            expect(page.locator("#tree .projectRow").filter(has_text="Итог")).to_be_visible()
            self.assertEqual(self.text(self.outer, "Итог/Итог/" + MODULE), CODE)
