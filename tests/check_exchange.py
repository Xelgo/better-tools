"""Exercise exchange plan membership on disposable XML and an optional file infobase."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch
from app import Conflict, Dump, save
from creation import catalog, create
from exchange import ExchangeContent

plan = "УзлыТеста"
rel = f"ExchangePlans/{plan}/Ext/Content.xml"


def exercise(root):
    target = root / rel
    owner = root / f"ExchangePlans/{plan}.xml"
    owner.parent.mkdir(parents=True)
    owner.write_text(f'<MetaDataObject version="2.20"><ExchangePlan uuid="1240e284-12fb-474c-b09d-b7c92cb15e10">'
                     f'<Properties><Name>{plan}</Name></Properties></ExchangePlan></MetaDataObject>', encoding="utf8")
    (root / "Configuration.xml").write_text(
        '<MetaDataObject version="2.20"><Configuration><Properties><Name>Тест</Name></Properties>'
        f'<ChildObjects><ExchangePlan>{plan}</ExchangePlan><Constant>Порог</Constant>'
        '<Constant>Предел</Constant><Catalog>Точки</Catalog><Report>Нельзя</Report></ChildObjects>'
        '</Configuration></MetaDataObject>', encoding="utf8")
    dump = Dump(root)
    model = ExchangeContent(dump, rel)
    for changes in [{"Report.Нельзя": "Allow"}, {"Catalog.Нет": "Allow"}, {"Constant.Порог": True}]:
        try:
            save(dump, dict(path=rel, revision=model.revision(None), changes=changes))
        except ValueError:
            pass
        else:
            raise AssertionError(changes)
    assert not target.exists()
    target.parent.mkdir(parents=True)
    old = ('<ExchangePlanContent version="2.20">\r\n<!--keep--><Item><Metadata>Catalog.Ранее</Metadata>'
           '<AutoRecord>Deny</AutoRecord></Item><Extra flag="1"/>\r\n</ExchangePlanContent>').encode("utf-8-sig")
    target.write_bytes(old)
    sample = ExchangeContent(dump, rel)
    sample.patch({"Constant.Порог":"Allow"})
    assert sample.raw.startswith(old.split(b"</ExchangePlanContent>")[0])
    assert sample.members == {"Catalog.Ранее":"Deny", "Constant.Порог":"Allow"}
    sample.patch({"Constant.Порог":None, "Catalog.Ранее":None})
    assert not sample.members and b"<!--keep-->" in sample.raw
    target.unlink()
    proc = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                             str(root), "--port", "0"], stdout=subprocess.PIPE, text=True,
                            env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(root.parent / "profile"), ONEC_NO_LSP="1"))
    try:
        with sync_playwright() as pw:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1320, "height": 790})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(proc.stdout.readline().strip())

            def open_plan():
                page.wait_for_selector("#tree .projectRow")
                page.fill("#filter", plan)
                page.locator("#tree .row:has(.ExchangePlan)").filter(has_text=plan).first.click()
                page.locator("#objectTabs").get_by_text("Состав", exact=True).click()
                expect(page.locator("#exchangeSearch")).to_be_visible()

            open_plan()
            upper = page.locator("#exchangeAvailable")
            lower = page.locator("#exchangeSelected")
            search = page.locator("#exchangeSearch")
            expect(upper).not_to_contain_text("Отчёты")
            search.fill("порог")
            item = upper.locator('[data-ref="Constant.Порог"]')
            item.get_by_role("checkbox").first.check()
            expect(item.get_by_role("checkbox").last).to_be_checked()
            chosen = lower.locator('[data-ref="Constant.Порог"]')
            chosen.get_by_role("checkbox").uncheck()
            expect(item.get_by_role("checkbox").last).not_to_be_checked()
            search.fill("")
            group = upper.locator('[data-kind="Constant"]')
            group.get_by_role("checkbox").first.check()
            expect(lower).to_contain_text("Предел")
            page.keyboard.press("ControlOrMeta+z")
            expect(lower).not_to_contain_text("Предел")
            page.keyboard.press("ControlOrMeta+y")
            group.get_by_role("checkbox").last.check()
            expect(chosen.get_by_role("checkbox")).to_be_checked()
            page.click("#undoDraft")
            expect(chosen.get_by_role("checkbox")).not_to_be_checked()
            page.check("#exchangeFilter")
            expect(upper).not_to_contain_text("Справочники")
            page.uncheck("#exchangeFilter")
            assert not target.exists()
            page.keyboard.press("ControlOrMeta+s")
            expect(page.locator("#status")).to_contain_text("Сохранено")
            assert ExchangeContent(dump, rel).members == {"Constant.Порог": "Deny", "Constant.Предел": "Allow"}
            page.reload()
            open_plan()
            expect(chosen.get_by_role("checkbox")).not_to_be_checked()
            page.screenshot(path=".tools/exchange.png")
            chosen.get_by_role("button", name="Исключить Порог").click()
            expect(lower).not_to_contain_text("Порог")
            page.click("#save")
            expect(page.locator("#status")).to_contain_text("Сохранено")
            assert ExchangeContent(dump, rel).members == {"Constant.Предел": "Allow"}
            # Make the tab dirty before the watcher can reload the external edit.
            lower.locator('[data-ref="Constant.Предел"]').get_by_role("checkbox").click()
            external = target.read_bytes() + b"\n"
            target.write_bytes(external)
            page.click("#save")
            expect(page.locator("#status")).to_contain_text("измен")
            assert target.read_bytes() == external
            page.click("#undoDraft")
            cfg = root / "Configuration.xml"
            extra = "".join(f"<Catalog>Элемент{i}</Catalog>" for i in range(3500))
            cfg.write_text(cfg.read_text(encoding="utf8").replace("</ChildObjects>", extra + "</ChildObjects>"),
                           encoding="utf8")
            page.reload()
            open_plan()
            search.fill("Элемент")
            upper.locator('[data-kind="Catalog"]').get_by_role("checkbox").first.check()
            expect(page.locator("#exchangeCount")).to_have_text("3501")
            upper.locator(".exMore").click()
            expect(upper.locator(".exItem")).to_have_count(240)
            search.fill("Элемент3499")
            expect(upper.locator(".exItem").get_by_role("checkbox").first).to_be_checked()
            page.click("#undoDraft")
            expect(page.locator("#exchangeCount")).to_have_text("1")
            assert target.read_bytes() == external
            (root / "Ext").mkdir()
            (root / "Ext/ParentConfigurations.bin").write_bytes(b"unsupported")
            page.reload()
            open_plan()
            expect(lower.locator('[data-ref="Constant.Предел"]').get_by_role("checkbox")).to_be_disabled()
            page.emulate_media(color_scheme="dark")
            page.set_viewport_size({"width": 920, "height": 610})
            page.screenshot(path=".tools/exchange-dark.png")
            assert not errors, errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait()
    print("Exchange plan browser OK")


def platform(base, exe):
    def run(*args):
        result = subprocess.run([exe, "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                                capture_output=True)
        log = result.stdout + result.stderr
        if result.returncode or b"[ERROR]" in log or b"[WARN]" in log:
            raise RuntimeError(log.decode("utf8", "replace"))
    root = base / "input"
    run("create")
    run("config", "export", root)
    dump = Dump(root)
    for kind, name in [("ExchangePlan", plan), ("ExchangePlan", "Второй"), ("Catalog", "Точки"), ("Constant", "Порог")]:
        create(dump, dict(kind=kind, name=name, synonym=name, revision=catalog(dump)["revision"]), Conflict)
    values = {"Catalog.Точки": "Deny", "Constant.Порог": "Allow", "ExchangePlan.Второй":"Allow"}
    model = ExchangeContent(dump, rel)
    save(dump, dict(path=rel, revision=model.document()["revision"], changes=values))
    run("config", "import", root)
    run("config", "export", base / "output")
    assert ExchangeContent(Dump(base / "output"), rel).members == values
    print("Exchange plan platform OK", exe)


with tempfile.TemporaryDirectory() as tmp:
    if len(sys.argv) > 1:
        platform(Path(tmp), sys.argv[1])
    else:
        exercise(Path(tmp) / "cf")
