"""Designer-style string controls on an independently named form, issue #386."""
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import expect, project, reader, sync_playwright
from clean_dump import launch
from metadata import xml


def exercise(root):
    data = project(root)
    source = root / data["path"] / "Ext/Form.xml"
    original = source.read_bytes()
    field = xml(source).find("ChildItems/InputField").get("name")
    with reader(root) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1640, "height": 1050})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        palette = page.locator("#palette")
        page.locator("#outline .part").get_by_text(field, exact=True).click()
        if not palette.is_visible():
            page.dispatch_event("#panelToggle", "click")

        def row(key):
            return palette.locator(f'[data-key="{key}"]')

        kind = row("ElementKind").locator("select")
        kinds = ["InputField", "LabelField", "RadioButtonField", "PictureField", "HTMLDocumentField", "TextDocumentField"]
        assert kind.locator("option").evaluate_all("items=>items.map(o=>o.value)") == kinds
        counts = [[17, 35, 7, 13], [15, 6, 7, 11], [14, 7, 5, 6], [15, 11, 7, 9],
                  [12, 7, 3, 9], [13, 7, 6, 9]]
        checks = [
            ("Mask", "InputHint", 16), ("Hiperlink", "Border", 3), ("RadioButtonType", "ChoiceList", 1),
            ("ValuesPicture", "Zoomable", 6), ("Output", "BorderColor", 6), ("Output", "TextColor", 4)]
        for current, (key, other, count) in zip(kinds, checks):
            if current != "InputField":
                kind.select_option(current)
            expect(kind).to_have_value(current)
            expect(palette.locator("summary")).to_have_text(
                ["Основные", "Использование", "Оформление", "Расположение", "События"])
            actual = palette.locator("details").evaluate_all("els=>els.map(el=>el.querySelectorAll('.property').length)")
            assert actual == [*counts[kinds.index(current)], count], (current, actual)
            first = palette.locator("details").first.locator(".property").evaluate_all("rows=>rows.map(r=>r.dataset.key)")
            assert first[:6] == ["Name", "Title", "ElementKind", "DataPath", "TitleLocation", "Visible"], first
            expect(row(key)).to_be_visible()
            expect(row(other)).to_be_visible()
            expect(row("ShowInFooter")).to_have_count(0)
            for hidden in ("MinWidth", "AvailableTypes", "ChoiceListButton"):
                expect(row(hidden)).to_have_count(0)
            expect(row("ReadOnly")).to_have_count(0 if current == "HTMLDocumentField" else 1)
            events = palette.locator(".eventProperty select")
            expect(events).to_have_count(count)
            assert events.first.get_attribute("id") == "event-OnChange"
            assert palette.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            assert kind.bounding_box()["width"] > palette.bounding_box()["width"] * 0.39
            assert row("Title").bounding_box()["height"] > row("Visible").bounding_box()["height"]
            if current != "RadioButtonField":
                assert row("Width").bounding_box()["y"] == row("Height").bounding_box()["y"]
            if current == "RadioButtonField":
                expect(row("ItemTitleHeight")).to_be_visible()
                expect(row("ItemHeight")).to_have_count(0)
                row("RadioButtonType").locator("select").select_option("Tumbler")
                expect(row("ItemHeight")).to_be_visible()
                expect(row("EqualColumnsWidth")).to_be_visible()
                # Designer 8.5.1 keeps both the caption and the item height for a tumbler.
                expect(row("ItemTitleHeight")).to_be_visible()
                expect(row("BackColor")).to_be_visible()
                page.evaluate("historyStep(false)")
            if current == "InputField":
                name = row("Name").locator("input")
                name.fill(field + "New")
                name.press("Enter")
                expect(name).to_have_value(field + "New")
                page.wait_for_function("active.byId.get(active.ref).name.endsWith('New') && !active.previewing")
                page.evaluate("historyStep(false)")
                expect(name).to_have_value(field)
                page.keyboard.press("Control+Alt+i")
                expect(page.locator("#filterProps")).to_be_focused()
                page.fill("#filterProps", "РежимПароля")
                expect(row("PasswordMode")).to_be_visible()
                page.fill("#filterProps", "")
                row("DataPath").locator(".chooseFieldPath").click()
                page.fill("#fieldPathSearch", data["attr"])
                expect(page.locator("#fieldPathOptions option")).to_have_count(1)
                page.keyboard.press("Escape")
                row("AutoMaxWidth").locator("input").uncheck()
                expect(row("MaxWidth")).to_be_visible()
                page.evaluate("historyStep(false)")
                expect(row("MaxWidth")).to_have_count(0)
                page.click("#sortProps")
                expect(row("ShowInFooter")).to_have_count(0)
                page.click("#sortProps")
                row("CommandSet").locator("button").click()
                expect(page.locator("#wsDialog")).to_be_visible()
                page.keyboard.press("Escape")
            if current == "PictureField":
                expect(row("FileDragMode").locator("select")).to_be_disabled()
                row("EnableDrag").locator("input").check()
                expect(row("FileDragMode").locator("select")).to_be_enabled()
                page.evaluate("historyStep(false)")
            if current.endswith("DocumentField"):
                expect(row("Width").locator("input")).to_have_value("50")
                expect(row("Height").locator("input")).to_have_value("10")
        assert source.read_bytes() == original
        row("Width").locator("input").fill("65")
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        assert xml(source).findtext(f"ChildItems/TextDocumentField[@name='{field}']/Width") == "65"
        page.reload()
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        page.locator("#outline .part").get_by_text(field, exact=True).click()
        expect(kind).to_have_value("TextDocumentField")
        expect(row("Width").locator("input")).to_have_value("65")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp) / "project")
    print("Six string field property panels OK")
