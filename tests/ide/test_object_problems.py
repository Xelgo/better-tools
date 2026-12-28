"""Read-only metadata checks in the navigator, command palette and Problems panel."""
from test_module_panel import Browser, CATALOG, DOCUMENT, FORM, descriptor, expect, open_module, wait_for_ide, write
from clean_dump import OBJECT_MODULE
from test_object_check import COMMON, files

DOC = f"Documents/{DOCUMENT}.xml"
CARD = f"Documents/{DOCUMENT}/Forms/{FORM}"
LAYOUT = CARD + "/Ext/Form.xml"
CHECK = "Проверить объект"
STALE = "Проверено до изменения"


def menu(page, path):
    page.evaluate("async path => locate(await resolveFileNode(path))", path)
    page.locator("#tree .row.selected .label").click(button="right")
    page.get_by_role("menuitem", name=CHECK, exact=True).click()


def analyzer(route):
    action = route.request.post_data_json["action"]
    if action == "status":
        return route.fulfill(json=dict(state="ready", diagnostics=True))
    if action == "diagnostic":
        return route.fulfill(json={"items": [dict(code="ParseError", severity=1, message="Ошибка разбора",
                              range=dict(start=dict(line=0, character=0), end=dict(line=0, character=1)))]})
    route.continue_()


