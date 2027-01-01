"""One variant moves independently of the schema, including grouping, filter and order."""
from xml.etree import ElementTree as ET

from test_module_panel import Browser, descriptor, expect, write
from test_dcs_defaults import FILE, SCHEMA, comparison, packed, schema


TEMPLATE = "Reports/Продажи/Templates/Схема.xml"
VARIANT = """
    <settingsVariant>
        <dcsset:name>По складам</dcsset:name>
        <dcsset:settings>
            <dcsset:filter>@FILTER</dcsset:filter>
            <dcsset:order>
                <dcsset:item xsi:type="dcsset:OrderItemField">
                    <dcsset:field>Сумма</dcsset:field>
                    <dcsset:orderType>Asc</dcsset:orderType>
                </dcsset:item>
            </dcsset:order>
            <dcsset:item xsi:type="dcsset:StructureItemGroup">
                <dcsset:groupItems>
                    <dcsset:item xsi:type="dcsset:GroupItemField"><dcsset:field>Склад</dcsset:field></dcsset:item>
                </dcsset:groupItems>
            </dcsset:item>
        </dcsset:settings>
    </settingsVariant>""".replace("@FILTER", comparison().replace("Товар", "Организация"))


def report():
    fields = "".join(f'<field xsi:type="DataSetFieldField"><dataPath>{name}</dataPath><field>{name}</field></field>'
                     for name in ("Склад", "Сумма", "Организация"))
    return schema().replace("Основной", "По товарам").replace("<dataSource>Источник", fields + "<dataSource>Источник")


def upload(frame, raw):
    frame.locator("#variantTools input").set_input_files(
        dict(name="variant.xml", mimeType="application/xml", buffer=raw))


class ReportVariants(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, "Configuration.xml", descriptor("Configuration", "Демо", "<Report>Продажи</Report>"))
        write(self.root, "Reports/Продажи.xml", descriptor("Report", "Продажи", "<Template>Схема</Template>"))
        write(self.root, TEMPLATE, descriptor("Template", "Схема",
              properties="<TemplateType>DataCompositionSchema</TemplateType>"))
        self.file = self.root / FILE
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(packed(report().replace("</DataCompositionSchema>", VARIANT + "\n</DataCompositionSchema>")))

    def open(self, page):
        page.evaluate("path => window.openReference(path)", TEMPLATE)
        frame = page.frame_locator("#dcs iframe")
        expect(frame.locator("#variantTools")).to_be_hidden()
        frame.locator(".dcs-tab[data-tab=settings]").click()
        return frame

    def export(self, page, frame):
        frame.locator(".dcs-variant-list").get_by_text("По складам", exact=True).click()
        with page.expect_download(timeout=4000) as pending:
            frame.get_by_role("button", name="Сохранить вариант в файл…").click()
        data = pending.value.path().read_bytes()
        self.assertEqual(ET.fromstring(data).tag, "{" + SCHEMA + "schema}settingsVariant")
        self.assertNotIn(b"<query>", data)
        self.assertNotIn("По товарам".encode(), data)
        self.assertIn(b'xmlns:dcscor=', data)
        return data

    def test_roundtrip(self):
        with self.session() as page:
            data = self.export(page, self.open(page))
        target = report().replace("ВЫБРАТЬ 1", "ВЫБРАТЬ 2")
        self.file.write_bytes(packed(target))
        with self.session() as page:
            frame = self.open(page)
            upload(frame, data)
            rows = frame.locator(".dcs-variant-list tr[data-id]")
            expect(rows).to_have_count(2)
            expect(frame.locator(".dcs-variant-list .dcs-current")).to_contain_text("По складам")
            page.click("#undoDraft")
            expect(rows).to_have_count(1)
            self.assertFalse(page.evaluate("active.dirty"))
            page.click("#redoDraft")
            expect(rows).to_have_count(2)
            page.evaluate("saveActive()")
        saved = self.file.read_bytes()
        self.assertTrue(saved.startswith(packed(target.split("</DataCompositionSchema>")[0].rstrip())))
        variant = ET.fromstring(saved).findall("{*}settingsVariant")[1]
        self.assertEqual(variant.findtext(".//{*}groupItems/{*}item/{*}field"), "Склад")
        self.assertEqual(variant.findtext(".//{*}filter/{*}item/{*}left"), "Организация")
        self.assertEqual(variant.findtext(".//{*}order/{*}item/{*}field"), "Сумма")
        with self.session() as page:
            self.assertEqual(self.export(page, self.open(page)), data)

    def test_field_paths_and_unknown_fields(self):
        self.file.write_bytes(self.file.read_bytes().replace(
            "<dataPath>Товар</dataPath>".encode(), "<dataPath>Товары.Ссылка</dataPath>".encode()))
        with self.session() as page:
            frame = self.open(page)
            data = self.export(page, frame).decode().replace("По складам", "Другой")
            field = '<dcsset:item xsi:type="dcsset:GroupItemField"><dcsset:field>Склад</dcsset:field></dcsset:item>'
            names = ("Склад.Код", "Товары.Ссылка.Артикул", "ПараметрыДанных.Период",
                     "DataParameters.Date", "СистемныеПоля.НомерПоПорядку", "SystemFields.Number")
            paths = "".join(field.replace("Склад", name) for name in names)
            self.assertIn(field, data)
            upload(frame, data.replace(field, paths).encode())
            expect(frame.locator(".dcs-variant-list .dcs-current")).to_contain_text("Другой")
            page.click("#undoDraft")
            unknown = "".join(field.replace("Склад", f"Нет{i}.Код") for i in range(21))
            upload(frame, data.replace(field, unknown).encode())
            question = page.locator("#questionText")
            expect(question).to_contain_text("Нет19.Код")
            expect(question).not_to_contain_text("Нет20.Код")
            page.locator("dialog.question").get_by_role("button", name="Загрузить").click()
            expect(frame.locator(".dcs-variant-list .dcs-current")).to_contain_text("Другой")

    def test_reject_cancel_copy_replace(self):
        before = self.file.read_bytes()
        with self.session() as page:
            frame = self.open(page)
            data = self.export(page, frame)
            for raw in (before, b"<settingsVariant>", b"<!DOCTYPE x><x/>"):
                upload(frame, raw)
                expect(page.locator("#status")).to_contain_text("одним вариантом")
            upload(frame, data.replace("Склад".encode(), "СкладУдалён".encode()))
            dialog = page.locator("dialog.question")
            expect(dialog.locator("#questionText")).to_contain_text("СкладУдалён")
            dialog.get_by_role("button", name="Отмена").click()
            self.assertFalse(page.evaluate("active.dirty"))
            expect(frame.locator(".dcs-variant-list tr[data-id]")).to_have_count(2)
            changed = data.replace(b">Asc<", b">Desc<")
            upload(frame, changed)
            dialog.get_by_role("button", name="Отмена").click()
            self.assertFalse(page.evaluate("active.dirty"))
            upload(frame, changed)
            dialog.locator(".yes").click()
            expect(frame.locator(".dcs-variant-list .dcs-current")).to_contain_text("По складамКопия")
            page.click("#undoDraft")
            upload(frame, changed)
            dialog.locator("select").select_option("1")
            dialog.locator(".yes").click()
            page.wait_for_function("active.dirty")
            self.assertEqual(self.file.read_bytes(), before)
            page.evaluate("saveActive()")
        saved = ET.fromstring(self.file.read_bytes()).findall("{*}settingsVariant")
        self.assertEqual([x.findtext("{*}name") for x in saved], ["По товарам", "По складам"])
        self.assertEqual(saved[1].findtext(".//{*}orderType"), "Desc")
