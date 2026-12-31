"""The module structure panel keeps its own setting, and common modules are leaves of the metadata tree."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from check_forms import descriptor, expect, sync_playwright, write
from clean_dump import CATALOG, DOCUMENT, FORM, dump, open_module, wait_for_ide
from test_base_status import patiently

COMMON = "CommonModules/ОбщегоНазначения/Ext/Module.bsl"
MANAGER = f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl"
MODIFIER = "⌘" if sys.platform == "darwin" else "Ctrl+"
COPY_ACTIONS = [f"Копировать{MODIFIER}C", f"Вставить{MODIFIER}V", "Создать копию…F9"]


class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        temp = TemporaryDirectory()
        # A Git process of the closed IDE may still end there.
        self.addCleanup(patiently, temp.cleanup)
        self.folder = Path(temp.name)
        self.root = dump(self.folder / "src")

    @contextmanager
    def session(self, width=1500, *, route=None):
        """Start the reader and a clean page. The next session sees what this one has saved."""
        reader = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "ide/packages/desktop/one-c/app.py", str(self.root), "--port", "0"],
            stdout=subprocess.PIPE, text=True, cwd=ROOT,
            env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(20000)
        try:
            # Chromium can still send the first request to the server when routing starts on a loaded page.
            if route:
                page.route(*route)
            page.goto(reader.stdout.readline().strip())
            wait_for_ide(page)
            yield page
            self.assertEqual(errors, [])
        finally:
            page.close()
            reader.terminate()
            reader.wait()
            reader.stdout.close()

    @contextmanager
    def polled(self, page, url, answer):
        """Answer repeated requests and wait for the last one: the page must not close under its handler."""
        page.route(url, answer)
        try:
            yield
        finally:
            page.unroute_all(behavior="wait")

    def layout(self, page, **body):
        url = page.url + "api/layout"
        if not body:
            return page.request.get(url).json()
        return page.request.post(url, data=body, headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})

    def form_tab(self, page):
        page.evaluate("""async path => {
            await show(await resolveFileNode(path), "form", true);
        }""", f"Documents/{DOCUMENT}/Forms/{FORM}.xml")

    def open_form(self, page):
        self.form_tab(page)
        page.locator("#tabs .tab").filter(has_text=FORM).first.click()
        page.wait_for_function("active?.mode === 'form' && active.ready")
        expect(page.locator("#inspector")).to_be_hidden()

    def saved(self, page, visible, perspective=None):
        """Wait until the layout on disk has the current visibility of the inspector."""
        for _ in range(300):
            layout = self.layout(page)
            if perspective:
                layout = layout["perspectives"][perspective]
            if ("inspector" in layout["visible"]) == visible:
                return
            page.wait_for_timeout(50)
        self.fail("The layout is not saved")


class WindowTop(Browser):
    def test_opening_and_failure(self):
        with self.session() as page:
            expect(page.locator("header :is(#name, #version, #supportButton)")).to_have_count(0)
            pending = []
            page.route("**/api/workspace?*", lambda route: pending.append(route))
            page.reload()
            notice = page.locator("#notice")
            expect(notice).to_be_visible()
            expect(notice).to_have_text("Открытие рабочей области…")
            pending[0].fulfill(status=400, json={"error": "Не удалось прочитать проекты"})
            expect(notice).to_have_text("Не удалось прочитать проекты")
            expect(notice).to_be_visible()

    def test_versions_and_project_titles(self):
        name = "УправлениеЗапасамиИПоставкамиПредприятия"
        version = "3.1.4.159265358979323846"
        write(self.root, "Configuration.xml", descriptor("Configuration", name, properties=(
            "<Synonym><item><lang>ru</lang><content>Учёт запасов</content></item></Synonym>"
            f"<Vendor>Склад &amp; Сбыт</Vendor><Version>{version}</Version>")))
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", properties=(
            "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"
            "<Vendor>Поставка</Vendor><Version>1.2</Version>")))
        with self.session(width=850) as page:
            expect(page).to_have_title("better tools — src")
            page.evaluate("""path => projects.post({op: "project", path, kind: "extension",
                label: "Поправки", owner: "main"})""", str(addon))
            page.reload()
            wait_for_ide(page)
            roots = page.locator("#tree .row:has(.Configuration)")
            expect(roots.locator(".configVersion")).to_have_text([version, "1.2"])
            self.assertIn(f"{name}\nУчёт запасов\n{version}\nСклад & Сбыт", roots.first.get_attribute("title"))
            self.assertIn("Дополнение\n1.2\nПоставка", roots.last.get_attribute("title"))
            for selector in (".label", ".configVersion"):
                self.assertTrue(roots.first.locator(selector).evaluate("""el =>
                    el.scrollWidth > el.clientWidth && getComputedStyle(el).textOverflow === 'ellipsis'"""))
            roots.last.locator(".label").click()
            expect(page).to_have_title("better tools — Поправки")
            page.fill('#objectPage [data-key="Vendor"] input', "Новый поставщик")
            page.fill('#objectPage [data-key="Version"] input', "2.0")
            page.click("#save")
            expect(roots.locator(".configVersion")).to_have_text([version, "2.0"])
            self.assertIn("2.0\nНовый поставщик", roots.last.get_attribute("title"))
            write(self.root, "Configuration.xml", descriptor("Configuration", "Обновлено"))
            page.click("#reload")
            expect(roots.first.locator(".label")).to_have_text("Обновлено")
            expect(roots.first.locator("small")).to_have_count(0)
            expect(roots.last.locator(".configVersion")).to_have_text("2.0")

    def test_support_from_root(self):
        with self.session() as page:
            root = page.locator("#tree .row:has(.Configuration)")
            expect(root.locator("small")).to_have_count(0)
            root.locator(".supportIcon").click()
            expect(page.locator("#objectPage")).to_be_visible()
            page.focus("#tree")
            page.keyboard.press("Shift+F10")
            page.keyboard.press("ArrowUp")
            expect(page.get_by_role("menuitem", name="Настроить поддержку…")).to_be_focused()
            page.keyboard.press("Enter")
            expect(page.locator("#supportDialog")).to_be_visible()
            expect(page.locator("#supportNote")).to_contain_text("В выгрузке нет поставки")


class ModulePanel(Browser):
    def shown(self, page, path):
        open_module(page, path)
        expect(page.locator("#inspector")).to_be_visible()
        expect(page.locator("#panelTitle")).to_have_text("Структура модуля")

    def closed(self, page, path):
        open_module(page, path)
        expect(page.locator("#inspector")).to_be_hidden()

    def test_layout_saved_on_form_keeps_panel(self):
        with self.session() as page:
            self.shown(page, COMMON)
            self.open_form(page)
            self.saved(page, False)
        with self.session() as page:
            palette = page.locator("#palette")
            self.shown(page, COMMON)
            palette.get_by_text("ТекущаяДатаПользователя", exact=True).click()
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 6)
            self.shown(page, MANAGER)
            palette.get_by_text("ЭтоЦифра", exact=True).click()
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 5)
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))

    def test_module_opened_before_the_layout_is_read(self):
        with self.session() as page:
            page.route("**/api/layout?*", lambda route: None)
            page.reload()
            page.wait_for_function("() => projects.nodes.length > 0")
            page.evaluate("path => window.openReference(path)", COMMON)
            page.wait_for_function("path => active?.ready && active.path === path && editor.getModel() === active.model", arg=COMMON)
            expect(page.locator("#methods")).to_be_visible()
            expect(page.locator("#notice")).to_be_hidden()

    def test_start_keeps_the_module_opened_meanwhile(self):
        """The end of the start neither covers an open module with a hint nor opens the sample document over it."""
        with self.session() as page:
            for several in (False, True):
                with self.subTest(several=several):
                    held = []
                    page.route("**/api/layout?*", lambda route: held.append(route))
                    page.reload()
                    page.wait_for_function("() => projects.nodes.length > 0")
                    page.evaluate("path => window.openReference(path)", COMMON)
                    page.wait_for_function("path => active?.ready && active.path === path", arg=COMMON)
                    if several:
                        page.evaluate("() => projects.nodes.push(projects.nodes[0])")
                    page.wait_for_function("() => document.querySelector('#notice').hidden")
                    page.evaluate("""() => {
                        window.started = new Promise(done => {
                            const watch = window.watchMetadata;
                            window.watchMetadata = () => { watch(); setTimeout(done, 1000); };
                        });
                    }""")
                    held[0].continue_()
                    page.evaluate("() => window.started")
                    self.assertEqual(page.evaluate("active.path"), COMMON)
                    expect(page.locator("#notice")).to_be_hidden()
                    page.unroute("**/api/layout?*")

    def test_closing_survives_restart_and_other_tabs(self):
        for close in (lambda page: page.keyboard.press("F4"), lambda page: page.click("#closePanel"),
                      lambda page: page.dispatch_event("#panelToggle", "click")):
            with self.session() as page:
                self.shown(page, COMMON)
                close(page)
                expect(page.locator("#inspector")).to_be_hidden()
                # An object shows its properties, a form hides them. Neither is a choice for modules.
                page.evaluate("path => window.openReference(path)", f"Documents/{DOCUMENT}.xml")
                expect(page.locator("#inspector")).to_be_visible()
                self.closed(page, MANAGER)
                self.open_form(page)
                page.keyboard.press("F4")
                expect(page.locator("#inspector")).to_be_visible()
                self.saved(page, True)
            with self.session() as page:
                self.closed(page, COMMON)
                self.closed(page, MANAGER)
                page.keyboard.press("F4")
                expect(page.locator("#inspector")).to_be_visible()
                self.open_form(page)
                self.saved(page, False)
            with self.session() as page:
                self.shown(page, MANAGER)

    def test_old_layout_shows_panel(self):
        with self.session() as page:
            self.shown(page, COMMON)
            page.keyboard.press("F4")
            # The layout saved at the start has no panel either, wait for the choice itself.
            for _ in range(300):
                old = self.layout(page)
                if old["inspector"] is False:
                    break
                page.wait_for_timeout(50)
            self.assertIs(old["inspector"], False)
            # From now on only the test writes the layout, not the page.
            page.route("**/api/layout", lambda route: route.fulfill(json={"saved": True}))
            self.assertEqual(self.layout(page, **{**old, "inspector": 1}).status, 400)
            for item in (old, *old["perspectives"].values()):
                del item["inspector"]
            self.assertTrue(self.layout(page, **old).ok)
            self.assertNotIn("inspector", self.layout(page))
        with self.session() as page:
            self.shown(page, COMMON)
            self.shown(page, MANAGER)

    def test_narrow_window_and_perspectives(self):
        with self.session(width=1100) as page:
            self.shown(page, COMMON)
            self.open_form(page)
            page.click("#perspective button[value=debug]")
            self.closed(page, MANAGER)
            page.click("#perspective button[value=development]")
            expect(page.locator("#inspector")).to_be_visible()
            expect(page.locator("#palette")).to_contain_text("ЭтоЦифра")
            # The debugger has its own choice.
            page.click("#perspective button[value=debug]")
            page.keyboard.press("F4")
            expect(page.locator("#inspector")).to_be_visible()
            self.open_form(page)
            self.saved(page, False, "debug")
        with self.session(width=1100) as page:
            page.click("#perspective button[value=debug]")
            self.shown(page, COMMON)

    def test_closing_after_return_from_debugger_is_saved(self):
        with self.session() as page:
            self.open_form(page)
            page.click("#perspective button[value=debug]")
            self.closed(page, COMMON)
            page.click("#perspective button[value=development]")
            expect(page.locator("#inspector")).to_be_visible()
            page.keyboard.press("F4")
            expect(page.locator("#inspector")).to_be_hidden()
            for _ in range(300):
                if self.layout(page)["inspector"] is False:
                    break
                page.wait_for_timeout(50)
        with self.session() as page:
            self.closed(page, COMMON)


class Tree(Browser):
    def register(self, root, text):
        file = root / "Configuration.xml"
        file.write_text(file.read_text("utf-8-sig").replace("<ChildObjects>", "<ChildObjects>" + text, 1), "utf-8-sig")

    def row(self, page, label):
        return page.locator("#tree .row").filter(has=page.get_by_text(label, exact=True))

    def leaf(self, page, label):
        row = self.row(page, label)
        expect(row).to_have_count(1)
        expect(row).to_have_class("row selected ")
        self.assertIsNone(row.get_attribute("aria-expanded"))
        expect(row.locator(".arrow svg")).to_have_count(0)
        expect(self.row(page, "Модуль")).to_have_count(0)

    def menu(self, page, label):
        self.row(page, label).click(button="right")
        return page.locator("#context")


class ConfigurationModuleTree(Tree):
    def test_create_missing_modules_in_configuration_and_extension(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", properties=
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        slots = (
            ("ExternalConnectionModule", "Модуль внешнего соединения"),
            ("ManagedApplicationModule", "Модуль управляемого приложения"),
            ("OrdinaryApplicationModule", "Модуль обычного приложения"),
            ("SessionModule", "Модуль сеанса"),
        )
        with self.session() as page:
            page.evaluate("""async path => {
                await projects.post({op:"project", path, kind:"extension", label:"Дополнение", owner:"main"});
                $("wsRefresh").click();
            }""", str(addon))
            prefix = page.wait_for_function(
                "() => projects.nodes.find(n => n.label === 'Дополнение' && n.cfg)?.project.prefix").json_value()
            for root, scope in ((self.root, ""), (addon, prefix)):
                for slot, label in slots:
                    with self.subTest(root=root.name, module=slot):
                        relative = f"Ext/{slot}.bsl"
                        target = root / relative
                        path = scope + relative
                        self.assertFalse(target.exists())
                        project = root.name if not scope else "Дополнение"
                        page.locator(".projectRow").get_by_text(project, exact=True).click(button="right")
                        page.locator("#wsMenu").get_by_role("menuitem", name="Открыть модуль…").click()
                        page.locator("#wsConfigurationModule").select_option(label=label)
                        page.click("#wsApply")
                        expect(page.locator("#wsDialog")).to_be_hidden()
                        page.wait_for_function("path => active?.ready && active.path === path", arg=path)
                        self.assertEqual(page.evaluate("editor.getValue()"), "")
                        self.assertFalse(page.evaluate("active.n.exists"))
                        self.assertFalse(target.exists())
                        text = f"// {label} · {root.name}"
                        page.evaluate("text => {editor.focus(); editor.executeEdits('test', "
                                      "[{range: editor.getModel().getFullModelRange(), text}]);}", text)
                        page.keyboard.press("ControlOrMeta+s")
                        page.wait_for_function("active.ready && !active.dirty && !active.saving")
                        self.assertEqual(target.read_text("utf-8-sig"), text)
                        self.assertFalse(page.evaluate("active.n.exists === false"))
                        self.assertTrue(page.evaluate(
                            "path => active.n === projects.forPath(path).byPath.get(path)", path))


class CommonModuleTree(Tree):
    def setUp(self):
        super().setUp()
        # Designer omits the file of an empty module.
        write(self.root, "CommonModules/Пустой.xml", descriptor("CommonModule", "Пустой", "", "<Server>true</Server>"))
        self.register(self.root, "<CommonModule>Пустой</CommonModule>")

    def opened(self, page, name):
        page.wait_for_function("path => active?.ready && active.path === path && active.mode === 'bsl'",
                               arg=f"CommonModules/{name}/Ext/Module.bsl")
        self.leaf(page, name)

    def test_row_opens_code(self):
        with self.session() as page:
            page.locator("#collapse").click()
            for group in ("src", "Общие", "Общие модули"):
                row = self.row(page, group).first
                if row.get_attribute("aria-expanded") == "false":
                    row.locator(".arrow").click()
            row = self.row(page, "Пустой")
            expect(row).to_be_visible()
            self.assertIsNone(row.get_attribute("aria-expanded"))
            row.click()
            self.opened(page, "Пустой")
            self.assertEqual(page.evaluate("active.model.getValue()"), "")
            page.locator("#tree").focus()
            page.keyboard.press("ArrowDown")
            self.leaf(page, "ОбщегоНазначения")
            page.keyboard.press("Enter")
            self.opened(page, "ОбщегоНазначения")
            # The arrow place of the row opens the code as well.
            row = self.row(page, "ЗаполнениеДокументов")
            row.click(position={"x": row.locator(".arrow").evaluate("e => e.offsetLeft - e.parentElement.offsetLeft + 3"),
                                "y": 13})
            self.opened(page, "ЗаполнениеДокументов")
            page.locator("#tree").focus()
            page.keyboard.press("ArrowLeft")
            expect(self.row(page, "Общие модули")).to_have_class("row selected ")

    def test_locate_search_and_menu(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.locator("#collapse").click()
            expect(self.row(page, "ОбщегоНазначения")).to_have_count(0)
            page.click("#locate")
            self.leaf(page, "ОбщегоНазначения")
            page.fill("#filter", "ЗаполнениеДок")
            page.press("#filter", "Enter")
            self.opened(page, "ЗаполнениеДокументов")
            expect(self.row(page, "Пустой")).to_have_count(0)
            page.click("#clear")
            menu = self.menu(page, "Пустой")
            expect(menu.locator("button")).to_have_text(
                ["Создать объект…", *COPY_ACTIONS, "Удалить объект…", "Свойства", "Модуль", "Найти использованияShift+F12", "Проверить объект", "Исходный XML"])
            menu.get_by_text("Свойства", exact=True).click()
            page.wait_for_function("active?.ready && active.mode === 'object'")
            self.leaf(page, "Пустой")
            self.menu(page, "Пустой").get_by_text("Модуль", exact=True).click()
            self.opened(page, "Пустой")
            # The opened module and its row are one object for the keyboard.
            page.locator("#tree").focus()
            page.keyboard.press("Delete")
            expect(page.locator("dialog[open]")).to_contain_text("Пустой")

    def test_ctrl_t_selects_the_object_of_the_tab(self):
        with self.session() as page:
            open_module(page, COMMON)
            button = page.locator("#locate")
            # Settings saved before Ctrl+T repeat the previous default.
            for saved in (None, "Ctrl+Alt+T"):
                if saved:
                    page.evaluate("key => projects.post({ settings: { bindings: { locate: key }, profiles: [], "
                                  "selected: 0 } }, 'ide-settings')", saved)
                    page.reload()
                    open_module(page, COMMON)
                expect(button).to_have_attribute("title", "Показать в дереве (Ctrl+T)")
                # The key works inside the code too, and the old one stays for the browser.
                for key in ("Control+t", "Control+Alt+t"):
                    page.locator("#collapse").click()
                    expect(self.row(page, "ОбщегоНазначения")).to_have_count(0)
                    page.evaluate("editor.focus()")
                    page.keyboard.press(key)
                    self.leaf(page, "ОбщегоНазначения")

    def test_unlinked_tabs_keep_tree_position_and_search(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl")
            button = page.get_by_role("button", name="Связывать дерево с активной вкладкой")
            expect(button).to_have_attribute("aria-pressed", "false")
            tree = page.locator("#tree")
            top = tree.evaluate("el => { el.scrollTop = el.scrollHeight; return el.scrollTop; }")
            self.assertGreater(top, 0)
            page.locator("#tabs .tab").first.click()
            page.wait_for_function("path => active.path === path", arg=COMMON)
            self.assertEqual(tree.evaluate("el => el.scrollTop"), top)
            page.fill("#filter", "ЗаполнениеДок")
            page.wait_for_function("() => treeSearch.query !== ''")
            self.leaf(page, "ЗаполнениеДокументов")
            page.keyboard.press("Control+Tab")
            self.opened(page, "ЗаполнениеДокументов")
            page.keyboard.press("Control+Tab")
            page.wait_for_function("path => active.path === path", arg=COMMON)
            expect(page.locator("#filter")).to_have_value("ЗаполнениеДок")
            page.keyboard.press("Control+t")
            self.opened(page, "ОбщегоНазначения")
            expect(button).to_have_attribute("aria-pressed", "false")
            page.keyboard.press("Control+w")
            expect(page.locator("#tabs .tab")).to_have_count(1)
            page.evaluate("paint()")
            self.leaf(page, "ОбщегоНазначения")

    def test_link_with_editor_follows_tabs_and_is_restored(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl")
            page.click("#collapse")
            with page.expect_response(lambda r: r.url.endswith("/api/layout") and
                                      r.request.post_data_json.get("linkWithEditor")):
                page.click("#linkWithEditor")
            self.leaf(page, "ЗаполнениеДокументов")
            page.keyboard.press("Control+Tab")
            self.opened(page, "ОбщегоНазначения")
            page.evaluate("flushTabs()")
        with self.session() as page:
            self.opened(page, "ОбщегоНазначения")
            button = page.locator("#linkWithEditor")
            expect(button).to_have_attribute("aria-pressed", "true")
            button.click()
            page.locator("#tabs .tab").last.click()
            page.wait_for_function("active?.ready && active.path.includes('ЗаполнениеДокументов')")
            page.evaluate("paint()")
            self.leaf(page, "ОбщегоНазначения")

    def test_pinned_module_is_restored(self):
        with self.session() as page:
            open_module(page, COMMON)
            tab = page.locator("#tabs .tab").filter(has_text="ОбщегоНазначения")
            with page.expect_response(lambda r: r.url.endswith("/api/session") and
                                      any(t.get("pinned") for t in r.request.post_data_json["tabs"])):
                tab.get_by_role("button", name="Закрепить").click()
        with self.session() as page:
            self.assertEqual(page.evaluate("active.path"), COMMON)
            expect(page.locator("#tabs .tab.pinned")).to_have_count(1)
            page.click("#locate")
            self.leaf(page, "ОбщегоНазначения")

    def test_extension_module(self):
        extension = self.folder / "Дополнение"
        write(extension, "Configuration.xml", descriptor(
            "Configuration", "Дополнение", "<CommonModule>Свой</CommonModule>",
            "<ObjectBelonging>Adopted</ObjectBelonging><NamePrefix>Доп_</NamePrefix>"
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(extension, "CommonModules/Свой.xml", descriptor("CommonModule", "Свой", "", "<Server>true</Server>"))
        write(extension, "CommonModules/Свой/Ext/Module.bsl", "Процедура Проба() Экспорт\nКонецПроцедуры\n")
        with self.session() as page:
            workspace = page.request.get(page.url + "api/workspace").json()
            response = page.request.post(
                page.url + "api/workspace", headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"},
                data=dict(op="project", path=str(extension), revision=workspace["revision"], kind="extension", owner="main"))
            self.assertTrue(response.ok, response.text())
            path = "@" + response.json()["projects"][-1]["id"] + "/CommonModules/Свой/Ext/Module.bsl"
            page.reload()
            page.wait_for_selector("#tree .row")
            page.evaluate("path => window.openReference(path)", path)
            page.wait_for_function("path => active?.ready && active.path === path", arg=path)
            self.leaf(page, "Свой")
            open_module(page, COMMON)
            expect(self.menu(page, "ОбщегоНазначения").locator("button")).to_have_text([
                "Создать объект…", re.compile("^Добавить в расширение"), "Добавить модуль в расширение",
                *COPY_ACTIONS, "Удалить объект…", "Свойства", "Модуль", "Найти использованияShift+F12", "Проверить объект", "Исходный XML"])
            page.keyboard.press("Escape")
            page.evaluate("path => window.openReference(path)", f"Documents/{DOCUMENT}/Forms/{FORM}.xml")
            page.wait_for_function("active?.ready && active.mode === 'form'")
            menu = self.menu(page, FORM)
            for label in ("Добавить модуль в расширение", "Модуль формы", "Описание формы"):
                expect(menu.get_by_text(label, exact=True)).to_have_count(1)


class FormTree(Tree):
    """A form is one row: its module opens with it, the layout file is in the menu."""

    def setUp(self):
        super().setUp()
        layout = (self.root / f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form.xml").read_text("utf-8-sig")
        for name in ("Общая", "БезМакета"):
            write(self.root, f"CommonForms/{name}.xml", descriptor("CommonForm", name))
            write(self.root, f"CommonForms/{name}/Ext/Form/Module.bsl", "Процедура Проба()\nКонецПроцедуры\n")
        write(self.root, "CommonForms/Общая/Ext/Form.xml", layout)
        self.register(self.root, "<CommonForm>Общая</CommonForm><CommonForm>БезМакета</CommonForm>")

    def leaf(self, page, label):
        super().leaf(page, label)
        for file in ("Модуль формы", "Описание формы"):
            expect(self.row(page, file)).to_have_count(0)

    def form(self, page, path):
        page.wait_for_function("path => active?.ready && active.mode === 'form' && active.n.path === path", arg=path)

    def files(self, page, label, path):
        """The menu opens both files, and the row of the form stays selected."""
        for name, file, mode in (("Описание формы", ".xml", "xml"), ("Модуль формы", "/Module.bsl", "bsl")):
            self.menu(page, label).get_by_text(name, exact=True).click()
            page.wait_for_function("([path, mode]) => active?.ready && active.path === path && active.mode === mode",
                                   arg=[path[:-4] + "/Ext/Form" + file, mode])
            page.click("#locate")
            self.leaf(page, label)

    def test_object_form(self):
        path = f"Documents/{DOCUMENT}/Forms/{FORM}.xml"
        with self.session() as page:
            page.evaluate("path => window.openReference(path)", path)
            self.form(page, path)
            self.leaf(page, FORM)
            self.files(page, FORM, path)
            page.click("#formDesign")
            self.form(page, path)
            page.click("#formModule")
            page.wait_for_function("active?.ready && active.mode === 'bsl'")
            page.fill("#filter", "Описание формы")
            page.wait_for_function("treeSearch.query && !tree.hasAttribute('aria-busy')")
            expect(page.locator("#tree .row")).to_have_count(0)

    def test_common_form(self):
        with self.session() as page:
            page.fill("#filter", "Общая")
            row = self.row(page, "Общая")
            expect(row).to_have_count(1)
            # Its files are not read yet, and there must be no arrow that would disappear later.
            expect(row.locator(".arrow svg")).to_have_count(0)
            row.click()
            self.form(page, "CommonForms/Общая.xml")
            page.click("#clear")
            page.click("#locate")
            self.leaf(page, "Общая")
            self.files(page, "Общая", "CommonForms/Общая.xml")

    def test_module_without_layout_keeps_its_row(self):
        with self.session() as page:
            page.fill("#filter", "БезМакета")
            expect(self.row(page, "БезМакета")).to_have_count(1)
            self.row(page, "БезМакета").click()
            page.wait_for_function("active?.ready && active.path === 'CommonForms/БезМакета.xml'")
            page.click("#clear")
            page.click("#locate")
            self.row(page, "Модуль формы").click()
            page.wait_for_function("active?.ready && active.path === 'CommonForms/БезМакета/Ext/Form/Module.bsl'")
            expect(self.row(page, "Описание формы")).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
