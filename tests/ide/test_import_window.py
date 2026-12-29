"""The import window: how to read the base and how to work with it afterwards. 1C never starts."""

import json
import os
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import test_base_connection as connection
import test_snapshot_owner as snapshots
import app
from check_forms import expect, sync_playwright
from clean_dump import wait_for_ide
from storage import root_key

WAY, WORK = "Забрать из базы через", "Работать с базой через"
BIND, KEEP = "Начать разработку на этой информационной базе", "Держать соединение с базой"
SECRET = "protected"


class ImportWindow(unittest.TestCase):
    for name in ("workspace", "change", "base", "until"):
        locals()[name] = getattr(connection.BaseConnection, name)
    for name in ("sources", "finish"):
        locals()[name] = getattr(snapshots.SnapshotOwner, name)
    del name

    def setUp(self):
        snapshots.SnapshotOwner.setUp(self)
        self.ways = []
        self.read_bases = []

        def export(folder, base, *args, **options):
            self.ways.append(base.get("useStandalone", False))
            self.read_bases.append(base.copy())
            return self.db.export(folder, base, *args, **options)

        bases = [self.base("Файловая", version=""), self.base("Вторая", version=""),
                 dict(kind="server", name="Серверная", server="localhost", ref="demo", version="")]
        for target, value in {
            "project_setup.export": export, "projects.connections": lambda: bases,
            "projects.list_extensions": lambda *args: [snapshots.ADDON],
            "projects.ibcmd_auth.set_password": lambda base, password: base.update(protectedPassword=SECRET),
        }.items():
            self.enterContext(patch(target, value))
        self.ws = self.workspace(self.outside)
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = self.ws, self.ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        self.ws.start_guard()
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 770, "height": 509})
        self.page.set_default_timeout(20000)
        errors = []
        self.page.on("pageerror", lambda exc: errors.append(str(exc)))
        self.addCleanup(lambda: self.assertEqual(errors, []))

    def field(self, label):
        role = "combobox" if label in (WAY, WORK) else "checkbox"
        return self.page.get_by_role(role, name=label, exact=True, include_hidden=True)

    def choose(self, name):
        self.page.fill("#wsBase", name)
        self.page.press("#wsBase", "Enter")
        expect(self.page.locator("#wsLabel")).to_have_value(name)

    def window(self, name):
        self.page.goto(self.url)
        wait_for_ide(self.page)
        for button in ("#addProject", "#wsAssistant", "#wsDatabaseImport"):
            self.page.click(button)
        self.choose(name)

    def submit(self):
        """Import. Returns the request of the window and the way the base was read."""
        self.ways.clear()
        with self.page.expect_request(lambda r: r.method == "POST" and "databaseImport" in (r.post_data or "")) as sent:
            self.page.click("#wsApply")
        expect(self.page.locator("#wsDialog")).to_be_hidden()
        job = self.finish(self.ws)
        self.assertEqual(job["state"], "done", job)
        way, = set(self.ways)
        self.assertEqual(sent.value.post_data_json["base"]["useStandalone"], way)
        return sent.value.post_data_json, way

    def saved(self):
        """The base of the application that belongs to the last project."""
        application = self.ws.state["apps"][-1]
        self.assertEqual(application["owner"], self.ws.state["projects"][-1]["id"])
        base = application["base"]
        return base.get("useStandalone", False), base.get("keepConnection", False)

    def shots(self, name):
        if not (folder := os.environ.get("BT_SCREENSHOTS")):
            return
        for size in ((770, 509), (900, 800)):
            self.page.set_viewport_size(dict(width=size[0], height=size[1]))
            for theme in ("dark", "light"):
                self.page.emulate_media(color_scheme=theme)
                self.page.screenshot(path=str(Path(folder) / f"import-{name}-{size[0]}-{theme}.png"))
        self.page.set_viewport_size(dict(width=770, height=509))

    def test_folder_in_empty_workspace(self):
        self.change(self.ws, op="detach", id="main")
        self.enterContext(patch("projects.connections", return_value=[]))
        base = self.base("База без регистрации")
        page = self.page
        page.goto(self.url)
        page.locator("#projectAssistant").get_by_text("Импорт конфигурации и расширений").click()
        expect(page.locator("#wsApply")).to_be_disabled()
        page.evaluate("path => { window.oneCChooseFolder = async () => path; }", base["folder"])
        page.get_by_role("button", name="Выбрать папку файловой базы").click()
        expect(page.locator("#wsLabel")).to_have_value(base["name"])
        expect(self.field(BIND)).to_be_checked()
        self.field(WAY).select_option("ibcmd")
        self.shots("folder")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Тест")
        page.fill("#wsPassword", "secret")
        request, standalone = self.submit()
        self.assertTrue(standalone)
        self.assertEqual(request["base"]["folder"], base["folder"])
        self.assertEqual(self.saved(), (True, False))
        application, = self.ws.state["apps"]
        key = application["id"]
        self.assertEqual(self.ws.state["defaults"][application["owner"]], key)
        self.assertEqual(application["base"]["folder"], base["folder"])
        self.assertEqual(application["base"]["protectedPassword"], SECRET)
        self.assertEqual(self.ws.view()["bases"], [])
        with patch("client_auth.spawn") as spawn, patch("platform1c.available", return_value=True), \
                patch("debug_session.DebugSession") as session:
            session.return_value.start.return_value = ""
            for command in ("launch", "debug"):
                self.change(self.ws, op="run", command=command, id=key, debugSettings={})
                args, saved = spawn.call_args.args
                self.assertEqual(args[2:4], ["/F", base["folder"]])
                self.assertEqual("/Debug" in args, command == "debug")
                self.assertEqual(saved["user"], "Тест")

    def test_folder_error_in_english(self):
        self.change(self.ws, op="detach", id="main")
        self.enterContext(patch.dict(os.environ, ONEC_SYSTEM_LANGUAGE="en-US"))
        page = self.page
        page.goto(self.url)
        page.locator("#projectAssistant").get_by_text("Import configuration and extensions").click()
        expect(page.locator("#wsBaseFolder")).to_have_accessible_name("Select file infobase folder")
        page.fill("#wsBase", str(self.root))
        page.get_by_role("option", name="Select this folder").click()
        expect(page.locator("#wsError")).to_have_text(
            "No 1Cv8.1CD file in this folder. Select the file infobase folder.")
        expect(page.locator("#wsApply")).to_be_disabled()

    def test_folder_without_base_and_pasted_path(self):
        page = self.page
        self.window("Серверная")
        page.click("#wsReadExtensions")
        expect(page.locator("#wsAllExtensions")).to_be_visible()
        with patch("app.choose_path", return_value={"path": ""}) as picker:
            with page.expect_response("**/api/browse"):
                page.click("#wsBaseFolder")
            picker.assert_called_once_with("folder")
        expect(page.locator("#wsLabel")).to_have_value("Серверная")
        empty = self.folder / "Пустая"
        empty.mkdir()
        for folder in (empty, self.root):
            with patch("app.choose_path", return_value={"path": str(folder)}):
                page.click("#wsBaseFolder")
                expect(page.locator("#wsBase")).to_have_value(str(folder))
                expect(page.locator("#wsError")).to_contain_text("1Cv8.1CD")
            expect(page.locator("#wsAllExtensions")).to_have_count(0)
            expect(page.locator("#wsApply")).to_be_disabled()
            expect(page.locator("#wsReadExtensions")).to_be_disabled()
        self.assertEqual(self.ws.state["apps"], [])
        self.shots("missing-file")
        # The path is also a prefix of a listed base. Enter must use the exact folder.
        base = self.base("Файл")
        page.fill("#wsBase", base["folder"])
        page.press("#wsBase", "Enter")
        expect(page.locator("#wsLabel")).to_have_value(base["name"])
        expect(page.locator("#wsError")).to_be_empty()
        expect(self.field(WAY)).to_have_value("designer")
        page.click("#wsReadExtensions")
        expect(page.locator("#wsAllExtensions")).to_be_visible()
        self.assertFalse(self.submit()[1])
        self.assertEqual(self.ws.state["apps"][0]["base"]["folder"], base["folder"])

    def test_picker_address_prefix(self):
        self.window("Серверная")
        page = self.page
        prefix = self.base("Файл")["folder"]
        page.fill("#wsBase", prefix)
        options = page.locator("#wsBaseOptions [role=option]")
        self.assertEqual(options.count(), 2)
        expect(options.last).to_contain_text("Файловая")
        self.shots("prefix")
        page.press("#wsBase", "ArrowDown")
        page.press("#wsBase", "Enter")
        expect(page.locator("#wsLabel")).to_have_value("Файловая")
        page.fill("#wsBase", prefix)
        options.first.click()
        expect(page.locator("#wsLabel")).to_have_value("Файл")

    def test_picker_saved_connection(self):
        self.ws.platform.versions = {"8.5.1": self.folder, "8.3.1": self.folder}
        base = self.base("Каталог", version="8.3.1", user="Тест", password="secret")
        base["name"] = "Учебная"
        self.enterContext(patch("projects.connections", return_value=[
            self.base("Вторая"), dict(kind="file", name=base["name"], folder=base["folder"], version=base["version"]),
        ]))
        self.change(self.ws, op="bind", owner="main", base=base)
        self.window("Вторая")
        page = self.page
        path = base["folder"]
        paths = [path + os.sep, f' \r\n"{path}"\n ', str(Path(path) / "1Cv8.1CD")]
        if os.name == "nt":
            paths.extend([path.swapcase(), path.replace("\\", "/") + "/"])
        for value in paths:
            with self.subTest(value=value):
                page.fill("#wsBase", value)
                page.press("#wsBase", "Enter")
                expect(page.locator("#wsLabel")).to_have_value("Учебная")
                expect(page.locator("#wsVersion")).to_have_value("8.3.1")
                expect(page.locator("#wsUser")).to_have_value("Тест")
                expect(page.locator("#wsKeepPassword")).to_be_checked()
        self.choose("Вторая")
        page.evaluate("path => { window.oneCChooseFolder = async () => path; }", path)
        page.click("#wsBaseFolder")
        expect(page.locator("#wsLabel")).to_have_value("Учебная")
        expect(page.locator("#wsKeepPassword")).to_be_checked()

    def test_picker_pasted_folder_and_file(self):
        self.window("Вторая")
        for name, file in (("Новая база", False), ("Из файла", True)):
            with self.subTest(name=name):
                path = self.base(name)["folder"]
                value = str(Path(path) / "1Cv8.1CD") if file else f'\r\n  "{path}" \n'
                self.page.fill("#wsBase", value)
                self.page.press("#wsBase", "Enter")
                expect(self.page.locator("#wsBase")).to_have_value(f"{name} · {path}")
                expect(self.page.locator("#wsApply")).to_be_enabled()

    @unittest.skipUnless(os.name == "nt", "Windows UNC path")
    def test_picker_unc(self):
        self.window("Вторая")
        path = r"\\server\share\Новая база"
        with patch("projects.file_base_exists") as check:
            self.page.fill("#wsBase", f'"{path}\\1Cv8.1CD"')
            self.page.press("#wsBase", "Enter")
            expect(self.page.locator("#wsBase")).to_have_value(f"Новая база · {path}")
            check.assert_called_once_with(Path(path), existing_only=True)

    def test_picker_browse_once(self):
        self.window("Вторая")
        page = self.page
        page.evaluate("() => { window.oneCChooseFolder = () => new Promise(resolve => { window.pick = resolve; }); }")
        button = page.locator("#wsBaseFolder")
        button.click()
        self.assertTrue(button.is_disabled())
        page.evaluate("() => window.pick('')")
        expect(button).to_be_enabled()
        expect(page.locator("#wsLabel")).to_have_value("Вторая")

    def test_file_base(self):
        for number, (way, work, keep, expected, hint) in enumerate((
            ("designer", None, False, (False, False), "Конфигуратор, "),
            ("designer", "ibcmd", True, (True, True), "Автономный сервер ibsrv, "),
            ("ibcmd", None, False, (True, False), "ibcmd, "),
            ("ibcmd", "designer", True, (False, True), "Агент Конфигуратора, "),
        )):
            with self.subTest(way=way, work=work, keep=keep):
                self.window("Файловая")
                expect(self.field(WAY)).to_be_visible()
                expect(self.page.locator("#wsUseStandalone")).to_have_count(0)
                expect(self.field(BIND)).to_be_checked()
                expect(self.field(KEEP)).not_to_be_checked()
                self.field(WAY).select_option(way)
                expect(self.field(WORK)).to_have_value(way)
                if work:
                    self.field(WORK).select_option(work)
                self.field(KEEP).set_checked(keep)
                expect(self.page.locator("#wsWorkHint")).to_contain_text(hint)
                self.page.fill("#wsLabel", f"Проект {number}")
                if not number:
                    self.shots("file-bound")
                expect(self.page.locator("#wsApply")).to_be_in_viewport(ratio=1)
                expect(self.page.locator("#wsCancel")).to_be_in_viewport(ratio=1)
                request, standalone = self.submit()
                self.assertEqual(standalone, way == "ibcmd")
                self.assertEqual((request["bind"], request["application"]),
                                 (True, dict(useStandalone=expected[0], keepConnection=expected[1])))
                self.assertEqual(self.saved(), expected)

    def test_server_base(self):
        self.window("Серверная")
        expect(self.field(WAY)).to_be_visible()
        expect(self.field(WAY)).to_have_value("designer")
        expect(self.field(WAY).locator("option[value=ibcmd]")).to_be_disabled()
        expect(self.page.locator("#wsEngineHint")).to_contain_text("только Конфигуратор")
        expect(self.field(WORK)).to_be_hidden()
        self.shots("server-bound")
        self.field(BIND).uncheck()
        self.shots("server-unbound")
        self.field(BIND).check()
        self.field(KEEP).check()
        expect(self.page.locator("#wsWorkHint")).to_contain_text("Агент Конфигуратора")
        self.assertFalse(self.submit()[1])
        self.assertEqual(self.saved(), (False, True))
        self.assertEqual(self.ws.state["apps"][-1]["base"]["kind"], "server")

    def test_login_retry_keeps_import_fields(self):
        import ibcmd_auth
        page = self.page
        self.window("Файловая")
        self.field(WAY).select_option("ibcmd")
        self.field(BIND).uncheck()
        page.fill("#wsLabel", "Демо")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Тест")
        page.fill("#wsPassword", "invalid")
        page.click("#wsReadExtensions")
        page.check("#wsAllExtensions")
        label = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        label.fill("Демо Плюс")
        with patch("project_setup.export", side_effect=ibcmd_auth.LoginError(1)):
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_be_visible()
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти")
        expect(self.field(WAY)).to_have_value("ibcmd")
        expect(self.field(BIND)).not_to_be_checked()
        expect(page.locator("#wsLabel")).to_have_value("Демо")
        expect(page.locator("#wsUser")).to_have_value("Тест")
        expect(page.locator("#wsPassword")).to_have_value("invalid")
        expect(label).to_have_value("Демо Плюс")
        page.fill("#wsPassword", "corrected")
        page.click("#wsReadExtensions")
        expect(label).to_have_value("Демо Плюс")
        expect(page.locator("#wsAllExtensions")).to_be_checked()
        self.submit()
        expect(page.locator("#wsPassword")).to_have_value("")
        self.assertNotIn("corrected", json.dumps(self.ws.state))

    def test_designer_retry_cancel_extension_list(self):
        from process_log import PlatformFailure
        page = self.page
        self.window("Файловая")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Демо")
        page.fill("#wsPassword", "invalid")
        error = PlatformFailure("Отказ", "Идентификация пользователя не выполнена")
        with patch("project_setup.export", side_effect=error):
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Отказ")
        expect(page.locator("#wsUser")).to_have_value("Демо")
        expect(page.locator("#wsPassword")).to_have_value("invalid")
        pending = []
        def hold(route):
            if "listExtensions" in (route.request.post_data or ""):
                pending.append(route)
            else:
                route.continue_()

        page.route("**/api/**", hold)
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")) as read:
            page.click("#wsReadExtensions")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")) as cancel:
            page.click("#wsCancel")
        self.assertEqual(cancel.value.post_data_json["requestId"], read.value.post_data_json["requestId"])
        pending[0].fulfill(json={"extensions": []})
        expect(page.locator("#wsDialog")).to_be_hidden()

    def test_process_export_details(self):
        page = self.page
        page.set_viewport_size(dict(width=1210, height=820))
        page.goto(self.url)
        wait_for_ide(page)
        now = page.evaluate("Date.now()/1000")
        first = dict(title="Основная конфигурация · Проверка версии в базе", started=now-433, ended=now-420,
                     command="1cv8 DESIGNER /GetConfigGenerationID", state="done", engine="designer", threads=1, code=0)
        step = dict(title="Выгрузка конфигурации", started=now-420, state="running", exporting=True, files=123,
                    command="1cv8 DESIGNER /DumpConfigToFiles", engine="designer", threads=1)
        run = dict(title="Импорт · Демо", started=now-433, done=0, total=3, steps=[first, step], stopToken="sample")
        job = dict(chainId="demo", state="running", message="Импорт", process=run)
        page.route("**/api/progress*", lambda route: route.fulfill(json=job))

        def refresh():
            page.evaluate("value => projects.progress(value, true)", job)

        def shots(state):
            if folder := os.environ.get("PROCESS_SCREENSHOTS"):
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    page.locator("#processes").screenshot(path=Path(folder) / f"{theme}-{state}.png")

        refresh()
        row = page.locator('[data-chain="demo"].processChain .chainSelect')
        expect(row).to_contain_text("один поток")
        expect(row).to_contain_text("Выгружено файлов: 123")
        expect(row.locator("time")).to_have_count(2)
        step.update(files=56000, previousFiles=125000)
        refresh()
        expect(row).to_contain_text("56 000")
        expect(row).to_contain_text("Осталось примерно 69 000 файлов")
        self.assertNotIn("%", row.inner_text())
        row.click()
        expect(page.locator("#processSteps")).to_contain_text("/GetConfigGenerationID")
        expect(page.locator("#processSteps")).to_contain_text("0:13")
        shots("processes")
        step.update(state="done", ended=now-3, code=0)
        run["steps"].append(dict(title="Подключение проектов", started=now-3, ended=now, state="done"))
        job.update(state="done")
        run.update(ended=now, done=3, platformMs=430000, ideMs=3000)
        refresh()
        expect(row).to_contain_text("1С 7:10 · IDE 0:03")
        shots("finished")

    def test_without_binding(self):
        self.window("Файловая")
        self.page.click("#wsConnection summary")
        self.page.fill("#wsUser", "Тест")
        self.page.fill("#wsPassword", "secret")
        hint = self.page.locator("#wsLoginHint")
        expect(hint).to_contain_text("зашифрован")
        self.field(BIND).uncheck()
        expect(hint).to_contain_text("не сохранится")
        expect(self.page.locator("#wsPassword")).to_have_value("secret")
        for label in (WORK, KEEP):
            expect(self.field(label)).to_be_hidden()
        expect(self.page.locator("#wsWorkHint")).to_contain_text("без приложения")
        self.page.click("#wsConnection summary")
        self.shots("file-unbound")
        request, _ = self.submit()
        self.assertFalse(request["bind"])
        self.assertNotIn("application", request)
        self.assertEqual(len(self.ws.state["projects"]), 2)
        self.assertEqual(self.ws.state["apps"], [])
        self.assertNotIn(SECRET, json.dumps(self.ws.state))

    def test_only_extensions(self):
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"], base=self.base("Вторая"))
        before = self.ws.state["apps"][0]["base"]
        self.window("Файловая")
        self.field(WAY).select_option("ibcmd")
        self.page.uncheck("#wsImportConfiguration")
        for label in (BIND, WORK, KEEP):
            expect(self.field(label)).to_be_hidden()
        expect(self.page.locator("#wsWorkHint")).to_be_hidden()
        self.page.click("#wsReadExtensions")
        self.page.check("#wsAllExtensions")
        request, standalone = self.submit()
        self.assertTrue(standalone)
        self.assertFalse(request["bind"])
        self.assertNotIn("application", request)
        configuration, extension = self.ws.state["projects"]
        self.assertEqual(extension["owner"], configuration["id"])
        self.assertEqual([a["base"] for a in self.ws.state["apps"]], [before])

    def test_another_base_in_the_list(self):
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                    base=self.base("Вторая", useStandalone=True, keepConnection=True))
        self.window("Файловая")
        self.field(WORK).select_option("ibcmd")
        self.field(KEEP).check()
        self.choose("Серверная")
        expect(self.field(KEEP)).not_to_be_checked()
        expect(self.field(WAY)).to_have_value("designer")
        expect(self.field(WORK)).to_be_hidden()
        expect(self.page.locator("#wsWorkHint")).to_contain_text("Конфигуратор, ")
        # Режим привязанной базы предлагается и для импорта, и для работы.
        self.choose("Вторая")
        for label in (WAY, WORK):
            expect(self.field(label)).to_have_value("ibcmd")
        expect(self.field(KEEP)).to_be_checked()
        expect(self.field(WAY).locator("option[value=ibcmd]")).to_be_enabled()
        expect(self.page.locator("#wsEngineHint")).to_be_hidden()
        # Работа следует за способом импорта, пока её не выбрали отдельно.
        self.field(WAY).select_option("designer")
        expect(self.field(WORK)).to_have_value("designer")
        self.field(WORK).select_option("designer")
        self.field(WAY).select_option("ibcmd")
        expect(self.field(WORK)).to_have_value("designer")

    def test_saved_password(self):
        key = self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                          base=self.base("Файловая", user="Тест", password="secret"))["apps"][0]["id"]
        self.window("Файловая")
        self.field(WORK).select_option("ibcmd")
        request, _ = self.submit()
        self.assertEqual(request["base"]["passwordFrom"], key)
        self.assertNotIn("password", request["base"])
        self.assertEqual(self.saved(), (True, False))
        base = self.ws.state["apps"][-1]["base"]
        self.assertEqual((base["user"], base["protectedPassword"]), ("Тест", SECRET))

    def test_windows_login(self):
        def windows(route):
            if route.request.method != "GET":
                return route.continue_()
            response = route.fetch()
            route.fulfill(response=response, json=dict(response.json(), windowsAuthSupported=True))

        self.page.route("**/api/workspace?*", windows)
        self.window("Файловая")
        self.page.click("#wsConnection summary")
        self.page.check("#wsWindowsAuth")
        expect(self.page.locator("#wsUser")).to_be_hidden()
        self.page.click("#wsReadExtensions")
        expect(self.page.locator("#wsAllExtensions")).to_be_visible()
        # Автономный сервер не входит в базу под пользователем Windows.
        self.field(WORK).select_option("ibcmd")
        expect(self.page.locator("#wsWindowsAuth")).to_be_hidden()
        expect(self.page.locator("#wsUser")).to_be_visible()
        expect(self.page.locator("#wsWorkHint")).to_contain_text("Вход Windows")
        # Расширения прочитаны под другим пользователем.
        expect(self.page.locator("#wsAllExtensions")).to_have_count(0)
        self.field(BIND).uncheck()
        expect(self.page.locator("#wsWindowsAuth")).to_be_checked()
        expect(self.page.locator("#wsUser")).to_be_hidden()

        from ibcmd_auth import WindowsLoginError
        with patch("project_setup.export", side_effect=WindowsLoginError("Вход Windows не выполнен")):
            self.page.click("#wsApply")
            expect(self.page.locator("#wsError")).to_contain_text("Вход Windows не выполнен")
        expect(self.page.locator("#wsWindowsAuth")).to_be_checked()
        expect(self.page.locator("#wsUser")).to_be_hidden()

    def open_bases(self):
        self.ws.platform.versions = {"8.3.1": self.folder}
        self.page.set_viewport_size(dict(width=1220, height=790))
        self.page.goto(self.url)
        self.page.wait_for_function("!!panelDock.show")
        if not self.page.locator("#wsBases").is_visible():
            self.page.click("#applications")
        return self.page.locator("#wsBases button").first

    def item(self, name):
        return self.page.locator("#wsMenu").get_by_role("menuitem", name=name, exact=True)

    def empty_folder(self):
        folder = self.folder / "Файловая"
        (folder / "1Cv8.1CD").rename(self.folder / "saved")
        return folder

    def create_base(self, args, cwd, *options, **kwargs):
        db = Path(cwd) / "db"
        self.assertTrue(db.is_relative_to(self.ws.runtime))
        if args[1] == "CREATEINFOBASE":
            self.assertEqual(args[2], f'File="{db}";')
            self.assertNotIn("/AddInList", args)
        else:
            self.assertEqual(args[1:3], ["infobase", "create"])
            self.assertEqual(Path(args[3].removeprefix("--db-path=")), db)
        db.mkdir()
        (db / "1Cv8.1CD").write_bytes(b"new")
        (db / "log").touch()

    def test_empty_listed_base_and_first_update(self):
        folder = self.empty_folder()
        row = self.open_bases()
        page = self.page
        prompt = page.locator("#wsMissingBase")
        row.dblclick()
        expect(prompt).to_contain_text("В этой папке нет базы 1С")
        self.shots("empty")
        prompt.get_by_text("Отмена").click()
        expect(prompt).to_have_count(0)
        self.assertEqual(self.ws.state["apps"], [])
        page.set_viewport_size(dict(width=1220, height=790))
        row.drag_to(page.locator("#wsApps"))
        with patch("project_setup.run", self.create_base):
            prompt.get_by_text("Создать пустую базу").click()
            expect(page.locator("#processes")).to_have_attribute("data-state", "done")
        self.assertEqual(list(folder.iterdir()), [folder / "1Cv8.1CD"])
        self.assertEqual(self.ws.platform.progress["process"]["steps"][0]["command"], "1cv8 CREATEINFOBASE")
        expect(page.locator("#wsApps")).to_contain_text("Файловая")
        self.assertEqual(self.db.loads, [])
        index = self.db.index
        self.db.index = lambda name: index(name) if self.db.loads else "<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>"
        with page.expect_request(lambda r: r.method == "POST" and '"command":"update"' in (r.post_data or "")) as sent:
            if not page.locator("#wsUpdate").is_visible():
                page.click("#applications")
            page.click("#wsUpdate")
        self.assertEqual(sent.value.post_data_json["confirm"], self.ws.state["apps"][0]["id"])
        self.until(lambda: bool(self.db.loads) or self.ws.platform.progress["state"] == "error")
        job = self.finish(self.ws)
        self.assertEqual(job["state"], "done", job)
        self.assertIn("Configuration.xml", self.db.loads[0][1])

    def test_unavailable_and_nonempty_folders_keep_the_form_open(self):
        page = self.page
        self.open_bases()
        page.click("#wsAdd")
        page.fill("#wsBaseName", "Новая")
        for folder, error in ((self.folder / "Missing", "Папка недоступна"), (self.root, "Папка не пуста")):
            page.fill("#wsFolder", str(folder))
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text(error)
            expect(page.locator("#wsMissingBase")).to_have_count(0)
            expect(page.locator("#wsBaseName")).to_have_value("Новая")
        self.assertEqual(self.ws.state["apps"], [])

    def test_choose_another_folder(self):
        folder = self.empty_folder()
        page = self.page
        self.open_bases()
        page.click("#wsAdd")
        page.fill("#wsBaseName", "Новая")
        page.fill("#wsFolder", str(folder))
        page.fill("#wsUser", "Тест")
        page.fill("#wsPassword", "secret")
        page.click("#wsApply")
        expect(page.locator("#wsMissingBase")).to_contain_text("IDE не сохранит имя пользователя и пароль")
        other = str(self.folder / "Вторая")
        page.evaluate("path => { window.oneCChooseFolder = async () => path; }", other)
        page.locator("#wsMissingBase").get_by_text("Выбрать другую папку").click()
        expect(page.locator("#wsFolder")).to_have_value(other)
        expect(page.locator("#wsPassword")).to_have_value("")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(self.ws.state["apps"][0]["base"]["folder"], other)
        self.assertEqual(self.ws.view()["bases"][0]["folder"], str(folder))

    def test_stop_creation(self):
        folder = self.empty_folder()
        page = self.page
        self.open_bases()
        page.click("#wsAdd")
        page.fill("#wsBaseName", "Новая")
        page.fill("#wsFolder", str(folder))
        page.check("#wsUseStandalone")
        page.click("#wsApply")

        def slow(*args, **kwargs):
            self.create_base(*args)
            self.ws.platform.active.stopped.wait(15)

        with patch("project_setup.run", slow):
            page.locator("#wsMissingBase").get_by_text("Создать пустую базу").click()
            page.get_by_role("button", name="Остановить операцию · Создание базы").click()
            expect(page.locator("#processes")).to_have_attribute("data-state", "cancelled")
        self.assertIn("Создание остановлено. Привязка не изменилась.", self.ws.platform.progress["message"])
        self.assertNotIn("частично", self.ws.platform.progress["message"])
        self.assertFalse(list(folder.iterdir()))
        self.assertEqual(self.ws.state["apps"], [])

    def test_stop_creation_during_import(self):
        folder = self.empty_folder()
        self.window("Файловая")
        self.page.click("#wsApply")
        with patch("project_setup.run", side_effect=lambda *args: self.ws.platform.active.stopped.wait(15)):
            self.page.locator("#wsMissingBase").get_by_text("Создать пустую базу").click()
            self.page.get_by_role("button", name="Остановить операцию · Импорт").click()
            expect(self.page.locator("#processes")).to_have_attribute("data-state", "cancelled")
        self.assertIn("Создание остановлено", self.ws.platform.progress["message"])
        self.assertFalse(list(folder.iterdir()))
        self.assertEqual(self.ws.state["apps"], [])

    def test_choose_during_import(self):
        folder = self.empty_folder()
        self.window("Файловая")
        self.field(WORK).select_option("ibcmd")
        self.field(KEEP).check()
        self.page.fill("#wsLabel", "Копия")
        other = str(self.folder / "Вторая")
        self.page.evaluate("path => { window.oneCChooseFolder = async () => path; }", other)
        self.page.click("#wsApply")
        self.page.locator("#wsMissingBase").get_by_text("Выбрать другую папку").click()
        expect(self.page.locator("#wsLabel")).to_have_value("Копия")
        expect(self.field(KEEP)).to_be_checked()
        expect(self.field(WORK)).to_have_value("ibcmd")
        self.assertEqual(self.submit()[0]["base"]["folder"], other)
        self.assertEqual(self.ws.view()["bases"][0]["folder"], str(folder))

    def test_create_during_import(self):
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                    base=self.base("Файловая", user="Тест", password="secret"))
        folder = self.empty_folder()
        self.window("Файловая")
        self.field(WORK).select_option("ibcmd")
        self.assertTrue(self.page.is_checked("#wsKeepPassword"))
        self.page.click("#wsApply")
        prompt = self.page.locator("#wsMissingBase")
        expect(prompt).to_contain_text("ibcmd")
        expect(prompt).to_contain_text("IDE не сохранит имя пользователя и пароль")
        with patch("project_setup.run", self.create_base):
            prompt.get_by_text("Создать пустую базу").click()
            expect(self.page.locator("#wsDialog")).to_be_hidden()
            job = self.finish(self.ws)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["process"]["steps"][0]["command"], "ibcmd infobase create")
        self.assertEqual(self.saved(), (True, False))
        self.assertEqual(set(self.ways), {False})
        for base in [*self.read_bases, self.ws.state["apps"][-1]["base"]]:
            self.assertFalse({"user", "protectedPassword", "windowsAuth"}.intersection(base))
        self.assertEqual(self.ws.state["apps"][0]["base"]["protectedPassword"], SECRET)
        self.assertEqual((folder / "1Cv8.1CD").read_bytes(), b"new")

    def test_without_configuration(self):
        self.change(self.ws, op="detach", id="main")
        row = self.open_bases()
        row.press("Shift+F10")
        for title in ("Обновить", "Полное сравнение с базой", "Полное обновление из проекта", "Обновить расширение…"):
            expect(self.item(title)).to_be_disabled()
            expect(self.item(title)).to_contain_text("Выберите конфигурацию")
        with patch("client_auth.spawn") as spawn:
            with self.page.expect_response(lambda r: r.request.method == "POST" and "/api/workspace" in r.url):
                self.item("Запустить").click()
            self.assertEqual(spawn.call_args.args[1]["name"], "Файловая")
        row.press("ContextMenu")
        self.item("Загрузить информационную базу…").click()
        expect(self.page.locator("label:has(#wsConfirm)")).to_contain_text("Файловая")
        self.page.click("#wsCancel")
        row.click(button="right")
        self.item("Выгрузить конфигурацию/расширение в XML…").click()
        self.page.click("#wsReadExtensions")
        expect(self.page.locator("#wsExtensions")).to_contain_text(snapshots.ADDON)
        target = self.folder / "xml"
        self.page.fill("#wsTarget", str(target))
        self.page.click("#wsApply")
        expect(self.page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(self.finish(self.ws)["state"], "done")
        self.assertTrue((target / "Configuration.xml").is_file())
        self.assertEqual(self.ws.state["projects"], [])
        expect(self.page.locator("#processes")).to_have_attribute("data-state", "done")
        row.click(button="right")
        self.item("Импортировать конфигурацию/расширение в проект…").click()
        expect(self.field(BIND)).not_to_be_checked()
        self.assertFalse(self.submit()[0]["bind"])
        self.assertEqual(self.ws.state["apps"], [])

    def test_single_command(self):
        for ws in (self.workspace(), self.ws):
            before = ws.file.read_bytes()
            key = ws.view()["bases"][0]["listedId"]
            for command in ("extension", "update", "debug", "restore"):
                with self.assertRaises(ValueError):
                    self.change(ws, op="run", id=key, command=command)
            with patch("projects.connections", return_value=[]), self.assertRaisesRegex(ValueError, "Список баз"):
                self.change(ws, op="run", id=key, command="launch")
            with patch("client_auth.spawn") as spawn:
                self.change(ws, op="run", id=key, command="designer")
                self.assertEqual(spawn.call_args.args[0][1], "DESIGNER")
            for command in ("check", "integrity", "cf", "backup", "restore"):
                path = self.folder / (command + (".cf" if command == "cf" else ".dt"))
                if command == "restore":
                    path.touch()
                self.change(ws, op="run", id=key, command=command, path=str(path), confirm=key, replace=True)
                job = self.finish(ws)
                self.assertEqual(job["state"], "done", job)
            self.assertEqual(ws.file.read_bytes(), before)
            self.assertEqual(ws.state["apps"], [])

    def test_bind_before_update(self):
        page = self.page
        row = self.open_bases()
        row.click(button="right")
        self.item("Обновить").click()
        expect(page.locator("#wsFields")).to_contain_text("Исходники")
        expect(page.locator("#wsFields")).to_contain_text("Файловая")
        expect(page.locator("#wsApply")).to_have_text("Привязать и продолжить")
        page.click("#wsCancel")
        self.assertEqual(self.ws.state["apps"], [])
        page.locator("#wsBases button").last.click(button="right")
        self.item("Полное сравнение с базой").click()
        page.click("#wsApply")
        expect(page.locator("#wsStorage")).to_have_value("server")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(self.checks, [])
        row.click(button="right")
        self.item("Полное обновление из проекта").click()
        page.click("#wsApply")
        expect(page.locator("#wsFields")).to_contain_text('В базе "Файловая"')
        expect(page.locator("#wsApply")).to_have_text("Обновить полностью")
        snapshots.write(self.db.trees[""], snapshots.MODULE, snapshots.REMOTE)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(self.finish(self.ws)["state"], "review")
        self.assertEqual(self.db.loads, [])
        self.assertEqual(self.ws.platform.review.update.app["id"], self.ws.state["apps"][-1]["id"])

    def test_extension_and_unavailable_version(self):
        page = self.page
        self.change(self.ws, op="project", kind="extension", path=str(self.addon), owner="main")
        with patch("projects.connections", return_value=[self.base("Другая", version="8.5"),
                                                        self.base("Файловая", version="8.3")]):
            first = self.open_bases()
            first.click(button="right")
            self.item("Обновить").click()
            page.click("#wsApply")
            expect(page.locator("#wsVersion")).to_have_value("8.5")
            page.click("#wsCancel")
            self.assertEqual(self.ws.state["apps"], [])
            page.locator("#wsBases button").last.click(button="right")
            self.item("Обновить расширение…").click()
            page.click("#wsApply")
            expect(page.locator("#wsSyncTarget")).to_have_value(self.ws.state["projects"][-1]["id"])
            page.click("#wsCancel")
            self.assertEqual(len(self.ws.state["apps"]), 1)
            self.assertEqual(self.db.loads, [])

    def test_drop_and_bound_menu(self):
        page = self.page
        self.change(self.ws, op="bind", owner="main", base=dict(
            kind="server", server="LOCALHOST", ref="DEMO", user="Тест", name="Другая подпись", password="private"))
        row = self.open_bases()
        server = page.locator("#wsBases button").last
        server.click(button="right")
        with patch("client_auth.spawn") as spawn:
            with page.expect_response(lambda r: r.request.method == "POST" and "/api/workspace" in r.url):
                self.item("Запустить Конфигуратор").click()
            self.assertEqual(spawn.call_args.args[1]["protectedPassword"], SECRET)
        for output in (page.content(), str(self.ws.view()), str(self.ws.events.read(0))):
            self.assertNotIn(SECRET, output)
        row.hover()
        page.mouse.down()
        page.locator("#wsApps").hover()
        expect(page.locator("#panelPreview")).to_have_attribute("data-label", "Привязать базу")
        page.keyboard.press("Escape")
        page.mouse.up()
        expect(page.locator("#panelPreview")).to_be_hidden()
        self.assertEqual(len(self.ws.state["apps"]), 1)
        row.hover()
        dragged = row.element_handle()
        page.mouse.down()
        target = page.locator("#wsApps").bounding_box()
        page.mouse.move(target["x"] + 20, target["y"] + 10)
        # A finished command paints the list again, and the dragged row is not in it any more.
        self.assertFalse(dragged.evaluate("""el => {
            $("wsSearch").dispatchEvent(new Event("input"));
            return el.isConnected;
        }"""))
        page.mouse.move(target["x"] + 25, target["y"] + 12)
        page.mouse.up()
        expect(page.locator("#wsApps")).to_contain_text("Файловая")
        page.click('[data-panel="processes"]')
        expect(page.locator("#wsApps")).to_be_hidden()
        server.drag_to(page.locator('[data-panel="wsPanel"]'))
        expect(page.locator("#wsApps")).to_be_visible()
        expect(page.locator("#status")).to_contain_text("уже привязана")
        # The next poll still contains the completed Configurator launch.
        page.evaluate("value => projects.progress(value)", self.ws.platform.chain())
        self.assertEqual(page.text_content("#status"), "База уже привязана к проекту.")
        self.assertEqual(len(self.ws.state["apps"]), 2)
        expect(page.locator("#wsDialog")).to_be_hidden()

    def test_late_command_status(self):
        page = self.page
        # The launch and all polls must see the same history, including background polls.
        job = dict(state="idle", message="")
        page.route("**/api/progress*", lambda route: route.fulfill(json=job))
        row = self.open_bases()
        message = "Команда запуска передана платформе"

        def reply(route):
            page.evaluate('status("Проект подключён")')
            job.update(chainId=chain, state="done", message=message + "\n" + chain)
            if chain == "poll":
                page.evaluate("value => projects.progress(value)", dict(job, message=message))
            route.fulfill(json=job)

        page.route("**/api/workspace", reply)
        for chain in ("launch", "poll"):
            row.click(button="right")
            self.item("Запустить Конфигуратор").click()
            expect(page.locator("#wsProgress")).to_have_attribute("title", message + "\n" + chain)
            self.assertEqual(page.text_content("#status"), "Проект подключён")
            page.evaluate("async () => projects.progress(await api('progress'))")
            self.assertEqual(page.text_content("#status"), "Проект подключён")
        job.update(chainId="next")
        page.evaluate("value => projects.progress(value)", job)
        self.assertEqual(page.text_content("#status"), message)
        job.update(state="error")
        page.evaluate("value => projects.progress(value)", job)
        self.assertTrue(page.locator("#status").evaluate("el => el.classList.contains('error')"))

    def test_export_window(self):
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"], base=self.base("Файловая"))
        self.page.goto(self.url)
        wait_for_ide(self.page)
        self.page.locator("#wsApps").get_by_text("Файловая", exact=True).click(button="right")
        self.page.get_by_role("menuitem", name="Выгрузить конфигурацию/расширение в XML…").click()
        expect(self.page.locator("#wsEngine")).to_be_visible()
        expect(self.page.locator("#wsBind, #wsWorkEngine, #wsKeepConnection, #wsWorkHint")).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
