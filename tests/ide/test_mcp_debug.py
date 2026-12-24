"""The debugger for an agent: it works in the session of the user, with the same stops and breakpoints as the window."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree

IDE = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
import app
import debug_agent
import test_module_panel
from check_forms import descriptor, write
from debug_session import DebugSession
from storage import root_key
from test_debug_errors import module_id
from test_module_panel import COMMON, MANAGER, expect, open_module

REQUEST = """const { api } = await import(process.argv[1]);
const { debug } = await import(new URL("mcpDebug.mjs", process.argv[1]));
const answers = [];
for (const [action, args] of JSON.parse(process.argv[4]))
  answers.push(await debug(api, action, args).catch((error) => ({ error: error.message })));
console.log(JSON.stringify(answers));"""
TARGET = "<id>t</id><targetType>Server</targetType><userName>Проба</userName><seanceNo>7</seanceNo>"
LONG = "0123456789" * 1000


def encoded(text):
    return base64.b64encode(text.encode()).decode()


def info(text, kind="Строка", *flags, size=None):
    return (f"<typeName>{kind}</typeName><pres>{encoded(text)}</pres>" + "".join(f"<{f}>true</{f}>" for f in flags)
            + (f"<collectionSize>{size}</collectionSize>" if size is not None else ""))


def prop(name, value):
    return (f"<valueOfContextPropInfo><propInfo><propName>{name}</propName></propInfo>"
            f"<valueInfo>{value}</valueInfo></valueOfContextPropInfo>")


ORDER = info("Заказ 1", "ДокументОбъект", "isExpandable")
GOODS = info("Таблица", "ТаблицаЗначений", "isExpandable", "isIIndexedCollectionRO")
VALUES = {
    (None, "context"): "<calculationResult>" + prop("Заказ", ORDER) + prop("Текст", info(LONG))
                       + "".join(prop(f"А{i}", info("1", "Число")) for i in range(58)) + "</calculationResult>",
    ("Текст", "none"): f"<resultValueInfo>{info(LONG)}</resultValueInfo>",
    ("Заказ", "context"): "<calculationResult>" + prop("Товары", GOODS) + "</calculationResult>",
    ("Заказ", "Товары", "collection"): f"<resultValueInfo>{info('Таблица', size=70)}</resultValueInfo>"
        "<calculationResult>" + f"<valueOfCollectionInfo><valueInfo>{info('Строка', 'СтрокаТаблицы')}</valueInfo>"
        f"{prop('Цена', info('5', 'Число'))}{prop('Имя', info(LONG))}</valueOfCollectionInfo>" * 50 + "</calculationResult>",
    ("Записать()", "none"): f"<resultValueInfo>{info('Да', 'Булево')}</resultValueInfo>",
}


class Server1C(BaseHTTPRequestHandler):
    """The HTTP debug server of 1C with one target."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        request = ElementTree.fromstring(self.rfile.read(int(self.headers["Content-Length"])))

        def found(name):
            return [node.text for node in request.iter() if node.tag.rpartition("}")[2] == name]

        command = self.path.partition("cmd=")[2].partition("&")[0]
        fake, answer = self.server, ""
        if command == "attachDebugUI":
            answer = "<result>registered</result>"
        elif command == "getDbgTargets":
            answer = f"<id>{TARGET}</id>"
        elif command == "pingDebugUIParams":
            try:
                answer = fake.events.get(timeout=0.05)
            except Empty:
                pass
        elif command == "setBreakpoints":
            fake.points.append(list(zip(map(int, found("line")), found("condition"))))
        elif command == "step":
            fake.steps += found("action")
            if fake.script:
                fake.stop(*fake.script.pop(0))
        elif command in ("evalExpr", "evalLocalVariables"):
            key = (*(found("expression") or [None]), *filter(None, found("property")), *found("interfaces"))
            fake.asked.append((key, found("stackLevel"), found("startIndex")))
            state = "correctly" if key in VALUES else "error"
            text = VALUES.get(key) or f"<exceptionStr>{encoded('Переменная не определена')}</exceptionStr>"
            answer = (f"<result><expressionResultID>{found('expressionResultID')[0]}</expressionResultID>"
                      f"<evalResultState>{state}</evalResultState>{text}</result>")
        data = f"<response>{answer}</response>".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Debugger(test_module_panel.Browser):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.root = self.root.resolve()
        self.ws = app.Workspace(app.Dump(self.root))
        self.addCleanup(self.ws.close)
        self.server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.server.workspace, self.server.writer = self.ws, self.ws.writer
        self.server.workspace_key, self.server.mcp_enabled = root_key(self.root), True
        self.run_server(self.server)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.name = self.ws.state["projects"][0]["label"]
        self.shown = []

    def run_server(self, server):
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def debug(self):
        """The user has started debugging in the window."""
        fake = self.fake = ThreadingHTTPServer(("127.0.0.1", 0), Server1C)
        fake.events, fake.steps, fake.points, fake.asked, fake.script = Queue(), [], [], [], []
        module = module_id(self.root, COMMON)
        frame = ("<callStack>{module}<lineNo>{line}</lineNo><presentation>" + encoded("Проба") + "</presentation></callStack>")
        fake.stop = lambda *lines: fake.events.put(
            f"<result><cmdID>callStackFormed</cmdID><targetID>{TARGET}</targetID>"
            + "".join(frame.format(module=module, line=line) for line in reversed(lines)) + "</result>")
        self.run_server(fake)
        session = DebugSession("x", dict(owner="main", base=dict(name="База")), self.ws.state["projects"],
                               on_stop=lambda: self.shown.append(True))
        session.start(nullcontext(f"http://127.0.0.1:{fake.server_port}"),
                      dict(types=["Server"], users=[], errors=False, texts=[], points=[]), "")
        self.addCleanup(session.close)
        self.session1c = self.ws.platform.debug_session = session

    def post(self, route, **body):
        request = Request(self.url + route, json.dumps(body).encode(),
                          {"Content-Type": "application/json", "X-1C-Editor": "1", "Origin": self.url})
        try:
            with urlopen(request, timeout=40) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                return json.load(error)

    def ask(self, action, project="main", **args):
        return self.post("/api/debug", op="agent", action=action, project=project, **args)

    def points(self, do="list", line=None, path=COMMON, **args):
        place = {} if do == "list" else dict(modulePath=path, line=line)
        return self.ask("breakpoints", do=do, **place, **args)

    def lines(self):
        return [(row["line"], row["condition"], row["enabled"]) for row in self.points()["breakpoints"]]

    def stop(self, *lines):
        self.fake.stop(*lines)
        return self.ask("read", waitSeconds=10)["stops"][0]

    def wait(self, read, expected):
        deadline = time.monotonic() + 10
        while (value := read()) != expected and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(value, expected)


