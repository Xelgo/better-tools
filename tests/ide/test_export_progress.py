"""Progress and cancellation without a platform installation."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from export_progress import FileCounter, count_export
from process_log import ProcessLog, timings
import reader_processes
from storage import process_env, runtime, workspace_scope


class ExportProgress(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_unchanged_folders_are_not_enumerated_again(self):
        group = self.root / "group"
        group.mkdir()
        (group / "first").touch()
        samples = FileCounter(self.root).samples(lambda: False)
        self.assertEqual(next(samples), 0)
        self.assertEqual(next(samples), 1)
        # Windows may give an older stamp from scandir. The next pass reads the folder once more.
        self.assertEqual(next(samples), 1)
        with patch("os.scandir", side_effect=AssertionError):
            self.assertEqual(next(samples), 1)
        (group / "second").touch()
        stamp = group.stat().st_mtime + 2
        os.utime(group, (stamp, stamp))
        with patch("os.scandir", wraps=os.scandir) as scan:
            self.assertEqual(next(samples), 2)
            self.assertEqual(scan.call_count, 1)

    def test_large_tree_is_sampled_in_slices(self):
        for i in range(600):
            (self.root / str(i)).mkdir()
        samples = FileCounter(self.root).samples(lambda: False)
        next(samples)
        with patch("os.stat", wraps=os.stat) as metadata:
            next(samples)
            self.assertEqual(metadata.call_count, 0 if os.name == "nt" else 512)
            next(samples)
            metadata.reset_mock()
            next(samples)
            self.assertEqual(metadata.call_count, 512)

    def test_new_export_and_cancellation(self):
        log = ProcessLog(lambda _: None, "Demo", 2)
        (self.root / "file").touch()
        log.step("Main")
        with count_export(log, self.root):
            pass
        self.assertEqual(log.current["files"], 1)
        log.step("Extension")
        with count_export(log, self.root):
            self.assertEqual(log.current["files"], 0)
            log.control.stop()
        self.assertNotIn("fileCount", log.current)
        self.assertEqual(log.current["files"], 0)
        self.assertEqual(log.steps[0]["files"], 1)

    def test_step_replaced_before_command_returns(self):
        log = ProcessLog(lambda _: None, "Demo", 2)
        (self.root / "first").touch()
        log.step("Export")
        with count_export(log, self.root):
            log.step("Fallback")
        self.assertNotIn("files", log.current)
        self.assertNotIn("fileCount", log.current)

    def test_cancel_during_read(self):
        for i in range(10):
            (self.root / str(i)).mkdir()
        log = ProcessLog(lambda _: None, "Demo", 1)
        log.step("Extension")
        def stop(path, **kwargs):
            log.control.stop()
            return metadata(path, **kwargs)

        metadata = os.stat
        with patch("export_progress.os.stat", side_effect=stop) as calls:
            with count_export(log, self.root):
                self.assertTrue(log.control.stopped.wait(5))
            self.assertEqual(calls.call_count, 1)
        self.assertNotIn("fileCount", log.current)

    def test_session_temp_lasts_until_process_exit(self):
        from platform_session import PlatformSession

        def start(session):
            temp = Path(process_env()["TMP"])
            self.assertEqual(temp.parent, session.root)
            (temp / "v8-demo.tmp").touch()
            session.process = temp

        def stop(temp):
            self.assertTrue((temp / "v8-demo.tmp").is_file())

        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(self.root))))
        with patch.object(PlatformSession, "start", start), patch("reader_processes.stop_service", stop):
            for standalone in (True, False):
                session = PlatformSession(self.root, dict(useStandalone=standalone))
                self.assertNotEqual(Path(process_env()["TMP"]), session.process)
                session.close()
                self.assertFalse(session.root.exists())

    def test_estimate_only_until_previous_full_count(self):
        log = ProcessLog(lambda _: None, "Demo", 1)
        log.step("Export", "1cv8 DESIGNER /DumpConfigToFiles")
        with count_export(log, self.root, {"files": {"first": "a", "second": "b"}}):
            step, = timings(log.snapshot())["steps"]
            self.assertEqual(step["estimatedRemainingFiles"], 2)
            log.current["files"] = 3
            self.assertNotIn("estimatedRemainingFiles", timings(log.snapshot())["steps"][0])
        self.assertNotIn("estimatedRemainingFiles", log.finish("done")["steps"][0])

    def test_after_return_validation_belongs_to_ide(self):
        with patch("process_log.time.time") as clock:
            clock.return_value = 10
            log = ProcessLog(lambda _: None, "Demo", 1)
            clock.return_value = 11
            log.step("Export", "ibcmd config export --extension")
            clock.return_value = 15
            progress = log.snapshot()
            self.assertEqual(timings(progress)["platformMs"], 4000)
            self.assertNotIn("durationMs", progress["steps"][0])
            log.returned(0)
            clock.return_value = 17
            result = log.finish("done")
        step, = result["steps"]
        self.assertEqual(step["engine"], "ibcmd")
        self.assertIn("cores", step)
        self.assertNotIn("threads", step)
        self.assertEqual(step["durationMs"], 6000)
        self.assertEqual((result["durationMs"], result["platformMs"], result["ideMs"]), (7000, 4000, 3000))

    def test_cancel_cleans_only_private_export_temp_after_exit(self):
        workspace = SimpleNamespace(runtime=runtime(self.root))
        self.enterContext(workspace_scope(workspace))
        shared = Path(process_env()["TEMP"])
        other = shared / "v8-other.tmp"
        other.write_bytes(b"unrelated")
        control = reader_processes.BatchControl()
        popen = self.enterContext(patch("subprocess.Popen"))
        process = popen.return_value

        def cancel(**options):
            env = popen.call_args.kwargs["env"]
            folder = Path(env["TMPDIR"])
            self.assertEqual(folder.parent, shared)
            self.assertEqual(env["TMP"], env["TEMP"])
            (folder / "v8-export.tmp").touch()
            control.stop()
            return b"", b""

        def on_exit(*args):
            self.assertTrue((Path(popen.call_args.kwargs["env"]["TEMP"]) / "v8-export.tmp").exists())

        process.communicate.side_effect = cancel
        process.__exit__.side_effect = on_exit
        with self.assertRaises(reader_processes.OperationStopped):
            control.run(reader_processes.run_batch, ["1cv8", "DESIGNER", "/DumpConfigToFiles"])
        process.kill.assert_called_once()
        process.__exit__.assert_called_once()
        self.assertEqual(list(shared.iterdir()), [other])
        self.assertEqual(other.read_bytes(), b"unrelated")
        self.assertEqual(Path(process_env()["TEMP"]), shared)
