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
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree

IDE = Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"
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
# mcp.mjs needs the SDK, which the CI does not install. A stub keeps the tools, zod is the real one.
TOOLS = """import { registerHooks } from "node:module";
const { calls, zod } = JSON.parse(process.argv[4]);
globalThis.tools = new Map();
const stub = "data:text/javascript," + encodeURIComponent(
  "export class McpServer { registerTool(name, { inputSchema }, run) { tools.set(name, { inputSchema, run }); } connect() {} }" +
  "export class StdioServerTransport {}");
registerHooks({ resolve(name, context, next) {
  if (name.startsWith("@modelcontextprotocol/")) return { url: stub, shortCircuit: true };
  return next(name, name === "zod" ? { ...context, parentURL: zod } : context);
} });
await import(new URL("mcp.mjs", process.argv[1]));
const answers = [];
for (const [name, args] of calls) {
  const { inputSchema, run } = tools.get(name);
  const parsed = inputSchema.safeParse(args);
  const reply = parsed.success ? await run(parsed.data, {}) : { refused: parsed.error.issues.map((issue) => issue.path.join()) };
  answers.push(reply.refused ? reply : reply.isError ? { error: reply.content[0].text } : reply.structuredContent);
}
console.log(JSON.stringify(answers));"""
TARGET = "<id>t</id><targetType>Server</targetType><userName>Проба</userName><seanceNo>7</seanceNo>"
OTHER = TARGET.replace("<id>t<", "<id>u<")
LONG = "0123456789" * 1000
ZOD = IDE.parents[3] / "ci/node_modules/zod/package.json"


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
    ("Ф()", "none"): f"<resultValueInfo>{info(LONG)}</resultValueInfo>",
    ("Ф()", "collection"): f"<resultValueInfo>{info('Т', size=50)}</resultValueInfo><calculationResult>"
        + (f"<valueOfCollectionInfo><valueInfo>{info(LONG)}</valueInfo>"
           + "".join(prop(f"Реквизит{i:02}", info(LONG)) for i in range(40)) + "</valueOfCollectionInfo>") * 50
        + "</calculationResult>",
    ("Записать()", "none"): f"<resultValueInfo>{info('Да', 'Булево')}</resultValueInfo>",
}


