"""The line number length of new and copied tabular parts follows the compatibility mode (#242)."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import descriptor, write
import app
import creation
from metadata import Dump, xml
from properties import inspect_xml

DOCUMENT = "Documents/Приход.xml"
MODE = "<CompatibilityMode>{}</CompatibilityMode>"
EXTENSION = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"


def lengths(dump, path=DOCUMENT):
    return [e.text for e in xml(dump.path(path).read_bytes()).iter("LineNumberLength")]


def added(name, **values):
    return dict(parent="0.0", kind="TabularSection", name=name, token=name, **values)


class LineNumbers(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))

    def dump(self, properties, base=None):
        """A configuration whose document has a tabular part with 9 digits already."""
        root = self.folder / str(uuid4())
        write(root, "Configuration.xml", descriptor("Configuration", "Учёт", "<Document>Приход</Document>", properties))
        part = (f'<TabularSection uuid="{uuid4()}"><Properties><Name>Товары</Name><Comment/>'
                "<LineNumberLength>9</LineNumberLength></Properties><ChildObjects/></TabularSection>")
        write(root, DOCUMENT, descriptor("Document", "Приход", part))
        dump = Dump(root)
        dump.base_dump = base
        return dump

    def save(self, dump, *add, changes=None):
        raw = dump.path(DOCUMENT).read_bytes()
        app.save(dump, dict(path=DOCUMENT, revision=app.revision(raw), structure=dict(add=list(add)),
                            changes=changes or {}))
        return lengths(dump)

    def test_added_and_copied_parts(self):
        for mode, digits in (("Version8_3_24", "5"), ("Version8_3_26", "5"), ("Version8_3_27", "9"),
                             ("Version8_5_1", "9"), ("DontUse", "9")):
            with self.subTest(mode=mode):
                dump = self.dump(MODE.format(mode))
                # The value already in the file stays.
                self.assertEqual(self.save(dump, added("Услуги"), added("Копия", copyFrom="Товары")),
                                 ["9", digits, digits])

    def test_extension_mode_then_the_main_one(self):
        old = self.dump(MODE.format("Version8_3_24"))
        own = "<ConfigurationExtensionCompatibilityMode>{}</ConfigurationExtensionCompatibilityMode>"
        for properties, digits in ((EXTENSION + own.format("Version8_3_27"), "9"), (EXTENSION, "5")):
            with self.subTest(properties=properties):
                self.assertEqual(self.save(self.dump(properties, old), added("Услуги")), ["9", digits])

    def test_copied_object(self):
        dump = self.dump(MODE.format("Version8_3_24"))
        creation.create(dump, dict(
            path="Configuration.xml", kind="Document", name="Расход", copyFrom="Приход",
            sourceRevision=app.revision(dump.path(DOCUMENT).read_bytes()),
            revision=app.revision(dump.path("Configuration.xml").read_bytes())), ValueError)
        self.assertEqual(lengths(dump, "Documents/Расход.xml"), ["5"])
        self.assertEqual(lengths(dump), ["9"])

    def test_card_takes_only_what_the_mode_allows(self):
        for mode, value, refused in (("Version8_3_24", "7", True), ("Version8_3_24", "5", False),
                                     ("Version8_3_27", "7", False)):
            with self.subTest(mode=mode, value=value):
                dump = self.dump(MODE.format(mode))
                raw = dump.path(DOCUMENT).read_bytes()
                part = next(n for n in inspect_xml(raw)["nodes"] if n["kind"] == "TabularSection")
                changes = {p["id"]: value for p in part["props"] if p["key"] == "LineNumberLength"}
                if refused:
                    with self.assertRaisesRegex(ValueError, "должна быть равна 5"):
                        self.save(dump, changes=changes)
                    self.assertEqual(dump.path(DOCUMENT).read_bytes(), raw)
                else:
                    self.assertEqual(self.save(dump, changes=changes), [value])


if __name__ == "__main__":
    unittest.main()
