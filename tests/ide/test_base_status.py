"""The state of pending changes per base. Snapshots are synthetic and 1C never starts."""

import json
import os
import shutil
import threading
import time
import unittest
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import test_base_connection as connection
import app
from base_status import BaseStatus, changed_objects, count_changes, descriptor
from check_forms import descriptor as metadata, expect, sync_playwright, write
from infobase_sync import Update, database_address
from storage import root_key
from sync_hashes import project_hashes


def patiently(action, *args):
    """Windows refuses to move a file while the background calculation reads it."""
    deadline = time.monotonic() + 20
    while True:
        try:
            return action(*args)
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.01)


def move(source, target):
    patiently(os.replace, source, target)


MODULE = "Catalogs/Товары/Ext/ObjectModule.bsl"
EXTENSION = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
MODES = {
    "Batch": ("temporaryAgent", {}),
    "Agent": ("agent", dict(keepConnection=True)),
    "Ibcmd": ("temporaryIbsrv", dict(useStandalone=True)),
    "Ibsrv": ("ibsrv", dict(useStandalone=True, keepConnection=True)),
}


@unittest.skipUnless(os.name == "nt" or shutil.which("node"), "No native watcher")
class BaseStatusTest(unittest.TestCase):
    workspace = connection.BaseConnection.workspace
    change = connection.BaseConnection.change
    base = connection.BaseConnection.base
    bind = connection.BaseConnection.bind
    until = connection.BaseConnection.until
    check = connection.BaseConnection.check

    def setUp(self):
        connection.BaseConnection.setUp(self)
        for key in ("Товары", "Склады"):
            write(self.root, f"Catalogs/{key}.xml", metadata("Catalog", key))
            write(self.root, f"Catalogs/{key}/Ext/ObjectModule.bsl", "// 1")
        self.enterContext(patch.object(BaseStatus, "quiet", 0.05))
        for target in ("reader_processes.run_batch", "reader_processes.start_service", "client_auth.spawn"):
            started = self.enterContext(patch(target))
            self.addCleanup(started.assert_not_called)

    def open(self, area=None):
        ws = self.workspace(area)
        ws.start_guard()
        return ws

    def synchronize(self, ws, key, only=None):
        """Record what a successful update would leave behind."""
        update = Update(ws, ws.require(ws.state["apps"], key), ws.state["projects"], {"command": "update"})
        for name, project in update.projects.items():
            if only is None or name == only:
                update.generations[name] = "a" * 40
                update.source_uuids[name] = app.configuration_descriptor(Path(project["path"]))[0].get("uuid")
                update.record(name, None, project_hashes(project, update.folder, None))
        return update

    def row(self, ws, key):
        return next(b for b in ws.base_status.view()["bases"] if b["applicationId"] == key)

    def wait(self, ws, key, state, **values):
        def ready():
            row = self.row(ws, key)
            return not row["calculating"] and row["state"] == state and all(row[k] == v for k, v in values.items())

        try:
            self.until(ready)
        except AssertionError:
            self.fail(f"{state} {values} != {self.row(ws, key)}")
        return self.row(ws, key)

    def pair(self, area=None):
        ws = self.open(area)
        key = self.bind(ws, "Batch")
        self.synchronize(ws, key)
        self.check(ws, key)
        self.wait(ws, key, "none")
        return ws, key

    def test_empty_mark_does_not_count_the_whole_project(self):
        ws, key = self.pair()
        self.synchronize(ws, key).pending_file("").write_bytes(b"")
        ws.bases_changed()
        row = self.wait(ws, key, "pending", counts=dict(added=0, changed=0, deleted=0, restructure=0))
        self.assertTrue(row["groups"][0]["pendingApply"])

    def test_every_way_of_updating(self):
        for area in (None, self.outside):
            with self.subTest(outside=bool(area)):
                ws = self.open(area)
                keys = {name: self.bind(ws, name, **values) for name, (_, values) in MODES.items()}
                owner = ws.state["projects"][0]["id"]
                for name, kept in (("Server", False), ("Server agent", True)):
                    base = dict(kind="server", server="localhost", ref=name.replace(" ", ""), name=name, keepConnection=kept)
                    keys[name] = self.change(ws, op="bind", owner=owner, base=base)["apps"][-1]["id"]
                snapshots = [self.synchronize(ws, key).state_file("") for key in keys.values()]
                saved = [file.read_bytes() for file in snapshots]
                self.check(ws, keys["Batch"])
                expected = {name: mode for name, (mode, _) in MODES.items()} | {"Server": "temporaryAgent", "Server agent": "agent"}
                for key in keys.values():
                    self.wait(ws, key, "none", counts=dict(added=0, changed=0, deleted=0, restructure=0))
                files = sorted(self.root.rglob("*")) if area else None
                original = (self.root / MODULE).read_bytes()
                (self.root / MODULE).write_bytes(b"// 2")
                for name, mode in expected.items():
                    self.wait(ws, keys[name], "pending", mode=mode, counts=dict(added=0, changed=1, deleted=0, restructure=0))
                (self.root / MODULE).write_bytes(original)
                for key in keys.values():
                    self.wait(ws, key, "none")
                self.assertEqual([file.read_bytes() for file in snapshots], saved)
                if area:
                    self.assertEqual(sorted(self.root.rglob("*")), files)
                self.assertFalse((self.root / ".build").exists())
                ws.close()

    def test_files_are_grouped_into_objects(self):
        for path, owner in {
            "Configuration.xml": "Configuration.xml", "Ext/ManagedApplicationModule.bsl": "Configuration.xml",
            "Catalogs/A.xml": "Catalogs/A.xml", "Catalogs/A/Forms/F/Ext/Form.xml": "Catalogs/A.xml",
            "Subsystems/A/Subsystems/B.xml": "Subsystems/A.xml",
        }.items():
            self.assertEqual(descriptor(path), owner)
        self.assertEqual(changed_objects({}, {}), {})
        self.assertEqual(count_changes({}, {}, {}), dict(added=0, changed=0, deleted=0))
        ws, key = self.pair()
        write(self.root, "Catalogs/Новый.xml", metadata("Catalog", "Новый"))
        write(self.root, "Catalogs/Новый/Ext/ObjectModule.bsl", "// 1")
        move(self.root / "Catalogs/Склады.xml", self.folder / "Склады.xml")
        move(self.root / "Catalogs/Склады", self.folder / "Склады")
        (self.root / MODULE).write_bytes(b"// 2")
        write(self.root, "Catalogs/Товары/Ext/ManagerModule.bsl", "// 1")
        row = self.wait(ws, key, "restructure", counts=dict(added=1, changed=1, deleted=1, restructure=2))
        self.assertEqual(row["groups"][0]["files"], 6)

    def test_extension_included_in_one_base(self):
        ws = self.open(self.outside)
        root = self.folder / "Расширение"
        write(root, "Configuration.xml", metadata("Configuration", "Дополнение", properties=EXTENSION))
        write(root, "CommonModules/Общий/Ext/Module.bsl", "// 1")
        owner = ws.state["projects"][0]["id"]
        extension = self.change(ws, op="project", kind="extension", path=str(root), owner=owner)["projects"][-1]["id"]
        first, second = self.bind(ws, "First"), self.bind(ws, "Second")
        self.change(ws, op="updates", id=second, updates=[owner])
        self.synchronize(ws, first, only="")
        self.synchronize(ws, second)
        self.check(ws, first)
        # Без снимка расширения общий статус не может быть "изменений нет".
        row = self.wait(ws, first, "unknown")
        self.assertEqual([(g["project"], g["state"]) for g in row["groups"]], [(owner, "none"), (extension, "unknown")])
        self.synchronize(ws, first)
        self.check(ws, first)
        self.wait(ws, first, "none")
        before = self.wait(ws, second, "none")
        write(root, "CommonModules/Общий/Ext/Module.bsl", "// 2")
        row = self.wait(ws, first, "pending")
        self.assertEqual([g["state"] for g in row["groups"]], ["none", "changed"])
        self.assertEqual(self.row(ws, second), before)
        self.change(ws, op="updates", id=first, updates=[owner])
        self.wait(ws, first, "none")

    def test_missing_and_unusable_snapshot(self):
        ws = self.open()
        key = self.bind(ws, "Batch")
        self.assertEqual(self.wait(ws, key, "unknown")["groups"][0]["problem"], "missing")
        file = self.synchronize(ws, key).state_file("")
        good = file.read_bytes()
        config = self.root / "Configuration.xml"
        for content in (b"{", b"[]", b'{"files": []}', b'{"files": {}}', b"[" * 100_000):
            with self.subTest(content=content[:20]):
                file.write_bytes(content)
                self.check(ws, key)
                row = self.wait(ws, key, "unknown")
                self.assertIn(row["groups"][0]["problem"], ("invalid", "failed"))
                file.write_bytes(good)
                self.check(ws, key)
                self.wait(ws, key, "none")
        # Корень конфигурации сменил UUID: снимок относится к другой конфигурации.
        original = config.read_bytes()
        uid = app.configuration_descriptor(self.root)[0].get("uuid")
        config.write_bytes(original.replace(uid.encode(), str(uuid4()).encode()))
        self.assertEqual(self.wait(ws, key, "unknown")["groups"][0]["problem"], "invalid")
        config.write_bytes(original)
        self.wait(ws, key, "none")
        self.change(ws, op="bind", id=key, owner="main", base=dict(self.base("Other"), name="Batch"))
        self.assertEqual(self.wait(ws, key, "unknown")["groups"][0]["problem"], "missing")

    def test_snapshot_of_an_older_version(self):
        ws, key = self.pair(self.outside)
        update = self.synchronize(ws, key)
        own = update.state_file("")
        shared = own.with_name(sha256(json.dumps([*database_address(update.base), ""]).encode()).hexdigest() + ".json")
        ws.close()
        move(own, shared)
        # Снимок принимается при открытии, поэтому следующая правка не требует сверки с базой.
        ws = self.open(self.outside)
        self.wait(ws, key, "none")
        self.assertTrue(own.is_file())
        (self.root / MODULE).write_bytes(b"// 2")
        self.wait(ws, key, "pending")
        # Две базы по одному адресу: чей это был снимок, неизвестно.
        move(own, shared)
        self.change(ws, op="bind", owner="main", base=dict(self.base("Batch"), name="Second"))
        self.check(ws, key)
        self.assertEqual(self.wait(ws, key, "unknown")["groups"][0]["problem"], "missing")

    def test_older_snapshots_of_two_versions(self):
        ws, key = self.pair(self.outside)
        update = self.synchronize(ws, key)
        own = update.state_file("")
        shared = own.with_name(sha256(json.dumps([*database_address(update.base), ""]).encode()).hexdigest() + ".json")
        saved = json.loads(own.read_bytes())
        legacy = update.legacy_file("")
        ws.close()
        move(own, shared)
        # Самый старый снимок остаётся на диске после переноса и описывает давнюю версию проекта.
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(json.dumps(saved | dict(files=saved["files"] | {MODULE: "0" * 64})), "utf8")
        ws = self.open(self.outside)
        self.wait(ws, key, "none")

    def test_unreadable_sources(self):
        ws, key = self.pair()
        with patch("source_guard.project_hashes", side_effect=ValueError("test")):
            ws.sources.enqueue("main", None)
            self.assertEqual(self.wait(ws, key, "unknown")["groups"][0]["problem"], "failed")
        ws.sources.enqueue("main", None)
        self.wait(ws, key, "none")

    def test_events_are_merged(self):
        ws, key = self.pair()
        status, calls = ws.base_status, []
        refresh = status.refresh

        def count(*args):
            calls.append(args[0])
            refresh(*args)

        with patch.object(BaseStatus, "quiet", 0.7), patch.object(status, "refresh", count):
            revision = status.revision
            for _ in range(100):
                ws.bases_changed("main")
            self.assertEqual(status.revision, revision + 1)
            self.wait(ws, key, "none")
        self.assertEqual(calls, [key])
        # Повторная сверка без изменений не запускает расчёт.
        ws.bases_changed("main", False)
        self.assertFalse(self.row(ws, key)["calculating"])
        # Непрерывный поток событий не откладывает расчёт дольше предела.
        with patch.object(BaseStatus, "quiet", 60), patch.object(BaseStatus, "limit", 0.1):
            ws.bases_changed("main")
            self.wait(ws, key, "none")

    @contextmanager
    def interrupted(self, ws, action):
        """Change something after the comparison. Collect the published state seen by every comparison."""
        status, seen = ws.base_status, []
        compare = status.compare

        def late(*args):
            result = compare(*args)
            seen.append(status.results[args[0]["id"]]["state"])
            if len(seen) == 1:
                action()
            return result

        with patch.object(status, "compare", late):
            yield seen

    def test_outdated_result_is_dropped(self):
        ws, key = self.pair()
        module = self.root / MODULE
        original = module.read_bytes()

        def undo():
            version = ws.sources.version("main")
            module.write_bytes(original)
            self.until(lambda: ws.sources.version("main") > version)

        for title, action in (("sources", undo), ("snapshot", lambda: self.synchronize(ws, key))):
            with self.subTest(title), self.interrupted(ws, action) as seen:
                module.write_bytes(b"// 2")
                self.until(lambda: len(seen) > 1)
                self.wait(ws, key, "none")
                self.assertEqual(set(seen), {"none"})

    def test_running_operation_postpones_the_calculation(self):
        ws, key = self.pair()
        release = threading.Event()
        self.addCleanup(release.set)
        self.hold = "Batch", release
        self.check(ws, key)
        version = ws.sources.version("main")
        with patch.object(ws.base_status, "compare") as compare:
            (self.root / MODULE).write_bytes(b"// 2")
            self.until(lambda: ws.sources.version("main") > version and self.row(ws, key)["calculating"]
                       and not ws.base_status.dirty)
            self.synchronize(ws, key)
            compare.assert_not_called()
        self.assertTrue(self.row(ws, key)["calculating"])
        release.set()
        self.wait(ws, key, "none")

    def test_close_during_a_calculation(self):
        ws, key = self.pair()
        status, entered = ws.base_status, threading.Event()
        compare = status.compare

        def slow(*args):
            entered.set()
            self.until(lambda: status.stopped)
            return compare(*args)

        with patch.object(status, "compare", slow):
            ws.bases_changed()
            self.assertTrue(entered.wait(8))
            revision = status.revision
            ws.close()
        self.assertFalse(status.worker.is_alive())
        self.assertEqual(status.revision, revision)

    def test_removed_base_is_forgotten(self):
        ws, key = self.pair()
        other = self.bind(ws, "Other")
        self.wait(ws, other, "unknown")
        self.change(ws, op="unbind", id=key)
        self.until(lambda: key not in ws.base_status.results)
        self.assertEqual([b["applicationId"] for b in ws.base_status.view()["bases"]], [other])

    def test_removing_the_only_base_frees_its_list(self):
        ws, key = self.pair()
        write(self.root, MODULE, "// 2")
        self.wait(ws, key, "pending")
        status = ws.base_status
        self.assertTrue(status.lists[key])
        known, revision = set(status.structure.known), status.revision
        self.change(ws, op="unbind", id=key)
        self.until(lambda: not status.lists and not status.results and not status.snapshots and not status.calculating)
        self.assertGreater(status.revision, revision)
        # Описания пригодятся, если базу подключат снова.
        self.assertGreaterEqual(status.structure.known, known)

    def test_panel(self):
        ws = self.open(self.outside)
        keys = {name: self.bind(ws, name) for name in ("Same", "New", "Busy")}
        keys |= {name: self.bind(ws, name, **values) for name, (_, values) in MODES.items()}
        for name, key in keys.items():
            if name != "New":
                self.synchronize(ws, key)
        self.check(ws, keys["Same"])
        self.wait(ws, keys["Busy"], "none")
        release = threading.Event()
        self.addCleanup(release.set)
        self.hold = "Busy", release
        self.check(ws, keys["Busy"])
        (self.root / MODULE).write_bytes(b"// 2")
        self.wait(ws, keys["Batch"], "pending")
        self.synchronize(ws, keys["Same"])
        self.check(ws, keys["Same"], command="update", syncMode="compare")
        self.wait(ws, keys["Same"], "none")
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(20000)
                page.goto(f"http://127.0.0.1:{server.server_port}")
                self.panel(page, release)
                self.pending_apply(page, ws, keys["Batch"])
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def pending_apply(self, page, ws, key):
        update = self.synchronize(ws, key)
        update.baselines[""] = update.saved("")
        update.inputs[""] = update.baselines[""]["files"]
        update.loaded("")
        ws.bases_changed()
        text = "Загружено, но не применено к базе"
        button = self.icon(page, "Batch", text)
        expect(button).to_be_visible()
        button.click()
        dialog = page.locator("#wsDialog")
        expect(dialog.locator(".wsSummary")).to_have_text(text)
        expect(dialog.locator(".wsSummary")).to_be_visible()
        expect(dialog.locator(".wsProject > summary")).not_to_contain_text(text)
        expect(dialog.locator(".wsClean")).to_have_count(0)
        self.screenshot(page, "loaded")
        write(self.root, MODULE, "// 3")
        expect(dialog.locator(".wsSummary")).to_have_text(text + ". Ожидают изменения: 1")
        expect(dialog.locator(".wsChanges summary")).to_be_visible()

    def icon(self, page, name, text):
        return page.get_by_role("button", name=f'Файловая база "{name}" · {text}', exact=True)

    def screenshot(self, page, name):
        if folder := os.environ.get("BT_SCREENSHOTS"):
            for theme in ("dark", "light"):
                page.emulate_media(color_scheme=theme)
                page.screenshot(path=str(Path(folder) / f"base-status-{name}-{theme}.png"))

    def panel(self, page, release):
        pending = "Ожидают изменения: 1"
        missing = "Состояние неизвестно: база ещё не обновлялась через IDE"
        for name, text in {"Same": "Изменений к обновлению нет", "Batch": pending, "Agent": pending, "Ibcmd": pending,
                           "Ibsrv": pending, "New": missing, "Busy": "Рассчитываем изменения…"}.items():
            expect(self.icon(page, name, text)).to_be_visible()
        self.screenshot(page, "panel")
        release.set()
        expect(self.icon(page, "Busy", pending)).to_be_visible()

        # Мышь, клавиатура и возврат фокуса.
        dialog, button = page.locator("#wsDialog"), self.icon(page, "Ibcmd", pending)
        button.click()
        self.assertIn("автономный сервер (ibsrv)", dialog.locator(".wsSummary").get_attribute("title"))
        expect(dialog.locator("dd")).to_have_text(["0", "1", "0"])
        expect(page.locator("#wsApply")).to_be_hidden()
        self.screenshot(page, "window")
        for key in ("Enter", "Space"):
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            expect(button).to_be_focused()
            page.keyboard.down(key)
            if key == "Space":
                # Браузер открывает окно на отпускании пробела. Между событиями пришёл ответ о ходе операции.
                page.evaluate("fetch('/api/progress').then(r => r.json()).then(value => projects.progress(value))")
            page.keyboard.up(key)
            expect(dialog).to_be_visible()

        # Окно открыли снова раньше, чем пришло событие о закрытии.
        page.evaluate("""async () => {
            const dialog = document.getElementById("wsDialog");
            const closed = new Promise(resolve => dialog.addEventListener("close", resolve, { once: true }));
            const app = document.getElementById("wsBaseStatus").dataset.app;
            dialog.close();
            document.querySelector(`.wsApp[data-app="${app}"] .wsBase`).click();
            await closed;
        }""")
        expect(dialog).to_be_visible()

        # Перерисовка строк при открытом окне и без него не теряет фокус.
        redraw = "projects.focus(projects.nodes[0], true)"
        page.evaluate(redraw)
        page.keyboard.press("Escape")
        expect(button).to_be_focused()
        for _ in range(2):
            page.evaluate("document.activeElement.previous = true")
            page.evaluate(redraw)
            self.assertFalse(page.evaluate("!!document.activeElement.previous"))
            self.assertTrue(page.evaluate("!!document.activeElement.closest('#wsApps .wsApp')"))
            page.keyboard.press("Tab")
        button.click(button="right")
        expect(page.get_by_role("menuitem", name="Обновить", exact=True)).to_be_visible()
        page.keyboard.press("Escape")

        # Открытое окно следует за расчётом.
        self.icon(page, "Batch", pending).click()
        expect(dialog.locator(".wsChanges summary")).to_be_visible()
        self.assertIn("агент Конфигуратора", dialog.locator(".wsSummary").get_attribute("title"))
        write(self.root, MODULE, "// 1")
        expect(dialog.locator(".wsSummary")).to_have_text("Изменений к обновлению нет")
        expect(dialog).not_to_contain_text("Проект совпадает")
        expect(dialog.locator(".wsProject svg.Configuration")).to_be_visible()
        expect(dialog.locator("dd")).to_have_count(0)
        self.screenshot(page, "empty")
        page.keyboard.press("Escape")
        expect(self.icon(page, "Batch", "Изменений к обновлению нет")).to_be_focused()


if __name__ == "__main__":
    unittest.main()
