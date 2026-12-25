"""The layout of the panels is read and saved under one lock: Windows cannot do both at once."""

import json
import os
from pathlib import Path
import sys
import threading
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import app
import check_forms
from storage import root_key

LAYOUT = dict(version=1, docks=dict(left=["navigator"], right=[], bottom=[], top=[]), sizes={}, flipped=[])


class LayoutRead(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(folder / "profile"), ONEC_NO_LSP="1"))
        root = folder / "Проект"
        check_forms.project(root)
        workspace = app.Workspace(app.Dump(root))
        self.addCleanup(workspace.close)
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = workspace, workspace.writer
        server.workspace_key, server.mcp_enabled = root_key(root), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"

    def layout(self, body=None):
        headers = {"Origin": self.origin, "X-1C-Editor": "1", "Content-Type": "application/json"}
        data = None if body is None else json.dumps(body).encode()
        with urlopen(Request(self.origin + "/api/layout", data=data, headers=headers), timeout=30) as response:
            return json.load(response)

    def test_save_waits_until_the_layout_is_read(self):
        self.assertIsNone(self.layout())
        self.layout(LAYOUT)
        opened, saved = threading.Event(), threading.Event()
        read_text = Path.read_text
        answers = []

        def slow(path, *args, **kwargs):
            if path.name != "layout.json":
                return read_text(path, *args, **kwargs)
            with path.open("rb") as file:
                opened.set()
                # Without the lock the save comes while the file is open, and Windows refuses to replace it.
                saved.wait(1)
                return file.read().decode("utf8")

        with patch.object(Path, "read_text", slow):
            reader = threading.Thread(target=lambda: answers.append(self.layout()))
            reader.start()
            self.addCleanup(reader.join)
            self.assertTrue(opened.wait(10))
            try:
                answer = self.layout(dict(LAYOUT, sizes=dict(left=300)))
            finally:
                saved.set()
            reader.join()

        self.assertEqual(answer, {"saved": True})
        self.assertEqual(answers, [LAYOUT])
        self.assertEqual(self.layout()["sizes"], {"left": 300})


if __name__ == "__main__":
    unittest.main()
