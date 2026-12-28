"""Typing in the property inspector of a managed form."""

import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import project, reader, sync_playwright
from clean_dump import launch
from playwright.sync_api import expect


class FormTyping(unittest.TestCase):
    def test_resize_preview_after_drag(self):
        controls = "".join(f'<InputField name="Поле{i}" id="{i}"><DataPath>Данные{i}</DataPath></InputField>'
                           for i in range(20, 140))
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root, controls)
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                field = page.frame_locator("#preview iframe").locator('.fp-item[data-name="Поле130"]').first
                field.click()
                page.evaluate("""() => {
                    if ($("inspector").hidden) $("panelToggle").click();
                    $("toggleProblems").click();
                    window.view = $("preview").firstElementChild;
                    window.rootNode = view.root;
                    window.size = () => [rootNode.clientWidth, rootNode.clientHeight];
                    window.scenes = () => formCoreBridge.traces().filter(t => t.path === "resize");
                    window.port = rootNode.querySelector(".fp-scene-viewport");
                }""")
                page.wait_for_function("scenes().length > 0")
                for grip, dx, dy in (("#inspectorGrip", -80, 0), ("#wsResize", 0, -50)):
                    box = page.locator(grip).bounding_box()
                    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                    size, count, scroll = page.evaluate("[size(), scenes().length, port.scrollTop]")
                    page.mouse.move(x, y)
                    page.mouse.down()
                    page.mouse.move(x + dx, y + dy, steps=8)
                    page.wait_for_timeout(250)
                    self.assertEqual(page.evaluate("size()"), size)
                    self.assertEqual(page.evaluate("scenes().length"), count)
                    page.mouse.up()
                    page.wait_for_function("n => scenes().length > n", arg=count, timeout=4000)
                    self.assertEqual(page.evaluate("scenes().length"), count + 1)
                    self.assertTrue(page.evaluate("scenes().at(-1).background"))
                    self.assertNotEqual(page.evaluate("size()"), size)
                    self.assertTrue(page.evaluate("port.isConnected && !active.dirty"))
                    self.assertEqual(page.evaluate("port.scrollTop"), scroll)
                    expect(field).to_have_class(re.compile(r"controlSelected"))

                # Hold the worker reply while switching to the module, then return at the new width.
                count = page.evaluate("""() => {
                    const worker = view.worker;
                    const post = worker.postMessage.bind(worker);
                    worker.postMessage = message => {
                        worker.postMessage = post;
                        const reply = worker.onmessage;
                        worker.onmessage = event => { window.release = () => reply(event); };
                        post(message);
                    };
                    $("preview").style.marginRight = "61px";
                    return scenes().length;
                }""")
                page.wait_for_function("!!window.release", timeout=4000)
                page.evaluate('$("formModule").click()')
                page.wait_for_function("active.mode === 'bsl' && active.ready")
                page.evaluate("release()")
                page.wait_for_function("!view.job")
                self.assertEqual(page.evaluate("scenes().length"), count)
                page.evaluate('$("formDesign").click()')
                page.wait_for_function("n => scenes().length > n", arg=count, timeout=4000)
                self.assertTrue(page.evaluate("port.isConnected && scenes().at(-1).background"))
                self.assertEqual(page.evaluate("port.scrollTop"), scroll)
            browser.close()

    def test_large_form_width_scroll_and_module(self):
        controls = "".join(
            f'<InputField name="Поле{i}" id="{i}"><DataPath>Данные{i}</DataPath>'
            '<Width>16</Width><HorizontalStretch>false</HorizontalStretch></InputField>'
            for i in range(20, 140))
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root, controls)
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                frame = page.frame_locator("#preview iframe")
                field = frame.locator('.fp-item[data-name="Поле130"]').first
                field.click()
                page.evaluate("""() => {
                    window.view = $("preview").firstElementChild;
                    window.port = () => view.root.querySelector(".fp-scene-viewport");
                    window.change = (key, value) => {
                        const p = active.byId.get(active.ref).props.find(p => p.key === key);
                        const input = $("prop-" + p.id);
                        input.value = value;
                        input.dispatchEvent(new Event("input"));
                    };
                    window.trace = () => formCoreBridge.traces().at(-1);
                    window.canvas = view.root.querySelector(".fp-body");
                    window.treeRow = $("outline").firstElementChild;
                    window.before = port().scrollTop;
                    change("Width", "2");
                    change("Width", "29");
                }""")
                self.assertGreater(page.evaluate("before"), 100)
                page.wait_for_function("trace().path === 'width' && trace().workerMs >= 0")
                self.assertTrue(page.evaluate("""canvas.isConnected && treeRow.isConnected &&
                    before === port().scrollTop && [...view.map.inputs.values()].some(x =>
                    x.name === "Поле130" && x.properties.Width === "29")"""))
                page.evaluate('$("formModule").click()')
                page.wait_for_function("active.mode === 'bsl' && active.ready")
                page.evaluate('$("formDesign").click()')
                page.wait_for_function("active.mode === 'form' && trace().path === 'reuse'")
                self.assertTrue(page.evaluate("""canvas.isConnected && treeRow.isConnected &&
                    before === port().scrollTop"""))
                page.evaluate('change("Title", "Подпись внизу")')
                expect(field).to_contain_text("Подпись внизу")
                self.assertTrue(page.evaluate("!canvas.isConnected && before === port().scrollTop"))
            browser.close()

    def test_tumbler_selects_field_without_rebuilding_trees(self):
        options = "".join(
            '<xr:Item><xr:Value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:type="FormChoiceListDesTimeValue"><Presentation>'
            f'<v8:item><v8:lang>ru</v8:lang><v8:content>{label}</v8:content></v8:item>'
            f'</Presentation><Value xsi:type="xs:string">{label}</Value></xr:Value></xr:Item>'
            for label in ("Первый", "Второй", "Третий"))
        controls = ('<InputField name="Поле" id="1"><DataPath>Данные</DataPath></InputField>'
                    '<RadioButtonField name="Вариант" id="2"><DataPath>Данные</DataPath>'
                    '<RadioButtonType>Tumbler</RadioButtonType><ChoiceList>' + options +
                    '</ChoiceList></RadioButtonField>')
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root, controls)
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                frame = page.frame_locator("#preview iframe")
                buttons = frame.locator(".fp-segmented-item")
                expect(buttons).to_have_count(3)
                self.assertTrue(page.evaluate("""() => {
                    const view = document.querySelector('#preview iframe').contentWindow;
                    return !!view.FormItemProperties.kinds.InputField.props.Width &&
                      !!view.FormContext && !!view.PreviewProviders;
                }"""))
                for i in range(3):
                    frame.locator('[data-name="Поле"]').first.click()
                    page.evaluate("window.rowsBefore = [$('outline').firstChild, $('formData').firstChild]")
                    rect = buttons.nth(i).bounding_box()
                    page.mouse.click(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
                    expect(page.locator("#outline .picked")).to_have_text("Вариант")
                    expect(page.locator('#palette [data-key="ChoiceList"]')).to_be_visible()
                    self.assertTrue(page.evaluate("""rowsBefore[0] === $('outline').firstChild &&
                        rowsBefore[1] === $('formData').firstChild && !active.dirty"""))
            browser.close()

    def test_preview(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root)
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.clock.install()
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                preview = page.frame_locator("#preview iframe").locator("#form-preview")
                field = preview.locator('.fp-item[data-id="1"]').first
                field.click()
                file = root / data["path"] / "Ext/Form.xml"
                original = file.read_bytes()
                page.clock.pause_at(4_000_000_000_000)
                page.evaluate("""() => {
                    const title = active.byId.get(active.ref).props.find(p => p.key === "Title");
                    window.typeTitle = text => {
                        const field = $("prop-" + title.id);
                        field.value = text;
                        field.dispatchEvent(new Event("input"));
                        return active.changes[title.id];
                    };
                    window.draws = [0, 0, 0];
                    ["preview", "outline", "formData"].forEach((id, i) => {
                        const target = i ? $(id) : $(id).firstElementChild.contentDocument.getElementById("form-preview");
                        new MutationObserver(() => draws[i]++).observe(target, {childList: true});
                    });
                }""")
                word = "Количество"
                for i in range(1, len(word) + 1):
                    self.assertEqual(page.evaluate("typeTitle", word[:i]), word[:i])
                    if i < len(word):
                        page.clock.run_for(250)
                page.clock.run_for(299)
                self.assertEqual(page.evaluate("draws"), [0, 0, 0])
                page.clock.run_for(1)
                expect(preview).to_contain_text(word)
                self.assertEqual(page.evaluate("draws"), [1, 1, 1])
                self.assertEqual(file.read_bytes(), original)
                self.assertIn(word, page.locator("#outline .picked").get_attribute("title"))

                # Undo, redo and a change of selection before the next preview.
                page.evaluate('typeTitle("Сумма")')
                page.evaluate('$("undoDraft").click()')
                self.assertFalse(page.evaluate("active.dirty"))
                page.evaluate('$("redoDraft").click()')
                expect(preview).to_contain_text("Сумма")
                draws = page.evaluate("draws")
                page.clock.run_for(300)
                self.assertEqual(page.evaluate("draws"), draws)
                page.evaluate('typeTitle("Остаток")')
                page.evaluate('document.querySelector("#outline [data-ref=\'0\']").click()')
                page.clock.run_for(300)
                self.assertEqual(page.evaluate("active.ref"), "0")
                expect(preview).to_contain_text("Остаток")

                # Closing asks about the unsaved value. Cancel and save it immediately.
                field.evaluate('el => el.click()')
                page.evaluate('typeTitle("Поступление")')
                page.evaluate('document.querySelector("#tabs .tabClose").click()')
                self.assertTrue(page.locator("dialog.question").is_visible())
                page.evaluate('document.querySelector("dialog.question button:not(.yes)").click()')
                page.evaluate("saveActive()")
                self.assertFalse(page.evaluate("active.dirty"))
                self.assertIn("Поступление", file.read_text("utf-8-sig"))
            browser.close()
