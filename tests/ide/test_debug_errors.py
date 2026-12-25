"""Errors in the debugger. 1C sends a stop and the error of its condition as two events.
The button of the error window of 1C opens the module at the line of the error."""

import base64
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import test_module_panel
from check_forms import descriptor, write
from clean_dump import CATALOG, DOCUMENT, FORM, dump
from debug_modules import PROPERTIES
from debug_session import DebugSession
from test_module_panel import COMMON, MANAGER, expect, open_module

TARGET = "<targetID><id>t</id><targetType>Server</targetType></targetID>"
STACK = (f"<result><cmdID>callStackFormed</cmdID>{TARGET}<callStack><lineNo>5</lineNo><presentation>"
         f"{base64.b64encode('Проба'.encode()).decode()}</presentation></callStack></result>")
ERROR = (f"<result><cmdID>rteOnBPConditionProcessing</cmdID>{TARGET}<errorInfo><exception>"
         "<descr>Переменная не определена</descr></exception></errorInfo></result>")
OBJECT = f"Catalogs/{CATALOG}/Ext/ObjectModule.bsl"
CAUSES = "Деление на 0 → Ошибка при выполнении обработчика → Ошибка при вызове метода (Записать)"


def encoded(text):
    # 1C breaks base64 into lines.
    return base64.encodebytes(text.encode()).decode()


def record(line, module="", name="", text="", exception=""):
    return (f"<errorInfo>{module}{exception}<moduleName>{name}</moduleName><lineNo>{line}</lineNo>"
            f"<descr>{encoded(text)}</descr></errorInfo>")


def pressed(*records, target=TARGET):
    return f"<result><cmdID>errorViewInfo</cmdID>{target}{''.join(records)}</result>"


def module_id(root, path, extension=""):
    owner = "Configuration" if path.startswith("Ext/") else path.partition("/Ext/")[0]
    uid = re.search('uuid="(.+?)"', (root / (owner + ".xml")).read_text("utf-8-sig"))[1]
    return (f"<moduleID><extensionName>{extension}</extensionName><objectID>{uid}</objectID>"
            f"<propertyID>{PROPERTIES[path.rpartition('Ext/')[2][:-4]]}</propertyID></moduleID>")


def chain(outer, inner):
    """The recorded answer: an error in an object module that a common module has written."""
    cause = ('<exception module="Справочник.Модуль" line="2"><descr>{Справочник.Модуль(2)}: Деление на 0</descr>'
             "<message>Деление на 0</message></exception>")
    nested = cause.replace("exception", "inner")
    handler = f"<descr/><inner><descr>Ошибка при выполнении обработчика</descr>{nested}</inner>"
    return (
        record(3, outer, "ОбщийМодуль.Модуль", "Ошибка при вызове метода (Записать)",
               '<exception line="3"><descr>{ОбщийМодуль.Модуль(3)}: Ошибка при вызове метода (Записать)</descr>'
               f"<inner>{handler}</inner><message>Ошибка при вызове метода (Записать)</message></exception>"),
        record(-1, exception=f"<exception>{handler}</exception>"),
        record(2, inner, "Справочник.Модуль", "{Справочник.Модуль(2)}: Деление на 0", cause),
    )


class Listener(unittest.TestCase):
    def listen(self, *replies, projects=(), **options):
        session = DebugSession("x", dict(owner="main", base=dict(name="Проба")), projects, **options)
        session.types, session.users = ["Server"], set()
        session.settings = {}
        replies = iter(replies)

        def ping(_):
            events = next(replies, None)
            if events is None:
                session.done.set()
            return ElementTree.fromstring(f"<response>{events or ''}</response>")

        session.http = Mock(send=ping)
        session.listen()
        session.done.clear()
        return session


class ConditionError(Listener):
    def test_any_order(self):
        for events in (STACK + ERROR, ERROR + STACK):
            session = self.listen(events)
            self.assertEqual(session.stops["t"]["error"], "Переменная не определена")
            self.assertEqual(session.error, "")

    def test_next_stop_has_no_old_error(self):
        self.assertEqual(self.listen(STACK + ERROR, STACK).stops["t"]["error"], "")


