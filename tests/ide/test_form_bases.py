"""The preview consumes a projection of each descriptor, the reader consumes its references."""
import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

import test_reader  # Install the normal IDE import paths.
from check_forms import descriptor, project, write
import form_bases
import form_preview
from metadata import Dump
import reader_core


class FormBases(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.folder / "Source"
        self.form = project(self.root, extra="<Catalog>Target</Catalog>", autofill=True)
        self.rel = self.form["path"] + "/Ext/Form.xml"
        self.path = self.root / "Catalogs/Target.xml"
        self.dump = Dump(self.root)

    def change(self, value):
        write(self.root, "Catalogs/Target.xml", descriptor("Catalog", "Target", properties=
              f"<BasedOn><xr:Item>Document.{value}</xr:Item></BasedOn>"))

    def test_resource_batch_matches_individual_reads(self):
        self.change("First")
        picture = "CommonPictures/Icon/Ext/Picture/Picture.png"
        path = self.root / picture
        path.parent.mkdir(parents=True)
        path.write_bytes(b"png")
        names = ["Catalogs/Target.xml", "Catalogs/Missing.xml", "Catalogs/Target.xml", picture,
                 "CommonPictures/Icon/Ext/Picture.xml", self.rel, "Configuration.xml", "Catalogs/Absent.xml"]
        files = ["/project/cf/" + name for name in names]
        files += ["/project/cfe/extension/" + names[0], "/project/cf/../Other.xml", None]
        for options in ({"exists": True}, {"limit": 3}, {}, {"filter": "configuration-properties"}):
            request = dict(files=files, **options)
            with patch.object(reader_core, "core", None):
                expected = form_preview.batch(self.dump, self.rel, request)
            self.assertEqual(form_preview.batch(self.dump, self.rel, request), expected)
        path.write_bytes(b"new")
        self.assertEqual(form_preview.batch(self.dump, self.rel, {"files": files})["items"][3],
                         base64.b64encode(b"new").decode())

    def compare(self, dump, expected):
        self.assertEqual(dump.document_bases(), expected)
        data = form_preview.bases(dump, self.rel, lambda: False)
        self.assertEqual(data["refs"], sorted(expected))
        request = {"files": list(data["files"]), "filter": "md-links"}
        self.assertEqual(form_preview.batch(dump, self.rel, request)["items"],
                         [row[1] if row else None for row in data["files"].values()])

    def test_first_view_uses_only_form_resources(self):
        self.change("First")
        raw = self.dump.path(self.rel).read_bytes()
        with patch.object(self.dump, "important_commands", wraps=self.dump.important_commands) as commands, \
                patch.object(self.dump, "document_bases", wraps=self.dump.document_bases) as bases:
            view = form_preview.first_view(self.dump, self.rel, raw, "current", "stamp")
            commands.assert_not_called()
            bases.assert_not_called()
            full = self.dump.form(self.rel, raw)
            commands.assert_called_once()
            bases.assert_called_once()

        def fields(node):
            yield node["name"], node["ref"]
            for child in node["children"] + node["bar"]:
                yield from fields(child)

        self.assertEqual(list(fields(view["layout"])), list(fields(full)))
        self.assertEqual(view["layout"]["pictures"], full["pictures"])
        self.assertEqual(view["layout"]["previewInterface"], full["previewInterface"])
        self.assertTrue(view["layout"]["parts"])
        self.assertIn(full["barRef"], view["layout"]["parts"].values())
        self.assertIn("pendingBases", view["layout"])
        self.assertNotIn("pendingBases", full)

    def test_warm_open_returns_complete_document_and_rechecks_descriptors(self):
        from types import SimpleNamespace
        from app import Handler

        def request(format):
            handler = SimpleNamespace(headers={"X-Better-Tools-Form": format})
            return Handler.query(handler, self.dump, "/api/document", self.rel)

        self.change(self.form["doc"])
        self.assertTrue(request("open-v1")["firstView"])
        request("properties-v1")
        self.assertTrue(request("open-v1")["firstView"])
        form_preview.bases(self.dump, self.rel, None)
        self.assertTrue(request("open-v1")["layout"]["canCreateBasedOn"])
        self.change("Other")
        self.assertEqual(request("open-v1"), request("compact-v1"))
        self.assertFalse(request("open-v1")["layout"]["canCreateBasedOn"])
        write(self.root, "Configuration.xml", descriptor("Configuration", "Other"))
        self.assertTrue(request("open-v1")["firstView"])

    def test_stamps_and_replacement(self):
        for core in (reader_core.core, None):
            with self.subTest(native=bool(core)), patch.object(reader_core, "core", core):
                dump = Dump(self.root)
                self.change("First")
                with patch.object(form_bases, "project", wraps=form_bases.project) as parse:
                    self.compare(dump, {"Document.First"})
                    count = parse.call_count
                    self.compare(dump, {"Document.First"})
                    if dump.form_bases.entries:
                        self.assertEqual(parse.call_count, count)
                info = self.path.stat()
                self.path.write_bytes(self.path.read_bytes().replace(b"First", b"Other"))
                os.utime(self.path, ns=(info.st_atime_ns, info.st_mtime_ns))
                self.compare(dump, {"Document.Other"})
                old = self.path.with_suffix(".old")
                self.path.replace(old)
                self.compare(dump, set())
                self.change("Third")
                self.compare(dump, {"Document.Third"})
                old.replace(self.path)
                self.compare(dump, {"Document.Other"})
                self.path.write_bytes(b"<BasedOn><Item>Broken</Item></BasedOn><ChildObjects>")
                self.compare(dump, set())
                self.assertEqual(form_preview.bases(dump, self.rel, None)["files"]["/project/cf/Catalogs/Target.xml"][1],
                                 base64.b64encode(b"<BasedOn><Item>Broken</Item></BasedOn>").decode())

    def test_base_and_extension_do_not_share_paths(self):
        self.change("First")
        root = self.folder / "Extension"
        write(root, "Configuration.xml", descriptor("Configuration", "Ext", "<Catalog>Target</Catalog>"))
        write(root, "Catalogs/Target.xml", descriptor("Catalog", "Target", properties=
              "<BasedOn><xr:Item>Document.Own</xr:Item></BasedOn>"))
        write(root, self.rel, "<Form/>")
        extension = Dump(root)
        extension.base_dump = self.dump
        for source in ("First", "Other"):
            self.change(source)
            self.compare(extension, {"Document.Own"})
            data = form_preview.bases(extension, self.rel, None)
            self.assertEqual(data["base"], ["Document." + source])
        self.assertIsNone(form_preview.bases(extension, self.rel, lambda: True))

    def test_editor_save_and_git_checkout(self):
        from app import revision, save

        write(self.root, "Configuration.xml", descriptor("Configuration", "Example",
              "<Document>Order</Document><Document>Invoice</Document>"))
        write(self.root, "Documents/Order.xml", descriptor("Document", "Order"))
        path = "Documents/Invoice.xml"
        write(self.root, path, descriptor("Document", "Invoice", properties="<BasedOn/>"))
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "--", path], check=True)
        self.compare(self.dump, set())
        save(self.dump, dict(path=path, changes={}, revision=revision(self.dump.path(path).read_bytes()),
                             structure=dict(basedOn=["Document.Order"])))
        self.compare(self.dump, {"Document.Order"})
        subprocess.run([*git, "checkout", "--", path], check=True)
        self.compare(self.dump, set())

    def test_limit_and_missing_file(self):
        self.change("First")
        self.compare(self.dump, {"Document.First"})
        files = ["/project/cf/Catalogs/Target.xml", "/project/cf/Catalogs/Missing.xml"]
        request = dict(files=files, filter="md-links", limit=self.path.stat().st_size - 1)
        self.assertEqual(form_preview.batch(self.dump, self.rel, request)["items"], [None, None])
        self.assertEqual(form_preview.batch(self.dump, self.rel, dict(request, exists=True))["items"], [True, False])
        self.compare(self.dump, {"Document.First"})

    def test_configuration_and_import(self):
        self.change("First")
        self.compare(self.dump, {"Document.First"})
        config = self.root / "Configuration.xml"
        original = config.read_bytes()
        config.write_bytes(original.replace(b"<Catalog>Target</Catalog>", b""))
        self.compare(self.dump, set())
        config.write_bytes(original)
        self.compare(self.dump, {"Document.First"})
        (self.root / "Catalogs").rename(self.folder / "Previous")
        self.change("Other")
        self.compare(self.dump, {"Document.Other"})


