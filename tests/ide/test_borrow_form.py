"""Projected list forms and the metadata needed by a partial extension import."""

import os
from pathlib import Path
import re
from shutil import copytree, ignore_patterns
from unittest.mock import patch
from xml.etree.ElementTree import tostring

from test_mcp_modules import McpArea, PURPOSE
import app
from check_extension_borrow import describe, descriptor, files
from check_forms import expect, write
from extension_forms import borrowed_form_xml, refresh
from metadata import xml


FORM = "Catalogs/Краски/Forms/Палитра"
BODY = FORM + "/Ext/Form.xml"
MODULE = FORM + "/Ext/Form/Module.bsl"
FQN = "Catalog.Краски.Form.Палитра"
BOOLEAN = "<Type><v8:Type>xs:boolean</v8:Type></Type>"
OPTIONS = {"Показать": "Constant.Флаг", "Сияние": "Catalog.Краски.Attribute.Блеск",
           "Видимость": "InformationRegister.Цены.Resource.Виден"}


def listing(commands):
    excluded = "".join(f"<ExcludedCommand>{name}</ExcludedCommand>" for name in commands)
    options = "".join(f"<Item>FunctionalOption.{name}</Item>" for name in OPTIONS)
    return f"""<Form xmlns:v8="v8" xmlns:xr="xr" version="2.21">
    <CommandSet>{excluded}</CommandSet><AutoCommandBar name="Панель" id="-1"/>
    <ChildItems><Table name="Таблица" id="1"><DataPath>Список</DataPath>
    <ChildItems><LabelField name="Цвет" id="2"><DataPath>Список.Description</DataPath>
    <UserVisible><xr:Common>false</xr:Common><xr:Value name="Role.Колорист">true</xr:Value></UserVisible>
    </LabelField></ChildItems></Table>
    <Button name="Проба" id="3"><UserVisible><xr:Common>true</xr:Common>
    <xr:Value name="Role.Колорист">false</xr:Value></UserVisible></Button></ChildItems>
    <Attributes><Attribute name="Список" id="1"><Type><v8:Type>cfg:DynamicList</v8:Type></Type>
    <MainAttribute>true</MainAttribute><FunctionalOptions>{options}</FunctionalOptions>
    <Settings><MainTable>Catalog.Краски</MainTable></Settings></Attribute></Attributes>
    <Commands><Command name="Проба" id="1"><FunctionalOptions>
    <Item>FunctionalOption.ТолькоКоманда</Item></FunctionalOptions></Command></Commands></Form>"""


