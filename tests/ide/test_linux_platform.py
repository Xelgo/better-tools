"""Exercise the Linux 1C process boundary without an installed platform or user data."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
import base_sessions
import client_auth
import ibcmd_auth
import linux_credentials
import platform1c
import platform_paths
import reader_processes
import standalone
import storage


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux integration")
class LinuxPlatform(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(storage.workspace_scope(SimpleNamespace(runtime=storage.runtime(root))))
        self.home = Path(self.enterContext(storage.temporary_directory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.root = self.home / "Тест платформы"
        self.folder = self.root / "8.5.1.1234"
        self.folder.mkdir(parents=True)
        self.enterContext(patch("platform_paths.roots", return_value=[self.root]))
        self.db = self.home / "Моя база"
        self.db.mkdir()
        (self.db / "1Cv8.1CD").touch()
        self.base = dict(name="test", kind="file", folder=str(self.db), user="Тест", version="8.5")

    def executable(self, name, source="pass"):
        path = self.folder / name
        path.write_text("#!/usr/bin/env python3\n" + source, encoding="utf8")
        path.chmod(0o700)
        return path

    def test_versions_and_clients(self):
        self.executable("1cv8")
        for version in ("8.5.1.99", "8.3.1.100", "8.3", "invalid"):
            old = self.root / version
            old.mkdir()
            (old / "1cv8").touch(mode=0o700)
        (self.root / "8.3.1.100/1cv8").chmod(0o600)
        platform = platform1c.Platform()
        self.assertEqual(list(platform.versions), ["8.5.1.1234", "8.5.1.99"])
        self.assertEqual(platform.platform_folder(self.base), self.folder)
        self.assertTrue(base_sessions.supports_termination(self.folder, {"kind": "server"}))
        self.assertEqual(platform_paths.build_number(self.folder / "bin"), self.folder.name)
        with patch("client_auth.spawn") as spawn:
            for command, expected in (("launch", "1cv8"), ("launch", "1cv8c"), ("designer", "1cv8")):
                platform.start({"base": self.base}, [], {"command": command})
                args = spawn.call_args.args[0]
                self.assertTrue(spawn.call_args.kwargs["start_new_session"])
                self.assertEqual(args[0], self.folder / expected)
                self.assertEqual(args[2:4], ["/F", str(self.db)])
                self.executable("1cv8c")

    def test_bases(self):
        ini = self.home / ".1C/1cestart/ibases.v8i"
        ini.parent.mkdir(parents=True)
        ini.write_text(f'[Локальная]\nConnect=File="{self.db}";\nVersion=8.5\n'
                       '[Сервер]\nConnect=Srvr="localhost:1541";Ref="Test";Pwd="unused";\n', encoding="utf-8-sig")
        local, server = platform1c.connections()
        self.assertEqual(local["folder"], str(self.db))
        self.assertEqual(server["ref"], "Test")
        self.assertNotIn("unused", str(server))

    def test_seekable_ibcmd_credentials(self):
        self.executable("ibcmd", r"""
import os
import sys
assert b"qa-1c-cred-9b470a" not in open("/proc/self/cmdline", "rb").read()
assert b"qa-1c-cred-9b470a" not in open("/proc/self/environ", "rb").read()
assert "memfd:" in os.readlink("/proc/self/fd/0")
sys.stdin.buffer.seek(0)
assert sys.stdin.buffer.read() == b"qa-1c-cred-9b470a\n"
print("a" * 40)
""")
        with patch("ibcmd_auth.password_bytes", return_value=b"qa-1c-cred-9b470a"):
            self.assertEqual(standalone.run(self.folder, self.base, "config", "generation-id"), "a" * 40)
        with self.assertRaises(ValueError):
            reader_processes.run_batch(["other"], capture_output=True, password=b"qa-1c-cred-9b470a")

    def test_ibcmd_english_identification_failure(self):
        self.executable("ibcmd", 'print("User identification failed")\nraise SystemExit(1)')
        with patch("ibcmd_auth.password_bytes", return_value=b"invalid"):
            with self.assertRaises(ibcmd_auth.LoginError):
                standalone.run(self.folder, self.base, "config", "generation-id")

    def test_anonymous_command(self):
        exe = self.executable("1cv8", '''
import sys, os
assert sys.argv[1] == "/@" and sys.argv[2].startswith("/proc/self/fd/")
assert len(sys.argv) == 3 and "memfd:" in os.readlink(sys.argv[2])
print(open(sys.argv[2], encoding="utf-8-sig").read())
''')
        with patch("client_auth.password_bytes", return_value=b'x"y'):
            with client_auth.spawn([exe, "DESIGNER", *platform1c.arguments(self.base)],
                                   dict(self.base, protectedPassword="test"), stdout=subprocess.PIPE) as child:
                out, _ = child.communicate(timeout=5)
                self.assertEqual(child.returncode, 0)
                self.assertIn('/P "x""y"', out.decode())
                self.assertIn(str(self.db), out.decode())

    def test_saved_password_scope(self):
        try:
            import cryptography  # noqa: F401
        except ImportError:
            self.skipTest("optional Linux password dependencies")
        secret = os.urandom(12).hex()
        with patch("linux_credentials._user_key", return_value=(os.urandom(16), os.urandom(32))):
            ibcmd_auth.set_password(self.base, secret)
            self.assertEqual(ibcmd_auth.password_bytes(self.base), secret.encode())
            for change in ({"folder": str(self.db).lower()}, {"user": "other"}):
                with self.assertRaises(ValueError):
                    ibcmd_auth.password_bytes(dict(self.base, **change))
        with patch.object(linux_credentials, "_user_key", side_effect=OSError):
            with self.assertRaisesRegex(ValueError, "Secret Service"):
                ibcmd_auth.password_bytes(self.base)
