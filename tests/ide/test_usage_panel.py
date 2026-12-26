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

    def test_global_property_definitions(self):
        from types import SimpleNamespace
        from test_mcp_reference import help_file
        import syntax_help

        cases = [("ФоновыеЗадания", "BackgroundJobs", "МенеджерФоновыхЗаданий", "Выполнить"),
                 ("Метаданные", "Metadata", "ОбъектМетаданныхКонфигурация", "НайтиПоТипу"),
                 ("ПользователиИнформационнойБазы", "InfoBaseUsers", "МенеджерПользователейИБ", "ТекущийПользователь")]
        topics = [(0, "Глобальный контекст", "", "", None), (1, "Свойства", "", "", None)]
        for prop, alias, owner, method in cases:
            link = f'<a href="v8help://shcntx_ru/objects/{alias}.html">{owner}</a>'
            topics.append((2, prop, alias, f"objects/Global context/properties/{alias}.html",
                           f"<body>Тип: {link}.<br>Описание</body>"))
            topics.append((0, owner, "", f"objects/{alias}.html", "<body>Тип</body>"))
            topics.append((len(topics), "Методы", "", "", None))
            topics.append((len(topics), method, "", f"objects/{alias}/methods/Test.html", f"<body>{owner}</body>"))
        (self.folder / "shcntx_ru.hbk").write_bytes(help_file(topics))
        platform = SimpleNamespace(version_folder=lambda version: self.folder)

        def help_index(route):
            route.fulfill(json=syntax_help.request(platform, route.request.post_data_json))

        calls = [f"{prop}.{method}();" for prop, _, _, method in cases]
        write(self.root, CALLER, "\n".join([*calls, "BackgroundJobs.Выполнить();", "Метаданные.Выполнить();",
                                         "Процедура Тест(ФоновыеЗадания)", calls[0], "КонецПроцедуры"]))
        with self.session(route=("**/api/syntax-help", help_index)) as page:
            open_module(page, CALLER)
            page.evaluate("projects.versions.unshift('8.5.1')")
            for line, (_, _, owner, method) in enumerate([*cases, cases[0]], 1):
                self.at(page, line, method)
                page.keyboard.press("F12")
                expect(page.locator("#syntaxArticle")).to_have_text(owner)
                page.keyboard.press("Escape")
            for line in (5, 7):
                self.at(page, line, "Выполнить")
                self.assertEqual(page.evaluate("bslContext.definition(editor.getModel(), editor.getPosition(), {})"), [])

    def test_row_column_and_unknown_member(self):
        form = f"{DOC}/Forms/{FORM}/Ext/Form/Module.bsl"
        write(self.root, form, """Процедура Проверить(Другое)
    Для Каждого СтрокаТЧ Из Объект.Товары Цикл
        Итог = СтрокаТЧ.Количество;
    КонецЦикла;
    Итог = Другое.Цена;
    Итог = Получить().Цена;
    М = Новый Массив;
    М.Добавить(1);
    Итог = Неизвестный.Цена;
    Итог = М.Цена;
КонецПроцедуры""")
        def help_index(route):
            if "page" in route.request.post_data_json:
                route.fulfill(json={"html": "<p>Метод массива</p>"})
                return
            route.fulfill(json={"version": "8.5.1", "rows": [
                [-1, "Покупка", "Purchase", "type"], [0, "Цена", "Price", "property"],
                [-1, "Массив", "Array", "type"], [2, "Добавить", "Add", "method"]]})

        with self.session(route=("**/api/syntax-help", help_index)) as page:
            open_module(page, form)
            page.evaluate("projects.versions.unshift('8.5.1')")
            for line in (5, 6, 9, 10):
                self.at(page, line, "Цена")
                self.assertEqual(page.evaluate("bslContext.definition(editor.getModel(), editor.getPosition(), {})"), [])
            page.evaluate("bslContext.goToDefinition()")
            expect(page.locator("#status")).to_contain_text("Определение не найдено")
            self.at(page, 8, "Добавить")
            page.keyboard.press("F12")
            expect(page.locator("#syntaxArticle")).to_have_text("Метод массива")
            page.keyboard.press("Escape")
            self.at(page, 3, "Количество")
            page.keyboard.press("F12")
            self.card(page, DOC + ".xml", "Количество")

    def test_metadata_and_type_names(self):
        path = self.root / "Configuration.xml"
        write(self.root, path.name, path.read_text("utf-8-sig").replace("</ChildObjects>",
              "<DataProcessor>Обмен</DataProcessor><InformationRegister>Цены</InformationRegister></ChildObjects>"))
        write(self.root, "DataProcessors/Обмен.xml", descriptor("DataProcessor", "Обмен"))
        write(self.root, "InformationRegisters/Цены.xml", descriptor("InformationRegister", "Цены"))
        write(self.root, CALLER, '''М = Метаданные.Справочники.Валюты;
А = Справочники.
    Валюты;
Б = Справочники
    .Валюты;
Тип("ОбработкаОбъект.Обмен");
Тип("РегистрСведенийНаборЗаписей.Цены");''')
        form = f"{DOC}/Forms/{FORM}/Ext/Form/Module.bsl"
        write(self.root, form, "А = ЭтотОбъект.Комментарий;\nБ = Объект.Комментарий;")
        with self.session() as page:
            for line, word, path in [(1, "Валюты", CATALOG), (3, "Валюты", CATALOG), (5, "Валюты", CATALOG),
                                     (6, "Обмен", "DataProcessors/Обмен.xml"),
                                     (7, "Цены", "InformationRegisters/Цены.xml")]:
                open_module(page, CALLER)
                self.at(page, line, word)
                page.keyboard.press("F12")
                self.card(page, path)
            open_module(page, form)
            self.at(page, 1, "Комментарий")
            self.assertIsNone(page.evaluate("bslContext.usageTarget()"))
            self.at(page, 2, "Комментарий")
            page.keyboard.press("F12")
            self.card(page, DOC + ".xml", "Комментарий")

    def test_platform_event_and_draft(self):
        with self.session() as page:
            open_module(page, CALLER)
            self.at(page, 8, "Готов")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#status")).to_contain_text("Для этого элемента поиска нет")
            open_module(page, DOC + "/Ext/ObjectModule.bsl")
            self.at(page, 2, "ПередЗаписью")
            page.keyboard.press("Shift+F12")
            status = page.locator("#usageStatus")
            expect(status).to_contain_text("Метод вызывает платформа")
            expect(status).not_to_contain_text("Использований не найдено")
            page.evaluate(r"""() => editor.getModel().setValue("Процедура Черновик()\nКонецПроцедуры")""")
            expect(page.locator("#usageDraft")).to_be_visible()
            self.at(page, 1, "Черновик")
            page.keyboard.press("Shift+F12")
            expect(status).to_contain_text("Метода нет в сохранённом файле")
            expect(page.locator("#usageDraft")).to_be_visible()
            expect(status).not_to_contain_text("Использований не найдено")
            page.click("#save")
            expect(page.locator("#usageStale")).to_be_visible()
            expect(page.locator("#usageDraft")).to_be_hidden()
            page.click("#usageRepeat")
            expect(status).to_contain_text("Использований не найдено")
            expect(status).to_contain_text("сохранённых файлов BSL и XML")
            expect(status).to_contain_text("защищённые модули без текста")
            expect(status).to_contain_text("Form.bin")
            expect(status).to_contain_text("имена, собранные из частей")

    def test_usages_and_repeat(self):
        with self.session() as page:
            open_module(page, CALLER)
            self.at(page, 2, "СообщитьПользователю")
            page.keyboard.press("Shift+F12")
            results = page.locator("#usageList button")
            expect(results).to_have_count(2)
            expect(page.locator("#usageList > details > summary")).to_have_text(["Код · 1", "Возможно · 1"])
            expect(results.last).to_be_hidden()
            page.locator("#usageList > details > summary").last.click()
            expect(results.last).to_be_visible()
            expect(results.last).to_contain_text("неизвестен тип значения")
            call = results.filter(has_text="Заполнить")
            expect(call).to_contain_text("СообщитьПользователю")
            call.press("Enter")
            page.wait_for_function("editor.hasTextFocus() && editor.getPosition().lineNumber === 2")
            expect(page.locator("#usages")).to_be_visible()
            write(self.root, CALLER, SOURCE.replace("ОбщегоНазначения.СообщитьПользователю", "Сообщить"))
            expect(page.locator("#usageStale")).to_be_visible(timeout=15000)
            page.click("#usageRepeat")
            expect(page.locator("#usageStatus")).to_contain_text("Использований не найдено")
            open_module(page, COMMON)
            self.at(page, 2, "СообщитьПользователю")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#usageTarget")).to_have_text("СообщитьПользователю")

    def test_active_panel_and_selection(self):
        with self.session() as page:
            open_module(page, CALLER)
            self.at(page, 2, "СообщитьПользователю")
            page.keyboard.press("Shift+F12")
            hits = page.locator("#usageList button")
            expect(hits).to_have_count(2)
            headings = page.locator("#usageList > details").first.locator("summary")
            expect(headings).to_have_count(4)
            expect(headings.nth(2)).to_contain_text("ЗаполнениеДокументов")
            headings.last.press("ArrowDown")
            expect(hits.first).to_be_focused()
            page.keyboard.press("ArrowUp")
            expect(headings.last).to_be_focused()
            page.keyboard.press("F8")
            expect(hits.first).to_have_attribute("aria-current", "true")
            page.wait_for_function("""editor.hasTextFocus() &&
                editor.getModel().getValueInRange(editor.getSelection()) === 'СообщитьПользователю'""")
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.fill("#wsQuery", "ЭтоЦифра")
            page.press("#wsQuery", "Enter")
            match = page.locator("#wsHits button")
            expect(match).to_have_count(1)
            page.click("#toggleReplace")
            choice = page.locator("#wsHits .replaceRow input")
            choice.uncheck()
            page.keyboard.press("Shift+F8")
            expect(match).to_have_attribute("aria-current", "true")
            page.wait_for_function("editor.getModel()?.getValueInRange(editor.getSelection()) === 'ЭтоЦифра'")
            page.click('.dockTab[data-panel="usages"]')
            expect(page.locator("#usageList input")).to_have_count(0)
            page.keyboard.press("F8")
            expect(hits.last).to_have_attribute("aria-current", "true")
            page.wait_for_function("editor.hasTextFocus() && editor.getSelection()?.startLineNumber === 14")
            page.keyboard.insert_text("ДругойМетод")
            expect(page.locator("#usageDraft")).to_be_visible()
            page.click("#usagePrevious")
            page.wait_for_function("editor.getSelection().startLineNumber === 2")
            page.click("#usageNext")
            page.wait_for_function("editor.getPosition().lineNumber === 14 && editor.getSelection().isEmpty()")
            expect(page.locator("#usageStale")).to_be_hidden()
            page.evaluate("saveActive()")
            expect(page.locator("#usageStale")).to_be_visible()
            page.click('.dockTab[data-panel="searchPanel"]')
            expect(match).to_have_attribute("aria-current", "true")
            expect(choice).not_to_be_checked()
            expect(page.locator("#searchStale")).to_be_visible()

    def test_tree_and_places(self):
        with self.session() as page:
            open_module(page, CALLER)
            self.at(page, 7, DOCUMENT)
            page.keyboard.press("F12")
            self.card(page, DOC + ".xml")
            page.focus("#tree")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#usageList > details > summary").filter(has_text="Формы")).to_be_visible()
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
            self.assertEqual(page.evaluate("editor.getModel().getValueInRange(editor.getSelection())"), FORM)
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
            project = page.locator("#usageList > details > details").filter(has_text="Дополнение")
            project.locator("button").click()
            page.wait_for_function("path => active.path === path && active.ready && editor.getPosition()?.lineNumber === 2",
                                   arg=prefix + module)
            expect(page.locator("#usages")).to_be_visible()

    def test_next_page(self):
        write(self.root, CALLER, 'ОбщегоНазначения.СообщитьПользователю("Пример");\n' * 1001)
        with self.session() as page:
            open_module(page, COMMON)
            self.at(page, 2, "СообщитьПользователю")
            page.keyboard.press("Shift+F12")
            expect(page.locator("#usageList > details > summary")).to_have_text("Код · 1001")
            expect(page.locator("#usageStatus")).to_contain_text("Показаны первые 1000 из 1001")
            page.keyboard.press("Shift+F8")
            page.wait_for_function("editor.getSelection()?.startLineNumber === 1000")
            more = page.get_by_role("button", name="Показать ещё", exact=True)
            held = []
            page.route("**/api/usages", lambda route: held.append(route), times=1)
            with page.expect_request("**/api/usages"):
                more.click()
            page.click("#usageStop")
            expect(more).to_be_enabled()
            held[0].fulfill(json=dict(state="done", results=[], groups={}, total=0))
            page.route("**/api/usages", lambda route: route.fulfill(status=400, json={"error": "Сбой"}), times=1)
            more.click()
            expect(page.locator("#usageProgress")).to_contain_text("Сбой")
            more.click()
            expect(page.locator("#usageList details button")).to_have_count(1001)
            expect(page.locator("#usageStatus")).to_contain_text("Найдено мест — 1001")
            page.keyboard.press("F8")
            page.wait_for_function("editor.getSelection()?.startLineNumber === 1001")

    def test_stop_before_registration(self):
        held = []

        def hold_start(route):
            if route.request.post_data_json.get("stop"):
                route.fulfill(json={})
            else:
                held.append(route)

        with self.session(route=("**/api/usages", hold_start)) as page:
            open_module(page, CALLER)
            self.at(page, 3, "Валюты")
            with page.expect_request("**/api/usages") as start:
                page.keyboard.press("Shift+F12")
            self.assertEqual(start.value.post_data_json["wait"], 0)
            with page.expect_response("**/api/usages"):
                page.click("#usageStop")
            with page.expect_request(lambda r: r.url.endswith("/api/usages") and r.post_data_json.get("stop")) as stop:
                held[0].fulfill(json=dict(state="running", scanned=0, files=10))
            self.assertEqual(stop.value.post_data_json["searchId"], held[0].request.post_data_json["searchId"])
            expect(page.locator("#usageProgress")).to_have_text("Поиск остановлен")

    def test_menu_shortcuts_progress_and_stop(self):
        with self.session() as page:
            page.evaluate("""() => projects.post({settings:{bindings:{definition:"F6", findUsages:"Shift+F6",
                searchNext:"Shift+F7", formatBlock:"Ctrl+Alt+J", togglePipe:"Ctrl+Alt+U"},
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
            expect(page.locator("#usageList > details > summary")).to_have_count(5)
            self.assertEqual({s.split(" · ")[0] for s in page.locator("#usageList > details > summary").all_text_contents()},
                             {"Код", "Права", "Метаданные", "Запросы", "Возможно"})
            page.keyboard.press("Shift+F7")
            expect(page.locator("#usageList button").first).to_have_attribute("aria-current", "true")
            page.wait_for_function("editor.hasTextFocus() && editor.getSelection()?.startLineNumber === 3")
            self.at(page, 3, "Валюты")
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
            expect(page.locator("#usageProgress")).to_have_text("Поиск остановлен")
            for route in held:
                route.fulfill(json=dict(state="done", results=[], total=0, files=10))
            page.unroute("**/api/usages")
            page.route("**/api/usages", lambda route: route.fulfill(json=dict(
                state="done", total=1234, results=[dict(path=CALLER, line=3, column=17, match="Валюты", text="Валюты", kind="код", group="Код")],
                groups={"Код": 1234}, hasMore=True, nextOffset=1, files=10, unreadTotal=2)))
            page.click("#usageRepeat")
            expect(page.locator("#usageStatus")).to_contain_text("Показаны первые 1 из 1234")
            expect(page.locator("#usageStatus")).to_contain_text("Не удалось прочитать — 2")
