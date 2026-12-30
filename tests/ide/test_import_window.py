"""The import window: how to read the base and how to work with it afterwards. 1C never starts."""

import json
import os
import threading
import unittest
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from unittest.mock import patch

import test_base_connection as connection
import test_snapshot_owner as snapshots
import app
import ide_settings
from check_forms import expect, sync_playwright
from clean_dump import wait_for_ide
from platform_paths import program
from storage import root_key

WAY = "Использовать автономный сервер"
WORK = "После импорта взаимодействовать с базой, используя автономный сервер"
BIND, KEEP = "Начать разработку на этой информационной базе", "Держать соединение с базой (держит ОЗУ)"
AGENT = "Держать соединение с базой через агент Конфигуратора"
SECRET = "protected"


class ImportWindowFixture(unittest.TestCase):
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
        (self.folder / program("ibcmd")).touch(mode=0o755)
        self.playwright = self.enterContext(sync_playwright())
        self.start_ide()

    def start_ide(self):
        self.ide = self.enterContext(ExitStack())
        self.ws = self.workspace(self.outside, cleanup=self.ide.callback)
        self.ws.platform.versions = {"8.3.27.2490": self.folder}
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        # Let server_close finish /api/local-platform before removing the workspace used by PowerShell.
        server.daemon_threads = False
        self.ide.callback(server.server_close)
        server.workspace, server.writer = self.ws, self.ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        self.ws.start_guard()
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.ide.callback(thread.join)
        self.ide.callback(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        browser = self.playwright.chromium.launch()
        self.ide.callback(browser.close)
        self.page = browser.new_page(viewport={"width": 770, "height": 509})
        self.page.set_default_timeout(20000)
        errors = []
        self.page.on("pageerror", lambda exc: errors.append(str(exc)))
        self.addCleanup(lambda: self.assertEqual(errors, []))

    def field(self, label):
        return self.page.get_by_role("checkbox", name=label, exact=True, include_hidden=True)

    def choose(self, name):
        self.page.fill("#wsBase", name)
        self.page.press("#wsBase", "Enter")
        expect(self.page.locator("#wsLabel")).to_have_value(name)
        expect(self.page.locator("#wsReadExtensions")).to_be_enabled()
        # The window reads the extension list by itself as soon as the base is chosen.
        expect(self.page.locator("#wsReadExtensions")).to_have_text("Обновить список")

    def reread(self):
        """The button by hand: wait for the window's own reading, then read again."""
        button = self.page.locator("#wsReadExtensions")
        expect(button).to_have_text("Обновить список")
        with self.page.expect_request(lambda r: "listExtensions" in (r.post_data or "")):
            button.click()
        expect(button).to_have_text("Обновить список")

    def hold_extension_response(self, routes):
        """Hold the first answer of the extension list until the test releases it."""
        def route(r):
            if not routes and "listExtensions" in (r.request.post_data or ""):
                routes.append(r)
            else:
                r.continue_()
        self.page.route("**/api/workspace", route)

    def window(self, name):
        self.page.goto(self.url)
        wait_for_ide(self.page)
        self.open_import(name)

    def open_import(self, name):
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


class ImportWindow(ImportWindowFixture):
    def saved(self):
        """The base of the application that belongs to the last project."""
        application = self.ws.state["apps"][-1]
        self.assertEqual(application["owner"], self.ws.state["projects"][-1]["id"])
        base = application["base"]
        stored = json.loads(self.ws.file.read_bytes())["apps"][-1]
        self.assertEqual(stored["id"], application["id"])
        for key in ("useStandalone", "keepConnection"):
            self.assertEqual(stored["base"].get(key), base.get(key))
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
        expect(self.field(WAY)).to_be_checked()
        self.field(WORK).check()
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
        expect(page.locator("#wsAllExtensions")).to_be_visible()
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
        expect(self.field(WAY)).to_be_checked()
        self.field(WAY).uncheck()
        expect(page.locator("#wsAllExtensions")).to_be_visible()
        self.reread()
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

    def test_fast_export(self):
        self.window("Файловая")
        self.page.click("#wsConnection summary")
        fast = self.field("Быстрая выгрузка конфигурации (ibcmd-rs)")
        self.field(WAY).uncheck()
        expect(fast).to_be_hidden()
        self.field(WAY).check()
        expect(fast).to_be_visible()
        expect(fast).not_to_be_checked()
        fast.check()
        request, _ = self.submit()
        self.assertTrue(request["base"]["fastExport"])
        self.assertTrue(self.read_bases[-1]["fastExport"])
        self.assertTrue(self.ws.state["apps"][-1]["base"]["fastExport"])
        self.ide.close()
        self.start_ide()
        self.window("Файловая")
        self.page.click("#wsConnection summary")
        expect(self.page.locator("#wsFastExport")).to_be_checked()
        self.choose("Вторая")
        expect(self.page.locator("#wsFastExport")).not_to_be_checked()

    def test_file_properties_without_saved_preference(self):
        base = self.base("Файловая", useStandalone=True)
        self.change(self.ws, op="bind", owner="main", base=base)
        page = self.page
        page.goto(self.url)
        wait_for_ide(page)
        connection.BaseConnection.properties(self, page, "Файловая")
        fast = page.locator("#wsFastExport")
        expect(fast).to_be_visible()
        expect(fast).not_to_be_checked()
        fast.check()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertIs(ide_settings.import_mode(self.ws, base)["fastExport"], True)
        connection.BaseConnection.properties(self, page, "Файловая")
        expect(fast).to_be_checked()
        fast.uncheck()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertIs(ide_settings.import_mode(self.ws, base)["fastExport"], False)
        self.assertIs(self.ws.state["apps"][0]["base"]["fastExport"], False)

    def test_export_after_restart(self):
        self.window("Файловая")
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        self.assertTrue(self.submit()[1])
        self.assertEqual(self.saved(), (False, False))
        self.window("Вторая")
        self.field(WAY).uncheck()
        self.field(WORK).check()
        self.assertFalse(self.submit()[1])
        self.assertEqual(self.saved(), (True, False))
        folder = str(self.folder / "Вторая")
        modes = ide_settings.stored(self.ws, "importModes")
        self.assertIs(modes[root_key(folder)], False)
        self.assertNotIn(folder, json.dumps(modes, ensure_ascii=False))

        # Restart both the workspace reader and Chromium with a fresh browser profile.
        self.ide.close()
        self.start_ide()
        self.window("Файловая")
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        self.choose("Вторая")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).to_be_checked()
        self.page.fill("#wsLabel", "Копия")
        self.assertFalse(self.submit()[1])

    def check_and_cancel(self, label):
        with self.page.expect_response(lambda r: r.url.endswith("/api/import-mode")
                                       and r.request.post_data_json.get("keepConnection")) as saved:
            self.field(label).check()
        self.assertTrue(saved.value.ok)
        saved.value.finished()
        self.page.click("#wsCancel")

    def test_work_choices_survive_cancel_and_restart(self):
        self.window("Файловая")
        self.field(WAY).uncheck()
        self.field(WORK).check()
        self.check_and_cancel(KEEP)
        self.open_import("Серверная")
        self.check_and_cancel(AGENT)
        self.assertEqual(self.ws.state["apps"], [])
        self.ide.close()
        self.start_ide()
        self.window("Файловая")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).to_be_checked()
        expect(self.field(KEEP)).to_be_checked()
        self.choose("Серверная")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.field(AGENT)).to_be_checked()
        self.choose("Вторая")
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.field(AGENT)).not_to_be_checked()

    def test_server_work_choices_survive_cancel_and_restart(self):
        self.window("Серверная")
        self.field(WORK).check()
        self.check_and_cancel(KEEP)
        self.ide.close()
        self.start_ide()
        self.window("Серверная")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).to_be_checked()
        expect(self.field(KEEP)).to_be_checked()
        self.choose("Вторая")
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.field(AGENT)).not_to_be_checked()

    def test_file_application_overrides_older_import_choices(self):
        self.window("Файловая")
        self.field(WAY).uncheck()
        self.field(WORK).check()
        self.field(KEEP).check()
        self.submit()
        application = self.ws.state["apps"][-1]
        base = self.base("Файловая", useStandalone=False, keepConnection=False)
        base["name"] = "Другое название"
        self.change(self.ws, op="bind", id=application["id"], owner=application["owner"], base=base)
        self.window("Файловая")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.field(AGENT)).not_to_be_checked()

    def test_turn_off_holding_in_properties_then_import_in_same_session(self):
        self.change(self.ws, op="bind", owner="main", base=self.base("Файловая", keepConnection=True))
        page = self.page
        page.set_viewport_size(dict(width=1280, height=900))
        self.window("Файловая")
        self.field(AGENT).uncheck()
        self.check_and_cancel(AGENT)
        connection.BaseConnection.properties(self, page, "Файловая")
        expect(page.locator("#wsKeepConnection")).to_be_checked()
        page.uncheck("#wsKeepConnection")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertFalse(self.ws.state["apps"][0]["base"].get("keepConnection"))
        self.open_import("Файловая")
        expect(self.field(AGENT)).to_be_visible()
        expect(self.field(AGENT)).not_to_be_checked()

    def test_direct_project_has_its_own_export_choice(self):
        direct = self.workspace()
        folder = str(self.folder / "Вторая")
        ide_settings.import_mode(direct, dict(folder=folder, useStandalone=False))
        self.assertEqual(ide_settings.import_mode(direct, dict(folder=folder + os.sep)), {"useStandalone": False})
        self.assertEqual(ide_settings.import_mode(self.ws, dict(folder=folder)), {"useStandalone": True})
        with self.assertRaises(ValueError):
            ide_settings.import_mode(direct, dict(folder=folder, useStandalone="false"))
        for key in ("workStandalone", "keepConnection"):
            with self.assertRaises(ValueError):
                ide_settings.import_mode(direct, {"folder": folder, key: 1})

    def test_export_choice_read_error(self):
        self.window("Файловая")
        page = self.page
        message = "Не удалось прочитать настройки"
        page.route("**/api/import-mode*", lambda route: route.fulfill(status=500, json={"error": message}), times=1)
        page.fill("#wsBase", "Вторая")
        page.press("#wsBase", "Enter")
        expect(page.locator("#wsError")).to_have_text(message)
        for button in ("#wsReadExtensions", "#wsApply"):
            expect(page.locator(button)).to_be_disabled()
        self.choose("Файловая")
        expect(page.locator("#wsError")).to_be_empty()
        expect(self.field(WAY)).to_be_checked()

    def test_file_base(self):
        for number, (way, work, keep) in enumerate(product((False, True), repeat=3)):
            with self.subTest(way=way, work=work, keep=keep):
                self.window("Файловая")
                expect(self.field(BIND)).to_be_checked()
                self.field(WAY).set_checked(way)
                self.field(WORK).set_checked(work)
                hold = self.field(KEEP if work else AGENT)
                expect(hold).to_be_visible()
                hold.set_checked(keep)
                expect(self.page.locator("#wsWorkHint")).to_have_count(0)
                expect(self.page.locator("#wsAllExtensions")).to_be_visible()
                with patch("projects.list_extensions", return_value=[]) as read:
                    self.reread()
                    expect(self.page.locator("#wsExtensions")).to_have_text("Расширений нет")
                    read.assert_called_once()
                    self.assertEqual(read.call_args.args[1].get("useStandalone", False), way)
                    expect(self.page.locator("#wsApply")).to_be_enabled()
                self.page.fill("#wsLabel", f"Проект {number}")
                expect(self.page.locator("#wsApply")).to_be_in_viewport(ratio=1)
                expect(self.page.locator("#wsCancel")).to_be_in_viewport(ratio=1)
                request, standalone = self.submit()
                self.assertEqual(standalone, way)
                self.assertTrue(request["bind"])
                self.assertEqual(request["application"], dict(useStandalone=work, keepConnection=keep))
                self.assertEqual(self.saved(), (work, keep))

    def restricted(self, reason):
        for label in (WAY, WORK):
            expect(self.field(label)).to_be_visible()
            expect(self.field(label)).not_to_be_checked()
            expect(self.field(label)).to_be_disabled()
            expect(self.field(label)).to_have_attribute("aria-describedby", "wsEngineHint")
        expect(self.page.locator("#wsEngineHint")).to_contain_text(reason)
        expect(self.field(AGENT)).to_be_visible()
        expect(self.field(AGENT)).to_be_enabled()

    def test_server_base(self):
        for number, (way, work, keep) in enumerate(product((False, True), repeat=3)):
            with self.subTest(way=way, work=work, keep=keep):
                self.window("Серверная")
                page = self.page
                for label in (WAY, WORK):
                    expect(self.field(label)).to_be_enabled()
                    if number == 0:
                        expect(self.field(label)).not_to_be_checked()
                self.field(WAY).set_checked(way)
                self.field(WORK).set_checked(not work)
                self.field(AGENT if work else KEEP).set_checked(keep)
                self.field(WORK).set_checked(work)
                hold = self.field(KEEP if work else AGENT)
                expect(hold).to_be_visible()
                self.assertEqual(hold.is_checked(), keep)
                if way or work:
                    expect(page.locator("#wsDbWarning")).to_be_visible()
                    if page.locator("#wsDbWindows").is_visible():
                        page.uncheck("#wsDbWindows")
                    page.fill("#wsDbUser", "Reader")
                    page.check("#wsDbIsolated")
                    page.click("#wsConnection summary")
                    page.fill("#wsUser", "Developer")
                else:
                    expect(page.locator("#wsDatabaseFields")).to_be_hidden()
                page.fill("#wsLabel", f"Серверная {number}")
                with patch("project_setup.server_generation", return_value="a" * 40):
                    request, _ = self.submit()
                self.assertEqual(request["base"]["directRead"], way)
                self.assertEqual(request["application"], dict(useStandalone=work, keepConnection=keep))
                self.assertEqual(self.saved(), (work, keep))
                self.assertEqual(self.ws.state["apps"][-1]["base"]["kind"], "server")

    def test_server_mode_read_failure(self):
        self.window("Файловая")
        page = self.page
        message = "Не удалось прочитать настройки"
        with patch.object(ide_settings, "import_mode", side_effect=ValueError(message)):
            page.fill("#wsBase", "Серверная")
            page.press("#wsBase", "Enter")
            expect(page.locator("#wsError")).to_have_text(message)
            for name in ("wsReadExtensions", "wsApply", "wsEngine", "wsWorkEngine"):
                expect(page.locator("#" + name)).to_be_disabled()
            expect(page.locator("#wsDatabaseFields")).to_be_hidden()
        self.choose("Файловая")
        self.choose("Серверная")
        expect(page.locator("#wsError")).to_be_empty()
        expect(self.field(WAY)).to_be_enabled()
        expect(self.field(WAY)).not_to_be_checked()

    def test_server_reader_version(self):
        self.ws.platform.versions["8.5.1.1000"] = self.folder
        self.window("Серверная")
        page = self.page
        page.click("#wsConnection summary")
        fast = page.locator("#wsFastExport")
        expect(fast).to_be_hidden()
        self.field(WAY).check()
        expect(fast).to_be_visible()
        expect(fast).not_to_be_checked()
        fast.check()
        page.select_option("#wsVersion", "8.5.1.1000")
        expect(fast).to_be_disabled()
        expect(fast).not_to_be_checked()
        expect(page.locator("#wsFastHint")).to_have_text("Доступна только для платформы 8.3.27")
        page.select_option("#wsVersion", "8.3.27.2490")
        expect(fast).to_be_enabled()
        expect(fast).to_be_checked()
        self.field(WAY).uncheck()
        expect(fast).to_be_hidden()

    def test_server_export_after_restart_without_binding(self):
        self.window("Серверная")
        self.field(BIND).uncheck()
        self.field(WAY).check()
        self.page.click("#wsConnection summary")
        expect(self.page.locator("#wsFastExport")).not_to_be_checked()
        self.page.check("#wsFastExport")
        self.choose("Файловая")
        expect(self.page.locator("#wsFastExport")).not_to_be_checked()
        self.assertFalse(self.ws.state["apps"])
        self.ide.close()
        self.start_ide()
        self.window("Серверная")
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.page.locator("#wsDbWarning")).to_be_visible()
        self.page.click("#wsConnection summary")
        expect(self.page.locator("#wsFastExport")).to_be_checked()
        for server, ref, expected in (("LOCALHOST", "DEMO", True), ("other", "demo", False),
                                      ("localhost", "other", False)):
            mode = ide_settings.import_mode(self.ws, dict(server=server, ref=ref))
            self.assertIs(mode["useStandalone"], expected)
            self.assertIs(mode.get("fastExport", False), expected)

    def test_database_fields(self):
        self.window("Серверная")
        page = self.page
        self.field(WAY).check()
        warning = page.locator("#wsDbWarning")
        expect(warning).to_be_visible()
        expect(warning).to_have_text("Экспериментальный режим, возможны сбои")
        expect(page.locator("#wsDbServer")).to_have_value("localhost")
        expect(page.locator("#wsDbName")).to_have_value("demo")
        expect(page.locator("#wsDbms")).to_have_value("MSSQLServer")
        expect(page.locator("#wsDbPassword")).to_have_attribute("type", "password")
        positions = page.evaluate("""() => [...document.querySelectorAll(
            'label:has(#wsEngine), #wsDatabaseFields > *')].filter(e => e.offsetHeight)
            .map(e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.bottom]; })""")
        self.assertGreaterEqual(len(positions), 8)
        for prior, current in zip(positions, positions[1:]):
            self.assertAlmostEqual(current[0] - positions[0][0], 24, delta=1)
            self.assertAlmostEqual(current[1] - prior[2], 8, delta=1)
        page.select_option("#wsDbms", "PostgreSQL")
        page.fill("#wsDbServer", "db:5432")
        page.fill("#wsDbName", "sample")
        page.fill("#wsDbUser", "Reader")
        page.fill("#wsDbPassword", "demo-db-secret")
        page.check("#wsDbIsolated")
        page.click("#wsConnection summary")
        expect(page.locator("#wsFastExport")).not_to_be_checked()
        page.fill("#wsUser", "Developer")
        with (patch("server_database.check_connection") as probe,
              patch("project_setup.server_generation", return_value="a" * 40) as gen):
            with patch("projects.list_extensions", return_value=["Проверено"]) as read:
                page.click("#wsCheckDatabase")
                expect(page.locator("#wsDatabaseStatus")).to_contain_text("Подключение установлено")
                expect(page.locator("#wsExtensions tbody label")).to_have_text(["Проверено"])
                read.assert_called_once()
            probe.assert_called_once_with(gen.call_args.args[1]["database"])
            self.assertEqual(gen.call_args.args[1]["database"]["protectedPassword"], SECRET)
            self.assertFalse(gen.call_args.args[1]["fastExport"])
            request, _ = self.submit()
        self.assertTrue(request["base"]["directRead"])
        self.assertFalse(request["base"]["fastExport"])
        saved = self.ws.state["apps"][-1]["base"]
        self.assertFalse(saved["fastExport"])
        self.assertEqual(saved["database"], dict(dbms="PostgreSQL", server="db:5432", name="sample",
                                                 user="Reader", isolated=True, protectedPassword=SECRET))
        for output in (self.ws.file.read_text("utf8"), str(self.ws.view()), str(self.ws.events.read(0))):
            self.assertNotIn("demo-db-secret", output)
        self.assertNotIn(SECRET, str(self.ws.view()))
        self.ide.close()
        self.start_ide()
        self.window("Серверная")
        page = self.page
        warning = page.locator("#wsDbWarning")
        expect(warning).to_be_visible()
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        expect(page.locator("#wsDbUser")).to_have_value("Reader")
        expect(page.locator("#wsKeepDbPassword")).to_be_checked()
        self.field(WAY).uncheck()
        expect(warning).to_be_hidden()
        self.choose("Файловая")
        expect(page.locator("#wsDatabaseFields")).to_be_hidden()
        self.ide.close()
        self.start_ide()
        self.window("Серверная")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.page.locator("#wsDatabaseFields")).to_be_hidden()

    def test_server_work(self):
        self.window("Серверная")
        page = self.page
        self.field(WORK).check()
        expect(page.locator("#wsDbWarning")).to_be_visible()
        expect(self.field(WAY)).not_to_be_checked()
        expect(page.locator("#wsDbDebug")).to_be_hidden()
        self.field(KEEP).check()
        expect(page.locator("#wsDbDebug")).to_be_visible()
        expect(page.locator("#wsDbDebug")).to_contain_text("тонкий клиент")
        self.field(KEEP).uncheck()
        expect(page.locator("#wsDbDebug")).to_be_hidden()
        if page.locator("#wsDbWindows").is_visible():
            page.uncheck("#wsDbWindows")
        page.fill("#wsDbUser", "Test")
        page.check("#wsDbIsolated")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Developer")
        expect(page.locator("#wsFastExport")).to_be_visible()
        expect(page.locator("#wsFastExport")).not_to_be_checked()
        page.check("#wsFastExport")
        # Choosing direct import and then changing one's mind must not reset the working mode.
        self.field(WAY).check()
        self.field(WAY).uncheck()
        expect(self.field(WORK)).to_be_checked()
        expect(page.locator("#wsDbWarning")).to_be_visible()
        request, way = self.submit()
        self.assertFalse(way)
        self.assertFalse(request["base"]["directRead"])
        self.assertTrue(request["base"]["fastExport"])
        self.assertEqual(self.saved(), (True, False))
        base = self.ws.state["apps"][-1]["base"]
        self.assertEqual((base["database"]["user"], base["user"]), ("Test", "Developer"))
        self.assertNotIn("directRead", base)
        self.assertIs(base["fastExport"], True)
        self.ide.close()
        self.start_ide()
        self.window("Серверная")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).to_be_checked()
        expect(self.page.locator("#wsDbIsolated")).to_be_checked()

    def test_database_properties(self):
        self.ws.platform.versions["8.5.1.1000"] = self.folder
        base = dict(kind="server", server="localhost:1541", ref="demo", name="Server")
        self.change(self.ws, op="bind", owner="main", base=base)
        page = self.page
        page.goto(self.url)
        wait_for_ide(page)
        def properties():
            connection.BaseConnection.properties(self, page, "Server")
        properties()
        expect(page.locator("#wsDbWarning")).to_be_hidden()
        fast = page.locator("#wsFastExport")
        expect(fast).to_be_hidden()
        page.check("#wsReadServer")
        expect(fast).to_be_visible()
        expect(fast).to_be_enabled()
        expect(fast).not_to_be_checked()
        fast.check()
        page.select_option("#wsVersion", "8.5.1.1000")
        expect(fast).to_be_visible()
        expect(fast).to_be_disabled()
        expect(fast).not_to_be_checked()
        expect(page.locator("#wsFastHint")).to_have_text("Доступна только для платформы 8.3.27")
        page.select_option("#wsVersion", "")
        expect(fast).to_be_enabled()
        expect(fast).to_be_checked()
        expect(page.locator("#wsFastHint")).to_be_hidden()
        fast.uncheck()
        expect(page.locator("#wsDbWarning")).to_have_text("Экспериментальный режим, возможны сбои")
        expect(page.locator("#wsDbWarning")).to_be_visible()
        expect(page.locator("#wsDbServer")).to_have_value("localhost")
        expect(page.locator("#wsDbTrust")).to_be_checked()
        page.uncheck("#wsDbTrust")
        if page.locator("#wsDbWindows").is_visible():
            page.uncheck("#wsDbWindows")
        page.fill("#wsDbUser", "Reader")
        page.fill("#wsDbPassword", "demo-db-secret")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertTrue(ide_settings.import_mode(self.ws, base)["useStandalone"])
        self.assertFalse(ide_settings.import_mode(self.ws, base).get("fastExport", False))
        properties()
        expect(fast).not_to_be_checked()
        expect(page.locator("#wsDbTrust")).not_to_be_checked()
        expect(page.locator("#wsKeepDbPassword")).to_be_checked()
        expect(page.locator("#wsDbPassword")).to_have_value("")
        page.check("#wsUseStandalone")
        page.uncheck("#wsReadServer")
        page.check("#wsKeepConnection")
        expect(page.locator("#wsDbDebug")).to_be_visible()
        page.uncheck("#wsKeepConnection")
        expect(page.locator("#wsDbWarning")).to_be_visible()
        expect(fast).to_be_visible()
        fast.check()
        page.fill("#wsUser", "Developer")
        page.check("#wsDbIsolated")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertFalse(ide_settings.import_mode(self.ws, base)["useStandalone"])
        self.assertTrue(ide_settings.import_mode(self.ws, base)["fastExport"])
        properties()
        expect(fast).to_be_checked()
        expect(page.locator("#wsReadServer")).not_to_be_checked()
        expect(page.locator("#wsUseStandalone")).to_be_checked()
        expect(page.locator("#wsDbIsolated")).to_be_checked()
        page.fill("#wsDbServer", "other")
        expect(page.locator("#wsDbIsolated")).not_to_be_checked()
        expect(page.locator("#wsKeepDbPassword")).to_be_hidden()
        expect(page.locator("#wsDbPassword")).to_be_enabled()

    def test_no_platform(self):
        self.ws.platform.versions = {}
        self.window("Файловая")
        self.restricted("Платформа 1С не установлена")

    def test_file_reader_version(self):
        self.ws.platform.versions["8.5.4.2145"] = self.folder
        self.window("Файловая")
        page = self.page
        page.click("#wsConnection summary")
        fast = page.locator("#wsFastExport")
        expect(fast).not_to_be_checked()
        fast.check()
        page.select_option("#wsVersion", "8.5.4.2145")
        expect(self.field(WAY)).to_be_checked()
        expect(fast).to_be_visible()
        expect(fast).not_to_be_checked()
        expect(fast).to_be_disabled()
        expect(page.locator("#wsFastHint")).to_have_text("Доступна только для платформы 8.3.27")
        page.select_option("#wsVersion", "8.3.27.2490")
        expect(fast).to_be_enabled()
        expect(fast).to_be_checked()
        expect(page.locator("#wsFastHint")).to_be_hidden()

    def test_platform_without_ibcmd(self):
        self.ws.platform.versions["8.3.1"] = self.outside
        self.ws.platform.versions["8.3.27.2500"] = self.outside
        self.window("Файловая")
        self.field(WORK).check()
        self.field(KEEP).check()
        self.page.click("#wsConnection summary")
        self.page.select_option("#wsVersion", "8.3.1")
        self.restricted("нет ibcmd")
        self.page.select_option("#wsVersion", "8.3.27.2500")
        expect(self.field(WAY)).to_be_enabled()
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).to_be_disabled()
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.page.locator("#wsEngineHint")).to_contain_text("нет ibcmd")
        fast = self.page.locator("#wsFastExport")
        expect(fast).to_be_enabled()
        expect(fast).not_to_be_checked()
        expect(self.page.locator("#wsApply")).to_be_disabled()
        expect(self.page.locator("#wsEngineHint")).to_contain_text("Включите быструю выгрузку")
        fast.check()
        expect(self.page.locator("#wsApply")).to_be_enabled()
        expect(self.field(AGENT)).to_be_checked()
        self.field(AGENT).uncheck()
        self.field(AGENT).check()
        self.page.select_option("#wsVersion", "8.3.27.2490")
        for label in (WAY, WORK, KEEP):
            expect(self.field(label)).to_be_checked()
        self.page.select_option("#wsVersion", "8.3.27.2500")
        self.assertTrue(self.submit()[1])
        self.assertEqual(self.saved(), (False, True))

    def test_server_without_ibcmd(self):
        self.ws.platform.versions["8.3.27.2500"] = self.outside
        self.window("Серверная")
        self.field(WAY).check()
        page = self.page
        page.click("#wsConnection summary")
        page.select_option("#wsVersion", "8.3.27.2500")
        expect(self.field(WORK)).to_be_disabled()
        expect(self.field(WAY)).to_be_checked()
        expect(page.locator("#wsFastExport")).to_be_enabled()
        expect(page.locator("#wsFastExport")).not_to_be_checked()
        expect(page.locator("#wsApply")).to_be_disabled()
        page.check("#wsFastExport")
        expect(page.locator("#wsApply")).to_be_enabled()
        page.keyboard.press("Escape")
        base = dict(kind="server", server="localhost", ref="demo", name="Server", version="8.3.27.2500")
        self.change(self.ws, op="bind", owner="main", base=base)
        page.goto(self.url)
        wait_for_ide(page)
        connection.BaseConnection.properties(self, page, "Server")
        page.check("#wsReadServer")
        expect(page.locator("#wsFastExport")).to_be_enabled()
        expect(page.locator("#wsFastExport")).not_to_be_checked()
        expect(page.locator("#wsUseStandalone")).to_be_disabled()
        page.select_option("#wsVersion", "8.3.27.2490")
        expect(page.locator("#wsUseStandalone")).to_be_enabled()
        page.check("#wsReadServer")
        page.check("#wsUseStandalone")
        page.fill("#wsUser", "Developer")
        if page.locator("#wsDbWindows").is_visible():
            page.uncheck("#wsDbWindows")
        page.fill("#wsDbUser", "Reader")
        page.check("#wsDbIsolated")
        page.select_option("#wsVersion", "8.3.27.2500")
        expect(page.locator("#wsReadServer")).to_be_enabled()
        expect(page.locator("#wsReadServer")).to_be_checked()
        expect(page.locator("#wsUseStandalone")).to_be_disabled()
        expect(page.locator("#wsUseStandalone")).to_be_checked()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        saved = self.ws.state["apps"][0]["base"]
        self.assertEqual(saved["version"], "8.3.27.2500")
        self.assertTrue(saved["directRead"])
        self.assertTrue(saved["useStandalone"])
        self.assertTrue(saved["database"]["isolated"])
        self.assertEqual(saved["database"]["user"], "Reader")

    def test_preserve_designer_agent(self):
        self.change(self.ws, op="bind", owner="main", base=self.base("Файловая", keepConnection=True))
        existing = self.ws.state["apps"][0]["base"].copy()
        self.window("Файловая")
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        expect(self.field(AGENT)).to_be_checked()
        self.field(AGENT).uncheck()
        request, _ = self.submit()
        self.assertFalse(request["application"]["keepConnection"])
        self.assertEqual(self.saved(), (False, False))
        self.assertEqual(self.ws.state["apps"][0]["base"], existing)
        self.assertTrue(existing["keepConnection"])

    def test_login_retry_keeps_import_fields(self):
        import ibcmd_auth
        page = self.page
        self.window("Файловая")
        self.field(WAY).check()
        self.field(BIND).uncheck()
        page.fill("#wsLabel", "Демо")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Тест")
        page.fill("#wsPassword", "invalid")
        self.reread()
        page.check("#wsAllExtensions")
        label = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        label.fill("Демо Плюс")
        with patch("project_setup.export", side_effect=ibcmd_auth.LoginError(1)):
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_be_visible()
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти")
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(BIND)).not_to_be_checked()
        expect(page.locator("#wsLabel")).to_have_value("Демо")
        expect(page.locator("#wsUser")).to_have_value("Тест")
        expect(page.locator("#wsPassword")).to_have_value("invalid")
        expect(label).to_have_value("Демо Плюс")
        page.fill("#wsPassword", "corrected")
        self.reread()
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

    def test_base_choice_reads_extensions_at_once(self):
        with patch("projects.list_extensions", return_value=[snapshots.ADDON]) as read:
            self.window("Файловая")
            expect(self.page.locator("#wsAllExtensions")).to_be_visible()
            read.assert_called_once()
            self.assertEqual(read.call_args.args[1]["folder"], self.base("Файловая")["folder"])

    def test_base_change_cancels_and_forgets_the_old_answer(self):
        page = self.page
        self.window("Файловая")
        held = []
        self.hold_extension_response(held)
        page.fill("#wsBase", "Вторая")
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")) as first:
            page.press("#wsBase", "Enter")
        expect(page.locator("#wsReadExtensions")).to_have_text("Остановить")
        expect(page.locator("#wsExtensions")).to_contain_text("Получение списка расширений")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")) as cancel:
            page.fill("#wsBase", "Файловая")
        self.assertEqual(cancel.value.post_data_json["requestId"], first.value.post_data_json["requestId"])
        page.press("#wsBase", "Enter")
        expect(page.locator("#wsLabel")).to_have_value("Файловая")
        expect(self.field(WAY)).to_be_enabled()
        expect(page.locator("#wsAllExtensions")).to_have_count(0)
        # The interrupted request answers later: the window shows only the answer of the new base.
        with page.expect_response(lambda r: "listExtensions" in (r.request.post_data or "")) as late:
            held[0].fulfill(json={"extensions": ["Поздний"]})
        late.value.finished()
        expect(page.locator("#wsExtensions")).to_contain_text(snapshots.ADDON)
        expect(page.locator("#wsExtensions")).not_to_contain_text("Поздний")

    def test_close_cancels_the_request(self):
        page = self.page
        self.window("Файловая")
        held = []
        self.hold_extension_response(held)
        page.fill("#wsBase", "Вторая")
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")) as read:
            page.press("#wsBase", "Enter")
        expect(page.locator("#wsReadExtensions")).to_have_text("Остановить")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")) as cancel:
            page.click("#wsCancel")
        self.assertEqual(cancel.value.post_data_json["requestId"], read.value.post_data_json["requestId"])
        expect(page.locator("#wsDialog")).to_be_hidden()
        with page.expect_response(lambda r: "listExtensions" in (r.request.post_data or "")) as late:
            held[0].fulfill(json={"extensions": [snapshots.ADDON]})
        late.value.finished()
        expect(page.locator("#wsAllExtensions")).to_have_count(0)
        self.assertEqual(self.ws.state["apps"], [])

    def test_import_stops_the_running_request(self):
        page = self.page
        self.window("Файловая")
        page.check("#wsAllExtensions")
        label = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        label.fill("Своё имя")
        held = []
        self.hold_extension_response(held)
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")) as read:
            page.click("#wsReadExtensions")
        expect(page.locator("#wsApply")).to_be_enabled()
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")) as cancel:
            page.click("#wsApply")
        self.assertEqual(cancel.value.post_data_json["requestId"], read.value.post_data_json["requestId"])
        # The import is sent only after the answer of the stopped reading, with what was marked.
        with page.expect_request(lambda r: "databaseImport" in (r.post_data or "")) as sent:
            held[0].fulfill(json={"extensions": [snapshots.ADDON]})
        expect(page.locator("#wsDialog")).to_be_hidden()
        job = self.finish(self.ws)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(sent.value.post_data_json["extensions"],
                         [{"name": snapshots.ADDON, "label": "Своё имя"}])
        self.assertEqual(self.ws.state["projects"][-1]["label"], "Своё имя")

    def pending_switch(self):
        """A is stopping and the import mode for B has already arrived."""
        self.window("Файловая")
        page = self.page
        held = []
        self.hold_extension_response(held)
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")):
            page.click("#wsReadExtensions")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")):
            page.fill("#wsBase", "Вторая")
        page.press("#wsBase", "Enter")
        expect(self.field(WAY)).to_be_enabled()
        expect(page.locator("#wsLabel")).to_have_value("Вторая")
        return held[0]

    def test_last_choice_while_stopping(self):
        old = self.pending_switch()
        page = self.page
        page.fill("#wsBase", "Серверная")
        page.press("#wsBase", "Enter")
        expect(self.field(WAY)).to_be_enabled()
        with patch("projects.list_extensions", return_value=["Третья"]) as read:
            expect(page.locator("#wsExtensions")).not_to_contain_text("Третья")
            old.fulfill(status=400, json={"error": "Поздняя ошибка"})
            expect(page.locator("#wsExtensions tbody label")).to_have_text(["Третья"])
            read.assert_called_once()
            self.assertEqual(read.call_args.args[1]["ref"], "demo")
            expect(page.locator("#wsError")).to_be_empty()

    def test_typing_while_stopping_withdraws_the_pending_choice(self):
        old = self.pending_switch()
        page = self.page
        with patch("projects.list_extensions", return_value=["Лишнее"]) as read:
            page.fill("#wsBase", "Серв")
            box = page.locator("#wsExtensions")
            expect(box).to_be_empty()
            expect(box).to_have_attribute("aria-busy", "true")
            old.fulfill(json={"extensions": ["Поздний"]})
            expect(box).to_have_attribute("aria-busy", "false")
            expect(box).to_be_empty()
            read.assert_not_called()

    def test_import_while_stopping_discards_pending_read(self):
        old = self.pending_switch()
        page = self.page
        with patch("projects.list_extensions", return_value=[]) as read:
            page.click("#wsApply")
            expect(page.locator("#wsApply")).to_be_disabled()
            with page.expect_request(lambda r: "databaseImport" in (r.post_data or "")) as sent:
                old.fulfill(json={"extensions": ["Поздний"]})
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(self.finish(self.ws)["state"], "done")
            self.assertEqual(sent.value.post_data_json["base"]["name"], "Вторая")
            read.assert_not_called()

    def test_failed_import_restores_the_table(self):
        self.window("Файловая")
        page = self.page
        page.check("#wsAllExtensions")
        label = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        label.fill("Сохранить")
        held = []
        self.hold_extension_response(held)
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")):
            page.click("#wsReadExtensions")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")):
            page.click("#wsApply")

        def reject_import(route):
            if "databaseImport" in (route.request.post_data or ""):
                route.fulfill(status=400, json={"error": "Отказ импорта"})
            else:
                route.continue_()

        page.route("**/api/workspace", reject_import)
        held[0].fulfill(json={"extensions": []})
        expect(page.locator("#wsError")).to_have_text("Отказ импорта")
        expect(page.locator("#wsAllExtensions")).to_be_checked()
        expect(label).to_have_value("Сохранить")
        expect(page.locator("#wsApply")).to_be_enabled()
        expect(page.locator("#wsExtensions")).to_have_attribute("aria-busy", "false")

    def test_check_cancelled_while_stopping_does_not_read_edited_fields(self):
        self.window("Серверная")
        page = self.page
        with patch("projects.list_extensions", return_value=["Прямое"]) as read:
            self.field(WAY).check()
            page.select_option("#wsDbms", "PostgreSQL")
            page.fill("#wsDbUser", "Reader")
            page.check("#wsDbIsolated")
            page.click("#wsConnection summary")
            page.fill("#wsUser", "Developer")
            page.fill("#wsDbPassword", "secret")
            page.press("#wsDbPassword", "Tab")
            expect(page.locator("#wsExtensions")).to_be_empty()
            read.assert_not_called()
            self.reread()
            page.check("#wsAllExtensions")
            held = []
            self.hold_extension_response(held)
            with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")):
                page.click("#wsReadExtensions")
            with patch("project_setup.check_database") as check:
                with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")):
                    page.click("#wsCheckDatabase")
                expect(page.locator("#wsApply")).to_be_disabled()
                page.fill("#wsDbName", "other")
                held[0].fulfill(json={"extensions": ["Поздний"]})
                expect(page.locator("#wsCheckDatabase")).to_be_enabled()
                expect(page.locator("#wsExtensions")).to_be_empty()
                check.assert_not_called()
                read.assert_called_once()
            page.check("#wsDbIsolated")
            self.reread()
            expect(page.locator("#wsExtensions tbody label")).to_have_text(["Прямое"])
            expect(page.locator("#wsAllExtensions")).not_to_be_checked()

    def test_refused_login_is_not_sent_through_the_cluster(self):
        from ibcmd_auth import LoginError

        self.window("Серверная")
        page = self.page
        self.field(WAY).check()
        page.select_option("#wsDbms", "PostgreSQL")
        page.fill("#wsDbUser", "Reader")
        page.check("#wsDbIsolated")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Developer")
        page.fill("#wsPassword", "invalid")
        with patch("projects.list_extensions", side_effect=LoginError(1)) as read:
            self.reread()
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти в базу")
            self.assertTrue(read.call_args.args[1]["directRead"])
            self.field(WAY).uncheck()
            expect(page.locator("#wsReadExtensions")).to_have_text("Обновить список")
            expect(page.locator("#wsExtensions")).to_be_empty()
            read.assert_called_once()
        page.fill("#wsPassword", "corrected")
        page.press("#wsPassword", "Tab")
        expect(page.locator("#wsAllExtensions")).to_be_visible()

    def test_successful_check_reads_after_an_error(self):
        self.window("Серверная")
        page = self.page
        self.field(WAY).check()
        page.select_option("#wsDbms", "PostgreSQL")
        page.fill("#wsDbUser", "Reader")
        with patch("projects.list_extensions", side_effect=ValueError("База не отключена")):
            self.reread()
            expect(page.locator("#wsError")).to_have_text("База не отключена")
        page.check("#wsDbIsolated")
        with patch("project_setup.check_database"):
            page.click("#wsCheckDatabase")
            expect(page.locator("#wsAllExtensions")).to_be_visible()

    def test_database_fields_keep_the_list_read_through_the_cluster(self):
        self.window("Серверная")
        page = self.page
        expect(page.locator("#wsAllExtensions")).to_be_visible()
        page.check("#wsAllExtensions")
        self.field(WORK).check()
        with patch("projects.list_extensions") as read, patch("project_setup.check_database"):
            page.select_option("#wsDbms", "PostgreSQL")
            page.fill("#wsDbName", "other")
            page.fill("#wsDbUser", "Reader")
            expect(page.locator("#wsAllExtensions")).to_be_checked()
            page.click("#wsCheckDatabase")
            expect(page.locator("#wsDatabaseStatus")).to_contain_text("Подключение установлено")
            expect(page.locator("#wsAllExtensions")).to_be_checked()
            read.assert_not_called()

    def test_password_refresh_keeps_marks_for_import(self):
        self.window("Файловая")
        page = self.page
        page.check("#wsAllExtensions")
        label = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        label.fill("Мой проект")
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Читатель")
        held = []
        self.hold_extension_response(held)
        page.fill("#wsPassword", "first")
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")):
            page.press("#wsPassword", "Tab")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")):
            page.click("#wsApply")
        with page.expect_request(lambda r: "databaseImport" in (r.post_data or "")) as sent:
            held[0].fulfill(json={"extensions": []})
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(self.finish(self.ws)["state"], "done")
        self.assertEqual(sent.value.post_data_json["extensions"],
                         [{"name": snapshots.ADDON, "label": "Мой проект"}])

    def test_marks_belong_to_the_base_and_only_to_current_extensions(self):
        self.window("Файловая")
        page = self.page
        page.check("#wsAllExtensions")
        label = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        label.fill("Мой проект")
        self.choose("Вторая")
        expect(page.locator("#wsAllExtensions")).not_to_be_checked()
        expect(label).to_have_value(snapshots.ADDON)
        self.choose("Файловая")
        expect(page.locator("#wsAllExtensions")).to_be_checked()
        expect(label).to_have_value("Мой проект")
        with patch("projects.list_extensions", return_value=[]):
            self.reread()
            expect(page.locator("#wsExtensions")).to_have_text("Расширений нет")
        self.reread()
        expect(page.locator("#wsAllExtensions")).not_to_be_checked()
        expect(label).to_have_value(snapshots.ADDON)

    def test_password_blur_and_button_start_one_read(self):
        self.window("Файловая")
        page = self.page
        page.click("#wsConnection summary")
        page.fill("#wsUser", "Читатель")
        page.fill("#wsPassword", "first")
        held = []
        self.hold_extension_response(held)
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")) as sent:
            page.click("#wsReadExtensions")
        self.assertEqual(sent.value.post_data_json["base"]["user"], "Читатель")
        expect(page.locator("#wsReadExtensions")).to_have_text("Остановить")
        held[0].fulfill(json={"extensions": ["Первый"]})
        expect(page.locator("#wsExtensions tbody label")).to_have_text(["Первый"])
        # A fast answer can arrive between pointerdown and click.
        page.fill("#wsPassword", "second")
        with patch("projects.list_extensions", return_value=["Второй"]) as read:
            button = page.locator("#wsReadExtensions")
            button.dispatch_event("pointerdown")
            page.locator("#wsPassword").blur()
            expect(page.locator("#wsExtensions tbody label")).to_have_text(["Второй"])
            button.dispatch_event("click")
            expect(button).to_have_text("Обновить список")
            read.assert_called_once()

    def test_failed_login_is_not_retried(self):
        from ibcmd_auth import LoginError

        page = self.page
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                    base=self.base("Вторая", user="Читатель", password="invalid"))
        self.window("Файловая")
        with patch("projects.list_extensions", side_effect=LoginError(1)) as read:
            self.choose("Вторая")
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти в базу")
            page.fill("#wsLabel", "Копия")
            self.field(BIND).uncheck()
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти в базу")
            self.field(WAY).uncheck()
            self.choose("Вторая")
            read.assert_called_once()
            self.assertEqual(read.call_args.args[1]["user"], "Читатель")
            self.assertEqual(read.call_args.args[1]["protectedPassword"], SECRET)
            self.reread()
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти в базу")
            self.assertEqual(read.call_count, 2)
        page.click("#wsConnection summary")
        page.uncheck("#wsKeepPassword")
        page.fill("#wsPassword", "corrected")
        page.press("#wsPassword", "Tab")
        expect(page.locator("#wsAllExtensions")).to_be_visible()
        with patch("projects.list_extensions", return_value=[]) as saved:
            self.choose("Вторая")
            expect(page.locator("#wsKeepPassword")).to_be_checked()
            saved.assert_not_called()

    def test_typing_a_login_starts_no_request(self):
        page = self.page
        self.window("Файловая")
        page.click("#wsConnection summary")
        with patch("projects.list_extensions", return_value=[]) as read:
            page.locator("#wsUser").press_sequentially("Администратор")
            page.press("#wsUser", "Tab")
            expect(page.locator("#wsExtensions")).to_be_empty()
            page.locator("#wsPassword").press_sequentially("secret")
            read.assert_not_called()
            # A finished change of the password is a choice: one attempt with the new pair.
            page.press("#wsPassword", "Tab")
            expect(page.locator("#wsExtensions")).to_have_text("Расширений нет")
            self.assertEqual(read.call_count, 1)
            self.assertEqual(read.call_args.args[1]["user"], "Администратор")
            page.press("#wsUser", "Tab")
            page.fill("#wsLabel", "Копия")
            self.assertEqual(read.call_count, 1)
            page.fill("#wsUser", "Оператор")
            page.press("#wsUser", "Tab")
            expect(page.locator("#wsExtensions")).to_be_empty()
            self.assertEqual(read.call_count, 1)
            read.return_value = ["Заказы"]
            self.reread()
            self.assertEqual(read.call_args.args[1]["user"], "Оператор")
            expect(page.locator("#wsExtensions tbody label")).to_have_text(["Заказы"])
            self.assertEqual(read.call_count, 2)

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

        # A new background operation must not separate the selected header from its steps.
        analyzer = dict(title="BSL Analyzer", started=now, done=0, total=1, steps=[])
        job["bslProcesses"] = [dict(chainId="bsl", bsl=True, state="running", message="Запуск", process=analyzer)]
        refresh()
        expect(page.locator('[data-chain="demo"] + #processDetails + [data-chain="bsl"]')).to_be_visible()
        expect(page.locator("#processSteps")).to_contain_text("Подключение проектов")
        page.emulate_media(reduced_motion="reduce")
        page.locator('[data-chain="bsl"] .chainSelect').click()
        expect(page.locator('[data-chain="bsl"] + #processDetails')).to_be_visible()
        expect(page.locator("#processSteps")).to_be_empty()
        self.assertEqual(page.locator("#processDetails").evaluate("el => el.getAnimations().length"), 0)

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
        for label in (WORK, AGENT):
            expect(self.field(label)).to_be_hidden()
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
        expect(self.field(WAY)).to_be_checked()
        self.page.uncheck("#wsImportConfiguration")
        for label in (BIND, WORK, AGENT):
            expect(self.field(label)).to_be_hidden()
        expect(self.page.locator("#wsLabel")).to_be_hidden()
        expect(self.page.locator("#wsAllExtensions")).to_be_visible()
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
        self.assertEqual(self.page.locator("#wsEngine").get_attribute("type"), "checkbox")
        expect(self.field(WAY)).to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        self.field(WORK).check()
        expect(self.field(KEEP)).not_to_be_checked()
        self.field(KEEP).check()
        self.field(WAY).uncheck()
        expect(self.field(WORK)).to_be_checked()
        self.choose("Серверная")
        expect(self.field(WAY)).to_be_enabled()
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.page.locator("#wsDatabaseFields")).to_be_hidden()
        expect(self.field(WORK)).to_be_enabled()
        expect(self.field(WORK)).not_to_be_checked()
        self.choose("Вторая")
        for label in (WAY, WORK, KEEP):
            expect(self.field(label)).to_be_checked()
        self.choose("Файловая")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).to_be_checked()
        expect(self.field(KEEP)).to_be_checked()
        self.field(WORK).uncheck()
        expect(self.field(AGENT)).to_be_checked()
        self.page.click("#wsCancel")
        self.window("Файловая")
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(WORK)).not_to_be_checked()
        self.field(WORK).check()
        expect(self.field(WAY)).not_to_be_checked()
        expect(self.field(KEEP)).to_be_checked()
        self.field(WORK).uncheck()
        self.submit()
        self.assertEqual(self.saved(), (False, True))

    def test_import_layout(self):
        page = self.page
        page.set_viewport_size(dict(width=1280, height=800))
        self.enterContext(patch("projects.connections", return_value=[
            dict(name="Прокат", kind="file", folder=str(Path(self.folder.anchor, "Demo", "Rental")), version=""),
        ]))
        self.enterContext(patch("projects.list_extensions", return_value=[]))
        self.window("Прокат")
        page.fill("#wsPath", str(Path(self.folder.anchor, "Demo", "Projects")))
        self.field(WORK).press("Space")
        self.field(KEEP).press("Space")
        summary = page.locator("#wsConnection summary")
        summary.press("Enter")
        page.fill("#wsUser", "admin")
        summary.press("Enter")
        expect(summary).to_contain_text("8.3.27.2490 · admin")
        summary.press("Enter")
        self.reread()
        expect(page.locator("#wsApply")).to_be_enabled()
        expect(page.locator("#wsError")).to_be_empty()
        extensions = page.locator("#wsExtensions")
        expect(extensions).to_have_text("Расширений нет")
        expect(extensions).to_be_visible()
        expect(extensions).to_have_attribute("aria-live", "polite")
        expect(extensions).to_have_attribute("aria-busy", "false")
        hint = page.locator("#wsLoginHint")
        help_button = page.locator("#wsPasswordHelp")
        expect(hint).to_be_hidden()
        help_button.hover()
        expect(hint).to_be_visible()
        page.mouse.move(0, 0)
        expect(hint).to_be_hidden()
        page.focus("#wsPassword")
        page.keyboard.press("Tab")
        expect(help_button).to_be_focused()
        expect(hint).to_be_visible()
        expect(help_button).to_have_accessible_description("Пароль будет зашифрован для текущего пользователя.")
        help_button.press("Tab")
        expect(hint).to_be_hidden()

        def rect(selector):
            return page.locator(selector).bounding_box()

        def space(first, second, expected=8):
            a, b = rect(first), rect(second)
            self.assertAlmostEqual(b["y"] - a["y"] - a["height"], expected, delta=0.5, msg=second)

        dialog = rect("#wsDialog")
        for selector in ("#wsTitle", ".wsDatabase > .wsField:first-child", "#wsBack"):
            self.assertAlmostEqual(rect(selector)["x"] - dialog["x"], 20, delta=1)
        for selector in ("#wsBaseFolder", "#wsCancel"):
            item = rect(selector)
            self.assertAlmostEqual(dialog["x"] + dialog["width"] - item["x"] - item["width"], 20, delta=1)
        for parent, child in (("#wsImportConfiguration", "#wsBind"), ("#wsBind", "#wsWorkEngine"),
                              ("#wsBind", "#wsKeepConnection")):
            self.assertEqual(rect(child)["x"] - rect(parent)["x"], 24)
        self.assertAlmostEqual(rect("#wsTitle")["y"] - dialog["y"], 20, delta=1)
        button = rect("#wsCancel")
        self.assertAlmostEqual(dialog["y"] + dialog["height"] - button["y"] - button["height"], 20, delta=1)
        self.assertEqual(rect("#wsUser")["y"], rect("#wsPassword")["y"])
        password = rect("#wsPassword")
        self.assertEqual(rect("#wsPasswordHelp")["x"] - password["x"] - password["width"], 8)
        space("#wsBase", "#wsPath")
        space("#wsPath", "label:has(#wsEngine)")
        space("#wsVersion", "label:has(#wsFastExport)")
        space("label:has(#wsFastExport)", "#wsUser")
        space("label:has(#wsWorkEngine)", "label:has(#wsKeepConnection)")
        space("#wsConnection", "label:has(#wsImportConfiguration)", 16)
        space("label:has(#wsKeepConnection)", ".wsDatabase .wsSelectionBar", 16)
        position = rect("#wsKeepConnection")
        for work, label, name in ((True, KEEP, "standalone"), (False, AGENT, "agent")):
            self.field(WORK).set_checked(work)
            expect(self.field(label)).to_be_checked()
            self.assertEqual(rect("#wsKeepConnection"), position)
            for selector in ("#wsDialog", "#wsFields"):
                self.assertTrue(page.locator(selector).evaluate(
                    "e => e.scrollHeight <= e.clientHeight && e.scrollWidth <= e.clientWidth"))
            page.evaluate("document.activeElement.blur()")
            page.mouse.move(0, 0)
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                if folder := os.environ.get("BT_IMPORT_SHOTS"):
                    page.locator("#wsDialog").screenshot(path=str(Path(folder) / f"{name}-{theme}.png"))
        page.set_viewport_size(dict(width=770, height=509))
        for selector in ("#wsDialog", "#wsFields"):
            self.assertTrue(page.locator(selector).evaluate("e => e.scrollWidth <= e.clientWidth"))
        for selector in ("#wsApply", "#wsCancel"):
            expect(page.locator(selector)).to_be_in_viewport(ratio=1)

    def test_login_error(self):
        page = self.page
        self.window("Файловая")
        self.field(WORK).check()
        self.field(KEEP).check()
        page.click("#wsConnection summary")
        for key, text in (("User", "Тест"), ("Password", "secret"), ("Label", "Копия")):
            page.fill("#ws" + key, text)
        expect(page.locator("#wsAllExtensions")).to_be_visible()
        with patch("projects.list_extensions", side_effect=ValueError("Не удалось войти в базу")):
            self.reread()
            expect(page.locator("#wsError")).to_contain_text("Не удалось войти")
        with patch("projects.ibcmd_auth.set_password", side_effect=ValueError("Ошибка входа в 1С")):
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Ошибка входа")
        expect(page.locator("#wsUser")).to_have_value("Тест")
        expect(page.locator("#wsPassword")).to_have_value("secret")
        expect(page.locator("#wsLabel")).to_have_value("Копия")
        for label in (WAY, WORK, KEEP):
            expect(self.field(label)).to_be_checked()

        self.ide.close()
        self.start_ide()
        self.window("Файловая")
        expect(self.field(WORK)).to_be_checked()
        expect(self.field(KEEP)).to_be_checked()
        expect(self.page.locator("#wsPassword")).to_have_value("")

    def test_saved_password(self):
        key = self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                          base=self.base("Файловая", user="Тест", password="secret"))["apps"][0]["id"]
        self.window("Файловая")
        self.field(WORK).check()
        request, _ = self.submit()
        self.assertEqual(request["base"]["passwordFrom"], key)
        self.assertNotIn("password", request["base"])
        self.assertEqual(self.saved(), (True, False))
        base = self.ws.state["apps"][-1]["base"]
        self.assertEqual((base["user"], base["protectedPassword"]), ("Тест", SECRET))

    def test_sql_server_defaults(self):
        self.simulate_windows()
        self.window("Серверная")
        page = self.page
        self.field(WAY).check()
        trust = page.locator("#wsDbTrust")
        expect(trust).to_be_checked()
        expect(page.locator("#wsDbWindows")).to_be_checked()
        expect(page.locator("#wsDbUser")).to_be_hidden()
        page.fill("#wsDbServer", "localhost.example")
        expect(trust).not_to_be_checked()
        trust.check()
        page.fill("#wsDbServer", "other")
        expect(trust).not_to_be_checked()
        page.fill("#wsDbServer", "localhost,1433")
        expect(trust).to_be_checked()
        page.select_option("#wsDbms", "PostgreSQL")
        expect(trust).to_be_hidden()
        expect(page.locator("#wsDbUser")).to_be_visible()

    def simulate_windows(self):
        def windows(route):
            if route.request.method != "GET":
                return route.continue_()
            response = route.fetch()
            route.fulfill(response=response, json=dict(response.json(), windowsAuthSupported=True))

        self.page.route("**/api/workspace?*", windows)

    def test_windows_login(self):
        self.simulate_windows()
        self.window("Файловая")
        self.page.click("#wsConnection summary")
        self.field(WAY).uncheck()
        expect(self.page.locator("#wsAllExtensions")).to_be_visible()

        def extensions(platform, base):
            return ["Домен"] if base.get("windowsAuth") else ["Локальный"]

        self.enterContext(patch("projects.list_extensions", extensions))
        self.page.check("#wsWindowsAuth")
        expect(self.page.locator("#wsUser")).to_be_hidden()
        expect(self.page.locator("#wsExtensions tbody label")).to_have_text(["Домен"])
        # The autonomous server does not log into the base as a Windows user.
        with self.page.expect_request(lambda r: "listExtensions" in (r.post_data or "")) as sent:
            self.field(WORK).check()
        expect(self.page.locator("#wsWindowsAuth")).to_be_hidden()
        expect(self.page.locator("#wsUser")).to_be_visible()
        # The extensions are read again, already without the Windows login.
        expect(self.page.locator("#wsExtensions tbody label")).to_have_text(["Локальный"])
        self.assertFalse(sent.value.post_data_json["base"].get("windowsAuth"))
        self.field(BIND).uncheck()
        expect(self.page.locator("#wsExtensions tbody label")).to_have_text(["Домен"])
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
            self.assertEqual(args[2], "File=db;")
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
        other = str(self.folder / "Вторая")
        ide_settings.import_mode(self.ws, {"folder": other, "useStandalone": False})
        self.window("Файловая")
        self.field(WORK).check()
        self.field(KEEP).check()
        self.page.fill("#wsLabel", "Копия")
        self.page.evaluate("path => { window.oneCChooseFolder = async () => path; }", other)
        self.page.click("#wsApply")
        with patch("projects.list_extensions", return_value=["Другая"]) as read:
            self.page.locator("#wsMissingBase").get_by_text("Выбрать другую папку").click()
            expect(self.page.locator("#wsExtensions tbody label")).to_have_text(["Другая"])
            read.assert_called_once()
            self.assertEqual(read.call_args.args[1]["folder"], other)
            self.assertEqual(read.call_args.args[1]["name"], "Вторая")
            self.assertFalse(read.call_args.args[1].get("useStandalone", False))
        expect(self.page.locator("#wsLabel")).to_have_value("Копия")
        expect(self.field(KEEP)).to_be_checked()
        expect(self.field(WORK)).to_be_checked()
        self.assertEqual(self.submit()[0]["base"]["folder"], other)
        self.assertEqual(self.ws.view()["bases"][0]["folder"], str(folder))

    def test_create_during_import(self):
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                    base=self.base("Файловая", user="Тест", password="secret"))
        folder = self.empty_folder()
        self.window("Файловая")
        self.field(WAY).uncheck()
        self.field(WORK).check()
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
        page = self.page
        expect(page.locator("#wsReadExtensions")).to_have_text("Получить список")
        page.uncheck("#wsImportConfiguration")
        page.click("#wsReadExtensions")
        page.check("#wsAllExtensions")
        path = page.locator("#wsExtensions tbody input:not([type=checkbox])")
        target = str(self.folder / "xml")
        path.fill(target)
        expect(page.locator("#wsApply")).to_be_enabled()
        held = []
        self.hold_extension_response(held)
        with page.expect_request(lambda r: "listExtensions" in (r.post_data or "")):
            page.click("#wsReadExtensions")
        with page.expect_request(lambda r: "cancelExtensionList" in (r.post_data or "")):
            page.select_option("#wsEngine", "ibcmd")
        expect(page.locator("#wsApply")).to_be_disabled()
        held[0].fulfill(json={"extensions": []})
        expect(page.locator("#wsAllExtensions")).to_be_checked()
        expect(path).to_have_value(target)
        expect(page.locator("#wsApply")).to_be_enabled()
        with patch("projects.list_extensions", side_effect=ValueError("Ошибка чтения")):
            self.reread()
            expect(page.locator("#wsError")).to_have_text("Ошибка чтения")
            expect(page.locator("#wsApply")).to_be_disabled()
        self.reread()
        expect(path).to_have_value(target)
        expect(page.locator("#wsAllExtensions")).to_be_checked()


if __name__ == "__main__":
    unittest.main()