class Agent(Debugger):
    @unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
    def test_adapter_without_a_session(self):
        name = dict(projectName=self.name)
        calls = [("read", name), ("control", dict(name, action="over", stopId="x")), ("read", dict(projectName="Чужой")),
                 ("breakpoints", dict(name, action="set", modulePath=COMMON, line=3)),
                 ("breakpoints", dict(name, action="list"))]
        result = subprocess.run(
            ["node", "--input-type=module", "-e", REQUEST, (IDE / "mcpReader.mjs").as_uri(), self.url,
             self.server.workspace_key, json.dumps(calls)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        state, step, foreign, point, listed = json.loads(result.stdout)
        self.assertEqual((state["connected"], state["next"]), (False, debug_agent.START))
        self.assertEqual(step["error"], debug_agent.START)
        self.assertIn(self.name, foreign["error"])
        self.assertEqual((point["code"], point["session"]), ("Сообщить(Текст);", False))
        self.assertEqual(listed["breakpoints"], [dict(project=self.name, modulePath=COMMON, line=3, enabled=True,
                                                      condition="", code="Сообщить(Текст);")])

    def test_breakpoints(self):
        for line, text in ((1, "нет кода"), (5, "нет кода"), (99, "нет кода")):
            self.assertIn(text, self.points("set", line)["error"])
        self.assertIn("Нет такого модуля", self.points("set", 1, "CommonModules/Нет/Ext/Module.bsl")["error"])
        self.assertEqual(self.points("set", 3, condition="Удалить(Текст)")["error"], debug_agent.CONSENT)
        self.assertEqual(self.lines(), [])
        self.points("set", 3, condition="Удалить(Текст)", confirm=True)
        self.points("set", 7, enabled=False)
        self.points("set", 3, enabled=False)
        self.assertEqual(self.lines(), [(3, "Удалить(Текст)", False), (7, "", False)])
        self.points("set", 3, condition="", enabled=True)
        self.points("remove", 7)
        self.assertEqual(self.lines(), [(3, "", True)])
        self.assertIn("нет точки", self.points("remove", 7)["error"])
        text = (self.root / COMMON).read_text("utf-8-sig")
        (self.root / COMMON).write_text("// Новая\n" + text, encoding="utf-8")
        self.assertTrue(self.points()["breakpoints"][0]["codeChanged"])

    def test_points_reach_the_running_session(self):
        self.points("set", 3)
        self.debug()
        self.assertTrue(self.points("set", 7, condition="Текст = 1")["session"])
        self.assertEqual(self.fake.points[-1], [(7, "Текст = 1")])
        # The page has not seen the point yet: neither its list for 1C nor the stored one drops it.
        uid = self.session1c.http.uid
        self.post("/api/debug", op="points", session=uid, points=[], revision=1)
        self.assertEqual(self.fake.points[-1], [(7, "Текст = 1")])
        stale = dict(path=COMMON, line=3, condition="", enabled=False, code="Сообщить(Текст);")
        reply = self.post("/api/breakpoints", points=[stale], revision=1)
        self.assertEqual((reply["revision"], len(reply["edits"])), (2, 1))
        self.assertEqual(self.lines(), [(3, "", False), (7, "Текст = 1", True)])
        self.post("/api/debug", op="points", session=uid, points=[], revision=2)
        self.assertEqual(self.fake.points[-1], [])
        self.points("set", 7, condition="")
        self.points("remove", 7)
        self.assertEqual(self.fake.points[-1], [])
        self.assertNotIn("warning", self.points("set", 7))
        os.utime(self.root / COMMON, (time.time() + 60,) * 2)
        self.assertIn("warning", self.points("set", 3))

    def test_steps(self):
        self.debug()
        self.assertEqual(self.ask("read")["stops"], [])
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.ask, "read", waitSeconds=20)
            time.sleep(0.3)
            self.assertFalse(waiting.done())
            self.fake.stop(3, 7)
            state = waiting.result()
        first = state["stops"][0]
        self.assertEqual((first["project"], first["modulePath"], first["line"], first["depth"], first["user"]),
                         (self.name, COMMON, 3, 2, "Проба"))
        self.assertEqual(state["targets"], [dict(kind="Server", user="Проба", number="7", connected=True, stopped=True)])
        self.assertEqual(self.shown, [True])
        self.fake.script = [[4]]
        second = self.ask("control", do="over", stopId=first["stopId"], waitSeconds=10)["stops"][0]
        self.assertEqual(second["line"], 4)
        self.assertNotEqual(second["stopId"], first["stopId"])
        # A step of the agent does not take the focus from the user.
        self.assertEqual(self.shown, [True])
        # The same step again, by the agent or by the user, does nothing.
        self.assertEqual(self.ask("control", do="over", stopId=first["stopId"])["error"], debug_agent.GONE)
        old = dict(op="Step", session=self.session1c.http.uid, target="t", stop=first["stopId"])
        self.assertIn("неактуальна", self.post("/api/debug", **old)["error"])
        self.assertEqual(self.fake.steps, ["Step"])
        reply = self.ask("control", do="into", stopId=second["stopId"], waitSeconds=0)
        self.assertEqual((reply["stops"], reply["next"]), ([], debug_agent.RUNNING))
        self.assertEqual(self.fake.steps, ["Step", "StepIn"])

    def test_the_user_steps_while_the_agent_waits(self):
        self.debug()
        first = self.stop(3)
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.ask, "control", do="continue", stopId=first["stopId"], waitSeconds=20)
            self.wait(lambda: self.fake.steps, ["Continue"])
            self.fake.stop(4)
            self.assertEqual(waiting.result()["stops"][0]["line"], 4)
            self.assertEqual(self.shown, [True, True])
            second = self.ask("read")["stops"][0]
            self.fake.script = [[7]]
            self.post("/api/debug", op="Step", session=self.session1c.http.uid, target="t", stop=second["stopId"])
            self.assertEqual(self.ask("control", do="out", stopId=second["stopId"])["error"], debug_agent.GONE)
            third = self.ask("read", waitSeconds=10)["stops"][0]
            self.assertEqual(third["line"], 7)
            # The end of the session ends the wait too.
            waiting = pool.submit(self.ask, "control", do="continue", stopId=third["stopId"], waitSeconds=20)
            self.wait(lambda: self.fake.steps, ["Continue", "Step", "Continue"])
            self.post("/api/debug", op="disconnect", session=self.session1c.http.uid)
            self.assertFalse(waiting.result(timeout=5)["connected"])

    def test_start_and_end(self):
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.ask, "read", waitSeconds=20)
            time.sleep(0.3)
            self.debug()
            self.fake.stop(3)
            self.assertEqual(waiting.result()["stops"][0]["line"], 3)
        self.assertIn("confirm", self.ask("control", do="disconnect")["error"])
        self.assertTrue(self.ask("read")["connected"])
        self.assertFalse(self.ask("control", do="disconnect", confirm=True)["connected"])
        self.assertFalse(self.ask("read")["connected"])

    def test_values(self):
        self.debug()
        stop = self.stop(*range(1, 61))["stopId"]
        stack = self.ask("read", stopId=stop)
        self.assertEqual((len(stack["stack"]), stack["total"], stack["nextOffset"]), (50, 60, 50))
        rest = self.ask("read", stopId=stop, offset=50)
        self.assertEqual(([row["line"] for row in rest["stack"]], rest["nextOffset"]), (list(range(51, 61)), None))
        frame = dict(stopId=stop, frame=1)
        names = self.ask("read", **frame)
        order, text = names["variables"][:2]
        self.assertEqual(order, dict(name="Заказ", type="ДокументОбъект", value="Заказ 1", expand=["properties"]))
        self.assertEqual(text["value"], LONG[:300] + "… [всего знаков: 10000]")
        self.assertEqual((len(names["variables"]), names["total"], names["nextOffset"]), (50, 60, 50))
        self.assertEqual(len(self.ask("read", **frame, offset=50)["variables"]), 10)
        self.assertEqual(self.fake.asked[-1][1], ["1"])
        whole, offset = "", 0
        while offset is not None:
            part = self.ask("read", **frame, expression="Текст", offset=offset)
            whole, offset = whole + part["value"], part["nextOffset"]
        self.assertEqual((whole, part["length"]), (LONG, 10000))
        goods = self.ask("read", **frame, expression="Заказ", expand="properties")["variables"][0]
        self.assertEqual(goods["expand"], ["properties", "collection"])
        rows = self.ask("read", **frame, expression="Заказ", valuePath=["Товары"], expand="collection", offset=20)
        self.assertEqual((rows["total"], rows["nextOffset"], rows["items"][0]["name"]), (70, 40, 20))
        self.assertEqual(rows["items"][0]["fields"], {"Цена": "5", "Имя": LONG[:100] + "… [всего знаков: 10000]"})
        self.assertEqual(self.ask("read", **frame, expression="Нет")["error"], "Переменная не определена")
        self.assertIn("expression", self.ask("read", **frame, expand="properties")["error"])
        self.assertEqual(self.ask("read", stopId="x")["error"], debug_agent.GONE)

    def test_a_call_needs_consent_and_runs_once(self):
        self.debug()
        stop = self.stop(3)["stopId"]
        self.assertEqual(self.ask("read", stopId=stop, expression="Записать()")["error"], debug_agent.CONSENT)
        self.assertEqual(self.fake.asked, [])
        self.assertEqual(self.ask("read", stopId=stop, expression="Записать()", confirm=True)["value"], "Да")
        self.assertEqual(len(self.fake.asked), 1)
        for text in ("Ф()", "А.Записать ()", "А И Ф(1)", '"" + Ф()', '1 // "\n + Ф() + "', "А.Сред(1)", "Новый Файл(А)"):
            self.assertTrue(debug_agent.has_call(text), text)
        for text in ("А.Б[0].В", "А И (Б ИЛИ НЕ (В))", '"Ф()" = А', "?(А, 1, 2)", "Сред(А, 1, 5)", "А > (Б + 1)"):
            self.assertFalse(debug_agent.has_call(text), text)

    def test_projects(self):
        extension = self.folder / "Дополнение"
        module = "CommonModules/Общий/Ext/Module.bsl"
        write(extension, "Configuration.xml", descriptor("Configuration", "Дополнение", "<CommonModule>Общий</CommonModule>"))
        write(extension, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))
        write(extension, module, "Сообщить(1);")
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind="extension", path=str(extension),
                            owner="main"))
        key = self.ws.state["projects"][1]["id"]
        self.debug()
        self.assertTrue(self.points("set", 1, module, project=key)["session"])
        row = self.points()["breakpoints"][0]
        self.assertEqual((row["project"], row["modulePath"]), ("Дополнение", module))
        self.assertTrue(self.ask("read", project=key)["connected"])
        self.session1c.modules.roots.pop("@" + key + "/")
        self.assertIn("другом проекте", self.ask("read", project=key)["error"])


