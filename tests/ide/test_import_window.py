"""The import window: how to read the base and how to work with it afterwards. 1C never starts."""

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import test_base_connection as connection
import test_snapshot_owner as snapshots
import app
import project_setup
import reader_processes
from check_forms import expect, sync_playwright
from clean_dump import wait_for_ide
from platform_execution import DesignerBatch
from process_log import PlatformFailure
from storage import root_key, temporary_directory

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

        def export(folder, base, *args, **options):
            self.ways.append(base.get("useStandalone", False))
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

    def test_export_window(self):
        self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"], base=self.base("Файловая"))
        self.page.goto(self.url)
        wait_for_ide(self.page)
        self.page.locator("#wsApps").get_by_text("Файловая", exact=True).click(button="right")
        self.page.get_by_role("menuitem", name="Выгрузить конфигурацию/расширение в XML…").click()
        expect(self.page.locator("#wsEngine")).to_be_visible()
        expect(self.page.locator("#wsBind, #wsWorkEngine, #wsKeepConnection, #wsWorkHint")).to_have_count(0)

    def reader(self):
        """1C that reads until the gate opens. It is a real process, so a forced end is visible."""
        gate, started, finished = self.folder / "gate", [], []
        self.addCleanup(gate.touch)
        wait = "import pathlib, sys, time\nwhile not pathlib.Path(sys.argv[1]).exists(): time.sleep(0.05)"

        def read(name):
            started.append(name)
            try:
                with temporary_directory() as tmp:
                    reader_processes.run_reader([sys.executable, "-I", "-c", wait, str(gate)], cwd=tmp)
            finally:
                finished.append(name)

        return gate, started, finished, read

    def force_end(self, button):
        button.click()
        question = self.page.locator("dialog.question")
        expect(question).to_contain_text("кеш")
        question.get_by_role("button", name="Завершить", exact=True).click()

    def test_stopped_list_of_extensions(self):
        gate, started, finished, wait = self.reader()

        def slow(platform, base):
            wait(base["name"])
            return [snapshots.ADDON]

        read, rows = self.page.locator("#wsReadExtensions"), self.page.locator("#wsExtensions")
        with patch("projects.list_extensions", slow):
            self.window("Файловая")
            read.click()
            self.until(lambda: started)
            expect(rows).to_contain_text("Получение списка расширений")
            self.page.evaluate("() => { const now = Date.now; Date.now = () => now() + 61000; }")
            expect(rows).to_contain_text("1С ещё работает")
            expect(read).to_have_text("Остановить")
            read.click()
            expect(read).to_have_text("Обновить список")
            expect(rows).to_contain_text("1С закончит чтение сама")
            # Ни список, ни импорт не запускают вторую 1С рядом с первой.
            self.page.click("#wsApply")
            expect(self.page.locator("#wsError")).to_contain_text("1С ещё заканчивает прошлый запрос")
            read.click()
            expect(rows).to_contain_text("1С ещё заканчивает прошлый запрос")
            self.assertEqual((started, finished), (["Файловая"], []))
            gate.touch()
            expect(self.page.locator("#wsAllExtensions")).to_be_visible()
            self.assertEqual(started, ["Файловая"] * 2)
            # После перезагрузки страницы зависшую 1С всё ещё можно завершить.
            gate.unlink()
            read.click()
            self.until(lambda: len(started) == 3)
            self.window("Файловая")
            read.click()
            expect(rows).to_contain_text("1С ещё заканчивает прошлый запрос")
            self.assertEqual(len(finished), 2)
            self.force_end(rows.get_by_role("button"))
            self.until(lambda: len(finished) == 3 and len(started) == 4)
            # Смена базы не завершает 1С, а другую базу можно читать сразу.
            self.choose("Вторая")
            read.click()
            self.until(lambda: started[4:] == ["Вторая"])
            self.assertEqual(len(finished), 3)
            gate.touch()
            expect(self.page.locator("#wsAllExtensions")).to_be_visible()

    def test_stopped_import(self):
        _, started, finished, wait = self.reader()
        with patch("project_setup.export", lambda folder, base, *args, **options: wait(base["name"])):
            self.window("Файловая")
            self.page.click("#wsApply")
            self.until(lambda: started)
            self.page.get_by_role("button", name="Остановить операцию").click()
            state = self.page.locator("#processState")
            expect(state).to_have_text("1С заканчивает чтение…")
            self.assertTrue(self.ws.busy())
            self.assertEqual(finished, [])
            self.force_end(self.page.get_by_role("button", name="Завершить 1С принудительно"))
            expect(state).to_have_text("Отменено")
            self.assertEqual(finished, ["Файловая"])
            self.assertIn("только читала базу", self.ws.platform.progress["message"])

    def test_one_reader_per_base(self):
        started, release = [], threading.Event()

        def stubborn(platform, base):
            """The first 1C is still running for a while after the stop."""
            started.append(base["name"])
            if len(started) == 1:
                release.wait(20)
            return []

        def ask(number, name):
            return self.change(self.ws, op="listExtensions", requestId=number, base=self.base(name, version=""))

        key = self.change(self.ws, op="bind", owner=self.ws.state["projects"][0]["id"],
                          base=self.base("Файловая"))["apps"][0]["id"]
        with patch("projects.list_extensions", stubborn):
            first = threading.Thread(target=ask, args=("1", "Файловая"))
            first.start()
            self.addCleanup(first.join)
            self.addCleanup(release.set)
            self.until(lambda: started)
            self.change(self.ws, op="cancelExtensionList", requestId="1")
            self.assertEqual(ask("2", "Файловая"), dict(finishing="1"))
            with self.assertRaisesRegex(ValueError, "ещё заканчивает"):
                self.change(self.ws, op="run", id=key, command="update", confirm=key)
            self.assertEqual(ask("3", "Вторая"), dict(extensions=[]))
            release.set()
            first.join(20)
            self.assertEqual(ask("4", "Файловая"), dict(extensions=[]))
        self.assertEqual(started, ["Файловая", "Вторая", "Файловая"])


