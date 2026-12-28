"""The reading thread of the analyzer session must never wait for the writing side."""

import json
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import Future
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from bsl_service import LanguageServer


def frame(**message):
    data = json.dumps(dict(jsonrpc="2.0", **message)).encode()
    return b"Content-Length: %d\r\n\r\n" % len(data) + data


class Sent(BytesIO):
    def __init__(self, count):
        super().__init__()
        self.count, self.done = count, threading.Event()

    def flush(self):
        self.count -= 1
        if not self.count:
            self.done.set()


class AnalyzerPipes(unittest.TestCase):
    def test_initialize_after_232_seconds(self):
        """Reproduce the cold start with simulated time and the production inactivity budget."""
        cache = Path(self.enterContext(TemporaryDirectory())).resolve()
        scratch = cache / "work/.hbk-extract-123-0-1/shcntx"
        scratch.mkdir(parents=True)
        server = LanguageServer(SimpleNamespace(root=None), install=SimpleNamespace(available=lambda: False))
        server.state = "starting"
        server.process = SimpleNamespace(pid=123, stdin=BytesIO(), poll=lambda: None)
        clock = SimpleNamespace(seconds=0)
        clock.monotonic = lambda: clock.seconds

        class ColdStart(Future):
            def result(self, timeout=None):
                clock.seconds += timeout
                if clock.seconds >= 232:
                    return "initialized"
                with (scratch / "index").open("ab") as stream:
                    stream.write(b"x")
                raise TimeoutError

        with patch("bsl_service.time", clock, create=True), patch("bsl_service.help_cache", return_value=cache), \
                patch("bsl_service.Future", ColdStart):
            self.assertEqual(server._request("initialize", {}, 180), "initialized")
            self.assertEqual(server.status()["elapsedSeconds"], 232)

    def test_reading_goes_on_while_a_write_is_blocked(self):
        server = LanguageServer(SimpleNamespace(root=None), install=SimpleNamespace())
        requests = [dict(id=7, method="workspace/configuration", params=dict(items=[{}, {}])),
                    dict(id=8, method="client/registerCapability", params={}),
                    dict(id=9, method="custom/unknown", params={})]
        sent = Sent(len(requests))
        output = b"".join(frame(**r) for r in requests) + frame(id=1, result="report")
        server.process = SimpleNamespace(stdout=BytesIO(output), stdin=sent, poll=lambda: 0)
        server.pending[1] = report = Future()
        with server.writer:
            # Another thread is stuck in a write: the analyzer waits until its own output is read.
            threading.Thread(target=server._read, daemon=True).start()
            self.assertEqual(report.result(5), "report")
        self.assertTrue(sent.done.wait(5))
        self.assertEqual(sent.getvalue(), b"".join([
            frame(id=7, result=[{}, {}]), frame(id=8, result=None),
            frame(id=9, error=dict(code=-32601, message="Unsupported request"))]))

    def test_close_while_the_analyzer_does_not_read(self):
        server = LanguageServer(SimpleNamespace(root=None), install=SimpleNamespace())
        server.process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(server.process.kill)

        def write():
            with self.assertRaises(OSError):
                server._send(id=1, result="x" * 5_000_000)

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        while not server.writer.locked():
            time.sleep(0.01)
        closing = threading.Thread(target=server.close, daemon=True)
        closing.start()
        closing.join(20)
        self.assertFalse(closing.is_alive(), "close() waits for the blocked write")
        self.assertIsNotNone(server.process.poll())
        writer.join(5)
        self.assertFalse(writer.is_alive())


if __name__ == "__main__":
    unittest.main()
