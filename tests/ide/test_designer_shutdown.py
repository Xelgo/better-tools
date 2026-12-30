"""All platform agents must release the base before the reader stops its services."""

import io
import json
import os
from pathlib import Path
from queue import Queue
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
import app
import storage
from platform_session import DesignerTransport, PlatformSession, WorkspaceConnection


class DesignerShutdown(unittest.TestCase):
    def setUp(self):
        self.connection = WorkspaceConnection(Mock())
        # System temp may use a short alias on Windows or a symlink on macOS.
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.workspace = SimpleNamespace(main_connection=self.connection, platform=Mock(debug_session=None),
                                         runtime=storage.runtime(root))
        self.enterContext(storage.workspace_scope(self.workspace))
        self.order = []
        self.enterContext(patch("reader_processes.stop_batches", side_effect=lambda: self.order.append("batches")))

        def stop(process):
            self.order.append(process.name)

        self.enterContext(patch("reader_processes.stop_service", side_effect=stop))
        self.transport = transport = DesignerTransport.__new__(DesignerTransport)
        transport.request_lock = threading.Lock()
        transport.replies = Queue()
        transport.proc = SimpleNamespace(name="ssh", stdin=io.BytesIO())
        self.request = self.enterContext(patch.object(transport, "_request", wraps=transport._request))
        with patch.object(PlatformSession, "start"):
            session = self.connection.session = PlatformSession(Path.cwd(), {})
        self.addCleanup(session.directory.cleanup)
        session.transport = transport
        session.process = SimpleNamespace(name="designer", poll=lambda: None)
        session.ib_connected = True

    def test_ide_exit_waits_for_disconnect_before_stopping_services(self):
        def reply(**kwargs):
            self.order.append(json.loads(self.transport.proc.stdin.getvalue())["command"])
            return {"messages": [{"type": "success"}]}

        self.transport.replies.get = reply
        app.stop_processes(self.workspace)
        self.connection.close()
        self.assertEqual(self.order, ["common disconnect-ib", "ssh", "designer", "batches"])
        self.assertTrue(self.connection.closed)

    def test_pause_with_broken_transport_still_stops_both_services(self):
        self.request.side_effect = OSError
        self.connection.pause()
        self.request.assert_called_once_with(3, {"command": "common disconnect-ib"}, cancellable=False)
        self.assertEqual(self.order, ["ssh", "designer"])

    def test_busy_channel_does_not_read_another_reply(self):
        with self.transport.request_lock:
            self.connection.pause()
        self.request.assert_not_called()
        self.assertEqual(self.order, ["ssh", "designer"])

    def test_exit_does_not_block_on_login(self):
        with self.connection.lock:
            app.stop_processes(self.workspace)
        self.assertEqual(self.order, ["batches"])

    def test_unconnected_agent_has_no_base_to_release(self):
        self.connection.session.ib_connected = False
        self.connection.session.files = self.connection.session.root
        self.connection.close()
        self.request.assert_not_called()

    def test_cancelled_batch_still_releases_an_idle_agent(self):
        self.transport.replies.put({"messages": [{"type": "success"}]})
        with patch("reader_processes.check_batch", side_effect=AssertionError):
            self.connection.pause()
        self.assertTrue(self.transport.replies.empty())

    def test_disconnect_for_each_agent_and_base(self):
        file = dict(kind="file", folder="demo")
        server = dict(kind="server", server="localhost", ref="demo", user="tester")
        bases = [file, server, dict(file, useStandalone=True)]
        for dbms in ("PostgreSQL", "MSSQLServer"):
            database = dict(dbms=dbms, server="db", name="demo", user="reader", isolated=True)
            bases.append(dict(server, useStandalone=True, database=database))
        for base in bases:
            with self.subTest(base=base):
                transport = Mock()
                transport.proc.poll.return_value = None
                transport.request.return_value = [{"type": "success"}]
                process = SimpleNamespace(name="agent", poll=lambda: None, stdin=io.BytesIO())

                def agent(root):
                    (root / "agentbasedir.json").write_text('{"usersInfo":[{"dir":"user"}]}', "utf8")
                    return transport

                with (patch("platform_session.DesignerTransport", agent),
                      patch("reader_processes.start_service", return_value=process),
                      patch.object(PlatformSession, "autonomous_arguments", return_value=["ibsrv"]),
                      patch.object(PlatformSession, "wait_autonomous_ready"),
                      patch.object(PlatformSession, "autonomous_file_root", lambda session, _: session.root / "user")):
                    session = PlatformSession(Path.cwd(), base)
                    session.close()
                    session.close()
                transport.request.assert_any_call(30, command="common connect-ib")
                transport.disconnect.assert_called_once_with()
                transport.close.assert_called_once_with()

    def test_already_connected_before_file_setup_fails(self):
        transport = Mock()
        transport.proc.poll.return_value = None
        transport.request.side_effect = [[], [], [{"type": "success"}],
                                         [{"type": "error", "error-type": "DesignerAlreadyConnectedToInfoBase"}]]
        process = SimpleNamespace(name="agent", poll=lambda: None)
        with (patch("platform_session.DesignerTransport", return_value=transport),
              patch("reader_processes.start_service", return_value=process),
              self.assertRaises(FileNotFoundError)):
            PlatformSession(Path.cwd(), dict(kind="file", folder="demo"))
        transport.disconnect.assert_called_once_with()


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux reader signals")
class LinuxReaderShutdown(unittest.TestCase):
    def test_signal_and_parent_exit_release_managed_agent(self):
        import fcntl

        app_path = Path(app.__file__).resolve().parent
        agent = """
import fcntl, sys, time
with open(sys.argv[1], 'r+b') as handle:
    fcntl.flock(handle, fcntl.LOCK_EX)
    print("locked", flush=True)
    time.sleep(8)
"""
        reader = r"""
from pathlib import Path
import subprocess, sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import app, reader_processes

def connect(workspace):
    process = reader_processes.start_service(
        [sys.executable, "-B", "-c", sys.argv[4], sys.argv[3]], stdout=subprocess.PIPE,
    )
    assert process.stdout.readline() == b"locked\n"

native = sys.argv[5].endswith("-native")
with patch.object(app.Workspace, "start_main_connection", connect):
    app.run(Path(sys.argv[2]), port=0, stdio_parent=native, native=native)
"""
        for mode in ("sigterm-mcp", "sigterm-native", "eof-native"):
            with self.subTest(mode=mode), TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                source = root / "source"
                source.mkdir()
                (source / "Configuration.xml").write_text(
                    "<MetaDataObject><Configuration><Properties><Name>QA</Name></Properties>"
                    "<ChildObjects/></Configuration></MetaDataObject>", encoding="utf8")
                lock = root / "agent.lock"
                lock.touch()
                env = dict(os.environ, ONEC_NO_LSP="1", ZCODE_DATA_BASE_DIR=str(root / "profile"))
                args = [sys.executable, "-B", "-c", reader, app_path, source, lock, agent, mode]
                with subprocess.Popen(args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
                    try:
                        self.assertTrue(select.select([process.stdout], [], [], 15)[0])
                        ready = process.stdout.readline()
                        self.assertTrue(ready.startswith(b"http://127.0.0.1:"), ready)
                        with lock.open("r+b") as handle:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            if mode.startswith("sigterm"):
                                process.terminate()
                            else:
                                process.stdin.close()
                            self.assertEqual(process.wait(timeout=5), 0)
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
