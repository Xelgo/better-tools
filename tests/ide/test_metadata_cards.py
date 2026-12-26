"""Metadata cards and explicit role permissions on disposable Designer files."""

import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c")]
from check_forms import descriptor, write
import app
import metadata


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