class BorrowForm(McpArea):
    def setUp(self):
        super().setUp()
        self.src, self.ext = self.folder / "Основа", self.folder / "Дополнение"
        options = "".join(f"<FunctionalOption>{name}</FunctionalOption>" for name in OPTIONS)
        describe(self.src, "Configuration.xml", descriptor("Configuration", "Основа", children=options +
                 "<Catalog>Краски</Catalog><InformationRegister>Цены</InformationRegister><Constant>Флаг</Constant>"
                 "<Role>Колорист</Role>"))
        describe(self.ext, "Configuration.xml", descriptor("Configuration", "Дополнение", PURPOSE))
        describe(self.src, "Catalogs/Краски.xml", descriptor("Catalog", "Краски", children=
                 descriptor("Attribute", "Блеск", BOOLEAN) + "<Form>Палитра</Form>"))
        describe(self.src, "InformationRegisters/Цены.xml", descriptor("InformationRegister", "Цены", children=
                 descriptor("Resource", "Виден", BOOLEAN) + descriptor("Resource", "Другой", BOOLEAN)))
        describe(self.src, "Constants/Флаг.xml", descriptor("Constant", "Флаг", BOOLEAN))
        describe(self.src, "Roles/Колорист.xml", descriptor("Role", "Колорист"))
        for name, location in OPTIONS.items():
            describe(self.src, f"FunctionalOptions/{name}.xml",
                     descriptor("FunctionalOption", name, f"<Location>{location}</Location>"))
        describe(self.src, FORM + ".xml", descriptor("Form", "Палитра", "<FormType>Managed</FormType>"))
        write(self.src, BODY, listing(["Create", "Refresh"]))
        write(self.src, MODULE, "")
        self.attach("configuration", self.src)
        self.target = self.attach("extension", self.ext, owner="main")

    def add(self, **args):
        result = self.ask("borrow_metadata", **args)
        self.assertTrue(result.get("created"), result)
        return xml(self.ext / BODY)

    def legacy_form(self):
        # Saved by IDE 1.0.23–1.0.25. Keep the old file independent of the current projection.
        self.add(fqn=FQN, mainAttribute="Layout")
        empty = '<AutoCommandBar name="Панель" id="-1"/><Attributes/>'
        write(self.ext, BODY, f'<Form xmlns:v8="v8" xmlns:xr="xr" version="2.21">{empty}'
              f'<BaseForm version="2.21">{empty}</BaseForm></Form>')
        write(self.ext, MODULE, "")

    def register_form(self, *lists, main=False):
        config = "Configuration.xml"
        write(self.src, config, self.text(self.src, config).replace(
            "</ChildObjects>", "<AccumulationRegister>Запасы</AccumulationRegister></ChildObjects>"))
        fields = descriptor("Dimension", "Место", "<Type><v8:Type>cfg:CatalogRef.Краски</v8:Type></Type>")
        fields += "".join(descriptor("Resource", name, BOOLEAN) for name in ("Вес", "Цена", "ЦенаОборот", "Запас"))
        describe(self.src, "AccumulationRegisters/Запасы.xml", descriptor("AccumulationRegister", "Запасы", children=fields))
        primary = "<MainAttribute>true</MainAttribute>"
        attrs = "" if main else ('<Attribute name="Объект" id="1"><Type><v8:Type>cfg:CatalogObject.Краски</v8:Type>'
                                 f'</Type>{primary}</Attribute>')
        items = ""
        for i, (name, table, field, settings) in enumerate(lists, 2):
            items += (f'<Table name="Строки{i}" id="{i}"><DataPath>{name}</DataPath><ChildItems>'
                      f'<LabelField name="Поле{i}" id="{100+i}"><DataPath>{name}.{field}</DataPath>'
                      '</LabelField></ChildItems></Table>')
            attrs += (f'<Attribute name="{name}" id="{i}"><Type><v8:Type>cfg:DynamicList</v8:Type></Type>'
                      f'{primary if main else ""}<Settings>{settings}<MainTable>{table}</MainTable></Settings></Attribute>')
        write(self.src, BODY, f'<Form xmlns:v8="v8" version="2.21"><AutoCommandBar name="Панель" id="-1"/>'
              f'<ChildItems>{items}</ChildItems><Attributes>{attrs}</Attributes></Form>')

    def test_virtual_main_table(self):
        query = "<QueryText>ВЫБРАТЬ А.ВесОборот ИЗ РегистрНакопления.Запасы.Обороты() КАК А</QueryText>"
        self.register_form(("Список", "AccumulationRegister.Запасы.Turnovers", "Место", query), main=True)
        self.add(fqn=FQN, mainAttribute="All")
        register = xml(self.ext / "AccumulationRegisters/Запасы.xml")[0]
        self.assertEqual([p.text for p in register.findall("ChildObjects/*/Properties/Name")], ["Вес", "Место"])
        self.assertEqual(self.ask("borrow_metadata", fqn=FQN)["files"], [])

    def accounting_form(self, fields, *lists, main=False, existing="", layout=False):
        self.register_form(*lists, main=main)
        config = "Configuration.xml"
        members = ("<ChartOfAccounts>План</ChartOfAccounts><AccountingRegister>Счета</AccountingRegister>"
                   "<ChartOfCharacteristicTypes>Виды</ChartOfCharacteristicTypes><CommonAttribute>Область</CommonAttribute>")
        write(self.src, config, self.text(self.src, config).replace("</ChildObjects>", members + "</ChildObjects>"))
        describe(self.src, "CommonAttributes/Область.xml", descriptor("CommonAttribute", "Область", BOOLEAN))
        describe(self.src, "ChartsOfCharacteristicTypes/Виды.xml", descriptor("ChartOfCharacteristicTypes", "Виды", BOOLEAN))
        describe(self.src, "ChartsOfAccounts/План.xml", descriptor("ChartOfAccounts", "План",
                 "<ExtDimensionTypes>ChartOfCharacteristicTypes.Виды</ExtDimensionTypes>"
                 "<MaxExtDimensionCount>3</MaxExtDimensionCount>"))
        path = "AccountingRegisters/Счета.xml"
        props = "<ChartOfAccounts>ChartOfAccounts.План</ChartOfAccounts><Correspondence>true</Correspondence>"
        props += "<PeriodAdjustmentLength>2</PeriodAdjustmentLength>"
        describe(self.src, path, descriptor("AccountingRegister", "Счета", props, fields))
        if existing:
            self.assertTrue(self.ask("borrow_metadata", fqn="AccountingRegister.Счета." + existing)["created"])
        if layout:
            return self.add(fqn=FQN, mainAttribute="Layout")
        self.reply = self.ask("borrow_metadata", fqn=FQN, mainAttribute="Form")
        self.assertTrue(self.reply.get("created"), self.reply)
        return xml(self.ext / path)[0]

    def test_accounting_account(self):
        register = self.accounting_form("", ("Остатки", "AccountingRegister.Счета.Balance", "Account", ""), main=True)
        self.assertEqual(register.findtext("Properties/ChartOfAccounts"), "ChartOfAccounts.План")
        self.assertIsNone(register.find("Properties/Correspondence"))
        self.assertIsNone(xml(self.ext / "ChartsOfAccounts/План.xml")[0].find("Properties/ExtDimensionTypes"))
        self.assertFalse((self.ext / "ChartsOfCharacteristicTypes/Виды.xml").exists())

    def test_accounting_balanced_account(self):
        register = self.accounting_form("", ("Итоги", "AccountingRegister.Счета.Turnovers", "BalancedAccount", ""))
        self.assertEqual(register.findtext("Properties/ChartOfAccounts"), "ChartOfAccounts.План")
        self.assertEqual(register.findtext("Properties/Correspondence"), "true")

    def test_accounting_balanced_turnovers(self):
        columns = ("ОбъёмКорОборот", "ВесКорОборотДт", "СуммаКорОборотКт",
                   "ДлинаBalancedTurnover", "ЦенаBalancedTurnoverDr", "РостBalancedTurnoverCr")
        resources = ["Объём", "Вес", "Сумма", "Длина", "Цена", "Рост"]
        fields = "".join(descriptor("Resource", key, "<Balance>false</Balance>") for key in resources)
        fields += "".join(descriptor("Dimension", key, "<Balance>false</Balance>") for key in ("Валюта", "Склад"))
        query = "<QueryText>ВЫБРАТЬ А.СкладBalanced ИЗ РегистрБухгалтерии.Счета.Обороты() КАК А</QueryText>"
        settings = "".join(f"<Field><field>{name}</field></Field>" for name in columns)
        register = self.accounting_form(fields, ("Итоги", "AccountingRegister.Счета.Turnovers", "ВалютаКор", query + settings))
        self.assertCountEqual([p.text for p in register.findall("ChildObjects/*/Properties/Name")],
                              [*resources, "Валюта", "Склад"])
        self.assertEqual(register.findtext("Properties/Correspondence"), "true")
        self.assertIsNone(register.find("Properties/ChartOfAccounts"))
        self.assertNotIn("hint", self.reply)

    def test_accounting_ext_dimension(self):
        register = self.accounting_form("", ("Остатки", "AccountingRegister.Счета.Balance", "ExtDimension1", ""))
        self.assertIsNone(register.find("Properties/Correspondence"))
        self.assertEqual(register.findtext("Properties/ChartOfAccounts"), "ChartOfAccounts.План")
        chart = xml(self.ext / "ChartsOfAccounts/План.xml")[0]
        self.assertEqual(chart.findtext("Properties/ExtDimensionTypes"), "ChartOfCharacteristicTypes.Виды")
        self.assertEqual(chart.findtext("Properties/MaxExtDimensionCount"), "3")
        self.assertTrue((self.ext / "ChartsOfCharacteristicTypes/Виды.xml").is_file())
        self.assertEqual(self.ask("borrow_metadata", fqn=FQN)["files"], [])

    def test_accounting_ext_dimension_sides(self):
        register = self.accounting_form("",
            ("Остатки", "AccountingRegister.Счета.Balance", "Счет", ""),
            ("Записи", "AccountingRegister.Счета.RecordsWithExtDimensions", "ExtDimensionDr1",
             "<Field><field>ВидСубконтоКт2</field></Field><Field><field>ExtDimensionTypeDr1</field></Field>"),
            ("Итоги", "AccountingRegister.Счета.Turnovers", "КорСубконто1",
             "<Field><field>BalancedExtDimension2</field></Field>"),
            ("Проводки", "AccountingRegister.Счета.DrCrTurnovers", "СубконтоДт3", ""))
        self.assertEqual(register.findtext("Properties/Correspondence"), "true")
        self.assertTrue((self.ext / "ChartsOfCharacteristicTypes/Виды.xml").is_file())
        self.assertNotIn("hint", self.reply)

    def test_accounting_list_columns_without_hint(self):
        table = "AccountingRegister.Счета.Balance"
        calculated = "<CalculatedField><dataPath>Расчёт</dataPath><expression>1</expression></CalculatedField>"

        def manual(query):
            return f"<ManualQuery>true</ManualQuery><QueryText>{query}</QueryText>"

        lists = [
            ("Картинки", table, "DefaultPicture", ""),
            ("Настройки", table, "SettingsComposer.Settings", ""),
            ("Отбор", table, "Filter", ""),
            ("Порядок", table, "Order", ""),
            ("Вычисления", table, "Расчёт", calculated),
            ("Итоги", table, "Долг", manual(
                "ВЫБРАТЬ А.СуммаОстаток КАК Долг ИЗ РегистрБухгалтерии.Счета.Остатки() КАК А")),
            ("Соединение", table, "Description", manual(
                "SELECT B.Description FROM AccountingRegister.Счета.Balance() AS A "
                "LEFT JOIN Catalog.Краски AS B ON B.Ref = A.ExtDimension1")),
            ("Подзапрос", table, "Название", manual(
                "SELECT A.Название FROM (SELECT B.Description AS Название FROM Catalog.Краски AS B) AS A "
                "UNION ALL SELECT A.Account FROM AccountingRegister.Счета.Balance() AS A")),
            ("БезИсточника", table, "Показатель", manual("SELECT * FROM ВременныеДанные")),
        ]
        register = self.accounting_form(descriptor("Resource", "Сумма"), *lists)
        self.assertNotIn("hint", self.reply)
        self.assertEqual(register.findtext("ChildObjects/Resource/Properties/Name"), "Сумма")
        self.assertEqual(register.findtext("Properties/ChartOfAccounts"), "ChartOfAccounts.План")

    def test_accounting_unknown_columns(self):
        columns = ("Period", "Регистратор", "LineNumber", "УточнениеПериода", "Область", "HourPeriod", "ПериодДекада",
                   "Субконто1", "Счет", "НеизвестноеПоле", "ExtDimension0")
        settings = "".join(f"<Field><field>{name}</field></Field>" for name in columns)
        query = ("<ManualQuery>true</ManualQuery><QueryText>SELECT A.МойПоказатель AS Долг, "
                 "A.НеизвестноеПоле, A.ExtDimension0 FROM AccountingRegister.Счета.BalanceAndTurnovers"
                 "(,,,,,, Место IN (&amp;Список)) AS A</QueryText>")
        register = self.accounting_form(descriptor("Resource", "Вес"),
            ("Данные", "AccountingRegister.Счета.BalanceAndTurnovers", "ВесОборот",
             settings + "<Field><field>Долг</field></Field>" + query), main=True)
        self.assertEqual(register.findtext("ChildObjects/Resource/Properties/Name"), "Вес")
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        refreshed = self.ask("refresh_form", formPath=FQN, revision=state["revision"], stamp=state["stamp"])
        for answer in (self.reply, self.ask("borrow_metadata", fqn=FQN, mainAttribute="Form"), refreshed):
            hint = answer.get("hint", "")
            self.assertNotIn("Долг", hint)
            for unknown in ("НеизвестноеПоле", "МойПоказатель", "ExtDimension0"):
                self.assertIn(unknown, hint, answer)
            for known in columns[:-2]:
                self.assertNotIn(known, hint)
        self.assertEqual(register.findtext("Properties/PeriodAdjustmentLength"), "2")
        self.assertTrue((self.ext / "CommonAttributes/Область.xml").is_file())

    def test_accounting_without_correspondence(self):
        self.accounting_form("", ("Строки", "AccountingRegister.Счета", "Счет",
            "<Field><field>ВидДвижения</field></Field><Field><field>PointInTime</field></Field>"), main=True, layout=True)
        rel = "AccountingRegisters/Счета.xml"
        write(self.src, rel, self.text(self.src, rel).replace("<Correspondence>true", "<Correspondence>false"))
        result = self.ask("borrow_metadata", fqn=FQN, mainAttribute="Form")
        self.assertNotIn("hint", result)
        register = xml(self.ext / rel)[0]
        self.assertEqual(register.findtext("Properties/ChartOfAccounts"), "ChartOfAccounts.План")
        self.assertNotEqual(register.findtext("Properties/Correspondence"), "true")

    def open_list(self, page):
        page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
        page.evaluate("""() => {
            window.listWarnings = [];
            const report = eventLog.report;
            eventLog.report = (level, message, ...args) => {
                if (message.includes("ЛишняяКолонка")) listWarnings.push(level);
                report(level, message, ...args);
            };
        }""")

    def check_list_warning_after_language(self, *, mcp):
        config = "Configuration.xml"
        write(self.src, config, self.text(self.src, config).replace(
            "</Properties>", "<DefaultLanguage>Language.Русский</DefaultLanguage></Properties>", 1).replace(
            "</ChildObjects>", "<Language>Русский</Language></ChildObjects>", 1))
        describe(self.src, "Languages/Русский.xml", descriptor("Language", "Русский", "<LanguageCode>ru</LanguageCode>"))
        self.accounting_form("", ("Записи", "AccountingRegister.Счета", "ЛишняяКолонка", ""), main=True, layout=True)
        with self.page() as page:
            self.open_list(page)
            page.wait_for_function("active?.mode === 'form' && active.ready")
            page.evaluate("() => projects.borrowFormAttribute(active, '', 'All')")
            status = page.locator("#status")
            self.assertIn("ЛишняяКолонка", status.inner_text())
            self.assertIn("Русский", status.inner_text())
            if mcp:
                self.assertTrue(self.ask("borrow_metadata", fqn="Language.Русский")["created"])
            else:
                page.evaluate("async () => projects.borrow(await resolveFileNode('Languages/Русский.xml'))")
            page.wait_for_function("() => projects.objects('Language', projects.nodes[1]).length === 1")
            self.assertNotIn("Русский", status.inner_text())
            page.evaluate("paintPalette(active)")
            self.assertIn("ЛишняяКолонка", status.inner_text())
            expect(status).to_have_class("error")
            self.assertEqual(page.evaluate("listWarnings"), ["warning"])

    def test_language_added_by_mcp_keeps_list_warning(self):
        self.check_list_warning_after_language(mcp=True)

    def test_language_added_in_editor_keeps_list_warning(self):
        self.check_list_warning_after_language(mcp=False)

    def test_accounting_warning_in_editor(self):
        self.accounting_form(descriptor("Attribute", "Текст"),
            ("Записи", "AccountingRegister.Счета", "ЛишняяКолонка",
             "<Field><field>Текст</field></Field><Field><field>Активность</field></Field>"), layout=True)
        with self.page() as page:
            self.open_list(page)
            page.locator("#formData [data-field]").get_by_text("Записи", exact=True).click(button="right")
            page.locator("#context").get_by_text("Заимствовать", exact=True).click()
            page.wait_for_function("listWarnings.length > 0")
            page.evaluate("""async () => {
                const t = active;
                await refreshBorrowedMetadata(projects.forPath(t.path), [t.path]);
                await activate(t);
            }""")
            status = page.locator("#status")
            self.assertIn("ЛишняяКолонка", status.inner_text())
            self.assertNotIn("Активность", status.inner_text())
            expect(status).to_have_class("error")
            page.evaluate("async () => { await show(active.n, 'object'); }")
            self.assertNotIn("ЛишняяКолонка", status.inner_text())
            page.evaluate("async () => { await show(active.n, 'form'); }")
            page.evaluate("paintPalette(active)")
            self.assertIn("ЛишняяКолонка", status.inner_text())
            self.assertEqual(page.evaluate("listWarnings"), ["warning"])
            if os.environ.get("LANGUAGE_SHOTS"):
                from test_language import shot
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    shot(page, "borrow-warning-" + theme)
        register = xml(self.ext / "AccountingRegisters/Счета.xml")[0]
        self.assertEqual(register.findtext("ChildObjects/Attribute/Properties/Name"), "Текст")

    def test_accounting_list_and_unknown_table(self):
        register = self.accounting_form(
            descriptor("Resource", "Сумма") + descriptor("Resource", "Итог"),
            ("Итоги", "AccountingRegister.Счета.BalanceAndTurnovers", "СуммаOpeningBalanceDr", ""),
            ("Проводки", "AccountingRegister.Счета.DrCrTurnovers", "ИтогОборот", ""),
            ("Прочее", "AccountingRegister.Прочее.Unknown", "Итог", ""))
        self.assertEqual(register.findtext("Properties/Correspondence"), "true")
        self.assertEqual([p.text for p in register.findall("ChildObjects/Resource/Properties/Name")], ["Сумма", "Итог"])
        self.assertFalse((self.ext / "AccountingRegisters/Прочее.xml").exists())

    def test_accounting_splitted_balances(self):
        resources = ("Сумма", "Вес", "Итог", "Размер", "Цена", "ЦенаОборот", "СуммаSplitted")
        register = self.accounting_form(
            "".join(descriptor("Resource", name) for name in resources),
            ("Дебет", "AccountingRegister.Счета.Balance", "СуммаSplittedBalanceDr", ""),
            ("Кредит", "AccountingRegister.Счета.Balance", "ВесРазвернутыйОстатокКт", ""),
            ("Начало", "AccountingRegister.Счета.BalanceAndTurnovers", "ИтогOpeningSplittedBalanceCr", ""),
            ("Конец", "AccountingRegister.Счета.BalanceAndTurnovers", "РазмерКонечныйРазвернутыйОстатокДт", ""),
            ("Обороты", "AccountingRegister.Счета.Turnovers", "ЦенаОборот", ""))
        self.assertCountEqual([p.text for p in register.findall("ChildObjects/Resource/Properties/Name")],
                              ["Сумма", "Вес", "Итог", "Размер", "ЦенаОборот"])
        self.assertFalse((self.ext / "ChartsOfAccounts/План.xml").exists())

    def check_accounting_columns(self, table, quantity, currency, *, main=False):
        columns = f"<Field><field>{quantity}</field></Field><Field><field>{currency}</field></Field>"
        register = self.accounting_form(
            descriptor("Resource", "Количество", "<Balance>false</Balance>") +
            descriptor("Dimension", "Валюта", "<Balance>false</Balance>") + descriptor("Resource", "Итог"),
            ("Список", "AccountingRegister.Счета" + table, "AccountDr", columns), main=main)
        self.assertEqual(register.findtext("Properties/Correspondence"), "true")
        self.assertEqual(register.findtext("Properties/ChartOfAccounts"), "ChartOfAccounts.План")
        self.assertTrue((self.ext / "ChartsOfAccounts/План.xml").exists())
        self.assertEqual([p.text for p in register.findall("ChildObjects/*/Properties/Balance")], ["false", "false"])
        self.assertCountEqual([p.text for p in register.findall("ChildObjects/*/Properties/Name")],
                              ["Количество", "Валюта"])
        self.assertEqual(self.ask("borrow_metadata", fqn=FQN)["files"], [])

    def test_accounting_register_columns(self):
        self.check_accounting_columns("", "КоличествоDr", "ВалютаCr", main=True)

    def test_accounting_records_columns(self):
        self.check_accounting_columns(".RecordsWithExtDimensions", "КоличествоКт", "ВалютаДт")

    def test_accounting_dr_cr_turnovers_columns(self):
        self.check_accounting_columns(".DrCrTurnovers", "КоличествоDr", "ВалютаCr")

    def test_accounting_existing_dimension(self):
        register = self.accounting_form(
            descriptor("Dimension", "Валюта", "<Balance>false</Balance>"),
            ("Движения", "AccountingRegister.Счета", "ВалютаCr", ""), existing="Dimension.Валюта")
        self.assertEqual(register.findtext("Properties/Correspondence"), "true")
        self.assertEqual(register.findtext("ChildObjects/Dimension/Properties/Balance"), "false")
        self.assertFalse((self.ext / "ChartsOfAccounts/План.xml").exists())

    def test_additional_lists_in_layout(self):
        self.register_form(
            ("Остатки", "AccumulationRegister.Запасы.Balance", "Место", "<Field><field>ВесBalance</field></Field>"),
            ("Обороты", "AccumulationRegister.Запасы.Turnovers", "ЦенаОборот", ""),
            ("Цены", "InformationRegister.Цены", "Виден", ""))
        before = files(self.src)
        self.legacy_form()
        self.assertFalse((self.ext / "AccumulationRegisters").exists())
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.get_by_role("button", name="Добавить разметку").click()
            page.wait_for_function("active?.doc?.extensionForm && !active.doc.extensionForm.minimal")
        register = xml(self.ext / "AccumulationRegisters/Запасы.xml")[0]
        self.assertCountEqual([p.text for p in register.findall("ChildObjects/*/Properties/Name")],
                              ["Место", "Вес", "ЦенаОборот"])
        info = xml(self.ext / "InformationRegisters/Цены.xml")[0]
        self.assertEqual([p.text for p in info.findall("ChildObjects/Resource/Properties/Name")], ["Виден"])
        self.assertEqual(files(self.src), before)

    def test_select_one_additional_list(self):
        self.register_form(("Срез", "InformationRegister.Цены.SliceLast", "Виден", ""),
                           ("Остатки", "AccumulationRegister.Запасы.Balance", "ВесОстаток", ""))
        self.add(fqn=FQN, mainAttribute="Layout")
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.locator("#formData [data-field]").get_by_text("Срез", exact=True).click(button="right")
            page.locator("#context").get_by_text("Заимствовать", exact=True).click()
            page.locator("#formData .inheritedField").filter(has_text="Срез").wait_for(state="detached")
        self.assertFalse((self.ext / "AccumulationRegisters").exists())
        info = xml(self.ext / "InformationRegisters/Цены.xml")[0]
        self.assertEqual([p.text for p in info.findall("ChildObjects/Resource/Properties/Name")], ["Виден"])

    def test_tool_enums(self):
        names = self.call(("get_server_status", {}))[0]["tools"]
        self.assertIn("borrow_metadata", names)
        guides = self.call(*[("get_tool_guide", dict(toolName=name)) for name in names])

        def check(value):
            if isinstance(value, dict):
                self.assertNotIn("", value.get("enum", []), name)
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)

        for name, guide in zip(names, guides, strict=True):
            check(guide["schema"])

    def test_basic_list(self):
        picture = BODY[:-4] + "/Items/Проба/Picture.png"
        button = '<Button name="Проба" id="3">'
        source = listing(["Create", "Refresh", "Close"]).replace(
            button, button + "<CommandName>Form.Command.Проба</CommandName><Picture><xr:Abs>Picture.png</xr:Abs></Picture>")
        write(self.src, BODY, source.replace("</Attributes>", "<ConditionalAppearance><item/></ConditionalAppearance></Attributes>"))
        write(self.src, picture, "Картинка")
        before = files(self.src)
        reply = self.ask("borrow_metadata", modulePath=MODULE)
        self.assertCountEqual(reply["files"], ["Configuration.xml", "Catalogs/Краски.xml", FORM + ".xml", BODY, picture])
        self.assertEqual(reply["fileCount"], 5)
        self.assertEqual(reply["objects"], ["Catalog.Краски", FQN])
        form = xml(self.ext / BODY)
        for part in (form, form.find("BaseForm")):
            self.assertEqual([n.tag for n in part if n.tag != "BaseForm"],
                             ["CommandSet", "AutoCommandBar", "ChildItems", "Attributes"])
            self.assertEqual([n.text for n in part.find("CommandSet")], ["Close"])
            self.assertEqual([n.tag for n in part.find("Attributes")], ["ConditionalAppearance"])
            self.assertEqual([n.get("name") for n in part.find("ChildItems")], ["Таблица", "Проба"])
            self.assertEqual(part.findtext("ChildItems/Button/CommandName"), "0")
            self.assertIsNone(part.find(".//DataPath"))
            self.assertIsNone(part.find(".//Value"))
            self.assertEqual(part.find("AutoCommandBar").get("id"), "-1")
        self.assertFalse((self.ext / "FunctionalOptions").exists())
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertEqual(state["origin"], "borrowed")
        self.assertFalse(state["extensionForm"]["outdated"])
        self.assertNotIn("minimal", state["extensionForm"])
        self.assertEqual([n["origin"] for n in state["children"]], ["borrowed", "borrowed"])
        self.assertEqual(state["attributes"][0]["origin"], "source")
        self.assertEqual(state["commands"][0]["origin"], "source")
        self.add(fqn=FQN, mainAttribute="Form")
        self.assertEqual((self.ext / BODY).read_bytes(), borrowed_form_xml(self.src / BODY, "Form"))
        self.assertEqual(self.text(self.ext, picture), "Картинка")
        self.assertEqual(files(self.src), before)

    def test_dynamic_list_in_extension(self):
        before = files(self.src)
        self.add(fqn=FQN, mainAttribute="Form")
        original = (self.ext / BODY).read_bytes().split(b"<BaseForm", 1)[1]
        options = dict(formPath=FQN, name="Список")
        info = self.ask("form_dynamic_list", **options)
        self.assertEqual(info["sections"]["functionalOptions"], [dict(name=n) for n in OPTIONS])
        update = dict(functionalOptions=[dict(name=next(iter(OPTIONS)))],
                      order=[dict(field="Description", direction="Asc")])
        updated = self.ask("form_dynamic_list", **options, revision=info["revision"], sections=update)
        self.assertTrue(updated.get("updated"), updated)
        own = self.ask("form_dynamic_list", formPath=FQN, name="Другой", create=True,
                       revision=updated["revision"], settings=dict(table="Catalog.Краски"))
        self.assertTrue(own.get("updated"), own)
        current = (self.ext / BODY).read_bytes()
        self.assertEqual(current.split(b"<BaseForm", 1)[1], original)
        self.assertEqual(files(self.src), before)
        info = self.ask("form_dynamic_list", **options)
        self.assertEqual(info["sections"]["functionalOptions"], update["functionalOptions"])
        unknown = self.ask("form_dynamic_list", **options, revision=info["revision"],
                           sections=dict(functionalOptions=[dict(name="Неизвестная")]))
        self.assertTrue("error" in unknown or "refused" in unknown)
        self.assertEqual((self.ext / BODY).read_bytes(), current)

    def test_basic_form_by_name(self):
        owner = "Catalogs/Краски.xml"
        config = "Configuration.xml"
        write(self.src, config, self.text(self.src, config).replace("<ChildObjects>", "<ChildObjects><Catalog>Лишний</Catalog>"))
        describe(self.src, "Catalogs/Лишний.xml", descriptor("Catalog", "Лишний"))
        describe(self.src, owner, descriptor("Catalog", "Краски", "<CodeLength>9</CodeLength>"
                 "<Owners><xr:Item>Catalog.Лишний</xr:Item></Owners>", "<Form>Палитра</Form>"))
        body = listing(["Write"]).replace("cfg:DynamicList", "cfg:CatalogObject.Краски")
        write(self.src, BODY, body.replace("Список.Description", "Список.Пробы.Вес"))
        with self.page() as page:
            result = page.evaluate("async path => projects.borrow(await resolveFileNode(path))", FORM + ".xml")
        self.assertEqual(result["objects"], ["Catalog.Краски", FQN])
        self.assertIsNone(xml(self.ext / owner)[0].find("Properties/CodeLength"))
        self.assertEqual(set(files(self.ext)), {Path(p) for p in ("Configuration.xml", owner, FORM + ".xml", BODY)})
        form = xml(self.ext / BODY)
        for part in (form, form.find("BaseForm")):
            self.assertEqual(part.findtext("CommandSet/ExcludedCommand"), "Write")
            self.assertIsNotNone(part.find("ChildItems/Table/ChildItems/LabelField"))
            self.assertIsNone(part.find("Attributes/Attribute"))
            self.assertIsNone(part.find(".//DataPath"))

    def repeat_module(self):
        before = files(self.ext)
        reply = self.ask("borrow_metadata", modulePath=MODULE)
        self.assertEqual(reply.get("files"), [], reply)
        self.assertEqual(reply["objects"], [])
        self.assertEqual(files(self.ext), before)
        return reply

    def test_repeat_removed_style(self):
        config = self.text(self.src, "Configuration.xml")
        write(self.src, "Configuration.xml", config.replace("</ChildObjects>", "<StyleItem>Краска</StyleItem></ChildObjects>"))
        style = "StyleItems/Краска.xml"
        describe(self.src, style, descriptor("StyleItem", "Краска", "<Type>Color</Type>"))
        original = listing(["Close"])
        write(self.src, BODY, original.replace("<UserVisible>", "<BackColor>style:Краска</BackColor><UserVisible>", 1))
        root = self.add(modulePath=MODULE)
        self.assertEqual(root.findtext("BaseForm//BackColor"), "style:Краска")
        self.assertTrue((self.ext / style).is_file())
        write(self.src, "Configuration.xml", config)
        write(self.src, BODY, original)
        (self.src / style).rename(self.folder / "Краска.xml")
        self.repeat_module()

    def test_repeat_additional_list(self):
        self.register_form(("Остатки", "AccumulationRegister.Запасы.Balance", "ВесОстаток", ""),
                           ("Цены", "InformationRegister.Цены", "Виден", ""))
        self.add(fqn=FQN, mainAttribute="Layout")
        # The saved form already has both lists, without adopting the fields of their tables.
        (self.ext / BODY).write_bytes(borrowed_form_xml(self.src / BODY, "Form"))
        self.assertEqual(len(xml(self.ext / BODY).findall("BaseForm/Attributes/Attribute/Settings/MainTable")), 2)
        self.assertFalse((self.ext / "InformationRegisters/Цены.xml").exists())
        self.repeat_module()

    def test_repeat_legacy_conflict(self):
        self.legacy_form()
        for folder, width in ((self.src, 80), (self.ext, 60)):
            write(folder, BODY, self.text(folder, BODY).replace("<AutoCommandBar", f"<Width>{width}</Width><AutoCommandBar", 1))
        reply = self.repeat_module()
        self.assertIn("Обновить форму", reply.get("hint", ""))
        self.assertIn("refresh_form", reply["hint"])
        rev = self.ask("read_module_source", modulePath=MODULE)["revision"]
        code = '&После("ПриОткрытии")\nПроцедура ПослеОткрытия(Отказ)\nКонецПроцедуры'
        saved = self.ask("edit_module_method", modulePath=MODULE, revision=rev, action="add",
                         name="ПослеОткрытия", source=code)
        self.assertNotIn("error", saved)
        self.assertIn(code, self.text(self.ext, MODULE))
        self.assertEqual(xml(self.ext / BODY).findtext("Width"), "60")
        self.assertIn("error", self.ask("borrow_metadata", modulePath=MODULE, mainAttribute="Form"))

    def test_borrow_field_hint(self):
        reply = self.ask("borrow_metadata", fqn=FQN)
        self.assertIn("mainAttribute=Form", reply.get("hint", ""))
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        result = self.ask("add_form_element", formPath=FQN, revision=state["revision"], dataPath="Список.Description")
        self.assertIn("Путь к данным не найден", result.get("error", ""))
        self.assertIn("mainAttribute=Form", result["error"])

    def test_basic_fqn(self):
        reply = self.ask("borrow_metadata", fqn=FQN)
        self.assertEqual(reply.get("objects"), ["Catalog.Краски", FQN], reply)
        self.assertCountEqual(reply["files"], ["Configuration.xml", "Catalogs/Краски.xml", FORM + ".xml", BODY])
        self.assertEqual((self.ext / BODY).read_bytes(), borrowed_form_xml(self.src / BODY))
        for args in ({"mainAttribute": "Layout", "fqn": FQN}, {"modulePath": MODULE, "mainAttribute": ""}):
            self.assertEqual(self.ask("borrow_metadata", **args)["files"], [])
        rev = self.ask("read_module_source", modulePath=MODULE)["revision"]
        code = '&После("ПриОткрытии")\nПроцедура ПослеОткрытия(Отказ)\nКонецПроцедуры'
        result = self.ask("edit_module_method", modulePath=MODULE, revision=rev, action="add",
                          name="ПослеОткрытия", source=code)
        self.assertNotIn("error", result)
        self.assertIn(code, self.text(self.ext, MODULE))

    def test_basic_common_and_report(self):
        cfg = "Configuration.xml"
        write(self.src, cfg, self.text(self.src, cfg).replace("</ChildObjects>",
              "<CommonForm>Окно</CommonForm><Report>Оттенки</Report></ChildObjects>"))
        describe(self.src, "Reports/Оттенки.xml", descriptor("Report", "Оттенки", children="<Form>Сводка</Form>"))
        for path, kind, props in (("CommonForms/Окно", "CommonForm", ""),
                                  ("Reports/Оттенки/Forms/Сводка", "Form",
                                   "<ReportResult>Итог</ReportResult><ReportFormType>Main</ReportFormType>")):
            describe(self.src, path + ".xml", descriptor(kind, path.split("/")[-1]))
            body, module = path + "/Ext/Form.xml", path + "/Ext/Form/Module.bsl"
            write(self.src, body, f'<Form version="2.21">{props}<AutoCommandBar name="Панель" id="-1"/>'
                  '<ChildItems><LabelDecoration name="Заголовок" id="1"/></ChildItems>'
                  '<Attributes><Attribute name="Итог" id="1"/></Attributes></Form>')
            write(self.src, module, "")
            result = self.ask("borrow_metadata", modulePath=module)
            expected = ["Configuration.xml", path + ".xml", body]
            if props:
                expected.append("Reports/Оттенки.xml")
            self.assertCountEqual(result["files"], expected)
            root = xml(self.ext / body)
            for part in (root, root.find("BaseForm")):
                self.assertEqual(part.find("ChildItems/LabelDecoration").get("name"), "Заголовок")
                self.assertIsNone(part.find("ReportResult"))
                self.assertEqual(part.findtext("ReportFormType"), "Main" if props else None)
                self.assertIsNone(part.find("Attributes/Attribute"))

    def test_basic_same_files(self):
        other = self.folder / "Второе"
        other.mkdir()
        config = "Configuration.xml"
        (other / config).write_bytes((self.ext / config).read_bytes())
        before = files(self.src)
        with self.page() as page:
            self.open_module(page, MODULE)
            result = page.evaluate("async () => await projects.borrow(active.n)")
        self.attach("extension", other, owner="main")
        reply = self.ask("borrow_metadata", other.name, modulePath=MODULE)
        self.assertCountEqual([p.removeprefix(f"@{self.target}/") for p in result["paths"]], reply["files"])
        self.assertEqual(result["objects"], reply["objects"])
        self.assertEqual(reply["objects"], ["Catalog.Краски", FQN])
        self.assertEqual(reply["fileCount"], 4)

        def contents(folder):
            # Only the new extension objects and their generated types get fresh UUIDs.
            data = files(folder)
            for path in list(data):
                if path.as_posix() not in ("Catalogs/Краски.xml", FORM + ".xml"):
                    continue
                root = xml(data[path])
                del root[0].attrib["uuid"]
                for tag in ("TypeId", "ValueId"):
                    for value in root.iter(tag):
                        value.text = ""
                data[path] = tostring(root)
            return data

        self.assertEqual(contents(self.ext), contents(other))
        self.assertEqual(files(self.src), before)

    def test_minimal_source_and_own(self):
        bar = ('<AutoCommandBar name="Панель" id="-1"><ChildItems><Button name="НаПанели" id="4">'
               '<CommandName>Form.Command.Проба</CommandName></Button></ChildItems></AutoCommandBar>')
        source = listing(["Create"]).replace('<AutoCommandBar name="Панель" id="-1"/>', "<Width>60</Width>" + bar)
        write(self.src, BODY, source.replace('<Command name="Проба" id="1">', '<Command name="Проба" id="1"><Action>Тест</Action>'))
        self.legacy_form()
        own = '<ChildItems><InputField name="Свой" id="1"><Width>9</Width></InputField></ChildItems>'
        write(self.ext, BODY, self.text(self.ext, BODY).replace("<Attributes/>", own + "<Attributes/>", 1))
        before = files(self.src), files(self.ext)
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertEqual([n["origin"] for n in state["children"]], ["source", "source", "own"])
        table, button, local = state["children"]
        self.assertEqual(state["Width"], "60")
        self.assertEqual(state["bar"][0]["origin"], "source")
        self.assertEqual(state["commands"][0]["handler"], "Тест")
        self.assertIn(dict(name="НаПанели", origin="source", command="Form.Command.Проба"), state["buttons"])
        args = dict(formPath=FQN, revision=state["revision"])
        ref, own_ref = table["ref"], local["ref"]
        props = self.ask("form_element_properties", **args, refs=[ref])["properties"]
        self.assertIn(("DataPath", "Список", "readonly"), [(p["key"], p["value"], p["kind"]) for p in props])
        bind = dict(moduleRevision=state["moduleRevision"], createHandler=True)
        changes = [dict(name="Width", value=21)]
        calls = [
            ("form_element_properties", dict(refs=[own_ref, ref], changes=changes)),
            ("remove_form_elements", dict(refs=[own_ref, ref])),
            ("move_form_element", dict(element="Таблица", target="Свой", position="before")),
            ("move_form_element", dict(element="Свой", target="Проба", position="after")),
            ("add_form_fields", dict(fields=["Цвет"])),
            ("add_form_element", dict(kind="InputField", parent="Таблица")),
            ("add_form_element", dict(kind="Button", command="Проба")),
            ("add_form_element", dict(dataPath="Список.Description")),
            ("bind_form_event", dict(bind, event="OnChange", elementRef=ref)),
            ("bind_form_command", dict(bind, command="Другая", handler="Новая", button=button["name"])),
        ]
        results = self.call(*[(name, dict(extra, **args, projectName="Дополнение")) for name, extra in calls])
        for (name, _), reply in zip(calls, results, strict=True):
            with self.subTest(tool=name):
                self.assertIn("mainAttribute=Form", reply.get("error", ""))
        self.assertEqual((files(self.src), files(self.ext)), before)
        changed = self.ask("form_element_properties", **args, refs=[own_ref], changes=changes)
        self.assertEqual(changed.get("updated"), 1, changed)
        self.assertEqual(xml(self.ext / BODY).findtext("ChildItems/InputField/Width"), "21")
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")
            page.locator("#outline [data-ref]").filter(has_text="Свой").click()
            page.locator('#palette [data-key="Width"] input').fill("25")
            page.evaluate("saveActive()")
            self.assertEqual(xml(self.ext / BODY).findtext("ChildItems/InputField/Width"), "25")
        self.assertIsNone(xml(self.ext / BODY).find("ChildItems/Table"))
        self.assertEqual(files(self.src), before[0])

    def test_minimal_large_form(self):
        items = "".join(f'<InputField name="Поле{i}" id="{i}"><Width>12</Width></InputField>' for i in range(1, 1501))
        write(self.src, BODY, '<Form version="2.21"><AutoCommandBar name="Панель" id="-1"/>'
              f'<ChildItems>{items}</ChildItems><Attributes/></Form>')
        self.legacy_form()
        dump = app.Dump(self.ext)
        dump.base_configuration, dump.base_dump = str(self.src), app.Dump(self.src)
        raw = (self.ext / BODY).read_bytes()
        view = app.document(dump, BODY, raw)
        self.assertEqual(len(view["layout"]["children"]), 1500)
        refs = {n["id"] for n in view["nodes"] if n.get("extensionOrigin") == "source"}
        self.assertTrue(all(item["ref"] in refs for item in view["layout"]["children"]))
        self.assertEqual((self.ext / BODY).read_bytes(), raw)

    def test_minimal_direct(self):
        write(self.src, BODY, listing([]).replace('id="-1"/>', 'id="-1"><Autofill>false</Autofill></AutoCommandBar>'))
        self.legacy_form()
        dump = app.Dump(self.ext)
        dump.base_configuration, dump.base_dump = str(self.src), app.Dump(self.src)
        raw = (self.ext / BODY).read_bytes()
        view = app.document(dump, BODY, raw)
        self.assertEqual(len(view["layout"]["children"]), 2)
        nodes = {n["id"]: n for n in view["nodes"]}
        bar = nodes[view["layout"]["barRef"]]
        self.assertEqual((bar["kind"], bar["extensionOrigin"]), ("AutoCommandBar", "borrowed"))
        self.assertTrue(bar["support"])
        autofill = next(p for p in bar["props"] if p["key"] == "Autofill")
        self.assertEqual((autofill["value"], autofill["kind"]), ("false", "readonly"))
        for item in view["layout"]["children"]:
            node = nodes[item["ref"]]
            self.assertEqual((node["support"], node["extensionOrigin"]), (0, "source"))
            self.assertTrue(all(p["kind"] == "readonly" for p in node["props"]))
        describe(self.src, FORM + ".xml", descriptor("Form", "Палитра"))
        for missing in (False, True):
            if missing:
                dump.base_configuration = None
                dump.project_prefix = "@ext/"
            doc = app.document(dump, BODY, raw)
            self.assertIn("недоступна", doc["extensionForm"]["reason"])
            self.assertFalse(doc["layout"]["children"])

    def test_minimal_command_bars(self):
        bar = ('<AutoCommandBar name="Панель" id="-1"><ChildItems><Button name="Исходная" id="4"/>'
               '</ChildItems></AutoCommandBar>')
        write(self.src, BODY, listing([]).replace('<AutoCommandBar name="Панель" id="-1"/>', bar))
        self.legacy_form()
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        for kind, name, parent in (("Table", "Своя", ""), ("Button", "Первая", "Панель"),
                                   ("Button", "Вторая", "СвояКоманднаяПанель")):
            state = self.ask("add_form_element", formPath=FQN, revision=state["revision"], kind=kind, name=name, parent=parent)
            self.assertEqual(state.get("name"), name, state)
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertEqual([n["origin"] for n in state["bar"]], ["source", "own"])
        self.assertEqual(state["children"][-1]["bar"][0]["origin"], "own")
        self.assertIsNone(xml(self.ext / BODY).find("BaseForm/AutoCommandBar/ChildItems"))

    def test_minimal_editor_bars(self):
        self.legacy_form()
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.ask("add_form_element", formPath=FQN, revision=state["revision"], kind="Table", name="Своя")
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            for ref in (state["barRef"], None, state["children"][-1]["barRef"]):
                if ref:
                    page.locator(f'#outline [data-ref="{ref}"]').click()
                self.assertTrue(page.is_enabled("#addFormElement"))
                page.click("#addFormElement")
                page.select_option("#formElementKinds", "Button")
                page.click("#wsApply")
                page.wait_for_selector("#wsDialog", state="hidden")
            page.evaluate("saveActive()")
            page.wait_for_function("!active.saving && !active.dirty")
        form = xml(self.ext / BODY)
        self.assertEqual(len(form.findall("AutoCommandBar/ChildItems/Button")), 2)
        self.assertEqual(len(form.findall("ChildItems/Table/AutoCommandBar/ChildItems/Button")), 1)
        self.assertIsNone(form.find("BaseForm/AutoCommandBar/ChildItems"))

    def test_minimal_auto_name(self):
        write(self.src, BODY, listing([]).replace('<Button name="Проба"', '<Button name="кнопка1"'))
        self.legacy_form()
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        own = self.ask("add_form_element", formPath=FQN, revision=state["revision"], kind="Button")
        self.assertEqual(own.get("name"), "Кнопка2", own)
        form = self.add(fqn=FQN)
        self.assertCountEqual([b.get("name") for b in form.findall("ChildItems/Button")], ["кнопка1", "Кнопка2"])

    def test_offer_main_attribute(self):
        write(self.src, BODY, '<Form version="2.21"><AutoCommandBar name="Панель" id="-1"/>'
              '<ChildItems><UsualGroup name="Раздел" id="1"/></ChildItems><Attributes>'
              '<Attribute name="Запись" id="1"><Type><Type>cfg:CatalogObject.Краски</Type></Type>'
              '<MainAttribute>true</MainAttribute></Attribute></Attributes></Form>')
        self.add(fqn=FQN, mainAttribute="Layout")
        owner = "Catalogs/Краски.xml"
        field = descriptor("Attribute", "Доступен", BOOLEAN)
        write(self.ext, owner, self.text(self.ext, owner).replace("<Form>", field + "<Form>"))
        before = files(self.ext)
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.locator("#formData .mainAttribute [data-expand]").click()
            source = page.locator('#formData [data-form-path="Запись.Доступен"]')
            group = page.locator('#outline [title^="Раздел"]').first
            expect(source).to_be_visible()
            for action in ("drag", "path"):
                if action == "drag":
                    source.drag_to(group)
                    expect(page.locator("#wsFields")).to_contain_text('"Запись"')
                    page.click("#wsCancel")
                    self.assertFalse(page.evaluate("active.dirty"))
                    self.assertEqual(files(self.ext), before)
                    source.drag_to(group)
                else:
                    group.click()
                    page.click("#addFormElement")
                    page.click("#elementByPath")
                    page.fill("#newDataPath", "Запись.Доступен")
                    page.click("#wsApply")
                expect(page.locator("#wsFields")).to_contain_text('"Запись"')
                page.get_by_role("button", name="Заимствовать и добавить").click()
                expect(page.locator("#wsDialog")).not_to_be_visible()
                self.assertEqual(page.evaluate("active.doc.layout.children[0].children[0].name"), "Доступен")
                self.assertEqual(files(self.ext), before)
                if action == "drag":
                    page.evaluate("historyStep(false)")
                    self.assertFalse(page.evaluate("active.dirty"))
                    self.assertTrue(page.evaluate("active.doc.baseFormAttributes.some(n => n.name === 'Запись')"))
            page.evaluate("saveActive()")
            self.assertFalse(page.evaluate("active.dirty"))
        form = xml(self.ext / BODY)
        self.assertEqual(form.findtext("ChildItems/UsualGroup/ChildItems/CheckBoxField/DataPath"), "Запись.Доступен")
        for root in (form, form.find("BaseForm")):
            self.assertEqual(root.findtext("Attributes/Attribute/MainAttribute"), "true")
        self.assertEqual((self.ext / owner).read_bytes(), before[Path(owner)])

    def test_offered_attribute_adopts_the_fields_of_the_form(self):
        owner = "Catalogs/Краски.xml"
        reference = "<Type><v8:Type>cfg:CatalogRef.Отделы</v8:Type></Type>"
        write(self.src, "Configuration.xml", self.text(self.src, "Configuration.xml").replace(
            "<Catalog>Краски</Catalog>", "<Catalog>Краски</Catalog><Catalog>Отделы</Catalog>"))
        describe(self.src, "Catalogs/Отделы.xml", descriptor("Catalog", "Отделы"))
        write(self.src, owner, self.text(self.src, owner).replace(
            "<Form>", descriptor("Attribute", "Отдел", reference) + descriptor("Attribute", "Лишний", BOOLEAN) + "<Form>"))
        write(self.src, BODY, '<Form version="2.21"><AutoCommandBar name="Панель" id="-1"/>'
              '<ChildItems><UsualGroup name="Раздел" id="1"/><InputField name="Отдел" id="2">'
              '<DataPath>Запись.Отдел</DataPath></InputField></ChildItems><Attributes>'
              '<Attribute name="Запись" id="1"><Type><Type>cfg:CatalogObject.Краски</Type></Type>'
              '<MainAttribute>true</MainAttribute></Attribute></Attributes></Form>')
        self.add(fqn=FQN, mainAttribute="Layout")
        write(self.ext, owner, self.text(self.ext, owner).replace(
            "<Form>", descriptor("Attribute", "Доступен", BOOLEAN) + "<Form>"))
        self.assertNotIn("Отдел", self.text(self.ext, owner))
        before = files(self.ext)
        sample = copytree(self.ext, self.folder / "Образец", ignore=ignore_patterns(".*"))
        copy = self.attach("extension", sample, owner="main")
        self.ws.change(dict(op="borrow", revision=self.ws.state["revision"], id=copy, path=FORM + ".xml",
                            kind="Form", name="Палитра", formAttribute="Запись", mainAttribute="Form"))
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            page.evaluate("""() => { void formElementsDraft.paste(active,
                {dataPath: "Запись.Доступен", parent: "Раздел", before: ""}); }""")
            page.get_by_role("button", name="Заимствовать и добавить").click()
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.assertEqual(files(self.ext), before)
            self.assertIsNone(page.evaluate("saveTab(active)"))
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertIn("Запись.Отдел", page.evaluate("Object.keys(active.doc.formPaths)"))
        known = {uid for raw in files(self.src).values() for uid in re.findall(rb'uuid="([^"]+)"', raw)}

        def content(root):
            """New identifiers are random. The links to the main configuration must be the same."""
            return {path: re.sub(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
                                 lambda m: m[0] if m[0] in known else b"new", raw)
                    for path, raw in files(root).items() if path != Path(BODY)}

        self.assertEqual(content(self.ext), content(sample))
        self.assertIn("Отдел", self.text(self.ext, owner))
        self.assertNotIn("Лишний", self.text(self.ext, owner))
        self.assertTrue((self.ext / "Catalogs/Отделы.xml").is_file())
        form = xml(self.ext / BODY)
        self.assertEqual(form.findtext("ChildItems/UsualGroup/ChildItems/CheckBoxField/DataPath"), "Запись.Доступен")
        self.assertEqual(form.findtext("BaseForm/ChildItems/InputField/DataPath"), "Запись.Отдел")

    def test_borrowed_layout_actions(self):
        self.add(fqn=FQN, mainAttribute="Layout")
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            for tab, name in (("Реквизиты", "Список"), ("Команды", "Проба")):
                page.locator(f'#dataTabs [data-pane="{tab}"]').click()
                field = page.locator("#formData [data-field]").filter(has_text=name)
                field.click()
                self.assertTrue(page.is_enabled("#formEvents"))
                self.assertTrue(page.is_enabled("#bindCommand"))
                if tab == "Реквизиты":
                    self.assertIn("доступно заимствование", field.get_attribute("title"))
                page.click("#formEvents")
                self.assertEqual(page.input_value("#bindEvent"), "OnOpen")
                page.click("#wsCancel")
                page.click("#bindCommand")
                page.wait_for_selector("#bindName")
                page.click("#wsCancel")

    def test_unbind_selected_event(self):
        self.add(modulePath=MODULE)
        for call, handler in (("before", "ДоОткрытия"), ("after", "ПослеОткрытия")):
            state = self.ask("get_form_layout_snapshot", formPath=FQN)
            result = self.ask("bind_form_event", formPath=FQN, event="OnOpen", handler=handler,
                              createHandler=True, callType=call, revision=state["revision"],
                              moduleRevision=state["moduleRevision"])
            self.assertNotIn("error", result)
        module = (self.ext / MODULE).read_bytes()
        before = (self.ext / BODY).read_bytes()
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            page.click("#formEvents")
            page.check('input[name="callType"][value="after"]')
            expect(page.locator("#bindMethod")).to_have_value("ПослеОткрытия")
            expect(page.locator("#bindEvent option:checked")).to_contain_text("ПослеОткрытия")
            page.fill("#bindMethod", "")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Снять привязку")
            self.assertEqual((self.ext / BODY).read_bytes(), before)
            page.get_by_role("button", name="Снять привязку").click()
            expect(page.locator("#wsFields")).to_contain_text("ПослеОткрытия")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            page.click("#formEvents")
            page.check('input[name="callType"][value="after"]')
            expect(page.get_by_role("button", name="Снять привязку")).not_to_be_visible()
        events = xml(self.ext / BODY).findall("Events/Event")
        self.assertEqual([e.text for e in events], ["ДоОткрытия"])
        self.assertEqual((self.ext / MODULE).read_bytes(), module)

    def test_minimal_global_commands(self):
        group = ('<ButtonGroup name="Группа" id="4"><CommandSource>FormCommandPanelGlobalCommands</CommandSource>'
                 '</ButtonGroup>')
        write(self.src, BODY, listing([]).replace('id="-1"/>', f'id="-1"><ChildItems>{group}</ChildItems></AutoCommandBar>'))
        command = descriptor("Command", "Печать", "<Group>FormCommandBarImportant</Group>"
                             "<CommandParameterType><Type>cfg:CatalogRef.Краски</Type></CommandParameterType>")
        path = "Catalogs/Краски.xml"
        write(self.src, path, self.text(self.src, path).replace("<Form>Палитра</Form>", command + "<Form>Палитра</Form>"))
        self.legacy_form()
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        commands = state["listSources"]["Список"].get("globalCommands", [])
        self.assertEqual([c["CommandName"] for c in commands], ["Catalog.Краски.Command.Печать"])

    def test_basic_editor_interception(self):
        write(self.src, MODULE, "&НаКлиенте\nПроцедура ПриОткрытии(Отказ)\nКонецПроцедуры\n")
        with self.page() as page:
            self.open_module(page, MODULE)
            page.evaluate("jumpLine(2)")
            page.keyboard.press("Alt+Shift+F2")
            page.click("#wsApply")
            page.wait_for_function("path => active?.path === path && active.dirty", arg=f"@{self.target}/{MODULE}")
            self.assertIn('&После("ПриОткрытии")', page.evaluate("editor.getValue()"))
            page.keyboard.press("ControlOrMeta+s")
            page.wait_for_function("!active.dirty && !active.saving")
            page.evaluate("async path => { await show(await resolveFileNode(path), 'form'); }",
                          f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.assertFalse(page.evaluate("active.doc.extensionForm.outdated"))
            self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
            self.assertIn("Основа актуальна", page.inner_text("#extensionFormStatus"))
            self.assertIn("Таблица", page.inner_text("#outline"))
            self.assertNotIn("Добавить разметку", page.inner_text("#extensionFormStatus"))

    def interception(self, page, path, call):
        """The "Тип вызова" window of the command run on a procedure of the source module."""
        expect(page.locator("#wsTitle")).to_have_text("Тип вызова")
        page.check(f'input[name="callType"][value="{call}"]')
        page.click("#wsApply")
        page.wait_for_selector("#wsDialog", state="hidden")
        page.wait_for_function("path => active?.path === path && active.ready", arg=f"@{self.target}/{path}")
        return page.evaluate("editor.getValue()").replace("\r\n", "\n")

    def command_form(self):
        """The source form with a command whose action is a procedure of the form module."""
        write(self.src, BODY, listing([]).replace(
            '<Command name="Проба" id="1">', '<Command name="Проба" id="1"><Action>ОбработкаПробы</Action>'))
        write(self.src, MODULE, "&НаКлиенте\nПроцедура ОбработкаПробы(Команда)\nКонецПроцедуры\n")

    def test_button_navigation(self):
        self.command_form()
        write(self.src, BODY, self.text(self.src, BODY).replace(
            '<Button name="Проба" id="3">', '<Button name="Кнопка" id="3"><CommandName>Form.Command.Проба</CommandName>'))
        self.add(fqn=FQN, mainAttribute="Layout")
        before = files(self.ext), files(self.src)
        with self.page() as page:
            for prefix in (f"@{self.target}/", ""):
                page.evaluate("path => window.openReference(path)", prefix + FORM + ".xml")
                page.wait_for_function("path => active?.mode === 'form' && active.ready && active.path === path",
                                       arg=prefix + BODY)
                button = page.locator("#outline [data-ref]").filter(has_text="Кнопка").last
                button.click(button="right")
                page.locator("#context").get_by_text("Перейти к команде формы", exact=True).click()
                expect(page.locator("#formData .picked [data-field]")).to_have_text("Проба")
                button.click(button="right")
                page.locator("#context").get_by_text("Перейти к обработчику", exact=True).click()
                page.wait_for_function("p => active?.path === p && editor.getPosition()?.lineNumber === 2", arg=MODULE)
                self.assertFalse(page.evaluate("tabs.some(t => t.dirty)"))
                page.evaluate("editor.setPosition({lineNumber:1, column:1})")
        self.assertEqual((files(self.ext), files(self.src)), before)

    def designer_menu(self, page):
        """The context menu of the selected command in the form designer of the source configuration."""
        page.evaluate("path => window.openReference(path)", FORM + ".xml")
        page.wait_for_function("active?.mode === 'form' && active.ready")
        page.locator('#dataTabs [data-pane="Команды"]').click()
        page.locator("#formData .dataRow").filter(has_text="Проба").first.click(button="right")
        page.locator("#context").get_by_text("Добавить в расширение", exact=True).click()

    def designer_interception(self, page, call):
        """The command of the context menu of the selected command in the form designer."""
        self.designer_menu(page)
        return self.interception(page, MODULE, call)

    def test_method_adopts_the_form(self):
        """A procedure of a form module brings its form and its interceptor at once."""
        write(self.src, MODULE, "&НаСервере\nПроцедура ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)\n"
                                "\tСтандартнаяОбработка = Ложь;\nКонецПроцедуры\n")
        with self.page() as page:
            self.open_module(page, MODULE)
            page.evaluate("jumpLine(2)")
            page.keyboard.press("Alt+Shift+F2")
            text = self.interception(page, MODULE, "controlled")
            self.assertTrue(page.evaluate("active.dirty"))
        self.assertIn('&НаСервере\n&ИзменениеИКонтроль("ПриСозданииНаСервере")\n'
                      "Процедура Расш_ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)\n"
                      "\tСтандартнаяОбработка = Ложь;\nКонецПроцедуры", text)
        self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
        # The module appears in the extension only when the user saves the draft.
        self.assertFalse((self.ext / MODULE).exists())

    def test_designer_method_adopts_the_form(self):
        self.command_form()
        with self.page() as page:
            text = self.designer_interception(page, "instead")
        self.assertIn('&НаКлиенте\n&Вместо("ОбработкаПробы")\n'
                      "Процедура Расш_ОбработкаПробы(Команда)\n"
                      "\tПродолжитьВызов(Команда);\nКонецПроцедуры", text)
        self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
        self.assertFalse((self.ext / MODULE).exists())

    def test_designer_method_in_the_adopted_form(self):
        self.command_form()
        self.add(fqn=FQN)
        before = (self.ext / BODY).read_bytes()
        with self.page() as page:
            text = self.designer_interception(page, "before")
        self.assertIn('&Перед("ОбработкаПробы")', text)
        self.assertEqual((self.ext / BODY).read_bytes(), before)

    def test_existing_interceptor_is_opened(self):
        write(self.src, MODULE, "&НаКлиенте\nПроцедура ПриОткрытии(Отказ)\nКонецПроцедуры\n")
        self.add(fqn=FQN)
        write(self.ext, MODULE, '&НаКлиенте\n&После("ПриОткрытии")\nПроцедура Расш_ПриОткрытии(Отказ)\n'
                                "\tСообщить(1);\nКонецПроцедуры\n")
        before = self.text(self.ext, MODULE)
        with self.page() as page:
            self.open_module(page, MODULE)
            page.evaluate("jumpLine(2)")
            page.keyboard.press("Alt+Shift+F2")
            text = self.interception(page, MODULE, "after")
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 3)
            self.assertFalse(page.evaluate("active.dirty"))
        self.assertEqual(text, before)

    def test_failed_adoption_keeps_the_module(self):
        self.command_form()
        # A leftover folder of the form stops the adoption before any file is written.
        write(self.ext, FORM + "/Ext/Form.xml", "<Form/>")
        with self.page() as page:
            self.designer_menu(page)
            expect(page.locator("#wsTitle")).to_have_text("Тип вызова")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Каталог объекта уже содержит файлы")
            expect(page.locator("#wsDialog")).to_be_visible()
            self.assertEqual(page.evaluate("active.path"), BODY)
        self.assertFalse((self.ext / MODULE).exists())
        self.assertNotIn("Палитра", self.text(self.ext, "Configuration.xml"))

    def designer(self, page):
        """The form designer of the source configuration."""
        page.evaluate("path => window.openReference(path)", FORM + ".xml")
        page.wait_for_function("active?.mode === 'form' && active.ready")

    def select_ref(self, page, ref):
        """The properties of the form itself or of one of its elements."""
        page.evaluate("ref => selectItem(active, ref)", ref)

    def event_command(self, page, key):
        """The "Добавить в расширение" command of the event property row."""
        return page.locator(f'#palette .eventProperty[data-key="{key}"] .borrowEvent')

    def form_event(self, handler="ПриСозданииНаСервере"):
        """The source form with the handler of its own event."""
        write(self.src, BODY, listing([]).replace(
            'id="-1"/>', f'id="-1"/><Events><Event name="OnCreateAtServer">{handler}</Event></Events>'))
        write(self.src, MODULE, f"&НаСервере\nПроцедура {handler}(Отказ, СтандартнаяОбработка)\n"
                                "\tСтандартнаяОбработка = Ложь;\nКонецПроцедуры\n")

    def table_event(self, handler="ПриАктивизацииСтроки"):
        """The source form with the handler of the event of its table."""
        write(self.src, BODY, listing([]).replace(
            "<DataPath>Список</DataPath>",
            f'<DataPath>Список</DataPath><Events><Event name="OnActivateRow">{handler}</Event></Events>'))
        write(self.src, MODULE, f"&НаКлиенте\nПроцедура {handler}(Элемент)\nКонецПроцедуры\n")

    def test_designer_form_event_adopts_the_form(self):
        """The handler of the form event brings the form and its interceptor at once."""
        self.form_event()
        with self.page() as page:
            self.designer(page)
            self.select_ref(page, "0")
            self.event_command(page, "OnCreateAtServer").click()
            text = self.interception(page, MODULE, "controlled")
            self.assertTrue(page.evaluate("active.dirty"))
        self.assertIn('&НаСервере\n&ИзменениеИКонтроль("ПриСозданииНаСервере")\n'
                      "Процедура Расш_ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)\n"
                      "\tСтандартнаяОбработка = Ложь;\nКонецПроцедуры", text)
        self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
        # The module appears in the extension only when the user saves the draft.
        self.assertFalse((self.ext / MODULE).exists())

    def test_designer_element_event_adopts_the_form(self):
        """The handler of an element event brings the form and its interceptor at once."""
        self.table_event()
        with self.page() as page:
            self.designer(page)
            ref = page.locator("#outline [data-ref]").filter(has_text="Таблица").first.get_attribute("data-ref")
            self.select_ref(page, ref)
            self.event_command(page, "OnActivateRow").click()
            text = self.interception(page, MODULE, "before")
        self.assertIn('&НаКлиенте\n&Перед("ПриАктивизацииСтроки")\n'
                      "Процедура Расш_ПриАктивизацииСтрокиПеред(Элемент)", text)
        self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
        self.assertFalse((self.ext / MODULE).exists())

    def test_designer_takes_the_current_handler(self):
        """A new binding replaces the handler offered by the adoption."""
        self.form_event()
        write(self.src, MODULE, self.text(self.src, MODULE) +
              "&НаСервере\nПроцедура ДругойОбработчик(Отказ, СтандартнаяОбработка)\n"
              "\tСтандартнаяОбработка = Ложь;\nКонецПроцедуры\n")
        with self.page() as page:
            self.designer(page)
            self.select_ref(page, "0")
            page.locator('#palette .eventProperty[data-key="OnCreateAtServer"] select').select_option(
                "use:ДругойОбработчик")
            expect(page.locator("#bindMethod")).to_have_value("ДругойОбработчик")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            page.wait_for_function(
                """() => active.ready && active.doc.bindingInfo.events
                    .some(e => e.event === 'OnCreateAtServer' && e.handler === 'ДругойОбработчик')""")
            self.select_ref(page, "0")
            self.event_command(page, "OnCreateAtServer").click()
            text = self.interception(page, MODULE, "before")
        self.assertIn('&Перед("ДругойОбработчик")', text)
        self.assertNotIn("ПриСозданииНаСервере", text)
        self.assertFalse((self.ext / MODULE).exists())

    def test_designer_forgets_the_removed_handler(self):
        """A removed binding leaves no handler for the adoption."""
        self.form_event()
        with self.page() as page:
            self.designer(page)
            self.select_ref(page, "0")
            expect(self.event_command(page, "OnCreateAtServer")).to_be_visible()
            page.locator('#palette .eventProperty[data-key="OnCreateAtServer"] .clearEvent').click()
            expect(page.locator("#wsTitle")).to_have_text("Снять привязку")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            page.wait_for_function(
                """() => active.ready && !active.doc.bindingInfo.events
                    .some(e => e.event === 'OnCreateAtServer' && e.handler)""")
            self.select_ref(page, "0")
            self.assertEqual(self.event_command(page, "OnCreateAtServer").count(), 0)
        self.assertFalse((self.ext / FORM).exists())

    def test_designer_element_adopts_only_the_form(self):
        """Without a chosen event the context menu adopts the form alone."""
        with self.page() as page:
            self.designer(page)
            page.locator("#outline [data-ref]").filter(has_text="Таблица").first.click(button="right")
            page.locator("#context button").filter(has_text="Добавить в расширение").click()
            page.wait_for_function("path => active?.path === path && active.mode === 'form' && active.ready",
                                   arg=f"@{self.target}/{BODY}")
            expect(page.locator("#wsDialog")).not_to_be_visible()
        self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
        self.assertFalse((self.ext / MODULE).exists())

    def test_designer_missing_procedure_stops(self):
        """A binding to a procedure outside the module stops before any request."""
        self.form_event("НетТакойПроцедуры")
        write(self.src, MODULE, "")
        before = files(self.ext)
        with self.page() as page:
            self.designer(page)
            self.select_ref(page, "0")
            self.event_command(page, "OnCreateAtServer").click()
            expect(page.locator("#status")).to_contain_text("не обнаружена в модуле формы")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.assertEqual(page.evaluate("active.mode"), "form")
        self.assertEqual(files(self.ext), before)

    def test_designer_old_layout_keeps_the_module(self):
        """The warning about the old form layout blocks only the interceptor."""
        self.form_event()
        self.legacy_form()
        write(self.src, BODY, self.text(self.src, BODY).replace('version="2.21"', 'version="2.22"', 1))
        module = (self.ext / MODULE).read_bytes()
        form = (self.ext / BODY).read_bytes()
        with self.page() as page:
            self.designer(page)
            self.select_ref(page, "0")
            self.event_command(page, "OnCreateAtServer").click()
            page.check('input[name="callType"][value="controlled"]')
            page.click("#wsApply")
            page.wait_for_selector("#wsDialog", state="hidden")
            page.wait_for_function("path => active?.path === path && active.ready", arg=f"@{self.target}/{MODULE}")
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertIn("Разметка не обновлена", page.evaluate("active.borrowWarning?.formWarning || ''"))
        self.assertEqual((self.ext / MODULE).read_bytes(), module)
        self.assertEqual((self.ext / BODY).read_bytes(), form)

    def test_designer_existing_interceptor_is_opened(self):
        """The interceptor created earlier is opened instead of a second one."""
        self.form_event()
        self.add(fqn=FQN)
        write(self.ext, MODULE, '&НаСервере\n&После("ПриСозданииНаСервере")\n'
                                "Процедура Расш_ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)\n"
                                "\tСообщить(1);\nКонецПроцедуры\n")
        before = self.text(self.ext, MODULE)
        with self.page() as page:
            self.designer(page)
            self.select_ref(page, "0")
            self.event_command(page, "OnCreateAtServer").click()
            text = self.interception(page, MODULE, "after")
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 3)
            self.assertFalse(page.evaluate("active.dirty"))
        self.assertEqual(text, before)

    def test_legacy_editor(self):
        self.legacy_form()
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.assertIn("Заимствован только модуль", page.inner_text("#extensionFormStatus"))
            before = files(self.src), files(self.ext)
            self.assertIn("из основной конфигурации", page.inner_text("#extensionFormStatus"))
            self.assertIn("Таблица", page.inner_text("#outline"))
            self.assertIn("Список", page.inner_text("#formData"))
            self.assertIn("доступно заимствование", page.get_attribute("#formData [data-field]", "title"))
            page.locator('#dataTabs [data-pane="Команды"]').click()
            self.assertIn("Проба", page.inner_text("#formData"))
            table = page.locator("#outline [data-ref]").filter(has_text="Таблица")
            ref = table.get_attribute("data-ref")
            page.frame_locator("#preview iframe").locator(f'[data-control="{ref}"]').first.wait_for()
            self.assertLess(page.inner_text("#outline").index("Командная панель"), page.inner_text("#outline").index("Таблица"))
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")
            table.click()
            self.assertTrue(page.locator("#palette").is_visible())
            self.assertIn("Список", page.inner_text("#palette"))
            self.assertFalse(page.locator("#palette input, #palette select, #palette textarea").count())
            for button in ("removeFormElement", "moveUp", "moveDown", "bindCommand", "formEvents"):
                self.assertTrue(page.is_disabled("#" + button), button)
            page.keyboard.press("Delete")
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertEqual((files(self.src), files(self.ext)), before)
            module = (self.ext / MODULE).read_bytes()
            page.get_by_role("button", name="Добавить разметку").click()
            page.wait_for_function("active?.doc?.extensionForm && !active.doc.extensionForm.minimal")
            self.assertIn("Основа актуальна", page.inner_text("#extensionFormStatus"))
            self.assertIn("Таблица", page.inner_text("#outline"))
            self.assertEqual(xml(self.ext / BODY).findtext("BaseForm/ChildItems/Table/DataPath"), "Список")
            self.assertEqual((self.ext / MODULE).read_bytes(), module)

    def test_minimal_form_in_english(self):
        from test_language import shot

        with patch.dict(os.environ, BETTER_TOOLS_LANGUAGE="1", ONEC_SYSTEM_LANGUAGE="en"):
            self.legacy_form()
            with self.page() as page:
                page.evaluate("async path => { await show(await resolveFileNode(path), 'form'); }",
                              f"@{self.target}/{FORM}.xml")
                page.wait_for_function("active?.mode === 'form' && active.ready")
                self.assertIn("Only the module was adopted", page.inner_text("#extensionFormStatus"))
                button = page.get_by_role("button", name="Add layout")
                self.assertEqual(button.get_attribute("title"), "Add the form items and the fields they use to the extension")
                shot(page, "add-layout")
                button.click()
                page.wait_for_function("active?.doc?.extensionForm && !active.doc.extensionForm.minimal")
                self.assertIn("Base form up to date", page.inner_text("#extensionFormStatus"))
                self.assertIn("Таблица", page.inner_text("#outline"))

    def test_minimal_interception_with_english_annotations(self):
        write(self.src, MODULE, "&AtClient\nProcedure ReadData()\nEndProcedure\n")

        def intercept(call):
            self.open_module(page, MODULE)
            page.evaluate("jumpLine(2)")
            page.keyboard.press("Alt+Shift+F2")
            page.check(f'input[name="callType"][value="{call}"]')
            page.click("#wsApply")
            page.wait_for_selector("#wsDialog", state="hidden")
            self.assertEqual(page.evaluate("active.path"), f"@{self.target}/{MODULE}")
            return page.evaluate("editor.getValue()")

        with self.page() as page:
            for call, word, alias in (("instead", "Вместо", "Around"),
                                      ("controlled", "ИзменениеИКонтроль", "ChangeAndValidate")):
                with self.subTest(alias=alias):
                    text = intercept(call)
                    self.assertIn(f'&{word}("ReadData")', text)
                    self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
                    translated = text.replace("&" + word, "&" + alias)
                    page.evaluate("text => editor.setValue(text)", translated)
                    self.assertEqual(intercept(call), translated)

    def test_minimal_local_title(self):
        def titled(raw, title):
            value = f"<Title><v8:item><v8:lang>ru</v8:lang><v8:content>{title}</v8:content></v8:item></Title>"
            return raw.replace("<AutoCommandBar", value + "<AutoCommandBar", 1)

        write(self.src, BODY, titled(listing(["Create"]), "Основа"))
        self.legacy_form()
        write(self.ext, BODY, titled(self.text(self.ext, BODY), "Свой"))
        form = self.add(fqn=FQN)
        self.assertEqual(form.findtext("Title/item/content"), "Свой")
        self.assertEqual(form.findtext("BaseForm/Title/item/content"), "Основа")

    def test_refresh_old_form(self):
        self.add(fqn=FQN, mainAttribute="")
        old = self.text(self.ext, BODY).replace("<AutoCommandBar",
              "<CommandSet><ExcludedCommand>Create</ExcludedCommand></CommandSet><AutoCommandBar")
        write(self.ext, BODY, old)
        for args in (dict(modulePath=MODULE), dict(fqn=FQN, mainAttribute="")):
            reply = self.ask("borrow_metadata", **args)
            self.assertIn("refresh_form", reply.get("hint", ""))
            self.assertEqual(self.text(self.ext, BODY), old)
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertTrue(state["extensionForm"]["outdated"])
        result = self.ask("refresh_form", formPath=FQN, revision=state["revision"], stamp=state["stamp"])
        self.assertTrue(result.get("updated"), result)
        self.assertNotIn("ExcludedCommand", self.text(self.ext, BODY))

    def test_minimal_upgrade_keeps_edits(self):
        self.legacy_form()
        write(self.ext, MODULE, "// Правка")
        local = '<ChildItems><LabelDecoration name="Своё" id="1"/></ChildItems>'
        write(self.ext, BODY, self.text(self.ext, BODY).replace("<Attributes/>", local + "<Attributes/>", 1))

        def unchanged():
            before = files(self.ext)
            again = self.ask("borrow_metadata", modulePath=MODULE)
            self.assertFalse(again["created"])
            self.assertEqual(files(self.ext), before)
            self.assertEqual((again.get("fileCount"), again.get("objects")), (0, []))

        form = self.add(modulePath=MODULE)
        self.assertIsNotNone(form.find("BaseForm/ChildItems/Table"))
        self.assertIsNone(form.find("BaseForm/Attributes/Attribute"))
        self.assertIsNotNone(form.find("ChildItems/LabelDecoration"))
        unchanged()
        form = self.add(modulePath=MODULE, mainAttribute="Form")
        self.assertIsNotNone(form.find("ChildItems/LabelDecoration"))
        self.assertIsNone(form.find("BaseForm/ChildItems/LabelDecoration"))
        self.assertEqual(form.findtext("ChildItems/Table/DataPath"), "Список")
        self.assertEqual(self.text(self.ext, MODULE), "// Правка")
        unchanged()

    def test_legacy_refresh(self):
        self.legacy_form()
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertTrue(state["extensionForm"]["minimal"])
        self.assertFalse(state["layoutBorrowed"])
        result = self.ask("bind_form_event", formPath=FQN, event="OnOpen", handler="ПослеОткрытия",
                          createHandler=True, callType="after", revision=state["revision"],
                          moduleRevision=state["moduleRevision"])
        self.assertNotIn("error", result)
        code = (self.ext / MODULE).read_bytes()
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertTrue(state["extensionForm"]["outdated"])
        self.assertIn("refresh_form", state["hint"])
        result = self.ask("refresh_form", formPath=FQN, revision=state["revision"], stamp=state["stamp"])
        self.assertTrue(result.get("updated"), result)
        root = xml(self.ext / BODY)
        self.assertEqual(root.findtext("Events/Event"), "ПослеОткрытия")
        self.assertIsNotNone(root.find("BaseForm/ChildItems/Table"))
        self.assertEqual((self.ext / MODULE).read_bytes(), code)

    def test_legacy_button_after_refresh(self):
        self.legacy_form()
        uri = "http://v8.1c.ru/8.1/data/core"
        for folder in (self.src, self.ext):
            write(folder, BODY, self.text(folder, BODY).replace('xmlns:v8="v8"', f'xmlns:v8="{uri}"'))
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        added = self.ask("add_form_element", formPath=FQN, revision=state["revision"],
                         kind="Button", name="СвояКнопка", title="Своя кнопка", command="СвояКоманда")
        self.assertEqual(added.get("name"), "СвояКнопка", added)
        root = self.add(fqn=FQN)
        self.assertEqual(root.findtext("ChildItems/Button[@name='СвояКнопка']/Title/item/content"), "Своя кнопка")
        self.assertEqual(root.findtext("Commands/Command/Title/item/content"), "Своя кнопка")
        self.assertEqual(self.text(self.ext, BODY).count("xmlns:v8="), 1)

    def test_legacy_refresh_button(self):
        self.legacy_form()
        with self.page() as page:
            page.evaluate("path => window.openReference(path)", f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            refresh_button = page.locator("#refreshExtensionForm")
            self.assertTrue(refresh_button.is_visible() and refresh_button.is_enabled())
            refresh_button.click()
            page.click("#wsApply")
            expect(page.locator("#extensionFormStatus")).to_contain_text("Основа актуальна")
        self.assertIsNotNone(xml(self.ext / BODY).find("BaseForm/ChildItems/Table"))
        self.assertIsNone(xml(self.ext / BODY).find("BaseForm/Attributes/Attribute"))

    def test_empty_original_is_current(self):
        write(self.src, BODY, '<Form version="2.21"><AutoCommandBar name="Панель" id="-1"/><Attributes/></Form>')
        self.add(modulePath=MODULE)
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertFalse(state["extensionForm"].get("minimal"))
        self.assertFalse(state["extensionForm"]["outdated"])

    def test_minimal_owner_and_explicit_modes(self):
        owner = "Catalogs/Краски.xml"
        describe(self.src, owner, descriptor("Catalog", "Краски",
                 "<Owners><xr:Item>Catalog.Основа</xr:Item></Owners>", descriptor("Attribute", "Запас", BOOLEAN) +
                 descriptor("Attribute", "Блеск", BOOLEAN) + "<Form>Палитра</Form>"))
        config = "Configuration.xml"
        write(self.src, config, self.text(self.src, config).replace("<ChildObjects>",
              "<ChildObjects><Catalog>Основа</Catalog>", 1))
        describe(self.src, "Catalogs/Основа.xml", descriptor("Catalog", "Основа"))
        self.add(modulePath=MODULE)
        self.assertFalse((self.ext / "Catalogs/Основа.xml").exists())
        reply = self.ask("borrow_metadata", modulePath=MODULE, mainAttribute="Form")
        self.assertIn("Catalog.Основа", reply["objects"])
        self.assertIn("Catalog.Краски.Attribute.Блеск", reply["objects"])
        self.assertNotIn("Catalog.Краски.Attribute.Запас", reply["objects"])
        reply = self.ask("borrow_metadata", fqn=FQN, mainAttribute="All")
        self.assertEqual(reply["objects"], ["Catalog.Краски.Attribute.Запас"])
        self.assertEqual(reply["files"], [owner])

    def test_basic_missing_resources(self):
        source = listing(["Create"]).replace("<UserVisible>",
                 "<BackColor>style:Краска</BackColor><Picture><xr:Ref>CommonPicture.Образец</xr:Ref></Picture><UserVisible>")
        write(self.src, BODY, source.replace("</Button>", "<Picture><xr:Abs>Picture.png</xr:Abs></Picture></Button>"))
        before = files(self.ext)
        result = self.ask("borrow_metadata", modulePath=MODULE)
        for name in ("StyleItem.Краска", "CommonPicture.Образец", "Проба/Picture.png"):
            self.assertIn(name, result.get("error", ""))
        self.assertEqual(files(self.ext), before)

    def test_report_paths_follow_attributes(self):
        source = self.src / BODY
        write(self.src, BODY, """<Form version="2.21" xmlns:v8="v8">
        <CommandSet><ExcludedCommand>Generate</ExcludedCommand></CommandSet>
        <ReportResult>Итог</ReportResult><DetailsData>Расшифровка</DetailsData>
        <ReportFormType>Main</ReportFormType><AutoCommandBar name="Панель" id="-1"/>
        <Attributes><Attribute name="Объект" id="1"><Type><v8:Type>cfg:ReportObject.Оттенки</v8:Type></Type>
        <MainAttribute>true</MainAttribute></Attribute>
        <Attribute name="Итог" id="2"/><Attribute name="Расшифровка" id="3"/></Attributes></Form>""")
        shell = borrowed_form_xml(source)
        for part in (xml(shell), xml(shell).find("BaseForm")):
            self.assertIsNone(part.find("ReportResult"))
            self.assertIsNone(part.find("DetailsData"))
            self.assertEqual(part.findtext("CommandSet/ExcludedCommand"), "Generate")
        first = borrowed_form_xml(source, existing=shell, form_attribute="Итог")
        self.assertEqual(xml(first).findtext("ReportResult"), "Итог")
        self.assertIsNone(xml(first).find("DetailsData"))
        full = borrowed_form_xml(source, "Form", shell)
        self.assertEqual(full, borrowed_form_xml(source, "Form"))
        self.assertEqual(xml(full).findtext("BaseForm/DetailsData"), "Расшифровка")

    def test_local_command_set_is_kept(self):
        source = self.src / BODY
        write(self.src, BODY, listing(["Close", "Create"]))
        shell = borrowed_form_xml(source)
        edited = shell.replace(b">Close<", b">Help<", 1)
        merged = xml(borrowed_form_xml(source, "Form", edited))
        self.assertEqual([c.text for c in merged.find("CommandSet")], ["Help"])
        self.assertEqual([c.text for c in merged.find("BaseForm/CommandSet")], ["Close", "Create"])

    def test_role_overrides(self):
        form = self.add(fqn=FQN)
        for part in (form, form.find("BaseForm")):
            self.assertIsNone(part.find("ChildItems/Button/UserVisible"))
            visibility = part.find("ChildItems/Table/ChildItems/LabelField/UserVisible")
            self.assertEqual(visibility.findtext("Common"), "false")
            self.assertIsNone(visibility.find("Value"))
        self.assertFalse((self.ext / "Roles").exists())

    def test_attribute_and_column_roles(self):
        def setting(key, common, override):
            return (f'<{key}><xr:Common>{common}</xr:Common>'
                    f'<xr:Value name="Role.Колорист">{override}</xr:Value></{key}>')

        rights = setting("View", "false", "true") + setting("Edit", "true", "false")
        table = ('<Attribute name="Пробники" id="2"><Type><v8:Type>v8:ValueTable</v8:Type></Type>'
                 + setting("View", "true", "false") + setting("Edit", "false", "true")
                 + '<Columns><Column name="Тон" id="1">' + BOOLEAN + rights + '</Column></Columns></Attribute>')
        source = listing([]).replace("<MainAttribute>", rights + "<MainAttribute>")
        source = source.replace("</Attributes>", table + "</Attributes>").replace(
            "</Button>", '</Button><Table name="Пробы" id="4"><DataPath>Пробники</DataPath></Table>')
        write(self.src, BODY, source.replace("</Command>", setting("Use", "false", "true") + "</Command>"))
        form = self.add(fqn=FQN, mainAttribute="Form")
        self.assertNotIn("Role.", self.text(self.ext, BODY))
        for part in (form, form.find("BaseForm")):
            self.assertIsNone(part.find("Commands"))
            main, rows = part.findall("Attributes/Attribute")
            for node in (main, rows.find("Columns/Column")):
                self.assertEqual(node.findtext("View/Common"), "false")
                self.assertIsNone(node.find("Edit"))
            self.assertEqual(rows.findtext("Edit/Common"), "false")
            self.assertIsNone(rows.find("View"))

    def test_options_and_storage(self):
        before = files(self.src)
        form = self.add(fqn=FQN, mainAttribute="Form")
        for name, location in OPTIONS.items():
            path = self.ext / f"FunctionalOptions/{name}.xml"
            self.assertTrue(path.is_file(), name)
            option = xml(path)[0]
            self.assertEqual(option.findtext("Properties/Location"), location)
        self.assertEqual(xml(self.ext / "Constants/Флаг.xml")[0].findtext("Properties/Type/Type"), "xs:boolean")
        for path, tag, name in (("Catalogs/Краски.xml", "Attribute", "Блеск"),
                                ("InformationRegisters/Цены.xml", "Resource", "Виден")):
            fields = xml(self.ext / path)[0].findall("ChildObjects/" + tag)
            self.assertEqual([f.findtext("Properties/Name") for f in fields], [name])
        for part in (form, form.find("BaseForm")):
            self.assertEqual([e.text for e in part.findall("Attributes/Attribute/FunctionalOptions/Item")],
                             ["FunctionalOption." + name for name in OPTIONS])
        self.assertEqual(self.ask("borrow_metadata", fqn=FQN, mainAttribute="Form")["files"], [])
        self.assertEqual(files(self.src), before)

    def test_add_list_later(self):
        commands = ["Close", "Create", "CustomizeForm", "Help", "Refresh"]
        write(self.src, BODY, listing(commands))
        self.assertIn("refused", self.ask("borrow_metadata", fqn=FQN, mainAttribute="Unknown"))
        self.assertIn("error", self.ask("borrow_metadata", modulePath=MODULE, mainAttribute="Layout"))
        form = self.add(fqn=FQN, mainAttribute="Layout")
        for part in (form, form.find("BaseForm")):
            self.assertEqual([c.text for c in part.find("CommandSet")], ["Close", "CustomizeForm", "Help"])
        write(self.ext, MODULE, "// Правка")
        self.add(fqn=FQN, mainAttribute="Form")
        source = self.src / BODY
        merged = (self.ext / BODY).read_bytes()
        self.assertEqual(merged, borrowed_form_xml(source, "Form"))
        self.assertEqual(refresh(source, merged), merged)
        self.assertEqual(self.text(self.ext, MODULE), "// Правка")

    def test_missing_storage_does_not_publish(self):
        describe(self.src, "InformationRegisters/Цены.xml", descriptor("InformationRegister", "Цены"))
        before = files(self.ext)
        result = self.ask("borrow_metadata", fqn=FQN, mainAttribute="Form")
        self.assertIn(OPTIONS["Видимость"], result.get("error", ""))
        self.assertEqual(files(self.ext), before)
