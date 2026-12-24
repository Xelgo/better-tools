"""Packages in a folder: packages.py and the native starter refuse the same archives, and each one removes
what the other has installed."""
from contextlib import contextmanager
from hashlib import sha256
import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
import unittest
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from starter import packages
import test_starter_contract as contract
from test_starter_contract import SIDES, link

EXE = packages.executable("ide")
APP = packages.resources("ide")
MAIN = "out/main/ide.js"
METADATA = json.dumps(dict(name="better-tools-ide", version="1.2.3", main=MAIN))
CONTENT = {EXE: b"program", f"{APP}/package.json": METADATA, f"{APP}/{MAIN}": b"", f"{APP}/one-c/app.py": b"code"}
LINK = stat.S_IFLNK | 0o755


def add(package, name, data=b"data", mode=0o644):
    entry = ZipInfo()
    entry.filename = name  # The constructor would change "\\" and "\0".
    entry.create_system = 3
    entry.external_attr = mode << 16
    entry.compress_type = ZIP_DEFLATED
    package.writestr(entry, data)
    return entry


class StarterInstall(contract.Native):
    write = contract.StarterContract.write
    call = contract.StarterContract.call
    both = contract.StarterContract.both

    def setUp(self):
        super().setUp()
        self.feed = self.root / "Пакеты"
        self.feed.mkdir()
        self.target = self.parent / "better-tools-ide-1.2.3"
        self.write({}, future=[1])

    def pack(self, extra=(), change=None, kind="ide", **content):
        """An archive with its checksum. `extra` holds arguments of add(), `change` edits the central directory."""
        file = self.feed / f"better-tools-{kind}-1.2.3-{packages.TARGET}.zip"
        with ZipFile(file, "w") as package:
            for name, data in {**CONTENT, **content}.items():
                if data is not None:
                    add(package, name, data)
            for args in extra:
                add(package, *args)
            if change:
                change(package.infolist()[-1])
        return self.sign(file)

    def sign(self, file):
        digest = sha256(file.read_bytes()).hexdigest()
        file.with_suffix(".zip.sha256").write_text(f"{digest} *{file.name}\n", "ascii")
        return digest

    def install(self, side, digest, code=0, kind="ide", version="1.2.3"):
        return self.call(side, "install", self.feed, kind, version, digest, code=code)

    def assert_refused(self, text, digest, sides=SIDES, **options):
        before = self.file.read_bytes()
        content = sorted(self.parent.rglob("*"))
        for side in sides:
            with self.subTest(side=side):
                error = self.install(side, digest, code=1, **options)
                self.assertIn(text, error)
                self.assertNotIn("Traceback", error)
                self.assertTrue(error.strip())
                self.assertEqual(sorted(self.parent.rglob("*")), content)
                self.assertEqual(self.file.read_bytes(), before)

    def assert_kept(self, text, path=""):
        for side in SIDES:
            with self.subTest(side=side):
                error = self.call(side, "remove", "1.2.3", code=1)
                self.assertIn(text, error)
                self.assertIn(str(path), error)
                self.assertEqual(list(self.call(side, "list")["ide"]), ["1.2.3"])
                self.assertEqual(list(self.parent.iterdir()), [self.target])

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

    @contextmanager
    def state_is_read_only(self):
        if os.name == "nt":  # Python opens files without the permission to replace them.
            with self.file.open("rb"):
                yield
        else:
            self.home.chmod(0o500)
            try:
                yield
            finally:
                self.home.chmod(0o700)

    def test_catalog(self):
        digest = self.pack()
        name = f"better-tools-%s-{packages.TARGET}.zip"
        good = "a" * 64
        for file, text in {
            name % "starter-0.10.999999999": good, name % "ide-01.2.3": good, name % "ide-1.2": good,
            name % "ide-1.2.3.4": good, name % "ide-1.2.1234567890": good, name % "web-1.2.3": good,
            "better-tools-ide-2.0.0-other-x64.zip": good, "x" + name % "ide-2.0.0": good,
            name % "ide-3.0.0": good[1:], name % "ide-3.0.1": good + "a", name % "ide-3.0.2": good.upper(),
            name % "ide-3.0.3": "g" * 64, name % "ide-3.0.4": "",
        }.items():
            (self.feed / file).touch()
            (self.feed / file).with_suffix(".zip.sha256").write_text(text, "ascii")
        (self.feed / (name % "ide-4.0.0")).touch()
        folder = self.feed / (name % "ide-4.0.1")
        folder.mkdir()
        folder.with_suffix(".zip.sha256").write_text(good)
        for items in self.both("catalog", self.feed):
            self.assertEqual(sorted(items, key=lambda item: item["kind"]), [
                dict(kind="ide", version="1.2.3", digest=digest),
                dict(kind="starter", version="0.10.999999999", digest=good)])
        for error in self.both("catalog", self.root / "missing", code=1):
            self.assertIn("missing", error)

    def test_install_and_remove_by_any_side(self):
        names = ["Йога/файл с пробелом.txt", ".hidden", "console", "com10", "com¹0", "con x", "a.con"]
        digest = self.pack([(name,) for name in names] + [("Пустая/", b"")])
        for first, second in itertools.product(SIDES, SIDES):
            with self.subTest(install=first, remove=second):
                state = self.install(first, digest)
                self.assertEqual(state, self.call(second, "list"))
                self.assertEqual(state["ide"], {"1.2.3": str(self.target / EXE)})
                self.assertEqual((self.target / EXE).read_bytes(), b"program")
                self.assertEqual((self.target / names[0]).read_bytes(), b"data")
                self.assertEqual(json.loads((self.target / packages.MARKER).read_bytes()),
                                 dict(kind="ide", version="1.2.3", files=[*CONTENT, *names]))
                self.assertEqual(self.call(second, "remove", "1.2.3")["ide"], {})
                self.assertEqual(list(self.parent.iterdir()), [])
                self.assertEqual(json.loads(self.file.read_bytes()),
                                 dict(directory=str(self.parent), ide={}, future=[1]))
        for error in self.both("remove", "1.2.3", code=1):
            self.assertIn("Эта версия IDE не установлена.", error)

    def test_new_folder_and_starter(self):
        self.file.unlink()  # The default folder does not exist yet.
        app = packages.resources("starter")
        starter = {packages.executable("starter"): b"program", f"{app}/starter/main.cjs": b"", f"{app}/package.json":
                   json.dumps(dict(name="better-tools-starter", version="1.2.3", main="starter/main.cjs"))}
        digest, other = self.pack(), self.pack(kind="starter", **{**dict.fromkeys(CONTENT), **starter})
        for side in SIDES:
            with self.subTest(side=side):
                self.install(side, digest)
                state = self.install(side, other, kind="starter")
                self.assertEqual((list(state["ide"]), state["update"]), (["1.2.3"], "1.2.3"))
                self.assertTrue(Path(state["starterPath"]).is_file())
                self.home.rename(self.root / side)

    def test_checked_before_unpacking(self):
        digest = self.pack()
        self.assert_refused("Каталог выпусков изменился", "a" * 64)
        self.assert_refused("Каталог выпусков изменился", digest, version="1.2.4")
        for kind, version in [("../ide", "1.2.3"), ("web", "1.2.3"), ("ide", "../1.2.3"), ("ide", "1.2"),
                              ("ide", "01.2.3"), ("ide", "")]:
            self.assert_refused("Неизвестная версия", digest, kind=kind, version=version)
        file = next(self.feed.glob("*.zip"))
        file.write_bytes(file.read_bytes() + b"\0")
        self.assert_refused("Контрольная сумма", digest)

    def test_busy_target(self):
        digest, text = self.pack(), "Путь занят или изменился"
        self.target.touch()
        self.assert_refused(text, digest)
        self.target.unlink()
        self.target.mkdir()
        self.assert_refused(text, digest)
        self.target.rmdir()
        outside = self.root / "outside"
        outside.mkdir()
        self.parent.rmdir()
        link(self.parent, outside)
        self.assert_refused(text, digest)
        self.assertEqual(list(outside.iterdir()), [])

    def test_long_path(self):
        digest, short = self.pack(), self.parent
        for length in (210, 230, 250):
            with self.subTest(length):
                rest = length - len(str(short)) - 1
                self.parent = short / ("a" * (rest // 2)) / ("b" * (rest - rest // 2 - 1))
                self.assertEqual(len(str(self.parent)), length)
                self.write({})
                exe = str(self.parent / self.target.name / EXE)
                self.assertEqual(self.install("rust", digest)["ide"], {"1.2.3": exe})
                self.assertEqual(self.call("rust", "list")["ide"], {"1.2.3": exe})
                self.assertEqual(self.call("rust", "remove", "1.2.3")["ide"], {})
                self.assertEqual(os.listdir(self.parent), [])

    def test_disconnected_disk(self):
        old = self.root / "disk"
        if os.name == "nt":
            old = next(Path(f"{letter}:\\IDE") for letter in "ZYXWVUTSRQ" if not Path(f"{letter}:\\").exists())
        digest = self.pack()
        self.write({"1.2.3": str(old)})
        self.assert_refused(f"папку, которая сейчас недоступна.\n{old}\n", digest, ["rust"])
        # The folder is here, the version is not.
        old = self.root / "disk"
        old.mkdir()
        self.write({"1.2.3": str(old)})
        self.assertEqual(self.install("rust", digest)["ide"], {"1.2.3": str(self.target / EXE)})
        self.call("rust", "remove", "1.2.3")
        if os.name == "nt":  # The disk is here, the folder was deleted.
            self.write({"1.2.3": str(self.root / "deleted")})
            self.install("rust", digest)
            self.call("rust", "remove", "1.2.3")
        # The chosen folder itself was deleted.
        self.parent.rmdir()
        self.write({"1.2.3": str(self.parent)})
        self.install("rust", digest)

    def test_open_starter(self):
        digest = self.pack()
        self.install("rust", digest)
        self.target.rename(self.root / "IDE")
        commands = [("install", self.feed, "ide", "1.2.3", digest), ("directory", self.root), ("remove", "1.2.3")]
        before = self.file.read_bytes()
        with self.starter_is_open():
            for command in commands:
                with self.subTest(command[0]):
                    self.assertIn("Стартер уже открыт. Закройте его окно", self.call("rust", *command, code=1))
                    self.assertEqual(self.file.read_bytes(), before)
            self.assertEqual(self.call("rust", "list")["directory"], str(self.parent))
            self.call("rust", "catalog", self.feed)
        self.install("rust", digest)

    @unittest.skipIf(os.name == "nt", "A file that is held in Windows does not let its folder move")
    def test_file_is_not_deleted(self):
        digest = self.pack()
        self.install("rust", digest)
        (self.target / APP / "one-c").chmod(0o500)
        self.assertEqual(self.call("rust", "remove", "1.2.3")["ide"], {})
        left, = self.parent.iterdir()
        self.assertRegex(left.name, r"^\.remove-\w{6}$")
        (left / "app" / packages.MARKER).unlink(missing_ok=True)  # The order of deletion is not known.
        # It does not hinder the next operations. When the file is free, they delete it.
        self.install("rust", digest)
        self.assertEqual({*self.parent.iterdir()}, {left, self.target})
        (left / "app" / APP / "one-c").chmod(0o700)
        self.call("rust", "remove", "1.2.3")
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_folder_is_not_created(self):
        digest = self.pack()
        (self.root / "file").touch()
        folder = self.root / "file/IDE"
        self.file.write_text(json.dumps(dict(directory=str(folder), ide={})), "utf8")
        self.assert_refused(f'Не удалось создать папку "{folder}": ', digest, ["rust"])

    def test_names(self):
        for name in ["a//b", "./a", "a/../b", "../a", "/a", "/", "a./b", "a /b", "a.", "a ", "CON", "nul.txt", "a/Com1",
                     "lpt9.x.y", "COM¹", "a/lpt².txt", "com³ .x", "con .txt", "Com1  .x", "a\\b", "C:a", "a<b", "a>b", 'a"b', "a|b", "a?b", "a*b", "a\x01b", "a\nb", "a\0b"]:
            with self.subTest(name):
                self.assert_refused("Недопустимое содержимое", self.pack([(name,)]))

    def test_twice(self):
        cases = [["a", "a"], ["a", "a/b"], ["a/b", "a"]] + [["a", "A"]] * (sys.platform != "linux")
        for names in cases:
            with self.subTest(names):
                self.assert_refused("", self.pack([(name,) for name in names]))
        self.assert_refused("", self.pack([(packages.MARKER, b"{}")]))

    def test_sizes(self):
        def huge(entry):
            entry.file_size = 2 * 1024 ** 3 + 1

        def smaller(entry):
            entry.file_size -= 1

        def larger(entry):
            entry.file_size += 1

        def damaged(entry):
            entry.CRC ^= 1

        def broken(entry):
            entry.compress_type = ZIP_DEFLATED

        self.assert_refused("Недопустимое содержимое", self.pack([("a",)], huge))
        self.assert_refused("", self.pack([("a",)], smaller))
        self.assert_refused("", self.pack([("a",)], damaged))
        # Python takes the shorter file: its sum is right.
        self.assert_refused("Недопустимое содержимое", self.pack([("a",)], larger), ["rust"])
        file = next(self.feed.glob("*.zip"))
        with ZipFile(file, "w") as package:
            package.writestr("a", b"\xff" * 100)
            broken(package.infolist()[0])
        self.assert_refused("", self.sign(file))
        file.write_bytes(b"no archive")
        self.assert_refused("", self.sign(file))

    def test_number_of_files(self):
        digest = self.pack([(f"a/{n}", b"") for n in range(20002 - len(CONTENT))])
        self.assert_refused("Недопустимое содержимое", digest)

    def test_links(self):
        cases = {
            "absolute": [("x", str(self.root))], "parent": [("x", "../a")], "hidden parent": [("x", "a/../../b")],
            "parent inside": [("a/x", "../b")], "dot": [("x", ".")], "empty": [("x", "")], "backslash": [("x", "..\\a")],
            "control character": [("x", "a\0")], "missing": [("x", "b")], "loop": [("x", "y"), ("y", "x")],
            "over a file": [("a/lib", "other")], "long": [("x", "a/" * 600 + "a")], "encoding": [("x", b"\xff\xfe")],
            "through a link": [("x", "a"), ("x/lib", b"new", 0o644)],
        }
        for name, items in cases.items():
            with self.subTest(name):
                digest = self.pack([("a/lib",), *((*item, LINK)[:3] for item in items)])
                self.assert_refused("" if name == "encoding" else "Недопустимое содержимое", digest)
        if sys.platform == "linux":  # macOS has no paths of this length.
            folder = "/".join(["d" * 203] * 5)
            for size, refused in ((1025, True), (1024, False)):
                path = f"{folder}/" + "f" * (size - 1020)
                digest = self.pack([(path,), ("x", path, LINK)])
                if refused:
                    self.assert_refused("Недопустимое содержимое", digest)
                    continue
                for side in SIDES:
                    self.install(side, digest)
                    self.assertEqual((self.target / "x").read_bytes(), b"data")
                    self.call(side, "remove", "1.2.3")
        digest = self.pack([("lib", "a/current/lib", LINK), ("a/current", "b", LINK), ("a/b/lib",)])
        if os.name == "nt":
            self.assert_refused("Недопустимое содержимое", digest)
            return
        for first, second in itertools.product(SIDES, SIDES):
            with self.subTest(install=first, remove=second):
                self.install(first, digest)
                self.assertEqual(os.readlink(self.target / "lib"), "a/current/lib")
                self.assertEqual((self.target / "lib").read_bytes(), b"data")
                self.call(second, "remove", "1.2.3")

    @unittest.skipIf(os.name == "nt", "Windows has no such modes")
    def test_modes(self):
        digest = self.pack([("run", b"", 0o4777), ("other", b"", 0o001), ("text", b"", 0o6644), ("none", b"", 0)])
        for side in SIDES:
            with self.subTest(side=side):
                self.install(side, digest)
                modes = {name: stat.S_IMODE((self.target / name).stat().st_mode) for name in
                         (EXE, "run", "other", "text", "none")}
                self.assertEqual(modes, {EXE: 0o755, "run": 0o755, "other": 0o755, "text": 0o644, "none": 0o644})
                self.call(side, "remove", "1.2.3")

    def test_another_program(self):
        metadata = f"{APP}/package.json"
        for name, value in [("name", "better-tools-starter"), ("version", "1.2.4"), ("main", "main.js")]:
            with self.subTest(name):
                text = json.dumps({**json.loads(METADATA), name: value})
                self.assert_refused("Пакет не соответствует", self.pack(**{metadata: text}))
        for name in (EXE, f"{APP}/{MAIN}"):
            with self.subTest(name):
                self.assert_refused("Пакет не соответствует", self.pack(**{name: None}))
        for data in (None, b"{"):
            with self.subTest(data):
                self.assert_refused("", self.pack(**{metadata: data}))

    def test_state_is_not_saved(self):
        digest = self.pack()
        self.call("rust", "directory", self.parent)  # Creates the files of the locks.
        text = f'Не удалось сохранить "{self.file}": '
        with self.state_is_read_only():
            self.assert_refused("", digest)
            self.assert_refused(text, digest, ["rust"])
        self.install("python", digest)
        with self.state_is_read_only():
            self.assert_kept("")
            self.assertIn(text, self.call("rust", "remove", "1.2.3", code=1))
        self.assertEqual(self.call("rust", "remove", "1.2.3")["ide"], {})

    def test_foreign_files(self):
        self.install("python", self.pack())
        cache = self.target / APP / "one-c/__pycache__"
        text = "В папке IDE есть посторонние файлы. Перенесите их перед удалением."
        for number, name in enumerate(["file", f"{APP}/one-c/file", "folder/", f"{APP}/__pycache__/"]):
            with self.subTest(name):
                path = self.target / name
                path.mkdir() if name.endswith("/") else path.touch()
                self.assert_kept(text, path)
                path.rename(self.root / f"foreign{number}")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "file").write_bytes(b"mine")
        path = self.target / "link"
        link(path, outside)
        self.assert_kept(text, path)
        path.rename(self.root / "link")
        # A link in place of a folder of the program itself.
        folder = self.target / APP / "one-c"
        folder.rename(self.root / "one-c")
        link(folder, outside)
        self.assert_kept(text, folder)
        folder.rename(self.root / "link2")
        (self.root / "one-c").rename(folder)
        if os.name == "nt":  # Links in place of files are parts of the program in other systems.
            file = folder / "app.py"
            file.rename(self.root / "app.py")
            file.symlink_to(outside / "file")
            self.assert_kept(text, file)
            file.unlink()
            (self.root / "app.py").rename(file)
        self.assertEqual((outside / "file").read_bytes(), b"mine")
        cache.mkdir()
        for name in ("other.cpython-314.pyc", "app.txt"):
            (cache / name).touch()
            self.assert_kept(text, cache / name)
            (cache / name).unlink()

    def test_own_files(self):
        digest = self.pack()
        for side in SIDES:
            with self.subTest(side=side):
                self.install("python", digest)
                cache = self.target / APP / "one-c/__pycache__"
                cache.mkdir()
                (cache / "app.cpython-314.pyc").touch()
                finder = [self.target / ".DS_Store", self.target / APP / ".DS_Store"]
                for file in finder:
                    file.touch()
                if sys.platform != "darwin":
                    self.assert_kept("посторонние")
                    for file in finder:
                        file.unlink()
                self.call(side, "remove", "1.2.3")
                self.assertEqual(list(self.parent.iterdir()), [])

    @unittest.skipIf(sys.platform == "darwin", "macOS moves a running program")
    def test_running(self):
        program = Path(os.environ["COMSPEC"] if os.name == "nt" else shutil.which("cat"))
        self.install("python", self.pack(**{EXE: program.read_bytes()}))
        text = "Закройте запущенную версию IDE и повторите удаление."
        # Both programs wait for the input.
        with subprocess.Popen([self.target / EXE], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as process:
            try:
                self.assert_kept(text)
            finally:
                process.kill()
        if os.name == "nt":
            with (self.target / APP / "one-c/app.py").open("rb"):
                self.assert_kept(text)
        self.assertEqual(self.call("rust", "remove", "1.2.3")["ide"], {})


if __name__ == "__main__":
    unittest.main()
