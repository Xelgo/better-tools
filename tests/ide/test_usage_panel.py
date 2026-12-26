"""The BSL editor and the tree share one search in saved project files."""

import sys

from test_module_panel import Browser, COMMON, DOCUMENT, FORM, descriptor, expect, open_module, wait_for_ide, write
from clean_dump import field

CALLER = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
CATALOG = "Catalogs/Валюты.xml"
DOC = f"Documents/{DOCUMENT}"
SOURCE = f'''Процедура Заполнить()
    ОбщегоНазначения.СообщитьПользователю("Пример");
    Справочники.Валюты.НаименованиеПолное;
    Текст = "ВЫБРАТЬ *
    |ИЗ Справочник.Валюты";
    Тип("СправочникСсылка.Валюты");
    Документы.{DOCUMENT};
    Перечисления.Статусы.Готов;
    ОткрытьФорму("Документ.{DOCUMENT}.Форма.{FORM}");
КонецПроцедуры
Процедура Проверить(Справочники)
    Справочники.Валюты;
    ОбщегоНазначения = 1;
    ОбщегоНазначения.СообщитьПользователю();
    // Справочники.Валюты;
КонецПроцедуры
'''


class UsagePanel(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, CALLER, SOURCE)
        path = self.root / "Configuration.xml"
        write(self.root, path.name, path.read_text("utf-8-sig").replace(
            "</ChildObjects>", "<Enum>Статусы</Enum></ChildObjects>"))
        write(self.root, "Enums/Статусы.xml", descriptor("Enum", "Статусы", field("Готов", "EnumValue")))
        write(self.root, "DefinedTypes/Валюта.xml", descriptor("DefinedType", "Валюта",
              properties="<Type><v8:Type>cfg:CatalogRef.Валюты</v8:Type></Type>"))
        write(self.root, "Roles/Чтение/Ext/Rights.xml", "<Rights><object><name>Catalog.Валюты</name></object></Rights>")

    def at(self, page, number, word):
        page.evaluate("""([line, word]) => {
            const index = editor.getModel().getLineContent(line).indexOf(word);
            if (index < 0) throw Error(word);
            jumpLine(line, index + 2);
        }""", [number, word])

    def card(self, page, path, name=None):
        page.wait_for_function("""([path, name]) => active?.mode === "object" && active.ready &&
            active.path === path && (!name || active.byId.get(active.ref)?.name === name) &&
            selected === (name ? walkTree(active.n.children, n => n.ref === active.ref) : active.n) &&
            rows.some(row => row.n === selected)""", arg=[path, name], timeout=5000)

    def test_definition(self):
        with self.session() as page:
            for line, word, path, name in [
                (3, "Валюты", CATALOG, None), (3, "НаименованиеПолное", CATALOG, "НаименованиеПолное"),
                (5, "Валюты", CATALOG, None), (6, "Валюты", CATALOG, None),
                (7, DOCUMENT, DOC + ".xml", None), (8, "Готов", "Enums/Статусы.xml", "Готов"),
                (2, "ОбщегоНазначения", "CommonModules/ОбщегоНазначения.xml", None),
            ]:
                with self.subTest(line=line, word=word):
                    open_module(page, CALLER)
                    self.at(page, line, word)
                    if line == 5 and sys.platform != "darwin":
                        x, y = page.evaluate("""() => {
                            const p = editor.getScrolledVisiblePosition(editor.getPosition());
                            const box = editor.getDomNode().getBoundingClientRect();
                            return [box.left + p.left + 2, box.top + p.top + p.height / 2];
                        }""")
                        page.keyboard.down("Control")
                        page.mouse.move(x, y)
                        expect(page.locator("#editor .goto-definition-link")).to_have_text(word)
                        page.mouse.click(x, y)
                        page.keyboard.up("Control")
                    else:
                        page.keyboard.press("F12")
                    self.card(page, path, name)
            open_module(page, CALLER)
            for line, word in [(12, "Валюты"), (14, "СообщитьПользователю"), (15, "Валюты")]:
                self.at(page, line, word)
                self.assertEqual(page.evaluate("bslContext.definition(editor.getModel(), editor.getPosition(), {})"), [])
            self.at(page, 14, "ОбщегоНазначения")
            page.keyboard.press("F12")
            page.wait_for_function("editor.getPosition().lineNumber === 13")

    def test_usages_and_repeat(self):
        with self.session() as page:
            open_module(page, CALLER)
            self.at(page, 2, "СообщитьПользователю")
            page.keyboard.press("Shift+F12")
            results = page.locator("#usageList button")
            expect(results).to_have_count(2)
            call = results.filter(has_text="Заполнить")
            expect(call).to_contain_text("СообщитьПользователю")
            call.press("Enter")
            page.wait_for_function("editor.hasTextFocus() && editor.getPosition().lineNumber === 2")
            expect(page.locator("#usages")).to_be_visible()
            write(self.root, CALLER, SOURCE.replace("ОбщегоНазначения.СообщитьПользователю", "Сообщить"))
            page.click("#usageRepeat")
            expect(page.locator("#usageStatus")).to_contain_text("Использований не найдено")
            open_module(page, COMMON)
            self.at(page, 2, "СообщитьПользователю")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#usageTarget")).to_have_text("СообщитьПользователю")

    def test_tree_and_places(self):
        with self.session() as page:
            open_module(page, CALLER)
            self.at(page, 7, DOCUMENT)
            page.keyboard.press("F12")
            self.card(page, DOC + ".xml")
            page.focus("#tree")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#usageList summary").filter(has_text="Формы")).to_be_visible()
            for name in ("Комментарий", FORM):
                page.evaluate("""async name => {
                    const owner = await resolveFileNode(active.path);
                    await expand(owner);
                    locate(walkTree(owner.children, n => n.label === name));
                }""", name)
                page.locator("#tree .row.selected .label").click(button="right")
                page.locator("#context [data-command=findUsages]").click()
                expect(page.locator("#usageTarget")).to_contain_text(name)
                expect(page.locator("#usageList button").first).to_be_visible()
                if name == "Комментарий":
                    expect(page.locator("#usageList")).to_contain_text("Объект.Комментарий")
            page.locator("#usageList button").filter(has_text="DefaultObjectForm").click()
            page.wait_for_function("active.mode === 'xml' && editor.hasTextFocus()")
            expect(page.locator("#usages")).to_be_visible()
            expect(page.locator("#usageList")).to_contain_text("ОткрытьФорму")
            page.click("#usageClose")
            expect(page.locator("#usages")).to_be_hidden()

    def test_extension_and_its_configuration(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonModule>Проверка</CommonModule>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/Проверка.xml", descriptor("CommonModule", "Проверка"))
        module = "CommonModules/Проверка/Ext/Module.bsl"
        write(addon, module, "Процедура Проверить()\n    Справочники.Валюты;\nКонецПроцедуры")
        with self.session() as page:
            page.evaluate("body => projects.post(body)", dict(op="project", kind="extension", path=str(addon),
                                                              label="Дополнение", owner="main"))
            page.reload()
            page.wait_for_function("projects.nodes.length === 2")
            prefix = page.evaluate("projects.nodes[1].project.prefix")
            open_module(page, prefix + module)
            self.at(page, 2, "Валюты")
            page.keyboard.press("F12")
            self.card(page, CATALOG)
            page.focus("#tree")
            page.keyboard.press("Shift+F12")
            page.locator("#usageList button").filter(has_text="Дополнение").click()
            page.wait_for_function("path => active.path === path && active.ready && editor.getPosition()?.lineNumber === 2",
                                   arg=prefix + module)
            expect(page.locator("#usages")).to_be_visible()

    def test_menu_shortcuts_progress_and_stop(self):
        with self.session() as page:
            page.evaluate("""() => projects.post({settings:{bindings:{definition:"F6", findUsages:"Shift+F6"},
                profiles:[], selected:0}}, "ide-settings")""")
            page.reload()
            wait_for_ide(page)
            open_module(page, CALLER)
            self.at(page, 3, "Валюты")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#usages")).to_be_hidden()
            expect(page.locator("#propHelp")).to_contain_text("F6")
            page.keyboard.press("F12")
            page.keyboard.press("Shift+F6")
            expect(page.locator("#usageList summary")).to_have_count(4)
            self.assertEqual({s.split(" · ")[0] for s in page.locator("#usageList summary").all_text_contents()},
                             {"Код", "Права", "Метаданные", "Запросы"})
            page.evaluate("editor.focus()")
            page.keyboard.press("F6")
            self.card(page, CATALOG)
            open_module(page, CALLER)
            held = []

            def response(route):
                body = route.request.post_data_json
                if body.get("stop"):
                    route.fulfill(json={})
                elif "projectId" in body:
                    route.fulfill(json=dict(state="running", scanned=7, files=10))
                else:
                    held.append(route)

            page.route("**/api/usages", response)
            self.at(page, 3, "Валюты")
            page.keyboard.press("Shift+F10")
            item = page.locator(".monaco-menu .action-menu-item").filter(has_text="Найти использования")
            expect(item).to_contain_text("Shift+F6")
            # Monaco ignores clicks just after it opens the menu.
            page.wait_for_timeout(200)
            item.click()
            expect(page.locator(".monaco-menu")).to_have_count(0)
            expect(page.locator("#usageStatus")).to_contain_text("7 из 10")
            with page.expect_request(lambda r: r.url.endswith("/api/usages") and r.post_data_json.get("stop")):
                page.click("#usageStop")
            expect(page.locator("#usageStatus")).to_have_text("Поиск остановлен")
            for route in held:
                route.fulfill(json=dict(state="done", results=[], total=0, files=10))
            page.unroute("**/api/usages")
            page.route("**/api/usages", lambda route: route.fulfill(json=dict(
                state="done", total=1234, results=[dict(path=CALLER, line=3, text="Валюты", kind="код")],
                hasMore=True, files=10, unreadTotal=2)))
            page.click("#usageRepeat")
            expect(page.locator("#usageStatus")).to_contain_text("Показаны первые 1 из 1234")
            expect(page.locator("#usageStatus")).to_contain_text("Не удалось прочитать — 2")
