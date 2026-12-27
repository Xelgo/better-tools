"""Disposable Designer project, real Git subdirectory and desktop reader."""

import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from metadata import Dump
from metadata_merge import Comparison
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch, open_support
from projects import Workspace


def check_folder_picker():
    # Keep the reader's isolated import path and replace only the interactive dialog.
    script = """
import runpy, sys
from tkinter import filedialog
picker = sys.argv[1]
sys.argv = [picker, "folder"]
for path in ("C:/Проекты/Моя база", ""):
    filedialog.askdirectory = lambda parent: path
    runpy.run_path(picker, run_name="__main__")
"""
    output = subprocess.check_output(
        [sys.executable, "-I", "-X", "utf8", "-c", script, "ZCode/packages/desktop/one-c/platform1c.py"],
        encoding="utf-8",
    )
    assert output.splitlines() == ["C:/Проекты/Моя база", ""], output


def closed_delivery():
    # A standalone distributive with a single rule suffices to exercise the global edit check.
    key = "11111111-1111-1111-1111-111111111111"
    return (
        f'{{6,1,1,{key},1,{key},"1.0","1С","Пример",1,1,0,{key},{key},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}'
    ).encode()


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("Unexpected write")


def add_form_sources(root, other):
    for target in (root, other):
        cfg = target / "Configuration.xml"
        cfg.write_text(cfg.read_text("utf-8-sig").replace("</ChildObjects>",
                       "<Document>Заказ</Document></ChildObjects>"), "utf-8")
        (target / "Documents").mkdir()
        extra = "<Form>Дополнение</Form>" if target == other else ""
        (target / "Documents/Заказ.xml").write_text(
            '<MetaDataObject><Document uuid="44444444-4444-4444-4444-444444444444">'
            '<Properties><Name>Заказ</Name></Properties><ChildObjects>'
            '<Attribute uuid="55555555-5555-5555-5555-555555555555"><Properties><Name>Номер</Name></Properties></Attribute>'
            f'<Form>Основная</Form>{extra}</ChildObjects></Document></MetaDataObject>', "utf-8")
    form = other / "Documents/Заказ/Forms/Дополнение"
    (form / "Ext/Form").mkdir(parents=True)
    form.with_suffix(".xml").write_text(
        '<MetaDataObject><Form uuid="66666666-6666-6666-6666-666666666666">'
        '<Properties><Name>Дополнение</Name></Properties></Form></MetaDataObject>', "utf-8")
    (form / "Ext/Form.xml").write_text("<Form><ChildItems/></Form>", "utf-8")
    (form / "Ext/Form/Module.bsl").write_text("// Код формы", "utf-8-sig")


