"""Conditional appearance of a managed form, including its shared DCS editor."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from app import revision, save
from designer_xml import ext_xml
from form_appearance import TYPE, describe, fields, update
from properties import inspect_xml
from metadata import Dump, Support, xml
from projects import Workspace
from storage import workspace_scope
from test_key_layout import FIRE, GTK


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


def action(raw, op, index, source=None, **kw):
    rows = describe(raw, source)
    if op in ("up", "down"):
        kw["neighbor"] = rows[index + (1 if op == "down" else -1)]["xml"]
    return dict(op=op, index=index, original=rows[index]["xml"], **kw)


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
            self.assertEqual(update(raw, action(raw, "edit", 1, parts=parts()), Support(), 2), raw)
            before = rows[0]["xml"]
            with self.assertRaises(ValueError):
                update(raw, action(raw, "edit", 0, parts=parts()), Support(), 2)
            edited = update(raw, action(raw, "edit", 0, parts=dict(selection=parts("Другое")["selection"])), Support(), 2)
            self.assertIn(before[before.index("<dcsset:filter>"):].encode(), edited)
            self.assertEqual(describe(edited)[1]["xml"], rows[1]["xml"])
            self.assertEqual(describe(edited)[0]["locked"], ["filter"])
            with self.assertRaises(ValueError):
                update(raw, action(raw, "remove", 0), Support(), 0)

    def test_future_setting_and_comments(self):
        rule = item(parts()).replace("v8ui:Color", "v8ui:HorizontalAlign").replace("ЦветФона", "ГоризонтальноеПоложение")
        raw = form(section(rule + "<!-- keep -->"))
        self.assertEqual(describe(raw)[0]["locked"], ["appearance"])
        edited = update(raw, action(raw, "edit", 0, parts=dict(use="<dcsset:use>false</dcsset:use>")), Support(), 2)
        self.assertEqual(describe(edited)[0]["locked"], ["appearance"])
        self.assertIn(b"#ffaa00", edited)
        self.assertIn(b"<!-- keep -->", update(edited, action(edited, "remove", 0), Support(), 2))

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
                update(own, action(own, op, 0), Support(), 2)
        with self.assertRaises(ValueError):
            update(own, action(own, "up", 1), Support(), 2)
        self.assertEqual(update(own, action(own, "remove", 1), Support(), 2), raw)
        minimal = form("", "<BaseForm><AutoCommandBar/><Attributes/></BaseForm>")
        source = (None, form(main))
        added = update(minimal, step, Support(), 2, source)
        self.assertEqual(len(describe(added, source)), 2)
        self.assertEqual(added.count(b"<ConditionalAppearance>"), 1)
        self.assertEqual(update(added, action(added, "remove", 1, source), Support(), 2, source), minimal)

    def test_draft_identity_after_last_target_removed(self):
        rules = [item(parts("Поле" if c == "A" else "Второе", c)) for c in "ABC"]
        raw = form(section("".join(rules))).replace(
            b"</ChildItems>", '<InputField name="Второе" id="2"/></ChildItems>'.encode())
        self.file.write_bytes(raw)
        removed = [next(n["id"] for n in inspect_xml(raw)["nodes"] if n["name"] == "Поле")]
        dump = Dump(self.root)
        req = dict(path=self.path, revision=revision(raw), changes={})
        draft = save(dump, dict(req, appearanceDraft=True, removed=removed), preview=True)
        self.assertEqual(draft["names"], ["Второе"])
        a, b, c = [it["xml"] for it in describe(raw)]
        self.assertEqual([it["xml"] for it in draft["appearanceRules"]], [b, c])

        def replay(spec):
            step = dict(removed=removed, appearance=spec)
            doc = save(dump, dict(req, structure=dict(formSteps=[step])), preview=True)
            return [it["xml"] for it in doc["appearanceRules"]]

        for op, values, expected in [
            ("edit", dict(filter=parts(text="New")["filter"]), "New"),
            ("edit", dict(use="<dcsset:use>false</dcsset:use>"), "B"),
            ("copy", {}, [b, b, c]), ("down", {}, [c, b]), ("remove", {}, [c]),
        ]:
            with self.subTest(op=op, values=values):
                spec = dict(op=op, index=0, parts=values, neighbor=c)
                for bad in (spec, dict(spec, original=a), dict(spec, original=b, index=1)):
                    with self.assertRaises(ValueError):
                        replay(bad)
                result = replay(dict(spec, original=b))
                if op == "edit":
                    self.assertEqual(result[1], c)
                    self.assertIn(">" + expected + "</dcsset:right>", result[0])
                    if "use" in values:
                        self.assertIn(values["use"], result[0])
                else:
                    self.assertEqual(result, expected)
        with self.assertRaises(ValueError):
            replay(dict(op="down", original=b, index=0, neighbor=a))
        self.assertEqual(self.file.read_bytes(), raw)

    def test_form_support_rule(self):
        raw = form(section(item(parts())))
        self.file.write_bytes(raw)
        dump = Dump(self.root)
        support = Support()
        support.rules[dump.owner_id(self.path)] = (0, 0, 0)
        req = dict(path=self.path, revision=revision(raw), changes={})
        with patch.object(Dump, "support", support):
            draft = save(dump, dict(req, appearanceDraft=True), preview=True)
            self.assertEqual(len(draft["appearanceRules"]), 1)
            step = dict(appearance=action(raw, "remove", 0))
            with self.assertRaises(ValueError):
                save(dump, dict(req, structure=dict(formSteps=[step])), preview=True)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_add_copy_move_crlf(self):
        raw = form().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        for name in ("A", "B"):
            raw = update(raw, dict(op="add", parts=parts(text=name)), Support(), 2)
        a, b = [it["xml"] for it in describe(raw)]
        copied = update(raw, action(raw, "copy", 0), Support(), 2)
        moved = update(copied, action(copied, "up", 2), Support(), 2)
        self.assertEqual([it["xml"] for it in describe(moved)], [a, b, a])
        self.assertNotIn(b"\n", moved.replace(b"\r\n", b""))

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
            steps.append(dict(removeAttribute=dict(name="Итог")))
            draft = save(dump, dict(body, appearanceDraft=True), preview=True)
            self.assertEqual(set(draft["paths"]), {"Основание"})
            self.assertIn("Основание", draft["appearanceRules"][0]["xml"])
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

    def test_open_with_pending_delete(self):
        a = item(parts(text="First"))
        b = item(parts(text="Second")).replace(parts()["selection"], "<dcsset:selection/>")
        c = b.replace("Second", "Third")
        self.file.write_bytes(form(section(a + b + c)))
        page = self.page()
        rows = page.locator(".apList tbody tr")
        expect(rows).to_have_count(3)
        page.click("#wsCancel")
        page.evaluate('active.removed = [active.doc.nodes.find(n => n.name === "Поле").id]')
        page.locator('#palette [data-key="ConditionalAppearance"] button').click()
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text("Second")
        rows.nth(1).press("ArrowUp")
        expect(rows.first).to_be_focused()
        page.click('[data-op="down"]')
        expect(rows.first).to_contain_text("Third")
        expect(rows.last).to_be_focused()
        page.click('[data-op="remove"]')
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("Third")
        page.click("#wsCancel")
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertIsNone(xml(self.file).find("ChildItems/InputField"))
        self.assertEqual(xml(self.file).findtext(".//right"), "Third")

    def typed_form(self):
        write(self.root, "Enums/Статусы.xml", descriptor("Enum", "Статусы",
              "<EnumValue><Properties><Name>Закрыт</Name></Properties></EnumValue>"))
        write(self.root, "Catalogs/Склады.xml", descriptor("Catalog", "Склады"))
        write(self.root, "Catalogs/Склады/Ext/Predefined.xml",
              '<PredefinedData><Item id="1"><Name>Главный</Name></Item></PredefinedData>')
        attrs = {"Статус": ["cfg:EnumRef.Статусы"], "Склад": ["cfg:CatalogRef.Склады"],
                 "Сумма": ["xs:decimal"], "Дата": ["xs:dateTime"], "Флаг": ["xs:boolean"],
                 "Документ": ["cfg:DocumentRef.Акт"], "Неизвестный": [],
                 "Составной": ["xs:string", "xs:decimal"]}
        extra = ""
        for i, (name, types) in enumerate(attrs.items(), 3):
            values = "".join(f"<v8:Type>{t}</v8:Type>" for t in types)
            extra += f'<Attribute name="{name}" id="{i}"><Type>{values}</Type></Attribute>'
        raw = form().replace(b"</Attributes>", extra.encode() + b"</Attributes>")
        self.file.write_bytes(raw)
        return raw

    def test_list_field_alias_and_qualifiers(self):
        paths = fields(Dump(self.root), {"Список.Number": dict(alias="Список.Номер", dataType="Строка (10)"),
                                        "Список.Сумма": dict(dataType="Число (15, 2)")})
        self.assertEqual(paths["Список.Сумма"]["types"], ["xs:decimal"])
        self.assertEqual(paths["Список.Number"]["types"], ["xs:string"])
        rule = item(parts(text="001")).replace("Строка", "Список.Номер")
        self.assertFalse(describe(form(section(rule)), fields=paths)[0]["locked"])
        wrong = rule.replace("xs:string", "xs:decimal")
        self.assertEqual(describe(form(section(wrong)), fields=paths)[0]["locked"], ["filter"])

    def test_wrong_type_and_missing_reference(self):
        raw = self.typed_form()
        dump = Dump(self.root)
        req = dict(path=self.path, revision=revision(raw), changes={})
        for name, kind, text in [("Строка", "xs:decimal", "1"), ("Статус", "xs:string", "Закрыт"),
                                 ("Склад", "dcscor:DesignTimeValue", "Справочник.Склады.Чужой"),
                                 ("Документ", "dcscor:DesignTimeValue", "Документ.Акт.Первый")]:
            values = parts(text=text)
            values["filter"] = values["filter"].replace("Строка", name).replace("xs:string", kind)
            step = dict(appearance=dict(op="add", parts=values))
            with self.subTest(name=name), self.assertRaises(ValueError):
                save(dump, dict(req, structure=dict(formSteps=[step])), preview=True)
        raw = raw.replace(b"</Attributes>", section(item(values)).encode() + b"</Attributes>")
        self.file.write_bytes(raw)
        draft = save(dump, dict(req, revision=revision(raw), appearanceDraft=True), preview=True)
        self.assertEqual(draft["appearanceRules"][0]["locked"], ["filter"])

    def test_typed_conditions(self):
        self.typed_form()
        page = self.page()
        page.click('[data-op="add"]')
        frame = page.frame_locator("#appearance iframe")
        popup = frame.locator(".dcs-add-form")
        add = popup.locator(".dcs-button").first
        expected = []
        for name, kind, text, result in [
            ("Строка", "xs:string", "001", "001"), ("Строка", "xs:string", "Да", "Да"),
            ("Строка", "xs:string", "2026-01-01", "2026-01-01"), ("Строка", "xs:string", "", ""),
            ("Флаг", "xs:boolean", "false", "false"), ("Сумма", "xs:decimal", "11,5", "11.5"),
            ("Составной", "xs:string", "01", "01"), ("Неизвестный", "xs:decimal", "25", "25"),
            ("Склад", "dcscor:DesignTimeValue", "Справочник.Склады.Главный", "Справочник.Склады.Главный"),
            ("Статус", "dcscor:DesignTimeValue", "Перечисление.Статусы.Закрыт", "Перечисление.Статусы.Закрыт"),
            ("Дата", "xs:dateTime", "31.12.2025", "2025-12-31T00:00:00"),
        ]:
            with self.subTest(name=name, text=text):
                frame.locator(f'[data-path="{name}"]').dblclick()
                if name in ("Составной", "Неизвестный"):
                    expect(popup.locator(".apKind")).to_have_value("")
                    popup.locator(".apKind").select_option(kind)
                control = popup.locator(".apRight")
                if kind in ("dcscor:DesignTimeValue", "xs:boolean"):
                    control.select_option(text)
                else:
                    control.fill(text)
                add.click()
                expect(popup).to_have_count(0)
                expected.append((kind, result))
        frame.locator('[data-path="Документ"]').dblclick()
        add.click()
        expect(popup.locator(".dcs-add-message")).to_contain_text("предопределённых")
        popup.locator(".dcs-button").last.click()
        style = frame.locator(".dcs-ca .dcs-modal-section").first
        style.locator(".dcs-tool").first.click()
        style.locator("input").fill("#FF5500")
        date = frame.locator(".dcs-settings-grid .apRight").last
        date.fill("31.02.2025")
        page.locator("#appearance .primary").click()
        expect(page.locator("#wsError")).to_contain_text("Проверьте дату")
        date.fill("2025-12-31")
        page.locator("#appearance .primary").click()
        expect(page.locator(".apList tbody tr")).to_have_count(1)
        page.click('[data-op="edit"]')
        expect(frame.locator(".dcs-window[inert]")).to_have_count(0)
        expect(frame.locator(".apRight").first).to_have_value("001")
        frame.locator(".apRight").nth(1).fill("0002")
        expected[1] = ("xs:string", "0002")
        page.locator("#appearance .primary").click()
        expect(page.locator(".apList tbody")).to_contain_text("0002")
        page.click("#wsCancel")
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertEqual([(n.get(TYPE), n.text or "") for n in xml(self.file).iter("right")], expected)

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
        pictures = frame.locator('select[aria-label="Картинка"]')
        expect(pictures.locator('option[value^="StdPicture."]')).to_have_count(301)
        self.assertTrue(pictures.evaluate("""picker => Array.from(picker.options, o => o.value)
            .filter(v => v.startsWith("StdPicture.")).every((v, i, all) => !i || all[i - 1].localeCompare(v, "en") <= 0)"""))
        pictures.select_option("StdPicture.Print")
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
        self.assertIsNone(params["Шрифт"].get("italic"))
        self.assertEqual(params["ЦветФона"].text, "#FF9900")
        self.assertEqual(params["Видимость"].text, "false")
        self.assertEqual(params["Доступность"].text, "false")
        self.assertEqual(params["Картинка"].findtext("Ref"), "StdPicture.Print")
        self.assertEqual(params["РазмерКартинки"].text, "Stretch")
        self.assertEqual(params["РежимПодсветки"].text, "Auto")
        self.assertFalse(describe(self.file.read_bytes())[0]["locked"])

    def test_undo_in_rule_field(self):
        self.file.write_bytes(form(section(item(parts()))))
        page = self.page()
        page.evaluate(GTK)
        page.locator(".apList tbody tr").dblclick()
        field = page.frame_locator("#appearance iframe").locator(".apRight")
        field.focus()
        page.keyboard.insert_text("1")
        self.assertIn("1", field.input_value())
        self.assertFalse(field.evaluate(f"(el, args) => ({FIRE})(args)", ["KeyZ", "z", 90, {}])[2])
        expect(field).to_have_value("Х")

    def test_edit_value_and_auto_font(self):
        self.file.write_bytes(form(section(item(parts()))))
        page = self.page("en")
        page.locator(".apList tbody tr").dblclick()
        frame = page.frame_locator("#appearance iframe")
        frame.locator('[data-prop="comparisonType"]').dblclick()
        frame.locator(".dcs-cell-choice").select_option("NotEqual")
        frame.locator(".apRight").fill("Change")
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
