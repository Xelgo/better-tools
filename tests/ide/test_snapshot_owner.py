"""Every application keeps its own snapshot of each project. The base is a folder of sources and 1C never starts."""

import json
import unittest
from hashlib import sha1, sha256
from pathlib import Path
from shutil import copyfile, copytree
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid4, uuid5
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import test_base_connection as connection
from check_forms import descriptor as metadata, write
from incremental import VersionIndex
from infobase_sync import Update, database_address
from platform_execution import DesignerBatch
from process_log import PlatformFailure

MODULE = "Catalogs/Товары/Ext/ObjectModule.bsl"
OTHER = "Catalogs/Склады/Ext/ObjectModule.bsl"
EXTENSION = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
ADDON = "Дополнение"
LOCAL, REMOTE = "// правка проекта", "// правка другого разработчика"


class Base:
    """What 1C would do with one base: versions, exports and loads of the main configuration and extensions."""

    def __init__(self, trees):
        self.trees = trees
        self.loads = []

    def rows(self, name):
        tree, rows = self.trees[name], {}
        for path in sorted(p for p in tree.rglob("*") if p.is_file()):
            rel = path.relative_to(tree).as_posix()
            if rel.endswith(".xml"):
                item, = ET.parse(path).getroot()
                title, uid = item.tag + "." + item.findtext("Properties/Name"), item.get("uuid")
            else:
                title, uid = f"Catalog.{rel.split('/')[1]}.ObjectModule", str(uuid5(NAMESPACE_URL, rel))
            rows[rel] = (title, uid, sha1(path.read_bytes()).hexdigest())
        return rows

    def index(self, name):
        entries = "".join(f'<Metadata name="{title}" id="{uid}" configVersion="{version}"/>'
                          for title, uid, version in self.rows(name).values())
        return f"<ConfigDumpInfo><ConfigVersions>{entries}</ConfigVersions></ConfigDumpInfo>"

    def generation(self, folder, base, name, *args, **options):
        if name not in self.trees:
            raise PlatformFailure("missing", "", reason="ExtensionNotFound")
        return sha1(self.index(name).encode()).hexdigest()

    def export(self, folder, base, output, *, index=False, extension="", on_return=None):
        if index:
            output.mkdir()
        else:
            copytree(self.trees[extension], output)
        (output / "ConfigDumpInfo.xml").write_text(self.index(extension), "utf-8-sig")
        on_return(0)

    def delta(self, folder, base, output, name, previous, on_return):
        known = VersionIndex(previous).rows
        output.mkdir()
        for rel, (title, uid, version) in self.rows(name).items():
            if known.get(uid) != (title, version):
                (output / rel).parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.trees[name] / rel, output / rel)
        (output / "ConfigDumpInfo.xml").write_text(self.index(name), "utf-8-sig")
        on_return(0)

    def run(self, folder, base, common, title, flags, activity, event):
        if flags[0] == "/LoadConfigFromFiles":
            name = flags[flags.index("-Extension") + 1] if "-Extension" in flags else ""
            with ZipFile(flags[flags.index("-Archive") + 1]) as archive:
                self.loads.append((name, sorted(archive.namelist())))
                archive.extractall(self.trees[name])
        activity.returned(0)
        return [title]