class ErrorWindow(Listener):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = dump(Path(temp.name) / "src")
        self.extension = Path(temp.name) / "extension"
        write(self.extension, "Configuration.xml", descriptor("Configuration", "Дополнение"))
        write(self.extension, "Ext/SessionModule.bsl", "// Проба")
        self.shown = []

    def view(self, *replies):
        projects = [dict(id="main", kind="configuration", path=str(self.root)),
                    dict(id="ext", kind="extension", owner="main", path=str(self.extension))]
        session = self.listen(*replies, projects=projects, on_stop=lambda **event: self.shown.append(event))
        self.session = session
        return session.command(dict(op="state")).get("errorView")

    def recorded(self):
        return pressed(*chain(module_id(self.root, COMMON), module_id(self.root, OBJECT)))

    def test_place_and_causes(self):
        self.assertEqual(self.view(self.recorded()),
                         dict(path=OBJECT, line=2, module="Справочник.Модуль", text=CAUSES))
        self.assertEqual(self.shown, [dict(error_view=True)])
        # The target of the error may have ended. It must not come back to the list.
        self.assertEqual(self.session.targets, {})

    def test_given_once(self):
        self.assertIsNotNone(self.view(self.recorded()))
        self.assertNotIn("errorView", self.session.command(dict(op="state")))

    def test_last_press_wins(self):
        other = pressed(record(3, module_id(self.root, COMMON), text="Другая ошибка"))
        self.assertEqual(self.view(self.recorded() * 2, other)["text"], "Другая ошибка")

    def test_line_in_exception_and_encoded_text(self):
        view = self.view(pressed(record(-1, module_id(self.root, COMMON), text="Первая\n  строка",
                                        exception='<exception line="7"/>')))
        self.assertEqual((view["path"], view["line"], view["text"]), (COMMON, 7, "Первая строка"))

    def test_extension(self):
        view = self.view(pressed(record(1, module_id(self.extension, "Ext/SessionModule.bsl", "Дополнение"))))
        self.assertEqual((view["path"], view["text"]), ("@ext/Ext/SessionModule.bsl", "Ошибка 1С"))

    def test_extension_form_missing_from_existing_index(self):
        base = f"Documents/{DOCUMENT}/Forms/{FORM}"
        path = base + "/Ext/Form/Module.bsl"
        write(self.extension, base + ".xml", descriptor("Form", FORM))
        write(self.extension, path, "// Модуль формы")
        uid = re.search('uuid="(.+?)"', (self.extension / "Configuration.xml").read_text("utf-8-sig"))[1]
        write(self.extension, "ConfigDumpInfo.xml", f'<Dump><Metadata name="Configuration.Дополнение" id="{uid}"/></Dump>')
        name = f"Дополнение Документ.{DOCUMENT}.Форма.{FORM}.Форма"
        view = self.view(pressed(record(6, module_id(self.extension, path, "Дополнение"), name, "Test")))
        self.assertEqual(view, dict(path="@ext/" + path, line=6, module=name, text="Test"))

    def test_unknown_place(self):
        foreign = module_id(self.root, OBJECT, "Чужое")
        # The outer module is known, but the error is not there.
        view = self.view(pressed(*chain(module_id(self.root, COMMON), foreign)))
        self.assertEqual(view, dict(path="", line=2, module="Справочник.Модуль", text=CAUSES))
        for records in ((), (record(-1, module_id(self.root, COMMON)),)):
            view = self.view(pressed(*records))
            self.assertEqual((view["path"], view["line"], view["text"]), ("", 0, "Ошибка 1С"))
        self.assertEqual(len(self.shown), 3)

    def test_other_targets(self):
        client = TARGET.replace("Server", "ManagedClient")
        self.assertIsNone(self.view(pressed(record(1), target=client)))
        self.session.excluded.add("t")
        self.session.http = None
        self.session.event(ElementTree.fromstring(self.recorded()))
        self.assertIsNone(self.session.error_view)
        self.assertEqual(self.shown, [])

    def test_ended_session(self):
        self.view()
        self.session.event(ElementTree.fromstring(self.recorded()))
        self.session.close()
        self.assertEqual(self.session.command(dict(op="state")), {})


