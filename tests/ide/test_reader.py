"""Portable acceptance scenarios for the local IDE server on temporary exports."""

import json
import os
import socket
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, nullcontext, redirect_stderr
from http.client import HTTPConnection, HTTPResponse, IncompleteRead
from io import StringIO
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from uuid import uuid4
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c")
)
import app
import check_bsl_variables
import check_forms
import check_form_design
import creation
import metadata
from storage import write_json


def name():
    return "Объект" + uuid4().hex[:8]


class Reader(unittest.TestCase):
    def test_xml_export_with_noncanonical_temp_path(self):
        from check_xml_conversion import sample
        from xml_conversion import convert

        source = self.root / "source"
        sample(source)
        original = (source / "Configuration.xml").read_bytes()
        output = self.root / "converted"
        # The system temp path can have a short Windows name. Use an alias on every OS.
        with patch("xml_conversion.temporary_directory", return_value=nullcontext(source / "..")):
            convert(source, "2.21", output=output)
        self.assertEqual(ElementTree.parse(output / "Configuration.xml").getroot().get("version"), "2.21")
        self.assertEqual((source / "Configuration.xml").read_bytes(), original)

    def test_managed_form_round_trip(self):
        with TemporaryDirectory() as folder:
            check_form_design.model(Path(folder).resolve() / "model")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "Проект"
        self.root.mkdir()
        self.config = self.root / "Configuration.xml"
        self.config.write_text(
            '<MetaDataObject version="2.20" xmlns:xr="xr" xmlns:v8="v8" xmlns:xs="xs" '
            'xmlns:xsi="xsi" xmlns:cfg="cfg">'
            f'<Configuration uuid="{uuid4()}"><Properties><Name>{name()}</Name></Properties>'
            "<ChildObjects/></Configuration></MetaDataObject>",
            encoding="utf-8-sig",
        )
        env = patch.dict(os.environ, ZCODE_DATA_BASE_DIR=temp.name, ONEC_NO_LSP="1")
        env.start()
        self.addCleanup(env.stop)
        self.workspace = app.Workspace(app.Dump(self.root))
        self.addCleanup(self.workspace.close)
        self.tabs = self.workspace.file.with_name("tabs.json")
        self.pin = dict(mode="object", path=self.config.name)

    def test_project_path_alias_keeps_registered_folder(self):
        alias = self.root / ".." / self.root.name
        body = dict(op="project", id="main", path=str(alias), label="Пример", revision=0)
        state = self.api("workspace", body)
        self.assertEqual(state["projects"][0]["path"], str(self.root))
        self.api("workspace", dict(body, revision=state["revision"], path=str(self.root.parent)), 400)

    def test_bad_entry_does_not_hide_valid_tabs(self):
        last = dict(mode="xml", path=self.config.name)
        write_json(self.tabs, [self.pin, None, {}, {"path": 17}, last])
        raw = self.tabs.read_bytes()
        self.assertEqual(app.read_pins(self.workspace), [self.pin, last])
        self.assertEqual(self.tabs.read_bytes(), raw)

    def test_unknown_modes_and_missing_files_are_skipped(self):
        write_json(
            self.tabs,
            [
                dict(self.pin, mode="unknown"),
                dict(self.pin, path="absent.xml"),
                self.pin,
            ],
        )
        self.assertEqual(app.read_pins(self.workspace), [self.pin])

    def test_oversize_or_corrupt_file(self):
        write_json(self.tabs, [self.pin] * 513)
        self.assertEqual(len(app.read_pins(self.workspace)), 512)
        for data in ("{", "null", "42", "{}"):
            self.tabs.write_text(data, encoding="utf-8")
            self.assertEqual(app.read_pins(self.workspace), [])

    def test_session_belongs_to_workspace_and_ignores_late_writes(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / self.config.name).write_bytes(self.config.read_bytes())
        project = self.api("workspace", dict(op="project", kind="configuration",
                                             revision=0, path=str(outside)))["projects"][-1]
        tab = dict(self.pin, path=project["prefix"] + self.config.name, kind="Configuration", title="Пример")
        session = dict(tabs=[dict(tab, pinned=True), dict(tab, mode="xml")], active=1)
        self.api("session", dict(session, stamp=2))
        self.api("session", dict(tabs=[], active=-1, stamp=1))
        self.api("session", dict(tabs=[dict(tab, mode="unknown")], active=0, stamp=3), 400)
        self.assertEqual(self.api("session"), session)
        self.assertEqual(self.api("pins"), [dict(self.pin, path=tab["path"])])
        self.assertTrue(self.workspace.file.with_name("session.json").is_file())
        self.assertFalse(list(outside.rglob("session.json")))

    def test_browser_form(self):
        from playwright.sync_api import sync_playwright

        data = check_forms.basis_project(self.root)
        self.api("tree")
        origin = f"http://127.0.0.1:{self.server.server_port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1760, "height": 1100})
            session = page.context.new_cdp_session(page)
            session.send("Profiler.enable")
            session.send(
                "Profiler.startPreciseCoverage", {"callCount": True, "detailed": True}
            )
            try:
                check_forms.inspect(page, origin, data)
                # Also exercise the built-in fallback on the very same document.
                page.locator("#tabs .tab").filter(has_text=data["form"]).click()
                page.evaluate("paintFallbackForm(active, false)")
                preview = page.locator("#preview .paper")
                check_forms.expect(preview.locator(".primary").first).to_contain_text("Провести и закрыть")
                check_forms.expect(preview.locator("th")).to_have_count(len(data["columns"]) + 1)
                tabs = preview.locator(".pagebar button")
                tabs.last.click()
                check_forms.expect(preview.locator(".sheet .field")).to_have_count(1)
                tabs.first.click()
                check_forms.expect(preview.locator("th").first).to_have_text("N")
                self.assertFalse(page.evaluate("!!active.dirty"))
                self.assertTrue(
                    page.evaluate("""() => {
                    const text = 'ВЫБРАТЬ 1 КАК Номер;';
                    return queryModel.encode(queryModel.decode(text, [])) === text
                        && !!formatModel.parse('ЧЦ=2; ND=3').error;
                }""")
                )
                scripts = session.send("Profiler.takePreciseCoverage")["result"]
                web = app.WEB.resolve()
                coverage = []
                for script in scripts:
                    url = script["url"]
                    if not url.startswith(origin + "/"):
                        continue
                    path = (web / url[len(origin) + 1 :].split("?")[0]).resolve()
                    if path.parent == web and path.suffix == ".js" and path.is_file():
                        script["url"] = path.as_uri()
                        coverage.append(script)
                self.assertIn((web / "ide.js").as_uri(), {s["url"] for s in coverage})
                folder = Path("reports/v8")
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "coverage-browser.json").write_text(
                    json.dumps({"result": coverage}), "utf-8"
                )
            except Exception:
                page.screenshot(path="reports/form-failure.png")
                raise
            finally:
                browser.close()

    def test_offline_bsl_completion(self):
        with check_forms.sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                check_bsl_variables.check(
                    browser, self.root.parent / "variables", offline=True
                )
            finally:
                browser.close()

    def test_replacement_rechecks_revision_on_each_retry(self):
        busy = PermissionError()
        busy.winerror = 32
        verify, release = Mock(), Mock()
        with (
            patch("creation.replace_file", side_effect=[busy] * 6 + [None]),
            patch("creation.time.sleep"),
        ):
            creation.replace_checked(self.config, self.config, verify, release)
        self.assertEqual(verify.call_count, 7)
        release.assert_called_once_with()

    def test_invalid_update_preserves_saved_tabs(self):
        app.write_pins(self.workspace, [self.pin])
        for bad in [None, [self.pin, {}], [dict(self.pin, mode=[])], [self.pin] * 513]:
            with self.subTest(value=type(bad)), self.assertRaises(ValueError):
                app.write_pins(self.workspace, bad)
        self.assertEqual(app.read_pins(self.workspace), [self.pin])

    def test_breakpoints_round_trip(self):
        module = self.root / "Ext/SessionModule.bsl"
        module.parent.mkdir()
        module.write_text("А = 1;", encoding="utf-8-sig")
        point = dict(id="a", path="Ext/SessionModule.bsl", line=1, condition="", enabled=False, code="А = 1;", base=2)
        self.api("breakpoints", dict(changes=[point]))
        self.assertEqual(self.api("breakpoints")["points"], [point])
        for bad in (dict(point, line=0), dict(point, path="../x.bsl"), dict(point, enabled=1), dict(point, code=None),
                    dict(point, base=-1), dict(point, id=""), None):
            self.api("breakpoints", dict(changes=[dict(point, line=5), bad]), 400)
        self.assertEqual(self.api("breakpoints")["points"], [point])
        # The branch without the module and the disconnected project come back with their points.
        module.unlink()
        rows = [point, dict(point, id="b", path="@offline/Ext/SessionModule.bsl")]
        self.api("breakpoints", dict(changes=rows[1:]))
        self.assertEqual(self.api("breakpoints")["points"], rows)
        # An unreadable file is an error: an empty list would overwrite it.
        file = self.workspace.file.with_name("breakpoints.json")
        # An older IDE reads the same fields and writes them back without the IDs.
        old = [{key: value for key, value in row.items() if key != "id"} for row in rows]
        file.write_text(json.dumps(old), encoding="utf-8")
        self.workspace.points = None  # The IDE starts again.
        first, second = self.api("breakpoints")["points"]
        self.assertEqual([dict(first, id="a"), dict(second, id="b")], rows)
        self.api("breakpoints", dict(changes=[dict(id=second["id"], enabled=True)]))
        self.assertEqual(self.api("breakpoints")["points"], [first, dict(second, enabled=True)])
        # The file is lost or damaged while the IDE works: the next change brings the other points back.
        for enabled, spoil in enumerate((file.unlink, lambda: file.write_text("{"), lambda: file.write_text("[]"))):
            spoil()
            self.api("breakpoints", dict(changes=[dict(id=first["id"], enabled=enabled % 2 == 0)]))
            self.workspace.points = None
            self.assertEqual(self.api("breakpoints")["points"],
                             [dict(first, enabled=enabled % 2 == 0), dict(second, enabled=True)])
        file.unlink()
        self.workspace.points = None
        self.assertEqual(self.api("breakpoints")["points"], [])
        file.mkdir()
        self.workspace.points = None
        self.api("breakpoints", expected=400)

    def test_layout_round_trip_and_duplicate_rejection(self):
        docks = dict(
            left=[dict(tabs=["tree", "query"], active="tree", weight=1)],
            top=[],
            bottom=[],
            right=[],
        )
        layout = dict(version=2, docks=docks, sizes={"left": 240}, flipped=[])
        self.api("layout", layout)
        self.assertEqual(self.api("layout"), layout)
        docks["right"] = docks["left"]
        self.api("layout", layout, 400)
        self.assertEqual(self.api("layout")["docks"]["right"], [])

    def api(self, route, body=None, expected=200, **query):
        if not hasattr(self, "server"):
            self.server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
            self.server.workspace = self.workspace
            self.server.writer = self.workspace.writer
            self.addCleanup(self.server.server_close)
            thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(self.server.shutdown)
        port = self.server.server_port
        client = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            path = "/api/" + route
            if body is None:
                client.request("GET", path + "?" + urlencode(query))
            else:
                client.request(
                    "POST",
                    path,
                    json.dumps(body),
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "Content-Type": "application/json",
                        "X-1C-Editor": "1",
                    },
                )
            response = client.getresponse()
            data = response.read().decode()
            self.assertEqual(response.status, expected, data[:500])
            return json.loads(data)
        finally:
            client.close()

    def test_static_scripts_share_connection(self):
        tree = self.api("tree")
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(client.close)
        for last, mode, body in (("ide.js", "close", None), ("ide.js", "keep-alive", b"x"),
                                 ("api/tree", "keep-alive", None)):
            client.connect()
            connection = client.sock
            for script in ("treeOperations.js", "formatEditor.js"):
                client.request("GET", "/" + script, headers={"Connection": "keep-alive"})
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), (app.WEB / script).read_bytes())
                self.assertIs(client.sock, connection)
            client.request("GET", "/" + last, body, {"Connection": mode})
            response = client.getresponse()
            self.assertEqual(response.status, 200)
            if last == "api/tree":
                self.assertEqual(json.loads(response.read()), tree)
            else:
                self.assertEqual(response.read(), (app.WEB / last).read_bytes())
            self.assertIsNone(client.sock)

    def test_failed_static_write_closes_connection(self):
        self.api("tree")
        script = (app.WEB / "ide.js").read_bytes()

        class Probe(app.Handler):
            def reply_file(self, file, content):
                write = self.wfile.write

                def fail_body(data):
                    if data == script:
                        write(data[:-1])
                        raise error
                    return write(data)

                with patch.object(self.wfile, "write", fail_body):
                    super().reply_file(file, content)

        self.server.RequestHandlerClass = Probe
        for error in (OSError(10055, "No buffer space"), BrokenPipeError(), RuntimeError()):
            with self.subTest(error=error), ExitStack() as stack:
                self.server.handle_error = Mock()
                client = HTTPConnection(*self.server.server_address, timeout=10)
                stack.callback(client.close)
                client.request("GET", "/ide.js", headers={"Connection": "keep-alive"})
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.length, len(script))
                with self.assertRaises(IncompleteRead) as failure:
                    response.read()
                self.assertEqual(failure.exception.partial, script[:-1])
                self.assertEqual(client.sock.recv(1), b"")
                self.assertEqual(self.server.handle_error.call_count, int(isinstance(error, RuntimeError)))

    def test_static_connection_rechecks_host_and_workspace(self):
        self.api("tree")
        self.server.mcp_enabled = True
        self.server.workspace_key = uuid4().hex
        keep = {"Connection": "keep-alive", "X-Better-Tools-Workspace": self.server.workspace_key}
        for headers, status in (({"Host": "foreign.invalid"}, 403),
                                ({"X-Better-Tools-Workspace": "wrong"}, 403), ({}, 400)):
            with self.subTest(headers=headers), ExitStack() as stack:
                client = HTTPConnection(*self.server.server_address, timeout=10)
                stack.callback(client.close)
                client.request("GET", "/ide.js", headers=keep)
                connection = client.sock
                self.assertEqual(client.getresponse().read(), (app.WEB / "ide.js").read_bytes())
                self.assertIs(client.sock, connection)
                client.request("GET", "/api/current-workspace", headers={"Connection": "keep-alive", **headers})
                # Read directly so HTTPConnection cannot close our end before the EOF check.
                with HTTPResponse(connection) as response:
                    response.begin()
                    self.assertEqual(response.status, status)
                    response.read()
                self.assertEqual(connection.recv(1), b"")

    def test_post_on_static_connection(self):
        self.api("tree")
        idle, uploads = [], []

        class Probe(app.Handler):
            def handle_one_request(self):
                if not self.close_connection:
                    idle.append((self.connection, self.connection.gettimeout()))
                super().handle_one_request()

            def do_POST(self):
                uploads.append((self.connection, self.connection.gettimeout()))
                super().do_POST()

        self.server.RequestHandlerClass = Probe
        port = self.server.server_port
        client = HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(client.close)
        client.request("GET", "/ide.js", headers={"Connection": "keep-alive"})
        self.assertEqual(client.getresponse().read(), (app.WEB / "ide.js").read_bytes())
        self.assertIsNotNone(client.sock)
        with patch.object(app, "write_pins", wraps=app.write_pins) as save:
            client.request("POST", "/api/pins", json.dumps({"pins": [self.pin]}), {
                "Connection": "keep-alive", "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": "application/json", "X-1C-Editor": "1",
            })
            response = client.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.load(response), {"count": 1})
            save.assert_called_once_with(self.workspace, [self.pin])
        self.assertIsNone(client.sock)
        self.assertEqual(len(idle), 1)
        connection, timeout = idle[0]
        self.assertGreater(timeout, 300)
        self.assertEqual(uploads, [(connection, None)])

    def test_static_idle_workers(self):
        idle = Queue()

        class Probe(app.Handler):
            def handle_one_request(self):
                if not self.close_connection:
                    # macOS returns the flag itself, not 1.
                    nodelay = bool(self.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))
                    idle.put((threading.current_thread(), nodelay))
                super().handle_one_request()

        for daemon in (True, False):
            with app.WorkspaceServer(("127.0.0.1", 0), Probe) as server, ExitStack() as clients:
                server.workspace = self.workspace
                server.daemon_threads = daemon
                server.timeout = 10
                workers = set()
                for _ in range(6):
                    client = HTTPConnection(*server.server_address, timeout=10)
                    clients.callback(client.close)
                    client.request("GET", "/ide.js", headers={"Connection": "keep-alive"})
                    server.handle_request()
                    self.assertEqual(client.getresponse().read(), (app.WEB / "ide.js").read_bytes())
                    worker, nodelay = idle.get(timeout=10)
                    self.assertEqual(nodelay, 1)
                    self.assertEqual(worker.daemon, daemon)
                    workers.add(worker)
                self.assertEqual(len(workers), 6)
                self.assertTrue(all(worker.is_alive() for worker in workers))
                if daemon:
                    # Non-daemon browser tests close clients first so server_close can join.
                    server.server_close()
            for worker in workers:
                worker.join(timeout=10)
                self.assertFalse(worker.is_alive())

    def test_reset_between_static_requests_is_quiet(self):
        self.api("tree")
        client = Mock()
        request = [b"GET /ide.js HTTP/1.1\r\n", f"Host: 127.0.0.1:{self.server.server_port}\r\n".encode(),
                   b"Connection: keep-alive\r\n", b"\r\n"]
        reader = client.makefile.return_value
        reader.readline.side_effect = [*request, ConnectionResetError]
        with redirect_stderr(StringIO()) as errors:
            self.server.process_request_thread(client, ("127.0.0.1", 0))
        self.assertEqual(reader.readline.call_count, len(request) + 1)
        self.assertEqual(errors.getvalue(), "")

        reader.readline.side_effect = request
        with patch.object(app.Handler, "do_GET", side_effect=ConnectionResetError):
            with self.assertRaises(ConnectionResetError):
                app.Handler(client, ("127.0.0.1", 0), self.server)

    def test_saved_attribute_precedes_sections_and_forms_after_draft_edits(self):
        key = name()
        rel = self.api("create", dict(revision=self.api("metadata")["revision"], name=key,
                                      kind="Catalog"))["item"]["path"]
        path = self.root / rel
        existing = (b'<ChildObjects><TabularSection uuid="lines"><Properties><Name>Lines</Name></Properties>'
                    b'<ChildObjects/></TabularSection><Form>List</Form></ChildObjects>')
        raw = path.read_bytes().replace(b"<ChildObjects/>", existing)
        path.write_bytes(raw)
        body = dict(path=rel, revision=app.revision(raw), changes={}, structure=dict(add=[
            dict(kind="Attribute", name="Field", parent="0.0", type="boolean"),
        ]))
        doc = app.save(self.workspace.dumps["main"], body, True)
        field = next(n for n in doc["nodes"] if n["kind"] == "Attribute")
        prop = next(p for p in field["props"] if p["key"] == "Comment")
        body["changes"][prop["id"]] = "Field comment"
        app.save(self.workspace.dumps["main"], body)
        children = metadata.xml(path)[0].find("ChildObjects")
        self.assertEqual([c.tag for c in children], ["Attribute", "TabularSection", "Form"])
        self.assertEqual(children[0].findtext("Properties/Comment"), "Field comment")

    def test_creation_order_and_stale_revision(self):
        schema = self.api("metadata")
        self.assertEqual(set(schema["folders"].values()), set(creation.KINDS))
        self.assertNotIn("Attribute", schema["kinds"])
        self.assertNotIn("PaletteColor", schema["kinds"])
        self.assertEqual(set(creation.KINDS) - metadata.LABELS.keys(), set())
        revision = schema["revision"]
        for kind in ("Document", "CommonModule", "Catalog", "FilterCriterion"):
            key = name()
            obj = self.api("create", dict(revision=revision, name=key, kind=kind))
            revision = obj["revision"]
            self.assertEqual(
                obj["general"], kind in ("CommonModule", "FilterCriterion")
            )
            file = self.root / obj["item"]["path"]
            self.assertEqual(ElementTree.parse(file).getroot()[0].tag, kind)
            if kind == "FilterCriterion":
                self.assertEqual(file.parent.name, "FilterCriteria")
        original = self.config.read_bytes()
        self.api(
            "create",
            dict(revision=schema["revision"], name=name(), kind="Catalog"),
            409,
        )
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(
            [x.tag for x in metadata.xml(original)[0].find("ChildObjects")],
            ["FilterCriterion", "CommonModule", "Catalog", "Document"],
        )
        tree = self.api("tree")
        self.assertEqual(tree["count"], 4)
        self.assertEqual(
            [x["type"] for x in tree["children"] if x["children"]], ["General", "Catalog", "Document"]
        )
        self.assertEqual(
            [x["type"] for x in tree["children"][0]["children"] if x["children"]],
            ["CommonModule", "FilterCriterion"],
        )

    def test_empty_tree_categories_follow_xml_version(self):
        def categories(nodes):
            return {n["type"]: n for n in nodes if n["kind"] == "group"}

        original = self.config.read_bytes()
        for version, has_palette in ((b"2.20", False), (b"2.21", True)):
            with self.subTest(version=version):
                raw = original.replace(b'version="2.20"', b'version="' + version + b'"')
                self.config.write_bytes(raw)
                tree = self.api("tree")
                top = categories(tree["children"])
                common = categories(top.pop("General")["children"])
                documents = categories(top["Document"]["children"])
                self.assertEqual((top | common | documents).keys(), self.api("metadata")["kinds"].keys())
                self.assertEqual("PaletteColor" in common, has_palette)
                self.assertNotIn("Queue", common)
                self.assertEqual(tree["count"], 0)
                self.assertEqual(self.config.read_bytes(), raw)

        entries = {kind: name() for kind in ("Queue", "PaletteColor", "FutureKind")}
        children = "".join(f"<{kind}>{key}</{kind}>" for kind, key in entries.items())
        self.config.write_bytes(original.replace(b"<ChildObjects/>", f"<ChildObjects>{children}</ChildObjects>".encode()))
        tree = self.api("tree")
        top = categories(tree["children"])
        groups = top | categories(top["General"]["children"])
        self.assertEqual(tree["count"], len(entries))
        for kind, key in entries.items():
            self.assertEqual([(n["kind"], n["path"]) for n in groups[kind]["children"]],
                             [(kind, metadata.object_path(kind, key))])

    def test_fetch_leaves_writer_free_but_pull_needs_it(self):
        calls = []

        def run(root, args, **options):
            if args[0] in ("fetch", "merge"):
                calls.append((args[0], self.server.writer.locked()))
            return "origin\n" if args == ("remote",) else ""

        body = dict(project="main", remote="origin", confirm=True)
        with patch.object(app.git_workspace, "run", run), patch.object(app.git_workspace.git_ops, "Operations") as ops:
            ops.return_value.branch_overwrite_reason.return_value = ""
            self.api("git", dict(body, op="fetch"))
            self.api("git", dict(body, op="pull", branch="main"))
        self.assertEqual(calls, [("fetch", False), ("fetch", True), ("merge", True)])

    def test_pull_waits_for_fetch_without_blocking_edits(self):
        self.check_git_queue("fetch", "pull")

    def test_fetch_waits_for_pull(self):
        self.check_git_queue("pull", "fetch")

    def test_fetch_waits_for_fetch_in_another_worktree(self):
        self.check_git_queue("fetch", "fetch")

    def check_git_queue(self, first, second):
        from test_git_history import git, write

        remote = self.root.parent / "remote"
        outside = self.root.parent / "outside"
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", self.config.name)
        git(self.root, "commit", "-qm", "Начало")
        git(self.root, "clone", "-q", ".", str(remote))
        git(remote, "commit", "--allow-empty", "-qm", "Обновление")
        git(self.root, "remote", "add", "origin", str(remote))
        if first == second:
            git(self.root, "worktree", "add", "-qb", "linked", str(outside))
        else:
            git(self.root, "clone", "-q", str(remote), str(outside))
        module = "Ext/SessionModule.bsl"
        write(outside, module, "// 1\n")
        project = self.api("workspace", dict(op="project", kind="configuration", revision=0,
                                             path=str(outside)))["projects"][-1]
        script = self.workspace.runtime / "slow.sh"
        script.write_bytes(b'if test ! -f "$0.ready"; then\n'
                           b'  echo ready > "$0.ready"\n'
                           b'  while ! test -f "$0.go"; do sleep 0.05; done\n'
                           b'elif test ! -f "$0.go"; then echo overlap > "$0.overlap"; fi\n'
                           b'exec git upload-pack "$@"\n')
        git(self.root, "config", "remote.origin.uploadpack", f'sh "{script.as_posix()}"')
        body = dict(project="main", branch="main", remote="origin", confirm=True)
        queued = dict(body, op=second, project=project["id"] if first == second else "main")
        with ThreadPoolExecutor(2) as pool:
            slow = pool.submit(self.api, "git", dict(body, op=first))
            try:
                for _ in range(100):
                    if script.with_suffix(".sh.ready").exists() or slow.done():
                        break
                    sleep(0.05)
                if slow.done():
                    self.fail(slow.result())
                self.assertTrue(script.with_suffix(".sh.ready").exists())
                following = pool.submit(self.api, "git", queued)
                self.assertFalse(wait([following], timeout=0.5).done)
                if second == "pull":
                    self.assertFalse(self.workspace.writer.locked())
                    self.api("git", dict(body, op="fetch", project=project["id"]))
                    path = project["prefix"] + module
                    doc = self.api("document", path=path)
                    saved = self.api("save", dict(path=path, revision=doc["revision"], text="// 2\n"))
                    self.assertNotEqual(saved["revision"], doc["revision"])
            finally:
                script.with_suffix(".sh.go").touch()
            self.assertFalse(script.with_suffix(".sh.overlap").exists())
            self.assertEqual(slow.result(), {})
            self.assertEqual(following.result(), {})
        ref = "origin/main" if first == second else "HEAD"
        self.assertEqual(git(self.root, "rev-parse", ref), git(remote, "rev-parse", "HEAD"))

    def test_module_save_and_conflict(self):
        key = name()
        self.api(
            "create",
            dict(revision=self.api("metadata")["revision"], name=key, kind="Document"),
        )
        path = f"Documents/{key}/Ext/ObjectModule.bsl"
        file = self.root / path
        file.write_bytes(b"\xef\xbb\xbf// BSL\r\n")
        doc = self.api("document", path=path)
        edit = dict(path=path, revision=doc["revision"], text="// Текст\n// 2\n")
        before = self.api("events")["entries"]
        result = self.api("save", edit)
        self.assertNotEqual(result["revision"], doc["revision"])
        self.assertEqual(self.api("events")["entries"], before)
        self.api("save", dict(edit, text="stale"), 409)
        self.assertEqual(file.read_bytes(), "// Текст\r\n// 2\r\n".encode("utf-8-sig"))
        entries = self.api("events")["entries"]
        self.assertEqual([e["level"] for e in entries], ["info", "info", "warning"])
        self.assertEqual(entries[-1]["source"], "Сохранение")
        self.assertIn("Conflict", entries[-1]["details"])
        self.assertNotIn("// Текст", str(entries))
        self.assertEqual(self.api("events", after=entries[-1]["id"])["entries"], [])

    def test_module_method_edit(self):
        key = name()
        self.api(
            "create",
            dict(revision=self.api("metadata")["revision"], name=key, kind="Document"),
        )
        path = f"Documents/{key}/Ext/ObjectModule.bsl"
        file = self.root / path
        first = "Процедура А()\r\nКонецПроцедуры"
        # An omitted module is created with its first method.
        file.replace(file.with_suffix(".old"))
        doc = self.api("document", path=path)
        self.assertTrue(doc["missing"])
        edit = dict(
            path=path,
            revision=doc["revision"],
            method=dict(action="add", name="А", source=first),
        )
        saved = self.api("save", edit)
        self.assertEqual(saved["method"], dict(startLine=1, endLine=2))
        self.assertEqual(file.read_bytes(), (first + "\r\n").encode("utf-8-sig"))

        # Another program changed the file: nothing is written by the old revision.
        changed = ("// Чужая правка\n" + first + "\r\n").encode("utf-8-sig")
        file.write_bytes(changed)
        delete = dict(
            path=path, revision=saved["revision"], method=dict(action="delete", name="А")
        )
        self.assertIn("изменён на диске", self.api("save", delete, 409)["error"])
        self.assertEqual(file.read_bytes(), changed)
        delete["revision"] = self.api("document", path=path)["revision"]
        with patch.object(app.Dump, "permission", return_value=(0, None)):
            self.assertIn("поддержки", self.api("save", delete, 400)["error"])
        failure = self.api("events")["entries"][-1]
        self.assertEqual((failure["level"], failure["source"]), ("error", "Сохранение"))
        self.assertEqual(file.read_bytes(), changed)
        self.assertEqual(
            self.api("save", delete)["method"], dict(startLine=1, endLine=3)
        )
        self.assertEqual(file.read_bytes(), b"\xef\xbb\xbf")

    def test_workspace_event_history(self):
        self.api("events", {"level": "error", "message": "test", "outputPath": str(self.config)}, 400)
        self.api("events", {"message": "test", "level": "info"}, 400)
        self.api("events", {"level": "error", "message": "Ошибка", "source": "1С"}, 400)
        self.api("events", after=-1, expected=400)
        self.api("events", {"level": "error", "message": "Сбой проверки token=hidden-value",
                            "details": "at check (http://127.0.0.1:1234/test.js:4:2)"})
        entry = self.api("events")["entries"][-1]
        self.assertFalse(entry.get("outputPath"))
        self.assertIsNone(self.api("events/output", id=entry["id"])["outputPath"])
        self.assertEqual(entry["source"], "Интерфейс")
        self.assertNotIn("hidden-value", str(entry))
        self.assertNotIn("127.0.0.1", str(entry))
        self.assertIn("test.js:4:2", entry["details"])
        journal = self.root / ".metadata/BetterTools/logs/events.sqlite3"
        self.assertTrue(journal.is_file())
        self.assertFalse(list((self.root / ".build").rglob("events.sqlite3")))
        self.assertFalse(list(self.workspace.home.rglob("events.sqlite3")))
        self.api("text", path=".metadata/BetterTools/logs/events.sqlite3", expected=400)
        for root in (self.root, self.root.parent / name()):
            root.mkdir(exist_ok=True)
            other = app.Workspace(app.Dump(root))
            try:
                self.assertEqual(entry in other.events.read(0)["entries"], root == self.root)
            finally:
                other.close()

    def test_build_history_upgrade(self):
        import sqlite3
        from event_log import EventLog

        root = self.root.parent / name()
        folder = root / ".metadata/BetterTools/logs"
        folder.mkdir(parents=True)
        db = sqlite3.connect(folder / "events.sqlite3")
        with db:
            db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, time INTEGER, level TEXT, "
                       "source TEXT, message TEXT, details TEXT)")
            db.execute("INSERT INTO events VALUES (1, 0, 'info', 'IDE', 'История', '')")
        db.close()
        output = self.root / "bin" / (name() + ".epf")
        output.parent.mkdir()
        output.write_bytes(b"epf")
        log = EventLog(root)
        try:
            log.add("info", "1С", output.name, output=output)
        finally:
            log.close()
        log = EventLog(root)
        self.addCleanup(log.close)
        rows = log.read(0)["entries"]
        self.assertEqual(rows[0]["message"], "История")
        self.assertNotIn("outputPath", rows[0])
        entry, = [row for row in rows if row.get("outputPath") == str(output)]
        self.assertEqual(log.build_output(entry["id"]), str(output))
        output.unlink()
        self.assertIsNone(log.build_output(entry["id"]))

    def test_unavailable_event_storage(self):
        root = self.root.parent / name()
        root.mkdir()
        blocked = root / ".metadata/BetterTools/logs"
        blocked.parent.mkdir(parents=True)
        blocked.write_text("occupied", "utf8")
        other = app.Workspace(app.Dump(root))
        try:
            other.events.renderer({"level": "warning", "message": "Проверка"})
            data = other.events.read(0)
            self.assertTrue(data["warning"])
            self.assertEqual(data["entries"][-1]["message"], "Проверка")
            self.assertEqual(blocked.read_text("utf8"), "occupied")
        finally:
            other.close()

    def test_browser_event_export(self):
        from datetime import datetime
        from playwright.sync_api import expect, sync_playwright

        self.api("workspace")
        start = int(datetime(2024, 1, 15, 12, 30).timestamp()) * 1000
        for offset, message in [(-1, "Ранее"), (0, "Начало"), (59999, "Конец"), (60000, "Позже")]:
            with patch("event_log.now_ms", return_value=start + offset):
                self.api("events", {"level": "warning", "message": message})
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{self.server.server_port}/")
                page.wait_for_selector(".dockTab", state="attached")
                page.click("#toggleJournal")
                rows = page.locator("#eventRows button")
                page.select_option("#eventLevel", "warning")
                expect(rows).to_have_count(4)
                page.fill("#eventSearch", "НАЧАЛО")
                expect(rows).to_have_count(1)
                rows.first.click()
                expect(page.locator("#eventDetails")).to_contain_text("Начало")
                page.click("#closeJournal")
                page.evaluate("status('Новое предупреждение', true)")
                page.click("#toggleJournal")
                page.fill("#eventSearch", "")
                expect(rows).to_have_count(5)
                page.click("#eventExport")
                page.select_option("#eventPeriod", "custom")
                page.fill("#eventFrom", "2024-01-15T12:31")
                page.fill("#eventTo", "2024-01-15T12:30")
                expect(page.locator("#eventSave")).to_be_disabled()
                page.fill("#eventFrom", "2024-01-15T12:30")
                with page.expect_download() as download:
                    page.click("#eventSave")
                text = download.value.path().read_text("utf-8-sig")
                self.assertLess(text.index("Начало"), text.index("Конец"))
                for outside in ("Ранее", "Позже", "Новое предупреждение"):
                    self.assertNotIn(outside, text)

                # The file includes matches beyond the first page, with the same filters as the list.
                for index in range(160):
                    self.workspace.events.add("info", "IDE", "Событие " + str(index),
                                              output=self.root / "bin/test.epf" if index == 0 else None)
                page.select_option("#eventLevel", "info")
                page.fill("#eventSearch", "Событие ")
                expect(page.locator("#eventMore")).to_be_visible()
                page.click("#eventExport")
                page.select_option("#eventPeriod", "all")
                page.select_option("#eventFormat", "json")
                expect(page.locator("#eventUseFilters")).to_be_checked()
                self.workspace.events.add("info", "IDE", "Событие после открытия диалога")
                with page.expect_download() as download:
                    page.click("#eventSave")
                events = json.loads(download.value.path().read_text("utf-8"))
                self.assertNotIn("outputPath", events[0])
                self.assertEqual([e["message"] for e in events], ["Событие " + str(i) for i in range(160)])

                resize_message = "ResizeObserver loop completed with undelivered notifications."
                with page.expect_response(lambda r: r.url.endswith("/api/events") and r.request.method == "POST"
                                          and r.request.post_data_json["message"].endswith("Проверочное исключение")):
                    page.evaluate("""message => new Promise((resolve, reject) => {
                        const box = document.body.appendChild(document.createElement('div'));
                        const observer = new ResizeObserver(() => { box.style.width = '20px'; });
                        const timer = setTimeout(() => reject(new Error('No resize notification')), 3000);
                        function error(event) {
                            if (event.message !== message) return;
                            clearTimeout(timer);
                            window.removeEventListener('error', error);
                            observer.disconnect();
                            box.remove();
                            setTimeout(() => { throw new Error('Проверочное исключение'); }, 0);
                            resolve();
                        }
                        window.addEventListener('error', error);
                        box.style.width = '10px';
                        observer.observe(box);
                    })""", resize_message)
                messages = [entry["message"] for entry in self.api("events")["entries"]]
                self.assertTrue(any(message.endswith("Проверочное исключение") for message in messages), messages)
                self.assertNotIn(resize_message, messages)
            finally:
                browser.close()

    def test_browser_git_menu_failure(self):
        from playwright.sync_api import expect, sync_playwright

        self.api("workspace")
        snapshot = dict.fromkeys(
            ("branches", "refs", "unstagedChanges", "stagedChanges", "commits", "remotes", "stashes"), []
        )
        snapshot["summary"] = dict(repoRoot="repo", branchName="main", trackingBranchName="", ahead=0, behind=0)
        errors = ["Сбой при открытии Git", "Сбой в открытом Git"]
        failures = iter(errors)

        def git(route):
            if route.request.post_data_json["op"] == "status":
                route.fulfill(json=snapshot)
            else:
                route.fulfill(status=400, json={"error": next(failures)})

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.route("**/api/git", git)
                page.goto(f"http://127.0.0.1:{self.server.server_port}/")
                page.wait_for_selector(".dockTab", state="attached")
                for message in errors:
                    page.evaluate("""() => {
                        const node = projects.nodes[0];
                        node.project.gitRoot = 'repo';
                        gitTools.select(node.workspaceId, null, 'push', 'Отправить');
                    }""")
                    expect(page.locator("#gitStatus")).to_have_text(message)
                    expect(page.locator("#gitAction")).to_be_enabled()
            finally:
                browser.close()