def check_form_selection(base):
    root, other = base / "local", base / "incoming"
    for folder in (root, other):
        (folder / "Ext").mkdir(parents=True)
        (folder / "Configuration.xml").write_text(
            '<MetaDataObject><Configuration uuid="11111111-1111-1111-1111-111111111111">'
            '<Properties><Name>Пример</Name></Properties><ChildObjects></ChildObjects>'
            '</Configuration></MetaDataObject>', "utf-8")
    add_form_sources(root, other)
    form = Path("Documents/Заказ/Forms/Дополнение")
    (other / form / "Ext/Form/Module.bsl").unlink()
    project = dict(id="test", label="Пример", kind="configuration", path=str(root))
    opened = closed_delivery().replace(b"{6,1,", b"{6,0,")

    def support(data):
        for folder in (root, other):
            (folder / "Ext/ParentConfigurations.bin").write_bytes(data)

    for uid in (b"66666666-6666-6666-6666-666666666666", b"44444444-4444-4444-4444-444444444444", None):
        support(closed_delivery() if uid is None else opened.replace(
            b"11111111-1111-1111-1111-111111111111", uid).replace(b'",1,1,0,', b'",1,0,0,'))
        with closing(Comparison(1, "test")) as review:
            review.compare(project, other)
            assert len(review.rows) == 3 and all(r["locked"] for r in review.rows)
            reject(lambda: review.apply([0, 1, 2]))

    support(opened)
    layout = other / form / "Ext/Form.xml"
    descriptor = other / form.with_suffix(".xml")
    original = descriptor.read_bytes()
    descriptor.write_bytes(original.replace("Дополнение".encode(), b"Other"))
    with closing(Comparison(1, "test")) as review:
        review.compare(project, other)
        assert all(r["locked"] for r in review.rows)
    descriptor.write_bytes(original)
    with closing(Comparison(1, "test")) as review:
        review.compare(project, other)
        assert len(review.rows) == 3 and not any(r["locked"] for r in review.rows)
        assert "Дополнение" in review.detail(0)["right"]
        reject(lambda: review.apply([0, 1]))
        layout.write_text("<Form/>", "utf-8")
        reject(lambda: review.apply([0, 1, 2]))
        assert not (root / form.with_suffix(".xml")).exists()
    with closing(Comparison(1, "test")) as review:
        review.compare(project, other)
        assert review.apply([0, 1, 2]) == 3
    with closing(Comparison(1, "test")) as review:
        review.compare(project, other)
        assert not review.rows

    # An existing local form cannot be unlocked using a different incoming UUID.
    support(opened.replace(b"11111111-1111-1111-1111-111111111111",
                           b"66666666-6666-6666-6666-666666666666").replace(b'",1,1,0,', b'",1,0,0,'))
    descriptor.write_bytes(original.replace(b"6", b"7"))
    layout.write_text("<Form><Items/></Form>", "utf-8")
    with closing(Comparison(1, "test")) as review:
        review.compare(project, other)
        assert len(review.rows) == 2 and all(r["locked"] for r in review.rows)