class CommandLoading(unittest.TestCase):
    setUp = test_reader.Reader.setUp
    api = test_reader.Reader.api

    def test_visible_before_commands(self):
        self.check_loading("index")

    def test_visible_before_command_titles(self):
        self.check_loading("title")

    def check_loading(self, pause):
        from check_forms import basis_project, sync_playwright

        data = basis_project(self.root)
        self.api("tree")
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1760, "height": 1100})
        page.goto(f"http://127.0.0.1:{self.server.server_port}/")
        page.wait_for_selector("#tree .row")
        page.evaluate("""([path, pause]) => {
            const original = metadataTools.post;
            const gate = Promise.withResolvers();
            window.resume = gate.resolve;
            metadataTools.post = async (name, body, ...rest) => {
                const batch = body?.formContext;
                if (batch) window.requestedResources = true;
                if (body?.formBases) window.basesAfterResources = !!window.requestedResources;
                const titles = batch?.filter === "configuration-properties" &&
                    batch.files.some(file => file.includes("/Documents/"));
                if (pause === "index" ? body?.formBases : titles) {
                    window.waiting = true;
                    await gate.promise;
                }
                return original(name, body, ...rest);
            };
            window.opening = openReference(path);
        }""", [data["path"] + ".xml", pause])
        page.wait_for_function("""() => window.waiting && $("notice").hidden &&
            $("preview").firstElementChild?.root?.querySelector("[data-control]")""")
        self.assertTrue(page.evaluate('!active.ready && $("save").disabled'))
        bar = page.frame_locator("#preview iframe").locator('[data-tag="AutoCommandBar"] .fp-commandbar').first
        self.assertEqual(bar.get_attribute("aria-busy"), "true")
        if pause == "index":
            self.assertTrue(page.evaluate("window.basesAfterResources"))
        page.evaluate("resume()")
        page.evaluate("opening.then(() => {})")
        page.wait_for_function("""() => active.ready && active.doc.layout.canCreateBasedOn &&
            !$("preview").firstElementChild.request && $("preview").firstElementChild.drawn.model.basedOnSources.length""")
        self.assertIsNone(bar.get_attribute("aria-busy"))
        self.assertTrue(page.evaluate("""async () => {
            const full = await api("document", active.path);
            return JSON.stringify(active.doc.layout) === JSON.stringify(full.layout);
        }"""))
