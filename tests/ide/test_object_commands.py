"""Default Command shortcuts and notifications after saving object properties."""

from test_module_panel import Browser, CATALOG, COMMON, expect, open_module

CARD = f"Catalogs/{CATALOG}.xml"
OPEN_HELP = "async path => treeProperties.open(await resolveFileNode(path), 'Help')"
BLOCKS_CLOSE = '() => !window.dispatchEvent(new Event("beforeunload", {cancelable: true}))'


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
            page.evaluate(OPEN_HELP, CARD)
            page.fill("#helpSource", "<html><body>Проверка</body></html>")
            page.keyboard.press("Escape")
            page.keyboard.press("Meta+s")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertFalse(page.evaluate(BLOCKS_CLOSE))
            help_file = self.root / "Catalogs" / CATALOG / "Ext/Help/ru.html"
            self.assertIn("Проверка", help_file.read_text("utf-8-sig"))

    def test_close_window_with_help_draft(self):
        with self.session() as page:
            page.evaluate(OPEN_HELP, CARD)
            source = page.locator("#helpSource")
            original = source.input_value()
            self.assertFalse(page.evaluate(BLOCKS_CLOSE))
            source.fill("Черновик")
            self.assertTrue(page.evaluate(BLOCKS_CLOSE))
            source.fill(original)
            self.assertFalse(page.evaluate(BLOCKS_CLOSE))
            source.fill("Ещё один черновик")
            page.click("#wsCancel")
            self.assertFalse(page.evaluate(BLOCKS_CLOSE))

    def test_escape_with_help_draft(self):
        with self.session() as page:
            page.evaluate(OPEN_HELP, CARD)
            source = page.locator("#helpSource")
            original = source.input_value()
            for text, focus in (("Черновик", "#helpSource"), ("Дополнение", "#wsCancel")):
                source.fill(text)
                page.focus(focus)
                page.keyboard.down("Escape")
                page.keyboard.down("Escape")  # Holding the key must not discard the draft.
                page.keyboard.up("Escape")
                expect(source).to_be_visible()
                expect(source).to_have_value(text)
                expect(page.locator("#wsError")).to_contain_text("ещё раз Esc")
            page.keyboard.press("Escape")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertFalse(page.evaluate(BLOCKS_CLOSE))
            page.evaluate(OPEN_HELP, CARD)
            expect(source).to_have_value(original)
            page.keyboard.press("Escape")
            expect(page.locator("#wsDialog")).to_be_hidden()

    def test_escape_during_failed_help_save(self):
        pending = []
        with self.session(route=("**/api/save", lambda route: pending.append(route))) as page:
            page.evaluate(OPEN_HELP, CARD)
            source = page.locator("#helpSource")
            source.fill("Черновик")
            with page.expect_request("**/api/save") as save:
                page.keyboard.press("ControlOrMeta+s")
            self.assertEqual(save.value.post_data_json["treeProperty"], "Help")
            expect(page.locator("#wsForm")).to_have_js_property("inert", True)
            # A Playwright DOM check between key presses would renew user activation in Chromium.
            page.evaluate("""() => {
                const error = document.querySelector("#wsError");
                new MutationObserver(() => console.log(error.textContent)).observe(error, {childList: true});
            }""")
            page.keyboard.press("Escape")
            message = "Файл изменился на диске"
            with page.expect_event("console", predicate=lambda msg: msg.text == message):
                pending[0].fulfill(status=409, json={"error": message})
            page.keyboard.press("Escape")
            expect(source).to_be_visible()
            expect(source).to_have_value("Черновик")
            expect(page.locator("#wsError")).to_contain_text("ещё раз Esc")

    def test_undo_typing_in_crlf_help(self):
        path = self.root / "Catalogs" / CATALOG / "Ext/Help/ru.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"<p>Help</p>\r\n")
        with self.session() as page:
            page.evaluate(OPEN_HELP, CARD)
            source = page.locator("#helpSource")
            expect(source).to_have_value("<p>Help</p>\n")
            page.keyboard.press("a")
            self.assertTrue(page.evaluate(BLOCKS_CLOSE))
            page.keyboard.press("Backspace")
            self.assertFalse(page.evaluate(BLOCKS_CLOSE))
            expect(page.locator("#wsTitle")).not_to_contain_text("*")
            page.keyboard.press("Escape")
            expect(page.locator("#wsDialog")).to_be_hidden()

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
