"""BSL settings across the reader, workspace and Monaco."""
import json
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_module_panel import Browser, COMMON, descriptor, expect, open_module, write
import module_rules


class ModulePreferences(Browser):
    def test_project_and_defaults(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonModule>Проверка</CommonModule>", "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/Проверка.xml", descriptor("CommonModule", "Проверка"))
        path = "CommonModules/Проверка/Ext/Module.bsl"
        original = 'процедура Тест()\nА = "если,  то"; // конецесли\nБ(1,2);\nконецпроцедуры\n'
        write(addon, path, original)
        write(self.root, COMMON, original)
        with self.session() as page:
            page.evaluate("""async path => {
                await projects.post({op:"project", path, kind:"extension", label:"Дополнение", owner:"main"});
                $("wsRefresh").click();
            }""", str(addon))
            key = page.wait_for_function("projects.nodes.find(n => n.label === 'Дополнение')?.workspaceId").json_value()
            open_module(page, COMMON)
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "")
            page.select_option("#bslMode", "custom")
            page.fill("#bslTabSize", "2")
            page.click('[data-format-tab="indent"]')
            page.check("#bslSpaces")
            page.evaluate("window.oneCSaveSettings = async (_, text) => { window.exportedBsl = text; return {}; }")
            page.click("#bslExport")
            data = page.wait_for_function("window.exportedBsl").json_value()
            page.select_option("#bslScope", key)
            page.set_input_files("#bslSettingsFile", dict(name="settings.json", mimeType="application/json", buffer=data.encode()))
            expect(page.locator("#bslInherited")).not_to_be_checked()
            page.fill("#bslTabSize", "3")
            page.click("#bslValidation")
            page.uncheck("#bslInherited")
            page.fill("#bslSearch", "LineLength")
            page.uncheck('[data-rule="LineLength"]')
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            for address, spaces in [(COMMON, 2), (f"@{key}/{path}", 3)]:
                if address != COMMON:
                    open_module(page, address)
                result = page.evaluate("""async () => {
                    const model = editor.getModel();
                    editor.setSelection(model.getFullModelRange());
                    await editor.getAction("one-c.formatBlock").run();
                    return model.getValue(monaco.editor.EndOfLinePreference.LF);
                }""")
                self.assertEqual(result, 'Процедура Тест()\n' + ' '*spaces + 'А = "если,  то"; // конецесли\n'
                                 + ' '*spaces + 'Б(1, 2);\nКонецПроцедуры\n')
                page.evaluate("editor.getModel().undo()")
                self.assertEqual(page.evaluate("editor.getModel().getValue(monaco.editor.EndOfLinePreference.LF)"), original)
            self.assertFalse((addon / ".metadata").exists())
            self.assertFalse((addon / ".build").exists())
            saved = json.loads((addon / ".BetterTools/bsl-settings.json").read_text("utf8"))
            self.assertEqual(saved["validation"]["profiles"][0]["rules"], {"LineLength": False})
            self.assertFalse((self.root / ".BetterTools/bsl-settings.json").exists())
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", key)
            expect(page.locator("#bslTabSize")).to_have_value("3")
            page.check("#bslInherited")
            expect(page.locator("#bslTabSize")).to_have_value("2")
            page.click("#wsCancel")

    @unittest.skipUnless(os.getenv("ONEC_BSL_ANALYZER"), "Set ONEC_BSL_ANALYZER to run the upstream LSP")
    def test_real_rules(self):
        import app
        import bsl_settings
        from storage import workspace_scope
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP=""))
        text = 'Процедура Тест()\n    А = "' + "я" * 200 + '";\n    Ждать Вызов();\nКонецПроцедуры\n'
        write(self.root, COMMON, text)
        # Exercise TOML inheritance without unpacking the installed 1C help on every clean test machine.
        (self.root / "bsl-analyzer.toml").write_bytes(b'[platform_help]\nsource = "bundled"\n')
        ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(ws.close)
        self.enterContext(workspace_scope(ws))
        dump = ws.resolve(COMMON)[0]

        def codes():
            server = ws.language(dump)
            until = time.monotonic() + 45
            while server.status()["state"] == "starting" and time.monotonic() < until:
                time.sleep(.05)
            self.assertEqual(server.state, "ready", server.status())
            self.assertTrue(Path(server.analysis_dir.name).is_relative_to(ws.runtime))
            return {r["code"] for r in server.assist(dict(action="diagnostic", path=COMMON, text=text))["items"]}

        off = {"LineLength": False, "AwaitOutsideAsync": False}
        self.assertTrue(off.keys() <= codes())
        original = ws.language(dump)
        local = dict(bsl_settings.HEADER, validation=dict(
            selected=0, profiles=[dict(name="Local", rules={"AwaitOutsideAsync": False})]))
        reply = bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"], changes={"main": local}))
        self.assertTrue(reply["main"]["recheck"])
        self.assertFalse(reply["main"]["restart"])
        self.assertIs(original, ws.language(dump))
        self.assertEqual(off.keys() & codes(), {"LineLength"})
        for rules in (off, {}):
            data = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[dict(name="Check", rules=rules)]))
            result = bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"], changes={"main": data}))
            self.assertTrue(result["main"]["restart"])
            self.assertEqual(off.keys() & codes(), set() if rules else off.keys())

    def test_custom_format(self):
        import bsl_settings
        with self.session() as page:
            def formatted(text, **choices):
                options = dict(bsl_settings.DEFAULTS["formatting"], mode="custom", spaces=True, tabSize=2)
                return page.evaluate(r"""([source, fmt]) => {
                    const run = s => bslFormatter.format(s.split("\n"), fmt).join("\n");
                    const once = run(source);
                    if (once !== run(once)) throw new Error("Not idempotent: " + once);
                    return once;
                }""", [text, options | choices])

            self.assertEqual(formatted("процедура А()\nх=Новый Запрос\n(Текст);\nконецпроцедуры",
                                       parentheses="always", relaxed=False),
                             "Процедура А()\n  х = Новый Запрос\n    (Текст);\nКонецПроцедуры")
            self.assertEqual(formatted('if True then\nX = New Query();\n\n\nF(,2,,);\nendif',
                                       minBlank=1, maxBlank=1, parentheses="never", keywords="upper",
                                       spaceEmpty=False, spaceAfterComma=False),
                             'IF TRUE THEN\n  X = NEW Query;\n\n  F(,2,,);\nENDIF;')
            self.assertEqual(formatted('Procedure M()\n#If Server Then\nX = New Query;\n#EndIf\nEndProcedure',
                                       indentMethod=False, flatDirectives=False, parentheses="always"),
                             'Procedure M()\n#If Server Then\n  X = New Query();\n#EndIf\nEndProcedure')
            literal = 'A = "если, ""тогда""\n| новый Запрос(), "; // если,0\n'
            self.assertEqual(formatted(literal, keywords="upper", parentheses="never"), literal)
            self.assertEqual(formatted('А = 3 // число', semicolon=False), 'А = 3 // число')
            self.assertEqual(formatted("A = B + C + D + E + F;", lineLength=20, binary="align"),
                             "A = B + C + D + E +\n    F;")
            self.assertEqual(formatted("Test(AAA, BBB, CCC, DDD);", lineLength=20, calls="align"),
                             "Test(AAA, BBB, CCC,\n     DDD);")
            source = "Procedure Test(AAA, BBB, CCC, DDD)\nEndProcedure"
            self.assertEqual(formatted(source, lineLength=20, parameters="none"), source)
            self.assertIn("\n  BBB", formatted(source, lineLength=20))

    def test_profiles_and_invalid_import(self):
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "main")
            page.click("#bslValidation")
            page.uncheck("#bslInherited")
            page.click("#bslCopy")
            page.fill("#bslName", "Быстрый")
            page.fill("#bslSearch", "AwaitOutsideAsync")
            page.click("#bslDisable")
            expect(page.locator('[data-rule="AwaitOutsideAsync"]')).not_to_be_checked()
            page.set_input_files("#bslSettingsFile", dict(name="settings.json", mimeType="application/json",
                                                          buffer=b'{"version":42}'))
            expect(page.locator("#bslResult")).to_contain_text("не изменены")
            expect(page.locator("#bslName")).to_have_value("Быстрый")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            saved = json.loads((self.root / ".BetterTools/bsl-settings.json").read_text("utf8"))
            self.assertEqual(saved["validation"], dict(selected=1, profiles=[
                dict(name="Default", rules={}), dict(name="Быстрый", rules={"AwaitOutsideAsync": False})]))
            self.assertNotIn("formatting", saved)

    def test_project_config_and_catalog(self):
        import app
        import bsl_settings
        from storage import workspace_scope
        import tomllib
        codes = Path(__file__).with_name("analyzer_rules.txt").read_text("utf8").splitlines()[1:]
        self.assertEqual(set(codes) | set(module_rules.CODES), bsl_settings.RULES.keys())
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        area = self.folder / "Workspace"
        area.mkdir()
        ws = app.Workspace(app.Dump(area))
        self.addCleanup(ws.close)
        self.enterContext(workspace_scope(ws))
        ws.change(dict(op="project", revision=ws.state["revision"], kind="configuration", path=str(self.root)))
        project = ws.state["projects"][0]
        config = self.root / "bsl-analyzer.toml"
        original = '[diagnostics.parameters]\nMagicNumber = false\n'
        config.write_bytes(original.encode())
        self.assertFalse(bsl_settings.activation(project)["MagicNumber"])
        settings = dict(bsl_settings.HEADER, validation=dict(
            selected=0, profiles=[dict(name="Local", rules=dict(LineLength=False))]))
        bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"], changes={project["id"]: settings}))
        server = ws.language(ws.resolve(COMMON)[0])
        root = server._analysis_root()
        self.assertTrue(root.is_relative_to(ws.runtime))
        config_data = tomllib.loads((root / config.name).read_text("utf8"))
        self.assertEqual(config_data["extends"], config.as_posix())
        self.assertEqual(config_data["diagnostics"]["parameters"], {"LineLength": False})
        self.assertEqual(config.read_bytes(), original.encode())
        self.assertFalse((self.root / ".metadata").exists())
        self.assertFalse((self.root / ".build").exists())

    def test_all_rules_off(self):
        requests = []

        def analyzer(route):
            action = route.request.post_data_json["action"]
            requests.append(action)
            route.fulfill(json=dict(state="ready", diagnostics=True, items=[]))

        with self.session(route=("**/api/bsl", analyzer)) as page:
            open_module(page, COMMON)
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "main")
            page.click("#bslValidation")
            page.uncheck("#bslInherited")
            page.click("#bslDisable")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.assertTrue(page.evaluate("projects.nodes[0].project.bslChecksDisabled"))
            self.assertIn("diagnostic", requests)
            requests.clear()
            page.evaluate("editor.getModel().setValue('А = 2;')")
            page.wait_for_timeout(700)
            self.assertNotIn("diagnostic", requests)
            page.evaluate("ideSettings.open('modules')")
            page.click("#bslValidation")
            page.check("#bslInherited")
            with page.expect_request(lambda r: r.url.endswith("/api/bsl") and
                                     r.post_data_json["action"] == "diagnostic"):
                page.click("#wsApply")

    def test_disabled_work(self):
        with patch.object(module_rules, "methods", side_effect=AssertionError), \
                patch.object(module_rules, "builtin_methods", side_effect=AssertionError):
            self.assertEqual(module_rules.check("Ждать Вызов();", COMMON, disabled=set(module_rules.CODES)), [])