class ErrorPage(test_module_panel.Browser):
    def test_page_opens_the_module(self):
        reply = dict(session="s1", address="", application="Проба", targets=[], stops={}, error="",
                     recording=False, canTerminate=False, version=0)
        settings = dict(types=["Server"], users=[], errors=False, filters=[], points=[])
        state = {"running": True, "views": []}

        def debug(route):
            answer = dict(reply) if state["running"] else {}
            if state["running"] and route.request.post_data_json.get("session") != "s1":
                answer["settings"] = settings
            if state["running"] and state["views"]:
                answer["errorView"] = state["views"].pop(0)
            route.fulfill(json=answer)

        def error(path, line, text=CAUSES):
            return dict(path=path, line=line, module="Справочник.Модуль", text=text)

        def at(page, path, line):
            page.wait_for_function("""([path, line]) => active?.ready && active.path === path &&
                editor.getModel() === active.model && editor.getPosition().lineNumber === line""", arg=[path, line])

        with self.session() as page:
            open_module(page, COMMON)
            page.route("**/api/debug", debug)
            page.evaluate("options => debugTools.started(options)", settings)
            page.wait_for_function("debugTools.connected()")
            page.evaluate("""path => {
                const documentGate = Promise.withResolvers(), raiseGate = Promise.withResolvers();
                const original = window.api;
                window.arrivalTest = { documentGate, raiseGate, raised: [] };
                window.api = async (op, rel) => {
                    if (op === 'document' && rel === path) await documentGate.promise;
                    return original(op, rel);
                };
                window.oneCErrorArrival = { async raise() {
                    arrivalTest.raised.push([active.path, editor.getPosition().lineNumber]);
                    await raiseGate.promise;
                } };
            }""", MANAGER)
            state["views"] = [error(MANAGER, 6)]
            arrival = page.locator(".monaco-editor .dbgErrorArrival").first
            page.wait_for_function("path => active?.path === path && !active.ready", arg=MANAGER)
            self.assertEqual(page.evaluate("arrivalTest.raised"), [])
            expect(arrival).to_have_count(0)
            page.evaluate("arrivalTest.documentGate.resolve()")
            at(page, MANAGER, 6)
            self.assertEqual(page.evaluate("arrivalTest.raised"), [[MANAGER, 6]])
            expect(arrival).to_have_count(0)
            page.evaluate("arrivalTest.raiseGate.resolve()")
            expect(arrival).to_have_css("animation-iteration-count", "3")
            self.assertEqual(page.evaluate("""() => editor.getModel().getAllDecorations()
                .find(d => d.options.className === 'dbgErrorArrival')?.range.startLineNumber"""), 6)
            expect(page.locator("#dbgStatus")).to_have_text("Строка 6 · " + CAUSES)
            expect(page.locator("#status")).to_have_text("Строка 6 · " + CAUSES)
            # A long chain of causes stays inside the bar.
            page.evaluate("status('Причина ошибки → '.repeat(40), true, false)")
            self.assertTrue(page.evaluate("""() => {
                const text = document.querySelector("#status").getBoundingClientRect();
                const bar = document.querySelector("footer").getBoundingClientRect();
                return text.top >= bar.top && text.bottom <= bar.bottom;
            }"""))
            # The base has the text without the new lines.
            open_module(page, COMMON)
            page.evaluate("jumpLine(1)")
            page.keyboard.press("Enter")
            page.keyboard.press("Enter")
            state["views"] = [error(COMMON, 7)]
            at(page, COMMON, 9)
            expect(arrival).to_have_count(1)
            self.assertEqual(page.evaluate("""() => editor.getModel().getAllDecorations()
                .find(d => d.options.className === 'dbgErrorArrival')?.range.startLineNumber"""), 9)
            expect(arrival).to_have_count(0)
            expect(page.locator("#dbgStatus")).to_have_text("Строка 7 · " + CAUSES)
            page.keyboard.press("ControlOrMeta+z")
            page.keyboard.press("ControlOrMeta+z")
            # The place is unknown: the open module stays.
            page.evaluate("jumpLine(4)")
            state["views"] = [error("", 5)]
            text = "Место ошибки не найдено в проекте · Справочник.Модуль · строка 5 · " + CAUSES
            expect(page.locator("#status")).to_have_text(text)
            expect(page.locator("#dbgStatus")).to_have_text(text)
            at(page, COMMON, 4)
            # Two errors in a row: the last one stays.
            state["views"] = [error(OBJECT, 2, "Первая"), error(MANAGER, 2, "Вторая")]
            at(page, MANAGER, 2)
            expect(page.locator("#status")).to_have_text("Строка 2 · Вторая")
            page.reload()
            page.wait_for_function("() => typeof active === 'object' && active?.ready && debugTools.connected()")
            expect(page.locator("#dbgStatus")).not_to_contain_text("Вторая")
            state["running"] = False
            page.wait_for_function("!debugTools.connected()")


if __name__ == "__main__":
    unittest.main()
