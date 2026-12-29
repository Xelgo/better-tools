"""The native starter reads and updates an isolated profile across launches."""
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unicodedata
import unittest
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "packaging"))
import distribution as packages

MARKER = ".better-tools-install.json"
EXE = shutil.which(os.environ.get("BT_STARTER", ""))  # ci/starter.sh builds it.


def install(parent, kind="ide", version="1.2.3"):
    root = parent / f"better-tools-{kind}-{version}"
    app = root / packages.resources(kind)
    for file in (root / packages.executable(kind), app / "package.json",
                 app / ("out/main/ide.js" if kind == "ide" else "starter/main.cjs")):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    (root / MARKER).write_text(json.dumps(dict(kind=kind, version=version, files=[])))
    return root


def link(path, target):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)


def other_disk(folder):
    """Another disk where the runner has one: tmpfs on Linux, the work drive on Windows."""
    places = [Path(p) for p in ("/dev/shm", os.environ.get("RUNNER_TEMP", "")) if p and Path(p).is_dir()]
    return next((p for p in places if p.stat().st_dev != folder.stat().st_dev), folder)


def share(folder):
    """Everybody may change what appears here, as in a folder that other users of a Windows computer can open."""
    subprocess.run(["icacls", folder, "/grant", "*S-1-1-0:(OI)(CI)M"], check=True, capture_output=True)
    assert shared(folder)


def shared(file):
    with TemporaryDirectory() as temp:
        rights = Path(temp) / "rights"
        subprocess.run(["icacls", file, "/save", rights], check=True, capture_output=True)
        return ";;;WD)" in rights.read_text("utf-16-le")


def program(file, code):
    """A fake program. In Windows it is an exe built like the commands of pip: a stub, a shebang and a ZIP."""
    file.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import pip
        archive = BytesIO()
        with ZipFile(archive, "w") as package:
            package.writestr("__main__.py", code)
        stub = Path(pip.__file__).with_name("_vendor") / "distlib/t64.exe"
        file.write_bytes(stub.read_bytes() + f'#!"{sys.executable}"\r\n'.encode() + archive.getvalue())
    else:
        file.write_text(f"#!{sys.executable}\n{code}", "utf8")
        file.chmod(0o755)
    return file


def fake_python(file, version):
    """Runs the code of the check as if this file were Python of this version."""
    return program(file, f"import sys\nassert sys.argv[1] == '-I'\nsys.version_info = {version}\n"
                         f"sys.executable = {str(file)!r}\nexec(sys.argv[sys.argv.index('-c') + 1])\n")


def old_launcher(file, *versions, default=""):
    """`py` of Python 3.9: without PY_PYTHON and py.ini it takes the greatest version and compares versions as text."""
    file.parent.mkdir(exist_ok=True)
    file.with_suffix(".json").write_text(json.dumps(dict(default=default, installed=[*versions])))
    return program(file, f"""import json, os, sys
state = json.load(open({str(file.with_suffix(".json"))!r}))
installed = {{version.rpartition(".")[0]: version for version in state["installed"]}}
line = os.environ.get("PY_PYTHON") or state["default"] or max(installed)
if line not in installed: sys.exit(103)
sys.version_info = tuple(map(int, installed[line].split(".")))
sys.executable = {str(file)!r} + "-" + line
exec(sys.argv[sys.argv.index("-c") + 1])
""")


class Native(unittest.TestCase):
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
        (self.home / "starter-language.json").write_text('{"language":"ru"}', "utf8")
        self.file = self.home / "applications.json"
        self.parent = self.root / "Йога"
        self.parent.mkdir()

    def write(self, ide, **other):
        self.file.write_text(json.dumps(dict(directory=str(self.parent), ide=ide, **other)), "utf8")

    @contextmanager
    def starter_is_open(self):
        with (self.home / "starter.lock").open("a+b") as file:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def call(self, *args, code=0, text=None, command=None):
        command = command or [EXE, "--cli"]
        result = subprocess.run([*command, *args], capture_output=True, encoding="utf8", timeout=180, input=text,
                                env={**os.environ, "ZCODE_DATA_BASE_DIR": str(self.home.parent)})
        self.assertEqual(result.returncode, code, (args, result.stderr))
        return json.loads(result.stdout) if not code else result.stderr


