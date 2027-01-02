"""An open editor follows the changes that an agent, another program or Git makes in its file."""

from contextlib import contextmanager
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_base_status import move
from test_dcs_defaults import schema
from test_module_panel import (CATALOG, COMMON, DOCUMENT, FORM, MANAGER, Browser, descriptor, expect, open_module,
                               wait_for_ide, write)
from rights import empty

MODULE = "".join(f"Процедура Проба{i}() Экспорт\n    А = {i};\nКонецПроцедуры\n\n" for i in range(1, 61))
FORM_XML = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form.xml"
FORM_MODULE = FORM_XML[:-4] + "/Module.bsl"
SCHEMA = "CommonTemplates/Схема/Ext/Template.xml"
SHEET = "CommonTemplates/Печать/Ext/Template.xml"
WARNING = "Файл изменён на диске, ваши правки остались во вкладке."
# The mode of the editor, its file, the pane that shows it, the text before and after the change.
DOCUMENTS = (
    ("dcs", SCHEMA, "#dcs iframe", "Остатки", "Запасы"),
    ("sheet", SHEET, "#sheetGrid", "Накладная", "Квитанция"),
    ("rights", "Roles/Менеджер/Ext/Rights.xml", "#rights", f"Catalog.{CATALOG}", f"Document.{DOCUMENT}"),
    ("exchange", "ExchangePlans/Узлы/Ext/Content.xml", "#exchangeSelected", f"Catalog.{CATALOG}", f"Document.{DOCUMENT}"),
    ("predefined", f"Catalogs/{CATALOG}/Ext/Predefined.xml", "#preGrid", "Доллар", "Рубль"),
    ("xdto", "XDTOPackages/Заказы/Ext/Package.bin", "#xdtoTree", "Артикул", "Штрихкод"),
    ("plaintext", "CommonTemplates/Текст/Ext/Template.txt", "#editor .view-lines", "Первая", "Вторая"),
)


def documents(root):
    """Objects whose files have their own editors."""
    members = (("CommonTemplate", "Схема", "<TemplateType>DataCompositionSchema</TemplateType>"),
               ("CommonTemplate", "Печать", "<TemplateType>SpreadsheetDocument</TemplateType>"),
               ("CommonTemplate", "Текст", "<TemplateType>TextDocument</TemplateType>"),
               ("Role", "Менеджер", ""), ("ExchangePlan", "Узлы", ""),
               ("XDTOPackage", "Заказы", "<Namespace>urn:orders</Namespace>"))
    main = (root / "Configuration.xml").read_text("utf-8-sig")
    write(root, "Configuration.xml", main.replace(
        "</ChildObjects>", "".join(f"<{kind}>{name}</{kind}>" for kind, name, _ in members) + "</ChildObjects>"))
    for kind, name, properties in members:
        write(root, f"{kind}s/{name}.xml", descriptor(kind, name, "", properties))
    right = "<right><name>Read</name><value>true</value></right>"
    texts = {
        "dcs": schema(),
        "sheet": """<document xmlns="http://v8.1c.ru/8.2/data/spreadsheet" xmlns:v8="http://v8.1c.ru/8.1/data/core">
            <columns><size>2</size></columns><rowsItem><index>0</index><row><c><c><f>0</f><tl><v8:item><v8:lang>ru</v8:lang>
            <v8:content>Накладная</v8:content></v8:item></tl></c></c></row></rowsItem></document>""",
        "rights": empty("2.20").decode("utf-8-sig").replace(
            "</Rights>", f"<object><name>Catalog.{CATALOG}</name>{right}</object></Rights>"),
        "exchange": f"""<ExchangePlanContent xmlns="http://v8.1c.ru/8.3/xcf/extrnprops" version="2.20">
            <Item><Metadata>Catalog.{CATALOG}</Metadata><AutoRecord>Deny</AutoRecord></Item></ExchangePlanContent>""",
        "predefined": f"""<PredefinedData xmlns="http://v8.1c.ru/8.3/xcf/predef" version="2.20"><Item id="{uuid4()}">
            <Name>Доллар</Name><Code>840</Code><Description>Доллар</Description><IsFolder>false</IsFolder></Item></PredefinedData>""",
        "xdto": """<package xmlns="http://v8.1c.ru/8.1/xdto" xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="urn:orders">
            <valueType name="Артикул" base="xs:string"/></package>""",
        "plaintext": "Первая",
    }
    for mode, path, *_ in DOCUMENTS:
        write(root, path, texts[mode])


