"""Removal must leave unrelated, protected and partially archived sources intact."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path[:0] = ["tests", "ZCode/packages/desktop/one-c"]
from check_forms import descriptor, name, project, write
from metadata import Dump
from object_removal import ObjectTarget
from projects import Workspace
from sources import identify
from storage import move_verified
from test_mcp_extension import support


class RemovalSafety(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / name()

    def attach(self, source):
        area = self.base / "Workspace"
        area.mkdir()
        ws = Workspace(Dump(area), self.base / "profile/workspaces/test.json")
        self.addCleanup(ws.close)
        ws.change(dict(op="import", root=str(self.base), items=[identify(self.base, source)], revision=0))
        return ws

    def test_external_next_to_configuration(self):
        external = self.root.with_suffix(".xml")
        write(self.base, external.name, descriptor("ExternalDataProcessor", self.root.name))
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        module = self.root / "Ext/SessionModule.bsl"
        write(self.root, module, "// keep")
        ws = self.attach(external)
        with self.assertRaisesRegex(ValueError, "Configuration.xml"):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.change(dict(op="detach", revision=1, id="main"))
        self.assertTrue(external.is_file())
        self.assertEqual(module.read_text("utf-8-sig"), "// keep")

    def test_replaced_dump(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", self.root.name))
        ws = self.attach(self.root)
        replacement = descriptor("Configuration", self.root.name)
        write(self.root, "Configuration.xml", replacement)
        with self.assertRaisesRegex(ValueError, "UUID"):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.change(dict(op="detach", revision=1, id="main"))
        self.assertEqual((self.root / "Configuration.xml").read_text("utf-8-sig"), replacement)

    def test_protected_form_without_index(self):
        data = project(self.root)
        rel = f"Documents/{data['doc']}.xml"
        support(self.root, data["path"] + ".xml", 0)
        dump = Dump(self.root)
        raw = dump.path(rel).read_bytes()
        self.assertFalse(dump.support.names)
        args = dump, rel, raw, {}, dump.support, dump.permission(rel, raw)[0]
        ObjectTarget(*args, search=True)
        with self.assertRaisesRegex(ValueError, "вложенного объекта"):
            ObjectTarget(*args)

    def test_interrupted_move(self):
        # The nested directory is retired before the top-level file, in either directory order.
        source = self.root / "Object"
        nested = Path("Forms/Item/Ext/Form.xml")
        write(source, nested, "<Form/>")
        held = source / "Item.xml"
        write(source, held, "keep")
        archive = Path(self.enterContext(TemporaryDirectory(dir=os.getenv("RUNNER_TEMP")))).resolve()
        target = archive / "Object"
        stat, unlink = Path.stat, Path.unlink

        def other_volume(path, **kwargs):
            info = stat(path, **kwargs)
            if path == archive:
                return os.stat_result((*info[:2], info.st_dev + 1, *info[3:]))
            return info

        def remove(path, **kwargs):
            if path == held:
                self.assertFalse((source / nested.parent).exists())
                if os.name != "nt":
                    raise PermissionError("busy")
            unlink(path, **kwargs)

        if archive.stat().st_dev == source.stat().st_dev:
            self.enterContext(patch.object(Path, "stat", other_volume))
        with held.open("rb"), patch.object(Path, "unlink", remove), self.assertRaises(PermissionError):
            move_verified(source, target)
        self.assertEqual((target / nested).read_text("utf-8-sig"), "<Form/>")
        self.assertEqual((source / nested).read_text("utf-8-sig"), "<Form/>")
        self.assertEqual(held.read_text("utf-8-sig"), "keep")
