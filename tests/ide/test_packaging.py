"""Packages: links, runtime, application bundle, program information, search for Python. No Electron is started."""
from hashlib import sha256
from io import BytesIO
import errno
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE / "packaging"), str(BASE / "starter")]
import build
import electron
import macos
import native
import packages
import windows

POSIX = unittest.skipIf(os.name == "nt", "Windows packages have no links")
IDE = BASE / "ZCode/packages/desktop/one-c"


def link(package, name, target):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o755) << 16
    package.writestr(entry, target)


def ide(folder, version="1.2.3", links=()):
    """A minimal IDE package for this system in the folder of an offline installation."""
    file = folder / f"better-tools-ide-{version}-{packages.TARGET}.zip"
    app = packages.resources("ide")
    with ZipFile(file, "w") as package:
        package.writestr(packages.executable("ide"), b"program")
        package.writestr(app + "/out/main/ide.js", b"")
        package.writestr(app + "/package.json", json.dumps(dict(
            name="better-tools-ide", version=version, main="out/main/ide.js")))
        package.writestr("Versions/A/lib", b"library")
        for name, target in links:
            link(package, name, target)
    digest = sha256(file.read_bytes()).hexdigest()
    file.with_suffix(".zip.sha256").write_text(digest, encoding="ascii")
    return digest


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()


class Links(Folder):
    def archive(self, *links, files=()):
        archive = self.root / "test.zip"
        with ZipFile(archive, "w") as package:
            package.writestr("Versions/A/lib", b"library")
            for name, target in links:
                link(package, name, target)
            for name in files:
                package.writestr(name, b"new")
        return archive, Path(self.enterContext(TemporaryDirectory(dir=self.root)))

    def extract(self, *links, files=()):
        archive, dest = self.archive(*links, files=files)
        return dest, packages.extract(archive, dest)

    @POSIX
    def test_framework(self):
        dest, files = self.extract(("lib", "Versions/Current/lib"), ("Versions/Current", "A"))
        self.assertEqual(os.readlink(dest / "lib"), "Versions/Current/lib")
        self.assertEqual((dest / "lib").read_bytes(), b"library")
        self.assertIn("Versions/Current", files)

    def test_refused(self):
        outside = self.root / "outside"
        outside.write_bytes(b"old")
        cases = {
            "absolute": [("x", str(outside))],
            "parent": [("x", "../outside")],
            "hidden parent": [("x", "Versions/../../outside")],
            "parent inside": [("Versions/x", "../Versions/A")],
            "dot": [("x", ".")],
            "empty": [("x", "")],
            "backslash": [("x", "..\\outside")],
            "control character": [("x", "Versions\0")],
            "missing": [("x", "Versions/B")],
            "loop": [("x", "y"), ("y", "x")],
            "twice": [("x", "Versions"), ("x", "Versions/A")],
            "over a file": [("Versions/A/lib", "other")],
            "long": [("x", "a/" * 600 + "a")],
            "encoding": [("x", b"\xff\xfe")],
        }
        for name, links in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.extract(*links)
        with self.assertRaises(ValueError):
            self.extract(("x", "Versions"), files=["x/A/lib"])
        self.assertEqual(outside.read_bytes(), b"old")

    def test_windows_refuses_every_link(self):
        archive, dest = self.archive(("Versions/Current", "A"))
        with patch.object(packages.os, "name", "nt"), self.assertRaisesRegex(ValueError, "Недопустимое"):
            packages.extract(archive, dest)

    @POSIX
    def test_install_and_remove(self):
        links = [("Versions/Current", "A"), ("lib", "Versions/Current/lib")]
        digest = ide(self.root, links=links)
        store = packages.Store(self.root / "profile")
        store.install(self.root, "ide", "1.2.3", digest)
        exe = Path(store.snapshot()["ide"]["1.2.3"])
        self.assertTrue(os.access(exe, os.X_OK))
        app = packages.location(store.state["directory"], "ide", "1.2.3")
        self.assertEqual((app / "lib").read_bytes(), b"library")
        foreign = app / "foreign"
        foreign.symlink_to("Versions/A")
        with self.assertRaisesRegex(ValueError, "посторонние"):
            store.remove("1.2.3")
        foreign.rename(self.root / "foreign")
        real = Path.open

        def busy(path, mode="r", *args, **options):
            if mode == "r+b":
                raise OSError(errno.ETXTBSY, "busy")
            return real(path, mode, *args, **options)

        with patch.object(Path, "open", busy), self.assertRaisesRegex(ValueError, "Закройте"):
            store.remove("1.2.3")
        store.remove("1.2.3")
        self.assertFalse(app.exists())
        self.assertEqual(store.snapshot()["ide"], {})

    @POSIX
    def test_finder_files(self):
        for system in ("mac", "linux"):
            with self.subTest(system), patch.object(packages, "SYSTEM", system):
                root = self.root / system
                root.mkdir()
                digest = ide(root)
                store = packages.Store(root / "profile")
                store.install(root, "ide", "1.2.3", digest)
                app = packages.location(store.state["directory"], "ide", "1.2.3")
                for folder in (app, app / "Versions/A"):
                    (folder / ".DS_Store").write_bytes(b"Finder")
                if system == "mac":
                    foreign = app / "Versions/.DS_Store.txt"
                    foreign.write_bytes(b"mine")
                    with self.assertRaisesRegex(ValueError, "посторонние"):
                        store.remove("1.2.3")
                    foreign.rename(root / "mine")
                    store.remove("1.2.3")
                    self.assertFalse(app.exists())
                else:
                    with self.assertRaisesRegex(ValueError, "посторонние"):
                        store.remove("1.2.3")
                    self.assertTrue(app.exists())


