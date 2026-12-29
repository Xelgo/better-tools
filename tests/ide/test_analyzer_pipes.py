"""The reading thread of the analyzer session must never wait for the writing side."""

import errno
import json
import os
import shutil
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
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from bsl_help import archives, extracted, initializing, startup_cache
from bsl_service import BslActivity, LanguageServer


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


class AnalyzerStartup(unittest.TestCase):
    def setUp(self):
        self.cache = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.scratch = self.cache / "work/.hbk-extract-123-0-1"
        self.server = LanguageServer(SimpleNamespace(root=None), install=SimpleNamespace(available=lambda: False))
        self.server.state = "starting"
        self.server.help_dir = self.cache

    def initialize(self, reply_at, tick):
        self.server.process = SimpleNamespace(pid=123, stdin=BytesIO(), poll=lambda: None)
        clock = SimpleNamespace(seconds=0)
        clock.monotonic = lambda: clock.seconds
        self.enterContext(patch("bsl_service.time", clock))
        self.clock = clock

        class ColdStart(Future):
            def result(self, timeout=None):
                clock.seconds += timeout
                if clock.seconds >= reply_at:
                    return "initialized"
                tick(clock.seconds)
                raise TimeoutError

        with patch("bsl_service.Future", ColdStart):
            self.assertEqual(self.server._request("initialize", {}, 180), "initialized")

    def test_initialize_after_232_seconds(self):
        self.scratch.mkdir(parents=True)

        def grow(seconds):
            (self.scratch / "index").write_bytes(bytes(seconds))

        self.initialize(232, grow)
        self.assertEqual(self.server.status()["elapsedSeconds"], 232)

    def test_parse_delete_and_publish(self):
        pages = self.scratch / "shcntx"
        pages.mkdir(parents=True)

        def unpack(seconds):
            if seconds in (2, 400):
                (pages / str(seconds)).write_bytes(b"page")
            elif seconds == 800:
                (pages / "2").unlink()
            elif seconds == 1200:
                shutil.rmtree(self.scratch)
            elif seconds == 1360:
                (self.cache / "auto").mkdir()
                (self.cache / "auto/current").write_bytes(b"package")

        self.initialize(1520, unpack)

    def test_measurement_denied_during_deletion(self):
        self.scratch.mkdir(parents=True)
        with patch("bsl_help.os.scandir", side_effect=PermissionError):
            self.initialize(6, lambda _: None)

    def test_stalled_parse_with_intermittent_errors(self):
        self.scratch.mkdir(parents=True)
        scan = os.scandir

        def intermittent(folder):
            if self.clock.seconds % 4 == 0:
                raise PermissionError
            return scan(folder)

        with patch("bsl_help.os.scandir", intermittent), self.assertRaises(RuntimeError):
            self.initialize(600, lambda _: None)
        self.assertEqual(self.clock.seconds, 542)

    def test_no_extraction_keeps_original_deadline(self):
        other = self.cache / "work/.hbk-extract-1234-0-1"
        other.mkdir(parents=True)
        (self.cache / "auto").mkdir()
        (self.cache / "auto/current").write_bytes(b"cached")
        with self.assertRaises(RuntimeError):
            self.initialize(200, lambda seconds: (other / "index").write_bytes(bytes(seconds)))
        self.assertEqual(self.clock.seconds, 180)

    def test_unsupported_lock_skips_cleanup(self):
        lock = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        errors = [OSError(code, "unsupported") for code in (
            errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOLCK, errno.ENOSYS, errno.EINVAL)]
        for error in errors:
            with self.subTest(error=error), patch(lock, side_effect=error), patch("bsl_help.remove_abandoned") as cleanup:
                with initializing(self.cache, threading.Event(), self.fail):
                    pass
                cleanup.assert_not_called()

    def test_unsupported_shared_lock_ignores_foreign_publication(self):
        lock = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        with patch("bsl_help.shared_cache", return_value=self.cache / "shared"), \
                patch(lock, side_effect=OSError(errno.ENOTSUP, "unsupported")), \
                patch("bsl_help.remove_abandoned") as cleanup:
            with startup_cache(self.cache, "0.4.10", threading.Event(), self.fail) as selected:
                self.server.help_dir, self.server.track_publication = selected
                self.assertEqual(self.server.help_dir, self.cache)
                auto = self.cache / "auto"
                auto.mkdir()
                with self.assertRaises(RuntimeError):
                    self.initialize(200, lambda seconds: (auto / "current").write_bytes(bytes(seconds)))
                self.assertEqual(self.clock.seconds, 180)
            cleanup.assert_not_called()

    def test_local_help_path_and_repaired_package(self):
        shared = self.cache / "shared"
        local = self.cache / "platform-help"
        slot = local / "auto"
        package = slot / ("a" * 64)
        package.mkdir(parents=True)
        (slot / "current").write_text(package.name)
        (package / "manifest.json").write_bytes(b"manifest")
        (package / "source.json").write_bytes(b"source")
        with patch("bsl_help.shared_cache", return_value=shared):
            with startup_cache(local, "0.4.10", threading.Event(), self.fail) as (cache, locked):
                self.assertTrue(locked)
                self.assertEqual(cache, local)
                scratch = cache / "work/.hbk-extract-123-0-1/shcntx"
                deep = scratch / ("x" * max(1, 240 - len(str(scratch))))
                deep.mkdir(parents=True)
                self.assertGreater(extracted(cache, SimpleNamespace(pid=123))[0], 0)
                # The analyzer repaired an incomplete package without changing current.
                (package / "platform_data.json").write_bytes(b"new")
        self.assertEqual((shared / "auto" / package.name / "platform_data.json").read_bytes(), b"new")
        self.assertTrue((shared / "ready").is_file())

    def test_latest_installed_archives(self):
        with patch.dict(os.environ, ProgramFiles=str(self.cache), BSL_PLATFORM_PATH=""), \
                patch("bsl_help.sys.platform", "win32"):
            for version in ("8.3.9", "8.3.10", "8.3.10.1", "8.5", "alpha"):
                folder = self.cache / "1cv8" / version / "bin"
                folder.mkdir(parents=True)
                (folder / "shcntx_ru.hbk").touch()
                if version != "8.5":
                    (folder / "shlang_ru.hbk").touch()
            self.assertEqual(archives()[0].parent.parent.name, "8.3.10.1")

    def test_cancel_before_close(self):
        server = self.server
        server.activity = BslActivity("bsl-start", "BSL", 3)
        server.activity.log.step("BSL")
        server.analyzer_host = Mock()
        server.analyzer_host.open.side_effect = AssertionError("launched after cancellation")
        with patch.object(server, "_analysis_root"), patch.object(server, "close", lambda: server._initialize("bsl")):
            self.assertTrue(server.cancel_start(server.activity.log.control.token))
        self.assertEqual(server.activity.snapshot["state"], "cancelled")
        server.analyzer_host.open.assert_not_called()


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
