"""Protected 1C login and explicit consent for batch Designer."""
import errno
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
import client_auth
import ibcmd_auth
import project_setup
import reader_processes
import workspace_mcp
from metadata import Dump
from platform_paths import program
from projects import Workspace
from storage import in_workspace, workspace_scope


class DesignerPasswordTest(unittest.TestCase):
    def test_opt_in_is_local_to_the_batch_workspace(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile")))
        source, area = root / "src", root / "area"
        for path in (source, area):
            path.mkdir()
        workspace_mcp.settings(area, designer_password_in_args=True, enabled=False)
        secret = ' С пробелом "и кавычками" ' + os.urandom(8).hex()
        base = dict(name="Test", kind="server", server="test.invalid", ref="Demo", user="Tester",
                    protectedPassword="synthetic")
        self.enterContext(patch.object(client_auth, "password_bytes", return_value=secret.encode()))
        self.enterContext(patch.object(ibcmd_auth, "password_bytes", return_value=secret.encode()))
        popen = self.enterContext(patch("subprocess.Popen"))
        process = popen.return_value
        process.__enter__.return_value = process
        process.returncode = 0
        process.communicate.return_value = (b"", b"")
        exe = root / program("1cv8")
        args = [exe, "DESIGNER", "/S", r"test.invalid\Demo", "/N", "Tester", "/DisableStartupDialogs"]

        def batch():
            return reader_processes.run_batch(args, client_base=base)

        workspace = Workspace(Dump(area))
        self.addCleanup(workspace.close)
        direct = Workspace(Dump(source))
        self.addCleanup(direct.close)
        with workspace_scope(workspace):
            run = in_workspace(batch)
        protected = "client_auth.mac_client" if sys.platform == "darwin" else "client_auth._linux_client"
        with workspace_scope(direct), patch("client_auth.temporary_directory", side_effect=AssertionError), \
                patch(protected, side_effect=AssertionError):
            result = run()
            self.assertEqual(popen.call_args.args[0], [*args, "/WA-", "/P", secret])
            self.assertEqual(result.args, args)
            self.assertEqual(process.args, args)
            def timeout(**kwargs):
                raise subprocess.TimeoutExpired(process.args, 1)

            with patch.object(process, "communicate", side_effect=timeout):
                with self.assertRaises(subprocess.TimeoutExpired) as failure:
                    run()
                self.assertEqual(failure.exception.cmd, args)
                self.assertNotIn("/P", str(failure.exception))
        with workspace_scope(workspace):
            for mode in ("DESIGNER", "ENTERPRISE"):
                with patch(protected) as unix, patch("client_auth.write_command") as windows:
                    client_auth.spawn([exe, mode, *args[2:]], base)
                    self.assertEqual((unix.call_count, windows.call_count), (0, 1) if os.name == "nt" else (1, 0))
            for other in (dict(base, windowsAuth=True), dict(base, protectedPassword="")):
                reader_processes.run_batch(args, client_base=other)
                self.assertEqual(popen.call_args.args[0], args)
            with patch("client_auth.write_command", side_effect=AssertionError), \
                    patch(protected, side_effect=AssertionError):
                project_setup.generation_id(root, base, "", None, "Test")
                self.assertIn("/GetConfigGenerationID", popen.call_args.args[0])
                project_setup.export(root, base, root / "export")
                self.assertIn("/DumpConfigToFiles", popen.call_args.args[0])
        workspace_mcp.settings(area, designer_password_in_args=False)
        reopened = Workspace(Dump(area))
        self.addCleanup(reopened.close)
        for current in (direct, reopened, None):
            with workspace_scope(current), patch(protected, side_effect=ValueError("protected")), \
                    patch("client_auth.write_command", side_effect=ValueError("protected")):
                popen.reset_mock()
                with self.assertRaisesRegex(ValueError, "protected"):
                    batch()
                popen.assert_not_called()


class IbcmdInputTest(unittest.TestCase):
    def process(self):
        # ibcmd may refuse and exit before it reads the password.
        process = subprocess.Popen([sys.executable, "-c", "import os; os.write(2, b'reason')"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.enterContext(process)
        process.wait(timeout=30)
        return process

    def test_reason_of_early_exit(self):
        # The system reports the closed pipe itself: EPIPE, on Windows EINVAL.
        self.assertEqual(ibcmd_auth.communicate(self.process(), b"synthetic", 30), (b"", b"reason"))

    def test_other_write_error(self):
        with patch.object(ibcmd_auth, "write_credentials", side_effect=OSError(errno.ENOSPC, "write")):
            with self.assertRaises(OSError) as error:
                ibcmd_auth.communicate(self.process(), b"synthetic", 30)
        self.assertEqual(error.exception.errno, errno.ENOSPC)


class EncryptionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bt-login-test" / "start.txt"
        self.path.parent.mkdir()

    def refuse(self, result):
        library = Mock(**{"EncryptFileW.return_value": result})
        # The names exist only on Windows.
        with (patch.object(client_auth.ctypes, "WinDLL", return_value=library, create=True),
              patch.object(client_auth.ctypes, "get_last_error", return_value=6002, create=True),
              patch.object(client_auth.ctypes, "WinError", lambda code: OSError(f"[WinError {code}]"), create=True),
              patch.object(Path, "stat", return_value=SimpleNamespace(st_file_attributes=0x20)),
              self.assertRaises(ValueError) as caught):
            client_auth.write_command(self.path, ["DESIGNER"], b"secret-value")
        self.assertEqual(self.path.read_bytes(), b"")
        self.assertNotIn("secret-value", str(caught.exception))
        self.assertIn(f"Папка: {self.path.parent.parent}\n", str(caught.exception))
        return str(caught.exception)

    def test_reason_and_folder(self):
        self.assertIn("[WinError 6002]", self.refuse(0))
        self.path.unlink()
        self.assertIn("файл остался незашифрованным", self.refuse(1))

    @unittest.skipUnless(os.name == "nt", "EFS is a Windows feature")
    def test_windows(self):
        # The file does not exist.
        self.assertRegex(client_auth.encryption_error(self.path), r"\[WinError [1-9]")


if __name__ == "__main__":
    unittest.main()
