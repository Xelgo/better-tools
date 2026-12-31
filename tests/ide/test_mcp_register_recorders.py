"""Exercise reverse RegisterRecords, optionally through the real MCP stdio transport."""

import os
import sys
import subprocess
from collections import Counter
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_forms import descriptor, name, write
from check_metadata_scenarios import APP, MCP
import metadata
from test_mcp_modules import McpArea


STDIO = os.getenv("BT_TEST_MCP_STDIO") == "1"
REGISTERS = ("AccumulationRegister", "InformationRegister", "AccountingRegister", "CalculationRegister")


class McpRegisterRecorders(McpArea):
    def stdio(self, target, *args):
        process = self.enterContext(subprocess.Popen(
            ["node", APP / "mcp.mjs", target, *args], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, encoding="utf-8",
        ))
        self.addCleanup(process.wait, timeout=10)
        self.addCleanup(process.stdin.close)
        return MCP(process)

    def ask(self, tool, project, **args):
        if not STDIO:
            return super().ask(tool, project, **args)
        if not hasattr(self, "client"):
            self.client = self.stdio(self.origin, self.key)
        return self.client.call(tool, projectName=project, **args)

    def project(self, name, docs, registers, extension=False):
        root = self.folder / name
        objects = [*(f"Document.{doc}" for doc in docs), *registers]
        listing = "".join(f"<{kind}>{label}</{kind}>" for kind, label in (fqn.split(".") for fqn in objects))
        props = ("<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
                 "<NamePrefix>ТД_</NamePrefix>") if extension else ""
        write(root, "Configuration.xml", descriptor("Configuration", name, listing, props))
        for fqn in registers:
            kind, label = fqn.split(".")
            props = "<WriteMode>RecorderSubordinate</WriteMode>" if kind == "InformationRegister" else ""
            write(root, metadata.object_path(kind, label), descriptor(kind, label, properties=props))
        for doc, records in docs.items():
            if records is not None:
                self.write_document(root, doc, records)
        return root

    def write_document(self, root, name, records):
        items = "".join(f'<xr:Item xsi:type="xr:MDObjectRef">{fqn}</xr:Item>' for fqn in records)
        path = metadata.object_path("Document", name)
        write(root, path, descriptor("Document", name, properties=f"<RegisterRecords>{items}</RegisterRecords>"))
        return root / path

    def details(self, project, *fqns, full=False):
        return self.ask("get_metadata_details", project, objectFqns=list(fqns), full=full)["objects"]

    def snapshot(self, root):
        return {file.relative_to(root): (file.read_bytes(), file.stat().st_mtime_ns)
                for file in root.rglob("*") if file.is_file()}

    def runtime_snapshot(self):
        # Windows locks part of the workspace lease while the reader is running.
        files = {}
        for file in self.ws.runtime.rglob("*"):
            if file.is_file():
                info = file.stat()
                files[file.relative_to(self.ws.runtime)] = info.st_size, info.st_mtime_ns
        return files

    def test_details_sections_and_pages(self):
        docs = [f"Продажа{i}" for i in range(20)]
        register = "AccumulationRegister.Продажи"
        root = self.project("Учёт", {doc: [register] for doc in docs}, [register])
        self.attach("configuration", root)
        addresses = ["Document." + doc for doc in docs] + [register]
        created = self.ask("apply_metadata_changes", root.name, operations=[
            dict(action="create", fqn=addresses[0] + suffix, properties=props)
            for suffix, props in [
                (".Attribute.Склад", [dict(name="Type", value="String(20)")]),
                (".TabularSection.Товары", []),
                (".TabularSection.Товары.Attribute.Цена", [dict(name="Type", value="Number(15,2)")]),
            ]
        ])
        self.assertNotIn("error", created)
        args = dict(objectFqns=addresses, sections=["attributes", "tabularSections", "recorders"], limit=5)
        rows = []
        while True:
            result = self.ask("get_metadata_details", root.name, **args)
            self.assertEqual(result["total"], 21)
            self.assertEqual(result["returned"], len(result["objects"]))
            rows.extend(result["objects"])
            if result["nextOffset"] is None:
                break
            self.assertEqual(result["nextOffset"], len(rows))
            args["offset"] = result["nextOffset"]
        whole = self.details(root.name, *addresses, full=True)
        self.assertEqual([(r["fqn"], r["revision"]) for r in rows], [(r["fqn"], r["revision"]) for r in whole])
        self.assertEqual(rows[-1]["recorders"], whole[-1]["recorders"])
        self.assertEqual(set(rows[0]), {"fqn", "revision", "attributes", "tabularSections"})
        section, = rows[0]["tabularSections"]
        self.assertEqual(section["name"], "Товары")
        for field, suffix in [(rows[0]["attributes"][0], ""), (section["columns"][0], ".TabularSection.Товары")]:
            detail, = self.details(root.name, addresses[0] + suffix + ".Attribute." + field["name"])
            self.assertTrue(field["type"])
            self.assertEqual(field["type"], detail["properties"]["Type"])

    def test_release_and_restore_in_rental_extension(self):
        doc = "ТД_ОперацияПроката"
        fqn = f"Document.{doc}"
        inventory, history = "AccumulationRegister.ТД_ОстаткиИнструментов", "InformationRegister.ТД_ИсторияВыдач"
        main = self.project("Учёт", {}, [])
        rental = self.project("Прокат", {doc: []}, [inventory, history], extension=True)
        self.attach("configuration", main)
        self.attach("extension", rental, owner="main")

        for moves, lists in (([inventory, history], [[fqn], [fqn]]), ([inventory], [[fqn], []]),
                             ([inventory, history], [[fqn], [fqn]])):
            with self.subTest(moves=moves):
                self.ask("modify_metadata", rental.name, fqn=fqn,
                         properties=[dict(name="RegisterRecords", value=moves)])
                before = self.snapshot(rental)
                runtime_before = self.runtime_snapshot()
                for full in (False, True, True):
                    rows = self.details(rental.name, inventory, history, fqn, full=full)
                    self.assertEqual([row["recorders"] for row in rows[:2]], lists)
                    self.assertNotIn("recorders", rows[2])
                self.assertEqual(before, self.snapshot(rental))
                self.assertEqual(runtime_before, self.runtime_snapshot())

    def test_scans_once_per_batch_and_reads_only_the_selected_project(self):
        registers = [f"{kind}.{name()}" for kind in REGISTERS]
        first, second, missing, orphan, base_doc = (name() for _ in range(5))
        registered = {first: [registers[0], registers[0].lower(), registers[2]], second: registers[:1], missing: None}
        main = self.project(name(), {base_doc: registers}, registers)
        extension = self.project(name(), registered, registers, extension=True)
        self.write_document(extension, orphan, registers)
        self.attach("configuration", main)
        self.attach("extension", extension, owner="main")

        # The API serves all tools in this Python process, even with real stdio.
        reads = Counter()
        original = metadata.xml

        def track_xml(source):
            if isinstance(source, Path) and source.parent.name == "Documents":
                reads[source] += 1
            return original(source)

        batch = [*registers, registers[0]]
        with patch.object(metadata, "xml", track_xml):
            rows = self.details(extension.name, *batch, full=True)
        # A document without a descriptor is noticed by its missing file and is not read.
        self.assertEqual(reads, Counter(extension / metadata.object_path("Document", doc) for doc in (first, second)))
        expected = [[f"Document.{first}", f"Document.{second}"], [], [f"Document.{first}"], []]
        self.assertEqual([row["fqn"] for row in rows], batch)
        self.assertEqual([row["recorders"] for row in rows], [*expected, expected[0]])
        self.assertEqual([row["recorders"] for row in self.details(main.name, *registers)],
                         [[f"Document.{base_doc}"]] * len(registers))

        self.write_document(extension, first, [registers[1]])
        self.assertEqual([row["recorders"] for row in self.details(extension.name, *registers)],
                         [[f"Document.{second}"], [f"Document.{first}"], [], []])

    def test_direct_open(self):
        if not STDIO:
            self.skipTest("Direct MCP startup requires the real stdio transport (BT_TEST_MCP_STDIO=1)")
        doc, register = name(), f"InformationRegister.{name()}"
        root = self.project(name(), {doc: [register]}, [register])
        client = self.stdio(root)
        before = self.snapshot(root / "Documents")
        rows = client.call("get_metadata_details", objectFqns=[register], full=True)["objects"]
        self.assertEqual(rows[0]["recorders"], [f"Document.{doc}"])
        self.assertEqual(self.snapshot(root / "Documents"), before)
        guide = client.call("get_tool_guide", toolName="get_metadata_details")
        self.assertIn("recorders", guide["description"])