class Archive(Folder):
    @POSIX
    def test_round_trip(self):
        source, dest = self.root / "source", self.root / "dest"
        (source / "Versions/A").mkdir(parents=True)
        dest.mkdir()
        program = source / "Versions/A/program"
        program.write_bytes(b"run")
        program.chmod(0o755)
        (source / "data").write_bytes(b"data")
        (source / "Versions/Current").symlink_to("A")
        archive = self.root / "test.zip"
        with ZipFile(archive, "w") as package:
            for file in sorted(source.rglob("*")):
                build.pack(package, file, file.relative_to(source))
        self.assertEqual(sorted(packages.extract(archive, dest)), ["Versions/A/program", "Versions/Current", "data"])
        self.assertTrue((dest / "Versions/Current").is_symlink())
        self.assertTrue(os.access(dest / "Versions/Current/program", os.X_OK))
        self.assertFalse(os.access(dest / "data", os.X_OK))

    def test_starter_has_no_scripts(self):
        app = self.root / "app"
        build.build_app(app, "starter", "1.2.3")
        self.assertEqual({p.relative_to(app).as_posix() for p in app.rglob("*") if p.is_file()},
                         {"package.json", "starter/main.cjs"})


class Runtime(Folder):
    def test_version_matches_the_desktop(self):
        desktop = json.loads((BASE / "ZCode/packages/desktop/package.json").read_bytes())
        self.assertEqual(desktop["devDependencies"]["electron"], electron.VERSION)

    def test_checksum_and_unknown_system(self):
        with patch.object(electron, "urlopen", return_value=BytesIO(b"changed")) as opened:
            with self.assertRaisesRegex(ValueError, "Контрольная сумма"):
                electron.download("linux-x64", self.root / "electron.zip")
            self.assertRegex(opened.call_args.args[0], r"^https://github\.com/electron/.+-linux-x64\.zip$")
            opened.reset_mock()
            with self.assertRaisesRegex(RuntimeError, "linux-arm64"):
                electron.download("linux-arm64", self.root / "electron.zip")
            opened.assert_not_called()

    def test_linux_runtime(self):
        def download(target, file):
            with ZipFile(file, "w") as package:
                for name in ("electron", "chrome-sandbox"):
                    entry = ZipInfo(name)
                    entry.external_attr = 0o755 << 16
                    package.writestr(entry, name)
                package.writestr("resources/default_app.asar", b"")
                package.writestr("locales/ru.pak", b"")

        root = self.root / "package"
        root.mkdir()
        with patch.object(electron, "download", download), patch.object(electron, "SYSTEM", "linux"), \
                patch.object(packages, "SYSTEM", "linux"):
            electron.install(root, "1.2.3")
        files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(files, {"better-tools-ide", "chrome-sandbox", "locales/ru.pak"})
        if os.name != "nt":
            self.assertTrue(os.access(root / "better-tools-ide", os.X_OK))


