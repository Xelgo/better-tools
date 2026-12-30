"""Designer must release the base before the reader kills its services."""

import io
import json
from pathlib import Path
from queue import Queue
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import app
from platform_session import DesignerTransport, PlatformSession, WorkspaceConnection


class DesignerShutdown(unittest.TestCase):
    def setUp(self):
        self.connection = WorkspaceConnection(Mock())
        self.workspace = SimpleNamespace(main_connection=self.connection, platform=Mock(debug_session=None))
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
        session.files = session.root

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
        self.request.assert_called_once_with(3, {"command": "common disconnect-ib"})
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

    def test_ibsrv_keeps_its_own_shutdown_protocol(self):
        self.connection.session.autonomous = True
        self.connection.close()
        self.request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
