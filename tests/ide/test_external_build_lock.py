"""A busy Designer may prevent a build, but must never displace the last good file."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from platform1c import Platform
from project_setup import create_external_folder, external_xml
from storage import runtime, workspace_scope


class ExternalBuildLock(unittest.TestCase):
    def test_retry_only_a_designer_lock(self):
        path = Path(self.enterContext(TemporaryDirectory())).resolve()
        area = path / "Workspace"
        area.mkdir()
        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(area), state={"workspacePath": str(area)})))
        root = path / "External"
        version = "8.5.1.1529"
        create_external_folder(root, version)
        base = dict(name="ERP", version=version, kind="server", server="localhost", ref="Test", user="Tester")
        builder = Platform(versions={version: path})
        self.enterContext(patch("platform1c.available", return_value=True))
        lock = "Ошибка блокировки информационной базы для конфигурирования."

        def build(errors):
            calls = []

            def designer(args, *, cwd, timeout, client_base):
                calls.append(cwd)
                self.assertTrue(Path(cwd).is_relative_to(runtime(area)))
                if len(calls) == 1:
                    self.assertEqual(client_base["name"], "ERP")
                    self.assertIn("/S", args)
                else:
                    self.assertIsNone(client_base)
                    self.assertFalse({"/S", "/F", "/N", "Tester"} & set(args))
                    self.assertNotEqual(calls[0], cwd)
                error = errors.pop(0)
                args[-1].write_text(error, encoding="utf-8-sig")
                args[-3].write_bytes(b"partial" if error else b"complete")
                return SimpleNamespace(returncode=int(bool(error)))

            with patch("reader_processes.run_batch", designer):
                return builder.build_external(source, base, root=root, bound=True)

        for name, kind in (("Report", "report"), ("Processor", "processor")):
            source = root / name / (name + ".xml")
            source.parent.mkdir()
            source.write_text(external_xml(kind, name), encoding="utf-8-sig")
            output = build([lock, ""])
            self.assertEqual(output.read_bytes(), b"complete")
            for errors in (["Invalid password"], [lock, "Unknown configuration type"]):
                with self.assertRaises(ValueError):
                    build(errors)
                self.assertFalse(errors)
                self.assertEqual(output.read_bytes(), b"complete")