class StarterContract(Native):
    def assert_versions(self, *versions):
        state = self.call("list")
        self.assertEqual(sorted(state["ide"]), sorted(versions))

    def test_installed_and_missing(self):
        root = install(self.parent)
        starter = install(self.home, "starter", "9.0.0")
        self.write({"1.2.3": str(self.parent), "1.10.0": str(self.parent), "2.0.0": "IDE"}, starter="9.0.0")
        state = self.call("list")
        self.assertEqual(state, dict(
            directory=str(self.parent), ide={"1.2.3": str(root / packages.executable("ide"))}, update="9.0.0",
            starterPath=str(starter / packages.executable("starter"))))
        stub = starter / packages.resources("starter") / "starter/main.cjs"
        stub.rename(self.home / "stub")
        self.assertIsNone(self.call("list")["starterPath"])
        (self.home / "stub").rename(stub)
        starter.rename(self.home / "old")
        state = self.call("list")
        self.assertIsNone(state["update"])
        self.assertIsNone(state["starterPath"])

    def test_damaged_installation(self):
        self.write({"1.2.3": str(self.parent)})
        root = install(self.parent)
        app = root / packages.resources("ide")
        marker = root / MARKER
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
            state = self.call("directory", names[1])
            self.assertEqual(state["directory"].lower(), str(names[1]).lower())
            self.assert_versions("1.2.3")

    def test_state_file(self):
        state = self.call("list")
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
                error = self.call(*args, code=1)
                self.assertTrue(error.strip())
                self.assertEqual(self.file.read_text(), text)
        for text in ("{}", "[]", '{"directory": "IDE", "ide": {"../1.2.3": "IDE"}}'):
            self.file.write_text(text)
            self.assertTrue(self.call("list", code=1).strip())

    def test_directory(self):
        install(self.parent)
        extra = dict(future={"Ключ": [1, None]}, starter="1.0.0")
        self.write({"1.2.3": str(self.parent)}, **extra)
        target = self.root / "Новая папка"
        target.mkdir()
        link(self.root / "link", target)
        for number in range(4):
            with self.subTest(number=number):
                folder = self.parent if number % 2 else target
                # The old file must stay whole until the new one takes its place.
                before, copy = self.file.read_bytes(), self.root / f"copy{number}"
                os.link(self.file, copy)
                state = self.call("directory", self.root / "link" if folder == target else folder)
                self.assertEqual((state["directory"], list(state["ide"])), (str(folder), ["1.2.3"]))
                self.assertEqual(copy.read_bytes(), before)
                self.assertEqual(json.loads(self.file.read_bytes()),
                                 dict(directory=str(folder), ide={"1.2.3": str(self.parent)}, **extra))
                self.assertCountEqual([p.name for p in self.home.iterdir() if p.suffix != ".lock"],
                                      [self.file.name, "starter-language.json"])
                state = self.call("list")
                self.assertEqual(state["directory"], str(folder))
        before = self.file.read_bytes()
        for folder in (self.file, self.root / "missing"):
            error = self.call("directory", folder, code=1)
            self.assertTrue(error.strip())
            self.assertEqual(self.file.read_bytes(), before)

    def test_command_line(self):
        error = self.call("unknown", code=1)
        self.assertIn("Неизвестная команда", error)
        # The form of a proxy comes through stdin after any command.
        self.assertEqual(self.call("list"), self.call("list", "--stdin", text='{"session": ""}'))
        self.call("list", "--stdin", text="{", code=1)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Elsewhere a message box would wait for a click")
    def test_window_without_a_profile(self):
        taken = self.root / "Занято"
        taken.write_text("", "utf8")
        env = {name: value for name, value in os.environ.items() if name not in ("DISPLAY", "WAYLAND_DISPLAY")}
        result = subprocess.run([EXE], capture_output=True, encoding="utf8", timeout=60,
                                env=dict(env, ZCODE_DATA_BASE_DIR=str(taken)))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(str(taken / "one-c"), result.stderr)


