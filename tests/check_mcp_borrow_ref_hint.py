"""Regression for reference type errors over real MCP stdio.

Run with the desktop Node dependencies installed: python -B tests/check_mcp_borrow_ref_hint.py
"""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_metadata_scenarios import APP, MCP
from check_forms import descriptor, name, write
from metadata import Dump, xml
from projects import Workspace
from storage import is_service_path, runtime


class BorrowReferenceHint(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.area, self.main, self.other, self.extension = (root / name() for _ in range(4))
        self.area.mkdir()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_NO_LSP="1"))
        self.reference, self.unrelated, self.orphan = (name() for _ in range(3))
        for folder, catalog in ((self.main, self.reference), (self.other, self.unrelated)):
            write(folder, "Configuration.xml", descriptor("Configuration", folder.name, f"<Catalog>{catalog}</Catalog>"))
            write(folder, f"Catalogs/{catalog}.xml", descriptor("Catalog", catalog))
        write(self.main, f"Catalogs/{self.orphan}.xml", descriptor("Catalog", self.orphan))
        self.document, self.new_field, self.existing = (name() for _ in range(3))
        write(self.extension, "Configuration.xml", descriptor(
            "Configuration", self.extension.name, properties="<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        workspace = Workspace(Dump(self.area))
        try:
            # The global main project has the unrelated catalog. The extension belongs to a second configuration.
            for folder in (self.other, self.main):
                workspace.change(dict(op="project", revision=workspace.state["revision"],
                                      kind="configuration", path=str(folder)))
            workspace.change(dict(op="project", revision=workspace.state["revision"], kind="extension",
                                  path=str(self.extension), owner=workspace.state["projects"][-1]["id"]))
        finally:
            workspace.close()

    def mcp(self, root):
        proc = self.enterContext(subprocess.Popen(["node", APP / "mcp.mjs", root], stdin=subprocess.PIPE,
                                                 stdout=subprocess.PIPE, encoding="utf8"))

        def stop():
            proc.stdin.close()
            try:
                self.assertEqual(proc.wait(timeout=15), 0)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise

        self.addCleanup(stop)
        return MCP(proc)

    def snapshot(self):
        folders = (self.main, self.other, self.extension)
        return {file: file.read_bytes() for folder in folders for file in folder.rglob("*")
                if file.is_file() and not is_service_path(file.relative_to(folder))}

    def properties(self, catalog):
        return [dict(name="type", value=f"CatalogRef.{catalog}"), dict(name="Comment", value="Проверка")]

    def refusal(self, client, tool, **args):
        before = self.snapshot()
        reply = client.request("tools/call", dict(name=tool, arguments=dict(projectName=self.extension.name, **args)))
        self.assertTrue(reply.get("isError"), reply)
        self.assertEqual(self.snapshot(), before)
        return reply["content"][0]["text"]

    def test_create_and_modify_retry_the_suggested_call(self):
        client = self.mcp(self.area)
        projects = client.call("list_projects")["projects"]
        extension = next(p for p in projects if p["name"] == self.extension.name)
        self.assertEqual(extension["configuration"], self.main.name)
        self.assertTrue((runtime(self.area) / "tmp").is_dir())
        self.assertFalse(any(runtime(p).exists() for p in (self.main, self.other, self.extension)))

        project = dict(projectName=self.extension.name)
        fqn = client.call("create_metadata", **project, fqn=f"Document.{self.document}")["fqn"]
        existing = f"{fqn}.Attribute.{self.existing}"
        client.call("create_metadata", **project, fqn=existing)
        constant = name()
        attempts = (
            ("create_metadata", f"{fqn}.Attribute.{self.new_field}"),
            ("modify_metadata", existing),
            ("create_metadata", f"Constant.{constant}"),
        )
        hints = []
        for tool, target in attempts:
            args = dict(fqn=target, properties=self.properties(self.reference))
            message = self.refusal(client, tool, **args)
            self.assertIn(f'"{self.main.name}"', message)
            hint = re.search(r"borrow_metadata\((\{.*?\})\)", message)
            self.assertIsNotNone(hint, message)
            hints.append(json.loads(hint[1]))
            guide = client.call("get_tool_guide", toolName=tool)
            self.assertIn("borrow_metadata", guide["description"])
            for missing in (name(), self.unrelated, self.orphan):
                generic = self.refusal(client, tool, fqn=target, properties=self.properties(missing))
                self.assertEqual(generic, "Выберите существующий объект для ссылки")

        expected = dict(project, fqn=f"Catalog.{self.reference}")
        self.assertEqual(hints, [expected] * len(attempts))
        before = self.snapshot()
        borrowed = client.call("borrow_metadata", **hints[0])
        self.assertTrue(borrowed["created"])
        self.assertEqual(borrowed["objects"], [expected["fqn"]])
        for tool, target in attempts:
            result = client.call(tool, **project, fqn=target, properties=self.properties(self.reference))
            self.assertEqual(result["fqn"], target)
        fields = xml(self.extension / f"Documents/{self.document}.xml")[0].findall("ChildObjects/Attribute/Properties")
        self.assertEqual({field.findtext("Name"): field.findtext("Type/Type") for field in fields},
                         {self.new_field: f"cfg:CatalogRef.{self.reference}",
                          self.existing: f"cfg:CatalogRef.{self.reference}"})
        self.assertEqual([field.findtext("Comment") for field in fields], ["Проверка", "Проверка"])
        constant_xml = xml(self.extension / f"Constants/{constant}.xml")[0]
        self.assertEqual(constant_xml.findtext("Properties/Type/Type"), f"cfg:CatalogRef.{self.reference}")
        self.assertEqual({p: data for p, data in self.snapshot().items() if not p.is_relative_to(self.extension)},
                         {p: data for p, data in before.items() if not p.is_relative_to(self.extension)})

    def test_direct_open_without_owner_keeps_the_type_error(self):
        client = self.mcp(self.extension)
        fqn = client.call("create_metadata", fqn=f"Document.{self.document}")["fqn"]
        message = self.refusal(client, "create_metadata", fqn=f"{fqn}.Attribute.{self.new_field}",
                               properties=self.properties(self.reference))
        self.assertEqual(message, "Выберите существующий объект для ссылки")


if __name__ == "__main__":
    unittest.main(verbosity=2)
