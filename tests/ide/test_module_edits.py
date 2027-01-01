"""Method edits in the current Monaco model and the module comparison."""

from test_module_panel import Browser, descriptor, expect, open_module, write
from form_commands import handler_source
from module_methods import edit


def insertions():
    """@ marks insertion, ^ the generic MCP position when the editor prefers an event region."""
    a = "Процедура А()\nКонецПроцедуры"
    b = "Процедура Б()\nКонецПроцедуры"
    server, client, end = "#Если Сервер Тогда", "#Если Клиент Тогда", "#КонецЕсли"
    other = "#ИначеЕсли Клиент Тогда"
    events = "#Область ОбработчикиСобытий"
    close = "#КонецОбласти"
    fallback = f"#Иначе\nВызватьИсключение 1;\n{end}"
    for marked in (
        "@",
        "// Модуль\n@",
        "@\nХ = 1;",
        "@\n// Начало\nХ = 1;\n",
        "Перем Х;\n@",
        "&НаКлиенте\nПерем Х;\n@\nХ = 1;",
        "&AtClient Var X;\n@\n// Init\nX = 2;",
        f"{server}\nПерем Х;\n@\nХ = 1;\n{end}",
        f"{server}\nПерем Х;\n@\nХ = 1;\n#Иначе\nВызватьИсключение 1;\n{end}",
        f"{server}\nПерем Х;\n{b}// Б\n@\n{end}",
        f"{server}\nПерем Х;\n{end}\n@\nХ = 1;",
        f"Перем Х;\n@\n{client}\nХ = 1;\n{end}",
        f"{server}\nПерем Х;\n@\n#Иначе\nХ = 1;\n{end}",
        f"{server}\nПерем Х;\n#Иначе\nПерем У;\n@\nУ = 1;\n{end}",
        f"{server}\nПерем Х;\n#Иначе\nПерем У;\n{end}\n@\nХ = 1;",
        f"{server}\n{a}\n#Иначе\n{b}\n{end}\n@",
        f"{server}\n{a}\n{other}\n{b}\n{end}\n@\nХ = 1;",
        f"{server}\n{a}\n{other}\n{b}\n{end}\n@",
        f"{server}\n{a}\n@\n{other}\nХ = 1;\n#Иначе\nХ = 2;\n{end}",
        f"@\n{server}\nХ = 1;\n#Иначе\nХ = 2;\n{end}",
        f"@\n// Запуск\n{client}\nХ = 1;\n{end}",
        f"{server}\n#Область Р\n#КонецОбласти\n@\n#Иначе\nХ = 1;\n{end}",
        f"{server}\n{a}\n{client}\n{b}\n{end}\n@\n#Иначе\nХ = 1;\n{end}",
        f"{server}\nПерем Х;\n@\n{server}\nХ = 1;\n{end}\n{end}",
        f"{server}\n{a}\n{end}\n{client}\n{b}\n{end}\n@",
        f"{server}\n{a}\n{end}\n@\n{client}\nХ = 1;\n{end}",
        f"#Область Р\n{client}\n{a}\n{end}\n@\n#КонецОбласти\nХ = 1;",
        f"{client}\n#Область Р\n{a}\n#КонецОбласти\n{end}\n@\nХ = 1;",
        "#Область Р\nПерем Х;\n@\n// Тело\nХ = 1;\n#КонецОбласти",
        f"{client}\n&НаКлиенте\nАсинх {a}\n{end}// конец\n@\nХ = 1;",
        "#If Server Then\nProcedure First()\nEndProcedure\n#ElsIf Client Then\n"
        "&AtClient\nAsync Procedure RunClient()\nEndProcedure// end\n#EndIf\n@",
        "#If Server Then\r\nVar X;\r\n@\r\nX = 1;\r\n#EndIf\r\n",
        '#Region Test\nFunction F()\nReturn "#EndIf";\nEndFunction\n@\n#EndRegion',
        f"{a}\n@\n// КонецПроцедуры\nХ = \"#Если\";",
        f"{client}\n#Область ОбработчикиСобытий\n{b}\n#КонецОбласти\n{end}\n@\nХ = 1;",
        "#Область ОбработчикиСобытий\nПерем Х;\n@\nХ = 1;\n#КонецОбласти",
        f"{server}\nПерем Х;\n{events}\n@\n{a}\n{close}\n#Область Служебные\n{b}\n^\n{close}\n{fallback}",
        f"#If Server Then\n#Region EventHandlers\n@\n{a}\n#EndRegion\n{b}\n^\n#EndIf",
        f"{events}Формы\n@\n&НаКлиенте\nПроцедура А()\n{client}\nХ = 1;\n{end}\nКонецПроцедуры\n{close}\n{b}\n^",
        f"{events}\n@\n{close}\n{a}\n{client}\n{b}\n{end}\n^",
        f"{server}\n{server}\n{events}\n@\n{a}\n{close}\n{end}\n^\n{fallback}",
        f"{a}\n{client}\n{events}\n{b}\n{close}\n{end}\n@",
        f"{server}\n{events}\n{a}\n{close}\n#Иначе\n{b}\n{end}\n@",
        f"{server}\n{a}\n@\n#Иначе\n{events}\n{close}\nВызватьИсключение 1;\n{end}",
        f"{server}\n{events}\n{a}\n{close}\n{end}\n{events}Формы\n@\n{b}\n^\n{close}",
        f"{server}\n{events}\n{close}\nПерем Х;\n{a}\n@\n{end}",
        f"{server}\n{events}\n@\n{close}\n^\n{end}",
        f"{server}\n{events}\n@\n{close}\n^\n{fallback}",
        f"{server}\n#Область Служебные\n{close}\n@\n{end}",
        f"{server}\n@\n{end}",
        f"{server}\n@\n#Иначе\n{end}",
        f"{server}\nПерем Х;\n@\n{end}",
        f"{server}\n{end}\n{client}\n{end}\n@",
        f"{server}\nПерем Х; Х = 1;\n{end}",
        f"{a}\nПерем Х;\nХ = 1;",
        f"{client}\n#Область ОбработчикиСобытий\n{a}\n#КонецОбласти",
        f"{a}\n{client}\n{b}\nХ = 1;\n{end}",
        f"{server}\n{a}\n#Иначе\n{b}\nХ = 1;\n{end}",
        f"{client}\nХ = 1;\n#Иначе\nПерем Х;\n{end}",
        f"{server}\n{a}",
        f"{client}\nПерем Х;\nХ = 1;",
        f"{client}\n#Область Р\n{a}\n{end}\n#КонецОбласти",
        f"#Область Р\n{server}\nХ = 1;\n#КонецОбласти\n{end}",
    ):
        eol = "\r\n" if "\r\n" in marked else "\n"
        lines = marked.split(eol)
        text = eol.join(line for line in lines if line not in ("@", "^"))
        editor = "\n".join(line for line in lines if line != "^") if "@" in lines else None
        mcp = "\n".join("@" if line == "^" else line for line in lines if line != "@") if "^" in lines else editor
        yield text, editor, mcp


