"""An interrupted save of several subsystems is offered for a rollback at the next start."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import test_subsystem_filter as fixture
import language
from metadata import Dump
import project_writes
from projects import Workspace
from storage import project_lock, workspace_scope
import subsystem_memberships

DOCUMENT = "Documents/Отгрузка.xml"
PARENT = "Subsystems/Продажи.xml"
CHILD = "Subsystems/Продажи/Subsystems/Опт.xml"


class SubsystemRecovery(unittest.TestCase):
    def test_interrupted_save(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        root = folder / "src"
        fixture.configuration(root, fixture.TREE, fixture.OBJECTS)
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(folder / "profile")))
        dump = Dump(root)
        workspace = Workspace(dump)
        self.addCleanup(workspace.close)
        before = {path: (root / path).read_bytes() for path in (PARENT, CHILD)}
        changes = [dict(name=name, include=include, revision=project_writes.digest(before[path]))
                   for name, include, path in (("Продажи", True, PARENT), ("Продажи.Опт", False, CHILD))]
        real, written = project_writes.put, []

        def crash(path, *args, **options):
            if written:
                raise KeyboardInterrupt
            real(path, *args, **options)
            written.append(path)

        raw = (root / DOCUMENT).read_bytes()
        with workspace_scope(workspace), project_lock(root), patch.object(project_writes, "put", crash):
            with language.using("en"), self.assertRaises(KeyboardInterrupt):
                subsystem_memberships.publish(dump, DOCUMENT, raw, raw, changes, dump.support)
        self.assertNotEqual(before, {path: (root / path).read_bytes() for path in before})

        [row] = project_writes.unfinished(workspace)
        self.assertEqual((row["title"], row["done"], row["total"]), ("Изменение подсистем объекта", 1, 2))
        with language.using("en"):
            [translated] = project_writes.unfinished(workspace)
            self.assertEqual(translated, dict(row, title="Change object subsystems"))
        server = workspace.language(dump)
        server.state = "ready"
        project_writes.finish(workspace, row)
        self.assertTrue(server.problems.metadata.dirty)
        self.assertIsNone(server.problems.worker)
        self.assertEqual(before, {path: (root / path).read_bytes() for path in before})
        self.assertEqual(project_writes.unfinished(workspace), [])


if __name__ == "__main__":
    unittest.main()
