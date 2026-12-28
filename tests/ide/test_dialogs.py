"""Dragging the native HTML dialogs should leave their controls and the modal stack alone."""

from test_module_panel import Browser, expect


def drag(page, handle, dx, dy):
    box = handle.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=4)
    page.mouse.up()


class Dialogs(Browser):
    def test_settings_move_and_stay_inside(self):
        with self.session() as page:
            dialog = page.locator("#wsDialog")
            title = page.locator("#wsTitle")
            for theme in ("light", "dark"):
                page.evaluate("theme => ideTheme.set(theme)", theme)
                page.click("#ideSettings")
                before = dialog.bounding_box()
                key = page.locator('[data-binding="dbgIn"]')
                key.focus()
                drag(page, title, 170, 80)
                moved = dialog.bounding_box()
                self.assertAlmostEqual(moved["x"] - before["x"], 170, delta=1)
                self.assertAlmostEqual(moved["y"] - before["y"], 80, delta=1)
                expect(key).to_be_focused()
                drag(page, title, -900, -500)
                corner = dialog.bounding_box()
                self.assertAlmostEqual(corner["x"], 0, delta=1)
                self.assertAlmostEqual(corner["y"], 0, delta=1)
                drag(page, title, 1100, 750)
                for width, height in ((1500, 900), (860, 600)):
                    page.set_viewport_size(dict(width=width, height=height))
                    page.wait_for_function("""() => {
                        const r = $("wsDialog").getBoundingClientRect();
                        return r.x >= 0 && r.y >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
                    }""")
                page.keyboard.press("Escape")
                expect(dialog).to_be_hidden()
                expect(page.locator("#ideSettings")).to_be_focused()
                page.set_viewport_size(dict(width=1500, height=900))
                page.click("#ideSettings")
                self.assertEqual(dialog.bounding_box(), before)
                page.click("#wsCancel")

    def test_nested_question_and_title_button(self):
        with self.session() as page:
            page.click("#ideSettings")
            dialog = page.locator("#wsDialog")
            parent = dialog.bounding_box()
            page.evaluate('() => { void ask("Продолжить?", {title: "Проверка", yes: "Да"}); }')
            question = page.locator("dialog.question")
            expect(question).to_be_visible()
            start = question.bounding_box()
            drag(page, question.locator(".wsBar"), -120, -60)
            self.assertAlmostEqual(question.bounding_box()["x"], start["x"] - 120, delta=1)
            self.assertEqual(dialog.bounding_box(), parent)
            page.keyboard.press("Escape")
            expect(question).to_be_hidden()
            expect(dialog).to_be_visible()
            page.keyboard.press("Escape")
            page.evaluate('$("problemFilter").click()')
            panel = page.locator("#problemDialog")
            expect(panel).to_be_visible()
            start = panel.bounding_box()
            drag(page, page.locator("#problemDismiss"), -80, 0)
            self.assertEqual(panel.bounding_box(), start)
            page.click("#problemDismiss")
            expect(panel).to_be_hidden()
