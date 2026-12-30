"""Packages: links, runtime, application bundle, program information, search for Python. No Electron is started."""
from io import BytesIO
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
sys.path.insert(0, str(BASE / "packaging"))
import build
import electron
import ibcmd_rs
import hashlib
import macos
import native
import distribution as packages
import windows

POSIX = unittest.skipIf(os.name == "nt", "Windows packages have no links")
IDE = BASE / "ZCode/packages/desktop/one-c"


def link(package, name, target):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o755) << 16
    package.writestr(entry, target)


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

    def test_starter_has_only_legacy_entry(self):
        app = self.root / "app"
        build.build_app(app, "starter", "1.2.3")
        self.assertEqual({p.relative_to(app).as_posix() for p in app.rglob("*") if p.is_file()},
                         {"package.json", "starter/main.cjs"})
        self.assertEqual(json.loads((app / "package.json").read_bytes()),
                         dict(name="better-tools-starter", version="1.2.3", main="starter/main.cjs",
                              type="module", license="Apache-2.0"))
        self.assertEqual((app / "starter/main.cjs").read_bytes(), (BASE / "starter/native/legacy.cjs").read_bytes())

    def test_ide_accepts_profile_python(self):
        app = self.root / "app"
        reader = self.root / "reader"
        for folder in ("locale", "web/locale"):
            shutil.copytree(IDE / folder, reader / folder)
        with patch.object(build, "READER", reader), patch.object(build, "bundle"):
            build.build_app(app, "ide", "1.2.3")
        metadata = json.loads((app / "package.json").read_bytes())
        self.assertTrue(metadata["profilePython"])
        self.assertEqual(metadata["license"], "Apache-2.0")
        for name in ("locale/en.json", "web/locale/en.json"):
            self.assertEqual((app / "one-c" / name).read_bytes(), (IDE / name).read_bytes())

    def test_ide_offline_files(self):
        reader = self.root / "reader"
        app = self.root / "app"
        (reader / "locale").mkdir(parents=True)
        vs = "web/vendor/monaco-editor/min/vs/"
        keep = {"sourceGuard.mjs", "app.py", "form_types.json", "web/vendor/monaco-editor/LICENSE",
                "web/language/typescript/sample.js", "web/locale/en.json"}
        keep.update(vs + name for name in ("loader.js", "editor/editor.main.js", "base/worker/workerMain.js",
                                          "language/html/htmlWorker.js", "language/css/cssWorker.js",
                                          "nls.messages.ru.js"))
        keep.update(vs + f"basic-languages/{lang}/{lang}.js"
                    for lang in ("html", "xml", "javascript", "typescript", "css", "less", "scss"))
        drop = {"vendor.py", "python.mjs", "mcpReader.mjs", "mcp.mjs", vs + "nls.messages.de.js",
                vs + "language/typescript/tsWorker.js", vs + "language/json/jsonMode.js",
                vs + "basic-languages/rust/rust.js"}
        for name in keep | drop:
            file = reader / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("source")
        with patch.object(build, "READER", reader), patch.object(build, "bundle") as bundle:
            build.build_app(app, "ide", "1.2.3")
        packaged = app / "one-c"
        self.assertEqual({p.relative_to(packaged).as_posix() for p in packaged.rglob("*") if p.is_file()}, keep)
        self.assertIn((reader / "mcp.mjs", packaged / "mcp.mjs"), [c.args[:2] for c in bundle.call_args_list])


