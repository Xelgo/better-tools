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
    def test_settings_preflight(self):
        import app
        import bsl_settings
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(ws.close)
        request = dict(op="read", revision=ws.state["revision"])
        stamps = bsl_settings.command(ws, request)["stamps"]
        changes = dict.fromkeys(("", "main"), bsl_settings.HEADER | bsl_settings.DEFAULTS)
        access = os.access
        with patch.object(os, "access", side_effect=lambda path, mode:
                          False if Path(path).name == ".BetterTools" else access(path, mode)), \
                self.assertRaisesRegex(ValueError, "bsl-settings.json"):
            bsl_settings.command(ws, dict(request, op="save", changes=changes, stamps=stamps))
        self.assertEqual(bsl_settings.command(ws, request)["stamps"], stamps)

        write = bsl_settings.write_json

        def fail_project(path, data):
            if path.parent.name == ".BetterTools":
                raise PermissionError("denied")
            write(path, data)

        with patch.object(bsl_settings, "write_json", side_effect=fail_project):
            reply = bsl_settings.command(ws, dict(request, op="save", changes=changes, stamps=stamps))
        self.assertIn("denied", reply["saveError"])
        self.assertNotEqual(stamps[""], reply["stamps"][""])
        self.assertEqual(stamps["main"], reply["stamps"]["main"])
        retry = bsl_settings.command(ws, dict(request, op="save", changes=changes, stamps=reply["stamps"]))
        self.assertNotIn("saveError", retry)

    def test_read_only_settings_file(self):
        import app
        import bsl_settings
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(ws.close)
        path = bsl_settings.location(ws)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(bsl_settings.HEADER))
        path.chmod(0o444)
        self.addCleanup(path.chmod, 0o644)
        request = dict(op="read", revision=ws.state["revision"])
        save = dict(request, op="save", stamps=bsl_settings.command(ws, request)["stamps"],
                    changes={"": bsl_settings.HEADER | bsl_settings.DEFAULTS})
        if os.name == "nt":
            with self.assertRaisesRegex(ValueError, "bsl-settings.json"):
                bsl_settings.command(ws, save)
        else:
            self.assertEqual(bsl_settings.command(ws, save)["saved"], [""])
            self.assertIn("validation", json.loads(path.read_bytes()))

    def test_analyzer_json_warning(self):
        (self.root / ".bsl-analyzer.json").write_bytes(b'{"diagnostics":{"parameters":42}}')
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "main")
            expect(page.locator("#wsDialog")).to_contain_text(".bsl-analyzer.json")
            expect(page.locator("#wsDialog")).to_contain_text("diagnostics.parameters")

    def test_retry_partial_settings_save(self):
        (self.root / ".bsl-analyzer.json").write_bytes(b'{"language":"en"}')
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "")
            page.click("#bslValidation")
            page.fill("#bslName", "IDE profile")
            page.select_option("#bslScope", "main")
            page.uncheck("#bslInherited")
            page.fill("#bslName", "Project profile")
            path = self.root / ".BetterTools/bsl-settings.json"
            def fail_second(route):
                request = route.request.post_data_json
                request["changes"].pop("main")
                response = route.fetch(post_data=json.dumps(request))
                route.fulfill(json=dict(response.json(), saveError="denied"))

            page.route("**/api/bsl-settings", fail_second, times=1)
            page.click("#wsApply")
            expect(page.locator("#wsError")).not_to_be_empty()
            expect(page.locator("#bslName")).to_have_value("Project profile")
            expect(page.locator("#wsDialog")).to_contain_text("language")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.assertEqual(json.loads(path.read_bytes())["validation"]["profiles"][0]["name"], "Project profile")
    def test_two_settings_windows(self):
        import app
        import bsl_settings
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(ws.close)
        for key in ("", "main"):
            with self.subTest(key=key):
                request = dict(op="read", revision=ws.state["revision"])
                first, second = [bsl_settings.command(ws, request) for _ in range(2)]
                data = dict(bsl_settings.HEADER, validation=bsl_settings.DEFAULTS["validation"])
                bsl_settings.command(ws, dict(request, op="save", changes={key: data}, stamps=first.get("stamps")))
                with self.assertRaisesRegex(ValueError, "bsl-settings.json"):
                    bsl_settings.command(ws, dict(request, op="save", changes={key: bsl_settings.HEADER},
                                                  stamps=second.get("stamps")))
                self.assertEqual(bsl_settings.command(ws, request)["scopes"][key], data)

    def test_broken_settings_reset(self):
        path = self.root / ".BetterTools/bsl-settings.json"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"{")
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            expect(page.locator("#bslScope")).to_be_visible()
            expect(page.locator("#wsDialog")).to_contain_text(str(path.resolve()))
            self.assertEqual(path.read_bytes(), b"{")
            page.get_by_text("Сбросить настройки файла").click()
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            self.assertEqual(json.loads(path.read_bytes())["version"], 1)
            backup, = self.root.glob(".metadata/BetterTools/bsl-settings/*/bsl-settings.json")
            self.assertEqual(backup.read_bytes(), b"{")
            expect(page.locator("#status")).to_contain_text(str(backup.resolve()))

    def test_newer_settings_stay_on_disk(self):
        import app
        import bsl_settings
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(ws.close)
        request = dict(op="read", revision=ws.state["revision"])
        path = bsl_settings.location(ws)
        path.parent.mkdir(exist_ok=True, parents=True)
        for extra in [dict(future=1), dict(formatting=dict(future=True)),
                      dict(validation=dict(profiles=[dict(name="Test", rules={"FutureRule": True})])),
                      dict(validation=dict(profiles=[dict(name="Test", parameters={"LineLength": {"future": 1}})]))]:
            with self.subTest(extra=extra):
                raw = json.dumps(bsl_settings.HEADER | extra).encode()
                path.write_bytes(raw)
                state = bsl_settings.command(ws, request)
                self.assertNotIn("", state["errors"])
                with self.assertRaisesRegex(ValueError, "неизвестные параметры"):
                    bsl_settings.command(ws, dict(request, op="save", stamps=state["stamps"],
                        changes={"": bsl_settings.HEADER | bsl_settings.DEFAULTS}))
                self.assertEqual(path.read_bytes(), raw)

    def test_partial_settings(self):
        import bsl_settings
        path = self.root / ".BetterTools/bsl-settings.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(dict(bsl_settings.HEADER, future=1, formatting=dict(tabSize=3, extra=1),
            validation=dict(profiles=[dict(name="Old", rules={"Future": False, "LineLength": False},
                parameters={"LineLength": {"future": 1, "maxLineLength": 150}})]))), "utf8")
        data = bsl_settings.read(None, dict(id="main", path=str(self.root.resolve()), kind="configuration"))
        self.assertEqual(data["formatting"], dict(bsl_settings.DEFAULTS["formatting"], tabSize=3))
        self.assertEqual(bsl_settings.profile(data), dict(name="Old", rules={"LineLength": False},
                         parameters={"LineLength": {"maxLineLength": 150}}))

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
        reply = bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={"main": local}))
        self.assertTrue(reply["main"]["recheck"])
        self.assertFalse(reply["main"]["restart"])
        self.assertIs(original, ws.language(dump))
        self.assertEqual(off.keys() & codes(), {"LineLength"})
        local["validation"]["profiles"][0].update(
            parameters={"LineLength": {"maxLineLength": 250, "excludeTrailingComments": True}})
        bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={"main": local}))
        self.assertNotIn("LineLength", codes())
        local["validation"]["profiles"][0]["parameters"]["LineLength"]["maxLineLength"] = 100
        bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={"main": local}))
        self.assertIn("LineLength", codes())
        original = ws.language(dump)
        local["validation"]["profiles"][0]["severity"] = {"LineLength": 4}
        result = bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={"main": local}))
        self.assertFalse(result["main"]["restart"])
        self.assertIs(original, ws.language(dump))
        items = original.assist(dict(action="diagnostic", path=COMMON, text=text))["items"]
        self.assertEqual({item["severity"] for item in items if item["code"] == "LineLength"}, {4})
        for rules in (off, {}):
            data = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[dict(name="Check", rules=rules)]))
            result = bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={"main": data}))
            self.assertTrue(result["main"]["restart"])
            self.assertEqual(off.keys() & codes(), set() if rules else off.keys())

    def test_format_external_with_extensions(self):
        from check_bsl_extension import update_project
        from project_setup import external_xml
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", "",
              "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        write(self.folder, "processor.xml", external_xml("processor", "processor"))
        rel = "processor/Ext/ObjectModule.bsl"
        write(self.folder, rel, "Процедура Тест()\nВызов();\nКонецПроцедуры\n")
        calls = []

        def analyzer(route):
            body = route.request.post_data_json
            calls.append((body["action"], body.get("path"), body.get("refresh")))
            route.fulfill(json=dict(state="ready", diagnostics=True, items=[]))

        with self.session(route=("**/api/bsl", analyzer)) as page:
            url = page.evaluate("location.origin")
            extension = update_project(page, url, addon, kind="extension", owner="main")
            key = update_project(page, url, self.folder / "processor.xml", kind="external", owner="main")
            page.reload()
            page.wait_for_selector("#tree .row")
            page.evaluate("([id, ext]) => projects.post({op:'projectContext', id, visibleExtensions:[ext]})",
                          [key, extension])
            page.reload()
            path = f"@{key}/{rel}"
            with page.expect_request(lambda req: req.url.endswith("/api/bsl") and
                                     req.post_data_json.get("action") == "diagnostic"):
                open_module(page, path)
            page.evaluate("""() => {
                const changed = bslDiagnostics.filesChanged;
                window.seenChanges = [];
                bslDiagnostics.filesChanged = paths => {
                    seenChanges.push(...paths);
                    return changed(paths);
                };
                editor.focus();
            }""")
            calls.clear()
            with page.expect_request(lambda req: req.url.endswith("/api/bsl") and
                                     req.post_data_json.get("action") == "diagnostic"):
                page.keyboard.press("Alt+Shift+KeyF")
                self.assertTrue(page.evaluate("active.dirty"))
                page.evaluate("autosave()")
            self.assertFalse(page.evaluate("active.dirty"))
            page.wait_for_function("path => seenChanges.includes(path)", arg=path, timeout=6000)
            self.assertEqual(calls, [("diagnostic", path, None)])
            version = page.evaluate("active.model.getVersionId()")
            page.keyboard.press("Alt+Shift+KeyF")
            self.assertEqual(page.evaluate("active.model.getVersionId()"), version)
            self.assertFalse(page.evaluate("active.dirty"))
            with page.expect_request(lambda req: req.url.endswith("/api/bsl") and
                                     req.post_data_json.get("action") == "diagnostic"):
                page.keyboard.press("ControlOrMeta+Z")
            self.assertTrue(page.evaluate("active.dirty"))
            self.assertEqual(calls, [("diagnostic", path, None)] * 2)
            # A dependency change still rebuilds the context of the external object.
            with page.expect_request(lambda req: req.url.endswith("/api/bsl") and
                                     req.post_data_json.get("refresh") is True):
                with (addon / "Configuration.xml").open("ab") as descriptor_file:
                    descriptor_file.write(b"\n")

    def test_custom_format_breakpoint(self):
        import bsl_settings
        source = "Процедура Тест()\n" + "".join(f"\tА = {i};\n" for i in range(250)) + "КонецПроцедуры\n"
        write(self.root, COMMON, source)
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""fmt => {
                projects.forPath(active.path).project.bslFormatting = fmt;
                bslIndents.configure(active);
                jumpLine(248);
                editor.focus();
            }""", dict(bsl_settings.DEFAULTS["formatting"], mode="custom", spaces=True, tabSize=4))
            page.keyboard.press("F9")
            points = """() => editor.getModel().getAllDecorations()
                .filter(d => d.options.glyphMarginClassName?.includes("dbgPlain")).map(d => d.range.startLineNumber)"""
            page.wait_for_function("() => (" + points + ")().length === 1")
            self.assertEqual(page.evaluate(points), [248])
            page.keyboard.press("Alt+Shift+f")
            page.wait_for_function("editor.getModel().getLineContent(248) === '    А = 246;'")
            self.assertEqual(page.evaluate(points), [248])
            page.evaluate("editor.getModel().undo()")
            self.assertEqual(page.evaluate(points), [248])
            page.evaluate("editor.getModel().redo()")
            self.assertEqual(page.evaluate(points), [248])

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

    def test_parameters_and_preview(self):
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "main")
            box = page.locator("#wsDialog").bounding_box()
            page.click('[data-section="keys"]')
            self.assertEqual(page.locator("#wsDialog").bounding_box(), box)
            page.click('[data-section="modules"]')
            page.uncheck("#bslInherited")
            page.select_option("#bslMode", "custom")
            page.wait_for_function("""new Set([...document.querySelectorAll('#bslPreview span')]
                .map(el => getComputedStyle(el).color)).size >= 3""")
            page.click("#bslValidation")
            self.assertEqual(page.locator("#wsDialog").bounding_box(), box)
            page.fill("#bslSearch", "LineLength")
            field = page.locator('[data-param="maxLineLength"]')
            expect(field).to_be_disabled()
            page.uncheck("#bslInherited")
            expect(field).to_have_value("120")
            field.fill("175")
            page.check('[data-param="excludeTrailingComments"]')
            page.select_option("#bslSeverity", "1")
            page.click("#bslCopy")
            field.fill("225")
            page.select_option("#bslProfile", "0")
            expect(field).to_have_value("175")
            page.uncheck('[data-rule="LineLength"]')
            page.check('[data-rule="LineLength"]')
            expect(field).to_have_value("175")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            data = json.loads((self.root / ".BetterTools/bsl-settings.json").read_text("utf8"))
            profile = data["validation"]["profiles"][0]
            self.assertEqual(profile["parameters"]["LineLength"], dict(maxLineLength=175, excludeTrailingComments=True))
            self.assertEqual(profile["severity"], {"LineLength": 1})
            import bsl_settings
            self.assertTrue(bsl_settings.valid(data))
            for invalid in (False, 0, -5, "42", [], {}):
                profile["parameters"]["LineLength"]["maxLineLength"] = invalid
                self.assertFalse(bsl_settings.valid(data))

    def test_catalog_parameters_round_trip(self):
        import bsl_settings
        with self.session() as page:
            page.evaluate("ideSettings.open('modules')")
            page.select_option("#bslScope", "")
            page.click("#bslValidation")
            # Every catalog entry, including local rules, has a level. Enumerate the
            # actual controls so a new rule can never silently miss its settings.
            actual = page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('[data-code]')]
                .filter(button => button.closest('#bslRuleList')).map(button => {
                    button.click();
                    if (!$('bslSeverity')) throw Error(button.dataset.code);
                    return [button.dataset.code, [...document.querySelectorAll('[data-param]')].map(i=>i.dataset.param)];
                }))""")
            self.assertEqual(actual, {code: list(bsl_settings.PARAMETERS.get(code, {})) for code in bsl_settings.RULES})
            page.fill("#bslSearch", "excludedMethods")
            page.fill('[data-param="excludedMethods"]', 'Метод\nДругой')
            page.fill("#bslSearch", "MagicNumber")
            page.fill('[data-param="authorizedNumbers"]', "1,2,3")
            page.evaluate("window.oneCSaveSettings = async (_, text) => { window.exportedBsl = text; return {}; }")
            page.click("#bslExport")
            data = page.wait_for_function("window.exportedBsl").json_value()
            page.select_option("#bslScope", "main")
            page.set_input_files("#bslSettingsFile", dict(name="rules.json", mimeType="application/json", buffer=data.encode()))
            expect(page.locator("#bslInherited")).not_to_be_checked()
            expect(page.locator('[data-param="authorizedNumbers"]')).to_have_value("1,2,3")
            page.click("#bslClearParams")
            page.fill("#bslSearch", "DuplicateStringLiteral")
            expect(page.locator('[data-param="excludedMethods"]')).to_have_value("Метод\nДругой")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            config = json.loads((self.root / ".BetterTools/bsl-settings.json").read_text("utf8"))
            self.assertEqual(bsl_settings.profile(config)["parameters"],
                             {"DuplicateStringLiteral": {"excludedMethods": ["Метод", "Другой"]}})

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
        bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={project["id"]: settings}))
        server = ws.language(ws.resolve(COMMON)[0])
        root = server._analysis_root()
        self.assertTrue(root.is_relative_to(ws.runtime))
        config_data = tomllib.loads((root / config.name).read_text("utf8"))
        self.assertEqual(config_data["extends"], config.resolve().as_posix())
        self.assertEqual(config_data["diagnostics"]["parameters"], {"LineLength": False})
        self.assertEqual(config.read_bytes(), original.encode())
        self.assertFalse((self.root / ".metadata").exists())
        self.assertFalse((self.root / ".build").exists())

    def test_threshold_respects_disabled_rule(self):
        import app
        import bsl_settings
        import tomllib
        from storage import workspace_scope
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(ws.close)
        self.enterContext(workspace_scope(ws))
        (self.root / "bsl-analyzer.toml").write_bytes(b"[diagnostics.parameters]\nLineLength = false\n")
        profile = dict(name="Local", rules={}, parameters={"LineLength": {"maxLineLength": 150}})
        settings = dict(bsl_settings.HEADER, validation=dict(selected=0, profiles=[profile]))
        request = dict(op="read", revision=ws.state["revision"])
        stamps = bsl_settings.command(ws, request).get("stamps")
        bsl_settings.command(ws, dict(request, op="save", changes={"": settings}, stamps=stamps))
        root = ws.language(ws.resolve(COMMON)[0])._analysis_root()
        params = tomllib.loads((root / "bsl-analyzer.toml").read_text("utf8"))["diagnostics"]["parameters"]
        self.assertIs(params["LineLength"], False)

    def test_all_native_parameters(self):
        import app
        import bsl_settings
        import tomllib
        from storage import workspace_scope
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        area = self.folder / "Workspace"
        area.mkdir()
        ws = app.Workspace(app.Dump(area))
        self.addCleanup(ws.close)
        self.enterContext(workspace_scope(ws))
        ws.change(dict(op="project", revision=ws.state["revision"], kind="configuration", path=str(self.root)))
        project = ws.state["projects"][0]
        parameters = {code: {key: spec[0] for key, spec in fields.items()}
                      for code, fields in bsl_settings.PARAMETERS.items()}
        self.assertLessEqual(parameters.keys(), bsl_settings.ANALYZER_CODES)
        parameters["BadWords"]["badWords"] = r'новый|слово\\"'
        prefs = dict(bsl_settings.HEADER, validation=dict(
            selected=0, profiles=[dict(name="All", rules={}, parameters=parameters)]))
        bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={project["id"]: prefs}))
        dump = ws.resolve(COMMON)[0]
        root = ws.language(dump)._analysis_root()
        parsed = tomllib.loads((root / "bsl-analyzer.toml").read_text("utf8"))["diagnostics"]["parameters"]
        for code, fields in parameters.items():
            self.assertEqual(parsed[code], fields)
        config = self.root / ".bsl-analyzer.json"
        original = b'{"diagnostics":{"parameters":{"LineLength":{"maxLineLength":160,"checkMethodDescription":false}}}}'
        config.write_bytes(original)
        prefs["validation"]["profiles"][0]["parameters"] = {"LineLength": {"maxLineLength": 175}}
        bsl_settings.command(ws, dict(op="save", revision=ws.state["revision"],
            stamps=bsl_settings.command(ws, dict(op="read", revision=ws.state["revision"]))["stamps"], changes={project["id"]: prefs}))
        root = ws.language(dump)._analysis_root()
        params = json.loads((root / config.name).read_text("utf8"))["diagnostics"]["parameters"]
        self.assertEqual(params, {"LineLength": {"maxLineLength": 175, "checkMethodDescription": False}})
        self.assertEqual(config.read_bytes(), original)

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
