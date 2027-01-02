"""MCP revision conflicts report the current saved module, never the editor draft."""

from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from test_mcp_modules import McpArea, app, descriptor, method, write

MODULE = "Documents/Реклама/Ext/ObjectModule.bsl"


class ModuleConflict(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "Учёт"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт", "<Document>Реклама</Document>"))
        write(self.root, "Documents/Реклама.xml", descriptor("Document", "Реклама"))
        self.attach("configuration", self.root)
        self.file = self.root / MODULE

    def read(self, **args):
        return self.ask("read_module_source", "Учёт", modulePath=MODULE, **args)

    def reject(self, revision):
        reply = self.ask("write_module_source", "Учёт", modulePath=MODULE, revision=revision, source="// Запрос")
        details = json.loads(reply["error"])
        self.assertEqual(details["suppliedRevision"], revision)
        self.assertIn("read_module_source", details["error"])
        self.assertNotIn("Запрос", reply["error"])
        return details

    def test_missing_then_empty(self):
        absent = self.read()
        self.assertEqual((absent["fileExists"], absent["sourceOrigin"], absent["source"]), (False, "missing", ""))
        self.assertTrue(absent["revision"].startswith("missing:"))
        conflict = self.reject("missing:wrong")
        self.assertFalse(conflict["fileExists"])
        self.assertEqual(conflict["currentRevision"], absent["revision"])
        self.assertFalse(self.file.exists())

        write(self.root, MODULE, "")
        conflict = self.reject(absent["revision"])
        empty = self.read()
        self.assertEqual((empty["fileExists"], empty["sourceOrigin"], empty["source"]), (True, "disk", ""))
        self.assertEqual(conflict["currentRevision"], empty["revision"])
        self.assertEqual(conflict["tabs"], [])
        self.assertEqual(empty["textSha256"], sha256(b"").hexdigest())
        self.assertEqual(self.text(self.root, MODULE), "")
        saved = self.ask("write_module_source", "Учёт", modulePath=MODULE, revision=empty["revision"], source="// Записано")
        self.assertEqual(saved["revision"], self.read()["revision"])

    def test_change_during_publication(self):
        first = method("Первый")
        write(self.root, MODULE, first)
        initial = self.read()
        neighbor = method("Второй")
        commit = app.commit

        def concurrent(*args, **kwargs):
            write(self.root, MODULE, first + neighbor)
            return commit(*args, **kwargs)

        with patch.object(app, "commit", side_effect=concurrent) as publish:
            conflict = self.reject(initial["revision"])
            publish.assert_called_once()
        current = self.read()
        self.assertEqual(conflict["currentRevision"], current["revision"])
        self.assertEqual(current["source"], first + neighbor)
        replacement = method("Первый", "    Возврат;\n")
        reply = self.ask("edit_module_method", "Учёт", modulePath=MODULE, revision=current["revision"],
                         action="replace", name="Первый", source=replacement)
        self.assertIn("revision", reply)
        self.assertEqual(self.text(self.root, MODULE), replacement + neighbor)

    def test_draft_compared_with_whole_text(self):
        saved = method("Первый") + method("Второй")
        write(self.root, MODULE, saved)
        with self.page() as page:
            self.open_module(page, MODULE)
            doc = self.read(endLine=1)
            self.assertEqual(doc["source"], saved.splitlines()[0])
            self.assertEqual(doc["textSha256"], sha256(saved.encode()).hexdigest())
            self.assertEqual([tab["state"] for tab in doc["tabs"]], ["current"])
            page.evaluate("editor.setValue('// Черновик')")
            page.wait_for_function("active.dirty")
            conflict = self.reject("missing:wrong")
            self.assertNotIn("Черновик", json.dumps(conflict, ensure_ascii=False))
            self.assertEqual([tab["state"] for tab in conflict["tabs"]], ["edited"])
            self.assertEqual(self.read()["tabs"], conflict["tabs"])
            result = self.ask("read_methods", "Учёт", items=[dict(modulePath=MODULE, methods=["Первый"])])
            item, = result["items"]
            self.assertEqual(item["tabs"], conflict["tabs"])
            self.assertEqual(item["methods"][0]["source"], method("Первый").strip())
            self.assertTrue(page.evaluate("active.dirty"))
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.assertEqual(self.text(self.root, MODULE), saved)


if __name__ == "__main__":
    unittest.main()
