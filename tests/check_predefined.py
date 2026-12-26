"""Run the predefined data editor against an isolated Designer dump."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch


def exercise(page, root, url):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(7000)
    target = root / "ChartsOfCharacteristicTypes/Настройки/Ext/Predefined.xml"

    def open_data():
        page.wait_for_selector("#tree .projectRow")
        page.fill("#filter", "Настройки")
        page.locator("#tree .row:has(.ChartOfCharacteristicTypes)").filter(has_text="Настройки").click()
        page.locator("#objectTabs").get_by_text("Предопределённые данные").click()
        expect(page.locator("#preSearch")).to_be_visible()

    def add(name, description, folder=False):
        page.click("#preGroup" if folder else "#preAdd")
        page.fill("#preName", name)
        page.fill("#preDescription", description)
        page.click("#preApply")
        expect(page.locator("#preDialog")).not_to_be_visible()

    page.goto(url)
    open_data()
    page.click("#preAdd")
    page.keyboard.press("Escape")
    assert not target.parent.exists()
    add("Продажи", "Продажи", True)
    add("Доставка", "Способы доставки", True)
    add("Курьер", "Курьер & почта")
    page.keyboard.press("ControlOrMeta+z")
    expect(page.locator("#preRows")).not_to_contain_text("Курьер")
    page.keyboard.press("ControlOrMeta+y")
    assert not target.exists()
    page.keyboard.press("ControlOrMeta+s")
    expect(page.locator("#status")).to_contain_text("Сохранено")
    item = ET.parse(target).find(".//{*}ChildItems/{*}Item/{*}ChildItems/{*}Item")
    uid = item.get("id")
    assert item.findtext("{*}Description") == "Курьер & почта"
    assert item.findtext("{*}Type/{*}Type") == "xs:string"
    page.reload()
    open_data()
    page.click("#preCollapse")
    expect(page.locator("#preRows [role=row]")).to_have_count(1)
    page.fill("#preSearch", "почта")
    rows = page.locator("#preRows [role=row]")
    expect(rows).to_have_count(3)
    page.screenshot(path=".tools/predefined.png")
    rows.last.dblclick()
    page.fill("#preName", "продажи")
    page.click("#preApply")
    expect(page.locator("#preError")).not_to_be_empty()
    page.fill("#preName", "Экспресс")
    page.select_option("#preParent", "")
    page.click("#preApply")
    page.click("#preExpand")
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("Сохранено")
    assert ET.parse(target).find(f"./{{*}}Item[@id='{uid}']/{{*}}Name").text == "Экспресс"
    rows.first.click()
    page.click("#preDelete")
    page.click("#preConfirm")
    expect(rows).to_have_count(1)
    page.click("#undoDraft")
    expect(rows).to_have_count(3)
    page.click("#redoDraft")
    external = target.read_bytes() + b"\n"
    target.write_bytes(external)
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("измен")
    assert target.read_bytes() == external
    page.click("#undoDraft")
    (root / "Ext").mkdir()
    (root / "Ext/ParentConfigurations.bin").write_bytes(b"unsupported")
    page.reload()
    open_data()
    expect(rows).to_have_count(3)
    expect(page.locator("#preAdd")).to_be_disabled()
    expect(page.locator("#preEdit")).to_be_disabled()
    page.emulate_media(color_scheme="dark")
    page.set_viewport_size({"width": 920, "height": 610})
    page.screenshot(path=".tools/predefined-dark.png")
    assert target.read_bytes() == external
    assert not errors, errors


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    root = Path(tmp) / "cf"
    (root / "ChartsOfCharacteristicTypes").mkdir(parents=True)
    (root / "Configuration.xml").write_text(
        '<MetaDataObject version="2.20"><Configuration><Properties><Name>Пример</Name></Properties>'
        '<ChildObjects><ChartOfCharacteristicTypes>Настройки</ChartOfCharacteristicTypes></ChildObjects>'
        '</Configuration></MetaDataObject>', encoding="utf8")
    (root / "ChartsOfCharacteristicTypes/Настройки.xml").write_text(
        '<MetaDataObject version="2.20" xmlns:v8="http://v8.1c.ru/8.1/data/core">'
        '<ChartOfCharacteristicTypes uuid="180254b1-8291-4bdd-b46d-f798dfb22174"><Properties>'
        '<Name>Настройки</Name><Hierarchical>true</Hierarchical><CodeLength>0</CodeLength>'
        '<Type><v8:Type>xs:string</v8:Type></Type></Properties></ChartOfCharacteristicTypes></MetaDataObject>',
        encoding="utf8")
    process = subprocess.Popen(
        [sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", str(root), "--port", "0"],
        env=dict(os.environ, ZCODE_DATA_BASE_DIR=tmp, ONEC_NO_LSP="1"), stdout=subprocess.PIPE, text=True)
    try:
        browser = launch(pw)
        exercise(browser.new_page(viewport={"width": 1320, "height": 750}), root,
                 process.stdout.readline().strip().rstrip("/"))
        browser.close()
        print("Predefined data OK")
    finally:
        process.terminate()
        process.wait()