class Server1C(BaseHTTPRequestHandler):
    """The HTTP debug server of 1C."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        request = ElementTree.fromstring(self.rfile.read(int(self.headers["Content-Length"])))

        def found(name):
            return [node.text for node in request.iter() if node.tag.rpartition("}")[2] == name]

        command = self.path.partition("cmd=")[2].partition("&")[0]
        fake, answer = self.server, ""
        fake.log.append(command)
        if fake.mute and command not in ("getDbgTargets", "pingDebugUIParams"):
            fake.mute.wait(20)
            return
        if command == "attachDebugUI":
            answer = "<result>registered</result>"
        elif command == "getDbgTargets":
            answer = "".join(f"<id>{target}</id>" for target in fake.targets)
        elif command == "pingDebugUIParams":
            try:
                answer = fake.events.get(timeout=0.05)
            except Empty:
                pass
        elif command == "setBreakpoints":
            fake.temporary = [int(n) for n, temp in zip(found("line"), found("temp")) if temp == "true"]
            fake.points.append(list(zip(map(int, found("line")), found("condition"))))
        elif command == "step":
            fake.steps += found("action")
            fake.halted.difference_update(found("id"))
            fake.halted.difference_update(fake.resumed)
            fake.resumed.clear()
            if fake.script:
                fake.stop(*fake.script.pop(0))
        elif command == "getDbgAllTargetStates":
            states = [(uid, "StopOnNextLine") for uid in fake.halted]
            for target in fake.targets:
                uid = ElementTree.fromstring(f"<target>{target}</target>").findtext("id")
                if uid not in fake.halted:
                    states.append((uid, "Worked"))
            answer = "".join(f"<item><targetID><id>{uid}</id></targetID><state>{state}</state></item>" for uid, state in states)
            if fake.late:
                fake.stop(7, target=fake.late.pop())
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
        # The page is closed while its settings are still being written: server_close waits for these requests.
        self.server.daemon_threads = False
        self.server.workspace, self.server.writer = self.ws, self.ws.writer
        self.server.workspace_key, self.server.mcp_enabled = root_key(self.root), True
        self.run_server(self.server)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.name = self.ws.state["projects"][0]["label"]
        self.shown = []
        self.shifts = 0

    def run_server(self, server):
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def fake_server(self):
        fake = self.fake = ThreadingHTTPServer(("127.0.0.1", 0), Server1C)
        fake.events, fake.steps, fake.points, fake.asked, fake.script = Queue(), [], [], [], []
        fake.targets, fake.log, fake.halted, fake.late, fake.mute = [TARGET], [], set(), [], None
        fake.resumed = set()  # Other targets that 1C releases on the next step.
        module = module_id(self.root, COMMON)
        frame = ("<callStack>{module}<lineNo>{line}</lineNo><presentation>" + encoded("Проба") + "</presentation></callStack>")

        def stop(*lines, target=TARGET, bp=True, suspended=False, error=""):
            fake.halted.add(ElementTree.fromstring(f"<target>{target}</target>").findtext("id"))
            event = (f"<result><cmdID>callStackFormed</cmdID><cmdIDNum>7</cmdIDNum><targetID>{target}</targetID>"
                     f"<stopByBP>{str(bp).lower()}</stopByBP><suspendedByOther>{str(suspended).lower()}</suspendedByOther>"
                     + "".join(frame.format(module=module, line=line) for line in reversed(lines)) + "</result>")
            if error:
                event += (f"<result><cmdID>rteProcessing</cmdID><targetID>{target}</targetID>"
                          f"<errorInfo><descr>{error}</descr></errorInfo></result>")
            fake.events.put(event)

        fake.stop = stop
        self.run_server(fake)
        return f"http://127.0.0.1:{fake.server_port}"

    def debug(self):
        """The user has started debugging in the window."""
        address = self.fake_server()
        session = DebugSession("x", dict(owner="main", base=dict(name="База")), self.ws.state["projects"],
                               on_stop=lambda: self.shown.append(True))
        session.start(nullcontext(address),
                      dict(types=["Server"], users=[], errors=False, filters=[], points=[]), "")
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

    def shift(self, count=1):
        """Another program writes new lines before the line 3."""
        self.shifts += 1
        file = self.root / COMMON
        lines = file.read_text("utf-8-sig").split("\n")
        lines[2:2] = [f"    Б{self.shifts}{i} = 1;" for i in range(count)]
        file.write_text("\n".join(lines), encoding="utf-8")

    def change(self, *changes, revision=0, page="окно"):
        return self.post("/api/breakpoints", changes=list(changes), revision=revision, page=page)

    def post_get(self):
        with urlopen(self.url + "/api/breakpoints", timeout=40) as response:
            return json.load(response)["points"]

    def stop_of(self, uid):
        return self.session1c.stops[uid]["id"]

    def stop(self, *lines):
        self.fake.stop(*lines)
        return self.ask("read", waitSeconds=10)["stops"][0]

    def wait(self, read, expected):
        deadline = time.monotonic() + 20
        while (value := read()) != expected and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(value, expected)


class JointStops(Debugger):
    def test_clients_on_the_same_line(self):
        self.debug()
        self.fake.targets = [
            f"<id>{uid}</id><targetType>ManagedClient</targetType><userName/><seanceNo>{number}</seanceNo>"
            for uid, number in (("t", 1), ("u", 3))
        ]
        self.post("/api/debug", op="configure", session=self.session1c.http.uid,
                  settings=dict(types=["ManagedClient"], users=[], errors=False, filters=[]))
        for target in reversed(self.fake.targets):
            self.fake.stop(101, target=target)
        self.wait(lambda: len(self.session1c.stops), 2)
        stops = self.ask("read")["stops"]
        self.assertEqual({s["stopId"]: s.get("number") for s in stops},
                         {self.stop_of("t"): "1", self.stop_of("u"): "3"})

    def pair(self, *, kind="ManagedClient", bp=False, suspended=True, error=""):
        self.debug()
        first = TARGET.replace("Server", kind)
        self.other = OTHER.replace("Server", "ManagedClient").replace(">7<", ">8<")
        self.fake.targets = [first, self.other]
        result = self.post("/api/debug", op="configure", session=self.session1c.http.uid,
                           settings=dict(types=["ManagedClient", "JobFileMode"], users=[], errors=False, filters=[]))
        self.assertEqual(result["error"], "")
        self.fake.stop(6 if kind == "JobFileMode" else 96, target=first)
        self.fake.stop(96 if bp else 9, target=self.other, bp=bp, suspended=suspended, error=error)
        self.wait(lambda: len(self.session1c.stops), 2)
        self.command = dict(session=self.session1c.http.uid, target="t", stop=self.stop_of("t"))
        self.previous = self.stop_of("u")

    def test_other_client_runs_to_cursor(self):
        self.pair()
        self.fake.resumed.add("u")
        result = self.post("/api/debug", op="RunToCursor", path=COMMON, line=7, **self.command)
        self.assertEqual(result["stops"], {})
        self.assertEqual(self.fake.temporary, [7])
        self.assertEqual(self.ask("read", stopId=self.previous, frame=0)["error"], debug_agent.GONE)
        self.assertEqual(self.fake.asked, [])
        self.fake.stop(7, target=self.other)
        stop = self.ask("read", waitSeconds=10)["stops"][0]
        self.assertEqual(stop["line"], 7)
        self.assertNotEqual(stop["stopId"], self.previous)
        self.assertEqual(self.fake.temporary, [])

    def test_continue_job_releases_client(self):
        self.pair(kind="JobFileMode")
        self.fake.resumed.add("u")
        reply = self.ask("control", do="continue", stopId=self.command["stop"], waitSeconds=0)
        self.assertEqual(reply["stops"], [])
        self.assertEqual(self.post("/api/debug", op="state")["stops"], {})

    def test_continue_without_suspended_flag(self):
        self.pair(suspended=False)
        self.fake.resumed.add("u")
        self.assertEqual(self.post("/api/debug", op="Continue", **self.command)["stops"], {})

    def test_step_with_suspended_client(self):
        self.pair()
        self.fake.resumed.add("u")
        reply = self.ask("control", do="over", stopId=self.command["stop"], waitSeconds=0)
        self.assertEqual(reply["stops"], [])
        self.fake.stop(98, target=self.fake.targets[0], bp=False)
        self.assertEqual([s["line"] for s in self.ask("read", waitSeconds=10)["stops"]], [98])

    def test_both_breakpoints_resume(self):
        self.pair(bp=True, suspended=False)
        self.fake.resumed.add("u")
        self.assertEqual(self.post("/api/debug", op="Continue", **self.command)["stops"], {})

    def test_other_breakpoint_stays(self):
        self.pair(bp=True, suspended=False)
        result = self.post("/api/debug", op="Continue", **self.command)
        self.assertEqual(result["stops"]["u"]["id"], self.previous)
        self.assertIn("variables", self.ask("read", stopId=self.previous, frame=0))

    def test_suspended_client_resumes_later(self):
        self.pair()
        result = self.post("/api/debug", op="StepOut", **self.command)
        self.assertEqual(result["stops"]["u"]["id"], self.previous)
        self.fake.halted.remove("u")
        self.wait(lambda: self.ask("read")["stops"], [])

    def test_error_stays_after_step(self):
        self.pair(suspended=False, error="Ошибка 1С")
        result = self.post("/api/debug", op="StepIn", **self.command)
        self.assertEqual(result["stops"]["u"]["error"], "Ошибка 1С")
        self.assertEqual(self.ask("read")["stops"][0]["stopId"], self.previous)

    def test_retry_after_state_query_fails(self):
        self.pair()
        self.fake.resumed.add("u")
        with patch.object(self.session1c.http, "halted", side_effect=ValueError("Нет ответа")):
            result = self.post("/api/debug", op="Continue", **self.command)
            self.assertEqual(result["error"], "Нет ответа")
            self.assertEqual(list(result["stops"]), ["u"])
        self.wait(lambda: self.ask("read")["stops"], [])
        self.assertEqual(self.fake.steps, ["Continue"])


class Release(Debugger):
    """1C stands at a breakpoint until a command of the debugger, also after the debugger has gone."""

    def two_stops(self):
        self.debug()
        self.fake.targets.append(OTHER)
        self.fake.stop(3)
        self.fake.stop(7, target=OTHER)
        self.wait(lambda: len(self.session1c.stops), 2)
        self.fake.log.clear()

    def released(self):
        self.assertEqual((self.fake.halted, set(self.fake.steps)), (set(), {"Continue"}))
        log = [command for command in self.fake.log if command not in ("getDbgTargets", "pingDebugUIParams")]
        # Without this order a target stops again when nobody is there to continue it.
        self.assertEqual((log[:3], log[-1]), (["setBreakpoints", "setBreakOnRTE", "step"], "detachDebugUI"))
        self.assertEqual(self.fake.points[-1], [])

    def test_the_window_disconnects(self):
        self.two_stops()
        self.assertEqual(self.post("/api/debug", op="disconnect", session=self.session1c.http.uid), {})
        self.released()

    def test_the_agent_disconnects(self):
        self.two_stops()
        self.assertFalse(self.ask("control", do="disconnect", confirm=True)["connected"])
        self.released()

    def test_a_target_that_stops_meanwhile(self):
        self.two_stops()
        self.fake.late.append(TARGET.replace("<id>t<", "<id>late<"))
        self.session1c.close()
        self.assertEqual(self.fake.late, [])
        self.released()

    def test_the_end_of_the_ide(self):
        self.two_stops()
        self.session1c.client = client = Mock()
        client.poll.return_value = None
        with patch.object(app.reader_processes, "stop_batches", side_effect=self.released) as stop:
            app.stop_processes(self.ws)
        stop.assert_called_once_with()
        client.terminate.assert_not_called()
        client.kill.assert_not_called()

    def test_the_code_does_not_go_on_after_termination(self):
        """The stopped code can be in a process of the 1C server, which outlives the client."""
        self.two_stops()
        self.session1c.client = client = Mock()
        client.poll.return_value = None
        client.terminate.side_effect = lambda: setattr(client.poll, "return_value", 0)
        self.assertEqual(self.post("/api/debug", op="terminate", session=self.session1c.http.uid), {})
        client.terminate.assert_called_once_with()
        self.assertEqual((self.fake.steps, len(self.fake.halted)), ([], 2))
        self.assertIn("detachDebugUI", self.fake.log)

    def test_a_silent_debug_server(self):
        self.two_stops()
        self.fake.mute = threading.Event()
        self.addCleanup(self.fake.mute.set)
        started = time.monotonic()
        self.session1c.close()
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(self.fake.log[-1], "detachDebugUI")


class Agent(Debugger):
    @unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
    def node(self, script, data):
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script, (IDE / "mcpReader.mjs").as_uri(), self.url,
             self.server.workspace_key, json.dumps(data)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    @unittest.skipUnless(shutil.which("node") and ZOD.exists(), "The tools need Node.js and zod")
    def test_registered_tools(self):
        self.debug()
        stop = self.stop(3)["stopId"]
        name = dict(projectName=self.name)
        point = dict(name, action="set", modulePath=COMMON, line=7)
        calls = [("debug_read", name), ("debug_read", dict(name, stopId=stop, expression="Текст", offset=4000)),
                 ("debug_read", dict(name, waitSeconds=31)), ("debug_read", dict(name, confirm=False)),
                 ("debug_breakpoints", dict(point, condition="Ф()")),
                 ("debug_breakpoints", dict(point, condition="Ф()", confirm=True)),
                 ("debug_breakpoints", dict(point, line=0)), ("debug_breakpoints", dict(name, action="list")),
                 ("debug_control", dict(name, action="terminate")), ("debug_control", dict(name, action="disconnect")),
                 ("debug_control", dict(name, action="over", stopId=stop, waitSeconds=0))]
        state, text, wait, consent, asked, kept, line, listed, terminate, disconnect, step = self.node(
            TOOLS, dict(calls=calls, zod=ZOD.as_uri()))
        self.assertEqual((state["stops"][0]["stopId"], text["value"], text["nextOffset"]), (stop, LONG[:4000], 8000))
        self.assertEqual([row["refused"] for row in (wait, consent, line, terminate)],
                         [["waitSeconds"], ["confirm"], ["line"], ["action"]])
        self.assertEqual((asked["error"], kept["condition"]), (debug_agent.CONSENT, "Ф()"))
        self.assertEqual([row["line"] for row in listed["breakpoints"]], [7])
        self.assertIn("confirm", disconnect["error"])
        self.assertEqual((step["connected"], self.fake.steps), (True, ["Step"]))

    @unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
    def test_adapter_without_a_session(self):
        name = dict(projectName=self.name)
        calls = [("read", name), ("control", dict(name, action="over", stopId="x")), ("read", dict(projectName="Чужой")),
                 ("breakpoints", dict(name, action="set", modulePath=COMMON, line=3)),
                 ("breakpoints", dict(name, action="list"))]
        state, step, foreign, point, listed = self.node(REQUEST, calls)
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
        self.assertEqual(self.lines(), [(4, "", True)])
        self.assertNotIn("codeChanged", self.points()["breakpoints"][0])
        (self.root / COMMON).write_text("// Новая", encoding="utf-8")
        self.assertTrue(self.points()["breakpoints"][0]["codeChanged"])
        self.points("remove", 3)
        self.assertEqual(self.lines(), [])

    def test_edit_and_remove_use_the_nearest_equal_line(self):
        self.points("set", 3, condition="Текст = 1")
        uid = self.post_get()[0]["id"]
        file = self.root / COMMON
        text = file.read_text("utf-8-sig")
        file.write_text(text.replace("КонецПроцедуры", "А = 1;\nСообщить(Текст);\nКонецПроцедуры"), encoding="utf-8")
        # The old position is equally far from lines 3 and 5. The window chooses 3.
        self.change(dict(id=uid, line=4))
        self.assertEqual(self.lines(), [(3, "Текст = 1", True)])
        self.points("set", 3, enabled=False)
        self.assertEqual(self.lines(), [(3, "Текст = 1", False)])
        self.change(dict(id=uid, line=4))
        self.assertTrue(self.points("remove", 3)["removed"])
        self.assertEqual(self.lines(), [])

    def test_enabling_a_call_needs_consent(self):
        self.debug()
        self.points("set", 3, condition="Удалить(Текст)", enabled=False, confirm=True)
        error = self.points("set", 3, enabled=True)["error"]
        self.assertIn(debug_agent.CONSENT, error)
        self.assertIn("Удалить(Текст)", error)
        self.assertEqual(self.lines(), [(3, "Удалить(Текст)", False)])
        self.assertEqual(self.fake.points[-1], [])
        self.points("set", 3, enabled=True, confirm=True)
        self.assertEqual(self.fake.points[-1], [(3, "Удалить(Текст)")])

    def test_control_character_in_condition(self):
        point = dict(id="a", path=COMMON, line=3, condition="А\t=\r\n1", enabled=True, code="Сообщить(Текст);")
        self.change(point)
        for char in ("\x00", "\x01", "\x0b", "\x1f", "\x7f", "\uffff"):
            with self.subTest(char=char):
                reply = self.change(dict(id="a", condition=f"А{char}=1"))
                self.assertIn("управляющий символ", reply.get("error", ""))
                self.assertEqual(self.post_get(), [point])
        # An earlier IDE could save an invalid point without an ID.
        old = dict(path=COMMON, line=7, condition="А\x01=1", enabled=True, code="Возврат;")
        self.ws.file.with_name("breakpoints.json").write_text(json.dumps([old, point]), encoding="utf-8")
        self.ws.points = None
        self.assertEqual(self.post_get(), [point])

    def test_invalid_live_condition_does_not_block_steps(self):
        self.debug()
        uid = self.session1c.http.uid
        point = dict(path=COMMON, line=3, condition="А\x0b=1", enabled=True)
        with patch.object(self.session1c.http, "breakpoints", side_effect=ValueError("XML parsing error")) as send:
            for op in ("Continue", "Step", "StepIn", "StepOut"):
                stop = self.stop(3)
                reply = self.post("/api/debug", op="points", session=uid, points=[point])
                self.post("/api/debug", op=op, session=uid, target="t", stop=stop["stopId"])
                self.assertIn(op, self.fake.steps)
                self.assertIn("управляющий символ", reply["error"])
            send.assert_not_called()

    def test_two_points_that_had_one_line(self):
        self.points("set", 3, condition="Текст = 1", enabled=False)
        self.shift()
        self.points("set", 3, condition="Х = 1")
        self.points("set", 3, enabled=False)
        self.assertEqual(self.lines(), [(3, "Х = 1", False), (4, "Текст = 1", False)])
        # The first point is found on its new line.
        self.points("set", 4, enabled=True)
        self.points("remove", 3)
        self.assertEqual(self.lines(), [(4, "Текст = 1", True)])

    def test_changes_of_one_point(self):
        row = dict(id="u", path=COMMON, line=3, condition="А = 1", enabled=True, code="Сообщить(Текст);")
        self.change(row)
        self.points("set", 3, condition="Б = 1")
        self.points("set", 7)
        # A window without these changes moves the point, then changes its condition.
        self.assertEqual(len(self.change(dict(id="u", line=4), revision=1)["edits"]), 3)
        self.assertEqual(self.post_get()[0]["condition"], "Б = 1")
        self.assertNotIn("error", self.points("set", 3, enabled=False))
        self.change(dict(id="u", condition="В = 1"), revision=1)
        self.assertEqual((self.post_get()[0]["condition"], self.post_get()[0]["enabled"]), ("В = 1", False))
        self.assertTrue(self.points("remove", 3)["removed"])
        # A moved line does not return the point, a new condition does.
        self.change(dict(id="u", line=5), revision=1)
        self.assertEqual(len(self.post_get()), 1)
        self.change(dict(id="u", condition="Г = 1"), revision=1)
        self.assertEqual(self.post_get()[1]["condition"], "Г = 1")
        # Another window has not removed the point that it does not know.
        self.change(dict(row, id="w", line=6), page="второе")
        self.assertEqual(len(self.post_get()), 3)

    def test_a_second_point_on_one_line(self):
        self.debug()
        self.points("set", 3, condition="А = 1")
        old, code = self.post_get()[0]["id"], "Сообщить(Текст);"
        # The window has not seen the point of the agent yet.
        new = dict(id="u", path=COMMON, line=3, condition="", enabled=True, code=code)
        edits = self.change(new)["edits"]
        self.assertEqual([(edit["id"], edit["by"], bool(edit["point"])) for edit in edits],
                         [(old, "agent", True), (old, "", False), ("u", "окно", True)])
        self.assertEqual(self.lines(), [(3, "", True)])
        # Other code or another module on this line is another point.
        self.change(dict(new, id="v", code="А = 1;"), dict(new, id="w", path=MANAGER))
        self.assertEqual(len(self.post_get()), 3)
        # The old point leaves the line in the same request, its place in the list does not matter.
        self.change(dict(new, id="x"), dict(id="u", line=4))
        self.assertEqual([(p["id"], p["line"]) for p in self.post_get()], [("u", 4), ("v", 3), ("w", 3), ("x", 3)])
        # Points on equal lines move together.
        self.change(dict(id="x", line=4), dict(id="u", line=5))
        self.assertEqual([(p["id"], p["line"]) for p in self.post_get()], [("u", 5), ("v", 3), ("w", 3), ("x", 4)])

    def test_the_agent_learns_that_its_point_is_changed(self):
        self.debug()
        self.points("set", 3)
        self.assertNotIn("breakpointsChanged", self.ask("read"))
        key, changed = self.post_get()[0]["id"], lambda: "breakpointsChanged" in self.ask("read")
        # The line follows the text, that is not a decision of the user.
        self.change(dict(id=key, line=4, code="Другой();"), dict(id="u", path=COMMON, line=7, condition="", enabled=True, code="А"))
        self.assertFalse(changed())
        for change in (dict(condition="А = 1"), dict(enabled=False), dict(remove=True)):
            self.change(dict(change, id=key))
            self.assertTrue(changed())
            # A list without this module does not show the change.
            self.points(modulePath=MANAGER)
            self.assertEqual(changed(), "remove" not in change)
            self.points()
            self.assertFalse(changed())
        # The point that the agent has removed returns.
        self.change(dict(id=key, enabled=True))
        self.assertTrue(changed())

    def test_a_slow_debug_server_does_not_block_the_window(self):
        self.debug()
        send, started, go = self.session1c.http.breakpoints, threading.Event(), threading.Event()

        def slow(points):
            started.set()
            go.wait(20)
            send(points)

        with patch.object(self.session1c.http, "breakpoints", slow), ThreadPoolExecutor() as pool:
            try:
                first = pool.submit(self.points, "set", 3)
                self.assertTrue(started.wait(10))
                second = pool.submit(self.points, "set", 3, condition="А = 1")
                self.assertEqual(pool.submit(self.post, "/api/pins", pins=[]).result(timeout=5), {"count": 0})
                self.wait(lambda: [p["condition"] for p in self.post_get()], ["А = 1"])
                # This list was read before the second change. It waits for the session and is out of date by then.
                stale = pool.submit(self.post, "/api/debug", op="points", session=self.session1c.http.uid, points=[],
                                    revision=1, page="окно")
                time.sleep(0.2)
            finally:
                go.set()
            self.assertTrue(first.result()["session"] and second.result()["session"])
            stale.result()
        self.assertEqual(self.fake.points[-1], [(3, "А = 1")])

    def test_a_point_that_1c_has_not_received(self):
        self.debug()
        with patch.object(self.session1c.http, "breakpoints", side_effect=ValueError("Нет ответа")):
            warning = self.points("set", 3)["warning"]
            self.assertIn("Нет ответа", warning)
            self.assertIn("IDE повторит отправку", warning)
        self.assertEqual(self.lines(), [(3, "", True)])
        self.wait(lambda: self.fake.points[-1], [(3, None)])
        self.points("set", 7)
        self.assertEqual(self.fake.points[-1], [(3, None), (7, None)])
        # The old line of the point is taken in the base: 1C keeps the point of the user.
        self.shift(4)
        self.assertIn("не отправлена", self.points("set", 3)["warning"])
        self.assertEqual(self.fake.points[-1], [(3, None), (7, None)])

    def test_retry_removal_before_continue(self):
        self.debug()
        self.points("set", 3)
        stop = self.stop(3)
        session = self.session1c
        with session.lock:
            with patch.object(session.http, "breakpoints", side_effect=ValueError("Нет ответа")):
                with self.assertRaisesRegex(ValueError, "Нет ответа"):
                    session.command(dict(op="points", session=session.http.uid, points=[]))
            self.fake.log.clear()
            session.command(dict(op="Continue", session=session.http.uid, target="t", stop=stop["stopId"]))
        self.assertEqual(self.fake.points[-1], [])
        self.assertLess(self.fake.log.index("setBreakpoints"), self.fake.log.index("step"))

    def test_points_reach_the_running_session(self):
        self.points("set", 3)
        self.debug()
        self.assertTrue(self.points("set", 7, condition="Текст = 1")["session"])
        self.assertEqual(self.fake.points[-1], [(7, "Текст = 1")])
        # The page has not seen the point yet: neither its list for 1C nor the stored one drops it.
        uid = self.session1c.http.uid
        self.post("/api/debug", op="points", session=uid, points=[], revision=1, page="окно")
        self.assertEqual(self.fake.points[-1], [(7, "Текст = 1")])
        known = next(p["id"] for p in self.post_get() if p["line"] == 3)
        reply = self.change(dict(id=known, enabled=False), revision=1)
        self.assertEqual((reply["revision"], [edit["by"] for edit in reply["edits"]]), (3, ["agent", "окно"]))
        self.assertEqual(self.lines(), [(3, "", False), (7, "Текст = 1", True)])
        # The last change is its own.
        self.post("/api/debug", op="points", session=uid, points=[], revision=2, page="окно")
        self.assertEqual(self.fake.points[-1], [])
        self.points("set", 7, condition="")
        self.points("remove", 7)
        self.assertEqual(self.fake.points[-1], [])
        self.assertNotIn("warning", self.points("set", 7))
        os.utime(self.root / COMMON, (time.time() + 60,) * 2)
        self.assertIn("warning", self.points("set", 4))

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
        # The next breakpoint raises the window again.
        self.stop(3)
        self.assertEqual(self.shown, [True, True])

    def test_a_stop_of_another_target_raises_the_window(self):
        self.debug()
        first = self.stop(3)
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.ask, "control", do="over", stopId=first["stopId"], waitSeconds=20)
            self.wait(lambda: self.fake.steps, ["Step"])
            started = time.monotonic()
            self.fake.targets.append(TARGET.replace("<id>t<", "<id>u<"))
            self.fake.stop(7, target=self.fake.targets[1])
            self.assertEqual(waiting.result()["stops"][0]["line"], 7)
            # The stop ends the wait at once.
            self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(self.shown, [True, True])
        # A new stop goes before the known one.
        self.fake.stop(4)
        self.wait(lambda: len(self.ask("read")["stops"]), 2)
        lines = [row["line"] for row in self.ask("read")["stops"]]
        last = self.ask("read")["stops"][1]
        self.fake.script = [[5]]
        reply = self.ask("control", do="over", stopId=self.stop_of("t"), waitSeconds=10)
        self.assertEqual((lines, [row["line"] for row in reply["stops"]], last["line"]), ([7, 4], [5, 7], 4))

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

    def test_pages_of_a_large_value(self):
        self.debug()
        value = dict(stopId=self.stop(3)["stopId"], expression="Ф()", confirm=True)
        text, offset = "", 0
        while offset is not None:
            part = self.ask("read", **value, offset=offset)
            text, offset = text + part["value"], part["nextOffset"]
        self.assertEqual((text, len(self.fake.asked)), (LONG, 1))
        self.ask("read", **value)
        self.assertEqual(len(self.fake.asked), 2)
        page = self.ask("read", **value, expand="collection")
        self.assertLess(len(json.dumps(page, ensure_ascii=False)), 17000)
        self.assertEqual((page["items"][0]["fieldsTotal"], page["nextOffset"]), (40, len(page["items"])))
        self.assertEqual(self.ask("read", **value, expand="collection", offset=page["nextOffset"])["items"][0]["name"],
                         page["nextOffset"])
        self.assertEqual(len(self.fake.asked), 3)
        # Another stop has other values.
        other = dict(value, stopId=self.next_stop())
        self.ask("read", **other, expand="collection", offset=1)
        self.assertEqual(len(self.fake.asked), 4)
        error = "<exceptionStr>" + encoded(LONG) + "</exceptionStr>"
        failed = lambda *args: ElementTree.fromstring(
            f"<result><expressionResultID>{args[4]}</expressionResultID>{error}</result>")
        with patch.object(debug_agent, "TEXT", 50), patch.object(self.session1c.http, "evaluate", failed):
            for extra in ({}, dict(expand="properties")):
                self.assertLess(len(self.ask("read", **other, **extra)["error"]), 100)

    def next_stop(self):
        old = self.stop_of("t")
        self.fake.stop(4)
        self.wait(lambda: self.stop_of("t") != old, True)
        return self.stop_of("t")

    def test_a_call_needs_consent_and_runs_once(self):
        self.debug()
        stop = self.stop(3)["stopId"]
        self.assertEqual(self.ask("read", stopId=stop, expression="Записать()")["error"], debug_agent.CONSENT)
        self.assertEqual(self.fake.asked, [])
        self.assertEqual(self.ask("read", stopId=stop, expression="Записать()", confirm=True)["value"], "Да")
        self.assertEqual(len(self.fake.asked), 1)
        for text in ("Ф()", "А.Записать ()", "А И Ф(1)", '"" + Ф()', '1 // "\n + Ф() + "', "А.Сред(1)", "Новый Файл(А)",
                     "'2026\"01\"01' <> А.Удалить() Или \"\" = \"\"", '"а\n// "\n|б" = А.Удалить() Или "" = ""',
                     "А //", 'А = "', "А +\nБ", "А[0](1)"):
            self.assertTrue(debug_agent.has_call(text), text)
        for text in ("А.Б[0].В", "А И (Б ИЛИ НЕ (В))", '"Ф()" = А', "?(А, 1, 2)", "Сред(А, 1, 5)", "А > (Б + 1)",
                     "Дата > '20260101'", '"а""б // (" = А'):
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


class RunToCursor(Debugger):
    def setUp(self):
        super().setUp()
        self.debug()
        self.stop(3)
        self.request = dict(op="RunToCursor", session=self.session1c.http.uid, target="t",
                            stop=self.stop_of("t"), path=COMMON, line=7)

    def proceed(self):
        result = self.post("/api/debug", **self.request)
        self.assertEqual(result["stops"], {})
        self.assertEqual(self.fake.temporary, [7])
        self.assertEqual(self.fake.steps, ["Continue"])

    def test_stop_elsewhere_restores_the_latest_condition(self):
        self.points("set", 7, condition="А = 1")
        self.proceed()
        self.assertEqual(self.fake.points[-1], [(7, None)])
        self.assertEqual(self.lines(), [(7, "А = 1", True)])
        self.points("set", 7, condition="А = 2")
        self.assertEqual(self.fake.points[-1], [(7, None)])
        self.assertEqual(self.fake.temporary, [7])
        self.fake.targets.append(OTHER)
        self.fake.stop(3, target=OTHER)
        self.wait(lambda: self.fake.points[-1], [(7, "А = 2")])
        self.assertEqual(self.fake.temporary, [])
        self.assertIn("неактуальна", self.post("/api/debug", **self.request)["error"])
        self.assertEqual(self.fake.steps, ["Continue"])

    def test_target_quits(self):
        self.proceed()
        self.fake.targets.clear()
        self.fake.events.put(f"<result><cmdID>targetQuit</cmdID><targetID>{TARGET}</targetID></result>")
        self.wait(lambda: self.fake.points[-1], [])

    def test_server_returns_to_client(self):
        client = OTHER.replace("Server", "ManagedClient")
        self.fake.targets.append(client)
        self.post("/api/debug", op="configure", session=self.session1c.http.uid,
                  settings=dict(types=["Server", "ManagedClient"], users=[], errors=False, filters=[]))
        self.proceed()
        self.fake.targets.remove(TARGET)
        self.fake.events.put(f"<result><cmdID>targetQuit</cmdID><targetID>{TARGET}</targetID></result>")
        self.wait(lambda: self.session1c.connected, {"u"})
        with self.session1c.lock:
            self.session1c.discover()
        self.assertEqual(self.fake.temporary, [7])
        self.fake.stop(7, target=client)
        self.wait(lambda: "u" in self.session1c.stops, True)
        self.assertEqual(self.session1c.stops["u"]["frames"][0]["line"], 7)
        self.assertEqual(self.fake.temporary, [])

    def test_target_disappears(self):
        self.proceed()
        self.fake.targets[:] = [OTHER.replace(">7<", ">8<")]
        self.wait(lambda: self.fake.points[-1], [])

    def test_uncheck_target(self):
        self.proceed()
        self.post("/api/debug", op="target", session=self.session1c.http.uid, target="t", enabled=False)
        self.assertEqual(self.fake.temporary, [])

    def test_repeated_stack_and_second_run(self):
        self.fake.targets.append(OTHER)
        self.fake.stop(3, target=OTHER)
        self.wait(lambda: "u" in self.session1c.stops, True)
        first = self.stop_of("u")
        self.post("/api/debug", **self.request)
        self.fake.stop(3, target=OTHER)
        self.wait(lambda: self.stop_of("u") != first, True)
        self.assertEqual(self.fake.temporary, [7])
        self.post("/api/debug", **dict(self.request, target="u", stop=self.stop_of("u"), line=2))
        self.assertEqual(self.fake.temporary, [2])
        self.assertEqual(self.fake.steps, ["Continue", "Continue"])

    def test_another_stopped_target_reaches_the_cursor(self):
        self.fake.targets.append(OTHER)
        self.fake.stop(3, target=OTHER)
        self.wait(lambda: "u" in self.session1c.stops, True)
        self.post("/api/debug", **self.request)
        self.assertEqual(self.fake.temporary, [7])
        self.fake.stop(7, target=OTHER)
        self.wait(lambda: self.session1c.stops["u"]["frames"][0]["line"], 7)
        self.assertEqual(self.fake.temporary, [])

    def test_lost_connection(self):
        self.proceed()
        self.fake.events.put("<broken")
        self.wait(lambda: bool(self.session1c.listener_error), True)
        with self.session1c.lock:
            self.assertTrue(self.session1c.restore_pending)
            self.assertEqual(self.fake.temporary, [7])
        self.wait(lambda: self.fake.points[-1], [])
        for _ in range(2):
            self.assertEqual(self.post("/api/debug", op="state")["error"],
                             "Связь прерывалась, переход до курсора отменён")
        self.assertEqual(self.lines(), [])
        self.stop(3)
        self.assertEqual(self.post("/api/debug", op="state")["error"], "")

    def test_discovery_failure_waits_for_ping(self):
        self.proceed()
        session = self.session1c
        send = session.http.breakpoints
        threads = []

        def record(groups):
            threads.append(threading.current_thread().name)
            send(groups)

        with patch.object(session.http, "breakpoints", record), patch.object(session, "discover", side_effect=ValueError()):
            self.wait(lambda: self.fake.points[-1], [])
        self.assertEqual(threads, ["1C debug events"])
        self.assertIn("переход до курсора отменён", session.error)
        self.post("/api/debug", op="target", session=session.http.uid, target="t", enabled=False)
        self.assertEqual(session.error, "")

    def test_restore_before_step(self):
        self.points("set", 7, condition="А = 1")
        self.proceed()
        session = self.session1c
        send = session.http.breakpoints
        with patch.object(session.http, "breakpoints", side_effect=ValueError("Нет связи")) as restore:
            self.stop(3)
            self.assertTrue(restore.called)
            with session.lock:
                self.assertTrue(session.restore_pending)
                restore.side_effect = send
                self.fake.log.clear()
                session.command(dict(self.request, op="Step", stop=self.stop_of("t")))
            self.assertEqual(self.fake.points[-1], [(7, "А = 1")])
            self.assertLess(self.fake.log.index("setBreakpoints"), self.fake.log.index("step"))

    def test_client_closed(self):
        self.proceed()
        self.session1c.client = Mock()
        self.session1c.client.poll.return_value = 0
        self.assertEqual(self.post("/api/debug", op="state"), {})
        self.assertEqual(self.fake.points[-1], [])
        self.assertIn("detachDebugUI", self.fake.log)

    def test_wrong_project_and_failed_step_leave_the_target_paused(self):
        bad = dict(self.request, path="@other/" + COMMON)
        self.assertIn("не входит в отлаживаемую конфигурацию", self.post("/api/debug", **bad)["error"])
        with patch.object(self.session1c.http, "step", side_effect=ValueError("Ошибка шага")):
            self.assertIn("Ошибка шага", self.post("/api/debug", **self.request)["error"])
        self.assertEqual(self.fake.points[-2:], [[(7, None)], []])
        self.assertEqual(self.fake.steps, [])
        self.assertEqual(self.stop_of("t"), self.request["stop"])


class Window(Debugger):
    def page(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        self.addCleanup(lambda: self.assertEqual(self.errors, []))
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        page.set_default_timeout(20000)
        page.goto(self.url)
        test_module_panel.wait_for_ide(page)
        return page

    def rows(self, page):
        return sorted(map(tuple, page.evaluate("""() => [...document.querySelectorAll('#dbgPoints [data-point]')].map(tr => [
            Number(tr.dataset.point), tr.querySelector('[data-condition]').value,
            tr.querySelector('[data-enable]').checked])""")))

    def both(self, page, *expected):
        """The page and the file have the same points."""
        deadline = time.monotonic() + 20
        stored = lambda: sorted((p["line"], p["condition"], p["enabled"]) for p in self.post_get())
        while (self.rows(page), stored()) != (list(expected), list(expected)) and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        self.assertEqual((self.rows(page), stored()), (list(expected), list(expected)))

    def wait_1c(self, page, *expected):
        for _ in range(300):
            if sorted(self.fake.points[-1]) == list(expected):
                break
            page.wait_for_timeout(50)
        self.assertEqual(sorted(self.fake.points[-1]), list(expected))

    def hide(self, page, hidden):
        page.evaluate("""hidden => {
            Object.defineProperty(document, 'hidden', { value: hidden, configurable: true });
            document.dispatchEvent(new Event('visibilitychange'));
        }""", hidden)
        if hidden:
            page.wait_for_timeout(800)

    def field(self, page, line, name="condition"):
        return page.locator(f"#dbgPoints [data-point='{line}'] [data-{name}]")

    def fill_condition(self, page, line, text):
        if not page.locator("#dbgPoints .monaco-editor.focused").count():
            self.field(page, line).click()
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.insert_text(text)

    def test_run_to_cursor(self):
        self.debug()
        page = self.page()
        open_module(page, COMMON)
        button = page.locator('#toolbar [data-tool="dbgCursor"]')
        expect(button).to_be_disabled()
        self.stop(3)
        page.wait_for_function("editor.getPosition()?.lineNumber === 3")
        page.evaluate("jumpLine(1)")
        button.click()
        expect(page.locator("#status")).to_contain_text("Выберите строку с кодом")
        page.evaluate("jumpLine(1)")
        page.keyboard.press("Enter")
        page.keyboard.insert_text("А = 1;")
        button.click()
        expect(page.locator("#status")).to_contain_text("нет в базе")
        self.assertEqual(self.fake.steps, [])
        page.evaluate("jumpLine(8)")
        page.keyboard.press("Shift+F10")
        # Monaco ignores mouse clicks just after the menu opens. Choose with the keyboard too.
        focused = page.locator(".monaco-menu .action-item.focused")
        expect(page.locator(".monaco-menu")).to_be_visible()
        for _ in range(page.locator(".monaco-menu .action-item").count()):
            page.keyboard.press("ArrowDown")
            if "Идти до курсора" in focused.text_content():
                break
        expect(focused).to_contain_text("Идти до курсора")
        page.keyboard.press("Enter")
        expect(button).to_be_disabled()
        self.wait_1c(page, (7, None))
        self.both(page)
        self.assertEqual(self.lines(), [])
        self.assertEqual(page.locator("#editor .dbgPlain").count(), 0)
        self.stop(7)
        expect(button).to_be_enabled()
        expect(page.locator("#editor .dbgCurrent")).to_be_visible()
        self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 8)
        self.wait_1c(page)
        page.evaluate("jumpLine(4)")
        button.click()
        expect(button).to_be_disabled()
        self.wait_1c(page, (3, None))
        self.stop(3)
        self.wait_1c(page)
        expect(button).to_be_enabled()
        page.click("#ideSettings")
        page.click('[data-binding="dbgCursor"]')
        page.keyboard.press("F6")
        page.click("#wsApply")
        expect(page.locator("#dbgCursor kbd")).to_have_text("F6")
        page.evaluate("jumpLine(8)")
        page.keyboard.press("F6")
        self.wait_1c(page, (7, None))
        self.wait(lambda: self.fake.steps, ["Continue"] * 3)

    def test_pending_run_in_panel(self):
        self.debug()
        page = self.page()
        open_module(page, COMMON)
        page.evaluate("panelDock.show('dbgPoints')")
        button = page.locator('#toolbar [data-tool="dbgCursor"]')
        info = page.locator("#dbgPoints .dbgInfo")
        for action in ("Отменить", "Отключить все", "Убрать все точки останова", "Обновить базу"):
            with self.subTest(action=action):
                self.stop(3)
                expect(button).to_be_enabled()
                page.wait_for_function("editor.getPosition()?.lineNumber === 3")
                page.evaluate("jumpLine(7)")
                button.click()
                expect(info).to_contain_text("Выполняется до курсора · ")
                expect(info).to_contain_text("ОбщегоНазначения, строка 7")
                self.assertEqual(self.fake.temporary, [7])
                self.both(page)
                if action == "Обновить базу":
                    page.evaluate("""() => {
                        const chain = {chainId: "test", base: "База", updated: ["main"]};
                        debugTools.basesUpdated([{...chain, state: "running"}]);
                        debugTools.basesUpdated([{...chain, state: "done"}]);
                    }""")
                else:
                    page.locator("#dbgPoints").get_by_role("button", name=action, exact=True).click()
                expect(info).to_have_count(0)
                self.wait_1c(page)

    def test_all_points(self):
        extension = self.folder / "Дополнение"
        write(extension, "Configuration.xml", descriptor("Configuration", "Дополнение"))
        write(extension, "Ext/SessionModule.bsl", "А = 1;")
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind="extension",
                            path=str(extension), owner="main"))
        key = self.ws.state["projects"][1]["id"]
        self.debug()
        self.points("set", 3, condition="А = 1")
        self.points("set", 1, "Ext/SessionModule.bsl", project=key, enabled=False)
        page = self.page()
        open_module(page, COMMON)
        page.evaluate("panelDock.show('dbgPoints')")
        rule = page.locator('#dbgPoints [data-rule="all"] input')
        rule.check()
        expect(page.locator("#dbgErrorRules")).to_have_attribute("aria-pressed", "true")
        self.both(page, (1, "", False), (3, "А = 1", True))
        page.click('#dbgPoints [aria-label="Отключить все"]')
        self.both(page, (1, "", False), (3, "А = 1", False))
        self.wait_1c(page)
        self.field(page, 3, "go").click(button="right")
        page.get_by_role("menuitem", name="Включить все", exact=True).click()
        self.both(page, (1, "", True), (3, "А = 1", True))
        self.wait_1c(page, (1, None), (3, "А = 1"))
        self.stop(3)
        page.wait_for_function("editor.getPosition()?.lineNumber === 3")
        page.evaluate("jumpLine(7)")
        page.click('#toolbar [data-tool="dbgCursor"]')
        expect(page.locator("#dbgPoints [data-cancel-cursor]")).to_be_visible()
        page.click("#dbgMenuButton")
        page.click("#dbgRemoveAll")
        expect(page.locator("#questionText")).to_contain_text("2")
        page.keyboard.press("Escape")
        expect(page.locator("dialog.question")).to_have_count(0)
        self.both(page, (1, "", True), (3, "А = 1", True))
        self.assertEqual(self.fake.temporary, [7])
        page.click('#dbgPoints [aria-label="Убрать все точки останова"]')
        page.click("dialog.question .yes")
        self.both(page)
        self.wait_1c(page)
        expect(rule).to_be_checked()
        self.assertTrue(self.session1c.settings["errors"])
        self.assertEqual(self.lines(), [])

    def test_the_agent_edits_the_module_and_sets_a_point(self):
        self.ws.start_guard()
        page = self.page()
        self.points("set", 3, condition="Текст = 1", enabled=False)
        self.both(page, (3, "Текст = 1", False))
        for number, opened in enumerate((False, True)):
            with self.subTest(opened=opened):
                if opened:
                    open_module(page, COMMON)
                self.hide(page, True)
                self.shift()
                self.points("set", 3, condition=f"А = {number}")
                self.hide(page, False)
                self.both(page, *[(3 + i, f"А = {number - i}", True) for i in range(number + 1)],
                          (4 + number, "Текст = 1", False))

    def test_remove_all_counts_points_outside_the_draft(self):
        self.points("set", 3)
        self.points("set", 7)
        page = self.page()
        open_module(page, COMMON)
        self.both(page, (3, "", True), (7, "", True))
        page.evaluate("jumpLine(3)")
        page.keyboard.press("ControlOrMeta+Shift+k")
        self.wait_rows(page, (6, "", True))
        page.evaluate("panelDock.show('dbgPoints')")
        page.click('#dbgPoints [aria-label="Убрать все точки останова"]')
        expect(page.locator("#questionText")).to_contain_text("в списке 1, вне списка 1")
        page.click("dialog.question .yes")
        self.both(page)

    def test_a_point_whose_line_is_deleted_in_the_draft(self):
        self.ws.start_guard()
        page = self.page()
        self.points("set", 3)
        self.points("set", 7, condition="Истина")
        self.both(page, (3, "", True), (7, "Истина", True))
        open_module(page, COMMON)
        delete = lambda line: (page.evaluate("line => jumpLine(line)", line), page.keyboard.press("ControlOrMeta+Shift+k"))
        delete(3)
        self.wait_rows(page, (6, "Истина", True))
        self.hide(page, True)
        self.points("remove", 3)
        self.points("set", 2, condition="А = 1")
        self.hide(page, False)
        self.wait_rows(page, (2, "А = 1", True), (6, "Истина", True))
        page.keyboard.press("ControlOrMeta+z")
        self.both(page, (2, "А = 1", True), (7, "Истина", True))
        # The agent changes one deleted line and sets a point on another.
        delete(7)
        delete(3)
        self.wait_rows(page, (2, "А = 1", True))
        self.points("set", 7, condition="Б = 1")
        self.points("set", 3)
        self.wait_rows(page, (2, "А = 1", True), (3, "", True))
        page.evaluate("while (active.dirty) editor.trigger('test', 'undo')")
        self.both(page, (2, "А = 1", True), (3, "", True), (7, "Б = 1", True))
        self.assertEqual(page.locator("#dbgPoints .dbgOff").count(), 0)

    def wait_rows(self, page, *expected):
        for _ in range(300):
            if self.rows(page) == list(expected):
                break
            page.wait_for_timeout(50)
        self.assertEqual(self.rows(page), list(expected))

    def test_two_windows(self):
        self.ws.start_guard()
        first, second = self.page(), self.page()
        for page in (first, second):
            open_module(page, COMMON)
        # Neither window knows the point of the other one yet.
        for page in (first, second):
            page.evaluate("panelDock.show('dbgPoints')")
            self.hide(page, True)
        for page, line in ((first, 3), (second, 7)):
            page.evaluate("line => jumpLine(line)", line)
            page.keyboard.press("F9")
        for page in (first, second):
            self.hide(page, False)
            self.both(page, (3, "", True), (7, "", True))
        # Both change one point: different fields.
        for page in (first, second):
            self.hide(page, True)
        self.field(first, 3, "enable").click()
        self.fill_condition(second, 3, "А = 1")
        second.keyboard.press("Enter")
        for page in (first, second):
            self.hide(page, False)
            self.both(page, (3, "А = 1", False), (7, "", True))
        # One saves a moved module, the other removes a point.
        first.evaluate("jumpLine(1)")
        first.keyboard.press("Enter")
        first.click("#save")
        self.wait_rows(second, (4, "А = 1", False), (8, "", True))
        for page in (first, second):
            self.both(page, (4, "А = 1", False), (8, "", True))
        # The window with the old text has not sent the old line back.
        lines = [entry["point"]["line"] for entry in self.ws.point_log if entry["point"]["condition"]]
        self.assertEqual(lines, sorted(lines))
        self.field(second, 8, "remove").click()
        for page in (first, second):
            self.both(page, (4, "А = 1", False))

    def test_the_user_takes_a_change_back_before_the_answer(self):
        page = self.page()
        open_module(page, COMMON)
        page.evaluate("panelDock.show('dbgPoints')")

        def twice(action):
            """The second time comes while the first change waits: the server saves other files."""
            count = len(self.ws.point_log) + 2
            with self.ws.writer:
                with page.expect_request("**/api/breakpoints"):
                    action()
                action()
            page.wait_for_function("count => debugTools.pointsSeen() >= count", arg=count)

        def toggle():
            page.evaluate("jumpLine(7); editor.focus()")
            page.keyboard.press("F9")

        self.points("set", 3)
        toggle()
        self.both(page, (3, "", True), (7, "", True))
        twice(lambda: self.field(page, 3, "enable").click())
        self.both(page, (3, "", True), (7, "", True))
        toggle()
        self.both(page, (3, "", True))
        twice(toggle)
        self.both(page, (3, "", True))

    def test_the_user_and_the_agent_set_a_point_on_one_line(self):
        self.ws.start_guard()
        page = self.page()
        open_module(page, COMMON)
        self.debug()
        page.evaluate("options => debugTools.started(options)", self.session1c.settings)
        page.wait_for_function("debugTools.connected()")
        self.hide(page, True)
        self.points("set", 3, condition="А = 1")
        page.evaluate("jumpLine(3)")
        page.keyboard.press("F9")
        self.both(page, (3, "", True))
        self.assertEqual(page.locator("#dbgPoints .dbgOff").count(), 0)
        self.wait_1c(page, (3, None))
        self.assertIn("breakpointsChanged", self.ask("read"))
        self.hide(page, False)
        page.keyboard.press("F9")
        self.both(page)
        self.wait_1c(page)

    def test_an_unfinished_condition(self):
        self.ws.start_guard()
        page = self.page()
        self.points("set", 3)
        self.points("set", 7)
        self.both(page, (3, "", True), (7, "", True))
        page.evaluate("panelDock.show('dbgPoints')")
        self.fill_condition(page, 7, "Тек")
        self.points("remove", 3)
        self.points("set", 7, condition="А = 1")
        self.wait_seen(page)
        page.keyboard.type("ст = 1")
        page.keyboard.press("Enter")
        self.both(page, (7, "Текст = 1", True))
        # The point that the user is changing returns after its removal.
        self.fill_condition(page, 7, "Б = 1")
        self.points("remove", 7)
        self.wait_seen(page)
        page.keyboard.press("Enter")
        self.both(page, (7, "Б = 1", True))
        # Nothing has changed: the list only waits for the end of typing.
        self.fill_condition(page, 7, "Б")
        self.points("set", 3)
        self.wait_seen(page)
        self.fill_condition(page, 7, "Б = 1")
        page.evaluate("document.activeElement.blur()")
        self.both(page, (3, "", True), (7, "Б = 1", True))

    def test_a_change_that_is_not_saved_yet_outlives_the_removal(self):
        self.ws.start_guard()
        page = self.page()
        self.points("set", 3)
        self.points("set", 7)
        self.both(page, (3, "", True), (7, "", True))
        page.evaluate("panelDock.show('dbgPoints')")
        page.route("**/api/breakpoints", lambda route: route.fulfill(status=500, json={"error": "Проба"}))
        self.fill_condition(page, 3, "А = 1")
        page.keyboard.press("Enter")
        expect(page.locator("#status")).to_contain_text("не сохранены")
        self.points("remove", 3)
        self.points("remove", 7)
        self.wait_seen(page)
        page.unroute("**/api/breakpoints")
        self.field(page, 3, "enable").click()
        self.both(page, (3, "А = 1", False))

    def wait_seen(self, page):
        page.wait_for_function("count => debugTools.pointsSeen() >= count", arg=len(self.ws.point_log))

    def test_1c_keeps_the_point_of_the_user_with_a_hidden_window(self):
        self.ws.start_guard()
        page = self.page()
        self.points("set", 7, condition="Истина")
        self.both(page, (7, "Истина", True))
        self.debug()
        page.evaluate("options => debugTools.started(options)", self.session1c.settings)
        page.wait_for_function("debugTools.connected()")
        self.wait(lambda: self.fake.points[-1:], [[(7, "Истина")]])
        self.shift(4)
        self.wait_rows(page, (11, "Истина", True))
        self.hide(page, True)
        self.assertIn("не отправлена", self.points("set", 7)["warning"])
        self.assertEqual(self.fake.points[-1], [(7, "Истина")])
        self.hide(page, False)
        self.both(page, (7, "", True), (11, "Истина", True))
        self.wait_1c(page, (3, None), (7, "Истина"))

    def test_the_page_repeats_what_the_server_has_not_taken(self):
        page = self.page()
        self.debug()
        page.evaluate("options => debugTools.started(options)", self.session1c.settings)
        page.wait_for_function("debugTools.connected()")
        open_module(page, COMMON)
        # The page does not ask for changes here: the answer to its own change brings the change of the agent.
        self.hide(page, True)
        self.points("set", 7, condition="А = 1")
        page.route("**/api/breakpoints", lambda route: route.fulfill(status=500, json={"error": "Проба"}))
        page.evaluate("jumpLine(2)")
        page.keyboard.press("F9")
        expect(page.locator("#status")).to_contain_text("не сохранены")
        # The list without the point of the agent does not reach 1C.
        page.wait_for_timeout(500)
        self.assertEqual(self.fake.points[-1], [(7, "А = 1")])
        page.unroute("**/api/breakpoints")
        page.evaluate("jumpLine(3)")
        page.keyboard.press("F9")
        self.both(page, (2, "", True), (3, "", True), (7, "А = 1", True))
        self.wait_1c(page, (2, None), (3, None), (7, "А = 1"))
        # The list was refused and is the same after the changes of the agent: it goes again.
        self.points("set", 6)
        self.points("remove", 6)
        page.evaluate("jumpLine(4)")
        page.keyboard.press("F9")
        self.wait_1c(page, (2, None), (3, None), (4, None), (7, "А = 1"))

    def test_agent_and_window_together(self):
        self.ws.start_guard()
        page = self.browser.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(20000)

        def rows(*expected):
            page.wait_for_function("""expected => JSON.stringify([...document.querySelectorAll('#dbgPoints [data-point]')]
                .map(tr => [Number(tr.dataset.point), tr.querySelector('[data-condition]').value])
                .sort((a, b) => a[0] - b[0])) === expected""",
                arg=json.dumps([list(row) for row in expected], ensure_ascii=False, separators=(",", ":")))

        page.goto(self.url)
        test_module_panel.wait_for_ide(page)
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