class PythonForIde(Native):
    NAME = "py.exe" if os.name == "nt" else "python3"

    def setUp(self):
        super().setUp()
        self.folder = self.root / "Мой Python 3"
        self.folder.mkdir()
        self.file = self.folder / self.NAME

    def run_starter(self, *args, path=None, **env):
        clean = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PY", "ONEC_"))}
        return subprocess.run([EXE, "--cli", *args], capture_output=True, encoding="utf8", timeout=180, env={
            **clean, "ZCODE_DATA_BASE_DIR": str(self.home.parent), "PATH": str(path or self.folder),
            "BT_TEST_PYTHON": "9.9.9 1 -", "BT_TEST_PYTHON_DIRS": "", **env})

    def python(self, **options):
        result = self.run_starter("python", self.parent, **options)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_error(self, status, advice, **options):
        state = self.python(**options)
        self.assertEqual(state["state"], "error")
        self.assertIn(status, state["status"])
        self.assertIn(advice, state["note"])

    def assert_ide(self, file):
        """one-c/python.mjs gives the same answer. In macOS it also finds python3 of the machine."""
        if sys.platform == "darwin" and file != self.file:
            return
        code = """import(process.argv[1]).then(m => {
  const env = { PATH: process.argv[2], ZCODE_DATA_BASE_DIR: process.argv[3] };
  const show = "import sys; sys.stdout.buffer.write(sys.executable.encode())";
  require("child_process").spawnSync(m.findPython(env), ["-I", "-c", show], { env, stdio: "inherit" });
})"""
        script = BASE / "ZCode/packages/desktop/one-c/python.mjs"
        result = subprocess.run([shutil.which("node"), "-e", code, script.as_uri(), self.folder, self.home.parent],
                                capture_output=True, encoding="utf8", timeout=180)
        self.assertEqual(result.stdout, str(file or ""), result.stderr)

    def test_real(self):
        # On a busy machine of CI the first start of a real Python can exceed the limit of the starter.
        for _ in range(3):
            state = self.python(path=os.environ["PATH"])
            if "не ответил" not in state["status"]:
                break
        self.assertEqual(state["state"], "installed", state)
        version = subprocess.run([state["note"], "-V"], capture_output=True, encoding="utf8", timeout=180).stdout
        self.assertEqual(version.split()[1], state["status"])

    @unittest.skipUnless(sys.platform == "darwin", "Finder PATH")
    def test_short_path(self):
        brew = self.root / "Homebrew" / "bin"
        python = fake_python(brew / "python3", (3, 14, 2))
        state = self.python(path="/usr/bin:/bin:/usr/sbin:/sbin", BT_TEST_PYTHON_DIRS=str(brew))
        self.assertEqual(state["note"], str(python))
        fake_python(self.file, (3, 12, 1))
        self.assertEqual(self.python(BT_TEST_PYTHON_DIRS=str(brew))["note"], str(self.file))

    def test_suitable(self):
        fake_python(self.file, (3, 11, 0))
        self.assertEqual(self.python(), dict(state="installed", status="3.11.0", note=str(self.file)))
        self.assert_ide(self.file)

    @unittest.skipUnless(os.name == "nt", "Windows without py")
    def test_without_launcher(self):
        alias = fake_python(self.folder / "WindowsApps/python.exe", (3, 12, 1))
        self.assertEqual(self.python(path=alias.parent)["state"], "error")
        python = fake_python(self.folder / "python.exe", (3, 12, 1))
        self.assertEqual(self.python()["note"], str(python))
        self.assert_ide(python)

    def profile_python(self):
        folder = self.home / "tools/python" / packages.TARGET
        name = "3.14.11-20261215-abc123"
        program = "python/python.exe" if os.name == "nt" else "python/bin/python3"
        python = fake_python(folder / name / program, (3, 14, 11))
        current = folder / "current"
        current.write_text(name)
        return python, current, folder, name

    def test_profile(self):
        python, current, folder, name = self.profile_python()
        self.assertEqual(self.python()["note"], str(python))
        self.assert_ide(python)
        fake_python(self.file, (3, 11, 0))
        self.assertEqual(self.python()["note"], str(self.file))
        self.assert_ide(self.file)
        self.file.unlink()
        current.write_text("../" + folder.name + "/" + name)
        self.assertEqual(self.python()["state"], "error")
        self.assert_ide(None)
        current.write_text(name)
        outside = self.root / "outside"
        (folder / name).rename(outside)
        link(folder / name, outside)
        self.assertEqual(self.python()["state"], "error")
        self.assert_ide(None)

    def test_missing(self):
        self.assert_error("Не найден Python 3.11", "без прав администратора")
        self.assert_ide(None)

    def test_old(self):
        fake_python(self.file, (3, 10, 12))
        self.assert_error("Найден Python 3.10.12, нужен 3.11", "без прав администратора")
        self.assert_ide(None)
        if os.name != "nt":
            file = fake_python(self.folder / "python3.12", (3, 12, 1))
            self.assertEqual(self.python()["note"], str(file))
            self.assert_ide(file)

    def test_python2_in_path(self):
        # Python 2.7 exits before running the probe because it does not understand -I.
        file = self.folder / ("python.exe" if os.name == "nt" else "python3")
        program(file, "import sys\nif '-I' in sys.argv: sys.exit(2)\nprint('Python 2.7.18')")
        self.assertIn("install", self.python())
        if os.name != "nt":
            self.assertNotIn("install", self.python(ONEC_PYTHON=str(file)))
        python, *_ = self.profile_python()
        self.assertEqual(self.python()["note"], str(python))

    def test_incompatible_python(self):
        file = self.folder / ("python.exe" if os.name == "nt" else "python3")
        for change in ("sys.maxsize = 2**31 - 1",
                       "sysconfig.get_platform = lambda: 'other'\nos.uname = lambda: type('U', (), dict(machine='other'))"):
            with self.subTest(change):
                program(file, f"import os, sys, sysconfig\n{change}\nexec(sys.argv[-1])")
                self.assert_error("Архитектура Python", "без прав администратора")
                self.assert_ide(None)

    @unittest.skipUnless(os.name == "nt", "The command py exists only in Windows")
    def test_old_launcher(self):
        old_launcher(self.file, "3.9.13")
        self.assert_error("Найден Python 3.9.13", "без прав администратора")
        self.assertIn("install", self.python())
        self.assert_ide(None)
        for default in ("", "3.9", "3.8"):
            with self.subTest(default):
                old_launcher(self.file, "3.9.13", "3.12.1", default=default)
                self.assertEqual(self.python(), dict(state="installed", status="3.12.1", note=f"{self.file}-3.12"))
                self.assert_ide(f"{self.file}-3.12")
        self.assertEqual(self.python(PY_PYTHON="3.9", VIRTUAL_ENV="old")["status"], "3.12.1")
        # The own choice of `py` comes first when it is suitable.
        old_launcher(self.file, "3.11.1", "3.12.1", default="3.11")
        self.assertEqual(self.python()["status"], "3.11.1")
        self.assert_ide(f"{self.file}-3.11")

    def test_module_is_missing(self):
        code = "import importlib.util, sys\nreal = importlib.util.find_spec\n" \
               "importlib.util.find_spec = lambda name: None if name in {} else real(name)\n" \
               "sys.version_info = {}\nexec(sys.argv[sys.argv.index('-c') + 1])"
        lost = ("_sqlite3", "_tkinter")
        program(self.file, code.format(lost, (3, 12, 1)))
        self.assert_error("В Python 3.12.1 не хватает модулей: sqlite3.", "без прав администратора")
        self.assert_ide(None)
        self.assertIn("install", self.python())
        if os.name != "nt":
            file = fake_python(self.folder / "python3.13", (3, 13, 1))
            self.assertEqual(self.python()["note"], str(file))
            self.assert_ide(file)
        # Tkinter shows only one dialog, and the IDE works without it.
        program(self.file, code.format(("_tkinter",), (3, 12, 1)))
        self.assertEqual(self.python()["status"], "3.12.1")

    def test_hanging(self):
        program(self.file, "import time\ntime.sleep(50)")
        begin = time.monotonic()
        self.assert_error("не ответил за 15 секунд", str(self.file))
        self.assertLess(time.monotonic() - begin, 30)

    def test_broken_output(self):
        for code in ("print('?')", "print('3.12.1')", "print('3.x.1')\nprint('python')", "raise SystemExit(1)",
                     "print('3.12.1')\nprint('python')\nraise SystemExit(1)"):
            with self.subTest(code):
                program(self.file, code)
                self.assert_error("не запускается", str(self.file))

    def test_working_folder(self):
        # Like pyenv: the version depends on the current folder.
        program(self.file, "import os, sys\nif not os.path.exists('.python-version'): sys.exit(127)\n"
                           "exec(sys.argv[-1])")
        self.assert_error("не запускается", str(self.file))
        (self.parent / ".python-version").touch()
        self.assertEqual(self.python()["state"], "installed")

    @unittest.skipUnless(os.name == "nt", "The command py exists only in Windows")
    def test_py_without_python(self):
        for code in (103, 112, 0xA0000004 - 2 ** 32, 0xA0000005 - 2 ** 32, 0xA0000006 - 2 ** 32):
            with self.subTest(code):
                # The install manager downloads Python unless this variable forbids it.
                program(self.file, f"import os, sys\nif os.environ.get('PYTHON_MANAGER_AUTOMATIC_INSTALL') != 'false' or "
                                   f"'PYLAUNCHER_ALLOW_INSTALL' in os.environ: sys.exit(1)\nsys.exit({code})")
                self.assert_error("Команда py есть", "без прав администратора", PYLAUNCHER_ALLOW_INSTALL="1")

    def test_empty_python_directory(self):
        self.assertIn("Укажите папку IDE", self.call("python", "", code=1))

    def test_chosen_by_variable(self):
        fake_python(self.file, (3, 12, 1))
        other = fake_python(self.root / "other" / self.NAME, (3, 10, 1))
        if os.name == "nt":  # The IDE does not read it there.
            self.assertEqual(self.python(ONEC_PYTHON=str(other))["status"], "3.12.1")
        else:
            self.assert_error("3.10.1", "ONEC_PYTHON", ONEC_PYTHON=str(other))
            self.assertNotIn("install", self.python(ONEC_PYTHON=str(other)))
            fake_python(other, (3, 13, 1))
            self.assertEqual(self.python(ONEC_PYTHON=str(other))["note"], str(other))

    def launch_profile(self):
        root = install(self.parent)
        (self.home / "applications.json").write_text(
            json.dumps(dict(directory=str(self.parent), ide={"1.2.3": str(self.parent)})), "utf8")
        exe = root / packages.executable("ide")
        program(exe, """
import os
from pathlib import Path
with (Path(os.environ["ZCODE_1C_ROOT"]) / "started").open("ab") as mark:
    mark.write(b"+")
""")
        fake_python(self.file, (3, 12, 1))
        env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.home.parent), PATH=str(self.folder))
        return exe, env, self.home / "starter-request.json"

    def test_request_from_old_shortcut(self):
        exe, env, inbox = self.launch_profile()
        first, second = self.root / "Один", self.root / "Два"
        first.mkdir()
        second.mkdir()
        # 1.1.14 has already exited. Nobody else can take this request.
        inbox.write_text(json.dumps(str(second)), "utf8")
        env["ZCODE_1C_ROOT"] = str(first)
        subprocess.run([EXE, "--after-update"], env=env, check=True, timeout=60)
        self.assertFalse(inbox.exists())
        self.assert_started(exe, second / "started", "+")
        self.assertEqual((first / "started").read_bytes(), b"+")

    def test_three_launches(self):
        exe, env, inbox = self.launch_profile()
        areas = [self.root / name for name in ("Один", "Два", "Три")]
        children = []

        def checkpoint(ready):
            deadline = time.monotonic() + 60
            while not ready():
                self.assertTrue(all(child.poll() is None for child in children))
                self.assertLess(time.monotonic(), deadline, list(self.home.iterdir()))
                time.sleep(.02)

        # Hold the window lock until one request is posted and two are waiting to publish.
        with self.starter_is_open():
            for i, area in enumerate(areas):
                area.mkdir()
                child = self.enterContext(subprocess.Popen(
                    [EXE, "--after-update"] if not i else [EXE, area],
                    env=dict(env, ZCODE_1C_ROOT=str(area)) if not i else env))
                self.addCleanup(child.terminate)
                children.append(child)
                checkpoint(lambda: inbox.exists() and len(list(self.home.glob("starter-request-*"))) == i)
                self.assertEqual(json.loads(inbox.read_bytes()), str(areas[0]))
            self.assertTrue(all(child.poll() is None for child in children))
        for child in children:
            self.assertEqual(child.wait(timeout=60), 0)
        self.assertFalse(inbox.exists())
        self.assertEqual(list(self.home.glob("starter-request-*")), [])
        self.assert_started(exe, areas[-1] / "started", "+")
        for area in areas:
            self.assertEqual((area / "started").read_bytes(), b"+")

    def test_profile_launch(self):
        root = install(self.parent)
        exe, mark = root / packages.executable("ide"), self.root / "started"
        program(exe, f"import os\nopen({str(mark)!r}, 'wb').write(os.environ.get('ONEC_PYTHON', '').encode())")
        (self.home / "applications.json").write_text(
            json.dumps(dict(directory=str(self.parent), ide={"1.2.3": str(self.parent)})), "utf8")
        python, *_ = self.profile_python()
        if os.name == "nt":
            for source in ("profile", "path"):
                with self.subTest(source):
                    if source == "path":
                        fake_python(self.folder / "python.exe", (3, 11, 0))
                    result = self.run_starter("open", self.root)
                    self.assertIn("Обновите IDE", result.stderr)
                    self.assertFalse(mark.exists())
            (root / packages.resources("ide") / "package.json").write_text('{"profilePython": true}')
        result = self.run_starter("launch", self.root, path=self.parent)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_started(exe, mark, "" if os.name == "nt" else str(python))

    def test_launch(self):
        root = install(self.parent)
        exe, mark = root / packages.executable("ide"), self.root / "started"
        program(exe, f"import os\nopen({str(mark)!r}, 'w').write(os.environ.get('PY_PYTHON', ''))")
        (self.home / "applications.json").write_text(
            json.dumps(dict(directory=str(self.parent), ide={"1.2.3": str(self.parent)})), "utf8")
        project = self.root / "Проект"
        project.mkdir()
        result = self.run_starter("launch", project)
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stderr, "^Не найден Python 3.11 или новее.\n.")
        fake_python(self.file, (3, 10, 1))
        self.assertIn("Найден Python 3.10.1", self.run_starter("launch", project).stderr)
        self.assertFalse(mark.exists())
        self.assertFalse((self.home / "launcher.json").exists())
        # The window offers the installation instead of the error, also when the starter is opened with a path.
        result = self.run_starter("open", project)
        state = json.loads(result.stdout)
        self.assertEqual(state["offer"]["status"], "Найден Python 3.10.1, нужен 3.11 или новее.")
        self.assertEqual(state["offer"]["install"], dict(version="9.9.9", size=1))
        self.assertEqual([state["selected"]], [row["path"] for row in state["entries"]])
        self.assertTrue((self.home / "launcher.json").exists())
        program(self.file, "raise SystemExit(1)")
        offer = json.loads(self.run_starter("open", project).stdout)["offer"]
        self.assertIn("не запускается", offer["status"])
        self.assertIn("install", offer)
        if os.name == "nt":
            old_launcher(self.file, "3.9.13", "3.14.1")
        else:
            fake_python(self.file, (3, 11, 0))
        self.assertFalse(mark.exists())
        result = self.run_starter("launch", project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_started(exe, mark, "3.14" if os.name == "nt" else "")

    def assert_started(self, exe, mark, expected):
        end = time.monotonic() + 30
        while True:  # Windows does not delete a running program.
            try:
                self.assertEqual(mark.read_text("utf8"), expected)
                exe.unlink()
                break
            except (AssertionError, FileNotFoundError, PermissionError):
                if time.monotonic() > end:
                    raise
                time.sleep(.1)


if __name__ == "__main__":
    unittest.main()
