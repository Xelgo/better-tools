"""Передача свойств формы редактору и сверка заимствованной формы с диском."""

from copy import deepcopy
import unittest

import test_reader
from check_form_save import external_form
from check_forms import descriptor, sync_playwright, write
from check_preview_speed import fixture
from extension_forms import borrowed_form_xml
from form_preview import compact
from metadata import xml


class CompactPreview(unittest.TestCase):
    setUp = test_reader.Reader.setUp
    api = test_reader.Reader.api

    def attach(self, kind, path):
        state = self.api("workspace", dict(op="project", kind=kind, path=str(path), owner="main",
                                          revision=self.workspace.state["revision"]))
        return state["projects"][-1]["prefix"]

    def editor(self):
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.goto(f"http://127.0.0.1:{self.server.server_port}")
        page.wait_for_selector("#tree .row")
        return page

    def borrowed(self, own=""):
        source = fixture(self.root, 50)
        path = source[:-4] + "/Ext/Form.xml"
        folder = self.root.parent / "Дополнение"
        name = xml(self.root / source)[0].findtext("Properties/Name")
        link = xml(self.root / source)[0].get("uuid")
        write(folder, "Configuration.xml", descriptor("Configuration", "Дополнение",
              f"<CommonForm>{name}</CommonForm>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(folder, source, descriptor("CommonForm", name, properties=
              f"<ObjectBelonging>Adopted</ObjectBelonging><ExtendedConfigurationObject>{link}</ExtendedConfigurationObject>"))
        (folder / path).parent.mkdir(parents=True)
        raw = borrowed_form_xml(self.root / path, form_attribute="Данные1")
        (folder / path).write_bytes(raw.replace(b"<ChildItems>", b"<ChildItems>" + own.encode(), 1))
        return self.attach("extension", folder) + path

    def compare(self, page, path):
        result = page.evaluate("""async path => {
            const url = "document?path=" + encodeURIComponent(path);
            const full = await (await apiFetch(url)).json();
            const wire = await (await apiFetch(url, {headers: {"X-Better-Tools-Form":"compact-v1"}})).json();
            const restored = await api("document", path);
            return [wire.propertyTemplates?.length > 0, wire.nodes.some(n => n.props.some(Number.isInteger)),
                JSON.stringify(full) === JSON.stringify(restored)];
        }""", path)
        self.assertEqual(result, [True, True, True])

    def test_borrowed_document(self):
        path = self.borrowed()
        page = self.editor()
        self.assertTrue(page.evaluate("""async path => {
            const doc = await api("document", path);
            return !!doc.formPreview.base && doc.nodes.some(n => n.extensionOrigin === "borrowed");
        }""", path))
        self.compare(page, path)

    def first_view(self):
        path = fixture(self.root, 160)
        self.api("workspace")
        page = self.editor()
        page.evaluate("""path => {
            const fetch = window.apiFetch;
            const paused = Promise.withResolvers();
            window.resume = paused.resolve;
            window.apiFetch = async (route, options) => {
                if (options?.headers?.["X-Better-Tools-Form"] === "properties-v1") {
                    window.editRequest = options.signal;
                    await paused.promise;
                }
                return fetch(route, options);
            };
            window.openingForm = window.openReference(path);
        }""", path)
        page.wait_for_function("""() => window.editRequest && $("notice").hidden &&
            $("preview").firstElementChild?.drawn?.doc.firstView""")
        return page, path

    def test_selection_before_properties(self):
        page, path = self.first_view()
        field = page.frame_locator("#preview iframe").locator('[data-name="Поле1"][data-control]').first
        field.click()
        self.assertTrue(page.evaluate("""() => {
            const frame = $("preview").firstElementChild;
            window.firstField = frame.root.querySelector('[data-name="Поле1"][data-control]');
            return firstField.classList.contains("controlSelected") && !active.ready && !active.doc &&
                !active.dirty && $("save").disabled;
        }"""))
        page.evaluate("resume()")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate("""() => active.ready && active.byId.get(active.ref).name === "Поле1" &&
            firstField.isConnected && firstField.classList.contains("controlSelected") &&
            formCoreBridge.reusable(active) && !active.dirty"""))
        self.compare(page, path[:-4] + "/Ext/Form.xml")

    def test_pending_pane_and_scroll(self):
        page, _ = self.first_view()
        page.locator('#dataTabs [data-pane="Команды"]').click()
        self.assertTrue(page.evaluate("""() => {
            const frame = $("preview").firstElementChild;
            window.port = [...frame.root.querySelectorAll(".fp-scene-viewport, .fp-body"), frame.root,
                frame.contentDocument.scrollingElement].find(n => n.scrollHeight > n.clientHeight + 100);
            if (!port) return false;
            port.scrollTop = 80;
            return port.scrollTop === 80 && active.dataPane === "Команды" && !active.ready;
        }"""))
        page.evaluate("resume()")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate("""() => active.ready && active.dataPane === "Команды" &&
            port.isConnected && port.scrollTop === 80"""))

    def test_switch_during_properties(self):
        page, _ = self.first_view()
        page.evaluate("""async () => {
            window.design = active;
            window.oldRequest = editRequest;
            await show(design.n.children.find(n => n.kind === "xml"), "xml");
        }""")
        self.assertTrue(page.evaluate('oldRequest.aborted && active.mode === "xml" && !design.doc'))
        page.evaluate("resume()")
        page.evaluate("openingForm.then(() => {})")
        page.evaluate("activate(design).then(() => {})")
        self.assertTrue(page.evaluate("""() => active === design && active.ready && !active.dirty &&
            oldRequest !== editRequest && formCoreBridge.reusable(design) &&
            $("preview").firstElementChild.drawn.times.reused"""))

    def test_inspector_waits_for_properties(self):
        page, _ = self.first_view()
        page.frame_locator("#preview iframe").locator('[data-name="Поле1"][data-control]').first.click()
        page.evaluate('$("panelToggle").click()')
        self.assertTrue(page.evaluate('$("inspector").hidden && !active.doc && $("save").disabled'))
        page.evaluate("resume()")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate("""() => active.ready && !$("inspector").hidden &&
            active.byId.get(active.ref).name === "Поле1" && !active.dirty"""))

    def test_delete_waits_for_properties(self):
        page, _ = self.first_view()
        field = page.frame_locator("#preview iframe").locator('[data-name="Поле1"][data-control]').first
        field.click()
        key = page.evaluate("active.ref")
        field.dispatch_event("keydown", {"key": "Delete", "code": "Delete", "bubbles": True})
        self.assertTrue(page.evaluate('!active.doc && !active.dirty && $("save").disabled'))
        page.evaluate("resume()")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate("ref => active.ready && active.dirty && active.removed.includes(ref)", key))
        page.evaluate("historyStep(false)")
        self.assertTrue(page.evaluate("!active.dirty && !active.removed.length"))

    def test_edit_during_first_panel_batch(self):
        page, _ = self.first_view()
        page.evaluate("""() => {
            const host = $("outline");
            const observer = new MutationObserver(() => {
                if (!host.inert || !host.querySelector("[data-ref]")) return;
                observer.disconnect();
                window.drawing = active.panelWork;
                const field = active.doc.nodes.find(n => n.name === "Поле1");
                const prop = field.props.find(p => p.key === "DataPath");
                active.changes[prop.id] = "Данные2";
                window.changedRow = '[data-ref="' + field.id + '"]';
                scheduleFormEdit(active, field, prop);
            });
            observer.observe(host, {childList:true});
            resume();
        }""")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate("window.drawing?.signal.aborted"))
        page.wait_for_function("""() => {
            const row = $("outline").querySelector(changedRow);
            return !active.pendingOutline && row?.classList.contains("modified") && row.title.includes("Данные2");
        }""")
        self.assertFalse(page.evaluate('$("outline").inert || $("formData").inert'))

    def test_replace_panel_while_drawing(self):
        page, _ = self.first_view()
        page.evaluate("""() => {
            const host = $("outline");
            const observer = new MutationObserver(() => {
                if (!host.inert || !host.querySelector("[data-ref]")) return;
                observer.disconnect();
                window.replaced = active.panelWork;
                $("elementTabs").querySelector('[data-pane="interface"]').click();
            });
            observer.observe(host, {childList:true});
            resume();
        }""")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate("""() => window.replaced?.signal.aborted &&
            active.leftPane === "interface" && !$("outline").inert && !$("formData").inert &&
            !$("outline").querySelector(".elementLine") && !$("outline").hasAttribute("aria-busy")"""))

    def test_close_during_properties(self):
        page, _ = self.first_view()
        page.evaluate("closeOwners(tabs.slice())")
        self.assertTrue(page.evaluate("editRequest.aborted"))
        page.evaluate("resume()")
        page.evaluate("openingForm.then(() => {})")
        self.assertTrue(page.evaluate('!active && !$("preview").firstElementChild'))

    def test_external_processor(self):
        file, form = external_form(self.root.parent / "Внешние", "ExternalDataProcessor", "Пример")
        controls = '<ChildItems><InputField name="А" id="1"><DataPath>Объект.Порог</DataPath></InputField>' \
                   '<InputField name="Б" id="2"><DataPath>Состав</DataPath></InputField></ChildItems>'
        form.write_bytes(form.read_bytes().replace(b"<Attributes>", controls.encode() + b"<Attributes>"))
        path = self.attach("external", file) + form.relative_to(file.parent).as_posix()
        self.compare(self.editor(), path)

    def test_choice_labels_and_order(self):
        # Варианты отличаются при одинаковом виде поля, ключе свойства и значении по умолчанию.
        options = [{"A": "А", "B": "Б"}, {"A": "А", "B": "В"}, {"B": "Б", "A": "А"}, {"A": "А", "B": "Б"}]
        nodes = [dict(id=str(i), kind="InputField", props=[dict(id=f"{i}@Format", key="Format",
                      implicit=True, choices=choices, value="A")]) for i, choices in enumerate(options)]
        doc = dict(nodes=deepcopy(nodes), formPreview={})
        compact(doc)
        self.assertEqual(doc["nodes"][0]["props"], doc["nodes"][-1]["props"])
        self.assertIsInstance(doc["nodes"][0]["props"][0], int)
        self.api("workspace")
        result = self.editor().evaluate("""doc => {
            formCoreBridge.expand(doc);
            return doc.nodes.map(n => [n.props[0].id, Object.entries(n.props[0].choices)]);
        }""", doc)
        self.assertEqual(result, [[f"{i}@Format", [list(item) for item in values.items()]]
                                  for i, values in enumerate(options)])

    def test_saved_borrowed_form_keeps_name_during_refresh(self):
        path = self.borrowed('<InputField name="СвоеПоле" id="100"><DataPath>Данные1</DataPath></InputField>')
        page = self.editor()
        page.evaluate("path => openReference(path)", path.removesuffix("/Ext/Form.xml") + ".xml")
        page.wait_for_function("""active?.ready && active.doc?.extensionForm && !active.loading &&
            !active.loadingAttributeSources && !active.pendingMetadata""")
        page.locator("#outline .part").get_by_text("СвоеПоле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        width = page.locator('#palette [data-key="Width"] input')
        width.fill("25")
        with page.expect_response("**/api/save") as saved:
            width.press("ControlOrMeta+s")
        self.assertTrue(saved.value.ok)
        page.evaluate("active.saving")
        self.assertFalse(page.evaluate("active.dirty"))
        result = page.evaluate("""async () => {
            const nodes = active.doc.nodes, read = active.formReadSequence || 0;
            const field = document.querySelector('#palette input[id^="fieldName-"]');
            field.focus();
            field.value = "НовоеИмя";
            field.setSelectionRange(2, 6);
            await refreshBorrowedMetadata(projects.forPath(active.path), [active.path]);
            return [active.formReadSequence > read, nodes === active.doc.nodes,
                field === document.activeElement, field.value, field.selectionStart, field.selectionEnd];
        }""")
        self.assertEqual(result, [True, True, True, "НовоеИмя", 2, 6])

    def test_refresh_keeps_type_links_lazy(self):
        path = self.borrowed()
        page = self.editor()
        page.evaluate("path => openReference(path)", path.removesuffix("/Ext/Form.xml") + ".xml")
        page.wait_for_function("""active?.ready && active.doc?.extensionForm && !active.loading &&
            !active.loadingAttributeSources && !active.pendingMetadata""")
        after_refresh = page.evaluate_handle("""async () => {
            const links = nodes => nodes.flatMap(n => n.props.filter(p => p.key === "TypeLink"));
            const count = nodes => links(nodes).filter(p => Object.getOwnPropertyDescriptor(p, "choices")?.get).length;
            const before = active.doc.nodes, lazy = count(before);
            const read = active.formReadSequence || 0;
            await refreshBorrowedMetadata(projects.forPath(active.path), [active.path]);
            return () => active.formReadSequence > read && !active.pendingMetadata &&
                [lazy, count(before), count(active.doc.nodes), active.doc.nodes === before];
        }""")
        counts = page.wait_for_function("check => check()", arg=after_refresh).json_value()
        self.assertGreater(counts[0], 1)
        self.assertEqual(counts[1:], [counts[0], counts[0], True])
        # Один список уже открывали. При той же версии формы надо заметить изменение
        # общего набора и исключения, даже если остальные свойства узлов совпали.
        checks = page.evaluate("""async path => {
            const raw = await (await apiFetch("document?path=" + encodeURIComponent(path),
                {headers: {"X-Better-Tools-Form": "compact-v1"}})).json();
            const link = doc => doc.nodes.flatMap(n => n.props).find(p => p.key === "TypeLink");
            function snapshot(change) {
                const doc = structuredClone(raw);
                change(doc);
                formCoreBridge.expand(doc);
                return formCoreBridge.nodeSnapshot(doc.nodes);
            }
            const initial = formCoreBridge.nodeSnapshot(active.doc.nodes);
            void link(active.doc).choices;
            return [initial === formCoreBridge.nodeSnapshot(active.doc.nodes),
                initial !== snapshot(doc => doc.linkTargets.push("ЕщёОдин")),
                initial !== snapshot(doc => { link(doc).choices[1] = "Другой"; })];
        }""", path)
        self.assertEqual(checks, [True, True, True])
