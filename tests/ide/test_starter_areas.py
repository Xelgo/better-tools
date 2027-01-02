"""workspace.py and the native starter keep the settings of the same workspaces in one database."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from urllib.request import urlopen

import test_starter_contract as contract
from test_starter_contract import link, packages

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "ide/packages/desktop/one-c"))
from storage import root_key

SCRIPT = [sys.executable, "-I", "-B", "-X", "utf8", BASE / "starter/workspace.py"]
SIDES = dict(python=SCRIPT, rust=[contract.EXE, "--cli"])


class StarterAreas(contract.Native):
    def call(self, side, *args, **options):
        return super().call(*args, command=SIDES[side], **options)

    def both(self, *args, **options):
        return [self.call(side, *args, **options) for side in SIDES]

    def setUp(self):
        super().setUp()
        self.db = self.home / "workspace-mcp.sqlite3"
        self.area = self.parent / "Область"
        self.area.mkdir()

    def query(self, sql, *args):
        with closing(sqlite3.connect(self.db)) as db, db:
            return db.execute(sql, args).fetchall()

    def rows(self):
        return {key: port for key, port in self.query("SELECT workspace, port FROM settings")}

    def start(self, command, *args):
        process = subprocess.Popen([*command, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf8",
                                   env={**os.environ, "ZCODE_DATA_BASE_DIR": str(self.home.parent), "ONEC_NO_LSP": "1"})
        self.addCleanup(self.stop, process)
        return process

    def stop(self, process):
        if process.poll() is None:
            process.terminate()
        process.communicate(timeout=10)

    def finish(self, process):
        out, err = process.communicate(timeout=180)
        self.assertEqual(process.returncode, 0, err)
        return json.loads(out)

    def assert_key(self, root, expected=None):
        """Whoever saves the record, the other side finds it."""
        with self.subTest(root=str(root)):
            key = root_key(expected or Path(root).resolve())
            self.db.unlink(missing_ok=True)
            for first, second in (SIDES, reversed(SIDES)):
                saved = self.call(first, "settings", root)
                self.assertEqual(self.rows(), {key: saved["port"]}, first)
                self.assertEqual(self.call(second, "settings", root), saved)
                self.assertEqual(self.call(second, "settings", root, "--forget"), {})
                for table in ("settings", "hash_settings"):
                    self.assertEqual(self.query(f"SELECT * FROM {table}"), [])

    def test_key_of_letters(self):
        # to_lowercase() of Rust changes the first two in another way than Windows.
        for number, name in enumerate(("ΑΣ", "İstanbul", "ας", "ЁЛКА", "Straẞe", "\u212a", "ǅ", "Ⱥ", "\U00010400")):
            root = self.root / str(number) / name
            root.mkdir(parents=True)
            self.assert_key(root)

    @unittest.skipUnless(sys.platform == "darwin", "macOS workspace aliases on APFS")
    def test_workspace_spelling(self):
        ports = {}
        for form, other in (("NFC", "NFD"), ("NFD", "NFC")):
            with self.subTest(form=form):
                root = self.root / unicodedata.normalize(form, "Мой учёт " + form)
                root.mkdir()
                alias = Path(unicodedata.normalize(other, str(root)))
                key = sha256(os.fsencode(root)).hexdigest()
                saved = self.call("rust", "settings", alias)
                self.assertEqual(saved["workspacePath"], str(root))
                ports[key] = saved["port"]
                self.assertEqual(self.both("settings", root), [saved, saved])
                self.assertEqual(self.call("python", "settings", alias), saved)
                for path in (alias, root):
                    reader = self.start(SCRIPT, "serve", path)
                    self.assertEqual(reader.stdout.readline().strip(), f"http://127.0.0.1:{saved['port']}/")
                    self.stop(reader)
                self.assertEqual(self.rows(), ports)
                self.assertEqual({p.stem for p in (self.home / "workspaces").glob("*.json")}, set(ports))
                self.assertEqual(len(list((root / ".BetterTools").glob("*/workspace.json"))), 1)

    @unittest.skipUnless(sys.platform == "darwin", "case-insensitive APFS")
    def test_mixed_case_and_normalization(self):
        root = self.root / "Projects" / "Мой учёт"
        root.mkdir(parents=True)
        alias = self.root / "projects" / unicodedata.normalize("NFD", root.name)
        self.assertTrue(alias.samefile(root))
        saved = self.call("rust", "settings", root)
        self.assertEqual(self.both("settings", alias), [saved, saved])
        self.assertEqual(self.rows(), {root_key(root): saved["port"]})
        created = self.call("python", "create", alias / "New")
        self.assertEqual(created["workspacePath"], str(root / "New"))
        self.assertEqual(self.call("rust", "settings", root / "New"), created)

    @unittest.skipUnless(sys.platform == "darwin", "macOS workspace marker with a decomposed path")
    def test_existing_workspace_key(self):
        root = self.root / "Мой учёт"
        local = root / ".BetterTools"
        local.mkdir(parents=True)
        saved = unicodedata.normalize("NFD", str(root))
        marker = dict(workspacePath=saved, storageId="ab" * 16)
        (local / "workspace-id.json").write_text(json.dumps(marker), "utf8")
        key = sha256(os.fsencode(saved)).hexdigest()
        first, second = self.both("settings", root)
        self.assertEqual(first, second)
        self.assertEqual(first["workspacePath"], saved)
        self.assertEqual(self.rows(), {key: first["port"]})
        index = self.home / "workspaces" / (key + ".json")
        index.parent.mkdir()
        index.write_text(json.dumps(dict(marker, projects=[])), "utf8")
        local.rename(self.root / "moved")
        for path in (root, saved, str(root).upper()):
            self.assertEqual(self.both("settings", path), [first, first])
        self.assertEqual(self.rows(), {key: first["port"]})

    def test_key_of_paths(self):
        link(self.root / "link", self.parent)
        long = self.root.joinpath(*["д" * 60] * 5)
        prefix = "\\\\?\\" if os.name == "nt" else ""
        os.makedirs(prefix + str(long))
        self.addCleanup(os.removedirs, prefix + str(long))
        # With the default settings of Windows Python opens such a path only with the prefix.
        paths = [long] if os.path.isdir(long) else []
        for root in (f"{self.area}{os.sep}", f"{self.area}{os.sep * 2}", f"{self.area}/../{self.area.name}/.", ".",
                     self.root / "link" / self.area.name, self.root / "link", self.root.anchor, tempfile.gettempdir(),
                     *paths, prefix + str(long)):
            self.assert_key(root)
        if os.name == "nt":
            self.assert_key(str(self.area).upper())
        if sys.platform == "darwin":
            self.assert_key(str(self.area).upper(), self.area)
            self.assert_key(unicodedata.normalize("NFD", str(self.area)), self.area)
        if os.name != "nt":
            for number, target in enumerate(("link/../Йога", "./Йога", ".//./link")):
                os.symlink(target, self.root / f"relative{number}")
                self.assert_key(self.root / f"relative{number}" / self.area.name)

    @unittest.skipUnless(os.name == "nt", "Drives and shares")
    def test_key_of_windows_paths(self):
        drive, path = os.path.splitdrive(self.area)
        share = f"\\\\localhost\\{drive[0]}$"
        for root in (self.area.as_posix(), f"//localhost/{drive[0]}$" + path, share + path, share, share + "\\",
                     f"\\\\?\\{self.area}", f"\\\\?\\UNC\\{share[2:]}{path}", f"\\\\?\\UNC\\{share[2:]}",
                     f"\\\\?\\UNC\\{share[2:]}\\"):
            self.assert_key(root)
        os.symlink(share + path, self.root / "share", target_is_directory=True)
        self.assert_key(self.root / "share")
        (self.root / "a").mkdir()
        for name in ("a.", "b."):  # Without the prefix they mean "a" and nothing.
            folder = f"\\\\?\\{self.root}\\{name}"
            os.mkdir(folder)
            self.addCleanup(os.rmdir, folder)
            os.symlink(folder, self.root / f"link {name}x", target_is_directory=True)
            self.assert_key(self.root / f"link {name}x")
        for letter, add, remove in (("T:", ["subst", "T:", self.parent], ["subst", "T:", "/D"]),
                                    ("U:", ["net", "use", "U:", share], ["net", "use", "U:", "/delete", "/y"])):
            subprocess.run(add, check=True, capture_output=True, timeout=180)
            self.addCleanup(subprocess.run, remove, check=True, capture_output=True, timeout=180)
            self.assert_key(letter + "\\")
            self.assert_key(letter + ("\\" + self.area.name if letter == "T:" else path))

    def test_record_with_another_key(self):
        """Why the key matters: with another one the workspace loses its port, and nobody else can take it."""
        port = self.call("python", "settings", self.area)["port"]
        self.query("UPDATE settings SET workspace = 'other'")
        states = self.both("settings", self.area)
        self.assertEqual(*states)
        self.assertNotEqual(states[0]["port"], port)
        self.assertEqual(len(self.rows()), 2)
        for error in self.both("settings", self.area, "--port", str(port), code=1):
            self.assertIn("закреплён за другой", error)

    def test_changes(self):
        for number, (writer, reader) in enumerate((SIDES, reversed(SIDES))):
            with self.subTest(writer=writer):
                link(self.root / f"link{number}", self.parent)
                name = f"новая {number}/ΑΣ"
                root = self.parent / name
                state = self.call(writer, "create", self.root / f"link{number}" / name)
                self.assertEqual(state, dict(workspacePath=str(root), port=state["port"], enabled=True, hashThreads=16,
                                             designerPasswordInArgs=False,
                                             mcpPermissions=dict(debugStart=False, terminateSessions=False),
                                             mcpDisabledTools=[]))
                self.assertTrue(root.is_dir())
                with socket.create_server(("127.0.0.1", 0)) as other:
                    port = other.getsockname()[1]
                for args, change in ((["--disable"], dict(enabled=False)), (["--hash-threads", "1"], dict(hashThreads=1)),
                                     (["--designer-password-in-args"], dict(designerPasswordInArgs=True)),
                                     (["--port", str(port)], dict(port=port)), ([], {}), (["--enable"], dict(enabled=True)),
                                     (["--no-designer-password-in-args"], dict(designerPasswordInArgs=False)),
                                     (["--hash-threads", "32", "--port", str(port), "--disable"],
                                      dict(hashThreads=32, enabled=False))):
                    state.update(change)
                    self.assertEqual(self.call(writer, "settings", root, *args), state)
                    self.assertEqual(self.call(reader, "settings", root), state)

    def test_password_option_only_for_selected_workspace(self):
        for writer, reader in (SIDES, reversed(SIDES)):
            self.call(writer, "settings", self.area, "--designer-password-in-args", "--disable")
            self.assertTrue(self.call(reader, "settings", self.area)["designerPasswordInArgs"])
            self.assertFalse(self.call(reader, "settings", self.parent)["designerPasswordInArgs"])
            self.call(reader, "settings", self.area, "--forget")
            self.assertFalse(self.call(writer, "settings", self.area)["designerPasswordInArgs"])

    def test_tools_turned_off(self):
        """Python and Rust report the same stored names. A name that no version knows stays."""
        key = root_key(self.area)
        for writer, reader in (SIDES, reversed(SIDES)):
            self.assertEqual(self.call(writer, "settings", self.area)["mcpDisabledTools"], [])
            self.query("INSERT INTO mcp_permissions VALUES (?, 'tool:write_module_source', 0), "
                       "(?, 'tool:a_later_tool', 0), (?, 'tool:search_in_code', 1), (?, 'other', 0)", key, key, key, key)
            for settings in self.both("settings", self.area, "--hash-threads", "2"):
                self.assertEqual(settings["mcpDisabledTools"], ["a_later_tool", "write_module_source"])
            self.assertEqual(self.call(reader, "settings", self.parent)["mcpDisabledTools"], [])
            self.call(writer, "settings", self.area, "--forget")
            self.assertEqual(self.call(reader, "settings", self.area)["mcpDisabledTools"], [])
            root = self.parent / writer
            self.call(writer, "create", root)
            self.query("INSERT INTO mcp_permissions VALUES (?, 'tool:debug_read', 0)", root_key(root))
            root.rmdir()
            self.assertEqual(self.call(reader, "create", root)["mcpDisabledTools"], [])

    def check_permission_migration(self, side):
        key = root_key(self.area)
        self.query("CREATE TABLE mcp_permissions (workspace TEXT, action TEXT, PRIMARY KEY(workspace, action))")
        self.query("INSERT INTO mcp_permissions VALUES (?, 'debugStart')", key)
        self.assertTrue(self.call(side, "settings", self.area)["mcpPermissions"]["debugStart"])
        self.assertEqual(self.query("SELECT allowed FROM mcp_permissions WHERE workspace = ?", key), [(1,)])
        self.query("UPDATE mcp_permissions SET allowed = 0 WHERE workspace = ?", key)
        for settings in self.both("settings", self.area):
            self.assertFalse(settings["mcpPermissions"]["debugStart"])
        self.assertEqual(self.query("SELECT allowed FROM mcp_permissions WHERE workspace = ?", key), [(0,)])

    def test_python_migrates_permissions(self):
        self.check_permission_migration("python")

    def test_rust_migrates_permissions(self):
        self.check_permission_migration("rust")

    def test_new_workspace_does_not_inherit_consent(self):
        for writer, reader in (SIDES, reversed(SIDES)):
            root = self.parent / writer
            self.assertTrue(self.call(writer, "create", root, "--designer-password-in-args")["designerPasswordInArgs"])
            self.query("INSERT INTO mcp_permissions VALUES (?, 'debugStart', 1), (?, 'other', 1), "
                       "(?, 'terminateSessions', 1)", root_key(root), root_key(root), root_key(root))
            self.assertEqual(self.call(reader, "settings", root)["mcpPermissions"],
                             dict(debugStart=True, terminateSessions=True))
            off = dict(debugStart=False, terminateSessions=False)
            self.assertEqual(self.call(reader, "settings", self.parent)["mcpPermissions"], off)
            root.rmdir()
            created = self.call(reader, "create", root)
            self.assertFalse(created["designerPasswordInArgs"])
            self.assertEqual(created["mcpPermissions"], off)
            self.assertEqual(self.query("SELECT action FROM mcp_permissions WHERE workspace = ? AND action = 'other'",
                                        root_key(root)), [])

    def test_refused(self):
        other = self.parent / "Другая"
        taken = self.call("python", "create", other)["port"]
        self.both("settings", self.area)
        before, folders = self.query("SELECT * FROM settings"), set(self.parent.iterdir())
        with socket.create_server(("127.0.0.1", 0)) as server:
            busy = server.getsockname()[1]
            for args, text in ((["--port", str(busy)], f"Порт MCP {busy} занят"), (["--port", "0"], "от 1 до 65535"),
                               (["--port", "65536"], "от 1 до 65535"), (["--port", "-1"], "от 1 до 65535"),
                               (["--port", str(taken)], "закреплён"), (["--hash-threads", "0"], "от 1 до 32"),
                               (["--hash-threads", "33", "--port", str(busy)], "от 1 до 32")):
                for command in (["settings", self.area], ["create", self.parent / "Новая"]):
                    with self.subTest(args=args, command=command[0]):
                        errors = self.both(*command, *args, code=1)
                        self.assertEqual(*errors)
                        self.assertIn(text, errors[0])
        for args in (["--port", "1.5"], ["--port"], ["--hash-threads", "x"], ["--unknown"]):
            self.assertTrue(self.call("rust", "settings", self.area, *args, code=1).strip())
        self.assertEqual(*self.both("settings", self.parent / "Нет", code=1))
        for error in self.both("create", self.area, code=1):
            self.assertIn("Такая папка уже есть", error)
        self.assertEqual(self.query("SELECT * FROM settings"), before)
        self.assertEqual(set(self.parent.iterdir()), folders)

    def test_writers_at_once(self):
        starts = [self.start(SIDES[side], "create", self.parent / f"{side}{number}") for number in range(6) for side in SIDES]
        ports = [self.finish(process)["port"] for process in starts]
        self.assertEqual(sorted(ports), sorted(self.rows().values()))
        self.assertEqual(len(set(ports)), len(starts))
        starts = [self.start(SIDES[side], "settings", self.area) for _ in range(3) for side in SIDES]
        self.assertEqual(len({self.finish(process)["port"] for process in starts}), 1)

    def test_locked_database(self):
        self.both("settings", self.area)
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            for side in SIDES:
                with self.subTest(side):
                    db.execute("BEGIN IMMEDIATE")
                    process = self.start(SIDES[side], "settings", self.area, "--hash-threads", "3")
                    time.sleep(2)
                    self.assertIsNone(process.poll())
                    db.execute("ROLLBACK")
                    self.assertEqual(self.finish(process)["hashThreads"], 3)
                    db.execute("BEGIN IMMEDIATE")
                    begin = time.monotonic()
                    error = self.call(side, "create", self.parent / "Новая", code=1)
                    self.assertGreater(time.monotonic() - begin, 4)
                    db.execute("ROLLBACK")
                    self.assertIn("locked", error)
                    self.assertFalse((self.parent / "Новая").exists())
        self.assertIn("заняты другой программой", error)

    def test_damaged_database(self):
        data = b"This is not a database. " * 100
        self.db.write_bytes(data)
        for args in (["settings", self.area], ["settings", self.area, "--forget"], ["create", self.parent / "Новая"]):
            for error in self.both(*args, code=1):
                self.assertIn("not a database", error)
        self.assertIn(str(self.db), error)
        self.assertEqual(self.db.read_bytes(), data)
        self.assertFalse((self.parent / "Новая").exists())

    def test_tables(self):
        schemas = []
        key = root_key(self.area)
        for side in SIDES:
            self.call(side, "settings", self.area)
            schemas.append([self.query("SELECT name, sql FROM sqlite_master ORDER BY name"),
                            self.query("PRAGMA journal_mode"), self.query("PRAGMA user_version")])
            # The first versions had only this table.
            for table in ("hash_settings", "persistent_connections", "designer_password_args", "mcp_permissions"):
                self.query(f"DROP TABLE {table}")
            self.query("UPDATE settings SET port = 18741, enabled = 0")
            self.assertEqual(self.call(side, "settings", self.area),
                             dict(workspacePath=str(self.area), port=18741, enabled=False, hashThreads=16,
                                  designerPasswordInArgs=False, mcpPermissions=dict(debugStart=False, terminateSessions=False),
                                  mcpDisabledTools=[]))
            self.query("DROP TABLE settings")
            self.query("UPDATE hash_settings SET threads = 5")
            self.query("INSERT INTO persistent_connections VALUES (?)", key)
            self.assertEqual(self.call(side, "settings", self.area)["hashThreads"], 5)
            self.call(side, "settings", self.area, "--forget")
            self.assertEqual(self.query("SELECT * FROM persistent_connections"), [])
            self.db.unlink()
        self.assertEqual(*schemas)

    def test_older_number_of_threads(self):
        index = self.home / "workspaces" / f"{root_key(self.area)}.json"
        index.parent.mkdir()
        name = "a1" * 16
        projects = [dict(kind="extension", hashThreads=2), dict(kind="configuration", hashThreads=16),
                    dict(hashThreads=True), dict(hashThreads=6.0), dict(hashThreads=33), dict(hashThreads=6)]
        state = dict(workspacePath=str(self.area), projects=projects)
        stored = dict(state, storageId=name)

        def check(result, data):
            index.write_text(data if isinstance(data, str) else json.dumps(data), "utf8")
            for side in SIDES:
                with self.subTest(side=side, data=data):
                    if result:
                        self.assertEqual(self.call(side, "settings", self.area)["hashThreads"], result)
                        self.assertEqual(self.query("SELECT threads FROM hash_settings"), [(result,)])
                        self.call(side, "settings", self.area, "--forget")
                    else:
                        self.assertTrue(self.call(side, "settings", self.area, code=1).strip())

        check(6, state)
        check(2, dict(state, projects=projects[:-1]))
        check(16, dict(state, projects=projects[1:-1]))
        for data in ("", "{", "{}", dict(stored, storageId="../" + name), dict(stored, storageId=1)):
            check(None, data)
        check(6, stored)
        for number, folder in enumerate((".build/BetterTools", ".BetterTools"), 7):
            file = self.area / folder / name / "workspace.json"
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps(dict(state, projects=[dict(hashThreads=number)])), "utf8")
            check(number, stored)
        file.write_text(json.dumps(dict(state, workspacePath=str(self.root))), "utf8")
        check(None, stored)
        file.write_text(json.dumps(state), "utf8")
        check(6, stored)
        (self.area / ".BetterTools").rename(self.root / "moved")
        link(self.area / ".BetterTools", self.root / "moved")
        for error in self.both("settings", self.area, code=1):
            self.assertIn("не должен содержать ссылок", error)

    def test_json_for_clients(self):
        self.assertIn("Сначала установите IDE", self.call("rust", "config", self.area, code=1))
        script = contract.install(self.parent) / packages.resources("ide") / "one-c/mcp.mjs"
        script.parent.mkdir()
        script.touch()
        (self.home / "applications.json").write_text(
            json.dumps(dict(directory=str(self.parent), ide={"1.2.3": str(self.parent)})), "utf8")
        python, rust = (state["mcpServers"]["better-tools"] for state in self.both("config", self.area))
        self.assertEqual(rust["args"][0], str(script))
        python["args"][0] = rust["args"][0]
        self.assertEqual(rust, python)
        self.both("settings", self.area, "--disable")
        for error in self.both("config", self.area, code=1):
            self.assertIn("MCP отключён", error)

    def test_open_workspace(self):
        port = self.call("rust", "settings", self.area)["port"]

        def serve(port):
            process = self.start(SCRIPT, "serve", self.area)
            address = f"http://127.0.0.1:{port}/"
            self.assertEqual(process.stdout.readline().strip(), address)
            with urlopen(address + "api/mcp", timeout=5) as response:
                self.assertEqual(json.load(response)["mcpServers"]["better-tools"]["args"][2], root_key(self.area))
            return process

        process = serve(port)
        for state in self.both("settings", self.area, "--port", str(port), "--hash-threads", "4"):
            self.assertEqual((state["port"], state["hashThreads"]), (port, 4))
        for error in self.both("settings", self.parent, "--port", str(port), code=1):
            self.assertIn("занят", error)
        with socket.create_server(("127.0.0.1", 0)) as other:
            new = other.getsockname()[1]
        self.assertEqual(self.call("rust", "settings", self.area, "--port", str(new))["port"], new)
        self.assertIsNone(process.poll())
        self.stop(process)
        serve(new)


if __name__ == "__main__":
    unittest.main()
