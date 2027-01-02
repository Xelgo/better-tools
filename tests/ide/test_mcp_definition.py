"""Definition lookups from saved BSL through the MCP tool and IDE reader."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_forms import descriptor, name, project, write
from test_mcp_modules import McpArea, PURPOSE, method


class McpDefinition(McpArea):
    def setUp(self):
        super().setUp()
        self.base = self.folder / "Конфигурация"
        self.extension = self.folder / "Расширение"
        self.common, self.target, self.local = name(), name(), name()
        data = project(self.base, extra=f"<CommonModule>{self.common}</CommonModule>")
        self.form = data["path"] + "/Ext/Form/Module.bsl"
        self.manager = f"Documents/{data['doc']}/Ext/ManagerModule.bsl"
        document = data["doc"]
        self.attach("configuration", self.base)
        write(self.extension, "Configuration.xml", descriptor("Configuration", name(),
              f"<CommonModule>{self.common}</CommonModule><Document>{document}</Document>", PURPOSE))
        for rel in (f"Documents/{document}.xml", data["path"] + ".xml", data["path"] + "/Ext/Form.xml"):
            write(self.extension, rel, (self.base / rel).read_text("utf-8-sig"))
        self.attach("extension", self.extension, owner="main")
        self.module = f"CommonModules/{self.common}/Ext/Module.bsl"
        self.metadata = f"CommonModules/{self.common}.xml"
        for root in (self.base, self.extension):
            write(root, self.metadata, descriptor("CommonModule", self.common))
            write(root, self.module, "\n" * (1 if root == self.extension else 0) + method(self.target))
            write(root, self.form, method(self.local) + method(name(), f"{self.common}.{self.target}();\n"))

    def position(self, root, source, method_name, line):
        text = (root / source).read_text("utf-8-sig").split("\n")[line - 1]
        return len(text[:text.index(method_name)].encode("utf-16-le")) // 2 + 1

    def lookup(self, root, line, method_name=None, source=None):
        source = source or self.form
        column = self.position(root, source, method_name or self.target, line)
        return self.ask("find_definition", root.name, modulePath=source, line=line, column=column)

    def found(self, root, module, line):
        return dict(state="found", definition=dict(project=root.name, modulePath=module, line=line))

    def test_same_names_in_configuration_and_extension(self):
        for root, line in ((self.base, 1), (self.extension, 2)):
            with self.subTest(project=root.name):
                self.assertEqual(self.lookup(root, 4), self.found(root, self.module, line))
        reply = self.ask("find_usages", self.base.name, modulePath=self.module, method=self.target)
        self.assertTrue(reply["declared"])
        self.assertIn((self.base.name, self.form, 4), {(r["project"], r["path"], r["line"]) for r in reply["results"]})

    def test_lone_cr_keeps_usage_address(self):
        # #649: CR LF, a lone CR and LF each end a line, so an address from find_usages works in every tool.
        caller, callee = name(), name()
        lines = ["", "&НаКлиенте", f"Процедура {caller}(Команда)", f'\tТекст = "😀"; {callee}();',
                 '\tСообщить("Готово");', "КонецПроцедуры", "", "&НаСервере", f"Процедура {callee}()",
                 '\tСообщить("Выполнено");', "КонецПроцедуры", ""]
        column = len(lines[3][:lines[3].index(callee)].encode("utf-16-le")) // 2 + 1
        rest = ["\r\n"] * 10
        for case, breaks in (("CR LF", ["\r\n", *rest]), ("first CR", ["\r", *rest]),
                             ("several CR", ["\r", "\r\n", "\r", "\n", "\r\n", "\r",
                                             "\r\n", "\n", "\r", "\r\n", "\r"]),
                             ("first LF", ["\n", *rest])):
            with self.subTest(case=case):
                text = "".join(line + eol for line, eol in zip(lines, breaks)) + lines[-1]
                (self.base / self.form).write_bytes(b"\xef\xbb\xbf" + text.encode())
                usages = self.ask("find_usages", self.base.name, modulePath=self.form, method=callee)
                calls = [(r["line"], r["column"]) for r in usages["results"]
                         if r["path"] == self.form and r.get("method") == caller]
                self.assertEqual(calls, [(4, column)])
                read = self.ask("read_module_source", self.base.name, modulePath=self.form, startLine=4, endLine=4)
                self.assertEqual(read["source"], lines[3])
                self.assertEqual(self.ask("find_definition", self.base.name, modulePath=self.form, line=4,
                                          column=column), self.found(self.base, self.form, 9))
                structure = self.ask("get_module_structure", self.base.name, modulePath=self.form)
                self.assertEqual([(m["name"], m["line"]) for m in structure["methods"]], [(caller, 3), (callee, 9)])

    def test_usage_in_method_immediately_after_cr(self):
        text = f"// Комментарий\rПроцедура Б()\r\n\t{self.target}();\r\nКонецПроцедуры\n" + method(self.target)
        (self.base / self.form).write_bytes(text.encode())
        found = self.ask("find_usages", self.base.name, modulePath=self.form, method=self.target)
        self.assertEqual([(r["line"], r["column"], r["method"]) for r in found["results"]
                          if r["project"] == self.base.name and r["path"] == self.form], [(3, 2, "Б")])

    def test_local_self_and_manager_calls(self):
        doc = self.manager.split("/")[1]
        write(self.base, self.manager, "&НаСервере\n" + method(self.target))
        write(self.base, self.form, method(self.local) + method(name(),
              f"\tТекст = \"😀\"; {self.local}();\nЭтаФорма.{self.local}();\n"
              f"ЭтотОбъект.{self.local}();\nDocuments.{doc}.\n{self.target}();\n"))
        for line in (4, 5, 6):
            self.assertEqual(self.lookup(self.base, line, self.local), self.found(self.base, self.form, 1))
        self.assertEqual(self.lookup(self.base, 8), self.found(self.base, self.manager, 2))

    def test_borrowed_module_falls_back_to_base(self):
        write(self.extension, self.metadata, descriptor("CommonModule", self.common, properties=
              "<ObjectBelonging>Adopted</ObjectBelonging>"))
        write(self.extension, self.module, method(name()))
        self.assertEqual(self.lookup(self.extension, 4), self.found(self.base, self.module, 1))

    def test_hidden_extension_and_visible_context(self):
        extra = name()
        path = f"CommonModules/{extra}/Ext/Module.bsl"
        write(self.extension, self.form, method(name(), f"{extra}.{self.target}();\n"))
        self.assertEqual(self.lookup(self.extension, 2), dict(state="not_found"))
        ids = []
        for label in ("Видимое", "Второе"):
            sibling = self.folder / label
            write(sibling, "Configuration.xml", descriptor("Configuration", name(),
                  f"<CommonModule>{extra}</CommonModule>", PURPOSE))
            write(sibling, f"CommonModules/{extra}.xml", descriptor("CommonModule", extra))
            write(sibling, path, method(self.target))
            ids.append(self.attach("extension", sibling, owner="main"))
        source = next(p["id"] for p in self.ws.state["projects"] if p["label"] == self.extension.name)
        self.assertEqual(self.lookup(self.extension, 2), dict(state="not_found"))
        self.ws.change(dict(op="projectContext", id=source, visibleExtensions=ids[:1],
                            revision=self.ws.state["revision"]))
        self.assertEqual(self.lookup(self.extension, 2), self.found(self.folder / "Видимое", path, 1))
        self.ws.change(dict(op="projectContext", id=source, visibleExtensions=ids,
                            revision=self.ws.state["revision"]))
        self.assertEqual(self.lookup(self.extension, 2), dict(state="ambiguous", candidates=[
            dict(project=label, modulePath=path, line=1) for label in ("Видимое", "Второе")]))

    def test_comments_strings_shadowing_and_missing_export(self):
        call = f"{self.common}.{self.target}()"
        write(self.base, self.module, method(self.target).replace(" Экспорт", ""))
        write(self.base, self.form, method(self.target) + method(name(),
              f"{call};\n// {call};\nСообщить(\"{call}\");\nТекст = \"\n|{call}\";\n{self.local}.{self.target}();\n"))
        for line in (4, 5, 6, 8, 9):
            with self.subTest(line=line):
                self.assertEqual(self.lookup(self.base, line), dict(state="not_found"))
        write(self.base, self.module, method(self.target))
        write(self.base, self.form, method(name(), f"{call};\n").replace("() Экспорт", f"({self.common}) Экспорт", 1))
        self.assertEqual(self.lookup(self.base, 2), dict(state="not_found"))

    def test_ambiguous_declarations(self):
        write(self.extension, self.module, f"#Если Сервер Тогда\n{method(self.target)}"
              f"#Иначе\n{method(self.target)}#КонецЕсли\n")
        self.assertEqual(self.lookup(self.extension, 4), dict(state="ambiguous", candidates=[
            dict(project=self.extension.name, modulePath=self.module, line=line) for line in (2, 5)]))

    def test_invalid_positions_and_wrong_project_path(self):
        for line, column, field in ((0, 1, "line"), (1, 0, "column"), (1.5, 1, "line")):
            reply = self.ask("find_definition", self.base.name, modulePath=self.form, line=line, column=column)
            self.assertEqual(reply, dict(refused=[field]))
        for line, column in ((100, 1), (4, 999)):
            self.assertIn("error", self.ask("find_definition", self.base.name, modulePath=self.form,
                                            line=line, column=column))
        write(self.base, self.form, method(name(), "Сообщить(\"😀\");\n"))
        column = self.position(self.base, self.form, "😀", 2)
        self.assertIn("UTF-16", self.ask("find_definition", self.base.name, modulePath=self.form,
                                        line=2, column=column + 1)["error"])
        self.assertIn("error", self.ask("find_definition", self.base.name, modulePath="../Расширение/" + self.form,
                                        line=1, column=1))