class FileReader(Folder):
    def test_contents_and_mode(self):
        for target, (triple, _) in ibcmd_rs.RELEASES.items():
            root = self.root / target
            name = f"ibcmd-rs-{ibcmd_rs.VERSION}-{triple}"
            exe = "ibcmd-rs.exe" if target == "win-x64" else "ibcmd-rs"
            data = BytesIO()
            with ZipFile(data, "w") as archive:
                for entry in (exe, *ibcmd_rs.NOTICES, "README.md", "unused.bin"):
                    archive.writestr(f"{name}/{entry}", entry)
            checksum = hashlib.sha256(data.getvalue()).hexdigest()
            with patch.dict(ibcmd_rs.RELEASES, {target: (triple, checksum)}), \
                    patch("ibcmd_rs.urlopen", return_value=BytesIO(data.getvalue())) as get, \
                    patch("ibcmd_rs.subprocess.run") as sign:
                ibcmd_rs.install(root, target)
            self.assertTrue(get.call_args.args[0].endswith(f"/{name}.zip"))
            binary = root / packages.resources("ide") / "one-c/native" / exe
            self.assertEqual(binary.read_bytes(), exe.encode())
            self.assertEqual({p for p in root.rglob("*") if p.is_file()},
                             {binary, *(root / "licenses/ibcmd-rs" / n for n in ibcmd_rs.NOTICES)})
            if os.name != "nt" and target != "win-x64":
                self.assertTrue(os.access(binary, os.X_OK))
            self.assertEqual(sign.call_count, 2 if target == "mac-arm64" else 0)

    def test_bad_download(self):
        with patch("ibcmd_rs.urlopen", return_value=BytesIO(b"bad")), self.assertRaisesRegex(ValueError, "ibcmd-rs"):
            ibcmd_rs.install(self.root, "win-x64")
        self.assertFalse(list(self.root.iterdir()))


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
                package.writestr("locales/de.pak", b"")

        root = self.root / "package"
        root.mkdir()
        with patch.object(electron, "download", download), patch.object(electron, "SYSTEM", "linux"), \
                patch.object(packages, "SYSTEM", "linux"):
            electron.install(root, "1.2.3")
        files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(files, {"better-tools-ide", "chrome-sandbox", "locales/ru.pak"})
        if os.name != "nt":
            self.assertTrue(os.access(root / "better-tools-ide", os.X_OK))

    def test_chromium_locales(self):
        for locale in ("ru", "en-US", "en-GB", "de", "fr", "zh-CN"):
            self.assertEqual(electron.skip_resource(f"locales/{locale}.pak"), locale not in ("ru", "en-US", "en-GB"))
        resources = "Electron.app/Contents/Frameworks/Electron Framework.framework/Versions/A/Resources/"
        for locale in ("en", "en_GB", "ru", "uk", "es_419", "pt_BR"):
            for variant in ("", "_NEUTER", "_FEMININE", "_MASCULINE"):
                path = f"{resources}{locale}{variant}.lproj/locale.pak"
                self.assertEqual(electron.skip_resource(path), locale not in ("ru", "en", "en_GB"), path)
        for name in ("resources.pak", "chrome_200_percent.pak", "LICENSE", "de.lproj/InfoPlist.strings"):
            self.assertFalse(electron.skip_resource(name), name)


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
            CFBundleLocalizations=["ru", "en"], CFBundleDevelopmentRegion="en",
            CFBundleIdentifier="com.bettertools.ide", CFBundleVersion="1.2.3", CFBundleShortVersionString="1.2.3",
            LSMinimumSystemVersion="13.0"))
        self.assertTrue((app / "Contents/MacOS" / name).is_file())
        self.assertTrue((app / "Contents/Resources" / macos.ICON).is_file())
        self.assertTrue((app / "Contents/Resources/ru.lproj/InfoPlist.strings").is_file())
        self.assertTrue((app / "Contents/Resources/en.lproj/InfoPlist.strings").is_file())
        helpers = sorted((app / "Contents/Frameworks").iterdir())
        self.assertEqual([p.stem for p in helpers], [name + " Helper" + s for s in (" (GPU)", " (Plugin)", " (Renderer)", "")])
        for helper in helpers:
            self.assertEqual(self.info(helper)["CFBundleExecutable"], helper.stem)
            self.assertEqual(self.info(helper)["CFBundleIdentifier"], "com.bettertools.ide.helper")
            self.assertTrue((helper / "Contents/MacOS" / helper.stem).is_file())

    def test_starter_deployment_target(self):
        app = self.application(self.root / "Better Tools Starter.app")
        exe = app / "Contents/MacOS" / app.stem
        with patch.object(macos, "sign"), patch.object(subprocess, "check_output") as inspect:
            for version in ("11.0", "13.2.1"):
                inspect.return_value = f"  cmd LC_BUILD_VERSION\n    minos {version}\n      sdk 15.4\n"
                native.bundle_starter(exe, "1.2.3")
                inspect.assert_called_with(["xcrun", "vtool", "-show-build", exe], text=True)
                self.assertEqual(self.info(app)["LSMinimumSystemVersion"], version)
            inspect.return_value = "sdk 15.4"
            with self.assertRaises(ValueError):
                native.bundle_starter(exe, "1.2.3")

    @unittest.skipUnless(sys.platform == "darwin" and os.getenv("BT_STARTER"), "macOS starter build")
    def test_native_deployment_target(self):
        self.assertRegex(macos.minimum_version(os.environ["BT_STARTER"]), r"^\d+\.\d+(?:\.\d+)?$")

    def test_mac_application_menu(self):
        menu = (BASE / "packaging/ide.mjs").read_text("utf8").split('label: tr("Файл")')[0]
        for role, label in (("about", "О программе"), ("hide", "Скрыть"), ("quit", "Завершить")):
            self.assertIn(f'label: tr("{label} {{name}}", {{ name }}), role: "{role}"', menu)
        for role in ("services", "hideOthers", "unhide"):
            self.assertRegex(menu, rf'label: tr\("[А-Я][^"]+"\), role: "{role}"')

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
    def test_each_system_sees_its_own_archives(self):
        targets = ("win-x64", "linux-x64", "mac-arm64")
        for target in targets:
            pattern = re.compile(packages.PACKAGE.pattern.replace(packages.TARGET, target))
            for system in targets:
                name = f"better-tools-ide-1.0.18-{system}.zip"
                self.assertEqual(bool(pattern.fullmatch(name)), system == target)
                self.assertIsNone(pattern.fullmatch(name + ".sha256"))


