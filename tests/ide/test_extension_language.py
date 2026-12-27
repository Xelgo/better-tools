"""Default language of linked extensions in the workspace, editor and MCP."""

from unittest.mock import patch

from test_mcp_modules import McpArea, PURPOSE
from check_extension_borrow import describe, descriptor, files
from check_forms import expect, write
from metadata import xml


LANG = "ЯзыкИнтерфейса"
FQN = "Language." + LANG
FILE = "Languages/" + LANG + ".xml"
CFG = "Configuration.xml"
EMPTY = PURPOSE + "<NamePrefix/><Synonym/><Comment/><ConfigurationExtensionCompatibilityMode/><BriefInformation/>"


class ExtensionLanguage(McpArea):
    def setUp(self):
        super().setUp()
        self.main, self.ext = self.folder / "Основа", self.folder / "Дополнение"
        describe(self.main, CFG, descriptor("Configuration", "Основа",
                 f"<CompatibilityMode>Version8_3_27</CompatibilityMode><DefaultLanguage>{FQN}</DefaultLanguage>",
                 f"<Language>{LANG}</Language><CommonForm>Карточка</CommonForm>"))
        describe(self.main, FILE, descriptor("Language", LANG, "<LanguageCode>ru</LanguageCode>"))
        describe(self.main, "CommonForms/Карточка.xml", descriptor("CommonForm", "Карточка"))
        write(self.main, "CommonForms/Карточка/Ext/Form.xml",
              '<Form version="2.21"><AutoCommandBar name="Панель" id="-1"/><ChildItems/></Form>')
        self.attach("configuration", self.main)
        self.before = files(self.main)

    def existing(self):
        describe(self.ext, CFG, descriptor("Configuration", "Дополнение", EMPTY, "<Role>Роль</Role>"))
        describe(self.ext, "Roles/Роль.xml", descriptor("Role", "Роль"))
        return self.attach("extension", self.ext, owner="main")

    def verify_language(self, target):
        cfg = xml(target / CFG)[0]
        self.assertEqual(cfg.findtext("Properties/DefaultLanguage"), FQN)
        fields = [p.tag for p in cfg.find("Properties")]
        self.assertLess(fields.index("DefaultLanguage"), fields.index("BriefInformation"))
        self.assertEqual([c.tag for c in cfg.find("ChildObjects")][:2], ["Language", "Role"])
        item = xml(target / FILE)[0]
        uid = xml(self.main / FILE)[0].get("uuid")
        self.assertNotEqual(item.get("uuid"), uid)
        self.assertEqual(item.findtext("Properties/ExtendedConfigurationObject"), uid)
        self.assertEqual(item.findtext("Properties/ObjectBelonging"), "Adopted")
        self.assertEqual(item.findtext("Properties/LanguageCode"), "ru")
        self.assertEqual(files(self.main), self.before)

    def create(self):
        def export(_exe, _tmp, *args):
            if args[:2] == ("config", "export"):
                describe(args[-1], CFG, descriptor("Configuration", "Новое", EMPTY, "<Role>Роль</Role>"))
                describe(args[-1], "Roles/Роль.xml", descriptor("Role", "Роль"))

        version = "8.5.1.1664"
        with patch.object(self.ws.platform, "version_folder", return_value=self.folder / version), \
                patch("project_setup.available", return_value=True), patch("project_setup.run_local_ibcmd", export):
            result = self.call(("create_extension_project", dict(projectId="main", name=self.ext.name,
                               namePrefix="Пр_", purpose="Customization", platformVersion=version)))[0]
        self.assertIn("id", result, result)
        return self.folder / "Область" / self.ext.name

    def test_creation(self):
        self.verify_language(self.create())

    def long_language(self):
        name = LANG * 6
        write(self.main, CFG, self.text(self.main, CFG).replace(LANG, name))
        describe(self.main, f"Languages/{name}.xml", descriptor("Language", name, "<LanguageCode>ru</LanguageCode>"))
        return name

    def test_creation_with_long_language(self):
        name = self.long_language()
        target = self.create()
        self.assertEqual(xml(target / CFG)[0].findtext("Properties/DefaultLanguage"), "Language." + name)
        self.assertTrue((target / "Languages" / (name + ".xml")).is_file())

    def test_missing_long_language(self):
        name = self.long_language()
        self.existing()
        result = self.ask("borrow_metadata", fqn="CommonForm.Карточка")
        self.assertIn("Language." + name, result.get("hint", ""), result)

    def test_creation_without_the_language_file(self):
        (self.main / FILE).unlink()
        target = self.create()
        self.assertFalse((target / FILE).exists())
        self.assertIsNone(xml(target / CFG).find("Configuration/ChildObjects/Language"))

    def test_language_and_check(self):
        self.existing()
        result = self.ask("borrow_metadata", fqn="CommonForm.Карточка")
        self.assertIn(FQN, result.get("hint", ""), result)
        self.assertFalse((self.ext / FILE).exists())
        check = self.ask("check_object", fqn="CommonForm.Карточка")
        self.assertTrue(any(LANG in row["message"] and "Добавить в расширение" in row["message"]
                            for row in check["findings"]), check)
        self.assertTrue(self.ask("borrow_metadata", fqn=FQN)["created"])
        self.verify_language(self.ext)
        before = files(self.ext)
        self.assertEqual(self.ask("borrow_metadata", fqn=FQN)["fileCount"], 0)
        self.assertEqual(files(self.ext), before)
        self.assertNotIn(LANG, str(self.ask("check_object", fqn="CommonForm.Карточка")["findings"]))

    def check_language_resolved(self, page):
        status = page.locator("#status")
        self.assertNotIn("В расширении нет языка", status.inner_text())
        expect(status).not_to_have_class("error")
        self.assertNotIn(LANG, page.evaluate("() => { mark(active); return $('status').textContent; }"))

    def test_language_in_tree(self):
        self.existing()
        with self.page() as page:
            page.evaluate("async () => projects.borrow(await resolveFileNode('CommonForms/Карточка.xml'))")
            self.assertIn(LANG, page.locator("#status").inner_text())
            page.evaluate("async () => { window.warnedForm = active; await show(active.n, 'object'); }")
            self.assertTrue(page.evaluate("active !== warnedForm"))
            page.evaluate("async path => showInTree(await resolveFileNode(path))", FILE)
            row = page.locator("#tree .row").filter(has_text=LANG).first
            row.click(button="right")
            expect(page.get_by_text("Добавить в расширение", exact=True).first).to_be_visible()
            page.keyboard.press("Escape")
            row.click()
            page.keyboard.press("Alt+Shift+F2")
            page.wait_for_function("() => projects.objects('Language', projects.nodes[1]).length === 1")
            self.verify_language(self.ext)
            page.evaluate("async () => { await activate(warnedForm); }")
            self.check_language_resolved(page)

    def test_report_survives_a_change_of_the_configuration(self):
        self.existing()
        with self.page() as page:
            page.evaluate("() => objectCheck.run(projects.nodes[1].cfg)")
            rows = page.evaluate("""() => {
                const path = projects.nodes[1].cfg.path;
                objectCheck.changed(new Set([path]));
                return objectCheck.results.get(path)?.items.map(row => row.code);
            }""")
            self.assertEqual(rows, ["language", "stale"])

    def test_report_survives_a_change_of_the_configuration(self):
        self.existing()
        with self.page() as page:
            page.evaluate("() => objectCheck.run(projects.nodes[1].cfg)")
            rows = page.evaluate("""() => {
                const path = projects.nodes[1].cfg.path;
                objectCheck.changed(new Set([path]));
                return objectCheck.results.get(path)?.items.map(row => row.code);
            }""")
            self.assertEqual(rows, ["language", "stale"])

    def test_offer(self):
        self.existing()
        with self.page() as page:
            def reload_warning():
                page.evaluate("async () => { active.ready = false; await activate(active); }")
                self.assertIn(LANG, page.locator("#status").inner_text())
                expect(page.locator("#status")).to_have_class("error")

            page.evaluate("() => objectCheck.run(projects.nodes[1].cfg)")
            expect(page.locator("#objectProgress")).to_contain_text("Проверено 1 из 1")
            self.assertIn(LANG, page.evaluate("""() => objectCheck.results.get(projects.nodes[1].cfg.path)
                              .items.find(row => row.code === 'language').message"""))
            page.evaluate("async () => projects.borrow(await resolveFileNode('CommonForms/Карточка.xml'))")
            reload_warning()
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.add_label(page)
            self.assertNotIn(LANG, page.locator("#status").inner_text())
            page.evaluate("saveActive()")
            reload_warning()
            expect(page.locator("#status")).to_contain_text("Конфигуратор покажет имена")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.assertFalse((self.ext / FILE).exists())
            page.evaluate("() => objectCheck.run(projects.nodes[1].cfg)")
            page.evaluate("() => objectCheck.changed(new Set([projects.nodes[1].cfg.path]))")
            self.assertTrue(page.evaluate("""() => objectCheck.results.get(projects.nodes[1].cfg.path)
                ?.items.some(row => row.code === 'stale')"""))
            page.evaluate("""() => objectCheck.navigate(objectCheck.results.get(projects.nodes[1].cfg.path)
                .items.find(row => row.code === 'language'))""")
            page.get_by_role("button", name="Добавить язык", exact=True).click()
            page.wait_for_selector("#wsDialog", state="hidden")
            self.check_language_resolved(page)
            self.verify_language(self.ext)

    def test_language_on_disk(self):
        module = "CommonForms/Карточка/Ext/Form/Module.bsl"
        write(self.main, module, "// Форма")
        self.existing()
        with self.page() as page:
            self.open_module(page, module)
            page.evaluate("() => projects.borrow(active.n)")
            self.assertIn(LANG, page.locator("#status").inner_text())
            describe(self.ext, FILE, descriptor("Language", LANG, "<LanguageCode>ru</LanguageCode>"))
            write(self.ext, CFG, self.text(self.ext, CFG).replace(
                "</ChildObjects>", f"<Language>{LANG}</Language></ChildObjects>"))
            page.wait_for_function("() => projects.objects('Language', projects.nodes[1]).length === 1")
            self.check_language_resolved(page)

    def test_language_warning_on_module_reload(self):
        module = "CommonForms/Карточка/Ext/Form/Module.bsl"
        write(self.main, module, "// Форма")
        self.existing()
        with self.page() as page:
            self.open_module(page, module)
            page.evaluate("() => projects.borrow(active.n)")
            write(self.ext, module, "// Изменение на диске")
            page.wait_for_function("!active.dirty && editor.getValue().includes('Изменение на диске')")
            page.evaluate("mark(active)")
            self.assertIn(LANG, page.locator("#status").inner_text())
            page.evaluate("editor.setValue('// Правка')")
            self.assertNotIn(LANG, page.locator("#status").inner_text())
            page.evaluate("saveActive()")
            page.evaluate("mark(active)")
            self.assertNotIn(LANG, page.locator("#status").inner_text())

    def add_label(self, page):
        page.click("#addFormElement")
        page.select_option("#formElementKinds", "LabelDecoration")
        page.click("#wsApply")
        page.wait_for_function("active?.dirty")

    def test_saving_does_not_stop_the_debugging(self):
        target = self.existing()
        base = self.folder / "База"
        write(base, "1Cv8.1CD", "")
        self.ws.change(dict(op="bind", revision=self.ws.state["revision"], owner="main",
                            base=dict(kind="file", folder=str(base), name="Локальная")))
        app = self.ws.state["apps"][-1]["id"]
        self.ws.change(dict(op="updates", revision=self.ws.state["revision"], id=app, updates=["main", target]))
        self.assertTrue(self.ask("borrow_metadata", fqn="CommonForm.Карточка")["created"])
        runs = []

        def answer(route):
            body = route.request.method == "POST" and route.request.post_data_json
            if not body or body.get("op") != "run":
                return route.fallback()
            runs.append(body["command"])
            done = dict(state="done", chainId="chain", applicationId=app, message="", synchronized=True)
            route.fulfill(json=dict(state="idle", message="", chains=[done] if body["command"] == "update" else [],
                                    selectedChain="chain"))

        with self.page() as page:
            page.route("**/api/workspace", answer)
            page.evaluate("path => window.openReference(path)", f"@{target}/CommonForms/Карточка.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.add_label(page)
            page.keyboard.press("F5")
            page.get_by_role("button", name="Сохранить, обновить и запустить").click()
            expect(page.locator("#wsDialog")).not_to_be_visible()
            page.wait_for_function("() => !active.dirty")
            for _ in range(200):
                if "debug" in runs:
                    break
                page.wait_for_timeout(100)
            self.assertEqual(runs, ["update", "debug"])
            self.assertFalse((self.ext / FILE).exists())
