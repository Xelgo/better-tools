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

    def test_first_view_checks_base_index_for_cache_candidate(self):
        self.change("First")
        raw = self.dump.path(self.rel).read_bytes()

        def ready(catalog=True):
            view = form_preview.first_view(self.dump, self.rel, raw, "revision", "stamp", catalog=catalog)
            self.assertTrue(view["firstView"])
            return view["basesReady"]

        self.assertFalse(ready())
        self.assertIsNone(self.dump.form_bases.snapshot(self.dump, lambda: True))
        self.assertFalse(ready())
        self.dump.document_bases()
        self.assertFalse(ready(False))
        self.assertEqual(ready(), self.dump._preview_config[0] is not None)
        config = self.root / "Configuration.xml"
        config.write_bytes(config.read_bytes() + b" ")
        self.assertFalse(ready())

    def test_command_stamps_match_reads_and_detect_replacement(self):
        self.change("First")
        files = ["/project/cf/Catalogs/Target.xml", "/project/cf/../Target.xml", "/project/cf/Missing.xml"]
        packet = form_preview.batch(self.dump, self.rel, dict(files=files, commandStamps=True))
        self.assertEqual(packet["stamps"], form_preview.command_stamps(self.dump, self.rel, files))
        self.assertIsNone(packet["stamps"][1])
        if packet["stamps"][0]:
            self.assertEqual(packet["stamps"][2], "missing")
        initial = packet["stamps"][0]
        valid = [files[0], "/project/cf/Configuration.xml"]
        native = form_preview.command_stamps(self.dump, self.rel, valid)
        self.assertEqual(native[0], initial)
        with patch.object(reader_core, "core", None):
            self.assertEqual(native, form_preview.command_stamps(self.dump, self.rel, valid))
        before = self.path.stat()
        self.change("Other")
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        if initial:
            self.assertNotEqual(initial, form_preview.command_stamps(self.dump, self.rel, files)[0])
        with patch("sync_hashes.stamp_reader", return_value=None):
            self.assertEqual(form_preview.command_stamps(self.dump, self.rel, files), [None] * len(files))
        with patch("sync_hashes.stamp_reader") as reader:
            reader.return_value.side_effect = PermissionError()
            self.assertIsNone(form_preview.command_stamps(self.dump, self.rel, files)[0])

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

    def editor(self):
        from check_forms import sync_playwright

        self.api("tree")
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1760, "height": 1100})
        page.goto(f"http://127.0.0.1:{self.server.server_port}/")
        page.wait_for_selector("#tree .row")
        return page

    def test_visible_before_commands(self):
        self.check_loading("index")

    def test_visible_before_command_titles(self):
        self.check_loading("title")

    def check_loading(self, pause):
        from check_forms import basis_project

        data = basis_project(self.root)
        page = self.editor()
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

    def test_warm_commands_and_external_edits(self):
        from test_mcp_extension import support

        extra = "<Document>Target</Document><CommonCommand>Print</CommonCommand><Role>Reviewer</Role>"
        data = project(self.root, extra=extra, autofill=True)
        path = data["path"] + ".xml"

        def update(title, source, mode):
            write(self.root, "Documents/Target.xml", descriptor("Document", "Target", properties=
                  f"<BasedOn><xr:Item>Document.{source}</xr:Item></BasedOn>"))
            write(self.root, "CommonCommands/Print.xml", descriptor("CommonCommand", "Print", properties=
                  f"<Synonym><v8:item><v8:lang>ru</v8:lang><v8:content>{title}</v8:content></v8:item></Synonym>"
                  "<Group>FormCommandBarImportant</Group><CommandParameterType>"
                  f"<Type>cfg:DocumentRef.{data['doc']}</Type></CommandParameterType>"))
            support(self.root, path, mode)

        update("Before", data["doc"], 1)
        page = self.editor()

        def reopen(title, based, mode, pause=False):
            page.evaluate("""async path => {
                if (tabs.length) closeOwners(tabs.slice());
                window.traceStart = formCoreBridge.traces().length;
                window.opening = openReference(path);
            }""", path)
            if pause:
                page.wait_for_function("""() => window.waiting && $("notice").hidden &&
                    $("preview").firstElementChild?.root?.querySelector("[data-control]")""")
                self.assertTrue(page.evaluate("!active.ready"))
                page.evaluate("resume()")
            page.evaluate("opening.then(() => {})")
            page.wait_for_function("""() => active?.ready && !active.loading && !active.panelWork &&
                $("preview").firstElementChild?.drawn && !$("preview").firstElementChild.request""")
            state = page.evaluate("""() => {
                const frame = $("preview").firstElementChild;
                return [active.support, active.doc.layout.canCreateBasedOn,
                    !!frame.drawn.model.basedOnSources.length, active.doc.layout.globalCommands[0].title,
                    frame.root.textContent, formCoreBridge.traces().slice(traceStart).map(r => r.path)];
            }""")
            self.assertEqual(state[:4], [mode, based, based, title])
            self.assertIn(title, state[4])
            return [action for action in state[5] if action in ("first", "full")]

        self.assertEqual(reopen("Before", True, 1), ["first", "full"])
        self.assertEqual(reopen("Before", True, 1), ["first"])
        update("After", "Other", 0)
        page.evaluate("""() => {
            const post = metadataTools.post;
            const gate = Promise.withResolvers();
            window.resume = gate.resolve;
            metadataTools.post = async (name, body, ...rest) => {
                const batch = body?.formContext;
                if (batch?.commandStamps && batch.files.includes("/project/cf/CommonCommands/Print.xml")) {
                    window.waiting = true;
                    await gate.promise;
                }
                return post(name, body, ...rest);
            };
        }""")
        self.assertEqual(reopen("After", False, 0, pause=True), ["first", "full"])
        self.assertEqual(reopen("After", False, 0), ["first"])
        support(self.root, path, 1)
        form = self.root / (data["path"] + "/Ext/Form.xml")
        visibility = ('<UserVisible><xr:Common>true</xr:Common>'
                      '<xr:Value name="Role.Reviewer">false</xr:Value></UserVisible>')
        write(self.root, form, form.read_text("utf-8-sig").replace("<DataPath>", visibility + "<DataPath>", 1))
        reopen("After", False, 1)
        self.assertTrue(page.evaluate("""active.doc.nodes.some(node => node.props.some(p =>
            p.kind === "userVisible" && JSON.parse(p.value).roles.Reviewer === false))"""))

    def test_catalogs_are_scoped_to_project(self):
        first = project(self.root, extra="<CommonForm>Tiny</CommonForm>", autofill=True)
        write(self.root, "CommonForms/Tiny.xml", descriptor("CommonForm", "Tiny"))
        write(self.root, "CommonForms/Tiny/Ext/Form.xml", '<Form version="2.20"><ChildItems/></Form>')
        other = self.root.parent / "Other"
        second = project(other, autofill=True)
        state = self.api("workspace", dict(op="project", kind="configuration", path=str(other), revision=0))
        paths = [first["path"] + ".xml", state["projects"][-1]["prefix"] + second["path"] + ".xml"]
        page = self.editor()
        checks = page.evaluate("""async ([a, b]) => {
            const post = metadataTools.post;
            const checked = [];
            metadataTools.post = (name, body, ...rest) => {
                if (body?.formCommandStamps) checked.push(body.path);
                return post(name, body, ...rest);
            };
            for (const path of [a, "CommonForms/Tiny.xml", b, a, b]) {
                if (tabs.length) closeOwners(tabs.slice());
                await openReference(path);
                if (!active.ready || active.mode !== "form") throw Error(path);
            }
            return checked;
        }""", paths)
        self.assertEqual(checks, [path[:-4] + "/Ext/Form.xml" for path in paths])

    def test_catalogs_keep_the_most_recently_used(self):
        first = project(self.root, autofill=True)
        paths = [first["path"] + ".xml"]
        revision = 0
        for folder in ("Second", "Third", "Fourth"):
            root = self.root.parent / folder
            data = project(root, autofill=True)
            state = self.api("workspace", dict(op="project", kind="configuration", path=str(root),
                                               revision=revision))
            revision = state["revision"]
            paths.append(state["projects"][-1]["prefix"] + data["path"] + ".xml")
        page = self.editor()
        checks = page.evaluate("""async ([a, b, c, d]) => {
            const post = metadataTools.post;
            const checked = [];
            metadataTools.post = (name, body, ...rest) => {
                if (body?.formCommandStamps) checked.push(body.path);
                return post(name, body, ...rest);
            };
            for (const path of [a, b, c, a, d, a, b]) {
                if (tabs.length) closeOwners(tabs.slice());
                await openReference(path);
                if (!active.ready || active.mode !== "form") throw Error(path);
            }
            return checked;
        }""", paths)
        # The fourth project drops the catalog unused longest: the second one.
        self.assertEqual(checks, [paths[0][:-4] + "/Ext/Form.xml"] * 2)

    def test_incomplete_catalog_and_missing_dump_entry(self):
        data = project(self.root, extra="<CommonCommand>Print</CommonCommand>", autofill=True)
        write(self.root, "ConfigDumpInfo.xml", '<ConfigDumpInfo><Metadata name="CommonCommand.Print"/>'
              '<Metadata name="CommonCommand.Absent"/></ConfigDumpInfo>')
        write(self.root, "CommonCommands/Print.xml", descriptor("CommonCommand", "Print"))
        page = self.editor()
        page.evaluate("""() => {
            const post = metadataTools.post;
            let reads = 0;
            metadataTools.post = async (name, body, ...rest) => {
                const result = await post(name, body, ...rest);
                const batch = body?.formContext;
                if (!batch?.commandStamps || !result.stamps) return result;
                const i = batch.files.indexOf("/project/cf/CommonCommands/Print.xml");
                if (i >= 0 && ++reads === 1) {
                    // The same file was read earlier, then locked for the catalog read.
                    batch.files.push(batch.files[i]);
                    result.stamps.push(result.stamps[i]);
                    result.items.push(null);
                }
                return result;
            };
            window.openAndCount = async path => {
                if (tabs.length) closeOwners(tabs.slice());
                await openReference(path);
                return reads;
            };
        }""")

        def reopen():
            return page.evaluate("openAndCount", data["path"] + ".xml")

        self.assertEqual(reopen(), 1)
        self.assertEqual(reopen(), 2)
        self.assertEqual(reopen(), 2)
        write(self.root, "CommonCommands/Absent.xml", descriptor("CommonCommand", "Absent"))
        self.assertEqual(reopen(), 3)
