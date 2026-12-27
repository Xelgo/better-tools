"""Designer property panel and draft history on a disposable managed form."""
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
        page = browser.new_page(viewport={"width": 1640, "height": 1024})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(7000)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        assert not errors, errors
        tree = page.locator("#outline .part")
        palette = page.locator("#palette")
        kind = palette.locator('[data-key="ElementKind"] select')
        path = palette.locator('[data-key="DataPath"] select')
        color = palette.locator('[data-key="BackColor"]')

        def select_element(key, **options):
            tree.get_by_text(key, exact=True).click(**options)
            if not palette.is_visible():
                page.dispatch_event("#panelToggle", "click")

        select_element(field)
        expect(page.locator("#subject")).to_contain_text("Поле ввода")
        expect(kind).to_have_value("InputField")
        expect(path).to_have_value(data["main"] + "." + data["attr"])
        assert not path.locator("option").filter(has_text=data["table"]).count()
        assert kind.locator('option[value="LabelField"]').count() == 1
        assert not kind.locator('option[value="CheckBoxField"]').count()
        path.select_option(data["main"] + ".Number")
        page.wait_for_function("active.structure?.formSteps?.length === 1 && !active.previewing")
        expect(path).to_have_value(data["main"] + ".Number")
        page.evaluate("historyStep(false)")
        expect(path).to_have_value(data["main"] + "." + data["attr"])
        kind.select_option("RadioButtonField")
        expect(page.locator("#subject")).to_contain_text("Поле переключателя")
        expect(palette.locator('[data-key="RadioButtonType"] select')).to_be_visible()
        expect(palette.locator('[data-key="PasswordMode"]')).to_have_count(0)
        page.evaluate("historyStep(false)")
        expect(kind).to_have_value("InputField")
        page.evaluate("historyStep(true)")
        expect(kind).to_have_value("RadioButtonField")
        visibility = palette.locator('[data-key="UserVisible"] button')
        initial_visibility = visibility.inner_text()
        visibility.click()
        page.uncheck("#formVisibilityCommon")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.evaluate("historyStep(false)")
        expect(visibility).to_have_text(initial_visibility)
        color.locator(".formColorChoice").click()
        options = page.locator("#formColorList option").evaluate_all("items => items.map(o => o.value)")
        assert len(options) == len(set(options))
        assert "style:FormBackColor" in options
        assert "web:Red" in options
        page.select_option("#formColorList", "style:FormBackColor")
        page.click("#wsCancel")
        expect(color.locator(".colorSwatch")).to_have_count(0)
        color.locator(".formColorChoice").click()
        page.select_option("#formColorList", "web:Red")
        page.click("#wsApply")
        expect(color).to_contain_text("web:Red")
        expect(color.locator(".colorSwatch")).to_have_css("background-color", "rgb(255, 0, 0)")
        color.locator(".resetProperty").click()
        expect(color.locator(".colorSwatch")).to_have_count(0)
        page.evaluate("historyStep(false)")
        expect(color).to_contain_text("web:Red")
        shortcut = palette.locator('[data-key="Shortcut"] .formShortcutChoice')
        shortcut.click()
        page.keyboard.press("Control+s")
        expect(page.locator("#formShortcut")).to_have_value("Ctrl+S")
        page.keyboard.press("Escape")
        assert source.read_bytes() == original
        shortcut.click()
        page.keyboard.press("a")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.keyboard.press("Control+Delete")
        expect(page.locator("#formShortcut")).to_have_value("Ctrl+Del")
        page.keyboard.press("Control+Shift+Q")
        page.click("#wsApply")
        expect(shortcut).to_contain_text("Ctrl+Shift+Q")
        shortcut.click()
        page.keyboard.press("Backspace")
        page.click("#wsApply")
        expect(shortcut).not_to_contain_text("Ctrl+Shift+Q")
        page.evaluate("historyStep(false)")
        expect(shortcut).to_contain_text("Ctrl+Shift+Q")
        font = palette.locator('[data-key="Font"] .formFontChoice')
        font.click()
        page.fill("#formFontFace", "Arial")
        page.fill("#formFontSize", "13")
        page.check("#formFontBold")
        page.click("#wsApply")
        expect(font).to_contain_text("Arial")
        expect(font).to_contain_text("13")
        palette.locator('[data-key="Font"] .resetProperty').click()
        expect(font).not_to_contain_text("Arial")
        page.evaluate("historyStep(false)")
        expect(font).to_contain_text("Arial")
        page.click("#addFormAttribute")
        for code in ("TextDocument", "FormattedDocument", "PDFDocument"):
            expect(page.locator(f'#metadataTypes input[value="{code}"]')).to_be_visible()
        page.keyboard.press("Escape")
        page.click('#outline [data-ref="0"]')
        page.click("#addFormElement")
        page.select_option("#formElementKinds", "InputField")
        expect(page.locator("#formFieldKind")).to_have_value("InputField")
        page.select_option("#formFieldKind", "RadioButtonField")
        page.click("#wsApply")
        expect(kind).to_have_value("RadioButtonField")
        page.evaluate("historyStep(false)")
        page.click("#addFormElement")
        page.select_option("#formElementKinds", "LabelDecoration")
        page.click("#wsApply")
        expect(kind).to_have_value("LabelDecoration")
        decoration = page.evaluate("active.byId.get(active.ref).name")
        expect(page.locator("#subject")).to_contain_text("Декорация")
        kind.select_option("PictureDecoration")
        expect(palette.locator('[data-key="PictureSize"]')).to_be_visible()
        select_element(field, modifiers=["ControlOrMeta"])
        expect(palette.locator('[data-key="ElementKind"]')).to_have_count(0)
        assert source.read_bytes() == original
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        doc = xml(source)
        assert doc.findtext(f"ChildItems/RadioButtonField[@name='{field}']/BackColor") == "web:Red"
        assert doc.findtext(f"ChildItems/RadioButtonField[@name='{field}']/Shortcut") == "Ctrl+Shift+Q"
        attrs = doc.find(f"ChildItems/RadioButtonField[@name='{field}']/Font").attrib
        assert attrs["faceName"] == "Arial" and attrs["height"] == "13" and attrs["bold"] == "true"
        assert doc.find(f"ChildItems/PictureDecoration[@name='{decoration}']") is not None
        page.reload()
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        select_element(field)
        expect(kind).to_have_value("RadioButtonField")
        expect(color).to_contain_text("web:Red")
        expect(font).to_contain_text("Arial")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp) / "project")
    print("Form property view, field and decoration kinds, data path, colors and history OK")
