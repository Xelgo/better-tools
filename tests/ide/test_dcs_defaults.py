"""The schema editor shows what 1C reads from a schema and writes what it does not take for granted."""

import re
import unittest

from test_copy_attributes import edit, install_menu
from test_key_layout import FIRE, GTK, MAC
from test_module_panel import ROOT, Browser, descriptor, expect, wait_for_ide, write

SCHEMA = "http://v8.1c.ru/8.1/data-composition-system/"
FILE = "Reports/Продажи/Templates/Схема/Ext/Template.xml"


def query(name):
    return f"""
	<dataSet xsi:type="DataSetQuery">
		<name>{name}</name>
		<field xsi:type="DataSetFieldField">
			<dataPath>Товар</dataPath>
			<field>Товар</field>
		</field>
		<dataSource>ИсточникДанных1</dataSource>
		<query>ВЫБРАТЬ 1 КАК Товар</query>
	</dataSet>"""


def link(*rows):
    rows = "".join(f"\n\t\t<{name}>{value}</{name}>" for name, value in rows)
    return f"""
	<dataSetLink>
		<sourceDataSet>Продажи</sourceDataSet>
		<destinationDataSet>Остатки</destinationDataSet>
		<sourceExpression>Товар</sourceExpression>
		<destinationExpression>Товар</destinationExpression>{rows}
	</dataSetLink>"""


def required(*values):
    """One link for every value of the element, None stands for a link without it."""
    return "".join(link(*[("required", value)] if value else []) for value in values)


def comparison(mode=None):
    mode = f"\n\t\t\t\t\t<dcsset:viewMode>{mode}</dcsset:viewMode>" if mode else ""
    return f"""
				<dcsset:item xsi:type="dcsset:FilterItemComparison">
					<dcsset:left xsi:type="dcscor:Field">Товар</dcsset:left>
					<dcsset:comparisonType>Equal</dcsset:comparisonType>
					<dcsset:right xsi:type="xs:decimal">1</dcsset:right>{mode}
				</dcsset:item>"""


def group(rows=""):
    return f"""
				<dcsset:item xsi:type="dcsset:FilterItemGroup">
					<dcsset:groupType>OrGroup</dcsset:groupType>{rows}
				</dcsset:item>"""


# Every place that takes a user setting. "@name" stands for the row of the mode.
SETTINGS = """
			<dcsset:selection>
				<dcsset:item xsi:type="dcsset:SelectedItemAuto"/>
				@|selection
			</dcsset:selection>
			<dcsset:filter>
				<dcsset:item xsi:type="dcsset:FilterItemComparison">
					<dcsset:left xsi:type="dcscor:Field">Товар</dcsset:left>
					<dcsset:comparisonType>Equal</dcsset:comparisonType>
					<dcsset:right xsi:type="xs:decimal">1</dcsset:right>
					@|filter:0
				</dcsset:item>
				<dcsset:item xsi:type="dcsset:FilterItemGroup">
					<dcsset:groupType>OrGroup</dcsset:groupType>
					@|filter:1
				</dcsset:item>
				@|filter
			</dcsset:filter>
			<dcsset:dataParameters>
				<dcscor:item xsi:type="dcsset:SettingsParameterValue">
					<dcscor:parameter>Период</dcscor:parameter>
					<dcscor:value xsi:nil="true"/>
					@|dataParameters:0
				</dcscor:item>
			</dcsset:dataParameters>
			<dcsset:order>
				<dcsset:item xsi:type="dcsset:OrderItemAuto"/>
				@|order
			</dcsset:order>
			<dcsset:conditionalAppearance>
				<dcsset:item>
					<dcsset:selection/>
					<dcsset:filter/>
					<dcsset:appearance/>
					@|appearance:0
				</dcsset:item>
				@|appearance
			</dcsset:conditionalAppearance>
			<dcsset:item xsi:type="dcsset:StructureItemGroup">
				<dcsset:selection>
					<dcsset:item xsi:type="dcsset:SelectedItemAuto"/>
				</dcsset:selection>
				@.0
			</dcsset:item>
			<dcsset:item xsi:type="dcsset:StructureItemTable">
				<dcsset:selection>
					<dcsset:item xsi:type="dcsset:SelectedItemAuto"/>
				</dcsset:selection>
				@.1
			</dcsset:item>
			<dcsset:item xsi:type="dcsset:StructureItemChart">
				<dcsset:selection>
					<dcsset:item xsi:type="dcsset:SelectedItemAuto"/>
				</dcsset:selection>
				@.2
			</dcsset:item>"""