def exercise(base):
    root = base / "repo/cf"
    module = "CommonModules/Обмен/Ext/Module.bsl"
    (root / module).parent.mkdir(parents=True)
    cfg = root / "Configuration.xml"
    cfg.write_text(
        '<MetaDataObject><Configuration uuid="11111111-1111-1111-1111-111111111111">'
        "<Properties><Name>Пример</Name><Comment>А</Comment><Version>1</Version></Properties>"
        "<ChildObjects><CommonModule>Обмен</CommonModule></ChildObjects></Configuration></MetaDataObject>"
    )
    (root / "CommonModules/Обмен.xml").write_text(
        '<MetaDataObject><CommonModule uuid="22222222-2222-2222-2222-222222222222">'
        "<Properties><Name>Обмен</Name></Properties></CommonModule></MetaDataObject>"
    )
    (root / module).write_text("// Версия из Git")
    for args in [
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "Начало"],
    ]:
        subprocess.run(["git", "-C", root.parent, *args], check=True)
    other = base / "original"
    shutil.copytree(root, other)
    cfg.write_text(cfg.read_text().replace(">А<", ">Б<").replace(">1<", ">2<"))
    (root / module).write_text("// Локальный")
    ws = Workspace(Dump(root), base / "state/index.json")

    def command(op, **params):
        return ws.change(dict(op=op, revision=ws.state["revision"], **params))

    def preview():
        return command("compare", id="main", source="folder", path=str(other))

    def apply(view, ids):
        return command("merge", token=view["token"], selected=ids, confirm=True)

    try:
        v = preview()
        assert len(v["rows"]) == 3, v
        assert all("Имя" not in r["path"] for r in v["rows"])
        mid = next(r["id"] for r in v["rows"] if r["file"] == module)
        xml_id = next(r["id"] for r in v["rows"] if r["file"] != module)
        entry = dict(index=mid, text="Изменён")
        for ids, results in [
            ([mid], [entry, entry]),
            ([mid], [dict(index=mid, text="\x00")]),
            ([xml_id], [entry]),
            ([xml_id], [dict(index=xml_id, text="XML")]),
        ]:
            reject(lambda: command("merge", token=v["token"], selected=ids, confirm=True, moduleResults=results))
        original = cfg.read_bytes()
        cfg.write_bytes(original + b" ")
        reject(lambda: apply(v, [r["id"] for r in v["rows"]]))
        reject(lambda: command("merge", token=v["token"], selected=[mid], confirm=True, moduleResults=[entry]))
        assert (root / module).read_text() == "// Локальный"
        cfg.write_bytes(original)
        (root / "Ext").mkdir()
        rules = root / "Ext/ParentConfigurations.bin"
        rules.write_bytes(closed_delivery())
        v = preview()
        assert all(r["locked"] for r in v["rows"])
        reject(lambda: apply(v, [0]))
        reject(lambda: command("merge", token=v["token"], selected=[mid], confirm=True, moduleResults=[entry]))
        rules.unlink()
        v = preview()
        apply(v, [next(r["id"] for r in v["rows"] if r["left"] == "Б")])
        assert ">А<" in cfg.read_text() and ">2<" in cfg.read_text()
        reject(lambda: apply(v, [0]))
        original = (other / "Configuration.xml").read_text()
        (other / "Configuration.xml").write_text(
            original.replace(
                "</ChildObjects>",
                "<CommonModule>Первый</CommonModule><CommonModule>Второй</CommonModule></ChildObjects>",
            )
        )
        for name in ("Первый", "Второй"):
            (other / f"CommonModules/{name}.xml").write_text(
                (other / "CommonModules/Обмен.xml")
                .read_text()
                .replace("Обмен", name)
                .replace("22222222", "33333333" if name == "Первый" else "44444444")
            )
        v = preview()
        chosen = [r["id"] for r in v["rows"] if "Первый" in r["path"]]
        assert len(chosen) == 2
        reject(lambda: apply(v, chosen[:1]))
        apply(v, chosen)
        assert ">Первый<" in cfg.read_text() and ">Второй<" not in cfg.read_text()
        (other / "Configuration.xml").write_text(original)
        for name in ("Первый", "Второй"):
            (other / f"CommonModules/{name}.xml").unlink()
        v = preview()
        apply(v, [r["id"] for r in v["rows"] if "Первый" in r["path"]])
        assert ">Первый<" not in cfg.read_text() and not (root / "CommonModules/Первый.xml").exists()
    finally:
        ws.close()
    with sync_playwright() as pw:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-I",
                "-X",
                "utf8",
                "ZCode/packages/desktop/one-c/app.py",
                str(root),
                "--port",
                "0",
            ],
            stdout=subprocess.PIPE,
            text=True,
            env=dict(
                os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1", APPDATA=str(base)
            ),
        )
        try:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1120, "height": 670})
            page.set_default_timeout(10000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(proc.stdout.readline().strip())

            def open_dialog():
                page.locator(".projectRow").first.click(button="right")
                page.get_by_role("menuitem", name="Сравнить и объединить…").click()

            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            expect(page.locator("#mergeRows")).to_contain_text("Общие модули")
            page.fill("#mergeSearch", "Версия")
            expect(page.locator(".mergeRow.leaf")).to_have_count(1)
            expect(page.locator(".mergeRow.leaf")).to_contain_text("Версия")
            page.click("#mergeCancel")
            open_support(page)
            page.click("#supplierCompare")
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            expect(page.locator("#mergeSource")).to_contain_text("Типовая · Пример")
            page.click("#mergeCancel")
            open_dialog()
            page.select_option("#wsCompareSource", "git")
            expect(page.locator("#wsCommitList")).to_contain_text("Начало")
            page.click("#wsApply")
            row = page.locator(".mergeRow.leaf").filter(has_text="Модуль")
            row.locator("button").first.click()
            page.wait_for_selector("#mergeDiff .monaco-diff-editor")
            row.locator("input").check()
            page.click("#mergeApply")
            page.click("dialog.question .yes")
            page.wait_for_selector("#mergeDialog", state="hidden")
            assert (root / module).read_text() == "// Версия из Git" and ">2<" in cfg.read_text()
            page.wait_for_selector(".projectRow")
            local = (
                'Процедура Обменять() Экспорт\n    Сообщить("Проект");\nКонецПроцедуры\n\n'
                'Процедура ТолькоСлева()\nКонецПроцедуры\n'
            )
            incoming = (
                'Процедура Обменять() Экспорт\n    Сообщить("Источник");\nКонецПроцедуры\n\n'
                '&НаСервере\nФункция ТолькоСправа()\n    Возврат 1;\nКонецФункции\n'
            )
            raw = local.replace("\n", "\r\n").encode("utf-8-sig")
            (root / module).write_bytes(raw)
            (other / module).write_bytes(incoming.encode())
            page.set_viewport_size({"width": 1520, "height": 816})
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            gear = row.locator(".moduleGear")
            expect(gear).to_be_visible()
            page.screenshot(path=".tools/bt-module-gear.png")
            gear.click()
            expect(page.locator("#moduleMerge .monaco-editor")).to_have_count(3)
            def result():
                return page.evaluate("""() => monaco.editor.getEditors().find(e =>
                  e.getDomNode()?.closest('#moduleResult')).getValue().replaceAll('\\r','')""")
            assert result() == local
            page.select_option("#moduleMode", "right")
            assert result() == incoming
            page.select_option("#moduleMode", "preferLeft")
            assert '"Проект"' in result() and '&НаСервере\nФункция ТолькоСправа' in result()
            page.select_option("#moduleMode", "preferRight")
            assert '"Источник"' in result() and "ТолькоСлева()" in result()
            page.click("#moduleCancel")
            expect(row.locator("input")).not_to_be_checked()
            gear.click()
            expect(page.locator("#moduleTakeRight")).to_be_enabled()
            page.screenshot(path=".tools/bt-module-merge.png")
            page.locator("#moduleRightArrows button").last.click()
            assert result() == incoming.replace('"Источник"', '"Проект"'), result()
            page.keyboard.press("ControlOrMeta+z")
            assert result() == local
            page.locator("#moduleRightArrows button").first.click()
            assert result() == local.replace('"Проект"', '"Источник"'), result()
            expect(page.locator("#moduleMode")).to_have_value("manual")
            page.click("#moduleNext")
            page.click("#modulePrev")
            page.click("#moduleTakeLeft")
            assert result() == local
            page.click("#moduleTakeRight")
            page.keyboard.press("Meta+ArrowDown" if sys.platform == "darwin" else "Control+End")
            page.keyboard.insert_text("// Итог")
            target = local.replace('"Проект"', '"Источник"') + "// Итог"
            assert result() == target, result()
            page.click("#moduleOK")
            expect(row.locator("input")).to_be_checked()
            expect(row).to_contain_text("Ручное")
            assert (root / module).read_bytes() == raw
            row.locator("input").uncheck()
            row.locator("input").check()
            gear.click()
            expect(page.locator("#moduleMerge")).to_be_visible()
            expect(page.locator("#moduleMode")).to_have_value("manual")
            assert result() == target
            page.click("#moduleCancel")
            page.locator(".mergeRow.leaf").filter(has_text="Версия").locator("input").check()
            page.click("#mergeApply")
            page.click("dialog.question .yes")
            page.wait_for_selector("#mergeDialog", state="hidden")
            assert (root / module).read_bytes() == target.replace("\n", "\r\n").encode("utf-8-sig")
            assert (other / module).read_bytes() == incoming.encode()
            assert ">1<" in cfg.read_text()
            page.wait_for_selector(".projectRow")
            lines = [f"// строка {i}" for i in range(150)]
            full = "\n".join(lines)
            addition = full + "\n// новый хвост\n"
            (root / module).write_bytes(full.encode())
            (other / module).write_bytes(addition.encode())
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            gear.click()
            page.click("#moduleRightArrows button")
            assert result() == addition
            page.click("#moduleLeftArrows button")
            assert result() == full
            page.keyboard.press("Escape")
            expect(page.locator("#moduleMerge")).not_to_be_visible()
            page.click("#mergeCancel")
            assert (root / module).read_bytes() == full.encode()
            (other / module).unlink()
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            gear.click()
            page.select_option("#moduleMode", "right")
            expect(page.locator("#moduleHint")).to_contain_text("удалён")
            expect(page.locator("#moduleMode option[value=manual]")).to_be_disabled()
            page.click("#moduleOK")
            expect(row).to_contain_text("Удалить")
            page.click("#mergeCancel")
            page.click("dialog.question .yes")
            assert (root / module).read_bytes() == full.encode()
            (other / module).write_bytes(incoming.encode())
            rules.write_bytes(closed_delivery())
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            gear.click()
            expect(page.locator("#moduleMode")).to_be_disabled()
            expect(page.locator("#moduleOK")).to_be_hidden()
            page.click("#moduleCancel")
            page.click("#mergeCancel")
            rules.write_bytes(closed_delivery().replace(b"{6,1,", b"{6,0,"))
            add_form_sources(root, other)
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            content = page.locator(".mergeRow.leaf").filter(has_text="Содержимое формы")
            expect(content.locator("input")).to_be_enabled()
            content.locator("input").check()
            expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 4")
            expect(page.locator(".mergeRow.leaf").filter(has_text="В составе объекта").locator("input")).to_be_checked()
            content.locator("input").uncheck()
            expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 0")
            content.locator("input").check()
            page.click("#mergeApply")
            page.click("dialog.question .yes")
            page.wait_for_selector("#mergeDialog", state="hidden")
            for path in ("Documents/Заказ/Forms/Дополнение.xml",
                         "Documents/Заказ/Forms/Дополнение/Ext/Form.xml",
                         "Documents/Заказ/Forms/Дополнение/Ext/Form/Module.bsl"):
                assert (root / path).read_bytes() == (other / path).read_bytes()
            assert "<Form>Дополнение</Form>" in (root / "Documents/Заказ.xml").read_text("utf-8")
            page.wait_for_selector(".projectRow")
            owner = other / "Documents/Заказ.xml"
            command_xml = ('<Command uuid="77777777-7777-7777-7777-777777777777">'
                           '<Properties><Name>Print</Name></Properties></Command>')
            owner.write_text(owner.read_text("utf-8").replace("</ChildObjects>", command_xml + "</ChildObjects>"), "utf-8")
            code = Path("Documents/Заказ/Commands/Print/Ext/CommandModule.bsl")
            (other / code).parent.mkdir(parents=True)
            (other / code).write_bytes(b"// print")
            editable = rules.read_bytes()
            rules.write_bytes(editable.replace(b"11111111-1111-1111-1111-111111111111",
                                               b"55555555-5555-5555-5555-555555555555").replace(b'",1,1,0,', b'",1,0,0,'))
            for locked in (True, False):
                open_dialog()
                page.fill("#wsCompareFolder", str(other))
                page.click("#wsApply")
                page.fill("#mergeSearch", "CommandModule.bsl")
                row = page.locator(".mergeRow.leaf").filter(has_text="Модуль команды")
                if locked:
                    expect(row.locator("input")).to_be_disabled()
                    expect(row).to_contain_text("Номер")
                    assert "Номер" in row.locator("input").get_attribute("title")
                    row.locator("button").first.click()
                    expect(page.locator("#mergeMessage")).to_contain_text("Номер")
                    page.click("#mergeCancel")
                    rules.write_bytes(editable)
                else:
                    row.locator("input").check()
                    expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 2")
                    page.click("#mergeApply")
                    expect(page.locator("#questionText")).to_contain_text("Состав и порядок")
                    expect(page.locator("#questionText")).to_contain_text("Заказ")
                    page.click("dialog.question .yes")
                    page.wait_for_selector("#mergeDialog", state="hidden")
                    assert (root / code).read_bytes() == b"// print"
                    assert command_xml in (root / "Documents/Заказ.xml").read_text("utf-8")
                    page.wait_for_selector(".projectRow")
            # B and its assignment can be taken without removing A. Toggling off the required
            # target also unchecks the dependent assignment across search results.
            before = "Document.Заказ.Form.Дополнение"
            after = "Document.Заказ.Form.Вторая"
            for path, value in ((root / "Documents/Заказ.xml", before), (owner, after)):
                assignment = f"<DefaultObjectForm>{value}</DefaultObjectForm>"
                path.write_text(path.read_text("utf-8").replace("</Properties>", assignment + "</Properties>", 1), "utf-8")
            owner.write_text(owner.read_text("utf-8").replace("<Form>Дополнение", "<Form>Вторая"), "utf-8")
            old = Path("Documents/Заказ/Forms/Дополнение")
            new = old.with_name("Вторая")
            (other / old).rename(other / new)
            descriptor = other / new.with_suffix(".xml")
            renamed = (other / old.with_suffix(".xml")).read_text("utf-8").replace("Дополнение", "Вторая")
            descriptor.write_text(renamed, "utf-8")
            (other / old.with_suffix(".xml")).rename(base / "old.xml")
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            page.fill("#mergeSearch", "Вторая/Ext/Form.xml")
            page.locator(".mergeRow.leaf input").check()
            page.click("#mergeApply")
            expect(page.locator("#questionText")).to_contain_text('"Найти использования" (Shift+F12)')
            expect(page.locator("#questionText")).to_contain_text("Прежние описания")
            expect(page.locator("#questionText")).to_contain_text(old.with_suffix(".xml").as_posix())
            page.locator("dialog.question").get_by_role("button", name="Отмена").click()
            page.click("#mergeCancel")
            page.click("dialog.question .yes")

            descriptor.write_text(renamed.replace("6666", "8888"), "utf-8")
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            page.fill("#mergeSearch", after)
            assignment = page.locator(".mergeRow.leaf input")
            assignment.check()
            expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 5")
            page.fill("#mergeSearch", "Вторая/Ext/Form.xml")
            page.locator(".mergeRow.leaf input").uncheck()
            expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 0")
            page.fill("#mergeSearch", after)
            assignment.check()
            page.click("#mergeApply")
            expect(page.locator("#questionText")).to_contain_text("файлов к удалению 0")
            expect(page.locator("#questionText")).not_to_contain_text("Shift+F12")
            page.click("dialog.question .yes")
            page.wait_for_selector("#mergeDialog", state="hidden")
            assert (root / old / "Ext/Form.xml").is_file() and (root / new / "Ext/Form.xml").is_file()
            assert after in (root / "Documents/Заказ.xml").read_text("utf-8")

            # A partial dump still lists B. Its absence is visible before any write.
            (other / new).rename(base / "partial")
            (other / new.with_suffix(".xml")).rename(base / "partial.xml")
            page.wait_for_selector(".projectRow")
            open_dialog()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            page.fill("#mergeSearch", "Вторая/Ext/Form.xml")
            expect(page.locator(".mergeRow.leaf input")).to_be_disabled()
            expect(page.locator(".mergeRow.leaf")).to_contain_text("В источнике нет описания объекта")
            page.click("#mergeCancel")
            assert not errors, errors
            browser.close()
        finally:
            proc.terminate()
            proc.wait()


if __name__ == "__main__":
    check_folder_picker()
    with tempfile.TemporaryDirectory() as tmp:
        check_form_selection(Path(tmp).resolve())
        exercise(Path(tmp).resolve())
    print("merge OK")
