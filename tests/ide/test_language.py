"""Translations, initial response and reload of the workspace and native starter."""

import ast
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import test_module_panel as browser
import test_starter_analyzer as starter
import test_starter_look as look
from playwright.sync_api import expect

ROOT = browser.ROOT
READER = ROOT / "ide/packages/desktop/one-c"
WEB = READER / "web"
DESKTOP = READER.parent / "src/main/oneC"
STARTER = ROOT / "starter"
sys.path.insert(0, str(READER))
import language

CYRILLIC = re.compile("[а-яА-ЯёЁ]")
CALL = re.compile(r"""(?<!\w)tr(?:(?:!?|\.mark)\(|\.n\([^,\n]+,)\s*"""
                  r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')"""
                  r"""(?:\s*,\s*\{[^{}]*\}\s*,\s*["']([a-z-]+)["'])?""")
FIELD = re.compile(r"\{\w+\}")


def sources():
    yield WEB, list(WEB.glob("*.js"))
    yield READER, [*READER.glob("*.py"), *READER.glob("*.mjs"), *DESKTOP.glob("*.ts"),
                   ROOT / "packaging/ide.mjs", ROOT / "ide-core/src/bin/bt_git.rs"]
    yield STARTER, [STARTER / "window.js", STARTER / "workspace.py", *(STARTER / "native/src").glob("*.rs")]


def source(path):
    text = path.read_text("utf8")
    if path.suffix == ".rs":
        text = text.split("#[cfg(test)]")[0]
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("//", "# ", "/*", "* ")))


def keys(text):
    for match in CALL.finditer(text):
        if CYRILLIC.search(match[1]):
            yield language.translation_key(ast.literal_eval(match[1]), match[2])


def reader_keys():
    from properties import _CHOICE_MEANINGS
    for (_, label), meaning in _CHOICE_MEANINGS.items():
        yield language.translation_key(label, meaning)
    # Adjacent string literals form one Python key. Tables are looked up only when an answer is ready.
    for path in [*READER.glob("*.py"), Path(__file__).with_name("test_language_server.py")]:
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Call) and node.args:
                func = node.func
                method = getattr(func, "id", "") if isinstance(func, ast.Name) else ""
                if isinstance(func, ast.Attribute) and getattr(func.value, "id", "") == "tr":
                    method = func.attr
                if method in ("tr", "mark", "n", "shared"):
                    first = node.args[1 if method == "n" else 0]
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        yield language.translation_key(first.value, node.args[2].value if len(node.args) > 2 else None)
                if method == "_words" and path.name == "properties.py":
                    for line in node.args[0].value.strip().splitlines():
                        yield line.split(" ", 1)[1]
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if path.stem in {"configuration_fields", "web_service", "xml_schema", "metadata", "properties",
                             "object_kinds", "usages"} and CYRILLIC.search(node.value):
                # Only exact dictionary matches count here. Code, names and protocol keys are not required.
                if node.value in language.dictionary(""):
                    yield node.value
    for profile in json.loads((READER / "form_schema.json").read_text("utf8")).values():
        for values in [profile.get("labels", {}), *profile.get("enums", {}).values()]:
            for value in values.values():
                yield language.translation_key(value, "form" if value == "Группа" else None)