PLACES = re.findall("@(.+)", SETTINGS)


def modes(place=None, mode=None):
    """The schema with the mode of one place, None stands for a schema without the element."""
    rows = SETTINGS
    if mode:
        rows = rows.replace(f"@{place}\n", f"<dcsset:viewMode>{mode}</dcsset:viewMode>\n")
    before, after = schema().split("\n\t\t\t<dcsset:filter>\n\t\t\t</dcsset:filter>")
    return before + re.sub("\n\t+@.+", "", rows) + after


def schema(links="", filters=""):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<DataCompositionSchema xmlns="{SCHEMA}schema" xmlns:dcscom="{SCHEMA}common" xmlns:dcscor="{SCHEMA}core" xmlns:dcsset="{SCHEMA}settings" xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:v8ui="http://v8.1c.ru/8.1/data/ui" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
	<dataSource>
		<name>ИсточникДанных1</name>
		<dataSourceType>Local</dataSourceType>
	</dataSource>{query("Продажи")}{query("Остатки")}{links}
	<parameter>
		<name>Период</name>
		<value xsi:nil="true"/>
		<useRestriction>false</useRestriction>
	</parameter>
	<settingsVariant>
		<dcsset:name>Основной</dcsset:name>
		<dcsset:settings>
			<dcsset:filter>{filters}
			</dcsset:filter>
		</dcsset:settings>
	</settingsVariant>