class ReadCommands(unittest.TestCase):
    """Answers of 1C to commands that read the base."""

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.base = dict(kind="file", folder=str(self.folder), name="Тест")
        self.platform = Mock(**{"platform_folder.return_value": self.folder})
        self.code, self.answer = 1, ""
        self.timeouts = []

        def batch(args, timeout=None, **options):
            self.timeouts.append(timeout)
            if "/Out" in args:
                Path(args[args.index("/Out") + 1]).write_text(self.answer, "utf-8-sig")
                return subprocess.CompletedProcess(args, self.code, b"", b"")
            return subprocess.CompletedProcess(args, self.code, self.answer.encode(), b"")

        self.enterContext(patch("reader_processes.run_batch", batch))
        self.enterContext(patch("standalone.available", return_value=True))

    def failure(self, action, *args):
        with self.assertRaises(PlatformFailure) as caught:
            action(*args)
        self.assertIn(self.answer, str(caught.exception))
        return str(caught.exception)

    def test_damaged_cache(self):
        ways = ((project_setup.list_extensions, self.platform, self.base),
                (project_setup.export, self.folder, self.base, self.folder / "out"),
                (DesignerBatch().run, self.folder, self.base, [], "Выгрузка", ["/DumpCfg", "a.cf"], Mock(), Mock()))
        for self.answer in ("Ошибка формата потока", "Нарушена целостность структуры конфигурации"):
            for way in ways:
                with self.subTest(answer=self.answer, way=way[0].__name__):
                    message = self.failure(*way)
                    for text in ("только читает базу", "Возможно", "очистите кеш", "копию базы"):
                        self.assertIn(text, message)
        self.answer = "Неправильное имя или пароль пользователя"
        for way in ways:
            self.assertNotIn("кеш", self.failure(*way))

    def test_no_hint_for_writing_and_ibcmd(self):
        self.answer = "Ошибка формата потока"
        self.assertNotIn("только читает", self.failure(
            DesignerBatch().run, self.folder, self.base, [], "Загрузка", ["/LoadConfigFromFiles", "src"], Mock(), Mock()))
        # У ibcmd свой временный каталог данных, кеша базы на компьютере он не касается.
        self.assertNotIn("кеш", self.failure(
            project_setup.list_extensions, self.platform, dict(self.base, useStandalone=True)))

    def test_no_time_limit(self):
        self.code = 0
        for standalone, self.answer in ((False, "Дополнение\n"), (True, 'name: "Дополнение"\n')):
            with self.subTest(standalone=standalone):
                names = project_setup.list_extensions(self.platform, dict(self.base, useStandalone=standalone))
                self.assertEqual(names, ["Дополнение"])
        self.assertEqual(self.timeouts, [None, None])

    def test_reader_outlives_the_ide(self):
        started, done = self.folder / "started", self.folder / "done"
        child = ("import pathlib, sys, time\npathlib.Path(sys.argv[1]).touch()\ntime.sleep(3)\n"
                 "print('x' * 100000, flush=True)\npathlib.Path(sys.argv[2]).touch()")
        ide = """if True:
            import pathlib, sys, threading, time
            module, child, folder, started, done = sys.argv[1:]
            sys.path.insert(0, module)
            import reader_processes
            reader_processes.bind_reader_lifetime()
            command = [sys.executable, "-I", "-c", child, started, done]
            threading.Thread(target=reader_processes.run_reader, args=(command,), kwargs=dict(cwd=folder),
                             daemon=True).start()
            while not pathlib.Path(started).exists():
                time.sleep(0.02)
            reader_processes.stop_batches()
        """
        subprocess.run([sys.executable, "-c", ide, str(Path(project_setup.__file__).parent), child,
                        str(self.folder), str(started), str(done)], check=True, timeout=30)
        self.assertFalse(done.exists(), "The IDE waited for 1C")
        deadline = time.monotonic() + 20
        while not done.exists():
            self.assertLess(time.monotonic(), deadline, "1C ended together with the IDE")
            time.sleep(0.05)


if __name__ == "__main__":
    unittest.main()
