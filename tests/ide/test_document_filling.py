"""Generate a type-specific filling branch in the object module draft."""
from test_module_panel import Browser, write, expect, descriptor

PATH = "Documents/Расход/Ext/ObjectModule.bsl"
HANDLER = """Процедура ОбработкаЗаполнения(Основание, Текст, Обработка)
    Если ТипЗнч(Основание) = Тип("ДокументСсылка.Заказ") Тогда
        Сообщить(1);
    КонецЕсли;
КонецПроцедуры
"""


def field(name, data="xs:decimal"):
    return (f'<Attribute uuid="{name}"><Properties><Name>{name}</Name><Type><Type>{data}</Type></Type>'
            f'</Properties></Attribute>')


class FillingWizard(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "src-wizard"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт",
              "<Document>Расход</Document><Document>Приход</Document>"))
        rows = (field("Номенклатура", "xs:string") + field("Партия", "xs:string") +
                field("Количество") + field("Цена"))
        section = (f'<TabularSection uuid="1"><Properties><Name>Товары</Name></Properties>'
                   f'<ChildObjects>{rows}</ChildObjects></TabularSection>')
        header = field("СуммаПоДокументу")
        write(self.root, "Documents/Расход.xml", descriptor("Document", "Расход",
              header + field("Контракт", "xs:string") + section,
              "<BasedOn><xr:Item>Document.Приход</xr:Item></BasedOn>"))
        write(self.root, "Documents/Приход.xml", descriptor("Document", "Приход",
              header + field("Контракт") + section))

    def wizard(self, page, first=True):
        if first:
            page.evaluate("() => openReference('Documents/Расход.xml')")
        page.locator("#objectTabs").get_by_text("Ввод на основании", exact=True).click()
        page.get_by_role("button", name="Документы · Конструктор ввода на основании…").click()
        box = page.locator("#documentWizard")
        expect(box).to_be_visible()
        return box

    def test_selected_columns_existing_handler_and_duplicate(self):
        write(self.root, PATH, HANDLER)
        before = (self.root / PATH).read_bytes()
        with self.session() as page:
            box = self.wizard(page)
            expect(box.get_by_label("Контракт")).to_be_disabled()
            expect(box).to_contain_text("Поле «Контракт» имеет несовместимый тип")
            box.get_by_label("Партия").select_option(index=0)
            preview = box.locator(":scope > pre").text_content()
            self.assertIn('ТипЗнч(Основание) = Тип("ДокументСсылка.Приход")', preview)
            self.assertIn("ЭтотОбъект.СуммаПоДокументу = Основание.СуммаПоДокументу;", preview)
            self.assertIn("Для Каждого СтрокаИсточника Из Основание.Товары Цикл", preview)
            self.assertEqual(preview.count("ЭтотОбъект.Товары.Добавить();"), 1)
            for column in ("Номенклатура", "Количество", "Цена"):
                self.assertIn(f"НоваяСтрока.{column} = СтрокаИсточника.{column};", preview)
            for skipped in ("Партия", "Контракт", "Очистить", "СтандартнаяОбработка"):
                self.assertNotIn(skipped, preview)
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            code = HANDLER.replace("КонецПроцедуры", preview + "\nКонецПроцедуры")
            self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n"), code)
            box = self.wizard(page, first=False)
            expect(box.locator("details pre")).to_contain_text("ДокументСсылка.Приход")
            expect(page.locator("#wsApply")).to_be_disabled()
            expect(page.locator("#wsError")).to_contain_text("повторная вставка")
            page.click("#wsCancel")
            page.locator("#objectTabs").get_by_text("Модуль объекта", exact=True).click()
            page.wait_for_function("active?.mode === 'bsl' && editor.getModel() === active.model")
            page.evaluate("editor.getModel().undo()")
            self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n"), HANDLER)
            self.assertEqual((self.root / PATH).read_bytes(), before)

    def test_new_handler_header_only_and_cancel(self):
        with self.session() as page:
            box = self.wizard(page)
            page.click("#wsCancel")
            self.assertFalse(page.evaluate("tabs.some(t=>t.dirty)"))
            self.assertFalse((self.root / PATH).exists())
            box = self.wizard(page, first=False)
            box.get_by_label("Табличная часть «Товары»").select_option(index=0)
            box.get_by_label("СуммаПоДокументу").select_option(index=0)
            expect(page.locator("#wsApply")).to_be_disabled()
            box.get_by_label("СуммаПоДокументу").select_option(label="СуммаПоДокументу")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            code = page.evaluate("editor.getValue()")
            self.assertIn("ОбработкаЗаполнения(ДанныеЗаполнения, ТекстЗаполнения, СтандартнаяОбработка)", code)
            self.assertIn("ТипЗнч(ДанныеЗаполнения)", code)
            self.assertNotIn("Цикл", code)
            self.assertTrue(page.evaluate("active.dirty"))