class ObjectProblems(Browser):
    def test_palette_and_draft(self):
        original = (self.root / OBJECT_MODULE).read_bytes()
        with self.session() as page:
            page.route("**/api/bsl", analyzer)
            page.reload()  # The IDE requests the analyzer status when it opens the project.
            open_module(page, OBJECT_MODULE)
            expect(page.locator("#problemErrors")).to_have_text("1")
            page.evaluate("editor.getAction('one-c.checkObject').run()")
            problems = page.locator("#problemList")
            expect(problems).to_contain_text("Документ." + DOCUMENT)
            expect(problems).to_contain_text("Проверка объекта")
            expect(problems).to_contain_text("ParseError")
            expect(page.locator("#problemErrors")).to_have_text("2")
            page.evaluate("editor.setValue('// Изменение')")
            expect(problems).to_contain_text(STALE)
            page.evaluate("editor.getAction('one-c.checkObject').run()")
            expect(page.locator("#objectProgress")).to_contain_text("Несохранённые изменения не проверены")
            expect(problems).to_contain_text("ParseError")
            self.assertEqual((self.root / OBJECT_MODULE).read_bytes(), original)
            self.assertTrue(page.evaluate("active.dirty"))

    def test_drafts_undo_and_save(self):
        with self.session() as page:
            open_module(page)
            edit = """editor.executeEdits("test", [{range: new monaco.Range(1,1,1,1), text:"// Правка\\n"}])"""
            page.evaluate(edit)
            open_module(page, CARD + "/Ext/Form/Module.bsl")
            page.evaluate(edit)
            menu(page, DOC)
            marks = page.locator("#problemList .problemEntry").filter(has_text=STALE)
            expect(marks).to_have_count(2)
            page.evaluate("editor.getModel().undo()")
            expect(marks).to_have_count(1)
            open_module(page)
            page.evaluate("saveActive()")
            expect(marks).to_have_count(1)
            expect(page.locator("#problemErrors")).to_have_text("1")
            expect(page.locator("#problemList")).to_contain_text("BasedOn")

    def test_form_and_owner(self):
        original = (self.root / LAYOUT).read_text("utf-8-sig")
        write(self.root, LAYOUT, original.replace("Объект.Комментарий", "Объект.Ошибка"))
        with self.session() as page:
            menu(page, DOC)
            entries = page.locator("#problemList .problemEntry")
            expect(entries).to_have_count(2)
            expect(page.locator("#objectProgress")).to_contain_text("Замечаний 2")
            entries.filter(has_text="BasedOn").click()
            page.wait_for_function("active?.ready && active.mode === 'object'")
            expect(page.locator('#palette [data-key="BasedOn"]')).to_be_visible()
            menu(page, CARD + ".xml")
            expect(page.locator("#objectProgress")).to_have_text(FORM + " · Замечаний 1")
            expect(entries).to_have_count(2)
            entries.filter(has_text="Объект.Ошибка").press("Enter")
            page.wait_for_function("active?.mode === 'form' && active.byId?.get(active.ref)?.name === 'Комментарий'")
            write(self.root, LAYOUT, original)
            expect(page.locator("#problemList")).to_contain_text(STALE, timeout=15000)
            expect(page.locator("#problemErrors")).to_have_text("2")
            expect(entries.filter(has_text="Объект.Ошибка")).to_have_count(1)
            menu(page, CARD + ".xml")
            expect(page.locator("#objectProgress")).to_have_text(FORM + " · Форма проверена, ошибок нет")
            expect(entries).to_have_count(1)
            expect(entries).to_contain_text("BasedOn")
            menu(page, f"Catalogs/{CATALOG}.xml")
            expect(page.locator("#objectProgress")).to_have_text(CATALOG + " · Объект и его формы проверены, ошибок нет")
            expect(entries).to_have_count(1)

    def test_partial_results_while_editing(self):
        with self.session() as page:
            open_module(page)
            # Hold the rest of the stream and split the first line across two reads.
            page.evaluate("""() => {
                const original = window.fetch;
                window.fetch = (url, options) => {
                    if (url !== "/api/check-object") return original(url, options);
                    return new Response(new ReadableStream({start(controller) {
                        const bytes = new TextEncoder().encode(JSON.stringify({findings: [
                            {path:"Configuration.xml", code:"reference", severity:"error", message:"Первая ошибка"}
                        ]}) + "\\n");
                        controller.enqueue(bytes.slice(0, -4));
                        controller.enqueue(bytes.slice(-4));
                        options.signal.addEventListener("abort", () => controller.close());
                    }}));
                };
            }""")
            menu(page, "Configuration.xml")
            expect(page.locator("#problemList")).to_contain_text("Первая ошибка")
            expect(page.locator("#stopObjectCheck")).to_be_visible()
            page.evaluate("editor.setValue('// Правка')")
            self.assertTrue(page.evaluate("active.dirty"))
            page.click("#stopObjectCheck")
            expect(page.locator("#objectProgress")).to_contain_text("Остановлено")
            expect(page.locator("#problemErrors")).to_have_text("1")

    def test_batch_reset_and_removed_object(self):
        with self.session() as page:
            menu(page, "Configuration.xml")
            expect(page.locator("#objectProgress")).to_contain_text("Проверено 7 из 7")
            page.evaluate("""() => {
                window.batches = [];
                const changed = objectCheck.changed;
                objectCheck.changed = (paths, ...args) => {
                    batches.push(paths.size);
                    changed(paths, ...args);
                };
            }""")
            events = [dict(paths=[f"Documents/{DOCUMENT}/Ext/{i}.bsl" for i in range(1000)])]

            def changes(route):
                response = route.fetch()
                data = response.json()
                data.update(paths=[], roots=[], reset=False, polling=True)
                if events:
                    data.update(events.pop())
                route.fulfill(response=response, json=data)

            with self.polled(page, "**/api/source-changes?*", changes):
                marks = "() => [...objectCheck.results.values()].filter(r => r.items.some(i => i.code === 'stale')).length"
                page.wait_for_function(f"() => ({marks})() === 1")
                self.assertEqual(page.evaluate("batches.filter(Boolean)"), [1000])
                for event in (dict(roots=["main"]), dict(reset=True)):
                    events.append(event)
                    page.wait_for_function(f"() => ({marks})() === 7")
                    page.evaluate("objectCheck.run(configuration)")
                    self.assertEqual(page.evaluate(marks), 0)
                config = (self.root / "Configuration.xml").read_text("utf-8-sig")
                write(self.root, "Configuration.xml", config.replace(f"<Document>{DOCUMENT}</Document>", ""))
                page.wait_for_function("path => !objectCheck.results.has(path)", arg=DOC)
                expect(page.locator("#problemErrors")).to_have_text("0")

    def test_all_and_stop(self):
        with self.session() as page:
            pending = []
            page.route("**/api/check-object", lambda route: pending.append(route))
            with page.expect_request("**/api/check-object"):
                menu(page, "Configuration.xml")
            expect(page.locator("#objectProgress")).to_contain_text("0 из 7")
            page.click("#stopObjectCheck")
            expect(page.locator("#objectProgress")).to_contain_text("Остановлено")
            self.assertEqual(len(pending), 1)
            pending[0].abort()
            page.unroute("**/api/check-object")
            page.locator("#tree .projectRow .label").first.click(button="right")
            page.get_by_role("menuitem", name=CHECK, exact=True).click()
            expect(page.locator("#objectProgress")).to_contain_text("Замечаний 1 · Проверено 7 из 7")
            expect(page.locator("#problemList")).to_contain_text("РеализацияТоваровУслуг")

    def test_broken_descriptor_and_module(self):
        catalog = f"Catalogs/{CATALOG}.xml"
        write(self.root, catalog, "<MetaDataObject>\n</Catalog>")
        module = CARD + "/Ext/Form/Module.bsl"
        write(self.root, module, "Процедура Открыть()")
        with self.session() as page:
            menu(page, catalog)
            entries = page.locator("#problemList .problemEntry")
            entries.filter(has_text="Файл не читается как XML").click()
            page.wait_for_function("active?.ready && active.mode === 'xml' && editor.getPosition().lineNumber === 2")
            menu(page, CARD + ".xml")
            entries.filter(has_text="Предупреждение").click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=module)
            expect(page.locator("#problemWarnings")).to_have_text("1")

    def test_linked_project_and_extension(self):
        outside, addon = self.folder / "outside", self.folder / "addon"
        for path, text in files().items():
            write(outside, path, text.replace("Загрузить() Экспорт", "Загрузить()"))
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", "<Catalog>Валюты</Catalog>",
              "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        write(addon, "Catalogs/Валюты.xml", descriptor("Catalog", "Валюта"))
        with self.session() as page:
            page.evaluate("""async ([outside, addon]) => {
                const {revision} = await projects.post({op:"project", kind:"configuration", path:outside, label:"Склад"});
                await projects.post({op:"project", kind:"extension", path:addon, label:"Поправки", owner:"main", revision});
            }""", [str(outside), str(addon)])
            page.reload()
            wait_for_ide(page)
            prefix, extension = page.evaluate("""["Склад","Поправки"].map(label =>
                projects.nodes.find(n => n.label === label).project.prefix)""")
            menu(page, prefix + "Configuration.xml")
            expect(page.locator("#objectProgress")).to_contain_text("Проверено 12 из 12")
            entry = page.locator("#problemList .problemEntry")
            expect(entry).to_contain_text("нет слова Экспорт")
            entry.click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=prefix + COMMON)
            menu(page, extension + "Configuration.xml")
            expect(page.locator("#objectProgress")).to_contain_text("Проверено 1 из 1")
            expect(entry).to_contain_text("не совпадает")
            entry.click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=extension + "Catalogs/Валюты.xml")
            for project in (outside, addon):
                self.assertFalse((project / ".build").exists())
                self.assertFalse((project / ".metadata").exists())
