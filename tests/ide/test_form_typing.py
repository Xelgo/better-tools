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
    def test_compact_form_matches_full_document(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            from check_preview_speed import fixture
            path = fixture(root, 75).removesuffix(".xml") + "/Ext/Form.xml"
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page()
                page.goto(url)
                page.wait_for_selector("#tree .row")
                for lang in ("ru", "en"):
                    result = page.evaluate("""async ([path, lang]) => {
                        document.documentElement.lang = lang;
                        const route = "document?path=" + encodeURIComponent(path);
                        const full = await (await apiFetch(route)).text();
                        const small = await (await apiFetch(route, {
                            headers: {"X-Better-Tools-Form": "compact-v1"}
                        })).text();
                        const doc = await api("document", path);
                        const a = JSON.parse(full), b = JSON.parse(JSON.stringify(doc));
                        return [small.length / full.length, JSON.stringify(a) === JSON.stringify(b),
                            doc.nodes.filter(n => n.kind === "InputField").every(n => {
                                const link = n.props.find(p => p.key === "TypeLink");
                                const value = n.props.find(p => p.key === "DataPath")?.value;
                                return !link || !Object.hasOwn(link.choices, value);
                            })];
                    }""", [path, lang])
                    self.assertLess(result[0], 0.55)
                    self.assertEqual(result[1:], [True, True])
            browser.close()

    def test_field_options_follow_selection(self):
        from check_preview_speed import fixture

        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            path = fixture(root, 150)
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", path)
                tree = page.locator("#outline .part")
                tree.get_by_text("Поле1", exact=True).click()
                if not page.locator("#palette").is_visible():
                    page.keyboard.press("F4")
                data = page.locator('#palette [data-key="DataPath"] select')
                link = page.locator('#palette [data-key="TypeLink"] select')
                expect(data).to_have_value("Данные1")
                expect(link.locator('[value="Данные1"]')).to_have_count(0)
                page.evaluate("""() => {
                    window.lastOptions = ["DataPath", "TypeLink"].map(
                        key => $("palette").querySelector('[data-key="' + key + '"] select').lastElementChild);
                }""")
                tree.get_by_text("Поле2", exact=True).click()
                expect(data).to_have_value("Данные2")
                expect(link.locator('[value="Данные2"]')).to_have_count(0)
                expect(link.locator('[value="Данные1"]')).to_have_count(1)
                self.assertTrue(page.evaluate("lastOptions.every(option => option.isConnected)"))
                link.select_option("Данные1")
                tree.get_by_text("Поле1", exact=True).click()
                expect(link).to_have_value("")
                tree.get_by_text("Поле2", exact=True).click()
                expect(link).to_have_value("Данные1")
                tree.get_by_text("Ячейка1", exact=True).click()
                expect(data).to_have_value("Строки.Колонка1")
                expect(data.locator('[value="Данные2"]')).to_have_count(0)
                data.select_option("Строки.Колонка2")
                expect(data).to_have_value("Строки.Колонка2")
            browser.close()

    def test_designer_conditions_follow_edits(self):
        controls = ('<Table name="Таблица" id="1"><ChildItems>'
                    '<ColumnGroup name="Шапка" id="2"><HeaderDataPath>Данные</HeaderDataPath>'
                    '<ChildItems><InputField name="Колонка" id="3"/></ChildItems></ColumnGroup>'
                    '</ChildItems></Table>'
                    '<UsualGroup name="Карточка" id="4"><ShowAsCard>false</ShowAsCard>'
                    '<TitleDataPath>Данные</TitleDataPath></UsualGroup>'
                    '<InputField name="Выбор" id="5"><DataPath>Варианты</DataPath></InputField>')
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root, controls)
            form = root / data["path"] / "Ext/Form.xml"
            attributes = ('<Attribute name="Данные" id="2"><Type><Type>xs:string</Type></Type></Attribute>'
                          '<Attribute name="Варианты" id="3"><Type><Type>v8:ValueListType</Type></Type></Attribute>')
            form.write_text(form.read_text("utf-8-sig").replace('version="2.20"', 'version="2.21"')
                            .replace("</Attributes>", attributes + "</Attributes>"), encoding="utf-8")
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page(viewport={"width": 1600, "height": 960})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", data["path"] + ".xml")

                def row(key):
                    return page.locator(f'#palette [data-key="{key}"]')

                for name, flag, dependent in (("Выбор", "ExtendedEditMultipleValues", "AllowInputEmptyMultipleValues"),
                                               ("Карточка", "ShowAsCard", "BackPicture"),
                                               ("Шапка", "ShowInHeader", "HeaderPicture")):
                    with self.subTest(flag=flag):
                        page.locator("#outline .part").get_by_text(name, exact=True).click()
                        if not page.locator("#palette").is_visible():
                            page.keyboard.press("F4")
                        toggle = row(flag).locator('input[type="checkbox"]')
                        expect(toggle).to_be_enabled()
                        self.assertEqual(row(dependent).count(), 0)
                        toggle.click()
                        self.assertEqual(row(dependent).count(), 1)
                        expect(toggle).to_be_focused()
                        if name != "Выбор":
                            header = name == "Шапка"
                            path = row("HeaderDataPath" if header else "TitleDataPath").locator("input")
                            style = row("HeaderFormat" if header else "Format")
                            self.assertGreater(style.count(), 0)
                            steps = page.evaluate("active.history.length")
                            path.fill("")
                            self.assertEqual(style.count(), 0)
                            expect(path).to_be_focused()
                            page.keyboard.type("Item")
                            expect(path).to_have_value("Item")
                            self.assertEqual(page.evaluate("active.history.length"), steps + 1)
                            self.assertGreater(style.count(), 0)
                        toggle.click()
                        self.assertEqual(row(dependent).count(), 0)
            browser.close()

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
                hold = """margin => {
                    window.release = null;
                    // The window shares a worker across forms. Hold only this frame's layout.
                    const post = Worker.prototype.postMessage;
                    Worker.prototype.postMessage = function(message, ...args) {
                        if (message?.model && message.owner === view.number) {
                            Worker.prototype.postMessage = post;
                            const reply = this.onmessage;
                            this.onmessage = event => { window.release = () => reply(event); };
                        }
                        return post.call(this, message, ...args);
                    };
                    $("preview").style.marginRight = margin;
                    return scenes().length;
                }"""
                count = page.evaluate(hold, "61px")
                page.wait_for_function("!!window.release", timeout=4000)
                page.evaluate('$("formModule").click()')
                page.wait_for_function("active.mode === 'bsl' && active.ready")
                page.evaluate("release()")
                page.wait_for_function("!view.resizeRequest")
                self.assertEqual(page.evaluate("scenes().length"), count)
                page.evaluate('$("formDesign").click()')
                page.wait_for_function("n => scenes().length > n", arg=count, timeout=4000)
                self.assertTrue(page.evaluate("port.isConnected && scenes().at(-1).background"))
                self.assertEqual(page.evaluate("port.scrollTop"), scroll)

                # A late layout must not replace a width edit. The next resize keeps the edited model.
                count = page.evaluate(hold, "31px")
                page.wait_for_function("!!window.release", timeout=4000)
                page.evaluate("""() => {
                    const p = active.byId.get(active.ref).props.find(p => p.key === "Width");
                    const input = $("prop-" + p.id);
                    input.value = "29";
                    input.dispatchEvent(new Event("input"));
                    release();
                }""")
                page.wait_for_function("n => scenes().length > n", arg=count, timeout=4000)
                self.assertEqual(page.evaluate("formCoreBridge.traces().slice(-2).map(t => t.path)"), ["width", "resize"])
                self.assertEqual(page.evaluate("scenes().length"), count + 1)
                self.assertTrue(page.evaluate("""port.isConnected && formCoreBridge.reusable(active) &&
                    rootNode._fpLayoutModelMade.model === view.drawn.model &&
                    [...view.map.inputs.values()].some(x => x.name === "Поле130" && x.properties.Width === "29")"""))
                expect(field).to_have_class(re.compile(r"controlSelected"))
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
                page.evaluate("""() => {
                    const fetch = window.apiFetch;
                    window.apiFetch = (op, options) => {
                        if (op !== "preview" || !JSON.parse(options.body).renderDraft) return fetch(op, options);
                        window.apiFetch = fetch;
                        window.pendingDraft = options.signal;
                        return new Promise((resolve, reject) => pendingDraft.addEventListener("abort",
                            () => reject(pendingDraft.reason), {once: true}));
                    };
                    change("Title", "Промежуточная подпись");
                }""")
                page.wait_for_function("!!window.pendingDraft")
                page.evaluate("""() => {
                    paintForm(active);
                    if (pendingDraft.aborted) throw Error("Повторный запрос для того же состояния");
                    change("Title", "Подпись внизу");
                    if (!pendingDraft.aborted) throw Error("Загрузка устаревшего черновика не отменена");
                }""")
                expect(field).to_contain_text("Подпись внизу")
                self.assertTrue(page.evaluate("!canvas.isConnected && before === port().scrollTop"))

                # До отложенной перерисовки вернули прежний текст и ушли в модуль.
                page.evaluate("""() => {
                    change("Title", "Другая подпись");
                    change("Title", "Подпись внизу");
                    $("formModule").click();
                }""")
                page.wait_for_function("active.mode === 'bsl' && active.ready")
                page.evaluate('$("formDesign").click()')
                page.wait_for_function("active.mode === 'form' && trace().path === 'reuse'")
                self.assertTrue(page.evaluate("""() => {
                    const rows = [$("outline").firstChild, $("formData").firstChild];
                    selectItem(active, "0");
                    return rows.every(row => row.isConnected);
                }"""))
            browser.close()

    def test_save_during_draft_cancellation(self):
        with TemporaryDirectory() as temp, sync_playwright() as tools:
            root = Path(temp).resolve() / "Проект"
            data = project(root, '<InputField name="Поле" id="1"/>')
            file = root / data["path"] / "Ext/Form.xml"
            browser = launch(tools)
            with reader(root) as url:
                page = browser.new_page()
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => openReference(path)", data["path"] + ".xml")
                preview = page.frame_locator("#preview iframe").locator('[data-name="Поле"]').first
                preview.click()
                page.evaluate("""() => {
                    const fetch = window.apiFetch;
                    window.apiFetch = (op, options) => {
                        if (op !== "preview" || !JSON.parse(options.body).renderDraft) return fetch(op, options);
                        window.apiFetch = fetch;
                        window.pendingDraft = options.signal;
                        return new Promise((resolve, reject) => {
                            window.finishAbort = () => reject(pendingDraft.reason);
                        });
                    };
                    const title = active.byId.get(active.ref).props.find(p => p.key === "Title");
                    window.editTitle = value => {
                        const field = $("prop-" + title.id);
                        field.value = value;
                        field.dispatchEvent(new Event("input"));
                    };
                    editTitle("Черновой");
                }""")
                page.wait_for_function("!!window.pendingDraft")
                page.evaluate("""async () => {
                    editTitle("Итоговый");
                    if (!pendingDraft.aborted) throw Error("Не отменён предыдущий запрос");
                    await saveActive();
                    finishAbort();
                }""")
                expect(preview).to_contain_text("Итоговый")
                self.assertFalse(page.evaluate("active.dirty || !!active.saving"))
                saved = file.read_text("utf-8-sig")
                self.assertIn("Итоговый", saved)
                self.assertNotIn("Черновой", saved)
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
                    expect(page.locator("#moveUp")).to_be_disabled()
                    expect(page.locator("#moveDown")).to_be_enabled()
                    page.evaluate('window.savedPalette = $("palette").firstElementChild')
                    frame.locator('[data-name="Поле"]').first.click()
                    self.assertTrue(page.evaluate('savedPalette && savedPalette === $("palette").firstElementChild'))
                    page.evaluate('$("moveUp").click()')
                    self.assertFalse(page.evaluate("active.dirty"))
                    page.evaluate("""() => {
                        window.rowsBefore = [$('outline').firstChild, $('formData').firstChild];
                        window.rewrites = 0;
                        const observer = new MutationObserver(list => rewrites += list.length);
                        observer.observe($("preview").firstElementChild.root,
                            {subtree:true, attributes:true, attributeFilter:["data-control", "draggable"]});
                    }""")
                    rect = buttons.nth(i).bounding_box()
                    page.mouse.click(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
                    expect(page.locator("#outline .picked")).to_have_text("Вариант")
                    expect(page.locator("#moveUp")).to_be_enabled()
                    expect(page.locator("#moveDown")).to_be_disabled()
                    page.evaluate('$("moveDown").click()')
                    expect(page.locator('#palette [data-key="ChoiceList"]')).to_be_visible()
                    self.assertTrue(page.evaluate("""rowsBefore[0] === $('outline').firstChild &&
                        rowsBefore[1] === $('formData').firstChild && !active.dirty && !rewrites &&
                        $("preview").firstElementChild.root.querySelector(".controlSelected").dataset.control === active.ref"""))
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
                # Таймер 300 мс ещё не сработал. После отмены выбор сохраняет обе панели.
                self.assertTrue(page.evaluate("""() => {
                    const rows = [$("outline").firstChild, $("formData").firstChild];
                    const previous = active.ref;
                    selectItem(active, "0");
                    selectItem(active, previous);
                    return rows.every(row => row.isConnected);
                }"""))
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