class ModuleEdits(Browser):
    def test_explicit_ancestor(self):
        base = 'Процедура Обменять() Экспорт\n    Сообщить("Исходный");\nКонецПроцедуры\n'
        left = base.replace('Исходный', 'Проект') + '\nПроцедура ТолькоСлева()\nКонецПроцедуры\n'
        extra = '\n&НаСервере\nФункция ТолькоСправа()\n    Возврат 1;\nКонецФункции\n'
        right = base.replace('Исходный', 'Источник') + extra
        with self.session() as page:
            page.evaluate("""pair => openModuleMerge({ pair, row: { path: ["Модуль"] }, source: "Копия",
                mode: "skip", accept: result => {window.accepted = result.text} })""", dict(left=left, right=right))
            panel = page.locator("#moduleThreeWay")
            for attempt in range(2):
                page.set_input_files("#moduleAncestor", dict(name=f"base{attempt}.bsl", mimeType="text/plain",
                                                            buffer=base.replace("\n", "\r\n").encode("utf-8-sig")))
                expect(panel.locator("[role=status]")).to_contain_text("Не решено: 2")
                # Disposing the last diff editor breaks Monaco's shared hover service.
                # Keep the same view, but never retain the previous file's models.
                self.assertTrue(page.evaluate("""() => {
                    const view = monaco.editor.getDiffEditors().find(v =>
                        v.getContainerDomNode().closest("#moduleThreeWay"));
                    window.ancestorView ??= view;
                    window.ancestorPair = view.getModel();
                    return view === ancestorView;
                }"""))
                expect(panel.locator("[data-apply]")).to_be_disabled()
                expect(panel.locator("pre").nth(1)).to_contain_text("Исходный")
                panel.locator('[data-choice="2"]').click()
                panel.locator('[data-go="conflict"]').click()
                panel.locator('[data-choice="3"]').click()
                panel.locator('[data-go="-1"]').click()
                expect(panel.locator('[data-choice="2"]')).to_have_attribute("aria-pressed", "true")
                for col in ("0", "2", "1"):
                    panel.locator("select").select_option(col)
                    self.assertEqual(page.evaluate("ancestorPair.original.getValue()"), (left, base, right)[int(col)])
                if attempt:
                    panel.locator("[data-apply]").click()
                else:
                    panel.locator("[data-close]").click()
                    expect(page.locator("#moduleMode")).to_have_value("skip")
                expect(panel).to_have_count(0)
                self.assertTrue(page.evaluate("ancestorView.getModel() === null"))
                page.wait_for_function("ancestorPair.original.isDisposed() && ancestorPair.modified.isDisposed()")
            page.click("#moduleOK")
            self.assertEqual(page.evaluate("window.accepted"), left.replace("Проект", "Источник") + extra)

    def test_disjoint_changes(self):
        with self.session() as page:
            page.evaluate("""pair => openModuleMerge({ pair, row: { path: ["Модуль"] }, source: "Копия",
                mode: "skip", accept: result => {window.accepted = result.text} })""",
                          dict(left="a\nmiddle\nC", right="A\nmiddle\nc"))
            page.set_input_files("#moduleAncestor", dict(name="base.bsl", mimeType="text/plain", buffer=b"A\nmiddle\nC"))
            panel = page.locator("#moduleThreeWay")
            expect(panel.locator("[role=status]")).to_contain_text("Не решено: 0")
            panel.locator("[data-apply]").click()
            page.click("#moduleOK")
            self.assertEqual(page.evaluate("window.accepted"), "a\nmiddle\nc")

    def test_command_handler(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", "Проект",
              "<CommonCommand>Просмотр</CommonCommand><Catalog>Товары</Catalog>"))
        write(self.root, "CommonCommands/Просмотр.xml", descriptor("CommonCommand", "Просмотр"))
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары",
              '<Command uuid="11111111-2222-3333-4444-555555555555"><Properties><Name>Печать</Name></Properties></Command>'))
        common = "CommonCommands/Просмотр/Ext/CommandModule.bsl"
        local = "Catalogs/Товары/Commands/Печать/Ext/CommandModule.bsl"
        write(self.root, common, "")
        code = ("&НаКлиенте\nПроцедура ОбработкаКоманды(ПараметрКоманды, ПараметрыВыполненияКоманды)"
                "\n\t\nКонецПроцедуры\n")
        with self.session() as page:
            action = page.get_by_role("button", name="Вставить обработчик команды")
            for path in (common, local):
                open_module(page, path)
                expect(action).to_be_visible()
                self.assertFalse(page.evaluate("active.dirty"))
                self.assertEqual(page.evaluate("active.model.getValue()"), "")
                action.click()
                expect(action).to_be_hidden()
                self.assertEqual(page.evaluate("active.model.getValue()").replace("\r\n", "\n"), code)
                self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 3)
                page.keyboard.press("ControlOrMeta+z")
                expect(action).to_be_visible()
                self.assertEqual(page.evaluate("active.model.getValue()"), "")
                action.click()
                page.click("#save")
                page.wait_for_function("!active.saving && !active.dirty")
                self.assertEqual((self.root / path).read_text("utf-8-sig"), code)

    def test_borrowed_command(self):
        ext = self.folder / "extension"
        write(ext, "Configuration.xml", descriptor(
            "Configuration", "Дополнение", "<CommonCommand>Просмотр</CommonCommand><CommonCommand>Доп_Отчёт</CommonCommand>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(ext, "CommonCommands/Просмотр.xml", descriptor(
            "CommonCommand", "Просмотр", properties="<ObjectBelonging>Adopted</ObjectBelonging>"))
        write(ext, "CommonCommands/Доп_Отчёт.xml", descriptor("CommonCommand", "Доп_Отчёт"))
        with self.session() as page:
            prefix = page.evaluate("""async path => (await projects.post({
                op:"project", kind:"extension", owner:"main", path
            })).projects.at(-1).prefix""", str(ext))
            page.reload()
            action = page.locator("#commandHandler")
            open_module(page, prefix + "CommonCommands/Доп_Отчёт/Ext/CommandModule.bsl")
            expect(action).to_be_visible()
            open_module(page, prefix + "CommonCommands/Просмотр/Ext/CommandModule.bsl")
            self.assertEqual(page.evaluate("active.n.parent.extensionOrigin"), "borrowed")
            self.assertEqual(page.evaluate("active.model.getValue()"), "")
            expect(action).to_be_hidden()

    def test_same_insertion_in_editor_and_mcp(self):
        method = "Процедура Новая()\nКонецПроцедуры"

        def place(result):
            if result is None:
                return None
            before, after = result.replace("\r\n", "\n").split(method)
            return "\n".join(filter(None, (before.rstrip("\n"), "@", after.lstrip("\n"))))

        with self.session() as page:
            open_module(page)
            for text, expected, generic in insertions():
                with self.subTest(text=text):
                    js = page.evaluate(r"""([text, method]) => {
                        editor.setValue(text);
                        try {
                            moduleEvents.insertMethod(editor, editor.getModel(), method.split("\n"));
                            return editor.getValue();
                        } catch (e) {
                            if (!e.message.includes("место") || editor.getValue() !== text) throw e;
                            return null;
                        }
                    }""", [text, method])
                    try:
                        py = edit(text.encode(), dict(action="add", name="Новая", source=method))[0].decode()
                    except ValueError:
                        py = None
                    self.assertEqual((place(js), place(py)), (expected, generic))

    def test_form_handler_refuses_to_append_after_initialization(self):
        from language import using

        text = "Процедура А()\nКонецПроцедуры\n#Если Клиент Тогда\nПроцедура Б()\nКонецПроцедуры\nХ = 1;\n#КонецЕсли"
        with self.assertRaisesRegex(ValueError, "до кода тела"):
            handler_source(text.encode(), "Новая", True, "НаКлиенте", "")
        with using("en"), self.assertRaisesRegex(ValueError, "module initialization code"):
            handler_source(text.encode(), "Новая", True, "НаКлиенте", "")

    def test_priority_adds_methods_after_variables(self):
        method = "Процедура Б()\nКонецПроцедуры"
        with self.session() as page:
            for head in ("&НаКлиенте\nПерем П;", "&AtClient Var P;", "#Область Р\nПерем П;\n#КонецОбласти"):
                with self.subTest(head=head):
                    page.evaluate("""pair => openModuleMerge({ pair, row: { path: ["Модуль"] },
                        source: "Копия", mode: "skip" })""", {"left": head, "right": method})
                    page.select_option("#moduleMode", "preferLeft")
                    result = page.evaluate("""() => monaco.editor.getEditors().find(e =>
                        e.getDomNode()?.closest('#moduleResult')).getModel().getLinesContent()""")
                    self.assertEqual("\n".join(result), head + "\n\n" + method + "\n")
                    page.click("#moduleCancel")

    def test_priority_refuses_ambiguous_directives(self):
        method = "Процедура Б()\nКонецПроцедуры"
        with self.session() as page:
            for other in (
                "&НаКлиенте " + method,
                "&НаКлиенте Процедура А() КонецПроцедуры\n" + method,
                "Процедура А()\nКонецПроцедуры\n&AtServer Async Function B()\nEndFunction",
                "&НаКлиенте\n#Область Методы\n" + method + "\n#КонецОбласти",
                '&Вместо(\n"Б")\n' + method,
            ):
                page.evaluate("""pair => openModuleMerge({ pair, row: { path: ["Модуль"] },
                    source: "Копия", mode: "skip" })""", {"left": method, "right": other})
                for mode in ("preferLeft", "preferRight"):
                    with self.subTest(other=other, mode=mode):
                        page.select_option("#moduleMode", mode)
                        self.assertEqual(page.input_value("#moduleMode"), "skip")
                        self.assertIn("ручное объединение", page.text_content("#moduleHint"))
                page.click("#moduleCancel")

    def test_handler_and_conditional_compilation(self):
        first = "Процедура А()\nКонецПроцедуры"
        last = "#Если Клиент Тогда\nПроцедура Б()\nКонецПроцедуры\n#КонецЕсли"
        with self.session() as page:
            open_module(page)
            for before, after in (
                (first + "\n" + last, "А = 1;"),
                (last, "А = 1;"),
                ("#If Server Then\n" + first, "#Else\nRaise 1;\n#EndIf"),
                ("#If Server Then\n" + first + "\n" + last, "#Else\nRaise 1;\n#EndIf"),
                ("", "#Если Клиент Тогда\nА = 1;\n#КонецЕсли"),
            ):
                with self.subTest(before=before, after=after):
                    result = page.evaluate("""text => {
                        editor.setValue(text);
                        moduleEvents.insert(editor, editor.getModel(), {name: "Новая", args: ""});
                        return editor.getModel().getLinesContent();
                    }""", (before + "\n" if before else "") + after)
                    self.assertEqual("\n".join(result), (before + "\n\n" if before else "")
                                     + "Процедура Новая()\n\t\nКонецПроцедуры\n\n" + after)
