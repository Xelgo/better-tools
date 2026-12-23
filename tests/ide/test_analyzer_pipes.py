"""The reading thread of the analyzer session must never wait for the writing side."""

import json
import sys
import threading
import unittest
from concurrent.futures import Future
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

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


if __name__ == "__main__":
    unittest.main()
