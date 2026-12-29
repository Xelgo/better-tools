"""Database-only support transitions on disposable Designer sources."""

import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from app import save_support
from incoming import selected_files
from incremental import VersionIndex
from infobase_sync import Update
from metadata import Dump, Support
from metadata_merge import Comparison, RULES
from process_log import ProcessLog

ROOT = "11111111-1111-1111-1111-111111111111"
OBJ = "22222222-2222-2222-2222-222222222222"
OTHER = "33333333-3333-3333-3333-333333333333"
MODULE = "Catalogs/Items/Ext/ObjectModule.bsl"


def rules(mode=0, other=0):
    return (f'{{6,0,1,{ROOT},0,{ROOT},"1.0","Vendor","Sample",3,1,0,{ROOT},{ROOT},'
            f'{mode},0,{OBJ},{OBJ},{other},0,{OTHER},{OTHER},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}').encode()


class IncomingSupport(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.local, self.remote = base / "local", base / "remote"
        for folder in (self.local, self.remote):
            (folder / MODULE).parent.mkdir(parents=True)
            (folder / MODULE).write_bytes(b"// original")
            (folder / "Ext").mkdir()
            (folder / RULES).write_bytes(rules())
            (folder / "Configuration.xml").write_text(
                f'<MetaDataObject><Configuration uuid="{ROOT}"><Properties><Name>Sample</Name></Properties>'
                '<ChildObjects><Catalog>Items</Catalog></ChildObjects></Configuration></MetaDataObject>')
            (folder / "Catalogs/Items.xml").write_text(
                f'<MetaDataObject><Catalog uuid="{OBJ}"><Properties><Name>Items</Name></Properties>'
                '</Catalog></MetaDataObject>')
        self.project = dict(id="main", label="Test", path=str(self.local), kind="configuration")

    def compare(self, database=True, **kwargs):
        c = Comparison(1, "test")
        self.addCleanup(c.close)
        c.compare(self.project, self.remote, database=database, **kwargs)
        return c

    def add_common_module(self, name, uid="44444444-4444-4444-4444-444444444444"):
        base = f"CommonModules/{name}"
        descriptor, module = base + ".xml", base + "/Ext/Module.bsl"
        config = self.remote / "Configuration.xml"
        config.write_text(config.read_text().replace(
            "</ChildObjects>", f"<CommonModule>{name}</CommonModule></ChildObjects>"))
        (self.remote / module).parent.mkdir(parents=True)
        (self.remote / module).write_bytes(b"// incoming")
        (self.remote / descriptor).write_text(
            f'<MetaDataObject><CommonModule uuid="{uid}"><Properties><Name>{name}</Name></Properties>'
            '</CommonModule></MetaDataObject>')
        return descriptor, module

    def check_new_module(self, partial):
        descriptor, module = self.add_common_module("IncomingCode")
        paths = {"Configuration.xml", descriptor, module}
        options = {}
        if partial:
            (self.remote / RULES).unlink()
            options = dict(only=paths, baseline={RULES: sha256(rules()).hexdigest()})
        review = self.compare(**options)
        self.assertEqual({row["file"] for row in review.rows}, paths)
        for row in review.rows:
            self.assertFalse(row["locked"], row)
            self.assertEqual(review.members(row), [0, 1, 2])
            with self.assertRaises(ValueError):
                review.apply([i for i in review.members(row) if i != row["id"]])
        original = (self.remote / module).read_bytes()
        (self.remote / module).write_bytes(b"// stale")
        with self.assertRaises(ValueError):
            review.apply([0, 1, 2])
        self.assertFalse((self.local / descriptor).exists())
        (self.remote / module).write_bytes(original)
        self.assertEqual(self.compare(**options).apply([0, 1, 2]), 3)
        self.assertEqual((self.local / module).read_bytes(), original)
        self.assertFalse(self.compare(**options).rows)

    def test_new_common_module(self):
        self.check_new_module(False)

    def test_new_common_module_delta(self):
        with patch("metadata_merge.inventory", side_effect=AssertionError("unexpected full scan")):
            self.check_new_module(True)

    def test_common_module_selection_is_scoped(self):
        descriptor, module = self.add_common_module("FirstCode")
        empty, omitted = self.add_common_module("EmptyCode", "55555555-5555-5555-5555-555555555555")
        (self.remote / omitted).unlink()
        review = self.compare()
        selected = next(review.members(row) for row in review.rows if row["file"] == module)
        self.assertEqual(review.apply(selected), 3)
        self.assertTrue((self.local / descriptor).exists())
        self.assertFalse((self.local / empty).exists())
        self.assertNotIn("EmptyCode", (self.local / "Configuration.xml").read_text())
        remaining = self.compare()
        self.assertEqual(remaining.apply(remaining.members(remaining.rows[0])), 2)
        self.assertFalse((self.local / omitted).exists())
        self.assertFalse(self.compare().rows)

    def test_common_module_owner(self):
        descriptor, module = self.add_common_module("NewCode", OTHER)
        self.assertTrue(all(row["locked"] for row in self.compare(False).rows))
        review = self.compare()
        code = next(row for row in review.rows if row["file"] == module)
        self.assertTrue(code["exact"])
        with self.assertRaises(ValueError):
            review.apply(review.members(code), [dict(index=code["id"], text="manual")])
        path = self.remote / descriptor
        original = path.read_text()
        for old, new in [("NewCode", "OtherName"), ("CommonModule", "Catalog"), (OTHER, "bad")]:
            path.write_text(original.replace(old, new))
            self.assertTrue(all(row["locked"] for row in self.compare().rows))
        path.write_text(original)
        self.assertEqual(review.apply(review.members(code)), 3)
        path.write_text(original.replace(OTHER, ROOT))
        (self.remote / module).write_bytes(b"// changed")
        self.assertTrue(next(row for row in self.compare().rows if row["file"] == module)["locked"])

    def add_object(self, kind, folder, modules, uid):
        """A new object with a command and a template: every module of the kind, all in the base only."""
        name = "New" + kind
        base = f"{folder}/{name}"
        paths = {f"{base}/Ext/{module}.bsl" for module in modules}
        config = self.remote / "Configuration.xml"
        config.write_text(config.read_text().replace("</ChildObjects>", f"<{kind}>{name}</{kind}></ChildObjects>"))
        children = ""
        if kind in ("Catalog", "Document", "InformationRegister", "Report", "DataProcessor"):
            command = uid[:-4] + "cccc"
            children = (f'<ChildObjects><Command uuid="{command}"><Properties><Name>Run</Name></Properties></Command>'
                        '<Template>Print</Template></ChildObjects>')
            paths |= {f"{base}/Commands/Run/Ext/CommandModule.bsl", f"{base}/Templates/Print.xml",
                      f"{base}/Templates/Print/Ext/Template.xml"}
        for rel in paths:
            path = self.remote / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("<document/>" if rel.endswith("Template.xml") else "// incoming")
        if children:
            (self.remote / base / "Templates/Print.xml").write_text(
                f'<MetaDataObject><Template uuid="{uid[:-4]}dddd"><Properties><Name>Print</Name></Properties>'
                '</Template></MetaDataObject>')
        descriptor = self.remote / (base + ".xml")
        descriptor.parent.mkdir(exist_ok=True)
        descriptor.write_text(f'<MetaDataObject><{kind} uuid="{uid}"><Properties><Name>{name}</Name></Properties>'
                              f'{children}</{kind}></MetaDataObject>')
        return paths | {base + ".xml"}

    def set_rules(self, raw):
        for folder in (self.local, self.remote):
            (folder / RULES).write_bytes(raw)

    def test_new_own_objects(self):
        kinds = [
            ("Catalog", "Catalogs", ["ObjectModule", "ManagerModule"]),
            ("Document", "Documents", ["ObjectModule", "ManagerModule"]),
            ("InformationRegister", "InformationRegisters", ["RecordSetModule", "ManagerModule"]),
            ("AccumulationRegister", "AccumulationRegisters", ["RecordSetModule", "ManagerModule"]),
            ("Report", "Reports", ["ObjectModule", "ManagerModule"]),
            ("DataProcessor", "DataProcessors", ["ObjectModule", "ManagerModule"]),
            ("Constant", "Constants", ["ValueManagerModule", "ManagerModule"]),
            ("CommonCommand", "CommonCommands", ["CommandModule"]),
        ]
        paths = {"Configuration.xml"}
        for i, (kind, folder, modules) in enumerate(kinds):
            paths |= self.add_object(kind, folder, modules, f"44444444-4444-4444-4444-44444444{i:04}")
        for mode in (0, 1, 2):
            with self.subTest(mode=mode):
                self.set_rules(rules(mode))
                for database in (True, False):
                    review = self.compare(database)
                    self.assertEqual({row["file"] for row in review.rows}, paths)
                    self.assertEqual([row["file"] for row in review.rows if row["locked"]], [])
        # The whole configuration is closed by the vendor: nothing of it may change.
        self.set_rules(rules(1).replace(b"{6,0,", b"{6,1,"))
        self.assertTrue(Dump(self.local).support.locked)
        self.assertTrue(all(row["locked"] for row in self.compare(False).rows))
        self.set_rules(rules())
        review = self.compare()
        self.assertEqual(review.apply([row["id"] for row in review.rows]), len(paths))
        self.assertFalse(self.compare().rows)
        self.assertEqual((self.local / RULES).read_bytes(), rules())

    def test_owner_is_read_once(self):
        paths = self.add_object("Catalog", "Catalogs", ["ObjectModule", "ManagerModule"], OTHER)
        (self.remote / MODULE).write_bytes(b"// incoming")
        self.set_rules(rules(1, 1))
        read = Dump.owner_id
        for database in (True, False):
            with patch.object(Dump, "owner_id", autospec=True, side_effect=read) as calls:
                self.assertLessEqual(paths, {row["file"] for row in self.compare(database).rows})
            owners = [(call.args[0].root, call.args[1].rpartition("/Ext/")[0])
                      for call in calls.call_args_list if "/Ext/" in call.args[1]]
            self.assertIn((self.local, "Catalogs/Items"), owners)
            self.assertEqual(len(owners), len(set(owners)))
            # A new description is already in memory when its files are compared.
            self.assertFalse([folder for _, folder in owners if "NewCatalog" in folder])

    def test_unreadable_rules_close_everything(self):
        paths = self.add_object("Catalog", "Catalogs", ["ObjectModule"], "66666666-6666-6666-6666-666666666666")
        (self.remote / MODULE).write_bytes(b"// incoming")
        (self.local / RULES).write_bytes(b"{6,broken}")
        self.assertTrue(Dump(self.local).support.error)
        rows = self.compare(False).rows
        self.assertLessEqual(paths | {MODULE}, {row["file"] for row in rows})
        self.assertEqual([row["file"] for row in rows if not row["locked"]], [])

    def test_nested_closed_object(self):
        """An attribute of the vendor closes the description of an own object that comes or goes."""
        rel = "Catalogs/NewCatalog.xml"
        self.add_object("Catalog", "Catalogs", [], "66666666-6666-6666-6666-666666666666")
        path = self.remote / rel
        path.write_text(path.read_text().replace(
            "<ChildObjects>", f'<ChildObjects><Attribute uuid="{OTHER}"><Properties><Name>A</Name></Properties></Attribute>'))
        for sides in ((self.local, self.remote), (self.remote, self.local)):
            self.local, self.remote = sides
            self.project["path"] = str(self.local)
            for mode, closed in ((0, True), (1, False)):
                self.set_rules(rules(1, mode))
                row, = (row for row in self.compare(False).rows if row["file"] == rel)
                self.assertEqual(row["locked"], closed, (row["kind"], mode))

    def test_new_vendor_object_stays_closed(self):
        self.add_object("Document", "Documents", ["ObjectModule", "ManagerModule"], OTHER)
        closed = {"Documents/NewDocument.xml", "Documents/NewDocument/Ext/ObjectModule.bsl",
                  "Documents/NewDocument/Ext/ManagerModule.bsl"}
        self.assertLessEqual(closed, {row["file"] for row in self.compare(False).rows if row["locked"]})
        # The base may give such an object only as a whole file.
        self.assertLessEqual(closed, {row["file"] for row in self.compare().rows if row["exact"]})
        # An object without a descriptor has no known owner.
        (self.remote / "Documents/NewDocument.xml").unlink()
        self.assertTrue(all(row["locked"] for row in self.compare(False).rows
                            if row["file"].endswith("Module.bsl")))

    def test_new_module_and_command_of_existing_object(self):
        own = "66666666-6666-6666-6666-666666666666"
        manager, command = "Catalogs/Items/Ext/ManagerModule.bsl", "Catalogs/Items/Commands/Run/Ext/CommandModule.bsl"
        descriptor = self.remote / "Catalogs/Items.xml"
        descriptor.write_text(descriptor.read_text().replace("</Catalog>", '<ChildObjects><Command uuid="'
            '77777777-7777-7777-7777-777777777777"><Properties><Name>Run</Name></Properties></Command></ChildObjects></Catalog>'))
        for rel in (manager, command):
            (self.remote / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.remote / rel).write_bytes(b"// incoming")
        for mode, closed in ((0, True), (1, False), (2, False)):
            self.set_rules(rules(mode))
            rows = {row["file"]: row["locked"] for row in self.compare(False).rows}
            self.assertEqual((rows[manager], rows[command]), (closed, closed), mode)
        # The object is not in the delivery at all.
        self.set_rules(rules())
        for folder in (self.local, self.remote):
            path = folder / "Catalogs/Items.xml"
            path.write_text(path.read_text().replace(OBJ, own))
        review = self.compare()
        self.assertFalse(any(row["locked"] for row in review.rows))
        self.assertEqual(review.apply([row["id"] for row in review.rows]), 3)
        self.assertFalse(self.compare().rows)

    def test_exact_copy_only(self):
        (self.remote / MODULE).write_bytes(b"// incoming")
        self.assertTrue(self.compare(False).rows[0]["locked"])
        review = self.compare()
        self.assertTrue(review.rows[0]["exact"])
        self.assertFalse(review.rows[0]["locked"])
        with self.assertRaises(ValueError):
            review.apply([0], [dict(index=0, text="arbitrary")])
        self.assertEqual(review.apply([0]), 1)
        self.assertEqual((self.local / MODULE).read_bytes(), b"// incoming")
        self.assertEqual((self.local / RULES).read_bytes(), rules())
        self.assertFalse(self.compare().rows)

    def test_linked_mode_and_rollback(self):
        (self.remote / MODULE).write_bytes(b"// incoming")
        (self.remote / RULES).write_bytes(rules(2, 1))
        review = self.compare()
        row = next(r for r in review.rows if r["file"] == MODULE)
        self.assertEqual(len(review.members(row)), 2)
        with self.assertRaises(ValueError):
            review.apply([row["id"]])
        import project_writes
        original = project_writes.put
        def fail(path, old, data, **options):
            if path == self.local / RULES and data == rules(2):
                raise OSError("test")
            original(path, old, data, **options)
        with patch.object(project_writes, "put", fail), self.assertRaises(OSError):
            review.apply(review.members(row))
        self.assertEqual((self.local / MODULE).read_bytes(), b"// original")
        self.assertEqual((self.local / RULES).read_bytes(), rules())
        review = self.compare()
        self.assertEqual(review.apply(review.members(row)), 2)
        self.assertEqual((self.local / RULES).read_bytes(), rules(2))
        self.assertEqual(Dump(self.local).support.mode(OBJ), 2)

    def test_mode_only_and_stale(self):
        for mode in (1, 2, 0):
            (self.remote / RULES).write_bytes(rules(mode))
            review = self.compare()
            self.assertEqual(len(review.rows), 1)
            self.assertIn("Поддержка", review.rows[0]["path"])
            self.assertEqual(review.detail(0)["right"], review.rows[0]["right"])
            self.assertEqual(review.apply([0]), 1)
            self.assertEqual((self.local / RULES).read_bytes(), rules(mode))
        (self.remote / MODULE).write_bytes(b"// new")
        review = self.compare()
        (self.remote / RULES).write_bytes(rules(1))
        with self.assertRaises(ValueError):
            review.apply([0])
        (self.remote / RULES).write_bytes(rules(1).replace(b"Vendor", b"Other"))
        self.assertTrue(next(r for r in self.compare().rows if r["file"] == RULES)["locked"])

    def test_no_deliveries(self):
        from git_restore import check_support
        file = self.local / RULES
        marker = b"\xef\xbb\xbf{6,0,0,0,1,0}"
        file.write_bytes(marker)
        dump = Dump(self.local)
        details = dump.support_details()
        self.assertEqual(details["error"], "")
        self.assertFalse(details["present"])
        self.assertEqual(dump.permission(MODULE)[0], 2)
        check_support(dump, {MODULE: (b"// original", b"// edit")}, None)
        with self.assertRaises(ValueError):
            save_support(dump, dict(revision=details["revision"], changes={OBJ: 1}))
        (self.remote / RULES).unlink()
        (self.remote / MODULE).write_bytes(b"// incoming")
        for review in (self.compare(False), self.compare(), self.compare(only={MODULE}, baseline={})):
            self.assertEqual([row["file"] for row in review.rows], [MODULE])
            self.assertFalse(review.rows[0]["locked"])
        review.apply([0])
        self.assertEqual(file.read_bytes(), marker)
        self.assertEqual((self.local / MODULE).read_bytes(), b"// incoming")
        self.assertEqual(Support(marker[3:]).mode(OBJ), 2)
        for bad in (b"", marker[:-1], marker + b"x", b"{6,1,0,0,1,0}", b"{6,0,0,1,1,0}"):
            file.write_bytes(bad)
            self.assertTrue(dump.support.error)
            self.assertEqual(dump.permission(MODULE)[0], 0)
        file.write_bytes(rules().replace(b"{6,0,1,", b"{6,0,2,"))
        self.assertIn("нескольк", dump.support.error.lower())
        self.assertEqual(dump.permission(MODULE)[0], 0)

    def test_partial(self):
        def index(version):
            return VersionIndex(f'<ConfigDumpInfo><ConfigVersions><Metadata name="Configuration.Sample" '
                f'id="{ROOT}" configVersion="a"/><Metadata name="Configuration.Sample.ParentConfigurations" '
                f'id="delivery" configVersion="{version}"/></ConfigVersions></ConfigDumpInfo>')
        self.assertEqual(selected_files(self.remote, index(1), index(2)), {RULES})
        (self.remote / RULES).unlink()
        (self.remote / MODULE).write_bytes(b"// new")
        review = self.compare(only={MODULE}, baseline={RULES: sha256(rules()).hexdigest()})
        self.assertTrue(review.rows[0]["exact"])
        self.assertEqual(review.apply([0]), 1)
        self.assertEqual(Support((self.local / RULES).read_bytes()).mode(OBJ), 0)

    def test_delta_support_review_and_snapshot(self):
        root = self.local.parent
        workspace = SimpleNamespace(file=root / "ws.json", state={"revision": 1})
        app = dict(id="app", owner="main", updates=["main"],
                   base=dict(name="Test", kind="file", folder=str(root / "db")))
        update = Update(workspace, app, [self.project], dict(command="update", engine="ibcmd"))
        activity = ProcessLog(lambda _: None, "Test", 4)
        index = VersionIndex(f'<ConfigDumpInfo><ConfigVersions><Metadata name="Configuration.Sample" '
            f'id="{ROOT}" configVersion="a"/><Metadata name="Configuration.Sample.ParentConfigurations" '
            'id="delivery" configVersion="d1"/><Metadata name="Catalog.Items.ObjectModule" '
            'id="objectmodule" configVersion="m1"/></ConfigVersions></ConfigDumpInfo>')
        update.generations[""] = "a" * 40
        update.record("", index)
        def export(folder, base, output, name, previous, callback):
            (output / "Ext").mkdir(parents=True)
            (output / RULES).write_bytes(rules(2))
            (output / "ConfigDumpInfo.xml").write_text(index.text.replace("d1", "d2"))
        with patch("infobase_sync.generation_id", return_value="b" * 40), \
                patch("infobase_sync.export_delta", side_effect=export), patch("infobase_sync.export") as full:
            review = update.before(root, update.base, activity)
            self.addCleanup(review.close)
            full.assert_not_called()
            self.assertEqual(len(review.rows), 1)
            self.assertTrue(review.rows[0]["rule"])
            self.assertEqual(Dump(self.local).support.mode(OBJ), 0)
            review.apply([0])
        self.assertEqual(Dump(self.local).support.mode(OBJ), 2)
        # A local change of support after the previous snapshot invalidates reuse.
        update.indexes[""] = VersionIndex(index.text.replace("m1", "m2"))
        delta = root / "index-0"
        (delta / MODULE).parent.mkdir(parents=True)
        (delta / MODULE).write_bytes(b"// changed")
        with patch.object(update, "export_for_review") as export_full, \
                patch("infobase_sync.versions", return_value=update.indexes[""].version):
            _, paths = update.incoming_source(root, update.base, SimpleNamespace(folder=root), 0, "", activity)
            export_full.assert_called_once()
            self.assertIsNone(paths)

    def test_enable_editing_with_a_rule_for_objects(self):
        # The supplier has forbidden changes of the last object.
        closed = rules().replace(b"{6,0,1,", b"{6,1,1,").replace(f"0,0,{OTHER}".encode(), f"0,2,{OTHER}".encode())
        file = self.local / RULES
        cf = self.local / "Ext/ParentConfigurations/Sample.cf"
        cf.parent.mkdir()
        cf.write_bytes(b"delivery")

        def enable(**options):
            file.write_bytes(closed)
            dump = Dump(self.local)
            self.assertTrue(dump.support.locked)
            with patch("standalone.prepare_supplier"):
                return save_support(dump, dict(revision=dump.support.revision, action="enableEditing", **options), self.local)

        for options, modes in [({}, {ROOT: 1}), ({"objects": 0}, {ROOT: 1}), ({"objects": 1}, {ROOT: 1, OBJ: 1})]:
            self.assertEqual(enable(**options)["editableModes"], modes)
            saved = Support(file.read_bytes())
            self.assertEqual({uid: saved.rules[uid][0] for uid in saved.rules}, {ROOT: 1, OBJ: 0, OTHER: 0, **modes})
        for wrong in (2, -1, True, "1", None):
            with self.assertRaises(ValueError):
                enable(objects=wrong)
            self.assertEqual(file.read_bytes(), closed)

    def test_platform_xml_and_binary(self):
        path = "Catalogs/Items.xml"
        new = (self.remote / path).read_bytes().replace(b"<MetaDataObject>", b'<MetaDataObject version="2.20">')
        (self.remote / path).write_bytes(new)
        binary = "Catalogs/Items/Ext/Template.bin"
        for folder in (self.local, self.remote):
            (folder / binary).write_bytes(folder.name.encode())
        review = self.compare()
        self.assertEqual(len(review.rows), 2)
        self.assertTrue(all(r["exact"] and not r["locked"] for r in review.rows))
        self.assertEqual(review.apply([0, 1]), 2)
        self.assertEqual((self.local / path).read_bytes(), new)
        self.assertEqual((self.local / binary).read_bytes(), b"remote")
        self.assertFalse(self.compare().rows)
