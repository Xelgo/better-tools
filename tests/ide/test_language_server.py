"""Language of the reader, including requests sharing one workspace and jobs sharing one worker."""

import ast
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import test_language as ui
import test_module_panel as browser
from bsl_host import ElectronHost
from bsl_service import LanguageServer
from base_status import BaseStatus
import debug_agent
from debug_http import DebugHTTP
from debug_session import DebugSession
from event_log import EventLog
import git_history
import git_ops
import git_restore
import git_workspace
from incremental import broken_xml
import language
from language import tr
from metadata import Dump
from object_check import Check
from object_kinds import KINDS
from platform1c import Platform
from rights import Rights
from properties import _STANDARD_NAMES, inspect_xml, translate_properties


class ServerLanguage(unittest.TestCase):
    def test_attribute_rename_in_interrupted_writes(self):
        from project_writes import operation_title

        title = "Переименование реквизита Document.Заказ.Attribute.Цена"
        with language.using("en"):
            self.assertEqual(operation_title(title), "Rename attribute Document.Заказ.Attribute.Цена")
            self.assertEqual(operation_title("Цена"), "Цена")
        self.assertEqual(operation_title(title), title)

    def test_damaged_picture(self):
        from pictures import check_image

        for lang, message in (("ru", "Повреждённое изображение PNG"), ("en", "Corrupt PNG image")):
            with language.using(lang), self.assertRaisesRegex(ValueError, message):
                check_image(b"", "png")

    def test_forms_and_context(self):
        numbers = [0, 1, 2, 5, 11, 12, 14, 21, 22, 111]
        with ThreadPoolExecutor(1) as pool:
            with language.using("en"):
                read = language.localized(lambda: tr("Имя"))
                self.assertEqual([tr.n(i, "модуль|модуля|модулей") for i in numbers], ["modules", "module"] + ["modules"] * 8)
            self.assertEqual(pool.submit(read).result(), "Name")
            self.assertEqual(pool.submit(tr, "Имя").result(), "Имя")
        self.assertEqual([tr.n(i, "модуль|модуля|модулей") for i in numbers],
                         ["модулей", "модуль", "модуля", "модулей", "модулей",
                          "модулей", "модулей", "модуль", "модуля", "модулей"])

    def test_data_and_cached_choices_are_unchanged(self):
        raw = ('<Form version="2.20"><ChildItems><InputField name="Да" id="1">'
               '<DataPath>Объект.Имя</DataPath></InputField></ChildItems></Form>').encode()
        original = deepcopy(inspect_xml(raw))
        with language.using("en"):
            report = inspect_xml(raw)
            self.assertEqual(report, original)
            translate_properties(report["nodes"])
            item = report["nodes"][1]
            self.assertEqual(item["name"], "Да")
            path = next(p for p in item["props"] if p["key"] == "DataPath")
            self.assertEqual((path["label"], path["value"]), ("Data path", "Объект.Имя"))
            self.assertIn("Width", [p["label"] for p in item["props"]])
            self.assertEqual(_STANDARD_NAMES["Code"], "Код")
            props = [{"key": "DefaultLanguage", "label": "Основной язык",
                      "choices": {"": "Не выбрано", "Language.Да": "Да"}},
                     {"key": "Flag", "label": "Имя", "choices": {"true": "Да"}},
                     {"key": "ScriptVariant", "label": "Вариант встроенного языка",
                      "choices": {"Russian": "Русский", "English": "Английский"}}]
            translate_properties([dict(kind="Configuration", props=props)])
            self.assertEqual(props[0]["choices"]["Language.Да"], "Да")
            self.assertEqual(props[1]["choices"], {"true": "Yes"})
            self.assertEqual(props[2]["choices"], {"Russian": "Russian", "English": "English"})
        self.assertEqual(inspect_xml(raw), original)

    def test_meanings_in_the_property_palette(self):
        source = {"Enter": "Вход", "EnterOnInput": "Вход при вводе", "PostalCode": "Индекс",
                  "Row": "Строка", "Send": "Отправить", "None": "Нет", "false": "Нет"}
        props = [dict(key="Type", label="Вид", choices=source), dict(key="View", label="Вид"),
                 dict(key="RowSelectionMode", label="Имя", value="Row", display="Строка", choices=source)]
        with language.using("en"):
            translate_properties([dict(kind="Form", props=props)])
        self.assertEqual([p["label"] for p in props], ["Type", "View", "Name"])
        self.assertEqual(props[0]["choices"], {"Enter": "Enter", "EnterOnInput": "Enter on input",
                         "PostalCode": "Postal code", "Row": "Row", "Send": "Send", "None": "None", "false": "No"})
        self.assertEqual(props[2]["display"], "Row")
        self.assertEqual(source["Row"], "Строка")

    def test_role_labels_leave_object_addresses_intact(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            browser.write(root, "Configuration.xml", browser.descriptor("Configuration", "Имя", "<Catalog>Да</Catalog>"))
            browser.write(root, "Roles/Роль.xml", browser.descriptor("Role", "Роль"))
            model = Rights(Dump(root), "Roles/Роль/Ext/Rights.xml")
            with language.using("en"):
                rights = model.document()["rights"]
            self.assertEqual(rights["labels"]["Catalog"], "Catalogs")
            self.assertIn("Catalog.Да", rights["objects"])
            self.assertEqual(model.document()["rights"]["labels"]["Catalog"], "Справочники")

    def test_git_labels_and_literal_braces(self):
        path = "Catalogs/Имя.xml"
        operation = Mock(changes={path: " M"})
        operation.outside.return_value = False
        operation.git.side_effect = ValueError("Ошибка {str}")
        with language.using("en"):
            row = git_history.composition([("M", path, "")], "")["objects"][0]
            self.assertEqual((row["title"], row["group"], row["name"], row["path"]), ("Catalog", "Catalogs", "Имя", path))
            self.assertEqual(KINDS["Catalog"], "Справочник")
            self.assertEqual(git_workspace.safe_error("Git ssh://..."), "Git [URL]")
            self.assertTrue(git_restore.sides(path, b"A", b"\xef\xbb\xbfA")["note"].startswith("Only the UTF-8"))
            with self.assertRaises(ValueError) as failure:
                git_ops.Operations.push_stash(operation, "")
            self.assertIn("created stash@{0}.", str(failure.exception))
            self.assertTrue(str(failure.exception).endswith("Ошибка {str}"))
        self.assertEqual(git_restore.sides(path, b"A", b"\xef\xbb\xbfA")["note"],
                         "Меняется только отметка UTF-8 (BOM) в начале файла.")
        with self.assertRaises(ValueError) as failure:
            git_ops.Operations.push_stash(operation, "")
        self.assertIn("создать запись stash@{0}.", str(failure.exception))

    def test_reference_preserves_metadata_name(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            browser.write(root, "Configuration.xml", browser.descriptor("Configuration", "Имя"))
            check = Check(Dump(root), ide=True)
            for lang in ("en", "ru"):
                with language.using(lang):
                    check.reference("Catalog.Да", "Configuration.xml", None, "Example")
            self.assertEqual([row["message"] for row in check.findings], [
                '"Catalog.Да": Catalog.Да is missing from the configuration.',
                '"Catalog.Да": в конфигурации нет Catalog.Да.'])

    def test_cached_support_error_follows_the_request(self):
        with TemporaryDirectory() as folder:
            dump = Dump(folder)
            with patch.object(dump.support, "error", "Правила поддержки"):
                self.assertEqual(dump.support.error, "Правила поддержки")
            self.assertEqual(dump.support.error, "")
            dump.support_path.parent.mkdir()
            dump.support_path.write_bytes(b"invalid")
            with language.using("en"):
                cached = dump.support
                self.assertTrue(cached.error.startswith("Read-only."))
            self.assertIs(dump.support, cached)
            self.assertTrue(dump.support.error.startswith("Только чтение."))

    def test_queue_and_history(self):
        with TemporaryDirectory() as folder:
            log = EventLog(Path(folder))
            finished, ready, resume = threading.Event(), threading.Event(), threading.Event()
            platform = Platform(events=log, versions=[], on_finish=finished.set)
            seen, builds = [], []

            def transfer(activity):
                ready.set()
                if not resume.wait(10):
                    raise TimeoutError
                activity.step(tr("Подключение к базе"))

            def build(path, base, returned, *, on_publish, version=""):
                seen.append((path.name, tr("Имя"), version))
                returned(0)
                output = Path(folder) / "bin" / path.with_suffix(".erf" if version else ".epf")
                on_publish(output)
                return output

            def report(state, message, *_):
                if state == "done":
                    with language.using("ru"):
                        builds.append((str(message), language.render(message)))

            platform.build_external = build
            try:
                with language.using("en"):
                    platform.start_transfer("Имя", 1, transfer, files_only=True)
                self.assertTrue(ready.wait(10))
                platform.enqueue_build(Path("Да"), {"name": "Имя"}, report=report)
                with language.using("en"):
                    platform.enqueue_build(Path("Нет"), None, report=report, version="8.3.27")
                resume.set()
                self.assertTrue(finished.wait(10))
                self.assertEqual(seen, [("Да", "Имя", ""), ("Нет", "Name", "8.3.27")])
                self.assertEqual(builds, [("Сборка завершена", "Сборка завершена"),
                                          ("Build completed", "Сборка завершена")])
                steps = platform.progress["process"]["steps"]
                self.assertEqual([s["title"] for s in steps], ["Connecting to infobase", "Сборка Да", "Build Нет"])
                rows = log.read(0)["entries"]
                self.assertEqual([r["message"] for r in rows[-3:]], [
                    "Platform command completed", "Внешняя обработка Да.epf успешно обновлена.",
                    "External report Нет.erf updated successfully."])
                self.assertEqual([r["outputPath"] for r in rows[-2:]],
                                 [str(Path(folder) / "bin" / file) for file in ("Да.epf", "Нет.erf")])
            finally:
                resume.set()
                log.close()

    def test_analyzer_failure_seen_by_mcp(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, ONEC_NO_LSP="1"):
            service = LanguageServer(Dump(folder))
            self.addCleanup(service.close)
            with language.using("en"):
                service._start()
                self.assertNotIn("отключён", service.status()["reason"])
            for action in ("status", "checkFile"):
                self.assertEqual(service.assist(dict(action=action))["reason"], "Анализатор отключён переменной ONEC_NO_LSP.")

    def test_debugger_failure_seen_by_mcp(self):
        workspace = Mock(guard=threading.Lock(), points=[], agent_points={})
        session = Mock(lock=threading.Lock(), targets={}, connected=set(), stops={}, listener_error="",
                       monitor_error="", error="", cursor=None, restore_pending=True, application="Test")
        http = DebugHTTP("//:1", "test")
        http.connection = Mock()
        http.connection.return_value.request.side_effect = OSError("external")
        session.send_points.side_effect = lambda _: http.send("test")
        with language.using("en"):
            DebugSession.restore_points(session)
            self.assertNotIn("Нет ответа", session.listener_error)
        self.assertEqual(debug_agent.state(workspace, session)["error"], "Нет ответа сервера отладки 1С (test) · external")
        session.listener_error = "External 1C message"
        self.assertEqual(debug_agent.state(workspace, session)["error"], "External 1C message")

    def test_session_errors_follow_each_reader(self):
        session = DebugSession("test", dict(owner="p", base={"name": "Test"}), [])
        session.http = DebugHTTP("//:1", "test")
        session.listener_error = tr.shared("Нет ответа сервера отладки 1С ({command}) · {exc}",
                                           {"command": "ping", "exc": "Тайм-аут"})
        session.stops = {"a": {"error": tr.shared("Ошибка 1С")}, "b": {"error": "Ошибка 1С"}}
        session.error_view = {"text": tr.shared("Ошибка 1С")}
        session.measure_error = tr.shared("Не удалось сохранить замер. {exc}", {"exc": "IO"})
        with language.using("en"):
            state = session.command({"op": "state"})
            self.assertEqual(state["error"], "No response from 1C debug server (ping) · Тайм-аут")
            self.assertEqual(state["stops"]["a"]["error"], "1C error")
            self.assertEqual(state["stops"]["b"]["error"], "Ошибка 1С")
            self.assertEqual(state["errorView"]["text"], "1C error")
            self.assertEqual(state["measureError"], tr("Не удалось сохранить замер. {exc}", {"exc": "IO"}))
        state = session.command({"op": "state"})
        self.assertEqual(state["stops"]["a"]["error"], "Ошибка 1С")
        self.assertEqual(state["error"], "Нет ответа сервера отладки 1С (ping) · Тайм-аут")

    def test_calculation_error_keeps_original_details(self):
        status = Mock()
        status.snapshot.side_effect = broken_xml("Цена.xml", ValueError("Не найдено"))
        group = BaseStatus.compare(status, {}, {"id": "p"}, None, {}, {})
        with language.using("en"):
            self.assertEqual(BaseStatus.translated(group)["details"], "XML error in file Цена.xml · Не найдено")
        self.assertEqual(group["details"], "Ошибка XML в файле Цена.xml · Не найдено")

    def test_analyzer_language_on_start(self):
        host = ElectronHost()
        frames = []
        host.send = lambda key, frame: frames.append(frame)
        for lang in ("ru", "en"):
            with language.using(lang):
                channel = host.open("module", "file")
        self.assertEqual([json.loads(b64decode(frame.split()[1])) for frame in frames],
                         [["module", "file"], ["module", "file", "en"]])
        frame = channel.key + b" exit " + b64encode(b'["BSL Analyzer","7",null]')
        with patch("sys.stdin", Mock(buffer=[frame])):
            host.serve()
        self.assertEqual(channel.reason, "BSL Analyzer · exit code 7")
        self.assertEqual(language.render(channel.reason), "BSL Analyzer · код завершения 7")

    def test_report_unwrapped_messages(self):
        # Advisory. Data, source code and protocol tokens may legitimately be in Russian.
        for file in sorted(ui.READER.glob("*.py")):
            if file.stem in {"database_update", "debug_agent", "module_methods", "workspace_mcp"}:
                continue
            tree = ast.parse(file.read_bytes())
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
                values = [arg.value for arg in node.keywords if arg.arg in {"message", "error", "warning", "hint"}]
                if name.endswith("Error") or name in {"step", "fail", "Conflict", "Changed"}:
                    values.extend(node.args[:1])
                for value in values:
                    if isinstance(value, (ast.Constant, ast.JoinedStr)) and ui.CYRILLIC.search(ast.unparse(value)):
                        print("Unwrapped", file.name, value.lineno, ast.unparse(value))


class ReaderWindows(browser.Browser):
    window = ui.Workspace.window
    ready = ui.Workspace.ready

    def test_missing_form(self):
        with self.session() as page:
            path = f"Documents/{browser.DOCUMENT}/Forms/НетТакойФормы/Ext/Form.xml"
            for lang, message in (("ru", "Файл не найден."), ("en", "File not found.")):
                with self.subTest(lang=lang):
                    reply = page.request.get(page.url + "api/document", params={"path": path},
                                             headers={"X-Better-Tools-Language": lang})
                    self.assertEqual(reply.status, 404)
                    self.assertEqual(reply.json(), {"error": message})

    def test_definition_and_clipboard_messages(self):
        with self.window() as page:
            page.evaluate("path => window.openReference(path)", browser.COMMON)
            page.wait_for_function("active?.mode === 'bsl' && active.ready && editor.getModel() === active.model")
            page.evaluate("""() => {
                editor.setValue("Unknown.Price");
                jumpLine(1, 10);
                return bslContext.goToDefinition();
            }""")
            ui.expect(page.locator("#status")).to_contain_text("Definition not found")
            ui.shot(page, "definition")
            message = page.evaluate("""async () => {
                const read = async () => { throw new DOMException("Denied", "NotAllowedError"); };
                Object.defineProperty(navigator, "clipboard", {value: {read}});
                return ideClipboard.read("text/plain").catch(error => error.message);
            }""")
            self.assertEqual(message, "Allow this site to access the clipboard in your browser settings.")

    def test_changed_only(self):
        from test_git_tree import start

        start(self.root)
        with self.window() as page:
            ui.expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            page.get_by_role("button", name="Changed only", exact=True).click()
            ui.expect(page.locator("#tree p")).to_have_text("No uncommitted changes")
            ui.expect(page.locator("#showAll")).to_have_text("Show all")
            ui.shot(page, "changed-only")
            page.click("#showAll")
            ui.expect(page.locator("#changedOnly")).to_have_attribute("aria-pressed", "false")

    def test_copy_dialog(self):
        self.copy_dialog()

    def test_copy_during_open(self):
        self.copy_dialog(hold_branch=True)

    def test_copy_before_branch_reply(self):
        self.copy_dialog(hold_branch=True, early_key=True)

    def copy_source(self):
        from test_copy_objects import configuration, descriptor, object_path, write

        self.root = self.folder / "copy"
        configuration(self.root, [("AccumulationRegister", "Остатки"), ("HTTPService", "Выгрузка")])
        write(self.root, "AccumulationRegisters/Остатки.xml", descriptor("AccumulationRegister", "Остатки"))
        write(self.root, object_path("HTTPService", "Выгрузка"),
              descriptor("HTTPService", "Выгрузка", properties="<RootURL>api</RootURL>"))

    def test_late_copy_preview(self):
        self.copy_source()
        with self.window() as page:
            tree = page.locator("#tree")
            page.fill("#filter", "Выгрузка")
            tree.get_by_text("Выгрузка", exact=True).first.click()
            page.wait_for_function("active?.ready && active.n.label === 'Выгрузка'")
            held = []
            page.route("**/api/objects", held.append, times=1)
            page.evaluate("""() => {
                const run = window.runTreeCommand;
                window.runTreeCommand = id => {
                    window.runTreeCommand = run;
                    window.firstCopy = run(id);
                };
            }""")
            with page.expect_request("**/api/objects"):
                tree.press("F9")
            page.fill("#filter", "Остатки")
            tree.get_by_text("Остатки", exact=True).first.click()
            page.wait_for_function("active?.ready && active.n.label === 'Остатки'")
            tree.press("F9")
            fields = page.locator("#wsFields")
            ui.expect(fields).to_contain_text("Cannot paste.")
            route, = held
            route.fulfill(response=route.fetch())
            page.evaluate("() => window.firstCopy")
            ui.expect(fields).to_contain_text("Cannot paste.")
            ui.expect(page.locator("#wsApply")).to_be_hidden()

    def copy_dialog(self, hold_branch=False, early_key=False):
        self.copy_source()
        with self.window() as page:
            tree = page.locator("#tree")
            for name, message in (("Остатки", 'Copy the register "Остатки"'), ("Выгрузка", 'Root URL "Выгрузка1"')):
                page.fill("#filter", name)
                row = tree.get_by_text(name, exact=True).first
                delay = hold_branch and name == "Выгрузка"
                if delay:
                    held = []
                    page.route("**/api/branch?*", held.append, times=1)
                row.click()
                page.click("#locate")
                if delay:
                    if early_key:
                        tree.press("F9")
                    route, = held
                    route.fulfill(response=route.fetch())
                    page.wait_for_function("active?.ready && active.n.label === 'Выгрузка'")
                if not (delay and early_key):
                    tree.press("F9")
                ui.expect(page.locator("#wsDialog")).to_be_visible()
                ui.expect(page.locator("#wsFields")).to_contain_text(message)
                if name == "Остатки":
                    ui.expect(page.locator("#wsFields")).to_contain_text("Cannot paste.")
                    ui.expect(page.locator("#wsApply")).to_be_hidden()
                    ui.shot(page, "copy-blocked")
                else:
                    ui.expect(page.locator("#treeCopyName")).to_have_value("Выгрузка1")
                    ui.expect(page.locator("#wsApply")).to_have_text("Copy")
                    ui.expect(page.locator('#palette [data-key="Module"] label')).to_have_text("Module")
                    ui.shot(page, "copy-service")
                page.click("#wsCancel")

    def test_status_after_launch(self):
        with self.window() as page:
            result = page.evaluate("""() => {
                const request = {status: $("status").firstChild};
                status("Выгрузка");
                const job = {chainId: "launch", state: "done", message: "Designer", request};
                projects.progress(job);
                projects.progress({...job, request: null});
                return [$("wsProgress").textContent, $("status").textContent];
            }""")
            self.assertEqual(result, ["Command completed", "Выгрузка"])

    def test_later_keeps_each_window_language_until_reload(self):
        def check(window, lang, label, error):
            self.assertEqual(window.locator("html").get_attribute("lang"), lang)
            result = window.evaluate("""async () => {
                const doc = await api("document", "Configuration.xml");
                const name = doc.nodes[0].props.find(p => p.key === "Name");
                const message = await projects.post({theme:"bad"}, "theme").catch(e => e.message);
                return [name.label, name.value, message];
            }""")
            self.assertEqual(result, [label, "Пример", error])

        with self.window("ru-RU") as page:
            other = self.browser.new_page(locale="ru-RU")
            try:
                other.goto(page.url)
                self.ready(other)
                ui.Workspace.settings(self, page)
                page.select_option("#wsLanguage", "en")
                page.click("#wsApply")
                page.get_by_role("button", name="Позже", exact=True).click()
                check(page, "ru", "Имя", "Проверьте тему IDE")
                check(other, "ru", "Имя", "Проверьте тему IDE")
                other.reload()
                self.ready(other)
                check(other, "en", "Name", "Check IDE theme")
                check(page, "ru", "Имя", "Проверьте тему IDE")
                page.reload()
                self.ready(page)
                check(page, "en", "Name", "Check IDE theme")
            finally:
                other.close()

    def test_shared_setting_and_mcp(self):
        with self.window("ru-RU") as page:
            url = page.url + "api/"
            headers = {"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"}
            key = page.request.get(url + "mcp").json()["mcpServers"]["better-tools"]["args"][2]
            other = self.browser.new_page(locale="en-US")
            try:
                for lang, label, message in (("en", "Name", "Check IDE theme"), ("ru", "Имя", "Проверьте тему IDE")):
                    response = page.request.post(url + "language", headers=headers, data={"language": lang})
                    self.assertEqual(response.json()["lang"], lang)
                    other.goto(page.url)
                    self.ready(other)
                    self.assertEqual(other.locator("html").get_attribute("lang"), lang)
                    for window in (page, other):
                        error = window.request.post(url + "theme", headers=headers, data={"theme": "bad"})
                        self.assertEqual(error.status, 400)
                        self.assertEqual(error.json()["error"], message)
                        doc = window.request.get(url + "document", params={"path": "Configuration.xml"}).json()
                        prop = next(p for p in doc["nodes"][0]["props"] if p["key"] == "Name")
                        self.assertEqual((prop["label"], prop["value"]), (label, "Пример"))
                    agent = {**headers, "X-Better-Tools-Workspace": key, "X-Better-Tools-Language": "en"}
                    error = page.request.post(url + "theme", headers=agent, data={"theme": "bad"})
                    self.assertEqual(error.json()["error"], "Проверьте тему IDE")
            finally:
                other.close()

    def test_search_errors_on_the_page_and_in_mcp(self):
        with self.window("en-US") as page:
            url = page.url + "api/"
            key = page.request.get(url + "mcp").json()["mcpServers"]["better-tools"]["args"][2]
            agent = {"Origin": page.url.rstrip("/"), "X-1C-Editor": "1", "X-Better-Tools-Workspace": key}
            for target, text, original in (
                ({"offset": 1000}, "Search not found or expired.", "Поиск не найден или устарел."),
                ({"modulePath": "CommonModules/Lost/Ext/Module.bsl", "method": "A"}, "Module not found.", "Модуль не найден."),
                ({"modulePath": browser.COMMON}, "Specify the method name", "Укажите имя метода"),
                ({"fqn": "Catalog.Lost"}, "Top-level object not found.", "Объект верхнего уровня не найден."),
            ):
                body = dict(target, searchId="lost-search")
                error = page.evaluate("body => projects.post(body, 'usages').catch(e => e.message)", body)
                self.assertTrue(error.startswith(text), error)
                reply = page.request.post(url + "usages", headers=agent, data=body)
                self.assertEqual(reply.status, 400)
                self.assertTrue(reply.json()["error"].startswith(original), reply.json())

    def test_unsupported_system_language(self):
        with self.window("ru-RU", ONEC_SYSTEM_LANGUAGE="de-DE") as page:
            self.assertEqual(page.locator("html").get_attribute("lang"), "en")
            self.assertEqual(page.evaluate("async () => (await projects.post({theme:'bad'}, 'theme')"
                                           ".catch(e => e.message))"), "Check IDE theme")
