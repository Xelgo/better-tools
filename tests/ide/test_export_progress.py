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
        counter = FileCounter(self.root)
        self.assertEqual(counter.scan(lambda: False), 1)
        with patch("os.scandir", side_effect=AssertionError):
            self.assertEqual(counter.scan(lambda: False), 1)
        (group / "second").touch()
        stamp = group.stat().st_mtime + 2
        os.utime(group, (stamp, stamp))
        with patch("os.scandir", wraps=os.scandir) as scan:
            self.assertEqual(counter.scan(lambda: False), 2)
            self.assertEqual(scan.call_count, 1)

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
