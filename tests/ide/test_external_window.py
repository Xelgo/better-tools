"""The window of an external file: the first main schema of a report and the types of the linked configuration."""

import os
from pathlib import Path
import subprocess
import unittest

from test_mcp_modules import McpArea, PURPOSE
from check_forms import descriptor, expect, write
from git_workspace import execute
from metadata import xml
from project_setup import create_external_folder, external_xml
from storage import workspace_scope

SCHEMA = "ОсновнаяСхемаКомпоновкиДанных"
FORM = "Обмен/Forms/Карточка/Ext/Form.xml"


class ExternalWindow(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / "Учёт"
        write(self.main, "Configuration.xml", descriptor("Configuration", "Учёт", "<Catalog>Сотрудники</Catalog>"))
        write(self.main, "Catalogs/Сотрудники.xml", descriptor("Catalog", "Сотрудники"))
        self.attach("configuration", self.main)

    def external(self, kind, name, owner="main"):
        write(self.folder, name + ".xml", descriptor(kind, name))
        return self.attach("external", self.folder / (name + ".xml"), owner=owner)

    def menu(self, page, name, item):
        page.locator("#tree .row").filter(has_text=name).last.click(button="right")
        page.locator("#context").get_by_text(item, exact=True).click()

    def test_first_main_schema(self):
        self.external("ExternalReport", "Остатки")
        self.external("ExternalDataProcessor", "Обмен")
        report = self.folder / "Остатки.xml"
        with self.page() as page:
            self.menu(page, "Остатки", "Свойства")
            page.locator("#objectPage").get_by_text("Создать схему…").click()
            expect(page.locator("#metadataName")).to_have_value(SCHEMA)
            expect(page.locator("#metadataSynonym")).to_be_hidden()
            page.click("#metadataDone")
            expect(page.locator("#metadataDialog")).to_be_hidden()
            expect(page.locator("#dcs")).to_be_visible()
            root = xml(report)[0]
            self.assertEqual(root.findtext("Properties/MainDataCompositionSchema"),
                             f"ExternalReport.Остатки.Template.{SCHEMA}")
            self.assertEqual([item.text for item in root.findall("ChildObjects/Template")], [SCHEMA])
            self.assertTrue((self.folder / f"Остатки/Templates/{SCHEMA}/Ext/Template.xml").is_file())
            saved = report.read_bytes()

            self.menu(page, "Обмен", "Создать · Макет…")
            expect(page.locator("#metadataTemplate option")).to_have_count(1)
            page.click("#metadataCancel")
            self.menu(page, "Остатки", "Создать · Макет…")
            page.select_option("#metadataTemplate", "DataCompositionSchema")
            page.fill("#metadataName", "Вторая")
            page.click("#metadataDone")
            expect(page.locator("#metadataError")).to_contain_text("уже назначена основная СКД")
            page.click("#metadataCancel")
            self.assertEqual(report.read_bytes(), saved)

            self.menu(page, "Остатки", "Свойства")
            page.locator("#objectPage").get_by_text(SCHEMA, exact=True).click()
            expect(page.locator("#dcs")).to_be_visible()

    def extend(self):
        addon = self.folder / "Прокат"
        write(addon, "Configuration.xml", descriptor(
            "Configuration", "Прокат", "<Catalog>Сотрудники</Catalog><Catalog>ТД_Инструменты</Catalog>", PURPOSE))
        for name in ("Сотрудники", "ТД_Инструменты"):
            write(addon, f"Catalogs/{name}.xml", descriptor("Catalog", name))
        self.attach("extension", addon, owner="main")

    def form(self, owner="main"):
        key = self.external("ExternalDataProcessor", "Обмен", owner)
        reply = self.ask("create_metadata", "Обмен", fqn="ExternalDataProcessor.Обмен.Form.Карточка")
        self.assertNotIn("error", reply)
        return f"@{key}/Обмен/Forms/Карточка.xml"

    def external_folder(self):
        self.extend()
        extension = self.ws.state["projects"][-1]["id"]
        folder = self.folder / "Внешние"
        with workspace_scope(self.ws):
            create_external_folder(folder, "8.3.27.2130")
        for kind, name in (("processor", "Обмен"), ("report", "Остатки")):
            write(folder, f"{name}/{name}.xml", external_xml(kind, name))
        self.attach("externalFolder", folder, owner="main")
        return folder, extension

    def test_folder_git(self):
        folder, _ = self.external_folder()
        repo = self.folder / "Репозиторий"
        target = repo / folder.name
        group, *members = self.ws.state["projects"][-3:]
        write(folder, "bin/Обмен.epf", "build")
        write(folder, ".BetterTools/private.json", "{}")
        with self.page() as page:
            row = page.locator(".projectRow").filter(has_text=folder.name)
            menu = page.locator("#wsMenu")
            page.click("#collapse")
            row.click(button="right")
            menu.get_by_text("Подключить к Git…").click()
            page.click("#gitNewRepo")
            page.fill("#wsNewGitRoot", str(repo))
            page.click("#wsApply")
            expect(page.locator("#gitMoveTo")).to_have_text(str(target))
            page.check("#gitMoveConfirmed")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_be_empty()
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(self.ws.view()["projects"][-3]["gitRoot"], str(repo))
            expect(page.locator("#gitProject")).to_have_value(group["id"])
            self.assertFalse(folder.exists())
            for before, after in zip(members, self.ws.state["projects"][-2:], strict=True):
                path = target / Path(before["path"]).relative_to(folder)
                self.assertEqual(after, dict(before, path=str(path)))
                self.assertTrue(path.is_file())
            # CI can run the IDE without the bundled desktop status worker.
            files = execute(self.ws, dict(op="files", project=group["id"]))["files"]
            execute(self.ws, dict(op="stageProject", confirm=True, paths=files, project=group["id"]))
            staged = subprocess.check_output(["git", "ls-files", "-z"], cwd=target).decode().split("\0")
            self.assertIn(".BetterTools/external-folder.json", staged)
            self.assertIn("Обмен/Обмен.xml", staged)
            self.assertIn("Остатки/Остатки.xml", staged)
            self.assertNotIn("bin/Обмен.epf", staged)
            self.assertNotIn(".BetterTools/private.json", staged)
            page.click("#perspective button[value=development]")
            row.click(button="right")
            expect(menu).to_contain_text("Открыть в Гит")
            menu.get_by_text("Групповая разработка").click()
            menu.get_by_text("Показать историю").click()
            expect(page.locator("#gitProject")).to_have_value(group["id"])

    def test_folder_git_with_other_project_problems(self):
        from test_object_problems import analyzer

        folder, _ = self.external_folder()
        repo = self.folder / "existing"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        path = "Catalogs/Сотрудники/Ext/ManagerModule.bsl"
        write(self.main, path, "// Модуль основной конфигурации")
        with self.page() as page:
            page.route("**/api/bsl", analyzer)
            page.reload()
            page.wait_for_selector(".projectRow")
            self.open_module(page, path)
            page.click("#toggleProblems")
            expect(page.locator("#problemList")).to_contain_text("ParseError")
            page.click("#collapse")
            page.locator(".projectRow").filter(has_text=folder.name).click(button="right")
            page.locator("#wsMenu").get_by_text("Подключить к Git…").click()
            page.select_option("#wsGitRepository", "other")
            page.fill("#wsGitRoot", str(repo))
            page.check("#gitMoveConfirmed")
            page.click("#wsApply")
            page.wait_for_selector("#wsDialog:not([open]), #wsError:not(:empty)", state="attached")
            self.assertTrue((repo / folder.name / "Обмен/Обмен.xml").is_file())
            self.assertFalse(folder.exists())
            expect(page.locator("#wsError")).to_be_empty()
            expect(page.locator("#gitBar")).to_be_visible()
            page.click("#perspective button[value=development]")
            page.click("#problemFilter")
            page.check("#problemAll")
            page.click("#problemApply")
            expect(page.locator("#problemList")).to_contain_text("ParseError")

    def test_git_move_refresh_failure(self):
        folder, _ = self.external_folder()
        repo = self.folder / "repo"
        with self.page() as page:
            page.click("#collapse")
            page.locator(".projectRow").filter(has_text=folder.name).click(button="right")
            page.locator("#wsMenu").get_by_text("Подключить к Git…").click()
            page.click("#gitNewRepo")
            page.fill("#wsNewGitRoot", str(repo))
            page.click("#wsApply")
            page.check("#gitMoveConfirmed")
            page.evaluate("() => { gitTools.select = () => { throw Error('refresh failed'); }; }")
            page.click("#wsApply")
            question = page.locator("dialog.question")
            expect(question).to_contain_text(str(repo / folder.name))
            expect(question).to_contain_text("refresh failed")
            page.click("dialog.question .yes")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertFalse(folder.exists())
            self.assertEqual(self.ws.view()["projects"][-3]["path"], str(repo / folder.name))

    def test_folder_during_layout_restore(self):
        folder, _ = self.external_folder()
        with self.page() as page:
            for menu_open in (False, True):
                with self.subTest(menu_open=menu_open):
                    held = []
                    page.route("**/api/layout?*", held.append, times=1)
                    page.reload()
                    page.wait_for_selector("#wsPanel:not([hidden])")
                    page.mouse.move(120, 300)
                    page.mouse.wheel(0, 3000)
                    row = page.locator(".projectRow").filter(has_text=folder.name)
                    expect(row).to_be_in_viewport()
                    # Курсор остаётся в верхней части строки, пока меняется высота панели.
                    y = row.bounding_box()["y"] + 6
                    page.mouse.move(120, y)
                    if menu_open:
                        page.mouse.click(120, y, button="right")
                    handle = row.element_handle()
                    route, = held
                    route.fulfill(response=route.fetch())
                    page.wait_for_function("!!panelDock.refresh")
                    self.assertTrue(handle.evaluate("el => el.isConnected"))
                    self.assertAlmostEqual(handle.bounding_box()["y"] + 6, y, delta=1)
                    if not menu_open:
                        page.mouse.click(120, y, button="right")
                    expect(page.locator("#wsMenu button").first).to_be_focused()
                    expect(page.locator(".projectRow.selected")).to_contain_text(folder.name)
                    page.locator("#wsMenu").get_by_text("Настроить контекст…").click()
                    expect(page.locator("#wsTitle")).to_have_text("Контекст · " + folder.name)

    def test_folder_context(self):
        folder, extension = self.external_folder()
        with self.page() as page:
            for enabled in (True, False):
                page.evaluate("$('tree').scrollTop = $('tree').scrollHeight")
                page.locator(".projectRow").filter(has_text=folder.name).click(button="right")
                page.locator("#wsMenu").get_by_text("Настроить контекст…").click()
                box = page.locator("#wsFields input[type=checkbox]")
                self.assertEqual(box.is_checked(), not enabled)
                box.set_checked(enabled)
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                projects = [p for p in self.ws.state["projects"] if p["kind"].startswith("external")]
                self.assertEqual(len(projects), 3)
                for p in projects:
                    self.assertEqual(p.get("visibleExtensions", []), [extension] if enabled else [])
                    if p["kind"] == "external":
                        dump = self.ws.resolve(f"@{p['id']}/{p['label']}.xml")[0]
                        server = self.ws.language(dump)
                        self.assertIs(server.base_dump, self.ws.dumps["main"])
                        self.assertEqual(len(server.dependencies), int(enabled))

    @unittest.skipUnless(os.getenv("ONEC_BSL_ANALYZER"), "Set ONEC_BSL_ANALYZER for the upstream LSP")
    def test_format_keeps_external_form_server(self):
        os.environ["ONEC_NO_LSP"] = ""  # McpArea restores the test environment.
        self.extend()
        extension = self.ws.state["projects"][-1]["id"]
        self.form()
        key = self.ws.state["projects"][-1]["id"]
        self.ws.change(dict(op="projectContext", id=key, visibleExtensions=[extension],
                            revision=self.ws.state["revision"]))
        write(self.folder, FORM[:-4] + "/Module.bsl", "Процедура Тест()\nВызов();\nКонецПроцедуры\n")
        for root in (self.main, self.folder / "Обмен"):
            (root / "bsl-analyzer.toml").write_text('[platform_help]\nsource = "bundled"\n', encoding="utf8")

        def poll(route):
            reply = route.fetch()
            route.fulfill(response=reply, json={**reply.json(), "polling": True})

        with self.page() as page:
            page.route("**/api/source-changes?*", poll)
            page.evaluate("path => window.openReference(path)", f"@{key}/Обмен/Forms/Карточка.xml")
            page.click("#formModule")
            page.wait_for_function("active.ready && active.mode === 'bsl' && $('bslStatus').dataset.state === 'ready'",
                                   timeout=60000)
            server = self.ws.languages[self.ws.dumps[key]]
            pid = server.process.pid
            page.evaluate("""() => {
                const changed = bslDiagnostics.filesChanged;
                bslDiagnostics.filesChanged = paths => {
                    if (active.formTab.doc.bindingInfo.moduleRevision === active.revision && active.revision !== before)
                        window.formSynced = true;
                    return changed(paths);
                };
                const before = active.revision;
                editor.focus();
            }""")
            with page.expect_response(lambda res: res.url.endswith("/api/bsl") and
                                      res.request.post_data_json["action"] == "diagnostic") as response:
                page.keyboard.press("Alt+Shift+KeyF")
                page.evaluate("autosave()")
            self.assertIn("items", response.value.json())
            page.wait_for_function("window.formSynced")
            self.assertIs(self.ws.languages[self.ws.dumps[key]], server)
            self.assertEqual(server.process.pid, pid)
            self.assertEqual(server.state, "ready")

    def test_empty_module_and_form_archive(self):
        for kind, name in [("ExternalDataProcessor", "Обмен"), ("ExternalReport", "Остатки")]:
            key = self.external(kind, name)
            for form in ("Первая", "Вторая"):
                result = self.ask("create_metadata", name, fqn=f"{kind}.{name}.Form.{form}")
                self.assertNotIn("error", result)
            path = f"{name}/Forms/Вторая"
            module = self.folder / path / "Ext/Form/Module.bsl"
            with self.page() as page:
                page.evaluate("path => window.openReference(path)", f"@{key}/{path}.xml")
                expect(page.locator("#formModule")).to_be_enabled()
                page.click("#formModule")
                page.wait_for_function("active.ready && active.mode === 'bsl'")
                self.assertFalse(module.exists())
                self.assertEqual(page.evaluate("editor.getValue()"), "")
                code = "Процедура Пример()\nКонецПроцедуры"
                page.evaluate("s => editor.setValue(s)", code)
                page.evaluate("saveActive()")
                self.assertEqual(module.read_text("utf-8-sig"), code)
                page.click("#formDesign")
                self.menu(page, "Вторая", "Удалить форму…")
                expect(page.locator("#attributeConfirm")).to_be_enabled()
                page.click("#attributeConfirm")
                expect(page.locator("#attributeReview")).to_be_hidden()
                self.assertFalse(module.exists())
                self.assertFalse((self.folder / (path + ".xml")).exists())
                self.assertTrue((self.folder / name / "Forms/Первая.xml").is_file())
                obj = xml(self.folder / (name + ".xml"))[0]
                self.assertEqual([i.text for i in obj.findall("ChildObjects/Form")], ["Первая"])
                backup = next(self.ws.runtime.rglob("Removed/*/" + path + "/Ext/Form/Module.bsl"))
                self.assertEqual(backup.read_text("utf-8-sig"), code)

    def types(self, page, path):
        page.evaluate("path => window.openReference(path)", path)
        page.wait_for_function("active?.ready && active.mode === 'form'")
        page.locator('#dataTabs [data-pane="Реквизиты"]').click()
        page.click("#addFormAttribute")
        page.fill("#metadataName", "Исполнитель")
        return page.locator("#metadataTypes")

    def test_types_of_the_linked_configuration(self):
        self.extend()
        path = self.form()
        with self.page() as page:
            types = self.types(page, path)
            page.fill("#metadataSearch", "Инструмент")
            expect(types).to_contain_text("Есть только в расширении: ТД_Инструменты")
            expect(types.locator('input[value$="ТД_Инструменты"]')).to_have_count(0)
            page.fill("#metadataSearch", "Сотруд")
            choice = types.locator('input[value="CatalogRef.Сотрудники"]')
            expect(choice).to_have_count(1)
            page.fill("#metadataSearch", "")
            types.locator('[data-toggle="CatalogRef"]').click()
            choice.check()
            page.click("#metadataDone")
            expect(page.locator("#metadataDialog")).to_be_hidden()
            page.click("#save")
            page.wait_for_function("active.ready && !active.dirty && !active.saving")
        attribute = xml(self.folder / FORM).find("Attributes/Attribute[@name='Исполнитель']")
        self.assertEqual(attribute.findtext("Type/Type"), "cfg:CatalogRef.Сотрудники")

    def test_type_of_an_object_attribute(self):
        self.extend()
        self.external("ExternalDataProcessor", "Обмен")
        own = dict(fqn="ExternalDataProcessor.Обмен.Attribute.Исполнитель")
        refused = self.ask("create_metadata", "Обмен", **own,
                           properties=[dict(name="type", value="CatalogRef.ТД_Инструменты")])
        self.assertEqual(refused["error"], "Есть только в расширении: ТД_Инструменты. "
                                          "1С не принимает такие типы во внешних отчётах и обработках.")
        reply = self.ask("create_metadata", "Обмен", **own,
                         properties=[dict(name="type", value="CatalogRef.Сотрудники")])
        self.assertNotIn("error", reply)
        raw = (self.folder / "Обмен.xml").read_text("utf-8-sig")
        self.assertIn("cfg:CatalogRef.Сотрудники", raw)
        self.assertIn("xmlns:cfg=", raw)

    def test_without_configuration(self):
        path = self.form(owner="")
        with self.page() as page:
            types = self.types(page, path)
            types.locator('[data-toggle="CatalogRef"]').click()
            expect(types).to_contain_text("Внешний объект не связан с конфигурацией")
            page.fill("#metadataSearch", "Сотрудники")
            expect(types).to_contain_text("Внешний объект не связан с конфигурацией")


if __name__ == "__main__":
    unittest.main()