class OutsideChanges(Browser):
    def setUp(self):
        super().setUp()
        documents(self.root)
        (self.root / COMMON).write_bytes(MODULE.encode("utf-8-sig"))

    @contextmanager
    def watched(self, native=True):
        """Without Node.js in the PATH the reader has no watcher in Linux and macOS."""
        env = {} if native else {"PATH": "", "ONEC_NODE": ""}
        with patch.dict(os.environ, env), self.session() as page:
            deadline = time.monotonic() + 20
            while page.evaluate("fetch('/api/source-changes').then(r => r.json()).then(r => r.polling || r.cacheRunning)") == native:
                self.assertLess(time.monotonic(), deadline, "The source watcher is not ready")
                page.wait_for_timeout(50)
            yield page

    def source(self, path):
        return (self.root / path).read_text("utf-8-sig")

    def replace(self, path, old, new):
        """Another program writes a copy and gives it the name of the file, as Git and most editors do."""
        text = self.source(path)
        self.assertIn(old, text)
        stage = self.folder / "stage"
        stage.write_bytes(text.replace(old, new).encode("utf-8-sig"))
        move(stage, self.root / path)

    def agent(self, page, path, text):
        """The request of an MCP tool to the reader of this IDE."""
        headers = {"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"}
        revision = page.request.get(page.url + "api/document", params={"path": path}).json()["revision"]
        reply = page.request.post(page.url + "api/save", headers=headers,
                                  data=dict(path=path, revision=revision, text=text))
        self.assertTrue(reply.ok, reply.text())

    def open(self, page, mode, path):
        page.evaluate("async ([path, mode]) => { await show(await resolveFileNode(path), mode); }", [path, mode])
        page.wait_for_function("path => active?.path === path && active.ready", arg=path)

    def form(self, page):
        self.form_tab(page)
        page.evaluate("path => activate(tabs.find(t => t.mode === 'form'))")
        page.wait_for_function("active?.mode === 'form' && active.ready")

    def pane(self, page, selector):
        return page.frame_locator(selector).locator("body") if selector.endswith("iframe") else page.locator(selector)

    def text(self, page):
        return page.evaluate("editor.getModel().getValue(monaco.editor.EndOfLinePreference.LF)")

    def follow(self, native):
        with self.watched(native) as page:
            for mode, path, selector, old, new in DOCUMENTS:
                with self.subTest(mode):
                    name = lambda value: value.rpartition(".")[2]
                    self.open(page, mode, path)
                    pane = self.pane(page, selector)
                    expect(pane).to_contain_text(name(old))
                    self.replace(path, old, new)
                    expect(pane).to_contain_text(name(new), timeout=8000)
                    # The same tab in the background, pinned.
                    page.locator("#tabs .tab.active .tabPin").click()
                    open_module(page, COMMON)
                    revision = page.evaluate("path => tabs.find(t => t.path === path).revision", path)
                    self.replace(path, new, old)
                    page.wait_for_function("([path, last]) => tabs.find(t => t.path === path).revision !== last",
                                           arg=[path, revision], timeout=8000)
                    self.open(page, mode, path)
                    expect(pane).to_contain_text(name(old))
                    self.assertFalse(page.evaluate("active.dirty || !!active.pendingMetadata"))

    def test_special_documents(self):
        self.follow(True)

    @unittest.skipIf(sys.platform == "win32", "Windows always has a watcher")
    def test_documents_and_modules_without_a_watcher(self):
        self.follow(False)
        with self.watched(False) as page:
            open_module(page, COMMON)
            for text in ("// Первый агент\n", "// Второй агент\n"):
                self.agent(page, COMMON, text)
                page.wait_for_function("text => editor.getModel().getValue() === text", arg=text, timeout=3000)

    def test_draft_and_the_other_version(self):
        status = "#status"
        with self.watched() as page:
            open_module(page, COMMON)
            page.evaluate("jumpLine(1)")
            page.keyboard.type("// Черновик")
            self.agent(page, COMMON, "// Агент\n" + MODULE)
            expect(page.locator(status)).to_contain_text(WARNING, timeout=8000)
            page.keyboard.type("!")
            expect(page.locator(status)).to_contain_text(WARNING)
            page.click("#save")
            expect(page.locator(status)).to_contain_text("Сверьте версии")
            self.assertTrue(self.text(page).startswith("// Черновик!"))
            self.assertTrue(self.source(COMMON).startswith("// Агент"))
            page.evaluate("while (active.dirty) editor.trigger('test', 'undo')")
            page.wait_for_function("editor.getModel().getLineContent(1) === '// Агент'", timeout=8000)
            self.assertFalse(page.evaluate("active.dirty"))
            # The own save is not a foreign version, also when the user goes on typing.
            page.evaluate("jumpLine(1)")
            page.keyboard.type("А")
            page.evaluate("saveActive()")
            page.keyboard.type("Б")
            page.wait_for_function("active.pendingMetadata", timeout=8000)
            page.wait_for_timeout(700)
            self.assertNotIn(WARNING, page.locator(status).text_content())
            page.evaluate("saveActive()")
            self.assertFalse(page.evaluate("active.dirty"))
            # A schema has its own history of the draft.
            self.open(page, "dcs", SCHEMA)
            frame = self.pane(page, "#dcs iframe")
            expect(frame).to_contain_text("Остатки")
            frame.locator(".dcs-query-flags .dcs-check").first.click()
            page.wait_for_function("active.dirty")
            draft = page.evaluate("active.changes.schema")
            self.replace(SCHEMA, "Остатки", "Запасы")
            expect(page.locator(status)).to_contain_text(WARNING, timeout=8000)
            self.assertEqual(page.evaluate("active.changes.schema"), draft)
            page.click("#undoDraft")
            expect(frame).to_contain_text("Запасы", timeout=8000)

    def test_cursor_scroll_and_undo(self):
        with self.watched() as page:
            open_module(page, COMMON)
            page.evaluate("jumpLine(1)")
            page.keyboard.type("// Правка")
            page.evaluate("saveActive()")
            page.evaluate("jumpLine(121, 7)")
            place = """() => [editor.getPosition().lineNumber, editor.getPosition().column,
                editor.getVisibleRanges()[0].startLineNumber]"""
            page.wait_for_function("editor.getVisibleRanges()[0].startLineNumber > 100")  # The text scrolls smoothly.
            page.wait_for_timeout(300)
            line, column, top = page.evaluate(place)
            # Only the line endings change, then the BOM goes away.
            text = self.source(COMMON)
            for raw in (text.replace("\n", "\r\n").encode("utf-8-sig"), text.replace("\n", "\r\n").encode()):
                revision = page.evaluate("active.revision")
                (self.root / COMMON).write_bytes(raw)
                page.wait_for_function("old => active.revision !== old", arg=revision, timeout=8000)
            self.assertTrue(page.evaluate("active.model.canUndo() && !active.dirty"))
            self.assertEqual(page.evaluate(place), [line, column, top])
            # A new method above moves the code together with the cursor.
            self.agent(page, COMMON, "// Новая\n// Шапка\n" + text)
            page.wait_for_function("editor.getModel().getLineContent(1) === '// Новая'", timeout=8000)
            self.assertEqual(page.evaluate(place), [line + 2, column, top + 2])
            self.assertIn(b"\r\n", (self.root / COMMON).read_bytes())
            # Below the cursor nothing moves.
            self.agent(page, COMMON, "// Новая\n// Шапка\n" + text + "// Конец\n")
            page.wait_for_function("editor.getModel().getValue().includes('// Конец')", timeout=8000)
            self.assertEqual(page.evaluate(place), [line + 2, column, top + 2])

    def test_module_of_an_open_form(self):
        write(self.root, FORM_MODULE, MODULE)
        with self.watched() as page:
            self.form(page)
            open_module(page, FORM_MODULE)
            page.evaluate("jumpLine(121, 7)")
            self.agent(page, FORM_MODULE, "// Агент\n" + MODULE)
            page.wait_for_function("editor.getModel().getLineContent(1) === '// Агент'", timeout=8000)
            page.wait_for_timeout(700)
            self.assertEqual(page.evaluate("[editor.getPosition().lineNumber, editor.getPosition().column]"), [122, 7])

    def test_selection_folding_and_page_of_a_form(self):
        def group(name, i):
            return (f'<UsualGroup name="{name}" id="{i}"><ChildItems><InputField name="Поле{name}" id="{i + 1}">'
                    '<DataPath>Объект.Комментарий</DataPath></InputField></ChildItems></UsualGroup>')

        # The configurator hides tabs without any visible content.
        pages = "".join(f'<Page name="{name}" id="{i}"><ChildItems><LabelDecoration name="Текст{name}" '
                        f'id="{i + 20}"><Title>{name}</Title></LabelDecoration></ChildItems></Page>'
                        for name, i in (("Общие", 21), ("Прочее", 22)))
        write(self.root, FORM_XML, self.source(FORM_XML).replace("<ChildItems>", "<ChildItems>" + group("Первая", 10)
              + group("Вторая", 12) + f'<Pages name="Страницы" id="20"><ChildItems>{pages}</ChildItems></Pages>', 1))
        state = """() => {
            const name = id => active.byId.get(id)?.name;
            return [name(active.ref), [...active.collapsed].map(name)];
        }"""
        with self.watched() as page:
            self.form(page)
            outline = page.locator("#outline")
            tab = page.frame_locator("#preview iframe").locator('[data-page-source-name="Прочее"]')
            tab.click()
            outline.get_by_text("ПолеПервая", exact=True).click()
            page.evaluate("""() => $("outline").querySelector(
                `[data-fold="${active.doc.nodes.find(n => n.name === "Вторая").id}"]`).click()""")
            before = page.evaluate(state)
            self.assertEqual(before, ["ПолеПервая", ["Вторая"]])
            expect(tab).to_have_attribute("aria-selected", "true")
            self.replace(FORM_XML, "<ChildItems>" + group("Первая", 10), "<ChildItems>" + group("Новая", 30) + group("Первая", 10))
            expect(outline).to_contain_text("ПолеНовая", timeout=8000)
            self.assertEqual(page.evaluate(state), before)
            expect(outline).not_to_contain_text("ПолеВторая")
            expect(tab).to_have_attribute("aria-selected", "true")

    def test_preview_follows_the_object(self):
        """The title of a field comes from the attribute, the file of the form does not change."""
        path, name = f"Documents/{DOCUMENT}.xml", "<Name>Комментарий</Name>"
        with self.watched() as page:
            self.form(page)
            self.replace(path, name, name + "<Synonym><v8:item><v8:lang>ru</v8:lang>"
                         "<v8:content>Особое примечание</v8:content></v8:item></Synonym>")
            expect(page.frame_locator("#preview iframe").locator("#form-preview")).to_contain_text("Особое примечание", timeout=8000)

    def test_change_during_the_first_reading(self):
        with self.watched() as page:
            open_module(page, MANAGER)
            page.evaluate("""() => {
                const read = api;
                api = async (op, path) => {
                    const answer = await read(op, path);
                    if (op === "document" && !window.finish) await new Promise(done => { window.finish = done; });
                    return answer;
                };
            }""")
            page.evaluate("async path => { void show(await resolveFileNode(path)); }", COMMON)
            page.wait_for_function("!!window.finish")
            self.replace(COMMON, "Проба1(", "Агент1(")
            page.wait_for_timeout(1500)  # The page has already heard of the change.
            page.evaluate("finish()")
            page.wait_for_function("active?.model?.getValue().includes('Агент1(')", timeout=8000)

    def test_change_while_an_object_is_added(self):
        path = f"Catalogs/{CATALOG}.xml"
        with self.watched() as page:
            self.open(page, "object", path)
            page.evaluate("""path => {
                const read = api;
                api = async (op, address) => {
                    const answer = await read(op, address);
                    if (op === "document" && address === path && !window.seen) {
                        window.seen = true;
                        $("metadataDialog").showModal();
                    }
                    return answer;
                };
            }""", path)
            self.replace(path, "НаименованиеПолное", "ПолноеИмя")
            page.wait_for_function("window.seen", timeout=8000)
            page.wait_for_timeout(700)
            page.evaluate("$('metadataDialog').close()")
            page.wait_for_function("active.doc.nodes.some(n => n.name === 'ПолноеИмя')", timeout=8000)

    def test_broken_and_deleted_files(self):
        source = self.source(FORM_XML)
        with self.watched() as page:
            self.form(page)
            asked = []
            page.on("request", lambda r: asked.append(r.url) if "/api/document" in r.url else None)
            # A merge conflict that Git has left in the file.
            write(self.root, FORM_XML, "<<<<<<< HEAD\n" + source)
            expect(page.locator("#status.error")).to_be_visible(timeout=8000)
            # The repeats end. How soon depends on the speed of the machine.
            for _ in range(10):
                count = len(asked)
                page.wait_for_timeout(4000)
                if len(asked) == count:
                    break
            self.assertEqual(len(asked), count)
            self.assertLess(count, 12)
            write(self.root, FORM_XML, source.replace('name="Комментарий"', 'name="Примечание"'))
            expect(page.locator("#outline")).to_contain_text("Примечание", timeout=8000)
            (self.root / FORM_XML).unlink()
            page.wait_for_timeout(1500)
            expect(page.locator("#outline")).to_contain_text("Примечание")
            write(self.root, FORM_XML, source)
            expect(page.locator("#outline")).to_contain_text("Комментарий", timeout=8000)
            open_module(page, COMMON)
            (self.root / COMMON).unlink()
            page.wait_for_function("editor.getModel().getValue() === ''", timeout=8000)
            write(self.root, COMMON, MODULE)
            page.wait_for_function("text => editor.getModel().getValue(1) === text", arg=MODULE, timeout=8000)

    @unittest.skipUnless(shutil.which("git"), "Needs Git")
    def test_branch_switched_by_git(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *args],
                           cwd=self.root, check=True, capture_output=True)

        git("init", "-b", "main")
        git("add", ".")
        git("commit", "-m", "1")
        git("checkout", "-b", "other")
        descriptor_path = f"Documents/{DOCUMENT}.xml"
        write(self.root, descriptor_path, self.source(descriptor_path).replace("Основание", "Договор"))
        write(self.root, FORM_XML, self.source(FORM_XML).replace("</ChildItems>",
              '<InputField name="Договор" id="2"><DataPath>Объект.Договор</DataPath></InputField></ChildItems>', 1))
        write(self.root, COMMON, "// Другая ветка\n" + MODULE)
        write(self.root, SCHEMA, self.source(SCHEMA).replace("Остатки", "Запасы"))
        git("commit", "-am", "2")
        git("checkout", "main")
        with self.watched() as page:
            self.open(page, "object", descriptor_path)
            self.open(page, "dcs", SCHEMA)
            self.form(page)
            open_module(page, COMMON)
            for branch, state in (("other", [True] * 4), ("main", [False] * 4)):
                git("checkout", branch)
                page.wait_for_function("""state => {
                    const [card, schema, form, module] = ["object", "dcs", "form", "bsl"].map(mode =>
                        tabs.findLast(t => t.mode === mode && t.ready));
                    return JSON.stringify(state) === JSON.stringify([
                        card.doc.nodes.some(n => n.name === "Договор"), schema.schema.includes("Запасы"),
                        form.doc.nodes.some(n => n.name === "Договор"), module.model.getValue().includes("Другая ветка")]);
                }""", arg=state, timeout=10000)

    def test_restored_tab_reads_the_new_file(self):
        with self.watched() as page:
            open_module(page, COMMON)
            open_module(page, MANAGER)
            page.evaluate("flushTabs()")
            page.reload()
            wait_for_ide(page)
            page.wait_for_function("path => active?.path === path && active.ready", arg=MANAGER)
            self.replace(COMMON, "Проба1(", "Агент1(")
            page.wait_for_timeout(1000)
            open_module(page, COMMON)
            self.assertIn("Агент1(", self.text(page))

    def test_line_of_a_stop(self):
        reply = dict(session="s1", address="", application="Проба", error="", recording=False, canTerminate=False, version=0,
                     targets=[dict(id="t", kind="Server", user="", number="1", connected=True)],
                     stops={"t": dict(id="r", error="", frames=[dict(name="Проба", line=6, path=COMMON)])})
        settings = dict(types=["Server"], users=[], errors=False, filters=[], points=[])

        def debug(route):
            if route.request.post_data_json["op"] == "evaluate":
                return route.fulfill(status=400, json={"error": "Нет значений"})
            route.fulfill(json=dict(reply, settings=settings))

        with self.watched() as page:
            open_module(page, COMMON)
            page.route("**/api/debug", debug)
            page.evaluate("debugTools.started(debugTools.quickOptions(null).debugSettings)")
            page.wait_for_function("editor.getPosition().lineNumber === 6")
            lines = """() => editor.getModel().getAllDecorations().filter(d => d.options.className === "dbgCurrent")
                .map(d => d.range.startLineNumber)"""
            self.assertEqual(page.evaluate(lines), [6])
            self.agent(page, COMMON, "// Агент\n" + MODULE)
            page.wait_for_function("editor.getModel().getLineContent(1) === '// Агент'", timeout=8000)
            self.assertEqual(page.evaluate(lines), [7])

    def test_stop_delivers_pending_changes(self):
        with self.session() as page:
            page.evaluate("""() => {
                window.eventsSent = [];
                bslContext.ensureStarted = async () => "ready";
                bslContext.rpc = async ({action, path, rebuild}) => {
                    if (action === "checkFile") return new Promise(resolve => { window.finishCheck = resolve; });
                    if (rebuild || action === "dependents") eventsSent.push(rebuild ? "reset" : path);
                    return {items: [], paths: ["pending.bsl"]};
                };
            }""")
            open_module(page, MANAGER)
            page.wait_for_function("!!window.finishCheck")
            page.evaluate("""path => {
                bslDiagnostics.filesChanged([path, "second.bsl"], root => root.workspaceId === "main");
                bslDiagnostics.scanProcess(true).cancel();
                finishCheck({items: []});
            }""", COMMON)
            page.wait_for_function("eventsSent.includes('reset') && eventsSent.includes('second.bsl')")
            self.assertCountEqual(page.evaluate("eventsSent"), [COMMON, "second.bsl", "reset"])
            self.assertEqual(page.evaluate("bslDiagnostics.scanProcess(true).state"), "cancelled")

    def test_stop_disk_queue(self):
        with self.session() as page:
            page.evaluate("""() => {
                window.waiting = [];
                bslContext.ensureStarted = async () => "ready";
                bslContext.rpc = async ({action}) => {
                    if (action === "projectFiles") return {paths: ["first.bsl"]};
                    if (action === "checkFile") return new Promise(resolve => waiting.push(resolve));
                    if (action === "dependents")
                        return {paths: Array.from({length: 20}, (_, i) => "CommonModules/M" + i + "/Ext/Module.bsl")};
                    return {items: [], paths: []};
                };
                $("problems").hidden || $("toggleProblems").click();
                $("toggleProblems").click();
            }""")
            open_module(page, MANAGER)
            page.wait_for_function("!$('checkProject').disabled")
            page.evaluate("$('checkProject').click()")
            page.wait_for_function("waiting.length === 1")
            page.evaluate("""() => {
                $("checkProject").click();
                waiting.pop()({items: []});
            }""")
            page.wait_for_function("bslDiagnostics.scanProcess().state === 'cancelled'")
            page.evaluate("path => bslDiagnostics.filesChanged([path])", COMMON)
            page.wait_for_function("waiting.length === 3")
            expect(page.locator("#checkProject")).to_have_text("Остановить")
            self.assertTrue(page.locator("#checkProject").is_enabled())
            page.wait_for_function("document.querySelector('[data-chain=bsl-callers] .chainStop:not(:disabled)')")
            page.evaluate("""() => {
                $("checkProject").click();
                waiting.forEach(resolve => resolve({items: []}));
            }""")
            self.assertEqual(page.evaluate("bslDiagnostics.scanProcess(true).state"), "cancelled")
            self.assertEqual(page.evaluate("waiting.length"), 3)
            page.evaluate("path => bslDiagnostics.filesChanged([path])", COMMON)
            page.wait_for_function("waiting.length === 6")
            page.evaluate("""() => {
                $("checkProject").disabled = true;
                bslDiagnostics.scanProcess(true).cancel();
                waiting.slice(3).forEach(resolve => resolve({items: []}));
            }""")
            self.assertEqual(page.evaluate("bslDiagnostics.scanProcess(true).state"), "cancelled")
            self.assertEqual(page.evaluate("waiting.length"), 6)

    def test_draft_markers_during_mcp_merges(self):
        with self.session() as page:
            page.evaluate("""() => {
                bslContext.ensureStarted = async () => "ready";
                window.messages = () => monaco.editor.getModelMarkers({resource:active.model.uri}).map(m => m.message);
                window.pendingChecks = [];
                bslContext.rpc = async ({action, text}) => {
                    if (action !== "diagnostic" || !text.includes("// draft")) return {items: [], paths: []};
                    const message = text.includes("Final") ? "final draft" : text.includes("First") ? "first" : "draft";
                    if (message !== "draft") await new Promise(resolve => pendingChecks.push(resolve));
                    return {paths: [], items: [{code:"ParseError", severity:1, message,
                        range:{start:{line:0,character:0},end:{line:0,character:1}}}]};
                };
            }""")
            open_module(page, COMMON)
            page.evaluate("active.model.setValue('// draft\\n' + active.model.getValue())")
            page.wait_for_function("messages().includes('draft')")
            for index, name in enumerate(("First", "Final"), 1):
                page.evaluate("""name => reloadModule(active, {text:active.savedText.replace(/Проба20|First/, name),
                    support:active.support, revision:name, moduleEvents:active.moduleEvents}, {agent:true})""", name)
                page.wait_for_function("n => pendingChecks.length === n", arg=index)
                self.assertEqual(page.evaluate("messages()"), ["draft"])
            page.evaluate("pendingChecks[1]()")
            page.wait_for_function("messages().includes('final draft')")
            page.evaluate("pendingChecks[0]()")
            self.assertEqual(page.evaluate("messages()"), ["final draft"])

    def test_clean_tab_keeps_markers_until_current_check_recovers(self):
        with self.session() as page:
            page.evaluate("""() => {
                bslContext.ensureStarted = async () => "ready";
                window.messages = () => monaco.editor.getModelMarkers({resource:active.model.uri}).map(m => m.message);
                window.pendingChecks = [];
                bslContext.rpc = async ({action, path, text, force}) => {
                    if (action !== "diagnostic" || path !== %r) return {items: [], paths: []};
                    const message = text.includes("Final") ? "final" : text.includes("First") ? "first" : "original";
                    if (message !== "original") {
                        const gate = Promise.withResolvers();
                        pendingChecks.push({message, force, finish: gate.resolve});
                        if (!await gate.promise) return {};
                    }
                    return {paths: [], items: [{code:"ParseError", severity:1, message,
                        range:{start:{line:0,character:0},end:{line:0,character:1}}}]};
                };
            }""" % COMMON)
            open_module(page, COMMON)
            page.wait_for_function("messages().includes('original')")
            for index, name in enumerate(("First", "Final"), 1):
                page.evaluate("""name => reloadModule(active, {text:active.savedText.replace(/Проба20|First/, name),
                    support:active.support, revision:name, moduleEvents:active.moduleEvents}, {agent:true})""", name)
                page.wait_for_function("n => pendingChecks.length === n", arg=index)
                self.assertFalse(page.evaluate("active.dirty"))
                self.assertEqual(page.evaluate("messages()"), ["original"])
            page.evaluate("pendingChecks[1].finish(false)")
            page.wait_for_function("pendingChecks.length === 3")
            self.assertEqual(page.evaluate("messages()"), ["original"])
            self.assertEqual(page.evaluate("pendingChecks.map(c => c.message)"), ["first", "final", "final"])
            self.assertTrue(page.evaluate("pendingChecks[2].force"))
            page.evaluate("pendingChecks[2].finish(true)")
            page.wait_for_function("messages().includes('final')")
            page.evaluate("pendingChecks[0].finish(true)")
            self.assertEqual(page.evaluate("messages()"), ["final"])
            # Two failures in a row: nobody refreshes the old remarks any more, so they must go.
            page.evaluate("""() => reloadModule(active, {text:active.savedText.replace("Final", "First"),
                support:active.support, revision:"again", moduleEvents:active.moduleEvents}, {agent:true})""")
            page.wait_for_function("pendingChecks.length === 4")
            page.evaluate("pendingChecks[3].finish(false)")
            page.wait_for_function("pendingChecks.length === 5")
            self.assertEqual(page.evaluate("messages()"), ["final"])
            page.evaluate("pendingChecks[4].finish(false)")
            page.wait_for_function("messages().length === 0")

    def test_one_failed_service_reply_rechecks_unchanged_text(self):
        requests = []

        def service(route):
            body = route.request.post_data_json
            if body["action"] == "status":
                route.fulfill(json=dict(state="ready", diagnostics=True))
            elif body["action"] == "diagnostic" and body["path"] == COMMON:
                requests.append(body)
                if len(requests) == 1:
                    route.fulfill(json=dict(state="failed"))
                else:
                    route.fulfill(json=dict(items=[dict(code="ParseError", severity=1, message="recovered", range=dict(
                        start=dict(line=0, character=0), end=dict(line=0, character=1)))]))
            else:
                route.fulfill(json={})

        with self.session(route=("**/api/bsl", service)) as page:
            open_module(page, COMMON)
            page.wait_for_function("""monaco.editor.getModelMarkers({resource:active.model.uri})
                .some(m => m.message === 'recovered')""")
            self.assertEqual([r["text"] for r in requests], [MODULE, MODULE])
            self.assertTrue(requests[1]["force"])
            expect(page.locator("#bslStatus")).to_have_attribute("data-state", "ready")

    def test_draft_baseline_and_reset(self):
        with self.session() as page:
            page.evaluate("""() => {
                window.requests = [];
                bslContext.ensureStarted = async () => "ready";
                bslContext.rpc = async body => {
                    requests.push(body);
                    return {items: [], paths: []};
                };
            }""")
            open_module(page, COMMON)
            page.wait_for_function("requests.some(r => r.action === 'diagnostic')")
            page.evaluate("active.model.setValue('// draft')")
            page.wait_for_function("requests.some(r => r.text === '// draft')")
            self.assertEqual(page.evaluate("requests.find(r => r.text === '// draft').initial"), MODULE)
            page.evaluate("""() => {
                for (let i = 0; i < 4; i++) bslDiagnostics.filesChanged([], root => root.workspaceId === "main");
            }""")
            page.wait_for_function("requests.some(r => r.action === 'projectFiles' && r.rebuild)")
            self.assertEqual(page.evaluate("requests.filter(r => r.rebuild).length"), 1)

    def test_problems_of_a_closed_module(self):
        with self.watched() as page:
            open_module(page, MANAGER)
            page.evaluate("""() => {
                window.asked = [];
                bslContext.ensureStarted = async () => "ready";
                bslContext.rpc = async ({action, path}) => {
                    asked.push(action + " " + path);
                    return action === "projectFiles" ? {paths: [%r]} : {items: []};
                };
                $("problems").hidden || $("toggleProblems").click();
                $("toggleProblems").click();
            }""" % COMMON)
            page.wait_for_function("!$('checkProject').disabled")
            page.evaluate("$('checkProject').click()")
            check = "checkFile " + COMMON
            page.wait_for_function("check => asked.includes(check)", arg=check)
            page.evaluate("asked.length = 0")
            self.replace(COMMON, "Проба1(", "Агент1(")
            page.wait_for_function("check => asked.includes(check)", arg=check, timeout=8000)

            page.evaluate("""() => {
                asked.length = 0;
                const rpc = bslContext.rpc;
                let first = true;
                bslContext.rpc = async body => {
                    if (body.action === "projectFiles" && first) {
                        first = false;
                        asked.push("loading");
                        return {state:"running", reason:"metadataReload"};
                    }
                    return rpc(body);
                };
                bslDiagnostics.filesChanged([], root => root.workspaceId === "main");
            }""")
            page.wait_for_function("check => asked.includes('loading') && asked.includes(check)", arg=check)
            asked = page.evaluate("asked")
            self.assertLess(asked.index("loading"), asked.index(check))

    def test_xml_keeps_closed_rows_and_editor_markers(self):
        with self.session() as page:
            page.evaluate("""() => {
                window.requests = [];
                bslContext.ensureStarted = async () => "ready";
                bslContext.rpc = async ({action, path}) => {
                    if (["projectFiles", "dependents", "checkFile", "diagnostic"].includes(action)) requests.push(action);
                    if (action === "projectFiles") return {paths:[%r, %r]};
                    if (action === "dependents") return {paths:[]};
                    return {items:[{code:"ParseError", severity:1, message:path,
                        range:{start:{line:0,character:0},end:{line:0,character:1}}}]};
                };
                $("problems").hidden || $("toggleProblems").click();
                $("toggleProblems").click();
            }""" % (COMMON, MANAGER))
            open_module(page, MANAGER)
            page.wait_for_function("!$('checkProject').disabled")
            page.evaluate("$('checkProject').click()")
            page.wait_for_function("bslDiagnostics.scanProcess()?.state === 'done' && $('problemErrors').textContent === '2'")
            result = page.evaluate("""() => {
                requests.length = 0;
                const timer = window.setTimeout;
                const scheduled = [];
                try {
                    window.setTimeout = fn => scheduled.push(fn.name);
                    bslDiagnostics.filesChanged(["Catalogs/Товары.xml", "Catalogs/Товары/Forms/Карточка/Ext/Form.xml"]);
                } finally { window.setTimeout = timer; }
                return [scheduled, requests, $("problemErrors").textContent,
                    monaco.editor.getModelMarkers({resource:active.model.uri}).map(m => m.message)];
            }""")
            self.assertEqual(result, [[], [], "2", [MANAGER]])
            page.evaluate('bslDiagnostics.filesChanged(["CommonModules/Общий.xml"])')
            page.wait_for_function("requests.includes('dependents')")
            self.assertEqual(page.evaluate("requests"), ["dependents"])

    def test_explicit_scan_waits_for_metadata(self):
        with self.session() as page:
            open_module(page, MANAGER)
            page.evaluate("""() => {
                window.requests = [];
                bslContext.ensureStarted = async () => "ready";
                bslContext.rpc = async ({action}) => {
                    if (action === "projectFiles") {
                        requests.push(action);
                        if (requests.length === 1) return {state:"running", reason:"metadataReload"};
                        return {paths:["first.bsl"]};
                    }
                    if (action === "checkFile") requests.push(action);
                    return {items:[], paths:[]};
                };
                $("problems").hidden || $("toggleProblems").click();
                $("toggleProblems").click();
            }""")
            page.wait_for_function("!$('checkProject').disabled")
            page.evaluate("$('checkProject').click()")
            page.wait_for_function("bslDiagnostics.scanProcess()?.state === 'done'")
            self.assertEqual(page.evaluate("requests"), ["projectFiles", "projectFiles", "checkFile"])


if __name__ == "__main__":
    unittest.main()