class Dictionaries(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Window checks need Node.js")
    def test_window_scripts(self):
        subprocess.run(["node", "tests/check_language_windows.cjs"], cwd=ROOT, check=True)

    def test_shared_translations(self):
        page, reader = language.dictionary("web"), language.dictionary("")
        self.assertEqual({key: (page[key], reader[key]) for key in page.keys() & reader.keys()
                          if page[key] != reader[key]}, {})
        for group in ("Основные", "Оформление", "Формы", "Поведение", "Данные"):
            self.assertIn(group, page)
        menu = re.findall(r'tr\.mark\([^)]+\)', source(WEB / "showPanel.js"))
        self.assertFalse(set(keys("\n".join(menu))) - reader.keys())
        self.assertEqual(reader["Определяемые типы"], "Type collections")
        self.assertEqual(reader["Перечисления"], "Enumerations")
        self.assertEqual(reader["определяемый тип"], "type collection")
        self.assertEqual(reader["Описание веб-сервиса"], "WSDL definition")
        self.assertEqual(reader["Русский"], "Russian")
        self.assertEqual(page["Включить возможность изменения"], "Enable editing")
        self.assertEqual(page["Загружено, но не применено к базе"], "Imported but not applied to the infobase")
        self.assertEqual(page["Без поддержки"], "Not under support")
        self.assertEqual(reader["Без поддержки"], "Not under support")
        self.assertEqual(page["Редактируются с сохранением поддержки"], "Editable, under support")
        self.assertEqual(reader["Редактируется с поддержкой"], "Editable, under support")

    def test_translator_name(self):
        for name in ("rights.js", "treeProperties.js"):
            with self.subTest(name=name):
                self.assertNotRegex(source(WEB / name), r"\b(?:let|const|var)\s+tr\b")

    def test_translations(self):
        for folder, files in sources():
            with self.subTest(folder=folder.name):
                used = {key for path in files if folder != READER or path.suffix != ".py"
                        for key in keys(source(path))}
                if folder == READER:
                    used.update(k for k in reader_keys() if CYRILLIC.search(k))
                if folder in (WEB, STARTER):
                    def collect(key):
                        if key != "Русский" and CYRILLIC.search(key):
                            used.add(key)
                    language.translate((folder / "index.html").read_text("utf8"), collect)
                else:
                    # The web page also sends the original quick panel labels to Electron.
                    used.update(keys("\n".join(re.findall(r'tr\.mark\([^)]+\)', source(WEB / "showPanel.js")))))
                raw = (folder / "locale/en.json").read_text("utf8")
                words = json.loads(raw)
                for label, diff in (("Missing", used - words.keys()), ("Unused", words.keys() - used)):
                    if diff:
                        print(folder.name, label, json.dumps(sorted(diff), ensure_ascii=False))
                if folder == WEB:
                    attributes = re.findall(r'(?:title|aria-label|placeholder|alt)="\$\{(tr\(.+?\))\}"',
                                            source(WEB / "ideSettings.js"))
                    for key in keys("\n".join(attributes)):
                        self.assertNotRegex(words.get(key, ""), r'[<>"]', key)
                self.assertEqual(raw, json.dumps(words, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
                for key, value in words.items():
                    self.assertTrue(value.strip(), key)
                    self.assertEqual(sorted(FIELD.findall(key)), sorted(FIELD.findall(value)), key)
                    if key.count("|") == 2:
                        self.assertEqual(value.count("|"), 1, key)

    def test_meanings(self):
        self.assertEqual(list(keys('tr("Слева", {}, "align"), tr!("Слева"), tr.mark("Слева")')),
                         ["Слева\x04align", "Слева", "Слева"])
        html = '<button data-meaning="align" title="Слева">Слева</button><span>Слева</span>'
        result = language.translate(html, {"Слева": "Left", "Слева\x04align": "Align left"}.get)
        self.assertIn('title="Align left">Align left</button><span>Left</span>', result)
        self.assertEqual(language.translate(html, {}.get), html)

    def test_system(self):
        for code, expected in (("ru-RU", "ru"), ("ru-KZ", "ru"), ("en-US", "en"), ("de-DE", "en"),
                               ("ru;q=0.1,en;q=0.8", "en"), ("RU, en;q=0.3", "ru"), ("", "en")):
            self.assertEqual(language.resolve("system", code), expected)
        self.assertEqual(language.resolve("ru", "de-DE"), "ru")
        self.assertEqual(language.resolve("en", "ru-RU"), "en")
        token = language.current.set("en")
        try:
            self.assertEqual(language.tr("Отключить", {}, "detach"), "Detach")
            self.assertEqual(language.tr("Отключить", {}, "filter"), "Отключить")
            self.assertEqual(language.tr("Выберите язык интерфейса"), "Select the interface language")
            self.assertEqual(language.tr("Файл {name}", {"name": "{name}"}, "other"), "Файл {name}")
        finally:
            language.current.reset(token)


def shot(page, name):
    if folder := os.environ.get("LANGUAGE_SHOTS"):
        page.screenshot(path=Path(folder) / (name + ".png"))


def label_check(folder):
    # Read the current Russian labels first. A new key stays Russian until it has a translation.
    words = language.dictionary(folder)
    expected = {}

    def check(page, lang, selector, attr=None, meaning=None, value=None):
        node = page.locator(selector)
        if lang == "ru":
            text = node.get_attribute(attr) if attr else node.text_content().strip()
            assert text
            if value:
                name, actual = value
                assert actual in text
                text = text.replace(actual, name)
            result = words.get(language.translation_key(text, meaning), text)
            expected[selector] = result.replace(name, actual) if value else result
        elif attr:
            expect(node).to_have_attribute(attr, expected[selector])
        else:
            expect(node).to_have_text(expected[selector])

    return check


def opening(lang):
    text = re.search(r'<div id="notice">([^<]+)</div>', (WEB / "index.html").read_text("utf8"))[1]
    return language.dictionary("web").get(text, text) if lang == "en" else text


class Workspace(browser.Browser):
    @contextmanager
    def window(self, locale="en-US", **extra):
        env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1",
                   ONEC_SYSTEM_LANGUAGE="")
        reader = subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(READER / "app.py"), str(self.root),
                                   "--port", "0"], stdout=subprocess.PIPE, text=True, cwd=ROOT, env={**env, **extra})
        page = self.browser.new_page(locale=locale, viewport={"width": 1280, "height": 850})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            url = reader.stdout.readline().strip()
            self.assertTrue(url)
            page.goto(url)
            self.ready(page)
            yield page
            self.assertEqual(errors, [])
        finally:
            page.close()
            reader.terminate()
            reader.wait()
            reader.stdout.close()

    def ready(self, page):
        page.wait_for_function("""() => window.openReference && (active?.ready || $('wsCancel').onclick &&
            (!active && $('tools').style.visibility === 'hidden' || !$('notice').textContent))""")
        page.evaluate("() => editorReady.then(() => true)")

    def settings(self, page):
        page.click("#ideSettings")
        page.click('[data-section="interface"]')

    def test_object_form_label(self):
        with self.window() as page:
            path = f"Documents/{browser.DOCUMENT}.xml"
            page.evaluate("path => openReference(path)", path)
            page.locator("#objectTabs").get_by_role("tab", name="Forms", exact=True).click()
            page.locator("#ownerForms").get_by_role("button", name="Create form…").click()
            expect(page.locator('#metadataPurpose input[value="OBJECT"]')).to_have_accessible_name("Object form")

    def test_first_response(self):
        with self.window() as page:
            for code, lang in (("ru-RU", "ru"), ("ru-KZ", "ru"), ("en-US", "en"), ("de-DE", "en")):
                text = page.request.get(page.url, headers={"Accept-Language": code}).text()
                self.assertIn(f'lang="{lang}"', text)
                self.assertIn('data-language="system"', text)
                self.assertIn(f'<div id="notice">{opening(lang)}</div>', text)
                self.assertEqual('id="translations"' in text, lang == "en")
                if lang == "en":
                    self.assertLess(text.index('id="notice"'), text.index('id="translations"'))
                    self.assertLess(text.index('id="translations"'), text.index('src="ideSettings.js"'))
                self.assertNotIn("locale/en.json", text)
            for value in (None, [], {}, "fr", 1, '"><script>'):
                result = page.request.post(page.url + "api/language", data={"language": value},
                                           headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})
                self.assertEqual(result.status, 400)
            file, = (self.root / ".BetterTools").glob("*/language.json")
            self.assertEqual(json.loads(file.read_text("utf8")), {"language": "system"})
            expect(page.locator("#queryCompare option").last).to_have_text("ЕСТЬ НЕ NULL")
            expect(page.locator("#queryVerify")).to_have_attribute("title", "Check query")
            expect(page.locator("#gitAction optgroup").last).to_have_attribute("label", "Working tree")
            for op, label in (("fetch", "Fetch"), ("pull", "Pull (fast-forward only)"),
                              ("push", "Push branch"), ("stash", "Stash changes")):
                expect(page.locator(f"#gitAction option[value={op}]")).to_have_text(label)
            self.assertEqual(page.evaluate("""() => tr('Стр {line}   Стлб {column}', {line: '{column}', column: 'Имя'})"""),
                             "Ln {column}   Col Имя")
            self.assertEqual(page.evaluate("() => [0,1,2].map(n => tr.n(n, 'file|files'))"), ["files", "file", "files"])
        with self.window("de-DE", ONEC_SYSTEM_LANGUAGE="ru-KZ") as page:
            expect(page.locator("html")).to_have_attribute("lang", "ru")
            self.assertEqual(page.evaluate("() => [1,2,5,11,21].map(n => tr.n(n, 'модуль|модуля|модулей'))"),
                             ["модуль", "модуля", "модулей", "модулей", "модуль"])

    def test_form_type_names_and_usage(self):
        path = self.root / f"Documents/{browser.DOCUMENT}/Forms/{browser.FORM}/Ext/Form.xml"
        fields = "".join(f'<Attribute name="Field{i}" id="{i}"><Type><v8:Type>xs:{kind}</v8:Type>{size}</Type></Attribute>'
                         for i, (kind, size) in enumerate([("string", ""), ("decimal", ""),
                             ("string", "<v8:StringQualifiers><v8:Length>10</v8:Length></v8:StringQualifiers>")], 2))
        path.write_text(path.read_text("utf8").replace("</Attributes>", fields + "</Attributes>"), "utf8")
        with self.window() as page:
            self.open_form(page)
            rows = page.locator("#formData .dataRow").filter(has_text=re.compile("Field[234]"))
            expect(rows).to_have_count(3)
            self.assertEqual(rows.evaluate_all("""rows => rows.map(row => [
                row.querySelector(".usage").textContent, row.lastChild.textContent, row.lastChild.title])"""),
                [["▫", "String", "String"], ["▫", "Number", "Number"], ["▫", "String", "String (10)"]])
            expect(page.locator("#formData .mainAttribute > span:last-child")).to_have_attribute(
                "title", f"DocumentObject.{browser.DOCUMENT}")
            expect(page.locator('#outline [data-ref="0"]')).to_have_text("Form")
            page.keyboard.press("F4")
            expect(page.locator("#inspector")).to_be_visible()
            self.assertGreaterEqual(page.locator("#filterOutline").evaluate("input => input.clientWidth"), 120)

    def test_event_labels_keep_the_bsl_name(self):
        with self.window() as page:
            self.open_form(page)
            page.keyboard.press("F4")
            field = page.locator("#event-OnCreateAtServer")
            expect(field).to_have_accessible_name("OnCreateAtServer")
            expect(field).to_have_attribute("title", re.compile("ПриСозданииНаСервере"))
            expect(page.locator('label[for="event-OnCreateAtServer"]')).to_have_text("OnCreateAtServer")
            page.click("#formEvents")
            expect(page.locator('#bindEvent option[value="OnOpen"]')).to_have_text("OnOpen")
            expect(page.locator("#bindMethod")).to_have_value("ПриОткрытии")

    def test_subscription_sources_keep_xml_names(self):
        self.root = self.folder / "subscriptions"
        known, missing = "cfg:DocumentObject.Имя", "cfg:Старый.Заказ"
        browser.write(self.root, "Configuration.xml", browser.descriptor("Configuration", "Пример",
                      "<Document>Имя</Document><EventSubscription>Запись</EventSubscription>"))
        browser.write(self.root, "Documents/Имя.xml", browser.descriptor("Document", "Имя"))
        path = "EventSubscriptions/Запись.xml"
        props = (f"<Source><v8:Type>{known}</v8:Type><v8:TypeSet>{missing}</v8:TypeSet></Source>"
                 "<Event>OnWrite</Event><Handler/>")
        browser.write(self.root, path, browser.descriptor("EventSubscription", "Запись", properties=props))
        with self.window() as page:
            page.fill("#filter", "Запись")
            page.locator("#tree").get_by_text("Запись", exact=True).first.click()
            page.locator('#palette [title="Select sources"]').click()
            expect(page.locator("#metadataTitle")).to_have_text("Select sources")
            search = page.locator("#metadataSearch")
            expect(search).to_have_accessible_name("Search sources")
            dialog = page.locator("#metadataDialog")
            expect(dialog.get_by_role("checkbox", name=missing, exact=True)).to_be_checked()
            for query in ("DocumentObject", "ДокументОбъект.Имя"):
                search.fill(query)
                expect(dialog.get_by_role("checkbox", name="DocumentObject.Имя", exact=True)).to_be_checked()
            search.fill("")
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, "sources-en-" + theme)
            dialog.get_by_role("checkbox", name="CatalogObject", exact=True).check()
            page.click("#metadataDone")
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
            saved = (self.root / path).read_text("utf-8-sig")
            for ref in (known, missing, "cfg:CatalogObject"):
                self.assertIn(ref, saved)
            self.assertIn("<Event>OnWrite</Event>", saved)
            page.select_option('#palette [data-key="Source"] select', known)
            event = page.locator('#palette [data-key="Event"] select')
            expect(event).to_have_value("OnWrite")
            expect(event.locator("option:checked")).to_have_text("OnWrite")

    def test_subsystem_memberships_keep_metadata_names(self):
        import test_subsystem_filter as fixture

        self.root = self.folder / "subsystems"
        fixture.configuration(self.root, fixture.TREE, fixture.OBJECTS)
        with self.window() as page:
            page.evaluate("path => openReference(path)", "Documents/Отгрузка.xml")
            page.locator("#objectTabs").get_by_role("tab", name="Subsystems", exact=True).click()
            card = page.locator("#objectPage")
            parent = card.get_by_role("checkbox", name="Include in Продажи", exact=True)
            child = card.get_by_role("checkbox", name="Include in Продажи › Опт", exact=True)
            expect(child).to_be_checked()
            expect(parent).not_to_be_checked()
            expect(parent.locator("..")).to_contain_text("Included via child subsystems")
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, "subsystems-en-" + theme)
            parent.check()
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
            self.assertIn("Document.Отгрузка", (self.root / "Subsystems/Продажи.xml").read_text("utf-8-sig"))
            child.uncheck()
            path = "Subsystems/Продажи/Subsystems/Опт.xml"
            file = self.root / path
            file.write_bytes(file.read_bytes() + b"\n")
            with page.expect_response(lambda response: response.url.endswith("/api/save")) as saved:
                page.click("#save")
            self.assertEqual(saved.value.status, 409)
            self.assertEqual(saved.value.json()["error"], f"Subsystem changed on disk. {path} Your edits remain in the tab.")
            expect(child).not_to_be_checked()

    def test_document_links_accept_both_names_in_english(self):
        self.root = self.folder / "links"
        browser.write(self.root, "Configuration.xml", browser.descriptor("Configuration", "Склад",
                      "<Document>Заказ</Document><Document>Счёт</Document><Catalog>Счёт</Catalog>"))
        for kind, name in (("Document", "Заказ"), ("Document", "Счёт"), ("Catalog", "Счёт")):
            browser.write(self.root, f"{kind}s/{name}.xml", browser.descriptor(
                kind, name, properties="<BasedOn/>" if kind == "Document" else ""))
        with self.window() as page:
            page.evaluate("path => openReference(path)", "Documents/Заказ.xml")
            page.locator("#objectTabs").get_by_text("Create based on", exact=True).click()
            source = page.locator(".registerPicker input")
            expect(source).to_have_accessible_name("Source object")
            source.fill("Счёт")
            page.click(".registerPicker button")
            page.get_by_role("button", name="Document.Счёт", exact=True).click()
            remove = page.get_by_role("button", name="Remove link to Document.Счёт")
            expect(remove).to_be_visible()
            source.fill("Документ.Счёт")
            page.click(".registerPicker button")
            expect(page.locator("#status")).to_contain_text("Link already exists")
            remove.click()
            expect(remove).to_have_count(0)
            source.fill("Catalog.Счёт")
            page.click(".registerPicker button")
            expect(page.locator(".documentLink .objectLink")).to_have_text("Catalog.Счёт")
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
            raw = (self.root / "Documents/Заказ.xml").read_text("utf-8-sig")
            self.assertIn("Catalog.Счёт", raw)
            self.assertNotIn("Document.Счёт", raw)

    def test_english_command_button_inserts_bsl(self):
        self.root = self.folder / "commands"
        browser.write(self.root, "Configuration.xml", browser.descriptor(
            "Configuration", "Проект", "<CommonCommand>Просмотр</CommonCommand>"))
        browser.write(self.root, "CommonCommands/Просмотр.xml", browser.descriptor("CommonCommand", "Просмотр"))
        module = "CommonCommands/Просмотр/Ext/CommandModule.bsl"
        browser.write(self.root, module, "")
        with self.window() as page:
            page.evaluate("path => openReference(path)", module)
            button = page.get_by_role("button", name="Insert command handler")
            expect(button).to_have_attribute("title", "Insert ОбработкаКоманды with the &НаКлиенте directive")
            button.click()
            self.assertIn("Процедура ОбработкаКоманды(", page.evaluate("active.model.getValue()"))

    def test_ambiguous_module_in_english(self):
        with self.window() as page:
            page.evaluate("path => window.openReference(path)", browser.COMMON)
            page.wait_for_function("active?.mode === 'bsl' && active.ready && editor.getModel() === active.model")
            message = page.evaluate(r"""() => {
                editor.setValue("#Если Сервер Тогда");
                try { moduleEvents.insertMethod(editor, editor.getModel(), []); }
                catch (err) { return err.message; }
            }""")
            self.assertIn("where to insert the method", message)
            method = "Процедура А()\nКонецПроцедуры"
            page.evaluate("""pair => openModuleMerge({ pair, row: { path: ["Модуль"] },
                source: "Копия", mode: "skip" })""", {"left": method, "right": "&НаКлиенте " + method})
            page.select_option("#moduleMode", "preferLeft")
            expect(page.locator("#moduleHint")).to_contain_text("Use manual merge")
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, "module-merge-en-" + theme)

    def test_borrowed_event_labels_follow_the_call_table(self):
        with self.window() as page:
            labels = page.evaluate("""() => {
                const info = {borrowed: true, methods: [], events: [{name: "ПриОткрытии", event: "Open"}], eventTargets: {}};
                const t = {doc: {bindingInfo: info}};
                function label(callType) {
                    const signature = {event: "Open", bindings: [{handler: "Test", callType}]};
                    const row = formPropertyGroups.row(t, {id: "0"}, {key: "Open", label: "Open", signature});
                    return [row.querySelector(".callTypeMark")?.title, row.querySelector("select").getAttribute("aria-label")];
                }
                // A second code for the same call must use the same label in both pickers.
                formHandler.calls.alias = formHandler.calls.after;
                return [label("after"), label("alias"), formHandler.generated(info, {event: "Open"})];
            }""")
            self.assertEqual(labels, [["Call after", "Open · After"]] * 2 + ["ПриОткрытииПосле"])

    def test_context_and_early_call(self):
        with self.window() as page:
            script = (WEB / "theme.js").read_text("utf8")
            page.route("**/theme.js", lambda route: route.fulfill(content_type="application/javascript",
                       body=script + '\nwindow.early = tr("Слева");'))
            page.reload()
            self.ready(page)
            self.assertEqual(page.evaluate("early"), "Слева")
            self.assertEqual(page.evaluate("""() => [tr("Слева"), tr("Слева", {}, "align"),
                tr("Слева", {}, "unknown"), tr.mark("Слева"), tr("Файл {path}", {path: "{file}"})]"""),
                ["Left", "Align left", "Слева", "Слева", "Файл {file}"])

    def test_labels_and_shortcuts(self):
        check = label_check(WEB)
        for lang in ("ru", "en"):
            with self.window(lang) as page:
                check(page, lang, "#offSub")
                check(page, lang, "#dbgDisconnect span:nth-child(2)", meaning="detach")
                for side in ("left", "right"):
                    check(page, lang, f'[data-border="{side}"]')
                    check(page, lang, "#sheet" + side.title(), "title", "align")
                find, apply = page.evaluate('["Ctrl+F", "Ctrl+Enter"].map(ideSettings.commandKey)')
                check(page, lang, "#find", "title", value=("{key}", find))
                check(page, lang, "#formatApplyHint", value=("{key}", apply))
                check(page, lang, "#gitSinceText", "placeholder")
                self.settings(page)
                page.click('[data-section="keys"]')
                page.click('[data-binding="formatBlock"]')
                page.keyboard.press("Backspace")
                check(page, lang, '[data-binding="formatBlock"]')

    def test_manual_download(self):
        asset = "<file>{name}.zip"
        check = label_check(WEB)
        for locale in ("ru", "en"):
            with self.window(locale) as page:
                page.route("**/api/bsl", lambda route: route.fulfill(json={"state": "missing", "asset": asset}))
                page.evaluate("""async () => {
                    const path = projects.nodes[0].cfg.path;
                    bslContext.resetProject(path);
                    await bslContext.ensureStarted(path);
                    bslContext.details(path);
                }""")
                check(page, locale, "#bslManual p:first-of-type", value=("{file}", asset))
                expect(page.locator("#bslAsset")).to_have_text(asset)

    def test_language_before_paint(self):
        with self.window("en-US") as page:
            page.emulate_media(color_scheme="dark")
            page.add_init_script("""window.framesSeen = [];
                requestAnimationFrame(function sample() {
                    const node = document.getElementById("notice");
                    if (node?.textContent) framesSeen.push([document.documentElement.lang, node.textContent,
                        document.body.classList.contains("dark")]);
                    if (framesSeen.length < 20) requestAnimationFrame(sample);
                })""")
            held = None

            def hold_workspace(route):
                nonlocal held
                held = route
                page.evaluate("window.workspaceHeld = true")

            page.route("**/api/workspace?*", hold_workspace, times=1)
            page.reload(wait_until="domcontentloaded")
            page.wait_for_function("window.workspaceHeld && framesSeen.length >= 3")
            self.assertEqual({tuple(frame) for frame in page.evaluate("framesSeen")}, {("en", opening("en"), True)})
            held.continue_()
            self.ready(page)

    def test_reload_and_profile(self):
        path = self.root / browser.COMMON
        before = path.read_bytes()
        with self.window("ru-KZ") as page:
            profile = dict(name="Настройки IDE", client="thin", auth="application", user="", parameter="", url="", alias="")
            page.evaluate("""profile => projects.post({settings:{bindings:{}, profiles:[profile], selected:0}}, 'ide-settings')""",
                          profile)
            page.reload()
            browser.open_module(page, browser.COMMON)
            page.locator("#editor .view-lines").click()
            page.keyboard.type("// local changes")
            text = page.evaluate("active.model.getValue()")
            expect(page.locator("#tabs .tab.active.dirty")).to_have_count(1)
            report = "window.oneCLanguage = lang => { window.menuLang = lang; };"
            page.evaluate("() => { " + report + " }")
            page.add_init_script(report)
            self.settings(page)
            page.select_option("#wsLanguage", "en")
            page.click("#wsApply")
            expect(page.locator(".question")).to_be_visible()
            # "Later" keeps this document in its language, so only the reloaded page reports the new one.
            self.assertIsNone(page.evaluate("window.menuLang"))
            with page.expect_navigation():
                page.click(".question .yes")
            page.wait_for_function("active?.dirty && editor.getModel() === active.model")
            self.assertEqual(page.evaluate("window.menuLang"), "en")
            expect(page.locator("html")).to_have_attribute("lang", "en")
            self.assertEqual(page.evaluate("active.model.getValue()"), text)
            self.assertEqual(path.read_bytes(), before)
            self.settings(page)
            expect(page.locator("#wsLanguage")).to_have_value("en")
            page.click('[data-section="debug"]')
            expect(page.locator("#wsProfileName")).to_have_value(profile["name"])
            page.fill("#wsProfileName", "Профиль 2")
            page.click("#profileAdd")
            expect(page.locator("#wsProfileName")).to_have_value("Profile 3")
            page.click('[data-section="interface"]')
            page.select_option("#wsLanguage", "system")
            page.click("#wsApply")
            page.click(".question button:not(.yes)")
            expect(page.locator("html")).to_have_attribute("lang", "en")
            self.assertEqual(page.evaluate("projects.post({theme:'bad'}, 'theme').catch(e => e.message)"),
                             "Check IDE theme")
            self.assertEqual(page.evaluate("active.model.getValue()"), text)
        file, = (self.root / ".BetterTools").glob("*/language.json")
        self.assertEqual(json.loads(file.read_text("utf8")), {"language": "system"})
        self.assertNotIn("language", json.loads(file.with_name("ide-settings.json").read_text("utf8")))
        file.write_text('{"language":[]}', "utf8")
        with self.window("ru-RU") as page:
            expect(page.locator("html")).to_have_attribute("lang", "ru")

    def test_cancelled_reload_warns_again(self):
        with self.window("ru-RU") as page:
            for path in (browser.COMMON, browser.MANAGER):
                browser.open_module(page, path)
                page.evaluate("text => active.model.setValue(text)", "// " + path)
            page.evaluate("""() => {
                window.oneCReload = () => { window.requested = true; };
                window.leave = () => dispatchEvent(new Event("beforeunload", {cancelable:true}));
                void ideLanguage.change("en");
            }""")
            page.click(".question .yes")
            page.wait_for_function("window.requested")
            self.assertTrue(page.evaluate("tabs.filter(t => t.dirty && ideLanguage.kept(t)).length === 2"))
            page.evaluate('active.model.setValue("// later")')
            self.assertFalse(page.evaluate("leave()"))
            page.evaluate("saveActive()")
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertFalse(page.evaluate("leave()"))
            self.assertIsNone(page.evaluate('sessionStorage.getItem("language-reload")'))

    def test_save_started_during_confirmation(self):
        with self.window("ru-RU") as page:
            browser.open_module(page, browser.COMMON)
            page.evaluate('() => { void ideLanguage.change("en"); }')
            expect(page.locator(".question")).to_be_visible()
            page.evaluate("active.saving = true")
            page.click(".question .yes")
            expect(page.locator(".question button:not(.yes)")).to_be_hidden()
            expect(page.locator("#questionText")).to_be_visible()
            expect(page.locator("html")).to_have_attribute("lang", "ru")

    def test_delete_selected_draft(self):
        with self.window("ru-RU") as page:
            page.evaluate("""() => {
                sessionStorage.setItem("language-reload", JSON.stringify([["a", {text:"A"}], ["b", {text:"B"}]]));
                return ideLanguage.restore();
            }""")
            page.select_option("#draftPaths", "b")
            expect(page.locator("#draftText")).to_have_value("B")
            expect(page.locator("#deleteDraft")).to_be_visible()
            page.click("#deleteDraft")
            expect(page.locator("#questionText")).to_be_visible()
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, "drafts-delete-" + theme)
            page.locator("dialog:has(#questionText) button:not(.yes)").click()
            expect(page.locator("#draftText")).to_have_value("B")
            for path in ("b", "a"):
                page.click("#deleteDraft")
                page.click("dialog:has(#questionText) .yes")
                if path == "b":
                    expect(page.locator("#draftText")).to_have_value("A")
                    self.assertEqual(page.evaluate('JSON.parse(sessionStorage.getItem("language-reload"))'), [["a", {"text": "A"}]])
            expect(page.locator("#languageDrafts")).to_be_hidden()
            expect(page.locator("#showDrafts")).to_be_hidden()
            self.assertIsNone(page.evaluate('sessionStorage.getItem("language-reload")'))
            self.assertTrue(page.evaluate('dispatchEvent(new Event("beforeunload", {cancelable:true}))'))

    def test_unavailable_draft_does_not_block_other_tabs(self):
        with self.window("ru-RU") as page:
            for path in (browser.COMMON, browser.MANAGER):
                browser.open_module(page, path)
                page.evaluate("text => active.model.setValue(text)", "// " + path)
            page.route("**/api/document?*CommonModules*", lambda route: route.fulfill(status=500, json={"error": "IO"}))
            self.settings(page)
            page.select_option("#wsLanguage", "en")
            page.click("#wsApply")
            with page.expect_navigation():
                page.click(".question .yes")
            expect(page.locator("#draftText")).to_have_value("// " + browser.COMMON)
            expect(page.locator("#draftPaths")).to_have_value(browser.COMMON)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// " + browser.MANAGER)
            self.assertTrue(page.evaluate("active.dirty"))
            remaining = page.evaluate('JSON.parse(sessionStorage.getItem("language-reload"))')
            self.assertEqual([path for path, _ in remaining], [browser.COMMON])
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, "drafts-" + theme)
            page.click("#languageDrafts .yes")
            page.evaluate('active.model.setValue("// new change")')
            self.settings(page)
            page.select_option("#wsLanguage", "ru")
            page.click("#wsApply")
            expect(page.locator("#draftText")).to_have_value("// " + browser.COMMON)
            self.assertEqual(page.evaluate('JSON.parse(sessionStorage.getItem("language-reload"))'), remaining)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// new change")
            page.click("#languageDrafts .yes")
            page.click("#showDrafts")
            expect(page.locator("#draftText")).to_have_value("// " + browser.COMMON)
            page.click("#languageDrafts .yes")
            page.evaluate("saveActive()")
            page.unroute("**/api/document?*CommonModules*")
            browser.open_module(page, browser.COMMON)
            page.evaluate('active.model.setValue("// saved")')
            page.evaluate("saveActive()")
            page.evaluate("window.flushTabs()")
            self.assertFalse(page.evaluate("tabs.some(tab => tab.dirty)"))
            self.assertFalse(page.evaluate('dispatchEvent(new Event("beforeunload", {cancelable:true}))'))
            page.reload()
            self.ready(page)
            page.wait_for_function("active?.ready && (!$('showDrafts').hidden || active.dirty)")
            self.assertEqual(page.evaluate("active.model.getValue()"), "// saved")
            self.assertFalse(page.evaluate("active.dirty"))
            self.assertEqual(page.evaluate('JSON.parse(sessionStorage.getItem("language-reload"))'), remaining)

    def test_settings_and_menu(self):
        check = label_check(WEB)
        for code, lang in (("ru-RU", "ru"), ("de-DE", "en")):
            with self.window(code) as page:
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    self.settings(page)
                    check(page, lang, "#wsTitle")
                    expect(page.locator("#wsLanguage")).to_have_value("system")
                    self.assertTrue(page.eval_on_selector("#ideSection", "s => s.scrollWidth <= s.clientWidth"))
                    shot(page, f"settings-{lang}-{theme}")
                    page.click("#wsCancel")
                    page.click("#dbgMenuButton")
                    check(page, lang, "#dbgStart span:nth-child(2)")
                    check(page, lang, "#dbgMeasure span:nth-child(2)")
                    shot(page, f"menu-{lang}-{theme}")
                    page.keyboard.press("Escape")

    def test_external_folder(self):
        folder = self.folder / "Имя"
        marker = folder / ".BetterTools/external-folder.json"
        marker.parent.mkdir(parents=True)
        marker.write_text('{"format":1,"version":"8.3.27"}', "utf8")
        with self.window() as page:
            page.click("#addProject")
            page.select_option("#wsKind", "externalFolder")
            expect(page.locator("#wsPath")).to_have_attribute("placeholder", "External objects folder")
            expect(page.locator("#wsHint")).to_contain_text("without an infobase")
            page.fill("#wsPath", str(folder))
            page.select_option("#wsParent", "")
            page.click("#wsApply")
            row = page.locator("#tree .projectRow").get_by_text(folder.name, exact=True).first
            row.click(button="right")
            menu = page.locator("#wsMenu")
            expect(menu).to_contain_text("Folder settings")
            menu.get_by_text("Create a data processor or report…", exact=True).click()
            expect(page.locator("#wsKind option:checked")).to_have_text("External data processor")
            page.fill("#wsName", "bin")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text('"bin" is reserved')
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, "external-folder-en-" + theme)
            self.assertFalse((folder / "bin").exists())
            self.assertFalse((folder / ".metadata").exists())

    def test_external_project(self):
        workspace = self.folder / "workspace"
        workspace.mkdir()
        external, self.root = self.root, workspace
        with self.window() as page:
            page.evaluate("path => projects.post({op:'project',path,kind:'configuration'})", str(external))
            page.evaluate("() => projects.post({language:'ru'}, 'language')")
            page.reload()
            expect(page.locator("html")).to_have_attribute("lang", "ru")
            self.assertTrue(list(workspace.glob(".BetterTools/*/language.json")))
            self.assertFalse(list(external.rglob("language.json")))
            self.assertFalse((external / ".metadata").exists())

    def desktop_language(self, system):
        module = (DESKTOP / "theme.ts").as_uri()
        code = f'import {{ savedLanguage }} from "{module}"; console.log(savedLanguage(...process.argv.slice(1)))'
        return subprocess.check_output(["node", "--input-type=module", "-e", code, self.root, system],
                                       encoding="utf8").strip()

    def test_older_workspace_stays_russian_until_explicit_choice(self):
        self.assertEqual(self.desktop_language("en-US"), "en")
        with self.window("ru-RU") as page:
            page.evaluate("() => projects.post({theme:'dark'}, 'theme')")
        theme, = (self.root / ".BetterTools").glob("*/theme.json")
        original = theme.read_bytes()
        file = theme.with_name("language.json")
        file.rename(self.folder / "initial.json")
        for system in ("en-US", "ru-RU"):
            self.assertEqual(self.desktop_language(system), "ru")
            with self.window("de-DE", ONEC_SYSTEM_LANGUAGE=system) as page:
                expect(page.locator("html")).to_have_attribute("lang", "ru")
                self.settings(page)
                expect(page.locator("#wsLanguage")).to_have_value("ru")
                expect(page.locator("#wsTheme")).to_have_value("dark")
                self.assertEqual(json.loads(file.read_text("utf8")), {"language": "ru"})
                if system == "ru-RU":
                    page.select_option("#wsLanguage", "system")
                    with page.expect_response("**/api/language"):
                        page.click("#wsApply")
        self.assertEqual(json.loads(file.read_text("utf8")), {"language": "system"})
        self.assertEqual(self.desktop_language("en-US"), "en")
        with self.window("en-US") as page:
            expect(page.locator("html")).to_have_attribute("lang", "en")
            expect(page.locator("html")).to_have_attribute("data-language", "system")
        self.assertEqual(theme.read_bytes(), original)

    def test_profile_without_local_settings_follows_system(self):
        with self.window("en-US") as page:
            expect(page.locator("html")).to_have_attribute("lang", "en")
        settings = self.root / ".BetterTools"
        marker = (settings / "workspace-id.json").read_bytes()
        settings.rename(self.folder / "previous-settings")
        for system, lang in (("en-US", "en"), ("ru-RU", "ru")):
            self.assertEqual(self.desktop_language(system), lang)
            with self.window(system, ONEC_SYSTEM_LANGUAGE=system) as page:
                expect(page.locator("html")).to_have_attribute("lang", lang)
                expect(page.locator("html")).to_have_attribute("data-language", "system")
            self.assertEqual((settings / "workspace-id.json").read_bytes(), marker)

    def test_broken_language_file_follows_system(self):
        with self.window() as page:
            page.evaluate("() => projects.post({language:'ru'}, 'language')")
        file, = (self.root / ".BetterTools").glob("*/language.json")
        file.write_text("{", "utf8")
        for system, lang in (("en-US", "en"), ("ru-RU", "ru")):
            self.assertEqual(self.desktop_language(system), lang)
            with self.window(system) as page:
                expect(page.locator("html")).to_have_attribute("lang", lang)
                expect(page.locator("html")).to_have_attribute("data-language", "system")
        self.assertEqual(file.read_text("utf8"), "{")

    def test_narrow_navigator_and_support_status(self):
        with self.window() as page:
            page.set_viewport_size(dict(width=984, height=613))
            page.evaluate("path => window.openReference(path)", browser.COMMON)
            page.wait_for_function("active?.mode === 'bsl' && active.ready")
            expect(page.locator("#status")).to_have_text("Not under support")
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                shot(page, f"narrow-en-{theme}")
            for selector in ("#navigator .dockTabs", "#navigator .dockTab b", "#status"):
                self.assertTrue(page.locator(selector).evaluate("n => n.scrollWidth <= n.clientWidth + 1"), selector)

    def test_characteristic_headers_fit(self):
        for locale in ("ru-RU", "en-US"):
            with self.window(locale) as page:
                page.evaluate("async path => treeProperties.open(await resolveFileNode(path), 'Characteristics')",
                              f"Catalogs/{browser.CATALOG}.xml")
                page.wait_for_selector(".charScroll th")
                self.assertTrue(page.locator(".charScroll th").evaluate_all("""cells => cells.every(
                    n => n.scrollWidth <= n.clientWidth + 1 && n.scrollHeight <= n.clientHeight + 1)"""), locale)

    def test_grouped_count_after_filter_reset(self):
        for locale in ("ru-RU", "en-US"):
            with self.window(locale) as page:
                label, count = page.evaluate("""() => {
                    configuration.count = 12345;
                    clearSubsystems();
                    return [$("total").textContent, (12345).toLocaleString(document.documentElement.lang)];
                }""")
                self.assertIn(count, label)


