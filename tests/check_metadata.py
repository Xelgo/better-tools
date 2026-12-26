"""Desktop acceptance for Designer metadata on a disposable copy only."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import dump, launch


def exercise(pw, root, url):
    browser = launch(pw)
    page = browser.new_page(viewport={"width": 1360, "height": 810})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(6000)
    page.goto(url)
    page.wait_for_selector("#tree .row")
    missing = page.evaluate("""async () => {
      const schema = projects.nodes[0].schema;
      const sprite = await (await fetch("vendor/lucide-static/sprite.svg")).text();
      const kinds = new Set([...Object.keys(schema.kinds), ...Object.values(schema.folders),
        ...Object.keys(schema.groups), ...Object.keys(schema.typeLabels), ...Object.keys(schema.formTypeLabels)]);
      return [...kinds].filter(key => {
        const type = schema.typeGroups[key] || schema.formTypeGroups[key] || key;
        const holder = document.createElement("div");
        holder.innerHTML = nodeIcon({kind: type});
        const glyph = holder.querySelector("use").getAttribute("href").split("#")[1];
        return holder.querySelector(".Unknown") || !sprite.includes('id="' + glyph + '"')
          || nodeIcon({kind: "group", type}) !== nodeIcon({kind: type});
      });
    }""")
    assert not missing, missing
    wizard = page.locator("#metadataDialog")

    def fill(kind, name, data_type=None):
        page.select_option("#metadataKind", kind)
        page.fill("#metadataName", name)
        if data_type:
            page.check(f'#metadataTypes input[value="{data_type}"]')
        page.click("#metadataDone")
        expect(wizard).not_to_be_visible()

    def add(kind, name, data_type=None):
        page.click("#addField")
        fill(kind, name, data_type)
        expect(page.locator("#subject")).to_contain_text(name)

    cfg = root / "Configuration.xml"
    before = cfg.read_bytes()
    page.click("#createObject")
    page.keyboard.press("Escape")
    assert cfg.read_bytes() == before
    page.click("#createObject")
    page.select_option("#metadataKind", "Document")
    def appearance(selector):
        return page.locator(selector).first.evaluate(
            "svg => [svg.querySelector('use').getAttribute('href'), getComputedStyle(svg).color]")
    for theme in ("dark", "light"):
        page.emulate_media(color_scheme=theme)
        page.wait_for_function("dark => document.body.classList.contains('dark') === dark", arg=theme == "dark")
        assert appearance("#metadataIcon svg") == appearance("#tree .projectSection svg.Document")
    page.fill("#metadataName", "ПримерЗаказа")
    expect(page.locator("#metadataSynonym")).to_have_value("Пример заказа")
    page.screenshot(path=".tools/metadata-create.png")
    page.click("#metadataDone")
    expect(wizard).not_to_be_visible()
    page.locator('#objectPage [data-key="Comment"] textarea').fill("Проверка & <данные>")
    page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
    add("Attribute", "Описание", "string")
    add("TabularSection", "Строки")
    page.click("#outline [data-add=ColumnAttribute]")
    expect(page.locator("#metadataKind")).to_have_value("ColumnAttribute")
    fill("ColumnAttribute", "Цена", "decimal")
    page.click("#undoDraft")
    expect(page.locator("#outline")).not_to_contain_text("Цена")
    page.click("#redoDraft")
    expect(page.locator("#outline")).to_contain_text("Цена")
    page.click('#palette [data-key="Digits"] button')
    page.fill("#metadataDigits", "12")
    page.click("#metadataDone")
    doc = root / "Documents/ПримерЗаказа.xml"
    assert "Строки" not in doc.read_text(encoding="utf-8-sig")
    page.click("#save")
    expect(page.locator("#save")).to_be_disabled()
    expect(page.locator("#status")).to_contain_text("Сохранено")
    raw = doc.read_text(encoding="utf-8-sig")
    assert "Проверка &amp; &lt;данные&gt;" in raw and "<v8:Digits>12</v8:Digits>" in raw
    page.click("#createObject")
    page.select_option("#metadataKind", "Document")
    page.fill("#metadataName", "примерзаказа")
    page.click("#metadataDone")
    expect(page.locator("#metadataError")).not_to_be_empty()
    fill("AccumulationRegister", "ПримерОстатков")
    page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
    add("Dimension", "Товар", "string")
    page.click("#outline [data-add=Resource]")
    expect(page.locator('#metadataTypes input[value="decimal"]')).to_be_checked()
    expect(page.locator("#metadataCompound")).to_be_disabled()
    fill("Resource", "Количество", "decimal")
    page.screenshot(path=".tools/metadata-register.png")
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("Сохранено")
    page.reload()
    # 启动文档在树显示后异步打开，等待它就绪，避免覆盖测试刚选中的文档。
    page.wait_for_function("window.watchMetadata && active?.ready")
    page.fill("#filter", "ПримерЗаказа")
    page.locator("#tree").get_by_text("ПримерЗаказа", exact=True).first.click()
    page.wait_for_function("active?.ready && active.path === 'Documents/ПримерЗаказа.xml'")
    page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
    page.locator("#outline").get_by_text("Строки", exact=True).click()
    page.locator("#outline").get_by_text("Цена", exact=True).click()
    expect(page.locator('#palette [data-key="Digits"] button')).to_contain_text("12")
    page.locator("#outline").get_by_text("Описание", exact=True).click()
    page.locator("#palette .typeChoice").click()
    expect(page.locator('#metadataTypes input[value="string"]')).to_be_checked()
    expect(page.locator('#metadataTypes [data-toggle="SystemEnums"]')).to_have_count(0)
    expect(page.locator('#metadataTypes input[value="Color"]')).to_have_count(0)
    page.check("#metadataCompound")
    page.check('#metadataTypes input[value="decimal"]')
    page.fill("#metadataDigits", "11")
    page.check("#metadataNonnegative")
    page.keyboard.press("Control+Alt+m")
    expect(page.locator("#metadataSearch")).to_be_focused()
    page.fill("#metadataSearch", "примерзака")
    page.check('#metadataTypes input[value="DocumentRef.ПримерЗаказа"]')
    document = appearance("#tree .row svg.Document")
    assert appearance("#tabs .active svg.Document") == document
    for key in ("DocumentRef", "DocumentRef.ПримерЗаказа"):
        assert appearance(f'#metadataTypes [data-type="{key}"] > svg') == document
    page.click("#metadataDone")
    expect(page.locator("#palette .typeChoice")).to_contain_text("ДокументСсылка.ПримерЗаказа")
    page.locator("#palette .typeChoice").click()
    expect(page.locator("#metadataCompound")).to_be_checked()
    expect(page.locator("#metadataTypes input:checked")).to_have_count(3)
    page.uncheck("#metadataCompound")
    expect(page.locator("#metadataTypes input:checked")).to_have_count(1)
    page.click("#metadataCancel")
    expect(page.locator("#palette .typeChoice")).to_contain_text("Число (11, 2)")
    page.click("#undoDraft")
    expect(page.locator("#palette .typeChoice")).to_contain_text("Строка")
    page.click("#redoDraft")
    page.locator("#objectTabs").get_by_text("Движения", exact=True).click()
    page.fill(".registerPicker input", "AccumulationRegister.ПримерОстатков")
    page.click(".registerPicker button")
    expect(page.locator("#objectPage .objectLink").first).to_contain_text("ПримерОстатков")
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("Сохранено")
    raw = doc.read_text(encoding="utf-8-sig")
    assert "cfg:DocumentRef.ПримерЗаказа" in raw and "AccumulationRegister.ПримерОстатков" in raw
    assert "<v8:AllowedSign>Nonnegative</v8:AllowedSign>" in raw
    page.fill("#filter", "")
    page.locator("#tree").get_by_text("Документы", exact=True).first.click(button="right")
    page.locator("#context").get_by_text("Создать объект…").click()
    expect(page.locator("#metadataKind")).to_have_value("Document")
    page.fill("#metadataName", "Ошибка/Имя")
    page.click("#metadataDone")
    expect(page.locator("#metadataError")).not_to_be_empty()
    page.keyboard.press("Escape")
    tree = page.locator("#tree")
    groups = [("Нумераторы", "DocumentNumerator", "ПримерНумератора"),
              ("Последовательности", "Sequence", "ПримерПоследовательности")]
    page.click("#collapse")
    tree.locator(".projectRow").first.click()
    docs = tree.locator(".projectSection:has(.Document)")
    expect(tree.locator(".projectSection:is(:has(.DocumentNumerator), :has(.Sequence))")).to_have_count(0)
    docs.click()
    expect(tree.locator('[aria-level="3"] .label').first).to_have_text("Нумераторы")
    expect(tree.locator('[aria-level="3"] .label').nth(1)).to_have_text("Последовательности")
    expect(tree.locator('[aria-level="3"]').nth(2).locator(".Document")).to_have_count(1)
    for label, kind, name in groups:
        tree.get_by_text(label, exact=True).click(button="right")
        page.locator("#context").get_by_text("Создать объект…").click()
        expect(page.locator("#metadataKind")).to_have_value(kind)
        fill(kind, name)
        expect(tree.locator('[aria-level="4"].selected .label')).to_have_text(name)
        expect(page.locator("#subject")).to_contain_text(name)
    page.reload()
    page.wait_for_function("window.watchMetadata && active?.ready")
    for label, kind, name in groups:
        page.fill("#filter", name)
        expect(tree.locator('[aria-level="4"] mark')).to_have_text(name)
        expect(tree.locator('[aria-level="3"] .label')).to_have_text(label)
        expect(tree.locator(".projectSection .label")).to_have_text("Документы")
    page.fill("#filter", "")
    page.click("#createObject")
    page.fill("#metadataName", "КонфликтВерсий")
    external = cfg.read_bytes() + b"\n"
    cfg.write_bytes(external)
    page.click("#metadataDone")
    expect(page.locator("#metadataError")).to_contain_text("изменилась")
    assert cfg.read_bytes() == external and not (root / "Documents/КонфликтВерсий.xml").exists()
    page.keyboard.press("Escape")
    headers = {"Origin": url, "X-1C-Editor": "1"}
    entry = page.request.get(url + "/api/document", params={"path": "Documents/ПримерЗаказа.xml"}).json()
    payload = dict(
        path="Documents/ПримерЗаказа.xml",
        revision=entry["revision"],
        changes={},
        structure={"add": [dict(kind="Resource", name="Сумма", parent="0.0")]},
    )
    assert page.request.post(url + "/api/save", headers=headers, data=payload).status == 400
    assert page.request.post(url + "/api/create", data={}).status == 403
    assert raw == doc.read_text(encoding="utf-8-sig")
    page.click("#createObject")
    catalog = "ПоляВвода"
    fill("Catalog", catalog)
    main = page.locator("#objectPage")
    selection = main.locator('[data-key="InputByString"] select')
    prefix = f"Catalog.{catalog}.StandardAttribute."
    expect(selection).to_have_value(prefix + "Description\n" + prefix + "Code")
    selection.select_option(prefix + "Description")
    main.locator('[data-key="SearchStringModeOnInputByString"] select').select_option("AnyPart")
    main.locator('[data-key="CodeSeries"] select').select_option("WithinSubordination")
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("Сохранено")
    props = ElementTree.parse(root / "Catalogs" / (catalog + ".xml")).find(".//{*}Properties")
    assert [item.text for item in props.find("{*}InputByString")] == [prefix + "Description"]
    assert props.findtext("{*}SearchStringModeOnInputByString") == "AnyPart"
    assert props.findtext("{*}CodeSeries") == "WithinSubordination"
    external = cfg.read_bytes()
    # Force a support read failure on the temporary workspace only.
    (root / "Ext").mkdir()
    (root / "Ext/ParentConfigurations.bin").write_bytes(b"unsupported")
    page.reload()
    page.wait_for_selector("#tree .row")
    page.click("#createObject")
    expect(page.locator("#metadataDone")).to_be_disabled()
    expect(page.locator("#metadataSupport")).to_be_visible()
    page.click("#metadataSupport")
    expect(page.locator("#supportDialog")).to_be_visible()
    assert cfg.read_bytes() == external
    assert not errors, errors
    browser.close()
    print("Metadata creation OK")


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp) / "src"
    root.mkdir()
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else dump(Path(temp) / "example")
    shutil.copyfile(source / "Configuration.xml", root / "Configuration.xml")
    sample = Path("Documents/СчетНаОплатуПокупателю.xml")
    if (source / sample).exists():
        (root / "Documents").mkdir()
        shutil.copyfile(source / sample, root / sample)
    proc = subprocess.Popen(
        [sys.executable, "-I", "ZCode/packages/desktop/one-c/app.py", str(root), "--port", "0"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        with sync_playwright() as pw:
            exercise(pw, root, proc.stdout.readline().strip().rstrip("/"))
    finally:
        proc.terminate()
        proc.wait()