class Window(Debugger):
    def test_agent_and_window_together(self):
        self.ws.start_guard()
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(8000)

        def rows(*expected):
            page.wait_for_function("""expected => JSON.stringify([...document.querySelectorAll('#dbgPoints tbody tr')]
                .map(tr => [Number(tr.cells[2].textContent), tr.querySelector('[data-condition]').value])
                .sort((a, b) => a[0] - b[0])) === expected""",
                arg=json.dumps([list(row) for row in expected], ensure_ascii=False, separators=(",", ":")))

        page.goto(self.url)
        page.wait_for_function("() => typeof active === 'object' && active?.ready")
        # The module is closed, then it has a draft: the lines of the agent belong to the saved text.
        self.points("set", 7, condition="Истина")
        rows((7, "Истина"))
        open_module(page, COMMON)
        page.evaluate("jumpLine(1)")
        page.keyboard.press("Enter")
        self.points("set", 3)
        rows((4, ""), (8, "Истина"))
        self.wait(self.lines, [(3, "", True), (7, "Истина", True)])
        self.points("set", 3, condition="Текст = 1")
        self.points("remove", 7)
        rows((4, "Текст = 1"))
        page.keyboard.press("ControlOrMeta+z")
        rows((3, "Текст = 1"))
        # The agent has just written the module, the window reads it later.
        text = (self.root / MANAGER).read_text("utf-8-sig")
        open_module(page, MANAGER)
        (self.root / MANAGER).write_text("Перем А;\nА = 5;\n" + text, encoding="utf-8")
        self.points("set", 2, MANAGER)
        page.wait_for_function("editor.getModel().getLineContent(2) === 'А = 5;'")
        rows((2, ""), (3, "Текст = 1"))
        self.points("remove", 2, MANAGER)
        rows((3, "Текст = 1"))
        # The window shows the stops of the agent and gets the error that the user has asked for.
        self.debug()
        page.evaluate("options => debugTools.started(options)", self.session1c.settings)
        page.wait_for_function("debugTools.connected()")
        self.wait(lambda: self.fake.points[-1], [(3, "Текст = 1")])
        first = self.stop(3)
        self.fake.script = [[4]]
        self.ask("control", do="over", stopId=first["stopId"], waitSeconds=10)
        page.wait_for_function("path => active.path === path && editor.getPosition().lineNumber === 4", arg=COMMON)
        expect(page.locator("#dbgStatus")).to_have_text("Строка 4")
        self.points("set", 7)
        rows((3, "Текст = 1"), (7, ""))
        self.wait(lambda: sorted(self.fake.points[-1]), [(3, "Текст = 1"), (7, None)])
        self.assertEqual(errors, [])

    def test_agent_leaves_the_error_for_the_window(self):
        self.debug()
        first = self.stop(3)
        self.session1c.error_view = dict(text="Ошибка", path="", line=0, module="")
        self.ask("read")
        self.ask("control", do="over", stopId=first["stopId"], waitSeconds=0)
        self.assertIn("errorView", self.post("/api/debug", op="state"))


if __name__ == "__main__":
    unittest.main()
