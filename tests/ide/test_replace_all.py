"""Checked replacements in a snapshot of module search, with one undo per editor."""

import codecs
import time
import unittest
from unittest.mock import patch

import test_breakpoints
from test_module_panel import Browser, COMMON, MANAGER, descriptor, expect, open_module, write
from test_questions import supported
from test_tab_signs import connect
from app import save, revision
from bsl_service import search_code
from metadata import Dump
from storage import project_lock


class ReplaceAll(Browser):
    def search(self, page, query, text, whole=False):
        page.keyboard.press("ControlOrMeta+Shift+h")
        expect(page.locator("#replaceText")).to_be_focused()
        page.fill("#wsQuery", query)
        page.fill("#replaceText", text)
        page.set_checked("#searchWord", whole)
        page.click("#searchStart")
        expect(page.locator("#searchStop")).to_be_hidden(timeout=30000)
        expect(page.locator("#searchProgress")).to_contain_text("Проверено модулей")
        return page.locator("#wsHits .replaceRow")

    def apply(self, page, done, skipped=0):
        page.click("#replaceApply")
        page.click("dialog.question .yes")
        self.report(page, done, skipped)

    def report(self, page, done, skipped=0, undo=False):
        title = "Отмена замены" if undo else "Замена"
        expect(page.locator("#replaceReport summary")).to_have_text(
            f"{title} · Изменено модулей — {done} · Пропущено — {skipped}", timeout=90000)

    def test_preview_selection_word_and_bytes(self):
        file = self.root / COMMON
        before = codecs.BOM_UTF8 + "// 🍏 Метод МЕТОД методика\r\nМетод\n// конец\r\n".encode()
        file.write_bytes(before)
        with self.session() as page:
            page.keyboard.press("ControlOrMeta+Shift+f")
            expect(page.locator("#replaceText")).to_be_hidden()
            page.fill("#wsQuery", "метод")
            page.press("#wsQuery", "Enter")
            expect(page.locator("#wsHits button")).to_have_count(4)
            page.click("#toggleReplace")
            page.fill("#replaceText", "МетодНовый")
            boxes = page.locator("#wsHits summary input")
            expect(boxes).to_have_count(3)
            expect(page.locator("#wsHits ins")).to_have_text(["МетодНовый"] * 4)
            for box in boxes.all():
                box.uncheck()
                expect(page.locator("#replaceApply")).to_be_disabled()
                box.check()
                expect(page.locator("#replaceApply")).to_have_text("Заменить (4)")
            page.locator("#wsHits .replaceRow input").nth(1).uncheck()
            self.assertTrue(boxes.first.evaluate("b => b.indeterminate"))
            page.click("#replaceApply")
            expect(page.locator("#questionText")).to_contain_text("Совпадений — 3, модулей — 1, проектов — 1")
            page.keyboard.press("Escape")
            expect(page.locator("dialog.question")).to_have_count(0)
            self.assertEqual(file.read_bytes(), before)
            self.apply(page, 1)
            self.assertEqual(file.read_bytes(), codecs.BOM_UTF8 +
                             "// 🍏 МетодНовый МЕТОД МетодНовыйика\r\nМетодНовый\n// конец\r\n".encode())
            expect(page.locator("#searchStale")).to_be_visible()
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            self.assertEqual(file.read_bytes(), before)
            rows = self.search(page, "метод", "", whole=True)
            expect(rows).to_have_count(3)
            self.apply(page, 1)
            self.assertEqual(file.read_bytes(), codecs.BOM_UTF8 + "// 🍏   методика\r\n\n// конец\r\n".encode())

    def test_casefold_offsets_empty_and_changed_revision(self):
        file = self.root / COMMON
        before = "🍏 ßSSß\r\nß\r\n".encode()
        file.write_bytes(before)
        with self.session() as page:
            self.search(page, "ss", "")
            self.apply(page, 1)
            self.assertEqual(file.read_bytes(), "🍏 \r\n\r\n".encode())
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            self.assertEqual(file.read_bytes(), before)
            self.search(page, "ss", "замена")
            file.write_bytes(before + b"//")
            self.apply(page, 0, 1)
            expect(page.locator("#replaceReport")).to_contain_text(COMMON)
            expect(page.locator("#replaceUndo")).to_be_hidden()
            self.assertEqual(file.read_bytes(), before + b"//")

    def test_draft_editor_undo_and_later_edits(self):
        with self.session() as page:
            open_module(page, MANAGER)
            original = (self.root / MANAGER).read_bytes()
            draft = "// Черновик черновик"
            page.evaluate("s => active.model.setValue(s)", draft)
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.fill("#wsQuery", "ЭтоЦифра")
            page.click("#searchStart")
            expect(page.locator("#wsHits button")).to_have_count(1)
            page.click("#toggleReplace")
            expect(page.locator("#wsHits")).to_contain_text("Повторите поиск с заменой")
            expect(page.locator("#replaceApply")).to_be_disabled()
            self.search(page, "черновик", "Правка")
            expect(page.locator("#searchDraft")).to_contain_text("учитывает черновики")
            self.apply(page, 1)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// Правка Правка")
            self.assertEqual((self.root / MANAGER).read_bytes(), original)
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            page.wait_for_function("s => active.model.getValue() === s", arg=draft)
            self.search(page, "Черновик", "Итог")
            self.apply(page, 1)
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            self.assertEqual(page.evaluate("active.model.getValue()"), draft)
            self.search(page, "Черновик", "Итог")
            page.evaluate('active.model.setValue(active.model.getValue() + "!")')
            self.apply(page, 0, 1)
            self.assertEqual(page.evaluate("active.model.getValue()"), draft + "!")
            self.assertEqual((self.root / MANAGER).read_bytes(), original)

    def test_opened_after_search_and_undo_after_further_changes(self):
        write(self.root, COMMON, "// Сигнал")
        write(self.root, MANAGER, "// Сигнал")
        with self.session() as page:
            rows = self.search(page, "Сигнал", "Ответ")
            rows.locator('button[title*="ManagerModule"]').click()
            page.wait_for_function("p => active?.ready && active.path === p", arg=MANAGER)
            self.apply(page, 2)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// Ответ")
            self.assertEqual((self.root / MANAGER).read_text("utf-8-sig"), "// Сигнал")
            self.assertEqual((self.root / COMMON).read_text("utf-8-sig"), "// Ответ")
            page.evaluate('active.model.setValue("// Позже")')
            write(self.root, COMMON, "// Другая версия")
            page.click("#replaceUndo")
            self.report(page, 0, 2, undo=True)
            report = page.locator("#replaceReport")
            expect(report).to_contain_text(MANAGER + " — Текст в редакторе изменился")
            expect(report).to_contain_text(COMMON + " — Модуль изменён на диске")
            expect(page.locator("#replaceUndo")).to_be_visible()
            self.assertEqual(page.evaluate("active.model.getValue()"), "// Позже")
            self.assertEqual((self.root / COMMON).read_text("utf-8-sig"), "// Другая версия")

    def test_saved_draft_after_search(self):
        with self.session() as page:
            open_module(page, MANAGER)
            page.evaluate('active.model.setValue("// Черновик")')
            self.search(page, "Черновик", "Правка")
            page.evaluate("autosave()")
            self.assertFalse(page.evaluate("active.dirty"))
            self.apply(page, 1)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// Правка")
            self.assertEqual((self.root / MANAGER).read_text("utf-8-sig"), "// Черновик")

    def test_undo_after_saving_open_module(self):
        file = self.root / COMMON
        file.write_bytes(b"// Before\r\n// 2\n")
        with self.session() as page:
            open_module(page, COMMON)
            self.search(page, "Before", "After")
            self.apply(page, 1)
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+s")
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertEqual(file.read_bytes(), b"// After\r\n// 2\n")
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            self.assertEqual(page.evaluate("active.model.getLineContent(1)"), "// Before")
            self.assertTrue(page.evaluate("active.dirty"))
            self.assertEqual(file.read_bytes(), b"// After\r\n// 2\n")

    def test_missing_module_is_not_searched(self):
        (self.root / MANAGER).rename(self.folder / "moved.bsl")
        with self.session() as page:
            open_module(page, MANAGER)
            page.evaluate('active.model.setValue("// Черновик")')
            expect(self.search(page, "Черновик", "Правка")).to_have_count(0)
            expect(page.locator("#searchDraft")).to_contain_text("Новые модули не учтены")

    def test_retry_only_failed_undo_after_another_search(self):
        for path in (COMMON, MANAGER):
            write(self.root, path, "// Метка")
        with self.session() as page:
            self.search(page, "Метка", "Ответ")
            self.apply(page, 2)

            def refuse(route):
                if route.request.post_data_json["path"] == MANAGER:
                    route.fulfill(status=409, json={"error": "Проект занят"})
                else:
                    route.continue_()

            page.route("**/api/save", refuse)
            page.click("#replaceUndo")
            self.report(page, 1, 1, undo=True)
            expect(page.locator("#replaceReport")).to_contain_text(MANAGER + " — Проект занят")
            expect(page.locator("#replaceUndo")).to_be_visible()
            page.unroute("**/api/save", refuse)
            expect(self.search(page, "Ответ", "Ещё")).to_have_count(1)
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            expect(page.locator("#replaceUndo")).to_be_hidden()
            for path in (COMMON, MANAGER):
                self.assertEqual((self.root / path).read_text("utf-8-sig"), "// Метка")

    def test_escape_and_stop_between_modules(self):
        paths = (COMMON, MANAGER, "Batch.bsl")
        for path in paths:
            write(self.root, path, "// Метка")
        with self.session() as page:
            self.search(page, "Метка", "Ответ")
            unload = '() => !window.dispatchEvent(new Event("beforeunload", {cancelable: true}))'
            self.assertFalse(page.evaluate(unload))
            # Hold the second write, then the first undo, regardless of the order of the files.
            page.evaluate("""() => {
                const fetch = window.fetch;
                let writes = 0;
                window.fetch = async (...args) => {
                    if (args[0] === "/api/save" && [2, 3].includes(++writes))
                        await new Promise(resolve => window.resumeSave = resolve);
                    return fetch(...args);
                };
            }""")
            page.click("#replaceApply")
            page.click("dialog.question .yes")
            for undo in (False, True):
                if undo:
                    page.click("#replaceUndo")
                page.wait_for_function("!!window.resumeSave")
                progress = page.locator("dialog.question[open]")
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                expect(progress).to_be_visible()
                self.assertTrue(page.evaluate(unload))
                progress.get_by_text("Остановить").click()
                expect(progress.locator("button")).to_be_disabled()
                page.evaluate("() => { resumeSave(); delete window.resumeSave; }")
                self.report(page, 1 if undo else 2, 1, undo=undo)
                expect(page.locator("#replaceReport")).to_contain_text("Остановлено пользователем")
                self.assertFalse(page.evaluate(unload))
                self.assertEqual(sum((self.root / p).read_text("utf-8-sig") == "// Ответ" for p in paths),
                                 1 if undo else 2)
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            self.assertTrue(all((self.root / p).read_text("utf-8-sig") == "// Метка" for p in paths))

    def test_restored_background_tab_changes_in_the_editor(self):
        write(self.root, COMMON, "// Фоновый")
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, MANAGER)
            page.evaluate("flushTabs()")
            page.reload()
            page.wait_for_function("p => active?.ready && active.path === p", arg=MANAGER)
            self.assertTrue(page.evaluate("p => tabs.some(t => t.path === p && !t.ready)", COMMON))
            self.search(page, "Фоновый", "Новый")
            self.apply(page, 1)
            self.assertEqual(page.evaluate("p => tabs.find(t => t.path === p).model.getValue()", COMMON), "// Новый")
            self.assertEqual(page.evaluate("active.path"), MANAGER)
            self.assertEqual((self.root / COMMON).read_text("utf-8-sig"), "// Фоновый")

    def test_support_binary_busy_and_binding(self):
        write(self.root, "Ext/SessionModule.bin", "")
        hits = search_code(Dump(self.root.resolve()), "ЭтоЦифра", False, 10, panel=lambda *a, **kw: None, busy=True)
        self.assertEqual(hits["results"][0]["reason"], "Проект занят")
        supported(self.root)
        rules = self.root / "Ext/ParentConfigurations.bin"
        rules.write_bytes(rules.read_bytes().replace(b"{6,0,1,", b"{6,1,1,", 1))
        dump = Dump(self.root.resolve())
        for panel in (None, lambda *a, **kw: None):
            hit, = search_code(dump, "ЭтоЦифра", False, 10, panel=panel)["results"]
            self.assertEqual((hit["modulePath"], hit["readOnly"]), (MANAGER, True))
        with self.session() as page:
            self.search(page, "ЭтоЦифра", "Нет")
            expect(page.locator("#wsHits")).to_contain_text("правилами поддержки")
            expect(page.locator("#wsHits")).to_contain_text("Нет исходного текста")
            expect(page.locator("#wsHits input")).to_have_count(0)
            expect(page.locator("#replaceApply")).to_be_disabled()
            page.click("#toggleReplace")
            page.click("#ideSettings")
            page.click('[data-binding="replaceModules"]')
            page.keyboard.press("Shift+F6")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.keyboard.press("ControlOrMeta+Shift+h")
            expect(page.locator("#replaceText")).to_be_hidden()
            page.keyboard.press("Shift+F6")
            expect(page.locator("#replaceText")).to_be_focused()

    def test_another_writer_during_replace_and_undo(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonModule>ОбщегоНазначения</CommonModule>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/ОбщегоНазначения.xml", descriptor("CommonModule", "ОбщегоНазначения"))
        write(addon, COMMON, "// Метка")
        write(self.root, MANAGER, "// Метка")
        with self.session() as page:
            connect(page, addon, "extension", "Дополнение")
            open_module(page, MANAGER)
            self.search(page, "Метка", "Ответ")
            report = page.locator("#replaceReport")
            reason = " — Другая операция записывает файлы проекта. Повторите позже."
            # The IDE server runs in another process. The open module only goes through preview.
            with project_lock(self.root.resolve()):
                self.apply(page, 1, 1)
                expect(report).to_contain_text(MANAGER + reason)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// Метка")
            self.assertEqual((addon / COMMON).read_text("utf-8-sig"), "// Ответ")
            with project_lock(addon.resolve()):
                page.click("#replaceUndo")
                self.report(page, 0, 1, undo=True)
                expect(report).to_contain_text("Дополнение / " + COMMON + reason)
                self.assertEqual((addon / COMMON).read_text("utf-8-sig"), "// Ответ")
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            expect(page.locator("#replaceUndo")).to_be_hidden()
            self.assertEqual((addon / COMMON).read_text("utf-8-sig"), "// Метка")
            self.assertFalse((addon / ".metadata").exists())

    def test_projects_failure_in_the_middle_and_undo(self):
        addon, external = self.root / "addon", self.folder / "external"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonModule>ОбщегоНазначения</CommonModule>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/ОбщегоНазначения.xml", descriptor("CommonModule", "ОбщегоНазначения"))
        write(external, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        outer = "Обмен/Ext/ObjectModule.bsl"
        files = [self.root / COMMON, addon / COMMON, external / outer]
        for file in files:
            write(file.parent, file.name, "// Метка")
        with self.session() as page:
            extension = connect(page, addon, "extension", "Дополнение")
            processing = connect(page, external, "external", "Обмен")
            paths = [COMMON, extension + COMMON, processing + outer]
            self.search(page, "Метка", "Замена")
            requests = []

            def intercept(route):
                requests.append(route.request.post_data_json["path"])
                if len(requests) == 2:
                    route.fulfill(status=409, json={"error": "Отказ при записи"})
                else:
                    route.continue_()

            page.route("**/api/save", intercept)
            page.click("#replaceApply")
            expect(page.locator("#questionText")).to_contain_text("Совпадений — 3, модулей — 3, проектов — 3")
            page.click("dialog.question .yes")
            self.report(page, 2, 1)
            self.assertEqual(len(requests), 3)
            for name in ("src", "Дополнение", "Обмен", "Отказ при записи"):
                expect(page.locator("#replaceReport")).to_contain_text(name)
            for path, file in zip(paths, files):
                self.assertEqual(file.read_text("utf-8-sig"), "// Метка" if path == requests[1] else "// Замена")
            page.click("#replaceUndo")
            self.report(page, 2, undo=True)
            self.assertTrue(all(f.read_text("utf-8-sig") == "// Метка" for f in files))
            self.assertFalse(any((root / ".build").exists() for root in (self.root, external, addon)))

    def test_closed_module_breakpoint_and_diagnostics(self):
        write(self.root, COMMON, "Метка = 1;")
        with self.session() as page:
            open_module(page, COMMON)
            points = test_breakpoints.Breakpoints()
            points.point(page, 1)
            points.wait(page, lambda: points.stored(page), [[1, "", True]])
            points.close(page)
            page.evaluate("""() => {
                window.rechecked = [];
                const check = bslDiagnostics.filesChanged;
                bslDiagnostics.filesChanged = paths => { rechecked.push(...paths); return check(paths); };
            }""")
            self.search(page, "Метка", "Цена")
            self.apply(page, 1)
            page.wait_for_function("path => rechecked.includes(path)", arg=COMMON)

            def code():
                return page.request.get(page.url + "api/breakpoints").json()["points"][0]["code"]

            points.wait(page, code, "Цена = 1;")
            page.click("#replaceUndo")
            self.report(page, 1, undo=True)
            points.wait(page, code, "Метка = 1;")

    def test_atomic_failure(self):
        file = self.root / COMMON
        raw = file.read_bytes()
        with patch("creation.replace_checked", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                save(Dump(self.root.resolve()), dict(path=COMMON, revision=revision(raw), text="Строка"))
        self.assertEqual(file.read_bytes(), raw)
        self.assertFalse(list(file.parent.glob(".zcode-*")))

    def test_limit_then_whole_word_and_replace(self):
        common = "МаркерСтроки " * 1001
        write(self.root, COMMON, common)
        write(self.root, MANAGER, "// Маркер")
        with self.session() as page:
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.fill("#wsQuery", "Маркер")
            page.click("#searchStart")
            expect(page.locator("#searchProgress")).to_contain_text("Показаны первые 1000")
            expect(page.locator("#wsHits button")).to_have_count(1000)
            page.check("#searchWord")
            page.click("#searchStart")
            expect(page.locator("#wsHits button")).to_have_count(1)
            expect(page.locator("#wsHits button")).to_contain_text("// Маркер")
            page.click("#toggleReplace")
            page.fill("#replaceText", "Замена")
            expect(page.locator("#replaceApply")).to_have_text("Заменить (1)")
            self.apply(page, 1)
            self.assertEqual((self.root / MANAGER).read_text("utf-8-sig"), "// Замена")
            self.assertEqual((self.root / COMMON).read_text("utf-8-sig"), common)

    def test_limit_and_time(self):
        files = [self.root / f"Batch{i}.bsl" for i in range(200)]
        for file in files:
            write(file.parent, file.name, "Мишень " * 5)
        with self.session() as page:
            start = time.monotonic()
            self.search(page, "Мишень", "Мишень2")
            expect(page.locator("#replaceApply")).to_have_text("Заменить (1000)")
            preview = time.monotonic()
            self.apply(page, 200)
            print(f"1000/200 preview {preview - start:.2f}s, replace {time.monotonic() - preview:.2f}s")
            self.assertTrue(all(file.read_text("utf-8-sig") == "Мишень2 " * 5 for file in files))
            write(self.root, COMMON, "Ограничение " * 1002)
            self.search(page, "Ограничение", "")
            expect(page.locator("#searchProgress")).to_contain_text("Остальные не будут заменены")
            page.click("#replaceApply")
            expect(page.locator("#questionText")).to_contain_text("Показаны первые 1000 совпадений")
            page.click("dialog.question .yes")
            self.report(page, 1)
            self.assertEqual((self.root / COMMON).read_text("utf-8-sig"), " " * 1000 + "Ограничение " * 2)


if __name__ == "__main__":
    unittest.main()
