"""The docked module search and the Tab key while object hints are still loading."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, reader, sync_playwright, write
from clean_dump import wait_for_ide
from test_module_panel import Browser, COMMON, DOCUMENT, FORM, MANAGER, open_module
from test_git_tree import git, start
from test_questions import supported
from test_tab_signs import connect
from bsl_service import search_code
from metadata import Dump

# Holds the answers with members until release(), which returns when the page has handled them.
HOLD_MEMBERS = """() => {
    const members = metadataMembers, answers = [];
    let open;
    const gate = new Promise(resolve => open = resolve);
    window.metadataMembers = (...args) => {
        const answer = gate.then(() => members(...args));
        answers.push(answer);
        return answer;
    };
    window.release = async () => {
        open();
        await Promise.all(answers);
        await new Promise(resolve => setTimeout(resolve));
    };
}"""

# Lists of types and objects do not ask for members: hold the request to the search worker.
HOLD_OBJECTS = """() => {
    const post = Worker.prototype.postMessage, held = [];
    Worker.prototype.postMessage = function (message, ...rest) {
        if (message?.hint === undefined) return post.call(this, message, ...rest);
        held.push(() => post.call(this, message, ...rest));
    };
    window.release = () => held.splice(0).forEach(send => send());
}"""


def catalog(root, name, *attributes):
    children = "".join(f'<Attribute uuid="{uuid4()}"><Properties><Name>{key}</Name></Properties></Attribute>'
                       for key in attributes)
    write(root, f"Catalogs/{name}.xml", descriptor("Catalog", name, children))


class SearchTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        env = patch.dict(os.environ, ONEC_NO_LSP="1")
        env.start()
        self.addCleanup(env.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve() / "src"
        write(root, "Configuration.xml", descriptor(
            "Configuration", "Проверка", "<Catalog>Банки</Catalog><Catalog>Валюты</Catalog>"))
        catalog(root, "Банки", "Адрес")
        catalog(root, "Валюты", "Кратность", "Курс")
        server = reader(root)
        url = server.__enter__()
        self.addCleanup(server.__exit__, None, None, None)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.set_default_timeout(20000)
        self.page.goto(url)
        self.field = self.page.locator("#filter")
        self.hints = self.page.locator("#treeHints")
        self.choices = self.hints.locator("[role=option]")
        # The field is enabled from the first moment, long before the projects arrive.
        wait_for_ide(self.page)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def reload_and_hold(self):
        """Open the page again and hold the answer with the projects."""
        held = []
        self.page.route("**/api/workspace?*", held.append, times=1)
        with self.page.expect_request("**/api/workspace?*"):
            self.page.reload()
        self.assertEqual(len(held), 1)
        return held[0]

    def test_hints_requested_before_the_projects(self):
        answer = self.reload_and_hold()
        self.field.fill("Справочник.Валюты.")
        self.field.press("Control+Space")
        answer.continue_()
        expect(self.choices).to_have_text(["Реквизиты."])

    def test_tab_pressed_before_the_projects(self):
        answer = self.reload_and_hold()
        self.field.fill("Справочник.Валюты.")
        self.field.press("Control+Space")
        self.press_tab()
        expect(self.field).to_be_focused()
        answer.continue_()
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.")
        expect(self.choices).to_have_text(["Кратность", "Курс"])

    def test_filter_typed_before_the_projects(self):
        answer = self.reload_and_hold()
        self.field.fill("Справочник.Валюты")
        # Let the pause after typing pass, so that the search itself starts too early.
        self.page.wait_for_timeout(500)
        answer.continue_()
        expect(self.page.locator("#tree .row").filter(has_text="Валюты")).to_be_visible()

    def test_failed_start_does_not_keep_the_tab_key(self):
        answer = self.reload_and_hold()
        self.field.fill("Справочник.Валюты.")
        self.field.press("Control+Space")
        answer.fulfill(status=500, json={"error": "Проверочный отказ"})
        expect(self.page.locator("#notice")).to_have_text("Проверочный отказ")
        self.press_tab()
        expect(self.field).not_to_be_focused()

    def press_tab(self):
        # The keyboard of the page, unlike the locator, does not bring the focus back to the field.
        self.page.keyboard.press("Tab")

    def waiting_tab(self):
        """Choose the group of attributes with the mouse and press Tab before its list arrives."""
        self.field.fill("Справочник.Валюты.")
        self.field.press("Control+Space")
        expect(self.choices).to_have_text(["Реквизиты."])
        self.page.evaluate(HOLD_MEMBERS)
        self.choices.click()
        self.press_tab()
        expect(self.field).to_be_focused()
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.")
        expect(self.hints).to_be_hidden()

    def test_tab_takes_the_first_member(self):
        self.waiting_tab()
        self.page.evaluate("release()")
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.Кратность")
        expect(self.field).to_be_focused()

    def test_escape_cancels(self):
        self.waiting_tab()
        self.page.keyboard.press("Escape")
        self.page.evaluate("release()")
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.")
        expect(self.hints).to_be_hidden()
        expect(self.field).to_be_focused()
        self.press_tab()
        expect(self.field).not_to_be_focused()

    def test_typing_cancels(self):
        self.waiting_tab()
        self.page.keyboard.type("Ку")
        self.page.evaluate("release()")
        expect(self.choices).to_have_text(["Курс"])
        expect(self.field).to_have_value("Справочник.Валюты.Реквизиты.Ку")

    def check_nothing_to_insert(self, query):
        self.page.evaluate(HOLD_MEMBERS)
        self.field.fill(query)
        self.field.press("Control+Space")
        self.press_tab()
        expect(self.field).to_be_focused()
        self.page.evaluate("release()")
        expect(self.hints).to_be_hidden()
        expect(self.field).to_have_value(query)
        expect(self.field).to_be_focused()
        # The waiting Tab is dropped, the next one leaves the field as usual.
        self.press_tab()
        expect(self.field).not_to_be_focused()

    def test_empty_answer(self):
        self.check_nothing_to_insert("Справочник.Валюты.Отсутствует")

    def test_error_answer(self):
        failed = []

        def fail(route):
            failed.append(route.request.url)
            route.fulfill(status=500, json={"error": "Проверочный отказ"})

        self.page.route("**/api/branch?**", fail)
        self.check_nothing_to_insert("Справочник.Банки.")
        self.assertTrue(failed)

    def test_tab_takes_the_first_object_of_a_chosen_type(self):
        self.field.fill("Спра")
        self.field.press("Control+Space")
        expect(self.choices).to_have_text(["Справочник."])
        self.page.evaluate(HOLD_OBJECTS)
        self.choices.click()
        self.press_tab()
        expect(self.field).to_be_focused()
        self.page.evaluate("release()")
        expect(self.field).to_have_value("Справочник.Банки")


class PanelFiles(unittest.TestCase):
    def test_case_sensitive_miss_counts_module_without_splitting(self):
        class Miss(str):
            def replace(self, old, new):
                return Miss(super().replace(old, new))

            def split(self, *args):
                raise AssertionError("Модуль без совпадений разбит на строки")

        checked = []

        def panel(*args, **flags):
            if flags.get("checked"):
                checked.append(True)

        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            write(root, MANAGER, "// Ё")
            write(root, COMMON, "// ё")
            drafts = {MANAGER: Miss("// ё"), COMMON: "// Ё"}
            result = search_code(Dump(root), "Ё", True, 10, panel=panel, drafts=drafts)
            self.assertEqual(len(checked), 2)
            self.assertEqual([hit["modulePath"] for hit in result["results"]], [COMMON])

    def test_unreadable_folder_and_narrow_scopes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            write(root, MANAGER, "// Цель")
            write(root, COMMON, "// Цель")
            scan = os.scandir
            missed = []

            def visit(path):
                if Path(path) == root / "CommonModules":
                    raise PermissionError
                return scan(path)

            def panel(*args, **flags):
                if flags.get("skipped"):
                    missed.append(True)

            with patch("os.scandir", visit):
                for options in (dict(folder="Catalogs/Валюты/"), dict(opened={MANAGER}), {}):
                    result = search_code(Dump(root), "Цель", False, 10, panel=panel, **options)
                    self.assertEqual([hit["modulePath"] for hit in result["results"]], [MANAGER])
                    self.assertEqual(len(missed), 0 if options else 1)


class ModuleSearch(Browser):
    def search(self, page, text, area="all"):
        page.keyboard.press("ControlOrMeta+Shift+f")
        expect(page.locator("#wsQuery")).to_be_focused()
        page.select_option("#searchScope", area)
        page.fill("#wsQuery", text)
        page.press("#wsQuery", "Enter")
        expect(page.locator("#searchStop")).to_be_hidden(timeout=20000)
        expect(page.locator("#searchProgress")).to_contain_text("Проверено модулей")
        return page.locator("#wsHits button")

    def test_search_stream_preserves_isolated_utf16_units(self):
        with self.session() as page:
            result = page.evaluate(r"""async path => {
                const response = await apiFetch("search", {
                    method: "POST", headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
                    body: JSON.stringify({ projects: [projects.nodes[0].cfg.path], opened: [path],
                        drafts: { [path]: "\ud800🍏 Код\nКод" }, query: "Код", limit: 10 })
                });
                const packets = (await response.text()).trim().split("\n").map(s => JSON.parse(s));
                return [packets.at(-1).checked, packets.at(-1).skipped,
                    packets.flatMap(p => p.results.map(h => [h.line, h.column, h.before.charCodeAt(0) || 0]))];
            }""", MANAGER)
            self.assertEqual(result, [1, 0, [[1, 5, 0xd800], [2, 1, 0]]])

    def test_open_modules_include_restored_form(self):
        path = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl"
        with self.session() as page:
            open_module(page, path)
            open_module(page, MANAGER)
            page.evaluate("flushTabs()")
            page.reload()
            page.wait_for_function("p => active?.ready && active.path === p", arg=MANAGER)
            hits = self.search(page, "ПриОткрытии", "open")
            expect(hits.locator("mark")).to_have_text(["ПриОткрытии"])
            hits.click()
            page.wait_for_function("p => active?.ready && active.path === p", arg=path)

    def test_match_selection_keys_history_and_edits(self):
        write(self.root, MANAGER, "// ЕщёКод Код_1\n// 🍏 Код код\n// Код\n")
        with self.session() as page:
            open_module(page, MANAGER)
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.check("#searchWord")
            hits = self.search(page, "Код", "object")
            expect(hits.locator("mark")).to_have_text(["Код", "код", "Код"])
            expect(page.locator("#wsHits summary")).to_have_count(3)
            hits.first.press("Enter")
            page.wait_for_function("editor.getSelection().startColumn === 7 && editor.getSelection().startLineNumber === 2")
            expect(hits.first).to_have_attribute("aria-current", "true")
            expect(page.locator("#searchPanel")).to_be_visible()
            page.keyboard.press("F8")
            expect(hits.nth(1)).to_have_attribute("aria-current", "true")
            page.wait_for_function("editor.getSelection().startColumn === 11")
            page.keyboard.press("Shift+F8")
            expect(hits.first).to_have_attribute("aria-current", "true")
            hits.last.click()
            page.wait_for_function("editor.getSelection().startLineNumber === 3")
            page.check("#wsCase")
            expect(self.search(page, "Код", "open")).to_have_count(2)
            page.select_option("#searchHistory", index=2)
            expect(hits).to_have_count(3)
            expect(page.locator("#wsCase")).not_to_be_checked()
            expect(page.locator("#searchScope")).to_have_value("object")
            hits.first.click()
            page.wait_for_function("editor.hasTextFocus()")
            page.keyboard.insert_text("Другой")
            expect(page.locator("#searchDraft")).to_be_visible()
            expect(page.locator("#searchStale")).to_be_hidden()
            self.search(page, "Код", "object")
            expect(hits.locator("mark")).to_have_text(["Код", "код", "Код"])
            hits.first.click()
            page.wait_for_function("editor.hasTextFocus()")
            expect(page.locator("#searchDraft")).to_be_visible()
            expect(page.locator("#searchStale")).to_be_hidden()
            page.evaluate("saveActive()")
            expect(page.locator("#searchDraft")).to_be_hidden()
            expect(page.locator("#searchStale")).to_be_visible()
            page.click("#closeSearch")
            page.keyboard.press("ControlOrMeta+Shift+f")
            expect(hits.first).to_have_attribute("aria-current", "true")

    def test_read_only_search_and_modules_without_source(self):
        supported(self.root)
        rules = self.root / "Ext/ParentConfigurations.bin"
        rules.write_bytes(rules.read_bytes().replace(b"{6,0,1,", b"{6,1,1,", 1))
        write(self.root, "Ext/SessionModule.bin", "ЭтоЦифра")
        write(self.root, "Ext/Template.bin", "ЭтоЦифра")
        (self.root / MANAGER).with_suffix(".bin").write_bytes(b"")
        (self.root / COMMON).write_bytes(b"\xff")
        with self.session() as page:
            hits = self.search(page, "ЭтоЦифра")
            expect(hits).to_have_count(1)
            expect(page.locator("#searchProgress")).to_contain_text("Без исходного текста — 1")
            expect(page.locator("#searchProgress")).to_contain_text("Не удалось прочитать — 1")
            hits.click()
            page.wait_for_function("p => active?.ready && active.path === p && active.support === 0", arg=MANAGER)
            write(self.root, COMMON, "// Другой модуль")
            found = page.evaluate('projects.post({query: "ЭтоЦифра"}, "search")')
            self.assertFalse(found["truncated"])
            self.assertEqual([(r["modulePath"], r["readOnly"]) for r in found["results"]], [(MANAGER, True)])

    def test_word_edges_keyboard_and_invalid_scope(self):
        write(self.root, COMMON, "Модуль.Метод(Отказ)\nИнойМетод(Тест)\nМодуль.Методика()\n")
        with self.session() as page:
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.check("#searchWord")
            for query in ("Метод(", ".Метод", "Модуль.Метод"):
                hits = self.search(page, query)
                expect(hits.locator("mark")).to_have_text([query])
            page.select_option("#searchScope", "open")
            page.click("#searchStart")
            expect(page.locator("#searchError")).to_have_text("Откройте модуль")
            expect(hits).to_have_count(1)
            module = page.locator("#wsHits summary").last
            module.press("ArrowDown")
            expect(hits).to_be_focused()
            page.keyboard.press("ArrowUp")
            expect(module).to_be_focused()
            hits.click()
            page.wait_for_function("editor.hasTextFocus() && !editor.getSelection().isEmpty()")
            page.evaluate("editor.setSelection(new monaco.Range(1, 1, 1, 7))")
            page.keyboard.press("ControlOrMeta+Shift+f")
            expect(page.locator("#wsQuery")).to_have_value("Модуль")

    def test_project_failure_and_shared_limit(self):
        external = self.folder / "external"
        write(external, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        write(external, "Обмен/Ext/ObjectModule.bsl", "// Маркер обмена\n" * 3)
        write(self.root, COMMON, "// Маркер проекта\n" * 999)
        with self.session() as page:
            connect(page, external, "external", "Обмен")
            hits = self.search(page, "Маркер")
            expect(hits).to_have_count(1000)
            expect(hits.filter(has_text="обмена")).to_have_count(1)
            expect(page.locator("#searchProgress")).to_contain_text("Показаны первые 1000")
            # Keep the detached project in the page's search scope until it reports the failure.
            held = []
            page.route("**/api/workspace?*", held.append, times=1)
            with page.expect_request("**/api/workspace?*"):
                page.evaluate('projects.post({op: "detach", id: "main"})')
            expect(self.search(page, "Маркер")).to_have_count(3)
            expect(page.locator("#wsHits > details > summary").filter(has_text="src")).to_contain_text("Не удалось")
            expect(page.locator("#searchProgress")).to_contain_text("Совпадений — 3")
            expect(page.locator("#searchProgress")).to_contain_text("Не удалось проверить полностью — src")
            held[0].continue_()
            page.wait_for_function("!projects.nodes.some(p => p.workspaceId === 'main')")

    def test_removed_file(self):
        with self.session() as page:
            hit = self.search(page, "ЭтоЦифра")
            (self.root / MANAGER).rename(self.folder / "removed")
            hit.click()
            expect(page.locator("#status")).to_contain_text("Не удалось открыть файл модуля")
            expect(page.locator("#searchStale")).to_be_visible()

    def test_bulk_notifications_and_checkout(self):
        start(self.root)
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_have_text("[src main]", timeout=15000)
            stale = page.locator("#searchStale")
            with page.expect_response("**/api/source-changes?**"):
                self.search(page, "ЭтоЦифра")
            git(self.root, "checkout", "-qb", "other")
            expect(stale).to_be_visible(timeout=15000)
            for event in (dict(roots=["main"]), dict(reset=True)):
                self.search(page, "ЭтоЦифра")
                expect(stale).to_be_hidden()
                page.evaluate('moduleSearch.sync({roots: ["other"], paths: [], git: {}})')
                expect(stale).to_be_hidden()
                page.evaluate("event => moduleSearch.sync({roots: [], paths: [], git: {}, ...event})", event)
                expect(stale).to_be_visible()

    def test_qualified_paths_and_scopes(self):
        addon, external = self.root / "addon", self.folder / "external"
        report = self.folder / "report"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonModule>ОбщегоНазначения</CommonModule>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/ОбщегоНазначения.xml", descriptor("CommonModule", "ОбщегоНазначения"))
        write(external, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        write(report, "Обороты.xml", descriptor("ExternalReport", "Обороты"))
        outer = "Обмен/Ext/ObjectModule.bsl"
        report_module = "Обороты/Ext/ObjectModule.bsl"
        for root, path, tag in ((self.root, COMMON, "Основной"), (addon, COMMON, "Расширение"),
                                (external, outer, "Обработка"), (report, report_module, "Отчёт"),
                                (self.root, MANAGER, "Справочник"),
                                (self.root, ".BetterTools/Копия.bsl", "Копия")):
            write(root, path, "// Маркер " + tag)
        with self.session() as page:
            extension = connect(page, addon, "extension", "Дополнение")
            processing = connect(page, external, "external", "Обмен")
            connect(page, report, "external", "Обороты")
            hits = self.search(page, "Маркер")
            expect(hits).to_have_count(5)
            expect(page.locator("#wsHits > details")).to_have_count(4)
            for tag, path in (("Расширение", extension + COMMON), ("Обработка", processing + outer)):
                hits.filter(has_text=tag).click()
                page.wait_for_function("p => active?.ready && active.path === p && editor.hasTextFocus()", arg=path)
                expect(page.locator("#searchPanel")).to_be_visible()
            expect(self.search(page, "Маркер", "open")).to_have_count(2)
            expect(self.search(page, "Маркер", "project")).to_have_count(1)
            expect(hits).to_contain_text("Обработка")
            page.locator(".projectRow").first.click(button="right")
            page.locator("#wsMenu").get_by_text("Найти в модулях…").click()
            expect(page.locator("#wsQuery")).to_be_focused()
            page.click("#searchStart")
            expect(hits).to_have_count(2)
            for label, tag in (("Дополнение", "Расширение"), ("Обмен", "Обработка"), ("Обороты", "Отчёт")):
                with self.subTest(project=label):
                    row = page.locator(".projectRow").get_by_text(label, exact=True)
                    row.click(button="right")
                    command = page.locator("#wsMenu").get_by_text("Найти в модулях…", exact=True)
                    expect(command).to_be_visible(timeout=3000)
                    command.click()
                    expect(page.locator("#wsQuery")).to_be_focused()
                    expect(page.locator("#searchScope")).to_have_value("project")
                    page.click("#searchStart")
                    expect(hits).to_have_count(1)
                    expect(hits).to_contain_text("Маркер " + tag)
            self.search(page, "Обработка")
            page.evaluate("""async prefix => {
                await projects.post({op: "detach", id: projects.forPath(prefix).workspaceId});
                $("wsRefresh").click();
            }""", processing)
            page.wait_for_function("prefix => !projects.forPath(prefix)", arg=processing)
            hits.filter(has_text="Обработка").first.click()
            expect(page.locator("#status")).to_have_text("Проект отключён")

    def test_stop_preserves_first_batch_and_ignores_late_results(self):
        write(self.root, COMMON, "// Мишень\n" * 1001)
        with self.session() as page:
            # Hold the real stream after the first line, even if the browser received it all at once.
            page.evaluate(r"""() => {
                const fetch = window.fetch;
                window.fetch = async (...args) => {
                    const response = await fetch(...args);
                    if (args[0] !== "/api/search") return response;
                    window.fetch = fetch;
                    const text = await response.text(), split = text.indexOf("\n") + 1;
                    const encode = s => new TextEncoder().encode(s);
                    window.searchSignal = args[1].signal;
                    return new Response(new ReadableStream({start(controller) {
                        controller.enqueue(encode(text.slice(0, split)));
                        window.releaseSearch = () => { controller.enqueue(encode(text.slice(split))); controller.close(); };
                    }}));
                };
            }""")
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.fill("#wsQuery", "Мишень")
            page.click("#searchStart")
            hits = page.locator("#wsHits button")
            expect(hits).to_have_count(1)
            expect(page.locator("#searchProgress")).to_contain_text("Идёт поиск")
            page.click("#searchStop")
            self.assertTrue(page.evaluate("searchSignal.aborted"))
            page.evaluate("releaseSearch()")
            expect(page.locator("#searchProgress")).to_contain_text("остановлен")
            expect(hits).to_have_count(1)
            page.click("#toggleReplace")
            page.click("#replaceApply")
            expect(page.locator("#questionText")).to_contain_text("Проверены не все модули")
            page.keyboard.press("Escape")
            expect(page.locator("dialog.question")).to_have_count(0)
            expect(self.search(page, "Мишень")).to_have_count(1000)
            expect(page.locator("#searchProgress")).to_contain_text("Показаны первые 1000 совпадений")

    def test_saved_keys_and_disk_change(self):
        held = []
        hold = False

        def read(route):
            if hold:
                held.append(route)
            else:
                route.continue_()

        with self.session(route=("**/api/document?*", read)) as page:
            page.click("#ideSettings")
            for command, key in (("searchModules", "Shift+F6"), ("searchNext", "Shift+F7"),
                                 ("searchPrevious", "Shift+F10")):
                page.click(f'[data-binding="{command}"]')
                page.keyboard.press(key)
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.keyboard.press("Shift+F6")
            expect(page.locator("#wsQuery")).to_be_focused()
            page.fill("#wsQuery", "ЭтоЦифра")
            page.click("#searchStart")
            hit = page.locator("#wsHits button")
            expect(hit).to_have_count(1)
            with page.expect_response("**/api/source-changes?*"):
                page.keyboard.press("Shift+F7")
            page.wait_for_function("p => active?.ready && active.path === p && editor.hasTextFocus()", arg=MANAGER)
            expect(page.locator("#searchStale")).to_be_hidden()
            # Start the second search after the notification, before the open editor reloads the file.
            hold = True
            with page.expect_request("**/api/document?*"):
                write(self.root, MANAGER, "// Правка на диске\n")
            expect(page.locator("#searchStale")).to_be_visible(timeout=20000)
            expect(hit).to_have_count(1)
            page.click("#searchStart")
            expect(page.locator("#searchProgress")).to_contain_text("Совпадений — 0")
            expect(page.locator("#searchStale")).to_be_hidden()
            hold = False
            held.pop().continue_()
            page.wait_for_function("active.savedText.includes('Правка на диске')")
            expect(page.locator("#searchStale")).to_be_hidden()
            write(self.root, MANAGER, "// ЭтоЦифра\n")
            expect(page.locator("#searchStale")).to_be_visible(timeout=20000)


if __name__ == "__main__":
    unittest.main()
