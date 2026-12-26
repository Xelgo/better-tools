"""Method edits in the current Monaco model and the module comparison."""

from test_module_panel import Browser, open_module


class ModuleEdits(Browser):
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

    def test_borrow_finds_english_annotations(self):
        with self.session() as page:
            open_module(page)
            for call, word in (("instead", "Around"), ("controlled", "ChangeAndValidate")):
                with self.subTest(word=word):
                    text = f'&{word}("Read")\nProcedure Ext_Read()\nEndProcedure'
                    result = page.evaluate("""([text, call]) => {
                        editor.setValue(text);
                        moduleBorrow.insert(active, {name: "Read", kind: "Процедура", call,
                            args: [], parameters: "()", context: [], body: ""});
                        return editor.getModel().getLinesContent();
                    }""", [text, call])
                    self.assertEqual("\n".join(result), text)
