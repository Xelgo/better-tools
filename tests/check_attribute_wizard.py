"""Exercise the property palette and selective rename against real disposable projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os

from check_bsl_extension import update_project
from check_extension_borrow import describe, descriptor
from check_forms import expect, name, reader, sync_playwright, write
from clean_dump import field, launch
from metadata import xml


def scenario(browser, folder, separate, analyzer):
    root = folder / "Проект"
    workspace = folder / "Область" if separate else root
    workspace.mkdir(parents=True)
    owner, other, old, new = (name() for _ in range(4))
    describe(root, "Configuration.xml", descriptor("Configuration", name(), children=
             f"<Catalog>{owner}</Catalog><Catalog>{other}</Catalog>"))
    for catalog in (owner, other):
        describe(root, f"Catalogs/{catalog}.xml", descriptor("Catalog", catalog, children=field(old)))
    card = root / f"Catalogs/{owner}.xml"
    uid = xml(card).find(".//Attribute").get("uuid")
    module = f"Catalogs/{other}/Ext/ObjectModule.bsl"
    text = (f"Процедура Тест() Экспорт\n    Эл = Справочники.{owner}.СоздатьЭлемент();\n"
            f"    Эл.{old} = ЭтотОбъект.{old};\n"
            f'    Текст = "ВЫБРАТЬ Т.{old}"; // {old}\n'
            f"    Эл.{old}Доп = 1;\nКонецПроцедуры\n")
    write(root, module, text)
    before = (root / module).read_bytes()
    write(root, ".BetterTools/skip.bsl", old)
    page = browser.new_page(viewport={"width": 1450, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(e.stack))
    with reader(workspace) as url:
        if separate:
            update_project(page, url, root, kind="configuration")
        headers = {"Origin": url, "X-1C-Editor": "1"}
        target = dict(path=f"Catalogs/{owner}.xml", wizard=True, fqn=f"Catalog.{owner}.Attribute.{old}")
        response = page.request.post(url + "/api/attribute-rename-review", headers=headers, data=target)
        assert response.ok, response.text()
        review = response.json()
        request = dict(target, confirmed=True, reviewToken=review["reviewToken"], revision=review["revision"],
                       selected=[0], newName=new)
        original = card.read_bytes()
        for invalid in (dict(confirmed=False), dict(selected=[-1]), dict(newName="Наименование")):
            result = page.request.post(url + "/api/attribute-rename", headers=headers, data=request | invalid)
            assert not result.ok and card.read_bytes() == original and (root / module).read_bytes() == before
        (root / module).write_bytes(before + b"// edit")
        result = page.request.post(url + "/api/attribute-rename", headers=headers, data=request)
        assert not result.ok and card.read_bytes() == original and (root / module).read_bytes() == before + b"// edit"
        (root / module).write_bytes(before)
        page.goto(url)
        page.fill("#filter", owner)
        page.locator("#tree .label", has_text=owner).first.click()
        page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
        page.locator("#outline [data-ref]").get_by_text(old, exact=True).click()
        button = page.locator('#palette [data-key="Name"] button').first
        button.click(timeout=5000)
        expect(page.locator("#renameOld")).to_have_value(old)
        page.keyboard.press("Escape")
        assert (root / module).read_bytes() == before
        button.click()
        page.fill("#renameNew", new)
        choices = page.locator("#renameList input:enabled")
        expect(choices).to_have_count(4)
        if analyzer:
            expect(choices.first).to_be_checked(timeout=240000)
        else:
            expect(choices.first).not_to_be_checked()
            choices.first.check()
        for i in (1, 2, 3):
            expect(choices.nth(i)).not_to_be_checked()
        expect(page.locator("#renameList ins")).to_have_count(1)
        page.keyboard.press("ControlOrMeta+Shift+h")
        expect(page.locator("#renameList ins")).to_have_count(5)
        expect(page.locator("#renameList ins").first).to_have_text(new)
        if separate:
            choices.nth(1).check()
            choices.nth(2).click(modifiers=["Shift"])
            expect(choices.nth(1)).to_be_checked()
            choices.nth(1).click(modifiers=["Shift"])
            expect(choices.nth(2)).not_to_be_checked()
        choices.nth(3).check()
        page.click("#renameApply")
        expect(page.locator("#renameAttribute")).not_to_be_visible()
        expect(page.locator("#outline [data-ref]").get_by_text(new, exact=True)).to_be_visible()
        assert xml(card).find(".//Attribute").get("uuid") == uid
        assert (root / module).read_bytes() == before.replace(
            f"Эл.{old}".encode(), f"Эл.{new}".encode(), 1).replace(f"// {old}".encode(), f"// {new}".encode())
        assert (root / ".BetterTools/skip.bsl").read_text("utf-8-sig") == old
        if separate:
            assert not (root / ".metadata").exists()
        assert not errors, errors
    page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = launch(pw)
        scenario(browser, Path(tmp) / "direct", False, not os.getenv("ONEC_NO_LSP"))
        os.environ["ONEC_NO_LSP"] = "1"
        scenario(browser, Path(tmp) / "outside", True, False)
        browser.close()
    print("Attribute wizard OK")