class Bundle(Folder):
    def application(self, path, **info):
        (path / "Contents/MacOS").mkdir(parents=True)
        (path / "Contents/MacOS" / path.stem).write_bytes(b"program")
        (path / "Contents/Info.plist").write_bytes(plistlib.dumps(dict(CFBundleName=path.stem, **info)))
        return path

    def info(self, app):
        return plistlib.loads((app / "Contents/Info.plist").read_bytes())

    def test_brand(self):
        app = self.application(self.root / "Electron.app", ElectronAsarIntegrity={}, LSMinimumSystemVersion="13.0")
        for suffix in ("", " (GPU)", " (Renderer)", " (Plugin)"):
            self.application(app / f"Contents/Frameworks/Electron Helper{suffix}.app", LSUIElement=True)
        name = "Better Tools IDE"
        app = macos.brand(app, name, "com.bettertools.ide", "1.2.3")
        self.assertEqual(app, self.root / f"{name}.app")
        info = self.info(app)
        self.assertEqual(info, dict(
            CFBundleName=name, CFBundleDisplayName=name, CFBundleExecutable=name, CFBundleIconFile=macos.ICON,
            CFBundleIdentifier="com.bettertools.ide", CFBundleVersion="1.2.3", CFBundleShortVersionString="1.2.3",
            LSMinimumSystemVersion="13.0"))
        self.assertTrue((app / "Contents/MacOS" / name).is_file())
        self.assertTrue((app / "Contents/Resources" / macos.ICON).is_file())
        helpers = sorted((app / "Contents/Frameworks").iterdir())
        self.assertEqual([p.stem for p in helpers], [name + " Helper" + s for s in (" (GPU)", " (Plugin)", " (Renderer)", "")])
        for helper in helpers:
            self.assertEqual(self.info(helper)["CFBundleExecutable"], helper.stem)
            self.assertEqual(self.info(helper)["CFBundleIdentifier"], "com.bettertools.ide.helper")
            self.assertTrue((helper / "Contents/MacOS" / helper.stem).is_file())

    def test_icon(self):
        data = macos.icns()
        self.assertEqual(struct.unpack_from(">4sI", data), (b"icns", len(data)))
        offset, sizes = 8, {}
        while offset < len(data):
            kind, length = struct.unpack_from(">4sI", data, offset)
            image = data[offset + 8:offset + length]
            self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
            sizes[kind] = struct.unpack_from(">I", image, 16)[0]
            offset += length
        self.assertEqual(sizes, {b"ic11": 32, b"ic12": 64, b"ic07": 128, b"ic08": 256, b"ic13": 256,
                                 b"ic09": 512, b"ic14": 512})


class Programs(Folder):
    def test_no_local_folders(self):
        target = self.root / "Цель сборки"
        cargo = self.root / "cargo home"
        cases = {
            "own": ({}, []),
            "plain": ({"RUSTFLAGS": "-Cdebuginfo=0  -Copt-level=1"}, ["-Cdebuginfo=0", "-Copt-level=1"]),
            "encoded": ({"RUSTFLAGS": "-Cunused", "CARGO_ENCODED_RUSTFLAGS": "-Ca=b c"}, ["-Ca=b c"]),
        }
        for name, (given, first) in cases.items():
            with self.subTest(name):
                env = dict(given, CARGO_HOME=str(cargo))
                native.set_flags(env, target, "-Clast")
                self.assertEqual(env["CARGO_ENCODED_RUSTFLAGS"].split("\x1f"), [
                    *first, f"--remap-path-prefix={cargo}=cargo", f"--remap-path-prefix={BASE}=better-tools",
                    f"--remap-path-prefix={target}=target", "-Clast"])

    def test_windows_information(self):
        file = self.root / "Папка/Better Tools IDE.exe"
        with patch.object(windows.subprocess, "run") as run:
            windows.describe(file, "1.2.3")
        (_, name, *options), = run.call_args.args
        self.assertEqual((name, run.call_args.kwargs), (file.name, dict(cwd=file.parent, check=True)))
        for text in ("CompanyName Better Tools", f"OriginalFilename {file.name}", "--set-file-version 1.2.3",
                     "--set-product-version 1.2.3"):
            self.assertIn(text, " ".join(options))


