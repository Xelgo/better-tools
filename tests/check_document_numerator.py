"""Document numerator acceptance on temporary Designer exports."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_forms import descriptor, expect, name, reader, sync_playwright, write
from clean_dump import launch
from app import Conflict, Dump
from creation import catalog, create
from metadata import xml
from properties import inspect_xml, patch_xml


def check_sparse():
    raw = descriptor("DocumentNumerator", name(), properties="<CheckUnique>false</CheckUnique>").encode()
    fields = {p["key"]: p for p in inspect_xml(raw)["nodes"][0]["props"]}
    assert fields["NumberLength"]["value"] == "9"
    assert patch_xml(raw, {}) == raw
    result = patch_xml(raw, {fields["NumberPeriodicity"]["id"]: "Quarter"})
    assert result == raw.replace(b"<CheckUnique>", b"<NumberPeriodicity>Quarter</NumberPeriodicity><CheckUnique>")


def exercise(base, exe):
    def ib(*args):
        result = subprocess.run([exe, "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                                cwd=base, capture_output=True, timeout=150)
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-2000:])

    root, key = base / "src", name()
    if exe:
        ib("create")
        ib("config", "export", root)
    else:
        write(root, "Configuration.xml", descriptor("Configuration", name()))
    dump = Dump(root)
    rel = create(dump, dict(kind="DocumentNumerator", name=key, revision=catalog(dump)["revision"]), Conflict)["item"]["path"]
    path = root / rel
    original = path.read_bytes()
    uid = xml(original)[0].get("uuid")
    with reader(root) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1420, "height": 820})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_default_timeout(6000)
        card, palette = page.locator("#objectPage"), page.locator("#palette")

        def field(prop, area=card):
            return area.locator(f'[data-key="{prop}"] :is(input,textarea,select)')

        def open_card():
            page.goto(url)
            page.wait_for_selector("#tree .projectRow")
            page.fill("#filter", key)
            page.locator("#tree").get_by_text(key, exact=True).first.click()
            expect(field("NumberType")).to_be_visible()

        def check_rows(numeric):
            labels = ["Тип номера", "Длина номера", "Периодичность", "Контроль уникальности"]
            if not numeric:
                labels.insert(2, "Допустимая длина номера")
            for area in (card, palette):
                expect(area.locator(".property:visible label")).to_have_text(["Имя", "Синоним", "Комментарий", *labels])

        open_card()
        expect(card.locator("h3")).to_have_text(["Основные", "Данные"])
        expect(page.locator("#objectModes")).to_be_hidden()
        check_rows(False)
        expect(field("NumberType")).to_have_value("String")
        expect(field("NumberLength")).to_have_value("9")
        expect(field("NumberAllowedLength")).to_have_value("Variable")
        expect(field("NumberPeriodicity")).to_have_value("Nonperiodical")
        expect(field("CheckUnique")).to_be_checked()
        assert original == path.read_bytes()
        field("NumberLength").fill("-1")
        page.click("#save")
        expect(page.locator("#status")).to_contain_text("Длина номера")
        assert original == path.read_bytes()
        page.click("#undoDraft")
        expect(field("NumberLength")).to_have_value("9")
        field("Synonym").fill("Общая нумерация")
        field("Comment", palette).fill("Для двух видов документов")
        field("NumberLength", palette).fill("10")
        expect(field("NumberLength")).to_have_value("10")
        field("NumberAllowedLength").select_option(label="Фиксированная")
        field("NumberType", palette).select_option(label="Число")
        check_rows(True)
        page.click("#undoDraft")
        check_rows(False)
        expect(field("NumberAllowedLength", palette)).to_have_value("Fixed")
        page.click("#redoDraft")
        check_rows(True)
        field("NumberPeriodicity").select_option("Month")
        field("CheckUnique", palette).uncheck()
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        open_card()
        check_rows(True)
        expect(field("NumberPeriodicity", palette)).to_have_value("Month")
        expect(field("CheckUnique")).not_to_be_checked()
        field("NumberType").select_option("String")
        check_rows(False)
        expect(field("NumberAllowedLength")).to_have_value("Fixed")
        page.emulate_media(color_scheme="dark")
        page.set_viewport_size({"width": 970, "height": 660})
        assert card.evaluate("e => e.scrollWidth <= e.clientWidth")
        if not exe:
            page.click("#undoDraft")
            saved = path.read_bytes()
            write(root, "Ext/ParentConfigurations.bin",
                  f'{{6,0,1,{uid},0,{uid},"1.0","Vendor","{name()}",1,0,0,{uid},{uid},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')
            page.set_viewport_size({"width": 1420, "height": 820})
            open_card()
            check_rows(True)
            for area in (card, palette):
                expect(area.locator(".property :is(input,textarea,select):enabled")).to_have_count(0)
            assert path.read_bytes() == saved
        assert not errors, errors
        browser.close()

    def verify(folder):
        obj = xml(folder / rel)[0]
        props = obj.find("Properties")
        assert obj.get("uuid") == uid
        assert props.findtext("Synonym/item/content") == "Общая нумерация"
        assert props.findtext("Comment") == "Для двух видов документов"
        assert [props.findtext(k) for k in ("NumberType", "NumberLength", "NumberAllowedLength",
                                           "NumberPeriodicity", "CheckUnique")] == ["Number", "10", "Fixed", "Month", "false"]

    verify(root)
    if exe:
        ib("config", "import", root)
        ib("config", "export", base / "out")
        verify(base / "out")
    print("Document numerator OK", exe or "browser")


if __name__ == "__main__":
    for binary in sys.argv[1:] or [None]:
        with TemporaryDirectory() as folder:
            exercise(Path(folder), binary)
    check_sparse()
