"""Metadata cards and explicit role permissions on disposable Designer files."""

import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c")]
from check_forms import descriptor, write
import app
import metadata
import predefined
import rights
import tree_properties


class Cards(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.dump = metadata.Dump(self.root)

    def configuration(self, children):
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт", children))

    def test_role_lookup(self):
        self.configuration("<Role>Другие</Role><Role>НетФайла</Role><Role>Просмотр</Role>")
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        write(self.root, "Roles/Другие/Ext/Rights.xml", "<Rights/>")
        write(self.root, "Roles/Просмотр/Ext/Rights.xml",
              "<Rights><object><name>catalog.ТОВары</name><right><name>Read</name>"
              "<value>true</value></right></object></Rights>")
        lock = threading.Lock()
        scope = "@" + "a" * 32 + "/"
        workspace = SimpleNamespace(resolve=lambda path: (self.dump, path, scope))
        request = app.Handler.__new__(app.Handler)
        request.server = SimpleNamespace(workspace=workspace, writer=lock)
        request.local = lambda: True
        request.path = "/api/relations/Role?path=Catalogs/Товары.xml"
        replies = []
        request.reply = replies.append
        parsed = []
        original = metadata.xml

        def parse(source):
            if isinstance(source, bytes) or source.name == "Rights.xml":
                parsed.append(lock.locked())
            return original(source)

        with patch.object(metadata, "xml", parse):
            request.do_GET()
        self.assertEqual(parsed, [False])
        self.assertEqual(replies, [dict(missing=1, items=[
            dict(name="Просмотр", target=scope + "Roles/Просмотр.xml", detail="Read — да")])])

    def role(self, members):
        self.configuration("<Role>Новая</Role>" + members)
        write(self.root, "Roles/Новая.xml", descriptor("Role", "Новая"))
        return rights.Rights(self.dump, "Roles/Новая/Ext/Rights.xml")

    def test_nested_subsystem(self):
        role = self.role("<Subsystem>Учёт</Subsystem>")
        path = "Subsystems/Учёт.xml"
        write(self.root, path, descriptor("Subsystem", "Учёт",
              "<Subsystem>НетФайла</Subsystem><Subsystem>Склад</Subsystem>"))
        child = "Subsystems/Учёт/Subsystems/Склад"
        write(self.root, child + ".xml", descriptor("Subsystem", "Склад", "<Subsystem>Приёмка</Subsystem>"))
        write(self.root, child + "/Subsystems/Приёмка.xml", descriptor("Subsystem", "Приёмка"))
        key = "Subsystem.Учёт.Subsystem.Склад.Subsystem.Приёмка"
        self.assertIn(key, rights.fields(self.dump, path))
        role.patch({key + "/View": True})
        self.assertTrue(role.assigned[key]["View"])
        with self.assertRaises(ValueError):
            role.patch({key + ".Subsystem.Лишняя/View": True})

    def test_standard_attributes(self):
        role = self.role("<Catalog>Товары</Catalog><DocumentJournal>Сводный</DocumentJournal>")
        path = "Catalogs/Товары.xml"
        table = "<TabularSection><Properties><Name>Цены</Name></Properties></TabularSection>"
        write(self.root, path, descriptor("Catalog", "Товары", table, "<DescriptionLength>0</DescriptionLength>"))
        write(self.root, "DocumentJournals/Сводный.xml", descriptor("DocumentJournal", "Сводный"))
        keys = ["Catalog.Товары.StandardAttribute.Code", "Catalog.Товары.TabularSection.Цены.StandardAttribute.LineNumber",
                "DocumentJournal.Сводный.StandardAttribute.Date"]
        role.patch({key + "/View": True for key in keys})
        self.assertEqual(set(role.assigned), set(keys))
        self.assertNotIn("Catalog.Товары.StandardAttribute.Description", rights.fields(self.dump, path))
        attrs = '<StandardAttributes><StandardAttribute name="Ref"/></StandardAttributes>'
        write(self.root, path, descriptor("Catalog", "Товары", properties=attrs))
        self.assertEqual(rights.fields(self.dump, path), ["Catalog.Товары.StandardAttribute.Ref"])

    def test_one_folder_level(self):
        self.configuration("<Catalog>Товары</Catalog>")
        path = "Catalogs/Товары/Ext/Predefined.xml"
        settings = ("<Hierarchical>true</Hierarchical><LimitLevelCount>true</LimitLevelCount>"
                    "<LevelCount>1</LevelCount><HierarchyType>HierarchyFoldersAndItems</HierarchyType>")
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", properties=settings))
        folder = dict(id=str(uuid4()), name="Группа", code="1", description="Группа", folder=True, parent="")
        item = dict(id=str(uuid4()), name="Товар", code="2", description="Товар", folder=False, parent=folder["id"])
        model = predefined.Predefined(self.dump, path)
        model.patch([folder, item])
        model.patch([dict(folder, description="Одежда"), item])
        self.assertEqual(model.rows[0]["description"], "Одежда")
        self.assertEqual(model.rows[1]["parent"], folder["id"])
        with self.assertRaisesRegex(ValueError, "глубин"):
            predefined.Predefined(self.dump, path).patch([folder, dict(item, folder=True)])
        with self.assertRaisesRegex(ValueError, "Цикл"):
            predefined.Predefined(self.dump, path).patch([dict(folder, parent=folder["id"])])
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", properties=settings.replace(
            "HierarchyFoldersAndItems", "HierarchyOfItems")))
        with self.assertRaisesRegex(ValueError, "глубин"):
            predefined.Predefined(self.dump, path).patch([dict(folder, folder=False), item])

    def test_characteristic_line_endings(self):
        self.configuration("<Catalog>Товары</Catalog>")
        path = "Catalogs/Товары.xml"
        source = "Catalog.Товары"
        ref = source + ".StandardAttribute.Ref"
        row = dict(types=source, values=source, KeyField=ref, ObjectField=ref, TypeField=ref, ValueField=ref)
        for line in ("\n", "\r\n"):
            with self.subTest(line=line):
                raw = descriptor("Catalog", "Товары", properties=line + "<Characteristics/>")
                self.dump.path(path).parent.mkdir(exist_ok=True)
                self.dump.path(path).write_bytes(raw.encode("utf-8-sig"))
                prop = tree_properties.Property(self.dump, path, "Characteristics")
                result = prop.characteristics([row, row])
                self.assertGreater(result.count(line.encode()), 10)
                self.assertNotIn(b"\n", result.replace(line.encode(), b""))
                self.assertNotIn(b"\r", result.replace(line.encode(), b""))