START_IDE = """
import { registerHooks } from "node:module";
const [, entry, input, folder] = process.argv;
const result = { messages: [] };
const noop = () => {};
const app = {
  isPackaged: true, setName: noop, setAppUserModelId: noop, setPath: noop, on: noop, quit: noop,
  commandLine: { getSwitchValue: () => "ru", removeSwitch: noop, appendSwitch: noop },
  getPath: () => folder, getAppPath: () => folder, whenReady: () => Promise.resolve(),
  requestSingleInstanceLock: target => { result.root = target.root; return false; },
};
globalThis.desktop = {
  app, BrowserWindow: {}, Menu: {}, dialog: { showErrorBox: (_, text) => result.messages.push(text) },
  workspaceBrand: {}, tr: text => text, prepareLanguage: noop, chooseWorkspaceFolder: () => folder,
  isOneCWindow: noop, oneCDebugMenu: noop, oneCPanelsMenu: noop, oneCToolbarMenu: noop, showOneCWindow: noop,
};
registerHooks({ resolve(name, context, next) {
  if (name === "electron" || name.endsWith("/oneC/index.ts")) {
    const source = "export const {" + Object.keys(desktop) + "} = globalThis.desktop";
    return { shortCircuit: true, url: "data:text/javascript," + encodeURIComponent(source) };
  }
  return next(name, context);
}});
delete process.env.ZCODE_1C_ROOT;
process.argv = [process.execPath, input];
await import(entry);
process.on("beforeExit", () => console.log(JSON.stringify(result)));
"""


class DesktopStartup(Folder):
    def test_bad_file_url_offers_folder(self):
        reply = subprocess.run(["node", "--input-type=module", "-e", START_IDE, (BASE / "packaging/ide.mjs").as_uri(),
                                "file:///%zz", self.root], capture_output=True, encoding="utf8", check=True)
        result = json.loads(reply.stdout)
        self.assertEqual(result["messages"], ["Неверный адрес файла."])
        self.assertEqual(Path(result["root"]), self.root)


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
    def test_mcp_default_profile(self):
        name = "3.14.11-20261215-abc123"
        folder = self.root / "BetterTools/one-c/tools/python" / f"linux-{packages.ARCH}"
        (folder / name / "python/bin").mkdir(parents=True)
        python = self.fake(folder / name / "python/bin", "python3", 0)
        (folder / "current").write_text(name)
        self.assertEqual(self.find("", XDG_CONFIG_HOME=str(self.root))[0], python)
        self.assertIn("Python 3.11", self.find("", XDG_CONFIG_HOME=str(self.root),
                                               ZCODE_DATA_BASE_DIR=str(self.root / "other"))[0])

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
        self.assertEqual(self.find(path, "win32", VIRTUAL_ENV="own"), [str(file), path, None, "own"])
        # An active environment is stronger than PY_PYTHON.
        file.write_text('#!/bin/sh\n[ "$PY_PYTHON$PYTHON_MANAGER_DEFAULT$VIRTUAL_ENV" = 3.123.12 ]\n')
        self.assertEqual(self.find(path, "win32", PY_PYTHON="3.9", VIRTUAL_ENV="old"), [str(file), path, "3.12", None])
        # Python must not be downloaded without consent.
        file.write_text('#!/bin/sh\necho >>"$COUNT"\n[ "$PYTHON_MANAGER_AUTOMATIC_INSTALL$PYLAUNCHER_ALLOW_INSTALL" != false ]\n')
        self.assertIn("Python 3.11", self.find(path, "win32", COUNT=str(count), PYLAUNCHER_ALLOW_INSTALL="1")[0])
        self.assertEqual(count.read_text(), "\n" * 5)

    @unittest.skipUnless(os.name == "nt", "The command py exists only in Windows")
    def test_real_launcher(self):
        self.assertEqual(Path(self.find(os.environ["PATH"], "win32")[0]), Path(shutil.which("py.exe")))

    @POSIX
    def test_finder_path(self):
        python, path, *_ = self.find("/usr/bin:/bin:/usr/sbin:/sbin", "darwin")
        self.assertTrue(path.startswith("/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:"))
        self.assertNotEqual(python, "/usr/bin/python3")


if __name__ == "__main__":
    unittest.main()
