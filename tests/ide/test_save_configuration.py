"""Save the configuration or an extension of a base into a file from the menu of an application."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from test_mcp_modules import McpArea, PURPOSE
from check_forms import descriptor, expect, write
import database_dump
from process_log import PlatformFailure
from storage import project_data

VERSION = "8.3.27.2130"
COMMAND = "Сохранить конфигурацию в файл…"


class SaveConfiguration(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / "main"
        write(self.main, "Configuration.xml", descriptor("Configuration", "Основа"))
        self.attach("configuration", self.main, label="Учёт")
        self.addon = self.folder / "addon"
        write(self.addon, "Configuration.xml", descriptor("Configuration", "Прокат", properties=PURPOSE))
        self.attach("extension", self.addon, owner="main", label="Аренда")
        self.ws.platform.versions = {VERSION: self.folder}
        base = self.folder / "base"
        base.mkdir()
        (base / "1Cv8.1CD").touch()
        self.app = self.ws.change(dict(op="bind", revision=self.ws.state["revision"], owner="main", base=dict(
            kind="file", folder=str(base), name="TD307", version=VERSION)))["apps"][-1]["id"]
        self.calls, self.content = [], b"first"
        self.enterContext(patch("platform_execution.DesignerBatch.run", side_effect=self.run_batch))
        self.enterContext(patch("projects.list_extensions", return_value=["Прокат", "Склад"]))

    def run_batch(self, folder, base, common, title, flags, activity, event):
        self.calls.append(flags[2:])
        self.assertTrue(Path(flags[1]).is_relative_to(self.ws.runtime / "tmp"))
        Path(flags[1]).write_bytes(self.content or b"partial")
        if not self.content:
            activity.returned(1)
            raise PlatformFailure("Команда остановилась", "fixture")
        activity.returned(0)
        return [title]

    def finish(self):
        deadline = monotonic() + 15
        while self.ws.busy():
            self.assertLess(monotonic(), deadline)
            sleep(0.02)
        return self.ws.platform.progress

    def open(self, page):
        page.locator("#wsApps").get_by_text("TD307", exact=True).click(button="right")
        page.locator("#wsMenu").get_by_role("menuitem", name=COMMAND, exact=True).click()

    def start(self, page):
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        job = self.finish()
        page.wait_for_function("!projects.busy()")
        return job

    def test_file_name_is_visible(self):
        with self.page() as page:
            page.set_viewport_size(dict(width=900, height=850))
            self.open(page)
            target = page.locator("#wsTarget")
            for source, project, name in (("", self.main, "Учёт.cf"), ("Прокат", self.addon, "Аренда.cfe")):
                if source:
                    page.select_option("#wsSource", source)
                path = str(project_data(project, self.ws) / "bin" / name)
                expect(target).to_have_value(path)
                with self.subTest(name=name):
                    self.assertTrue(target.evaluate("e => e.scrollWidth > e.clientWidth && "
                                                    "e.scrollLeft + e.clientWidth >= e.scrollWidth - 1"))
                    expect(target).to_have_attribute("title", path)
            expect(page.locator(".wsSelectionBar #wsReadExtensions")).to_be_visible()
            other = project_data(self.main, self.ws) / "bin/Другой.cfe"
            target.fill(str(other))
            expect(target).to_have_attribute("title", str(other))
            page.select_option("#wsSource", "")
            expect(target).to_have_attribute("title", str(other.with_suffix(".cf")))
            self.assertTrue(target.evaluate("e => e.scrollLeft + e.clientWidth >= e.scrollWidth - 1"))

    def test_desktop_file_picker(self):
        with self.page() as page:
            self.open(page)
            target = page.locator("#wsTarget")
            default = str(project_data(self.main, self.ws) / "bin/Учёт.cf")
            expect(target).to_have_value(default)
            page.evaluate("""() => {
                window.requests = [];
                window.oneCChooseFile = async (mode, path) => {
                    requests.push([mode, path]);
                    return mode === "cf" ? "" : "Проверка.cfe";
                };
            }""")
            page.click('[data-browse="cf"]')
            expect(target).to_have_value(default)
            page.select_option("#wsSource", "Прокат")
            proposed = str(project_data(self.addon, self.ws) / "bin/Аренда.cfe")
            expect(target).to_have_value(proposed)
            page.click('[data-browse="cfe"]')
            expect(target).to_have_value("Проверка.cfe")
            self.assertEqual(page.evaluate("requests"), [["cf", default], ["cfe", proposed]])
            self.assertFalse(self.calls)

    def test_chosen_file_requires_confirmation(self):
        picked = self.folder / "Моя копия.cf"
        picked.write_bytes(b"old")
        with self.page() as page:
            self.open(page)
            target = page.locator("#wsTarget")
            button = page.locator('[data-browse="cf"]')
            page.evaluate("""() => {
                window.oneCChooseFile = () => new Promise(resolve => { window.chooseResult = resolve; });
            }""")
            button.click()
            expect(button).to_be_disabled()
            page.evaluate("file => chooseResult(file)", str(picked))
            expect(target).to_have_value(str(picked))
            expect(target).to_be_focused()
            page.click("#wsApply")
            expect(page.locator("#wsReplace")).to_be_visible()
            self.assertEqual(picked.read_bytes(), b"old")
            self.assertFalse(self.calls)
            page.check("#wsReplace")
            button.click()
            page.evaluate("() => chooseResult('')")
            expect(target).to_be_focused()
            expect(target).to_have_value(str(picked))
            expect(page.locator("#wsReplace")).to_be_checked()
            button.click()
            page.evaluate("file => chooseResult(file)", str(picked))
            expect(page.locator("#wsReplace")).not_to_be_checked()
            page.click("#wsApply")
            expect(page.locator("#wsReplace")).to_be_visible()
            page.check("#wsReplace")
            self.assertEqual(self.start(page)["state"], "done")
            self.assertEqual(picked.read_bytes(), b"first")

    def test_configuration_and_extensions(self):
        file = project_data(self.main, self.ws) / "bin/Учёт.cf"
        addon = project_data(self.addon, self.ws) / "bin/Аренда.cfe"
        self.assertFalse(file.parent.exists())
        with self.page() as page:
            target, error = page.locator("#wsTarget"), page.locator("#wsError")
            self.open(page)
            expect(target).to_have_value(str(file))
            self.assertEqual(self.start(page)["state"], "done")
            self.assertEqual(file.read_bytes(), b"first")
            expect(page.locator("#status")).to_contain_text(str(file))

            self.content = b"second"
            self.open(page)
            expect(target).to_have_value(str(file))
            page.click("#wsApply")
            expect(error).to_contain_text("Файл уже существует")
            self.assertEqual(file.read_bytes(), b"first")
            page.check("#wsReplace")
            self.assertEqual(self.start(page)["state"], "done")
            self.assertEqual(file.read_bytes(), b"second")

            self.open(page)
            page.select_option("#wsSource", "Прокат")
            expect(target).to_have_value(str(addon))
            self.assertEqual(self.start(page)["state"], "done")
            self.assertEqual(addon.read_bytes(), b"second")

            self.open(page)
            page.click("#wsReadExtensions")
            page.select_option("#wsSource", "Склад")
            expect(target).to_have_value(str(file.with_name("Склад.cfe")))
            page.fill("#wsTarget", str(self.folder / "нет" / "Склад.cfe"))
            page.click("#wsApply")
            expect(error).to_contain_text("Папка не найдена")
            other = self.folder / "Склад.cfe"
            page.fill("#wsTarget", str(other))
            self.assertEqual(self.start(page)["state"], "done")
            self.assertEqual(other.read_bytes(), b"second")
        self.assertEqual(self.calls, [[], [], ["-Extension", "Прокат"], ["-Extension", "Склад"]])

    def test_copy_to_another_disk_can_be_stopped(self):
        target = self.folder / "Диск" / "Готовый.cf"
        target.parent.mkdir()
        target.write_bytes(b"previous")
        copying, resume, original = Event(), Event(), database_dump.beside

        class Remote(type(target)):
            def stat(self, **options):
                info = super().stat(**options)
                return type(info)((*info[:2], info.st_dev + 1, *info[3:]))

        def slow(output, place, control):
            copying.set()
            self.assertTrue(resume.wait(10))
            return original(Remote(output), place, control)

        def save():
            copying.clear()
            resume.clear()
            self.ws.change(dict(op="run", revision=self.ws.state["revision"], id=self.app, command="cf",
                                path=str(target), replace=True))
            self.assertTrue(copying.wait(10))

        with patch.object(database_dump, "beside", slow), ThreadPoolExecutor(1) as pool:
            save()
            # Another request needs the lock of the workspace while the file is on its way.
            pool.submit(self.ws.stop_operation, self.ws.platform.active.token).result(5)
            resume.set()
            self.assertEqual(self.finish()["state"], "cancelled")
            self.assertEqual([p.name for p in target.parent.iterdir()], [target.name])
            self.assertEqual(target.read_bytes(), b"previous")
            save()
            resume.set()
            self.assertEqual(self.finish()["state"], "done")
        self.assertEqual([p.name for p in target.parent.iterdir()], [target.name])
        self.assertEqual(target.read_bytes(), b"first")

    def test_failure_keeps_the_previous_file(self):
        target = self.folder / "Готовый.cf"
        target.write_bytes(b"previous")

        def save(**body):
            self.ws.change(dict(op="run", revision=self.ws.state["revision"], id=self.app, command="cf",
                                path=str(target), **body))
            return self.finish()

        with self.assertRaisesRegex(ValueError, "Подтвердите замену"):
            save()
        with self.assertRaisesRegex(ValueError, "нужен файл .cfe"):
            save(extension="Прокат", replace=True)
        self.content = b""
        job = save(replace=True)
        self.assertEqual(job["state"], "error", job)
        self.assertIn("Команда остановилась", job["message"])
        self.assertEqual(target.read_bytes(), b"previous")
        with patch("base_sessions.diagnose", return_value=("База занята", ["Конфигуратор · Иванов"])):
            job = save(replace=True)
        self.assertEqual(job["sessions"], dict(name="TD307", rows=["Конфигуратор · Иванов"]))


if __name__ == "__main__":
    unittest.main()
