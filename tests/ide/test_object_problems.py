"""Read-only metadata checks in the navigator, command palette and Problems panel."""
from test_module_panel import Browser, CATALOG, DOCUMENT, FORM, descriptor, expect, open_module, wait_for_ide, write
from clean_dump import OBJECT_MODULE
from test_object_check import COMMON, files

DOC = f"Documents/{DOCUMENT}.xml"
CARD = f"Documents/{DOCUMENT}/Forms/{FORM}"
LAYOUT = CARD + "/Ext/Form.xml"
CHECK = "Проверить объект"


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
            expect(problems).to_contain_text("После изменения не проверено")
            page.evaluate("editor.getAction('one-c.checkObject').run()")
            expect(page.locator("#objectProgress")).to_contain_text("Несохранённые изменения не проверены")
            expect(problems).to_contain_text("ParseError")
            self.assertEqual((self.root / OBJECT_MODULE).read_bytes(), original)
            self.assertTrue(page.evaluate("active.dirty"))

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
            expect(page.locator("#problemList")).to_contain_text("После изменения не проверено", timeout=15000)
            menu(page, CARD + ".xml")
            expect(page.locator("#objectProgress")).to_have_text(FORM + " · Замечаний нет")
            expect(entries).to_have_count(1)
            expect(entries).to_contain_text("BasedOn")
            menu(page, f"Catalogs/{CATALOG}.xml")
            expect(page.locator("#objectProgress")).to_have_text(CATALOG + " · Замечаний нет")
            expect(entries).to_have_count(1)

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
