"""Generate register records in a disposable module draft."""
from test_module_panel import Browser, write, expect, descriptor

PATH = "Documents/Расход/Ext/ObjectModule.bsl"
HANDLER = "Процедура ОбработкаПроведения(Отказ, РежимПроведения)\n\tСообщить(1);\nКонецПроцедуры\n"


def field(name, kind="Attribute", data="xs:decimal"):
    return (f'<{kind} uuid="{name}"><Properties><Name>{name}</Name><Type><Type>{data}</Type></Type>'
            f'</Properties></{kind}>')


class MovementWizard(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "src-wizard"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт",
              "<Document>Расход</Document><AccumulationRegister>Остатки</AccumulationRegister>"))
        rows = (field("Номенклатура", data="xs:string") + field("Партия", data="xs:string") +
                field("Количество") + field("Себестоимость"))
        section = (f'<TabularSection uuid="1"><Properties><Name>Товары</Name></Properties>'
                   f'<ChildObjects>{rows}</ChildObjects></TabularSection>')
        write(self.root, "Documents/Расход.xml", descriptor("Document", "Расход", section,
              "<RegisterRecords><xr:Item>AccumulationRegister.Остатки</xr:Item></RegisterRecords>"))
        self.register("Balance")

    def register(self, mode):
        fields = (field("Номенклатура", "Dimension", "xs:string") + field("Партия", "Dimension", "xs:string") +
                  field("Количество", "Resource") + field("Стоимость", "Resource"))
        write(self.root, "AccumulationRegisters/Остатки.xml", descriptor("AccumulationRegister", "Остатки",
              fields, f"<RegisterType>{mode}</RegisterType>"))

    def wizard(self, page, first=True):
        if first:
            page.evaluate("() => openReference('Documents/Расход.xml')")
        page.locator("#objectTabs").get_by_text("Движения", exact=True).click()
        page.get_by_role("button", name="Конструктор движений…").click()
        box = page.locator("#documentWizard")
        expect(box).to_be_visible()
        return box

    def test_existing_handler_and_duplicate(self):
        write(self.root, PATH, HANDLER)
        before = (self.root / PATH).read_bytes()
        with self.session() as page:
            box = self.wizard(page)
            box.get_by_label("Вид движения").select_option(label="Расход")
            expect(page.locator("#wsApply")).to_be_disabled()
            expect(page.locator("#wsError")).to_contain_text("Стоимость")
            expect(box.get_by_label("Стоимость").locator("option")).to_have_text(
                ["Не заполнять", "Товары.Количество", "Товары.Себестоимость"])
            box.get_by_label("Стоимость").select_option(label="Товары.Себестоимость")
            preview = box.locator(":scope > pre").text_content()
            self.assertIn("ВидДвиженияНакопления.Расход;", preview)
            self.assertIn("Для Каждого СтрокаТовара Из ЭтотОбъект.Товары Цикл", preview)
            self.assertIn("Движение.Партия = СтрокаТовара.Партия;", preview)
            self.assertIn("Движение.Количество = СтрокаТовара.Количество;", preview)
            self.assertIn("Движение.Стоимость = СтрокаТовара.Себестоимость;", preview)
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            code = HANDLER.replace("КонецПроцедуры", preview + "\nКонецПроцедуры")
            self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n"), code)
            box = self.wizard(page, first=False)
            box.get_by_label("Вид движения").select_option(label="Приход")
            box.get_by_label("Стоимость").select_option(label="Товары.Себестоимость")
            expect(box.locator("details pre")).to_contain_text("ВидДвиженияНакопления.Расход")
            expect(page.locator("#wsApply")).to_be_disabled()
            expect(page.locator("#wsError")).to_contain_text("повторная вставка")
            page.click("#wsCancel")
            page.locator("#objectTabs").get_by_text("Модуль объекта", exact=True).click()
            page.wait_for_function("active?.mode === 'bsl' && editor.getModel() === active.model")
            page.evaluate("editor.getModel().undo()")
            self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n"), HANDLER)
            self.assertEqual((self.root / PATH).read_bytes(), before)

    def test_turnovers_new_handler_and_cancel(self):
        self.register("Turnovers")
        with self.session() as page:
            box = self.wizard(page)
            expect(box.get_by_label("Вид движения")).to_have_count(0)
            page.click("#wsCancel")
            self.assertFalse(page.evaluate("tabs.some(t=>t.dirty)"))
            self.assertFalse((self.root / PATH).exists())
            box = self.wizard(page, first=False)
            box.get_by_label("Стоимость").select_option(label="Товары.Себестоимость")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            code = page.evaluate("editor.getValue()")
            self.assertIn("Процедура ОбработкаПроведения(Отказ, РежимПроведения)", code)
            self.assertNotIn("ВидДвижения", code)
            self.assertTrue(page.evaluate("active.dirty"))

    def test_metadata_change_rejects_stale_preview(self):
        write(self.root, PATH, HANDLER)
        with self.session() as page:
            box = self.wizard(page)
            box.get_by_label("Вид движения").select_option(label="Расход")
            box.get_by_label("Стоимость").select_option(label="Товары.Себестоимость")
            self.register("Turnovers")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("откройте конструктор заново")
            self.assertFalse(page.evaluate("tabs.some(t=>t.dirty)"))
