"""Conditional appearance of a managed form, including its shared DCS editor."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import expect, project, reader, sync_playwright
from app import revision, save
from designer_xml import ext_xml
from form_appearance import describe, update
from metadata import Dump, Support, xml
from projects import Workspace
from storage import workspace_scope


def parts(field="Поле", text="Х"):
    return dict(selection=f"<dcsset:selection><dcsset:item><dcsset:field>{field}</dcsset:field></dcsset:item></dcsset:selection>",
                filter='<dcsset:filter><dcsset:item xsi:type="dcsset:FilterItemComparison">'
                       '<dcsset:left xsi:type="dcscor:Field">Строка</dcsset:left>'
                       '<dcsset:comparisonType>Contains</dcsset:comparisonType>'
                       f'<dcsset:right xsi:type="xs:string">{text}</dcsset:right></dcsset:item></dcsset:filter>',
                appearance='<dcsset:appearance><dcscor:item xsi:type="dcsset:SettingsParameterValue">'
                           '<dcscor:parameter>ЦветФона</dcscor:parameter>'
                           '<dcscor:value xsi:type="v8ui:Color">#ffaa00</dcscor:value></dcscor:item></dcsset:appearance>')


def form(rules="", base=""):
    return ext_xml("Form", "http://v8.1c.ru/8.3/xcf/logform", "cfg dcscor dcsset v8 v8ui xs xsi xr lf style sys",
                   '<AutoCommandBar name="Команды" id="-1"/><ChildItems><InputField name="Поле" id="1">'
                   '<DataPath>Строка</DataPath></InputField></ChildItems><Attributes>'
                   '<Attribute name="Строка" id="1"><Type><v8:Type>xs:string</v8:Type></Type></Attribute>'
                   '<Attribute name="Итог" id="2"><Type><v8:Type>xs:string</v8:Type></Type></Attribute>'
                   f'{rules}</Attributes>{base}', "2.20", versioned=True)


def item(values):
    return "<dcsset:item>" + "".join(values.values()) + "</dcsset:item>"


def section(rules):
    return f"<ConditionalAppearance>{rules}</ConditionalAppearance>"


class Appearance(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve() / "project"
        self.path = project(self.root)["path"] + "/Ext/Form.xml"
        self.file = self.root / self.path
        self.file.write_bytes(form())

    def test_noop_and_unknown(self):
        rule = item(parts()).replace('xs:string', 'v8:FutureValue').replace("Х", "Х &amp; Y")
        for nl in (b"\n", b"\r\n"):
            raw = form(section(rule + item(parts()))).replace(b"\r\n", nl)
            rows = describe(raw)
            self.assertEqual(rows[0]["locked"], ["filter"])
            self.assertEqual(update(raw, dict(op="edit", index=1, parts=parts()), Support(), 2), raw)
            before = rows[0]["xml"]
            with self.assertRaises(ValueError):
                update(raw, dict(op="edit", index=0, parts=parts()), Support(), 2)
            edited = update(raw, dict(op="edit", index=0, parts=dict(selection=parts("Другое")["selection"])), Support(), 2)
            self.assertIn(before[before.index("<dcsset:filter>"):].encode(), edited)
            self.assertEqual(describe(edited)[1]["xml"], rows[1]["xml"])
            self.assertEqual(describe(edited)[0]["locked"], ["filter"])
            with self.assertRaises(ValueError):
                update(raw, dict(op="remove", index=0), Support(), 0)

    def test_future_setting_and_comments(self):
        rule = item(parts()).replace("v8ui:Color", "v8ui:HorizontalAlign").replace("ЦветФона", "ГоризонтальноеПоложение")
        raw = form(section(rule + "<!-- keep -->"))
        self.assertEqual(describe(raw)[0]["locked"], ["appearance"])
        edited = update(raw, dict(op="edit", index=0, parts=dict(use="<dcsset:use>false</dcsset:use>")), Support(), 2)
        self.assertEqual(describe(edited)[0]["locked"], ["appearance"])
        self.assertIn(b"#ffaa00", edited)
        self.assertIn(b"<!-- keep -->", update(edited, dict(op="remove", index=0), Support(), 2))

    def test_adopted_and_minimal(self):
        main = section(item(parts()))
        base = f"<BaseForm><Attributes>{main}</Attributes></BaseForm>"
        raw = form(main, base)
        step = dict(op="add", parts=parts(text="Y"))
        own = update(raw, step, Support(), 2)
        self.assertEqual(own[own.index(b"<BaseForm"):], raw[raw.index(b"<BaseForm"):])
        self.assertEqual([bool(row.get("inherited")) for row in describe(own)], [True, False])
        for op in ("remove", "edit", "down", "copy"):
            with self.assertRaises(ValueError):
                update(own, dict(op=op, index=0), Support(), 2)
        with self.assertRaises(ValueError):
            update(own, dict(op="up", index=1), Support(), 2)
        self.assertEqual(update(own, dict(op="remove", index=1), Support(), 2), raw)
        minimal = form("", "<BaseForm><AutoCommandBar/><Attributes/></BaseForm>")
        source = (None, form(main))
        added = update(minimal, step, Support(), 2, source)
        self.assertEqual(len(describe(added, source)), 2)
        self.assertEqual(added.count(b"<ConditionalAppearance>"), 1)
        self.assertEqual(update(added, dict(op="remove", index=1), Support(), 2, source), minimal)

    def test_combined_draft_outside_workspace(self):
        folder = self.root.parent / "workspace"
        folder.mkdir()
        ws = Workspace(Dump(folder), self.root.parent / "profile/workspaces/ide.json")
        self.addCleanup(ws.close)
        raw = self.file.read_bytes()
        steps = [dict(appearance=dict(op="add", parts=parts(text="Строка"))),
                 dict(renameAttribute=dict(name="Строка", newName="Основание"))]
        body = dict(path=self.path, revision=revision(raw), changes={}, structure=dict(formSteps=steps))
        with workspace_scope(ws):
            dump = Dump(self.root)
            preview = save(dump, body, preview=True)
            self.assertEqual(self.file.read_bytes(), raw)
            self.assertIn("Основание", preview["appearanceRules"][0]["xml"])
            save(dump, body)
        saved = xml(self.file)
        self.assertEqual(saved.findtext(".//left"), "Основание")
        self.assertEqual(saved.findtext(".//right"), "Строка")
        self.assertEqual(saved.findtext(".//DataPath"), "Основание")
        self.assertFalse((self.root / ".metadata").exists())

    def page(self, lang="ru"):
        with patch.dict(os.environ, ONEC_SYSTEM_LANGUAGE=lang):
            url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(locale=lang, viewport={"width": 1420, "height": 900},
                                color_scheme="light" if lang == "ru" else "dark")
        errors = []
        self.addCleanup(self.assertEqual, errors, [])
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.path.removesuffix("/Ext/Form.xml") + ".xml")
        page.wait_for_function("active?.mode==='form' && active.ready")
        if not page.locator("#filterProps").is_visible():
            page.locator("#outline .part").first.dblclick()
        page.fill("#filterProps", "Условное" if lang == "ru" else "Conditional")
        page.locator('#palette [data-key="ConditionalAppearance"] button').click()
        return page

    def test_new_rule_groups_history_save(self):
        page = self.page()
        page.click('[data-op="add"]')
        frame = page.frame_locator("#appearance iframe")
        tools = frame.locator(".dcs-settings-list .dcs-tool")
        popup = frame.locator(".dcs-add-form")
        for group in ("AndGroup", "OrGroup", "NotGroup"):
            tools.nth(1).click()
            popup.locator("select").select_option(group)
            popup.locator(".dcs-button").first.click()
        frame.locator('[data-path="Строка"]').dblclick()
        expect(popup.locator("input").first).to_have_value("Строка")
        popup.locator("select").select_option("Contains")
        popup.locator("input").last.fill("A & B")
        popup.locator(".dcs-button").first.click()
        style, fields = [frame.locator(".dcs-ca .dcs-modal-section").nth(i) for i in range(2)]
        style.locator(".dcs-tool").first.click()
        style.locator("select").select_option("ЦветФона")
        style.locator("input").fill("#FF9900")
        fields.locator(".dcs-tool").first.click()
        fields.locator("input").fill("Поле")
        frame.locator('input[aria-label="Полужирный"]').check()
        frame.locator('select[aria-label="Видимость"]').select_option("false")
        frame.locator('select[aria-label="Доступность"]').select_option("false")
        frame.locator('select[aria-label="Картинка"]').select_option("StdPicture.Print")
        frame.locator('select[aria-label="Размер картинки"]').select_option("Stretch")
        frame.locator('input[aria-label="Режим подсветки"]').check()
        frame.locator(".dcs-form-grid input").fill("Пометка")
        page.locator("#appearance .primary").click()
        rows = page.locator(".apList tbody tr")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Пометка")
        expect(rows).to_contain_text("Строка Содержит A & B")
        page.click('[data-op="copy"]')
        expect(rows).to_have_count(2)
        rows.nth(1).locator("input").uncheck()
        page.wait_for_function("active.history.length === 3")
        page.click('[data-op="up"]')
        expect(rows.first.locator("input")).not_to_be_checked()
        page.click('[data-op="remove"]')
        expect(rows).to_have_count(1)
        page.click("#wsCancel")
        self.assertEqual(page.evaluate("active.history.length"), 5)
        self.assertEqual(self.file.read_bytes(), form())
        page.click("#undoDraft")
        self.assertEqual(len(page.evaluate("active.doc.appearanceRules")), 2)
        page.click("#redoDraft")
        self.assertEqual(len(page.evaluate("active.doc.appearanceRules")), 1)
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        rule = xml(self.file).find("Attributes/ConditionalAppearance/item")
        self.assertEqual([n.text for n in rule.iter("groupType")], ["AndGroup", "OrGroup", "NotGroup"])
        self.assertEqual(rule.findtext(".//right"), "A & B")
        self.assertEqual(rule.findtext("selection/item/field"), "Поле")
        params = {n.findtext("parameter"): n.find("value") for n in rule.find("appearance")}
        self.assertEqual(params["Шрифт"].get("bold"), "true")
        self.assertEqual(params["ЦветФона"].text, "#FF9900")
        self.assertEqual(params["Видимость"].text, "false")
        self.assertEqual(params["Доступность"].text, "false")
        self.assertEqual(params["Картинка"].findtext("Ref"), "StdPicture.Print")
        self.assertEqual(params["РазмерКартинки"].text, "Stretch")
        self.assertEqual(params["РежимПодсветки"].text, "Auto")
        self.assertFalse(describe(self.file.read_bytes())[0]["locked"])

    def test_edit_value_and_auto_font(self):
        self.file.write_bytes(form(section(item(parts()))))
        page = self.page("en")
        page.locator(".apList tbody tr").dblclick()
        frame = page.frame_locator("#appearance iframe")
        frame.locator('[data-prop="comparisonType"]').dblclick()
        frame.locator(".dcs-cell-choice").select_option("NotEqual")
        frame.locator('[data-prop="right"]').dblclick()
        frame.locator(".dcs-cell-editor").fill("Change")
        frame.locator(".dcs-cell-editor").press("Enter")
        frame.locator('input[type="text"][aria-label="Font"]').fill("")
        page.locator("#appearance .primary").click()
        expect(page.locator(".apList tbody")).to_contain_text("Строка Not equal to Change")
        page.locator(".apList tbody tr").dblclick()
        expect(frame.locator('input[type="checkbox"][aria-label="Font"]')).to_be_checked()
        expect(frame.locator('input[type="text"][aria-label="Font"]')).to_have_value("")
        self.assertIn('kind="AutoFont"', page.evaluate("active.doc.appearanceRules[0].xml"))

    def test_locked_filter(self):
        rule = item(parts()).replace("Contains", "InList")
        self.file.write_bytes(form(section(rule)))
        original = describe(self.file.read_bytes())[0]["xml"]
        page = self.page()
        expect(page.locator("#appearance details pre")).to_be_visible()
        page.click('[data-op="edit"]')
        frame = page.frame_locator("#appearance iframe")
        expect(frame.locator(".dcs-window[inert]")).to_have_count(1)
        frame.locator(".dcs-ca .dcs-rows-box input").first.fill("#116600")
        page.locator("#appearance .primary").click()
        expect(page.locator(".apList tbody")).to_contain_text("Только для чтения")
        current = page.evaluate("active.doc.appearanceRules[0].xml")
        self.assertEqual(current.split("<dcsset:appearance>")[0], original.split("<dcsset:appearance>")[0])
        self.assertIn("#116600", current)

    def test_english_existing_and_cancel(self):
        raw = form(section(item(parts())))
        self.file.write_bytes(raw)
        page = self.page("en")
        expect(page.locator("#wsTitle")).to_have_text("Conditional appearance")
        page.click('[data-op="edit"]')
        frame = page.frame_locator("#appearance iframe")
        expect(frame.locator(".dcs-modal-caption").first).to_have_text("Appearance")
        page.locator("#appearance .primary").click()
        expect(page.locator(".apList tbody tr")).to_have_count(1)
        self.assertFalse(page.evaluate("active.dirty"))
        page.click('[data-op="edit"]')
        frame.locator('input[aria-label="Filter field"]').fill("Итог")
        frame.locator('input[aria-label="Filter field"]').press("Tab")
        frame.locator(".apKind").select_option("dcscor:Field")
        frame.locator('input[aria-label="Compare with field"]').fill("Строка")
        frame.locator(".dcs-ca .dcs-rows-input").first.select_option("Текст")
        frame.locator(".dcs-ca .dcs-rows-box input").first.fill("Hello")
        page.locator("#appearance .primary").click()
        expect(page.locator(".apList tbody")).to_contain_text("Итог Contains Строка")
        page.click('[data-op="edit"]')
        expect(frame.locator('input[aria-label="Filter field"]')).to_have_value("Итог")
        page.click("#wsCancel")
        self.assertEqual(self.file.read_bytes(), raw)
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        saved = xml(self.file)
        self.assertEqual(saved.findtext(".//left"), "Итог")
        self.assertEqual(saved.findtext(".//right"), "Строка")
        self.assertEqual(saved.findtext(".//parameter"), "Текст")
        self.assertEqual(saved.findtext(".//content"), "Hello")
