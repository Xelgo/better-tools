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
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
from bsl_install import VERSION
from bsl_help import archives, digest, extracted, startup_cache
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
                with startup_cache(self.cache, None, threading.Event(), self.fail):
                    pass
                cleanup.assert_not_called()

    def test_unsupported_shared_lock_ignores_foreign_publication(self):
        lock = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        with patch("bsl_help.shared_cache", return_value=(self.cache / "shared", ())), \
                patch(lock, side_effect=OSError(errno.ENOTSUP, "unsupported")), \
                patch("bsl_help.remove_abandoned") as cleanup:
            with startup_cache(self.cache, VERSION, threading.Event(), self.fail) as selected:
                self.server.help_dir, self.server.track_publication = selected
                self.assertEqual(self.server.help_dir, self.cache)
                auto = self.cache / "auto"
                auto.mkdir()
                with self.assertRaises(RuntimeError):
                    self.initialize(200, lambda seconds: (auto / "current").write_bytes(bytes(seconds)))
                self.assertEqual(self.clock.seconds, 180)
            cleanup.assert_not_called()

    def help_start(self, workspace):
        return startup_cache(self.cache / workspace, VERSION, threading.Event(), self.fail)

    def installed_help(self, profile="."):
        home = self.cache / profile
        home.mkdir(exist_ok=True)
        self.enterContext(patch("bsl_help.profile", return_value=home))
        self.enterContext(patch.dict(os.environ, BSL_PLATFORM_PATH=str(self.cache)))
        for name in ("shcntx", "shlang"):
            (self.cache / f"{name}_ru.hbk").write_text(name)
        return home / "tools/bsl-analyzer/platform-help"

    def write_package(self, local):
        folder = local / "auto" / ("a" * 64)
        folder.mkdir(parents=True)
        (folder.parent / "current").write_text(folder.name)
        source = {name + "_sha256": sha256(name.encode()).hexdigest() for name in ("shcntx", "shlang")}
        (folder / "source.json").write_text(json.dumps(source))
        (folder / "manifest.json").write_text(json.dumps(dict(sha256=sha256(b"new").hexdigest())))
        (folder / "platform_data.json").write_bytes(b"new")
        return folder

    def test_warm_workspaces_do_not_wait(self):
        self.installed_help()
        with self.help_start("first") as (local, _):
            self.write_package(local)
        read = self.enterContext(patch("bsl_help.digest", wraps=digest))
        with self.help_start("second") as (shared, _), self.help_start("third") as (other, _):
            self.assertNotEqual(shared, local)
            self.assertEqual(other, shared)
        self.assertEqual([call.args[0].name for call in read.call_args_list], ["manifest.json", "source.json"] * 2)

    def test_local_help_does_not_wait_for_extraction(self):
        shared = self.installed_help()
        self.write_package(self.cache / "warm")
        with self.help_start("cold") as (cold, _):
            with self.help_start("warm") as (local, _):
                self.assertEqual(local, self.cache / "warm")
            self.assertFalse(list(shared.glob("*/ready")))
            self.write_package(cold)
        self.assertTrue(list(shared.glob("*/ready")))

    def test_existing_help_published_only_once(self):
        shared = self.installed_help()
        for workspace in ("first", "second"):
            self.write_package(self.cache / workspace)
        with self.help_start("first") as (first, _):
            self.assertEqual(first, self.cache / "first")
            with self.help_start("second") as (second, _):
                self.assertEqual(second, self.cache / "second")
            self.assertTrue(list(shared.glob("*/ready")))
            write = self.enterContext(patch("bsl_help.atomic_write"))
        write.assert_not_called()

    def test_reject_damaged_publication(self):
        cases = [("source.json", b"bad"), ("source.json", b"[]"), ("manifest.json", b"bad"),
                 ("platform_data.json", b"old"), ("source.json", b"shcntx"), ("source.json", b"shlang")]
        for i, (name, data) in enumerate(cases):
            with self.subTest(data=data, name=name):
                shared = self.installed_help(f"profile{i}")
                with self.help_start(str(i)) as (local, _):
                    file = self.write_package(local) / name
                    if data in (b"shcntx", b"shlang"):
                        data = file.read_bytes().replace(sha256(data).hexdigest().encode(), b"0" * 64)
                    file.write_bytes(data)
                self.assertFalse(list(shared.glob("*/auto/current")))
                self.assertFalse(list(shared.glob("*/ready")))

    def test_publish_after_damaged_current(self):
        shared = self.installed_help()
        slot = self.cache / "local/auto"
        slot.mkdir(parents=True)
        (slot / "current").write_bytes(b"bad")
        with self.help_start("local") as (local, _):
            self.write_package(local)
        self.assertTrue(list(shared.glob("*/ready")))

    def test_local_help_path_and_repaired_package(self):
        shared = self.installed_help()
        local = self.cache / "platform-help"
        package = self.write_package(local)
        (package / "platform_data.json").unlink()
        with self.help_start("platform-help") as (cache, locked):
            self.assertTrue(locked)
            self.assertEqual(cache, local)
            scratch = cache / "work/.hbk-extract-123-0-1/shcntx"
            deep = scratch / ("x" * max(1, 240 - len(str(scratch))))
            deep.mkdir(parents=True)
            self.assertGreater(extracted(cache, SimpleNamespace(pid=123))[0], 0)
            # The analyzer repaired an incomplete package without changing current.
            (package / "platform_data.json").write_bytes(b"new")
        self.assertEqual(next(shared.glob("*/auto/*/platform_data.json")).read_bytes(), b"new")
        self.assertTrue(list(shared.glob("*/ready")))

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
    def test_progress_and_transient_code_reach_the_scan(self):
        server = LanguageServer(SimpleNamespace(root=None), install=SimpleNamespace())
        server.problems.metadata.waiting = True
        output = b"".join(frame(method="$/progress", params=dict(token="bslAnalyzer/Loading", value=dict(kind=k)))
                          for k in ("begin", "end")) + frame(id=1, error=dict(code=-32801, message="busy"))
        server.process = SimpleNamespace(stdout=BytesIO(output), poll=lambda: 0)
        server.pending[1] = report = Future()
        server._read()
        self.assertTrue(server.problems.metadata.began)
        self.assertTrue(server.problems.metadata.finished.is_set())
        self.assertEqual(report.exception(1).code, -32801)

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