class SnapshotOwner(unittest.TestCase):
    for name in ("workspace", "change", "base", "until"):
        locals()[name] = getattr(connection.BaseConnection, name)
    del name

    def setUp(self):
        connection.BaseConnection.setUp(self)
        self.root = self.sources("Исходники", "")
        self.addon = self.sources("Расширение", EXTENSION)
        self.db = Base({"": copytree(self.root, self.folder / "tree"), ADDON: copytree(self.addon, self.folder / "addon")})
        for target, value in {
            "project_setup.generation_id": self.db.generation, "infobase_sync.generation_id": self.db.generation,
            "project_setup.export": self.db.export, "infobase_sync.export": self.db.export,
            "infobase_sync.export_delta": self.db.delta,
        }.items():
            self.enterContext(patch(target, value))
        self.enterContext(patch.object(DesignerBatch, "run", lambda _, *args: self.db.run(*args)))

    def sources(self, folder, properties):
        root = self.folder / folder
        write(root, "Configuration.xml", metadata("Configuration", ADDON if properties else "Основа",
                                                  "<Catalog>Товары</Catalog><Catalog>Склады</Catalog>", properties))
        for name in ("Товары", "Склады"):
            write(root, f"Catalogs/{name}.xml", metadata("Catalog", name))
            write(root, f"Catalogs/{name}/Ext/ObjectModule.bsl", "// 1")
        return root

    def bind(self, ws, name="Первое", owner="main"):
        return self.change(ws, op="bind", owner=owner, base=dict(self.base("db"), name=name))["apps"][-1]["id"]

    def finish(self, ws):
        self.until(lambda: not ws.busy())
        return ws.platform.progress

    def update(self, ws, key):
        """Returns the final state and what was loaded into the base."""
        self.db.loads.clear()
        self.change(ws, op="run", command="update", id=key, confirm=key)
        job = self.finish(ws)
        return job["state"], list(self.db.loads)

    def synchronized(self, ws, *names):
        keys = [self.bind(ws, name) for name in names or ("Первое",)]
        for key in keys:
            self.assertEqual(self.update(ws, key)[0], "done")
            self.assertEqual(self.update(ws, key), ("done", []))
        return keys

    def job(self, ws, key):
        return Update(ws, ws.require(ws.state["apps"], key), ws.state["projects"], {"command": "update"})

    def database(self, rel=MODULE, name=""):
        return (self.db.trees[name] / rel).read_text("utf-8-sig")

    def load(self, ws, **values):
        """Import from the base. Returns the new project."""
        target = self.folder / uuid4().hex
        target.mkdir()
        self.change(ws, **dict(dict(op="databaseImport", path=str(target), base=self.base("db"), extensions=[],
                                    label="Новый", bind=False), **values))
        job = self.finish(ws)
        self.assertEqual(job["state"], "done", job)
        return ws.state["projects"][-1]

    def test_import_into_another_project(self):
        for area, bind in ((self.outside, True), (self.outside, False), (None, False)):
            with self.subTest(outside=bool(area), bind=bind):
                if area:
                    area = area / str(bind)
                    area.mkdir()
                ws = self.workspace(area)
                key, = self.synchronized(ws)
                before = self.job(ws, key).state_file("").read_bytes()
                write(self.db.trees[""], MODULE, REMOTE)
                self.load(ws, bind=bind)
                self.assertEqual(self.update(ws, key), ("review", []))
                self.assertEqual(self.job(ws, key).state_file("").read_bytes(), before)
                self.assertEqual([row["file"] for row in ws.platform.review.rows], [MODULE])
                self.assertEqual(self.database(), REMOTE)
                if bind:
                    # У нового проекта свой снимок, и сверка ему не нужна.
                    self.assertEqual(self.update(ws, ws.state["apps"][-1]["id"]), ("done", []))
                ws.close()
                write(self.db.trees[""], MODULE, "// 1")

    def test_import_of_an_extension(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key, = self.synchronized(ws)
        targets = ws.state["apps"][0]["updates"]
        self.assertEqual(len(targets), 2)
        write(self.db.trees[ADDON], MODULE, REMOTE)
        self.load(ws, importConfiguration=False, owner="main", extensions=[dict(name=ADDON, label="Копия")])
        self.change(ws, op="updates", id=key, updates=targets)
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertEqual({row["file"] for row in ws.platform.review.rows}, {MODULE})
        self.assertEqual(self.database(name=ADDON), REMOTE)

    def test_applications_of_one_project(self):
        ws = self.workspace(self.outside)
        first, second = self.synchronized(ws, "Первое", "Второе")
        files = [self.job(ws, key).state_file("") for key in (first, second)]
        self.assertNotEqual(*files)
        saved = files[1].read_bytes()
        write(self.root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, first), ("done", [("", [MODULE])]))
        self.assertEqual(files[1].read_bytes(), saved)
        # Второе приложение видит новую версию базы, она совпадает с проектом.
        self.assertEqual(self.update(ws, second), ("done", []))
        self.assertNotEqual(files[1].read_bytes(), saved)
        # Новому приложению нечем подтвердить, что база ему известна.
        write(self.root, MODULE, LOCAL * 2)
        self.assertEqual(self.update(ws, self.bind(ws, "Третье")), ("review", []))
        self.assertEqual(self.database(), LOCAL)

    def test_binding_after_import(self):
        ws = self.workspace(self.outside)
        project = self.load(ws)
        root = Path(project["path"])
        first, second = (self.bind(ws, name, project["id"]) for name in ("Первое", "Второе"))
        write(root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, first), ("done", [("", [MODULE])]))
        # База изменилась после импорта. Для второго приложения точкой отсчёта остаётся импорт.
        write(self.db.trees[""], OTHER, REMOTE)
        self.assertEqual(self.update(ws, second), ("review", []))
        self.assertEqual([row["file"] for row in ws.platform.review.rows], [OTHER])
        self.assertEqual(self.database(OTHER), REMOTE)

    def shared(self, ws, key, folder="folder"):
        """Leave only the snapshot of an older version: one per base and extension name."""
        update = self.job(ws, key)
        own = update.state_file("")
        name = sha256(json.dumps([*database_address(update.base), ""]).encode()).hexdigest() + ".json"
        target = getattr(update, folder) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        own.replace(target)
        return own, target

    def test_snapshot_of_an_older_version(self):
        for folder in ("folder", "previous_folder"):
            with self.subTest(folder=folder):
                area = self.outside / folder
                area.mkdir()
                ws = self.workspace(area)
                key, = self.synchronized(ws)
                own, old = self.shared(ws, key, folder)
                self.assertEqual(self.update(ws, key), ("done", []))
                self.assertTrue(own.is_file())
                # Снимок обновил другой проект: версия базы в нём новая, а файлы проекта прежние.
                write(self.db.trees[""], MODULE, REMOTE)
                imported = self.load(ws)
                other = self.job(ws, self.bind(ws, "Другое", imported["id"]))
                own.replace(own.with_suffix(".old"))
                old.write_bytes(other.state_file("", "").read_bytes())
                self.change(ws, op="unbind", id=other.app["id"])
                self.assertEqual(self.update(ws, key), ("review", []))
                self.assertEqual(self.database(), REMOTE)
                ws.close()
                write(self.db.trees[""], MODULE, "// 1")

    def test_older_snapshot_of_two_applications(self):
        ws = self.workspace(self.outside)
        first, second = self.synchronized(ws, "Первое", "Второе")
        self.shared(ws, first)
        self.shared(ws, second)
        for key in (first, second):
            self.assertEqual(self.job(ws, key).saved(""), {})
        write(self.root, MODULE, LOCAL)
        self.assertEqual(self.update(ws, first), ("review", []))
        self.assertEqual(self.database(), "// 1")


if __name__ == "__main__":
    unittest.main()
