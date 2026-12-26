"""An update of a base offers to save the drafts of the updated projects. The command of 1C is answered in the page."""

from contextlib import contextmanager
from shutil import copytree
import unittest

from test_git_tree import start
from test_module_panel import (CATALOG, COMMON, DOCUMENT, FORM, MANAGER, Browser, descriptor, expect, open_module,
                               write)
from test_outside_changes import documents

FORM_MODULE = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl"
CARD = f"Catalogs/{CATALOG}.xml"
ADDED = "CommonModules/Дополнительный/Ext/Module.bsl"
ROLE = "Roles/Менеджер.xml"


class Update(Browser):
    def setUp(self):
        super().setUp()
        self.addon = self.folder / "addon"
        write(self.addon, "Configuration.xml", descriptor(
            "Configuration", "Дополнение", "<CommonModule>Дополнительный</CommonModule>",
            "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose><NamePrefix>Доп_</NamePrefix>"))
        write(self.addon, "CommonModules/Дополнительный.xml",
              descriptor("CommonModule", "Дополнительный", "", "<Server>true</Server>"))
        write(self.addon, ADDED, "// Расширение\n")
        write(self.folder / "base", "1Cv8.1CD", "")
        self.runs = []

    @contextmanager
    def bound(self, extension=True):
        """A workspace with an application that updates the configuration and, if asked, the extension."""
        with self.session() as page:
            url = page.url.rstrip("/")

            def change(**body):
                state = page.request.get(url + "/api/workspace").json()
                answer = page.request.post(url + "/api/workspace", data=dict(revision=state["revision"], **body),
                                           headers={"Origin": url, "X-1C-Editor": "1"})
                self.assertTrue(answer.ok, answer.text())
                return answer.json()

            self.extension = extension and change(
                op="project", kind="extension", owner="main", path=str(self.addon))["projects"][-1]["id"]
            base = dict(kind="file", folder=str(self.folder / "base"), name="Локальная")
            self.app = change(op="bind", owner="main", base=base)["apps"][-1]["id"]
            if extension:
                change(op="updates", id=self.app, updates=["main", self.extension])

            def answer(route):
                body = route.request.method == "POST" and route.request.post_data_json
                if body and body.get("op") == "run":
                    self.runs.append(body)
                    route.fulfill(json=dict(state="idle", message="", chains=[]))
                else:
                    route.fallback()

            page.route("**/api/workspace", answer)
            page.reload()
            yield page

    def edit(self, page, path, text="// черновик\n"):
        open_module(page, path)
        page.evaluate("""text => active.model.pushEditOperations([], [{
            range: new monaco.Range(1, 1, 1, 1), text }], () => null)""", text)

    def card(self, page):
        page.evaluate("path => window.openReference(path)", CARD)
        page.locator('#objectPage [data-key="Comment"] textarea').fill("Черновик карточки")

    def added(self):
        return f"@{self.extension}/{ADDED}"

    def command(self, page, name):
        row = page.locator("#wsApps button").filter(has_text="Локальная")
        if not row.is_visible():
            page.locator(".projectRow").first.click()
        row.click(button="right")
        page.locator("#wsMenu").get_by_role("menuitem", name=name, exact=True).click()

    def listed(self, page, *names, button):
        expect(page.locator("#wsDialog")).to_be_visible()
        expect(page.locator("#wsApply")).to_have_text(button)
        self.assertCountEqual(page.locator("#wsFields .wsUnsaved li").all_inner_texts(), names)

    def apply(self, page):
        page.click("#wsApply")
        # Several files are written one after another, and a busy disk of a runner has held one of them for 15 seconds.
        expect(page.locator("#wsDialog")).to_be_hidden(timeout=60000)

    def source(self, path, root=None):
        return ((root or self.root) / path).read_text("utf-8-sig")

    def dirty(self, page):
        return page.evaluate("tabs.filter(t => t.dirty).map(t => t.path)")

    def test_update_saves_the_listed_drafts(self):
        with self.bound() as page:
            self.edit(page, COMMON)
            self.card(page)
            self.edit(page, FORM_MODULE)
            self.edit(page, self.added())
            names = ("ОбщегоНазначения src", f"{CATALOG} src", f"Модуль · {FORM} · {DOCUMENT} src",
                     "Дополнительный addon")
            page.keyboard.press("F7")
            self.listed(page, *names, button="Сохранить и обновить")
            # A long list scrolls by itself, and the buttons stay in the window.
            page.set_viewport_size(dict(width=1500, height=200))
            self.assertTrue(page.locator("#wsFields .wsUnsaved").evaluate(
                "e => e.scrollHeight > e.clientHeight && getComputedStyle(e).overflowY === 'auto'"))
            expect(page.locator("#wsApply")).to_be_in_viewport()
            page.set_viewport_size(dict(width=1500, height=900))
            page.click("#wsCancel")
            self.assertEqual(self.runs, [])
            self.assertEqual(len(self.dirty(page)), 4)
            self.assertNotIn("// черновик", self.source(COMMON))
            page.keyboard.press("F7")
            self.listed(page, *names, button="Сохранить и обновить")
            self.apply(page)
            self.assertEqual(self.dirty(page), [])
            for path in (COMMON, FORM_MODULE):
                self.assertIn("// черновик", self.source(path))
            self.assertIn("Черновик карточки", self.source(CARD))
            self.assertIn("// черновик", self.source(ADDED, self.addon))
            run, = self.runs
            self.assertEqual((run["command"], run["syncMode"], run["confirm"]), ("update", "auto", self.app))

    def test_choice_window_lists_the_chosen_project_only(self):
        with self.bound() as page:
            self.edit(page, self.added())
            self.edit(page, COMMON)
            self.command(page, "Обновить расширение…")
            self.listed(page, "Дополнительный", button="Сохранить и обновить")
            self.apply(page)
            self.assertIn("// черновик", self.source(ADDED, self.addon))
            # The configuration is not updated: its draft is neither saved nor named.
            self.assertEqual(self.dirty(page), [COMMON])
            self.assertNotIn("// черновик", self.source(COMMON))
            self.assertEqual((self.runs[-1]["command"], self.runs[-1]["extension"]), ("extension", self.extension))

            self.command(page, "Полное обновление из проекта")
            page.select_option("#wsSyncTarget", "main")
            self.listed(page, "ОбщегоНазначения", button="Сохранить и обновить")
            page.select_option("#wsSyncTarget", self.extension)
            self.listed(page, button="Обновить полностью")
            page.click("#wsCancel")

            self.command(page, "Полное сравнение с базой")
            page.select_option("#wsSyncTarget", "main")
            self.listed(page, "ОбщегоНазначения", button="Сохранить и сравнить")
            self.apply(page)
            self.assertIn("// черновик", self.source(COMMON))
            self.assertEqual((self.runs[-1]["command"], self.runs[-1]["syncMode"]), ("update", "compare"))
            self.assertEqual(len(self.runs), 2)

    def test_extension_review_leaves_the_configuration_draft_open(self):
        with self.bound() as page:
            self.edit(page, COMMON)
            open_module(page, self.added())
            page.evaluate("""id => createMerge({
                post: async body => body.op === "review"
                    ? {title: "База", alerts: [], updateProjects: [id], database: true,
                       rows: [{id: 0, path: ["Дополнение", "Модуль"], file: "Module.bsl", kind: "edit"}]}
                    : {progress: body},
                progress: body => { window.merged = body; }
            }).openReview("test")""", self.extension)
            page.locator(".mergeRow.leaf input").check()
            page.evaluate("() => { active.saving = true; }")
            page.click("#mergeApply")
            expect(page.locator("#mergeMessage")).to_contain_text("Сохраните или закройте")
            page.evaluate("() => { active.saving = false; }")
            page.click("#mergeApply")
            page.click("dialog.question .yes")
            expect(page.locator("#mergeDialog")).to_be_hidden()
            self.assertEqual(page.evaluate("window.merged.selected"), [0])
            self.assertEqual(self.dirty(page), [COMMON])
            self.assertNotIn("// черновик", self.source(COMMON))

    def test_folder_and_git_merge_check_drafts_in_other_projects_before_reload(self):
        other = copytree(self.root, self.folder / "other")
        start(self.root)
        write(self.root, COMMON, "// Новая версия")
        with self.bound() as page:
            self.edit(page, self.added())
            for source in ("folder", "git"):
                page.locator(".projectRow").filter(has_text="src").first.click(button="right")
                page.get_by_role("menuitem", name="Сравнить и объединить…").click()
                if source == "folder":
                    page.fill("#wsCompareFolder", str(other))
                else:
                    page.select_option("#wsCompareSource", "git")
                    expect(page.locator("#wsCommitList")).to_contain_text("Начало")
                page.click("#wsApply")
                page.locator(".mergeRow.leaf input").first.check()
                page.click("#mergeApply")
                expect(page.locator("#mergeMessage")).to_contain_text("Сохраните или закройте")
                self.assertEqual(self.dirty(page), [self.added()])
                page.click("#mergeCancel")
                page.click("dialog.question .yes")
                expect(page.locator("#mergeDialog")).to_be_hidden()

    def test_without_extensions_the_command_has_its_own_window(self):
        with self.bound(extension=False) as page:
            self.edit(page, COMMON)
            self.command(page, "Полное сравнение с базой")
            self.listed(page, "ОбщегоНазначения", button="Сохранить и сравнить")
            expect(page.locator("#wsSyncTarget")).to_have_count(0)
            self.apply(page)
            self.assertIn("// черновик", self.source(COMMON))
            self.assertEqual(self.runs[-1]["syncMode"], "compare")

    def test_failed_save_updates_nothing(self):
        with self.bound() as page:
            self.edit(page, COMMON, "// мой\n")
            self.edit(page, MANAGER)
            (self.root / COMMON).write_text("// чужой\n", "utf-8-sig")
            page.keyboard.press("F7")
            page.click("#wsApply")
            error = page.locator("#wsError")
            expect(error).to_contain_text("База не обновлялась, не удалось сохранить ОбщегоНазначения.")
            expect(error).to_contain_text("Сверьте версии")
            expect(page.locator("#wsDialog")).to_be_visible()
            self.assertEqual(self.runs, [])
            self.assertEqual(sorted(self.dirty(page)), sorted([COMMON, MANAGER]))
            self.assertTrue(self.source(COMMON).startswith("// чужой"))
            self.assertNotIn("// черновик", self.source(MANAGER))
            page.click("#wsCancel")

    def test_rights_are_saved_before_their_role(self):
        documents(self.root)
        with self.bound(extension=False) as page:
            open_module(page, COMMON)
            page.evaluate("async path => show(await resolveFileNode(path), 'object')", ROLE)
            page.locator('#objectPage [data-key="Comment"] textarea').fill("Черновик роли")
            page.evaluate("path => window.openReference(path)", ROLE)
            page.wait_for_function("active?.mode === 'rights' && active.ready")
            page.locator("#roleFlags input:enabled").first.click()
            page.wait_for_function("active.dirty")
            page.keyboard.press("F7")
            expect(page.locator("#wsFields .wsUnsaved li")).to_have_count(2)
            self.apply(page)
            self.assertEqual(self.dirty(page), [])
            self.assertIn("Черновик роли", self.source(ROLE))
            self.assertEqual(len(self.runs), 1)

    def test_update_and_start_of_debugging(self):
        with self.bound(extension=False) as page:
            self.edit(page, COMMON)
            page.keyboard.press("F5")
            expect(page.locator("#wsTitle")).to_have_text("Запуск отладки")
            self.listed(page, "ОбщегоНазначения", button="Сохранить, обновить и запустить")
            page.click("#wsCancel")
            self.assertEqual(self.runs, [])
            page.keyboard.press("F5")
            self.listed(page, "ОбщегоНазначения", button="Сохранить, обновить и запустить")
            self.apply(page)
            self.assertIn("// черновик", self.source(COMMON))
            self.assertEqual([(run["command"], run["syncMode"]) for run in self.runs], [("update", "auto")])


if __name__ == "__main__":
    unittest.main()