class Releases(Folder):
    """Archives of all systems lie in one release. Each starter must see only its own."""
    TARGETS = ("win-x64", "linux-x64", "mac-arm64")

    def release(self, kind, version, targets=TARGETS):
        assets = []
        for index, target in enumerate(targets):
            name = f"better-tools-{kind}-{version}-{target}.zip"
            assets += [dict(id=index, name=name, digest="sha256:" + sha256(name.encode()).hexdigest()),
                       dict(id=index + 10, name=name + ".sha256", digest="sha256:" + "0" * 64)]
        return dict(draft=False, prerelease=False, assets=assets)

    def test_each_system_sees_its_own_archives(self):
        feed = [self.release("ide", "1.0.18"), self.release("starter", "1.1.9"),
                self.release("ide", "1.0.17", ["win-x64"]), self.release("starter", "1.2.0", ["mac-arm64"])]
        expected = {
            "win-x64": {("ide", "1.0.18"), ("starter", "1.1.9"), ("ide", "1.0.17")},
            "linux-x64": {("ide", "1.0.18"), ("starter", "1.1.9")},
            "mac-arm64": {("ide", "1.0.18"), ("starter", "1.1.9"), ("starter", "1.2.0")},
        }
        self.assertIn(packages.TARGET, packages.PACKAGE.pattern)
        for index, target in enumerate(self.TARGETS):
            pattern = re.compile(packages.PACKAGE.pattern.replace(packages.TARGET, target))
            with self.subTest(target), patch.object(packages, "github", return_value=feed), \
                    patch.object(packages, "PACKAGE", pattern):
                found = packages.catalog("")
                self.assertEqual(set(found), expected[target])
                for (kind, version), (digest, origin) in found.items():
                    name = f"better-tools-{kind}-{version}-{target}.zip"
                    self.assertEqual(digest, sha256(name.encode()).hexdigest())
                    if version in ("1.0.18", "1.1.9"):
                        self.assertEqual(origin, index)


FIND = """
const { extendPath, findPython } = await import(process.argv[1]);
const env = JSON.parse(process.argv[2]);
try { console.log(JSON.stringify([findPython(env, process.argv[3]), env.PATH, env.PY_PYTHON, env.VIRTUAL_ENV])); }
catch (error) { console.log(JSON.stringify([error.message, env.PATH])); }
"""


@unittest.skipUnless(shutil.which("node"), "The search is JavaScript")
class Python(Folder):
    def find(self, path, platform="linux", **env):
        reply = subprocess.run(["node", "--input-type=module", "-e", FIND, (IDE / "python.mjs").as_uri(),
                                json.dumps(dict(env, PATH=path)), platform], capture_output=True, text=True, check=True)
        return json.loads(reply.stdout)

    def fake(self, folder, name, code):
        file = self.root / folder / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(f"#!/bin/sh\nexit {code}\n")
        file.chmod(0o755)
        return str(file)

    @POSIX
    def test_old_python_is_skipped(self):
        self.fake("system", "python3", 1)
        path = str(self.root / "system")
        self.assertIn("Python 3.11", self.find(path)[0])
        newer = self.fake("system", "python3.12", 0)
        self.assertEqual(self.find(path)[0], newer)
        first = self.fake("own", "python3", 0)
        self.assertEqual(self.find(f"{path}:{self.root / 'own'}")[0], first)
        self.assertEqual(self.find(path, ONEC_PYTHON="/chosen/python")[0], "/chosen/python")

    @POSIX
    def test_windows_launcher_chooses_a_suitable_line(self):
        path, count = str(self.root / "system"), self.root / "count"
        self.assertIn("Python 3.11", self.find(path, "win32")[0])
        file = Path(self.fake("system", "py", 0))
        self.assertEqual(self.find(path, "win32", VIRTUAL_ENV="own"), ["py", path, None, "own"])
        # An active environment is stronger than PY_PYTHON.
        file.write_text('#!/bin/sh\n[ "$PY_PYTHON$PYTHON_MANAGER_DEFAULT$VIRTUAL_ENV" = 3.123.12 ]\n')
        self.assertEqual(self.find(path, "win32", PY_PYTHON="3.9", VIRTUAL_ENV="old"), ["py", path, "3.12", None])
        # Python must not be downloaded without consent.
        file.write_text('#!/bin/sh\necho >>"$COUNT"\n[ "$PYTHON_MANAGER_AUTOMATIC_INSTALL$PYLAUNCHER_ALLOW_INSTALL" != false ]\n')
        self.assertIn("Python 3.11", self.find(path, "win32", COUNT=str(count), PYLAUNCHER_ALLOW_INSTALL="1")[0])
        self.assertEqual(count.read_text(), "\n" * 5)

    @unittest.skipUnless(os.name == "nt", "The command py exists only in Windows")
    def test_real_launcher(self):
        self.assertEqual(self.find(os.environ["PATH"], "win32")[0], "py")

    @POSIX
    def test_finder_path(self):
        python, path, *_ = self.find("/usr/bin:/bin:/usr/sbin:/sbin", "darwin")
        self.assertTrue(path.startswith("/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:"))
        self.assertNotEqual(python, "/usr/bin/python3")


if __name__ == "__main__":
    unittest.main()
