"""The helper on Python and the native starter work in turn on one profile and give the same answers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata
import unittest

from starter import packages

SCRIPT = Path(packages.__file__).resolve()
EXE = shutil.which(os.environ.get("BT_STARTER", ""))  # ci/starter.sh builds it.
SIDES = dict(python=[sys.executable, "-I", "-B", "-X", "utf8", SCRIPT], rust=[EXE, "--cli"])


def install(parent, kind="ide", version="1.2.3"):
    root = parent / f"better-tools-{kind}-{version}"
    app = root / packages.resources(kind)
    for file in (root / packages.executable(kind), app / "package.json",
                 app / ("out/main/ide.js" if kind == "ide" else "starter/main.cjs")):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    (root / packages.MARKER).write_text(json.dumps(dict(kind=kind, version=version, files=[])))
    return root


def link(path, target):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)


class StarterContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not EXE:
            if os.environ.get("CI"):
                raise RuntimeError("The native starter is not built: BT_STARTER")
            raise unittest.SkipTest("BT_STARTER has no path to the native starter")

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = self.root / "Профиль/one-c"
        self.home.mkdir(parents=True)
        self.file = self.home / "applications.json"
        self.parent = self.root / "Йога"
        self.parent.mkdir()

    def write(self, ide, **other):
        self.file.write_text(json.dumps(dict(directory=str(self.parent), ide=ide, **other)), "utf8")

    def call(self, side, *args, code=0, text=None):
        result = subprocess.run([*SIDES[side], *args], capture_output=True, encoding="utf8", timeout=60, input=text,
                                env={**os.environ, "ZCODE_DATA_BASE_DIR": str(self.home.parent)})
        self.assertEqual(result.returncode, code, (side, args, result.stderr))
        return json.loads(result.stdout) if not code else result.stderr

    def both(self, *args, **options):
        return [self.call(side, *args, **options) for side in SIDES]

    def assert_versions(self, *versions):
        for state in self.both("list"):
            self.assertEqual(sorted(state["ide"]), sorted(versions))

    def test_installed_and_missing(self):
        root = install(self.parent)
        starter = install(self.home, "starter", "9.0.0")
        self.write({"1.2.3": str(self.parent), "1.10.0": str(self.parent), "2.0.0": "IDE"}, starter="9.0.0")
        for state in self.both("list"):
            self.assertEqual(state, dict(
                directory=str(self.parent), ide={"1.2.3": str(root / packages.executable("ide"))}, update="9.0.0",
                starterPath=str(starter / packages.executable("starter"))))
        starter.rename(self.home / "old")
        for state in self.both("list"):
            self.assertIsNone(state["update"])
            self.assertIsNone(state["starterPath"])

    def test_damaged_installation(self):
        self.write({"1.2.3": str(self.parent)})
        root = install(self.parent)
        app = root / packages.resources("ide")
        marker = root / packages.MARKER
        self.assert_versions("1.2.3")
        for file in (root / packages.executable("ide"), app / "package.json", app / "out/main/ide.js", marker):
            content = file.read_bytes()
            file.unlink()
            self.assert_versions()
            file.write_bytes(content)
        for text in ("", "{", '{"kind": "ide"}', '{"kind": "starter", "version": "1.2.3"}',
                     '{"kind": "ide", "version": "1.2.4"}'):
            marker.write_text(text)
            self.assert_versions()

    def test_links(self):
        real = self.root / "real"
        root = install(real)
        self.write({"1.2.3": str(self.parent)})
        link(self.parent / root.name, root)
        self.assert_versions()
        link(self.root / "link", real)
        self.write({"1.2.3": str(self.root / "link")})
        self.assert_versions()
        self.write({"1.2.3": str(real)})
        self.assert_versions("1.2.3")
        app = root / packages.resources("ide")
        app.rename(self.root / "app")
        link(app, self.root / "app")
        self.assert_versions()

    @unittest.skipIf(sys.platform == "linux", "Names in Linux have one spelling")
    def test_other_spelling_is_not_a_link(self):
        install(self.parent)
        names = [self.parent.with_name("ЙОГА")]
        if os.name == "nt":
            drive, path = os.path.splitdrive(self.parent)
            names.append(Path(f"//localhost/{drive[0]}$" + path))
        else:
            names.append(self.parent.with_name(unicodedata.normalize("NFD", "Йога")))
        for name in names:
            self.write({"1.2.3": str(name)})
            self.assert_versions("1.2.3")
        if os.name == "nt":
            for state in self.both("directory", names[1]):
                self.assertEqual(state["directory"].lower(), str(names[1]).lower())
                self.assert_versions("1.2.3")

    def test_state_file(self):
        for state in self.both("list"):
            self.assertEqual(state, dict(directory=str(self.home / "IDE"), ide={}, update=None, starterPath=None))
        self.assertFalse(self.file.exists())
        install(self.parent)
        # The first versions had no key for the starter. An editor could add the mark.
        self.write({"1.2.3": str(self.parent)})
        self.file.write_bytes(b"\xef\xbb\xbf" + self.file.read_bytes())
        self.assert_versions("1.2.3")
        for text in ("", "{", '{"directory": "IDE", "ide": {'):
            self.file.write_text(text)
            for args in (["list"], ["directory", self.parent]):
                for error in self.both(*args, code=1):
                    self.assertTrue(error.strip())
                    self.assertEqual(self.file.read_text(), text)
        for text in ("{}", "[]", '{"directory": "IDE", "ide": {"../1.2.3": "IDE"}}'):
            self.file.write_text(text)
            for error in self.both("list", code=1):
                self.assertTrue(error.strip())

    def test_directory(self):
        install(self.parent)
        extra = dict(future={"Ключ": [1, None]}, starter="1.0.0")
        self.write({"1.2.3": str(self.parent)}, **extra)
        target = self.root / "Новая папка"
        target.mkdir()
        link(self.root / "link", target)
        for number, side in enumerate([*SIDES, *SIDES]):
            with self.subTest(side=side, number=number):
                folder = self.parent if number % 2 else target
                # The old file must stay whole until the new one takes its place.
                before, copy = self.file.read_bytes(), self.root / f"copy{number}"
                os.link(self.file, copy)
                state = self.call(side, "directory", self.root / "link" if folder == target else folder)
                self.assertEqual((state["directory"], list(state["ide"])), (str(folder), ["1.2.3"]))
                self.assertEqual(copy.read_bytes(), before)
                self.assertEqual(json.loads(self.file.read_bytes()),
                                 dict(directory=str(folder), ide={"1.2.3": str(self.parent)}, **extra))
                self.assertEqual([p.name for p in self.home.iterdir()], [self.file.name])
                for state in self.both("list"):
                    self.assertEqual(state["directory"], str(folder))
        before = self.file.read_bytes()
        for folder in (self.file, self.root / "missing"):
            for error in self.both("directory", folder, code=1):
                self.assertTrue(error.strip())
                self.assertEqual(self.file.read_bytes(), before)

    def test_command_line(self):
        for error in self.both("unknown", code=1):
            self.assertIn("Неизвестная команда", error)
        # The form of a proxy comes through stdin after any command.
        self.assertEqual(*self.both("list", "--stdin", text='{"session": ""}'))
        self.both("list", "--stdin", text="{", code=1)


if __name__ == "__main__":
    unittest.main()
