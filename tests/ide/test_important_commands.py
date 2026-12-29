"""Command bar discovery on repeated form previews."""
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, write
from extension_forms import Preview
from metadata import Dump, xml
from test_mcp_extension import support


def catalog(root, name, command):
    children = (f"<Command><Properties><Name>{command}</Name><Group>FormCommandBarImportant</Group>"
                "</Properties></Command>") if command else ""
    write(root, f"Catalogs/{name}.xml", descriptor("Catalog", name, children))


def index(name):
    return (f'<ConfigDumpInfo><Metadata name="Catalog.{name}.Command.Print" '
            'id="00000000-0000-0000-0000-000000000001"/></ConfigDumpInfo>')


def replace(file, content):
    other = file.with_suffix(".new")
    write(file.parent, other.name, content)
    stamp = file.stat()
    os.utime(other, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    other.replace(file)


def keys(reader):
    return [row[0] for row in reader.important_commands()]


class ImportantCommands(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.dump = Dump(self.root)
        self.index = self.root / "ConfigDumpInfo.xml"
        self.cfg = self.root / "Configuration.xml"
        write(self.root, self.cfg.name, descriptor("Configuration", "Test", "<Catalog>A</Catalog>"))

    def test_mixed_cached_and_new_owners_keep_order(self):
        names = [f"Source{i}" for i in range(24)]
        for name in names:
            catalog(self.root, name, "Print")
        children = "".join(f"<Catalog>{name}</Catalog>" for name in names)
        write(self.root, self.cfg.name, descriptor("Configuration", "Test", children))
        expected = [f"Catalog.{name}.Command.Print" for name in names]
        self.assertEqual(keys(self.dump), expected)
        for i in range(0, len(names), 2):
            catalog(self.root, names[i], "Show")
            expected[i] = f"Catalog.{names[i]}.Command.Show"
        self.assertEqual(keys(self.dump), expected)

    def test_repeat(self):
        catalog(self.root, "A", "Print")
        for indexed in (False, True):
            with self.subTest(indexed=indexed):
                if indexed:
                    write(self.root, self.index.name, index("A"))
                self.assertEqual(keys(self.dump), ["Catalog.A.Command.Print"])
                with patch.object(Path, "open", autospec=True, side_effect=Path.open) as opened, \
                        patch.object(self.dump, "path", wraps=self.dump.path) as resolved:
                    self.assertEqual(keys(self.dump), ["Catalog.A.Command.Print"])
                self.assertEqual((opened.call_count, resolved.call_count), (0, 0))

    def test_index_replaced(self):
        for name in "AB":
            catalog(self.root, name, "Print")
        for rules in (False, True):
            with self.subTest(rules=rules):
                if rules:
                    support(self.root, "Catalogs/A.xml", 1)
                write(self.root, self.index.name, index("A"))
                self.assertEqual(keys(self.dump), ["Catalog.A.Command.Print"])
                replace(self.index, index("B"))
                self.assertEqual(keys(self.dump), ["Catalog.B.Command.Print"])

    def test_index_busy_once(self):
        for name in "AB":
            catalog(self.root, name, "Print")
        rows = index("A").replace("</ConfigDumpInfo>", "") + index("B").replace("<ConfigDumpInfo>", "")
        write(self.root, self.index.name, rows)
        read, failed = Path.open, []

        def busy(file, *args, **kwargs):
            if file == self.index and not failed:
                failed.append(file)
                raise PermissionError
            return read(file, *args, **kwargs)

        with patch.object(Path, "open", busy):
            self.assertEqual(keys(self.dump), ["Catalog.A.Command.Print"])
            self.assertEqual(keys(self.dump), ["Catalog.A.Command.Print", "Catalog.B.Command.Print"])
        self.assertTrue(failed)

    @unittest.skipIf(os.name == "nt", "a link needs a privilege in Windows")
    def test_description_outside_the_project(self):
        with TemporaryDirectory() as other:
            catalog(Path(other), "A", "Print")
            (self.root / "Catalogs").mkdir()
            (self.root / "Catalogs/A.xml").symlink_to(Path(other).resolve() / "Catalogs/A.xml")
            self.assertEqual(keys(self.dump), [])

    def test_partial_export_and_broken_index(self):
        write(self.root, self.index.name, "<broken>")
        self.assertEqual(keys(self.dump), [])
        catalog(self.root, "A", "Print")
        self.assertEqual(keys(self.dump), ["Catalog.A.Command.Print"])
        catalog(self.root, "B", "")
        replace(self.cfg, descriptor("Configuration", "Test", "<Catalog>B</Catalog>"))
        self.assertEqual(keys(self.dump), [])
        catalog(self.root, "B", "Show")
        self.assertEqual(keys(self.dump), ["Catalog.B.Command.Show"])
        (self.root / "Catalogs/B.xml").rename(self.root / "removed.xml")
        self.assertEqual(keys(self.dump), [])

    def test_extension_and_base(self):
        extra = self.root / "extension"
        write(extra, self.cfg.name, self.cfg.read_text("utf-8-sig"))
        catalog(self.root, "A", "Print")
        catalog(extra, "A", "Show")
        view = Preview(Dump(extra), (self.dump, b"<Form/>"), xml(b"<Form><BaseForm/></Form>"))
        self.assertEqual(keys(view), ["Catalog.A.Command.Print", "Catalog.A.Command.Show"])
        catalog(self.root, "A", "")
        self.assertEqual(keys(view), ["Catalog.A.Command.Show"])
        catalog(extra, "A", "Export")
        self.assertEqual(keys(view), ["Catalog.A.Command.Export"])
