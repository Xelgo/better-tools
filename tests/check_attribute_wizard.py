"""Exercise the property palette and selective rename against real disposable projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os

from check_bsl_extension import update_project
from check_extension_borrow import describe, descriptor
from check_forms import expect, name, reader, sync_playwright, write
from clean_dump import field, launch
from metadata import Dump, xml
from unittest.mock import patch

import attribute_rename
import project_writes
from projects import Workspace
from storage import workspace_scope


def batch(folder):
    root = folder / "Конфигурация"
    owner, old, new = name(), name(), name()
    names = [name() for _ in range(24)]
    describe(root, "Configuration.xml", descriptor("Configuration", name(), children=
             "".join(f"<Catalog>{n}</Catalog>" for n in [owner, *names])))
    describe(root, f"Catalogs/{owner}.xml", descriptor("Catalog", owner, children=field(old)))
    modules = []
    for i, n in enumerate(names):
        describe(root, f"Catalogs/{n}.xml", descriptor("Catalog", n))
        module = root / f"Catalogs/{n}/Ext/ObjectModule.bsl"
        module.parent.mkdir(parents=True)
        module.write_text(f"// {old.lower()}", encoding="utf-16" if i % 2 else "utf-8-sig")
        modules.append(module)
    for path in (".metadata", ".BetterTools", ".git", ".build", "Вложенный"):
        write(root, path + "/ignored.bsl", old)
    ws = Workspace(Dump(root), index=folder / "profile/workspaces/test.json")
    try:
        with workspace_scope(ws), patch.object(ws, "nested", return_value={str(root / "Вложенный")}):
            args = dict(path=f"Catalogs/{owner}.xml", wizard=True, fqn=f"Catalog.{owner}.Attribute.{old}")
            review = attribute_rename.run(ws, args)
            with patch.object(attribute_rename.usages, "core", None):
                fallback = attribute_rename.run(ws, args)
            assert review["changes"] == fallback["changes"] and review["attention"] == fallback["attention"]
            assert len(review["attention"]) == len(names)
            skipped = review["attention"][-1]["path"]
            write(root, skipped, "// Изменено после открытия")
            args.update(confirmed=True, reviewToken=review["reviewToken"], revision=review["revision"],
                        selected=list(range(len(names) - 1)), newName=new)
            with patch.object(attribute_rename.Plan, "candidates", side_effect=AssertionError("Повторный поиск")), \
                    patch.object(attribute_rename.Plan, "module_rows", side_effect=AssertionError("Повторный разбор BSL")), \
                    patch.object(project_writes, "fingerprint", wraps=project_writes.fingerprint) as reads:
                attribute_rename.run(ws, args, apply=True)
                assert reads.call_count < 8 * len(names), reads.call_count
            for i, module in enumerate(modules):
                if module == root / skipped:
                    assert module.read_text("utf-8-sig") == "// Изменено после открытия"
                else:
                    assert module.read_text("utf-16" if i % 2 else "utf-8-sig") == f"// {new}"
    finally:
        ws.close()


def scenario(browser, folder, separate, analyzer):
    root = folder / "Проект"
    workspace = folder / "Область" if separate else root
    workspace.mkdir(parents=True)
    owner, other, old, new = (name() for _ in range(4))
    new += "После"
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
        preview = page.request.post(url + "/api/attribute-rename-review", headers=headers,
                                    data=dict(target, reviewToken=review["reviewToken"], previewPath=module))
        assert not preview.ok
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
        entries = page.locator("#renameList button")
        page.locator("#renameNew").press("ArrowDown")
        expect(entries.first).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(entries.nth(1)).to_be_focused()
        expect(choices.nth(1)).not_to_be_checked()
        expect(choices.first).to_be_checked()
        page.wait_for_function("""([old, name]) => {
          const diff = monaco.editor.getDiffEditors().find(d => d.getContainerDomNode().closest("#renameDiff"));
          if (!diff?.getModel()) return false;
          const left = diff.getOriginalEditor(), right = diff.getModifiedEditor();
          return left.getSelection().startLineNumber === 3 &&
            left.getModel().getValueInRange(left.getSelection()) === old &&
            right.getModel().getValueInRange(right.getSelection()) === old &&
            right.getSelection().startColumn - left.getSelection().startColumn === name.length - old.length &&
            right.getModel().getLineContent(3).includes("Эл." + name);
        }""", arg=[old, new])
        if analyzer:
            expect(page.locator("#renameLint")).to_have_attribute("data-state", "ready", timeout=60000)
        choices.nth(1).check()
        page.fill("#renameNew", new + "Изменено")
        page.wait_for_function("""name => monaco.editor.getDiffEditors().some(d =>
          d.getModel()?.modified.getLineContent(3).includes("ЭтотОбъект." + name))""", arg=new + "Изменено")
        page.fill("#renameNew", new)
        choices.nth(1).uncheck()
        entries.last.click()
        page.wait_for_function("""name => monaco.editor.getDiffEditors().some(d =>
          d.getModel()?.modified.getLanguageId() === "xml" && d.getModel().modified.getValue().includes(name))""", arg=new)
        entries.nth(2).click()
        page.wait_for_function("""() => monaco.editor.getDiffEditors().some(d =>
          d.getModel()?.modified.getLanguageId() === "bsl" && d.getModifiedEditor().getSelection().startLineNumber === 4)""")
        expect(page.locator("#renameList ins")).to_have_count(1)
        page.keyboard.press("ControlOrMeta+Shift+h")
        expect(page.locator("#renameList ins")).to_have_count(5)
        expect(page.locator("#renameList ins").first).to_have_text(new)

        def marked():
            return choices.evaluate_all("boxes => boxes.map(box => box.checked)")

        page.keyboard.press("ArrowUp")
        expect(entries.nth(1)).to_be_focused()
        page.keyboard.press("Shift+ArrowDown")
        page.keyboard.press("Space")
        assert marked() == [True, True, True, False]
        page.keyboard.press("Space")
        assert marked() == [True, False, False, False]
        entries.nth(1).click()
        entries.nth(3).click(modifiers=["ControlOrMeta"])
        page.keyboard.press("Space")
        assert marked() == [True, True, False, True]
        entries.nth(1).click(modifiers=["ControlOrMeta"])
        page.keyboard.press("Space")
        assert marked() == [True, True, False, False]
        entries.nth(1).click()
        entries.nth(3).click(modifiers=["Shift"])
        page.keyboard.press("Space")
        assert all(marked())
        page.click("#renameNone")
        assert not any(marked())
        expect(page.locator("#renameList input:disabled")).to_be_checked()
        page.click("#renameAll")
        assert all(marked())
        page.click("#renameNone")
        entries.last.click()
        page.keyboard.press("Space")
        expect(page.locator("#renameList input:disabled")).to_be_checked()
        entries.first.click()
        page.keyboard.press("Space")
        assert marked() == [True, False, False, False]
        page.locator("#renameNew").press("End")
        page.keyboard.press("Space")
        expect(page.locator("#renameNew")).to_have_value(new + " ")
        page.keyboard.press("Backspace")
        assert marked() == [True, False, False, False]
        if separate:
            choices.nth(1).check()
            choices.nth(2).click(modifiers=["Shift"])
            expect(choices.nth(1)).to_be_checked()
            choices.nth(1).click(modifiers=["Shift"])
            expect(choices.nth(2)).not_to_be_checked()
        choices.nth(3).check()
        page.click("#renameApply")
        expect(page.locator("#renameAttribute")).not_to_be_visible()
        assert not page.evaluate("monaco.editor.getModels().some(m => m.uri.scheme === 'rename-preview')")
        expect(page.locator("#outline [data-ref]").get_by_text(new, exact=True)).to_be_visible()
        assert xml(card).find(".//Attribute").get("uuid") == uid
        assert (root / module).read_bytes() == before.replace(
            f"Эл.{old}".encode(), f"Эл.{new}".encode(), 1).replace(f"// {old}".encode(), f"// {new}".encode())
        assert (root / ".BetterTools/skip.bsl").read_text("utf-8-sig") == old
        if separate:
            write(root, module, f"// {new}\n" * 1005)
            button.click()
            expect(entries).to_have_count(80)
            entries.last.click()
            page.keyboard.press("Shift+ArrowDown")
            expect(entries.first).to_be_focused()
            page.keyboard.press("Space")
            expect(page.locator("#renameCount")).to_have_text("Замен в модулях — 2 из 1005")
            page.keyboard.press("ArrowUp")
            expect(entries.last).to_be_focused()
            expect(choices.last).to_be_checked()
            page.click("#renameAll")
            expect(page.locator("#renameCount")).to_have_text("Замен в модулях — 1005 из 1005")
            page.click("#renameNone")
            expect(page.locator("#renameCount")).to_have_text("Замен в модулях — 0 из 1005")
            page.keyboard.press("Escape")
            assert not (root / ".metadata").exists()
        assert not errors, errors
    page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        batch(Path(tmp) / "batch")
        browser = launch(pw)
        scenario(browser, Path(tmp) / "direct", False, not os.getenv("ONEC_NO_LSP"))
        os.environ["ONEC_NO_LSP"] = "1"
        scenario(browser, Path(tmp) / "outside", True, False)
        browser.close()
    print("Attribute wizard OK")
