"""Restore only locators. Loading an inactive document, even its branch, can wait."""

import json
from urllib.parse import parse_qs, urlsplit

from test_module_panel import Browser, COMMON, DOCUMENT, FORM, MANAGER, descriptor, expect, open_module, wait_for_ide, write
from check_forms import open_document

FILLING = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
FORM_PATH = f"Documents/{DOCUMENT}/Forms/{FORM}"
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

    def test_twenty_modules_read_only_the_selected_one(self):
        names = [f"Проверка{i}" for i in range(20)]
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
            expect(page.locator("#tabs .tab")).to_have_count(20)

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
            (self.root / MANAGER).rename(self.folder / "moved.bsl")
            self.reload(page)
            self.assertEqual(page.evaluate("tabs.map(t => t.path)"), [COMMON, FILLING])
            self.assertEqual(page.evaluate("active.path"), FILLING)
            self.assertFalse(page.evaluate("document.querySelector('#status').classList.contains('error')"))

    def test_unreadable_document_does_not_cover_its_neighbour(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.open_form(page)
            page.evaluate("flushTabs()")
            write(self.root, FORM_PATH + "/Ext/Form.xml", "<Form>")
            self.reload(page)
            self.assertEqual(page.evaluate("active.path"), COMMON)
            expect(page.locator("#tabs .tab")).to_have_count(1)
            expect(page.locator("#notice")).to_be_hidden()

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