@unittest.skipUnless(os.environ.get("BT_STARTER"), "native starter not built")
class Starter(starter.Window):
    def confirm_language(self):
        # The close handler sends the request on the next frame. The starter blocks eval in polling loops.
        page = self.page
        page.evaluate("""() => {
            window.confirmed = new Promise(resolve => document.getElementById('reloadLanguage')
                .addEventListener('close', () => resolve(sent.splice(0)), {once: true}));
        }""")
        page.click('#reloadLanguage [value="reload"]')
        expect(page.locator("#reloadLanguage")).not_to_be_visible()
        request, = page.evaluate("window.confirmed")
        self.assertEqual(request["action"], "language")
        self.assertEqual(request["data"], {"language": "system"})
        return request["id"]

    def test_profile_failure(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "file"
            file.touch()
            env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(file), LANGUAGE="en")
            result = subprocess.run([env["BT_STARTER"], "--cli", "page"], env=env, capture_output=True, encoding="utf8")
            self.assertNotEqual(result.returncode, 0)
            if sys.platform.startswith("linux"):
                self.assertIn("Could not create folder", result.stderr)
            else:
                self.assertRegex(result.stderr, "Could not create folder|Не удалось создать папку")

    def test_first_launch_and_upgrade(self):
        with TemporaryDirectory() as folder:
            home = Path(folder) / "one-c"
            env = dict(os.environ, ZCODE_DATA_BASE_DIR=folder)

            def page():
                return json.loads(subprocess.check_output([env["BT_STARTER"], "--cli", "page"], env=env))

            self.assertIn('data-language="system"', page())
            (home / "starter.lock").touch()
            self.assertIn('data-language="system"', page())
            file = home / "starter-language.json"
            file.rename(Path(folder) / "initial.json")
            for _ in range(2):
                self.assertIn('lang="ru" data-language="ru"', page())
            self.assertEqual(json.loads(file.read_text("utf8")), {"language": "ru"})
            file.write_text("{", "utf8")
            self.assertIn('data-language="system"', page())
            self.assertEqual(file.read_text("utf8"), "{")

    def test_languages(self):
        with TemporaryDirectory() as folder:
            home = Path(folder) / "one-c"
            home.mkdir()
            check = label_check(STARTER)
            for lang in ("ru", "en"):
                (home / "starter-language.json").write_text(json.dumps({"language": lang}), "utf8")
                env = dict(os.environ, ZCODE_DATA_BASE_DIR=folder)
                page = self.page
                html = json.loads(subprocess.check_output([env["BT_STARTER"], "--cli", "page"], env=env, encoding="utf8"))
                self.assertIn(f'lang="{lang}"', html)
                page.route("**/starter/index.html", lambda route: route.fulfill(content_type="text/html", body=html))
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    page.reload()
                    self.reply(self.request("list"), entries=look.AREAS, info=look.INFO, theme=theme, separator="/")
                    expect(page.locator("#list")).to_contain_text(look.AREAS[0]["name"])
                    if page.evaluate("/Mac/.test(navigator.platform)"):
                        check(page, lang, "#folder", "title")
                    shot(page, f"starter-{lang}-{theme}")
                    page.click("#manager")
                    self.reply(self.request("manager"), info=look.INFO, manage=True)
                    self.reply(self.request("analyzer"), analyzer=starter.MISSING)
                    self.reply(0, python=dict(state="installed", status="3.14.2", note=""))
                    check(page, lang, "#versionsTitle")
                    expect(page.locator("#language")).to_have_value(lang)
                    self.assertEqual(page.evaluate(look.PROBLEMS), [])
                    shot(page, f"starter-settings-{lang}-{theme}")
                    page.set_viewport_size(dict(width=510, height=390))
                    for selector in ("#theme", "#language", "#installPath", "#directory", "#done"):
                        expect(page.locator(selector)).to_be_in_viewport(ratio=.98)
                    page.set_viewport_size(dict(width=620, height=600))
                    page.select_option("#language", "system")
                    expect(page.locator("#reloadLanguage")).to_be_visible()
                    self.assertGreater(page.locator("#reloadLanguage").evaluate("""dialog =>
                        dialog.getBoundingClientRect().bottom - dialog.querySelector(".primary").getBoundingClientRect().bottom
                    """), 8)
                    shot(page, f"starter-reload-{lang}-{theme}")
                    page.click('#reloadLanguage [value="cancel"]')
                    expect(page.locator("#language")).to_have_value(lang)
                    page.select_option("#language", "system")
                    self.reply(self.confirm_language(), error="IO error")
                    expect(page.locator("#versions .error")).to_have_text("IO error")
                    expect(page.locator("#language")).to_have_value(lang)
                    page.select_option("#language", "system")
                    with page.expect_navigation():
                        self.reply(self.confirm_language(), language="system")
