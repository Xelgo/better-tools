"""Restore only locators. Loading an inactive document, even its branch, can wait."""

import json
from urllib.parse import parse_qs, urlsplit

from test_module_panel import Browser, COMMON, DOCUMENT, FORM, MANAGER, descriptor, expect, open_module, wait_for_ide, write
from check_forms import open_document

FILLING = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
FORM_PATH = f"Documents/{DOCUMENT}/Forms/{FORM}"
CATALOG_PATH = MANAGER.split("/Ext/")[0] + ".xml"
EMPTY = "Выберите объект в навигаторе"


def reads(page):
    paths = []

    def record(request):
        url = urlsplit(request.url)
        if url.path in ("/api/branch", "/api/document", "/api/text"):
            paths.append(parse_qs(url.query)["path"][0])

    page.on("request", record)
    return paths


class SessionTabs(Browser):
    def file(self, name="session.json"):
        registry, = (self.root / ".BetterTools").glob("*/workspace.json")
        return registry.with_name(name)

    def reload(self, page):
        page.reload()
        wait_for_ide(page)

    def test_empty_start_and_close_all(self):
        with self.session() as page:
            paths = reads(page)
            self.reload(page)
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                expect(page.locator("#notice")).to_be_visible()
                expect(page.locator("#notice")).to_have_text(EMPTY)
                expect(page.locator("#tabs .tab, #notice button")).to_have_count(0)
            self.assertEqual(paths, [])
            # Reproduce the former startup with a module and its background form.
            open_document(page, dict(doc=DOCUMENT, path=FORM_PATH))
            expect(page.locator("#tabs .tab")).to_have_count(2)
            self.assertCountEqual(paths, [f"Documents/{DOCUMENT}.xml"] * 2 + [f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl"])
            page.evaluate("flushTabs()")
            page.click("#tabActions")
            page.click('#tabMenu [data-command="all"]')
            self.reload(page)
            expect(page.locator("#notice")).to_have_text(EMPTY)
            expect(page.locator("#tabs .tab")).to_have_count(0)

    def test_fifty_modules_read_only_the_selected_one(self):
        names = [f"Проверка{i}" for i in range(50)]
        write(self.root, "Configuration.xml", descriptor("Configuration", "Проверка",
              "".join(f"<CommonModule>{name}</CommonModule>" for name in names)))
        modules = [f"CommonModules/{name}/Ext/Module.bsl" for name in names]
        for name, path in zip(names, modules):
            write(self.root, f"CommonModules/{name}.xml", descriptor("CommonModule", name))
            write(self.root, path, "// " + name)
        with self.session() as page:
            page.evaluate("""async paths => {
                for (const path of paths) await show(await resolveFileNode(path), "bsl", true);
            }""", modules)
            open_module(page, modules[8])
            page.evaluate("flushTabs()")
        with self.session() as page:
            paths = reads(page)
            self.reload(page)
            expect(page.locator("#tabs .tab")).to_have_text(names)
            expect(page.locator("#tabs .CommonModule + .supportIcon.rule2")).to_have_count(len(names))
            self.assertEqual(page.evaluate("active.path"), modules[8])
            self.assertEqual(paths, [f"CommonModules/{names[8]}.xml", modules[8]])
            self.assertEqual(page.evaluate("tabs.filter(t => t.model).length"), 1)
            page.locator("#tabs .tab").nth(2).click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=modules[2])
            self.assertEqual([p for p in paths if p.endswith(".bsl")], [modules[8], modules[2]])
            self.reload(page)
            self.assertEqual(page.evaluate("active.path"), modules[2])
            # Both clicks arrive before the branch is available.
            page.locator("#tabs .tab").nth(3).evaluate("el => { el.click(); el.click(); }")
            page.wait_for_function("path => active?.ready && active.path === path", arg=modules[3])
            expect(page.locator("#tabs .tab")).to_have_count(len(names))

    def test_redraw_during_drag(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, MANAGER)
            tabs = page.locator("#tabs .tab")
            before = tabs.all_text_contents()
            self.assertEqual(len(before), 2)
            for event in ("mousedown", "dragstart", "dragover"):
                with self.subTest(event=event):
                    page.evaluate("""event => {
                        document.querySelector("#tabs").addEventListener(event, () => drawTabs(), {once: event !== "dragover"});
                    }""", event)
                    tabs.last.drag_to(tabs.first, target_position={"x": 4, "y": 12})
                    before.reverse()
                    self.assertEqual(tabs.all_text_contents(), before)

    def test_cancel_drag_flushes_redraw(self):
        with self.session() as page:
            open_module(page, COMMON)
            tab = page.locator("#tabs .tab")
            tab.evaluate("""el => {
                el.dispatchEvent(new DragEvent("dragstart", {bubbles: true, dataTransfer: new DataTransfer()}));
                el.doc.title = "Updated";
                drawTabs();
                el.dispatchEvent(new DragEvent("dragend", {bubbles: true}));
            }""")
            expect(tab).to_have_text("Updated")

    def test_order_pins_form_module_and_rollback(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.form_tab(page)
            open_module(page, MANAGER)
            tabs = page.locator("#tabs .tab")
            tabs.first.locator(".tabPin").click()
            tabs.last.drag_to(tabs.nth(1), target_position={"x": 4, "y": 12})
            expected = tabs.all_text_contents()
            self.assertIn(FORM, expected[-1])
            tabs.last.click()
            page.click("#formModule")
            page.wait_for_function("active?.formTab && active.ready")
            page.evaluate("editor.setValue('// secret draft')")
            page.evaluate("flushTabs()")
            self.assertNotIn("secret draft", self.file().read_text("utf8"))
            # IDE 1.0.20 reads exactly this list.
            self.assertEqual(json.loads(self.file("tabs.json").read_text("utf8")), [dict(path=COMMON, mode="bsl")])
        with self.session() as page:
            expect(page.locator("#tabs .tab")).to_have_text(expected)
            expect(page.locator("#tabs .tab.pinned")).to_have_text(expected[0])
            self.assertEqual(page.evaluate("active.path"), FORM_PATH + "/Ext/Form/Module.bsl")
            self.assertNotIn("secret draft", page.evaluate("editor.getValue()"))
            page.click("#formDesign")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.reload(page)
            self.assertEqual(page.evaluate("active.mode"), "form")
            page.keyboard.press("ControlOrMeta+w")
            page.wait_for_function("path => active?.ready && active.path === path", arg=MANAGER)
            page.keyboard.press("ControlOrMeta+Shift+t")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            expect(page.locator("#tabs .tab")).to_have_text(expected)
            page.evaluate("flushTabs()")
            self.file().write_text("{", "utf8")
            self.reload(page)
            expect(page.locator("#tabs .tab")).to_have_count(1)
            expect(page.locator("#tabs .tab.pinned")).to_have_text(expected[0])

    def test_missing_active_and_damaged_neighbours(self):
        with self.session() as page:
            for path in (COMMON, MANAGER, FILLING):
                open_module(page, path)
            page.evaluate("flushTabs()")
            data = json.loads(self.file().read_text("utf8"))
            first, middle, last = data["tabs"]
            missing = dict(first, path="@" + "f" * 32 + "/" + COMMON)
            data.update(tabs=[first, None, missing, dict(first, mode="bad"), middle, last], active=4)
            self.file().write_text(json.dumps(data), "utf8")
            (self.root / CATALOG_PATH).rename(self.folder / "moved.xml")
            self.reload(page)
            self.assertEqual(page.evaluate("tabs.map(t => t.path)"), [COMMON, FILLING])
            self.assertEqual(page.evaluate("active.path"), FILLING)
            self.assertFalse(page.evaluate("document.querySelector('#status').classList.contains('error')"))

    def test_empty_modules_and_invalid_view(self):
        (self.root / MANAGER).rename(self.folder / "moved.bsl")
        (self.root / COMMON).rename(self.folder / "empty.bsl")
        with self.session() as page:
            for path in (MANAGER, COMMON):
                page.evaluate("path => openReference(path)", path)
                for pinned in (False, True):
                    if pinned:
                        page.click("#tabs .tab.active .tabPin")
                    page.evaluate("flushTabs()")
                    self.reload(page)
                    self.assertEqual(page.evaluate("active.path"), path)
                    self.assertTrue(page.evaluate("active.revision.startsWith('missing:')"))
                    self.assertEqual(page.locator("#tabs .tab.active.pinned").count(), int(pinned))
            data = json.loads(self.file().read_text("utf8"))
            data.update(active=0)
            for invalid in ("absent.bsl", COMMON):
                data["tabs"][0]["module"] = invalid
                self.file().write_text(json.dumps(data), "utf8")
                self.reload(page)
                self.assertEqual(page.evaluate("active.path"), CATALOG_PATH)
                expect(page.locator("#tabs .tab.pinned")).to_have_count(2)

    def test_pins_changed_in_older_version(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#tabs .tabPin")
            open_module(page, MANAGER)
            page.evaluate("flushTabs()")
            pins = [dict(path=FILLING, mode="bsl"), dict(path=CATALOG_PATH, mode="object")]
            self.file("tabs.json").write_text(json.dumps(pins), "utf8")
            self.reload(page)
            self.assertEqual(page.evaluate("active.path"), MANAGER)
            self.assertEqual(page.locator("#tabs .tab.pinned").evaluate_all("els => els.map(e => e.doc.n.path)"),
                             [FILLING, CATALOG_PATH])
            page.locator("#tabs .tab").last.click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=COMMON)
            page.evaluate("flushTabs()")
            self.assertEqual(json.loads(self.file("tabs.json").read_text("utf8")), pins)
            self.file("tabs.json").write_text("[]", "utf8")
            self.reload(page)
            expect(page.locator("#tabs .tab.pinned")).to_have_count(0)

    def test_open_object_while_session_is_loading(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("flushTabs()")
            session, branch = [], []
            page.route("**/api/session?*", session.append)
            page.route("**/api/branch?path=Catalogs*", branch.append)
            page.reload()
            page.wait_for_selector("#tree .row")
            with page.expect_request("**/api/branch?path=Catalogs*"):
                page.evaluate("path => { window.opening = openReference(path); }", CATALOG_PATH)
            # The session arrives while the chosen object's branch is still loading.
            session.pop().continue_()
            expect(page.locator("#tabs .tab")).to_have_count(1)
            branch.pop().continue_()
            page.evaluate("opening")
            page.wait_for_function("active?.ready")
            self.assertEqual(page.evaluate("active.path"), CATALOG_PATH)
            expect(page.locator("#tabs .tab")).to_have_count(2)

    def test_expand_during_restore_and_pin_during_switch(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, FILLING)
            page.evaluate("flushTabs()")
            held = []
            page.route("**/api/branch?*", lambda route: held.append(route))
            with page.expect_request("**/api/branch?*"):
                page.reload()
            tabs = page.locator("#tabs .tab")
            expect(tabs).to_have_count(2)
            group = page.locator('#tree .projectSection[aria-expanded="false"]').first
            group.click()
            tabs.first.locator(".tabPin").click()
            page.evaluate("flushTabs()")
            self.assertEqual(json.loads(self.file().read_text("utf8"))["active"], 1)
            held.pop().continue_()
            wait_for_ide(page)
            self.assertEqual(page.evaluate("active.path"), FILLING)
            with page.expect_request("**/api/branch?*"):
                tabs.first.click()
            tabs.last.locator(".tabPin").click()
            page.evaluate("flushTabs()")
            held.pop().continue_()
            page.wait_for_function("path => active?.ready && active.path === path", arg=COMMON)
            page.unroute("**/api/branch?*")
            page.evaluate("flushTabs()")
            self.reload(page)
            self.assertEqual(page.evaluate("active.path"), COMMON)

    def test_server_errors_keep_tabs_and_allow_retry(self):
        def fail(route):
            route.fulfill(status=500, json={"error": "Ошибка чтения"})

        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, FILLING)
            page.click("#tabs .tab.active .tabPin")
            page.evaluate("flushTabs()")
            page.route("**/api/branch?*", fail)
            page.reload()
            expect(page.locator("#status.error")).to_have_text("Ошибка чтения")
            expect(page.locator("#tabs .tab.pinned")).to_have_count(1)
            page.unroute("**/api/branch?*")
            page.click("#tabs .tab.pinned")
            wait_for_ide(page)
            page.route("**/api/document?*", fail)
            page.click("#tabs .tab:not(.pinned)")
            expect(page.locator("#notice")).to_have_text("Ошибка чтения")
            expect(page.locator("#tabs .tab")).to_have_count(2)
            page.unroute("**/api/document?*")
            page.click("#tabs .tab:not(.pinned)")
            wait_for_ide(page)
            self.assertEqual(page.evaluate("active.path"), COMMON)

    def test_broken_xml_stays_open_until_removed(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.open_form(page)
            page.evaluate("flushTabs()")
            path = FORM_PATH + "/Ext/Form.xml"
            write(self.root, path, "<Form>")
            page.reload()
            expect(page.locator("#status.error")).to_be_visible()
            expect(page.locator("#tabs .tab")).to_have_count(2)
            expect(page.locator("#notice")).to_be_visible()

            def vanish(route):
                (self.root / path).rename(self.folder / "moved.xml")
                route.continue_()

            page.route("**/api/document?*", vanish, times=1)
            self.reload(page)
            self.assertEqual(page.evaluate("active.path"), COMMON)
            expect(page.locator("#tabs .tab")).to_have_count(1)
            expect(page.locator("#notice")).to_be_hidden()

    def test_merge_keeps_open_branches_and_selected_field(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""async ([catalog, document]) => {
                const other = await resolveFileNode(catalog);
                await expand(other);
                other.parent.open = true;
                const doc = await resolveFileNode(document);
                await expand(doc);
                locate(walkTree(doc.children, n => n.label === "Количество"));
            }""", [CATALOG_PATH, f"Documents/{DOCUMENT}.xml"])
            picked = page.locator("#tree .row.selected .label")
            expect(picked).to_have_text("Количество")
            page.evaluate("""() => {
                window.previousRoot = projects.nodes[0];
                projects.progress({state:"idle", message:"", process:{started:1, mergedProjects:["main"]}});
            }""")
            page.wait_for_function("projects.nodes[0] !== previousRoot && active?.ready")
            expect(picked).to_have_text("Количество")
            self.assertTrue(page.evaluate("path => rows.some(r => r.n.path === path && r.open)", CATALOG_PATH))
            self.assertEqual(page.evaluate("active.path"), COMMON)

    def test_merge_restores_unread_module_after_switch_to_another_project(self):
        other = self.folder / "other"
        write(other, "Configuration.xml", descriptor("Configuration", "Другая"))
        with self.session() as page:
            workspace = page.request.get(page.url + "api/workspace").json()
            response = page.request.post(
                page.url + "api/workspace", headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"},
                data=dict(op="project", path=str(other), revision=workspace["revision"], kind="configuration"))
            self.assertTrue(response.ok, response.text())
            open_module(page, MANAGER)
            open_module(page, COMMON)
            page.evaluate("flushTabs()")
            self.reload(page)
            page.evaluate("""async () => {
                const merge = createMerge({refreshProjects: async ([id]) => {
                    tabBar.forgetProject(id, true);
                    await show(projects.nodes.find(p => p.workspaceId !== id).cfg, "xml");
                    await flushTabs();
                }});
                await merge.refreshMerged({mergedProjects: ["main"], started: 1});
                await flushTabs();
            }""")
            self.reload(page)
            expect(page.locator("#tabs .tab")).to_have_count(3)
            self.assertEqual(page.evaluate("active.mode"), "xml")
            page.locator("#tabs .tab").nth(1).click()
            page.wait_for_function("path => active?.ready && active.path === path", arg=MANAGER)

    def test_fast_switches_one_write_and_no_writes_on_typing(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, FILLING)
            page.evaluate("flushTabs()")
            writes = []
            page.on("request", lambda r: writes.append(r.post_data_json) if r.url.endswith("/api/session") else None)
            with page.expect_response("**/api/session") as result:
                page.evaluate("async () => { for (let i = 0; i < 11; i++) await activate(tabs[i % 2]); }")
            self.assertTrue(result.value.ok)
            page.evaluate("editor.focus()")
            page.keyboard.type("// draft")
            page.wait_for_timeout(350)
            self.assertEqual([r["active"] for r in writes], [0])
