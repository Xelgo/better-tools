"""Default Command shortcuts and notifications after saving object properties."""

from test_module_panel import Browser, CATALOG, COMMON, expect, open_module

CARD = f"Catalogs/{CATALOG}.xml"


class ObjectCommands(Browser):
    def test_command_shift_m(self):
        with self.session() as page:
            open_module(page, COMMON)
            # Exercise the Command alias even on the Linux runner.
            expect(page.locator("#problems")).to_be_hidden()
            page.keyboard.press("Meta+Shift+m")
            expect(page.locator("#problems")).to_be_visible()

    def test_command_s_in_help(self):
        with self.session() as page:
            page.evaluate("async path => treeProperties.open(await resolveFileNode(path), 'Help')", CARD)
            page.fill("#helpSource", "<html><body>Проверка</body></html>")
            page.keyboard.press("Meta+s")
            expect(page.locator("#wsDialog")).to_be_hidden()
            help_file = self.root / "Catalogs" / CATALOG / "Ext/Help/ru.html"
            self.assertIn("Проверка", help_file.read_text("utf-8-sig"))

    def test_new_draft_before_watcher_sees_save(self):
        with self.session() as page:
            # Deliver the notification only after the user has started a second edit.
            page.route("**/api/source-changes?*", lambda route: route.abort())
            page.evaluate("path => openReference(path)", CARD)
            comment = page.locator('#objectPage [data-key="Comment"] textarea')
            comment.fill("Сохранено")
            page.click("#save")
            status = page.locator("#status")
            expect(status).to_contain_text("Сохранено")
            comment.fill("Черновик")
            refresh = "refreshBorrowedMetadata(projects.forPath(active.path), [active.path])"
            page.evaluate(refresh)
            expect(status).to_contain_text("Есть изменения")
            path = self.root / CARD
            path.write_bytes(path.read_bytes() + b"\n")
            page.evaluate(refresh)
            expect(status).to_contain_text("Изменён состав объекта")
            expect(comment).to_have_value("Черновик")
