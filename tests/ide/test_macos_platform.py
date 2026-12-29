"""Check where 1C keeps its files on macOS. Neither 1C nor a Mac is needed."""
import json
import os
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import client_auth
import ibcmd_auth
import platform_paths
import proxy  # urllib must select the host implementation before the platform override.


class MacPlatform(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "platform", "darwin"))
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_keychain_binding(self):
        items = {}

        def security(*args, **options):
            if args == ("-i",):
                line = options["input"].split()
                items[line[line.index("-a") + 1]] = line[-1]
            elif args[0] == "delete-generic-password":
                items.pop(args[2])
            return subprocess.CompletedProcess(args, 0, items.get(args[2], "") if len(args) > 2 else "")

        with patch.object(proxy, "security", side_effect=security):
            base = dict(kind="file", folder=str(self.home), user="User")
            password = 'test "user"'
            ibcmd_auth.set_password(base, password)
            self.assertEqual(ibcmd_auth.password_bytes(base), password.encode())
            self.assertFalse(items)
            state = dict(apps=[dict(base=base)])
            with self.assertRaises(OSError), ibcmd_auth.saving_passwords(state):
                raise OSError
            self.assertFalse(items)
            with ibcmd_auth.saving_passwords(state):
                saved = json.loads(json.dumps(base))
            self.assertNotIn(password, str(saved))
            self.assertEqual(ibcmd_auth.password_bytes(saved), password.encode())
            with self.assertRaises(ValueError):
                ibcmd_auth.password_bytes(dict(saved, user="Other"))
            with ibcmd_auth.saving_passwords(dict(apps=[dict(base=saved)]), state):
                pass
            self.assertEqual(len(items), 1)
            with ibcmd_auth.saving_passwords(dict(apps=[]), state):
                self.assertEqual(len(items), 1)
            self.assertFalse(items)

    def test_client_parameters(self):
        def launch(args, **options):
            self.assertEqual(args[1:], ["/@", "/dev/fd/" + str(options["pass_fds"][0])])
            return os.dup(options["pass_fds"][0])

        args = [platform_paths.program("1cv8"), "DESIGNER", "/N", "user"]
        base = dict(protectedPassword="fixture")
        with patch.object(client_auth, "password_bytes", return_value=b'test"123'), \
                patch.object(client_auth, "designer_password_in_args", return_value=True), \
                patch("subprocess.Popen") as start:
            client_auth.spawn(args, base, batch=True)
            self.assertEqual(start.call_args.args[0], [*args, "/WA-", "/P", 'test"123'])
            start.side_effect = launch
            descriptor = client_auth.spawn(args, base)
        with os.fdopen(descriptor, "rb") as stream:
            self.assertIn('/P "test""123"', stream.read().decode("utf-8-sig"))

    def test_bases_file(self):
        with patch.object(Path, "home", return_value=self.home):
            self.assertEqual(platform_paths.bases_file(), self.home / ".1C/1cestart/ibases.v8i")

    @unittest.skipIf(os.name == "nt", "POSIX paths")
    def test_root(self):
        with patch.dict(os.environ, BETTERTOOLS_1C_ROOT=""):
            self.assertEqual([root.as_posix() for root in platform_paths.roots()], ["/opt/1cv8"])


if __name__ == "__main__":
    unittest.main()