</DataCompositionSchema>"""


def packed(text):
    return b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode()


# Record, property, its value without the element, another value and the text that this one has in the file.
DEFAULTS = [
    ("set:Продажи", "autoFillFields", True, False, "<autoFillFields>false<"),
    ("set:Продажи", "useQueryGroupIfPossible", True, False, "<useQueryGroupIfPossible>false<"),
    ("field:Продажи:Товар", "restrict.group", False, True, "<group>true<"),
    ("field:Продажи:Товар", "attrRestrict.field", False, True, "<field>true<"),
    ("link:0", "required", True, False, "<required>false<"),
    ("link:0", "parameterListAllowed", False, True, "<parameterListAllowed>true<"),
    ("param:Период", "availableAsField", True, False, "<availableAsField>false<"),
    ("param:Период", "denyIncompleteValues", False, True, "<denyIncompleteValues>true<"),
    ("param:Период", "use", "Auto", "Always", "<use>Always<"),
    ("variant:0/s|filter:0", "use", True, False, "<dcsset:use>false<"),
]
SET = """([text, edits]) => edits.reduce((xml, [id, prop, value]) =>
    DcsPreview.applySchemaEdit(xml, DcsPreview.parse(xml).model, {op: 'set', id, prop, value}).xml, text)"""
GET = """([text, id, prop]) => { const {model} = DcsPreview.parse(text);
    return DcsPreview.settingsValue(model, id, prop) ?? DcsPreview.propertyValue(model, id, prop); }"""

MODE = "([text, id]) => DcsPreview.userSettingOf(DcsPreview.parse(text).model, id).viewMode"
SETTING = """([text, id, data]) => { const {model} = DcsPreview.parse(text);
    return DcsPreview.applySchemaEdit(text, model, {op: 'userSetting', id,
        data: {...DcsPreview.userSettingOf(model, id), ...data}})?.xml ?? text; }"""


class DcsDefaults(Browser):
    def setUp(self):
        super().setUp()
        main = self.root / "Configuration.xml"
        text = main.read_text("utf-8-sig")
        self.assertIn("<Document>", text)
        write(self.root, "Configuration.xml", text.replace("<Document>", "<Report>Продажи</Report><Document>", 1))
        write(self.root, "Reports/Продажи.xml", descriptor("Report", "Продажи", "<Template>Схема</Template>"))
        write(self.root, "Reports/Продажи/Templates/Схема.xml", descriptor(
            "Template", "Схема", properties="<TemplateType>DataCompositionSchema</TemplateType>"))
        self.file = self.root / FILE
        self.file.parent.mkdir(parents=True)

    def open(self, page, text, tab):
        self.file.write_bytes(packed(text))
        page.evaluate("path => window.openReference(path)", "Reports/Продажи/Templates/Схема.xml")
        page.wait_for_function("active?.mode === 'dcs' && active.ready")
        frame = page.frame_locator("#dcs iframe")
        frame.locator(f".dcs-tab[data-tab={tab}]").click()
        return frame

    def save(self, page):
        page.evaluate("saveActive()")
        self.assertEqual(page.evaluate("[active.dirty, !!active.saving]"), [False, False])
        return self.file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")

    def test_query_history_keys(self):
        for platform in (GTK, MAC):
            mac = platform == MAC
            with self.subTest(mac=mac), self.session() as page:
                # The second session can restore the frame before open(). Install the shell at startup.
                page.add_init_script(f"if (window === window.top) ({platform})()")
                page.reload()
                wait_for_ide(page)
                frame = self.open(page, schema(), "sets")
                field = frame.locator(".dcs-host-query")
                original = field.input_value()
                field.evaluate("""el => {
                    el.focus();
                    window.queryField = el;
                    el.setSelectionRange(el.value.length, el.value.length);
                    window.calls = [];
                    const run = document.execCommand.bind(document);
                    document.execCommand = name => { calls.push(name); return run(name); };
                }""")
                page.keyboard.insert_text("1")
                expect(field).to_have_value(original + "1")
                self.assertTrue(field.evaluate("el => el === window.queryField && el === document.activeElement"))
                # Synthetic keys have no Chromium default action. Only the frame can undo the typing.
                fire = f"(el, args) => ({FIRE})(args)"
                keys = {"metaKey": mac, "ctrlKey": not mac}
                redo = ["KeyZ", "Я", 0, dict(keys, shiftKey=True)] if mac else ["KeyY", "н", 0, keys]
                undo = ["KeyZ", "я", 0, keys]
                self.assertFalse(field.evaluate(fire, undo)[2])
                expect(field).to_have_value(original)
                self.assertFalse(field.evaluate(fire, redo)[2])
                expect(field).to_have_value(original + "1")
                expect(field).to_be_focused()
                self.assertEqual(field.evaluate("() => calls"), ["undo", "redo"])
                self.assertEqual(page.evaluate("[active.history.length, active.redo.length]"), [0, 0])
                field.blur()
                body = frame.locator("body")
                self.assertFalse(body.evaluate(fire, undo)[2])
                expect(field).to_have_value(original)
                self.assertFalse(body.evaluate(fire, redo)[2])
                expect(field).to_have_value(original + "1")
                self.assertEqual(body.evaluate("() => calls"), ["undo", "redo"])
                if not mac:
                    page.evaluate("flushTabs()")

    def test_query_does_not_undo_commit_message(self):
        with self.session() as page:
            page.evaluate(GTK)
            page.evaluate("keyLayout.install(window)")
            frame = self.open(page, schema(), "sets")
            message = page.locator("#gitMessage")
            message.evaluate("el => { document.body.append(el); el.disabled = false; el.focus(); }")
            page.keyboard.insert_text("msg")
            field = frame.locator(".dcs-host-query")
            field.evaluate("""el => {
                el.focus();
                el.setSelectionRange(1, 4);
                // WebKit shares the last edit with the parent. Chromium has separate stacks.
                document.execCommand = command => {
                    parent.document.getElementById("gitMessage").focus();
                    return parent.document.execCommand(command);
                };
            }""")
            undo = ["KeyZ", "я", 0, {}]
            self.assertFalse(field.evaluate(f"(el, args) => ({FIRE})(args)", undo)[2])
            self.assertEqual(message.input_value(), "msg")
            expect(field).to_be_focused()
            self.assertEqual(field.evaluate("el => [el.selectionStart, el.selectionEnd]"), [1, 4])
            message.focus()
            self.assertFalse(page.evaluate(FIRE, undo)[2])
            self.assertEqual(message.input_value(), "")

    def test_filter_does_not_redo_query(self):
        with self.session() as page:
            page.evaluate(GTK)
            page.evaluate("keyLayout.install(window)")
            frame = self.open(page, schema(), "sets")
            field = frame.locator(".dcs-host-query")
            original = field.input_value()
            field.evaluate("el => { el.focus(); el.setSelectionRange(0, 0); }")
            page.keyboard.insert_text("abc")
            field.evaluate("el => el.ownerDocument.execCommand('undo')")
            self.assertEqual(field.input_value(), original)
            # Give the page the frame's next step, as in WebKit.
            field.evaluate("""el => {
                window.inputs = [];
                el.addEventListener("input", e => inputs.push(e.inputType));
                parent.document.execCommand = name => {
                    el.focus();
                    return document.execCommand(name);
                };
            }""")
            search = page.locator("#filter")
            search.focus()
            self.assertFalse(page.evaluate(FIRE, ["KeyY", "y", 89, {}])[2])
            expect(search).to_be_focused()
            self.assertEqual(field.input_value(), original)
            self.assertEqual(field.evaluate("() => inputs"), [])
            self.assertEqual(page.evaluate("[active.history.length, active.redo.length]"), [0, 0])
            field.focus()
            self.assertFalse(field.evaluate(f"(el, args) => ({FIRE})(args)", ["KeyY", "y", 89, {}])[2])
            self.assertEqual(field.input_value(), "abc" + original)
            self.assertEqual(field.evaluate("() => inputs"), ["historyRedo"])

    def test_query_menu_redo_after_key(self):
        with self.session() as page:
            install_menu(page)
            page.evaluate("window.btDesktop = {}")
            frame = self.open(page, schema(), "sets")
            field = frame.locator(".dcs-host-query")
            original = field.input_value()
            field.evaluate("el => { el.focus(); el.setSelectionRange(0, 0); }")
            page.keyboard.insert_text("abc")
            self.assertFalse(field.evaluate(f"(el, args) => ({FIRE})(args)", ["KeyZ", "z", 90, {}])[2])
            self.assertEqual(field.input_value(), original)
            # Model a WebView that clears the inner focus when the menu focuses the iframe.
            page.locator("#dcs iframe").evaluate("""frame => {
                frame.focus = () => frame.contentDocument.activeElement.blur();
            }""")
            edit(page, "Redo")
            self.assertEqual(field.input_value(), "abc" + original)
            expect(field).to_be_focused()
            self.assertEqual(page.evaluate("[active.history.length, active.redo.length]"), [0, 0])

    def test_query_closes_window_menu(self):
        for action in ("left", "right", "Escape"):
            with self.subTest(action=action), self.session() as page:
                frame = self.open(page, schema(), "sets")
                install_menu(page)
                field = frame.locator(".dcs-host-query")
                menu = page.locator("#btMenuEditItems")
                field.focus()
                page.click("#btMenuEdit")
                expect(menu).to_be_visible()
                if action == "Escape":
                    expect(field).to_be_focused()
                    page.keyboard.press(action)
                else:
                    field.click(button=action)
                expect(menu).to_be_hidden()

    def test_link_required(self):
        with self.session() as page:
            frame = self.open(page, schema(required(None, "true", "false")), "links")
            boxes = frame.locator(".dcs-check[data-prop=required]")

            def shown(*values):
                for i, value in enumerate(values):
                    expect(boxes.nth(i)).to_have_class("dcs-check dcs-checked dcs-editable" if value else "dcs-check dcs-editable")

            shown(True, True, False)
            for i in range(3):
                boxes.nth(i).click()
            shown(False, False, True)
            self.assertEqual(self.save(page), schema(required("false", "false", None)))
            for i in range(3):
                boxes.nth(i).click()
            shown(True, True, False)
            self.assertEqual(self.save(page), schema(required(None, None, "false")))

    def test_view_mode(self):
        """1C takes a setting without the element for quick access."""
        name = """
					<dcsset:userSettingPresentation xsi:type="v8:LocalStringType">
						<v8:item>
							<v8:lang>ru</v8:lang>
							<v8:content>Условие</v8:content>
						</v8:item>
					</dcsset:userSettingPresentation>"""
        auto = "\n\t\t\t\t\t<dcsset:viewMode>Auto</dcsset:viewMode>"
        before = [comparison(), comparison("Auto"), comparison("QuickAccess"), comparison("Normal"), group()]
        with self.session() as page:
            frame = self.open(page, schema(filters="".join(before)), "settings")
            frame.locator(".dcs-subtabs .dcs-tab", has_text="Отбор").click()
            dialog = frame.locator(".dcs-modal")
            mode = dialog.locator("select")

            def setting(i):
                frame.locator(f'.dcs-settings-list [data-id="variant:0/s|filter:{i}"]').click()
                frame.locator('.dcs-settings-list [title^="Свойства элемента"]').click()

            def accept():
                dialog.get_by_text("ОК", exact=True).click()
                expect(dialog).to_have_count(0)

            for i, value in enumerate(["QuickAccess", "Auto", "QuickAccess", "Normal", "QuickAccess"]):
                setting(i)
                expect(mode).to_have_value(value)
                expect(mode.locator("option")).to_have_count(4)
                accept()
            self.assertFalse(page.evaluate("active.dirty"))

            for i in range(5):
                setting(i)
                dialog.locator("input").fill("Условие")
                accept()
            named = [text.replace("\n\t\t\t\t</dcsset:item>", name + "\n\t\t\t\t</dcsset:item>")
                     for text in before]
            self.assertEqual(self.save(page), schema(filters="".join(named)))

            for i in (0, 3, 4):
                setting(i)
                mode.select_option("Auto")
                accept()
                setting(i)
                expect(mode).to_have_value("Auto")
                accept()
            named[0] = named[0].replace(name, auto + name)
            named[3] = named[3].replace("Normal", "Auto")
            named[4] = named[4].replace(name, auto + name)
            self.assertEqual(self.save(page), schema(filters="".join(named)))

            for i in (0, 1, 3, 4):
                setting(i)
                mode.select_option("QuickAccess")
                accept()
                named[i] = named[i].replace(auto, "")
            self.assertEqual(self.save(page), schema(filters="".join(named)))

    def test_view_mode_places(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.add_script_tag(path=ROOT / "ide/packages/desktop/one-c/web/dcs/core.min.js")
        self.assertEqual(len(PLACES), 11)
        for place in PLACES:
            key = "variant:0/s" + place
            for mode in (None, "Auto", "QuickAccess", "Normal", "Inaccessible"):
                with self.subTest(place, mode=mode):
                    text, now = modes(place, mode), mode or "QuickAccess"
                    self.assertEqual(page.evaluate(MODE, [text, key]), now)
                    self.assertEqual(page.evaluate(SETTING, [text, key, {}]), text)
                    named = page.evaluate(SETTING, [text, key, {"presentation": "Имя"}])
                    self.assertEqual(re.findall("viewMode>(\\w+)<", named), [mode] if mode else [])
                    self.assertIn("<v8:content>Имя<", named)
                    for other in {"Auto", "QuickAccess", "Normal", "Inaccessible"} - {now}:
                        self.assertEqual(page.evaluate(SETTING, [text, key, {"viewMode": other}]),
                                         modes(place, other if other != "QuickAccess" else None))

    def test_open_and_save_keeps_file(self):
        text = schema(required(None, "true", "false"), comparison() + comparison("QuickAccess") + group())
        with self.session() as page:
            frame = self.open(page, text, "sets")
            for tab in frame.locator(".dcs-tab[data-tab]").all():
                tab.click()
            page.keyboard.press("ControlOrMeta+s")
            self.save(page)
        self.assertEqual(self.file.read_bytes(), packed(text))

    def test_defaults(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.add_script_tag(path=ROOT / "ide/packages/desktop/one-c/web/dcs/core.min.js")
        text = schema(link(), comparison())
        for key, prop, usual, other, written in DEFAULTS:
            with self.subTest(prop):
                self.assertEqual(page.evaluate(GET, [text, key, prop]), usual)
                changed = page.evaluate(SET, [text, [[key, prop, other]]])
                self.assertIn(written, changed)
                self.assertEqual(page.evaluate(GET, [changed, key, prop]), other)
                self.assertEqual(page.evaluate(SET, [changed, [[key, prop, usual]]]), text)
        # The order is the one in which 1C writes a link.
        values = [("parameter", "Период"), ("parameterListAllowed", "true"), ("linkConditionExpression", "Истина"),
                  ("startExpression", "1"), ("required", "false")]
        edits = [["link:0", prop, value == "true" if value in ("true", "false") else value] for prop, value in reversed(values)]
        self.assertEqual(page.evaluate(SET, [text, edits]), schema(link(*values), comparison()))


if __name__ == "__main__":
    unittest.main()
