"""Role UI on disposable Designer XML. No connection to a user database."""

import sys, subprocess, os, tempfile
from pathlib import Path
from uuid import uuid4

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import sync_playwright, expect
from clean_dump import launch
from rights import Rights, empty
from metadata import Dump, object_path


def sample(root):
    def descriptor(kind, name, children=""):
        path = root / (object_path(kind, name) if kind != "Configuration" else "Configuration.xml")
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            f'<MetaDataObject version="2.20" xmlns:v8="v8" xmlns:xr="xr"><{kind} uuid="{uuid4()}"><Properties><Name>{name}</Name><Comment/></Properties><ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>',
            "utf-8",
        )

    members = []
    for kind, names in {
        "Role": ["Менеджер", "НоваяРоль"],
        "Catalog": ["Товары", "Организации", "Контрагенты", "Склады", "Номенклатура"],
        "Document": ["Заказ", "Оплата", "Отгрузка"],
        "InformationRegister": ["Цены"],
        "Report": ["Продажи"],
    }.items():
        for name in names:
            descriptor(
                kind,
                name,
                "<Attribute><Properties><Name>Артикул</Name></Properties></Attribute>"
                "<Attribute><Properties><Name>КодПоставщика</Name></Properties></Attribute>"
                "<TabularSection><Properties><Name>Цены</Name></Properties><ChildObjects>"
                "<Attribute><Properties><Name>Сумма</Name></Properties></Attribute></ChildObjects></TabularSection>"
                if name == "Товары"
                else "",
            )
            members.append(f"<{kind}>{name}</{kind}>")
    descriptor("Configuration", "Торговля", "".join(members))
    path = root / "Roles/Менеджер/Ext/Rights.xml"
    path.parent.mkdir(parents=True)
    raw = empty("2.20").replace(
        b"</Rights>",
        (
            """<object><name>Catalog.Товары</name><right><name>Read</name><value>true</value><restrictionByCondition><condition>ГДЕ &amp;Отбор</condition></restrictionByCondition></right></object>
<object><name>Catalog.Товары.Attribute.Артикул</name><right><name>Edit</name><value>false</value></right></object>
<object><name>Catalog.Организации</name><right><name>Read</name><value>true</value></right></object>
<object><name>Document.Заказ</name><right><name>Read</name><value>true</value></right></object>
<!-- Keep --> <restrictionTemplate><name>ПоОрганизации</name><condition>ГДЕ Истина</condition></restrictionTemplate></Rights>"""
        ).encode(),
    )
    path.write_bytes(raw)
    return path


def test(page, url, root, path):
    errors = []
    page.on("pageerror", lambda exc: (print(exc.stack, flush=True), errors.append(str(exc))))
    page.set_default_timeout(6500)
    page.goto(url)
    page.wait_for_selector("#tree .projectRow")

    def role(name):
        page.fill("#filter", name)
        page.locator("#tree .row:has(.Role)").get_by_text(name, exact=True).first.click()
        page.wait_for_selector("#roleSearch")
        expect(page.locator("#crumbs")).to_contain_text(name)

    def cell(key, r):
        return page.locator(f'#roleRows tr[data-key="{key}"] [data-right="{r}"]')

    def save():
        page.keyboard.press("ControlOrMeta+s")
        expect(page.locator("#status")).to_contain_text("Сохранено")

    initial = path.read_bytes()
    role("Менеджер")
    page.fill("#filter", "")
    expect(page.locator("#roleRows tr[data-key]")).to_have_count(3)
    expect(page.locator('#roleType option[value="Report"]')).to_have_count(0)
    page.fill("#roleSearch", "Номенклатура")
    expect(page.locator("#roleRows tr[data-key]")).to_have_count(0)
    page.fill("#roleSearch", "")
    page.click("#roleAdd")
    page.fill("#roleFind", "Склады")
    page.select_option("#roleList", "Catalog.Склады")
    page.click("#roleDismiss")
    expect(cell("Catalog.Склады", "Read")).to_have_count(0)
    page.select_option("#roleType", "Catalog")
    page.fill("#roleSearch", "Организации")
    edit = cell("Catalog.Организации", "Update")
    edit.check()
    page.click("#roleInspector .panelHandle")
    with page.expect_response(lambda r: r.url.endswith("/api/layout") and r.ok):
        page.get_by_text("Поменять колонки местами", exact=True).click()
    assert (
        page.locator("#roleInspector").bounding_box()["x"] < page.locator("#roleGrid").bounding_box()["x"]
    )
    expect(edit).to_be_checked()
    page.locator("#roleDivider").press("ArrowRight")
    page.click("#undoDraft")
    expect(edit).not_to_be_checked()
    page.click("#redoDraft")
    expect(edit).to_be_checked()
    page.fill("#roleSearch", "")
    page.select_option("#roleType", "")
    cell("Document.Заказ", "Posting").check()
    page.locator('#roleRows [data-key="Catalog.Товары"] .roleArrow').click()
    page.locator("#roleRows [data-group] .roleName").first.click()
    expect(cell("Catalog.Товары.Attribute.Артикул", "Edit")).to_contain_class("roleDenied")
    cell("Catalog.Товары.Attribute.КодПоставщика", "View").check()
    group = page.locator('#roleRows tr[data-group$=":Attribute"] input[data-bulk="View"]').first
    assert group.evaluate("node=>node.indeterminate")
    group.click()
    expect(cell("Catalog.Товары.Attribute.Артикул", "View")).to_be_checked()
    page.click("#undoDraft")
    page.click("#undoDraft")
    page.locator('#roleRows tr[data-group$=":TabularSection"] .roleName').click()
    page.locator('#roleRows tr[data-key="Catalog.Товары.TabularSection.Цены"] .roleArrow').click()
    page.locator('#roleRows tr[data-group$=":Attribute"] .roleName').last.click()
    expect(cell("Catalog.Товары.TabularSection.Цены.Attribute.Сумма", "Edit")).to_be_visible()
    page.locator('#roleRows [data-key="Catalog.Товары"] .roleName').click()
    page.click("#roleRls")
    expect(page.locator("#roleCode")).to_have_value("ГДЕ &Отбор")
    page.click("#roleCancel")
    page.screenshot(path=".tools/role-editor.png")
    assert path.read_bytes() == initial
    save()
    assert b"<!-- Keep -->" in path.read_bytes()
    assert "ГДЕ &amp;Отбор" in path.read_text("utf8")
    rel = "Roles/Менеджер/Ext/Rights.xml"
    rights = Rights(Dump(root), rel)
    assert rights.assigned["Catalog.Товары.Attribute.Артикул"]["Edit"] is False
    assert rights.assigned["Document.Заказ"]["Posting"]
    page.locator('[data-flag="@setForNewObjects"]').check()
    page.click("#roleTemplates")
    page.fill("#roleCode", "ГДЕ &Условие")
    page.click("#roleApply")
    save()
    assert "ГДЕ &amp;Условие" in path.read_text("utf8")
    assert "<setForNewObjects>true</setForNewObjects>" in path.read_text("utf8")
    page.click("#roleRls")
    page.fill("#roleCode", "ГДЕ &Доступ")
    page.click("#roleApply")
    save()
    assert "ГДЕ &amp;Доступ" in path.read_text("utf8")
    page.click("#roleProperties")
    page.locator("#objectTabs").get_by_text("Права", exact=True).click()
    expect(page.locator("#roleSearch")).to_be_visible()
    page.fill("#filter", "Товары")
    page.locator("#tree .row:has(.Catalog)").get_by_text("Товары", exact=True).first.click()
    page.locator("#objectTabs").get_by_text("Права", exact=True).click()
    page.select_option("#objectPage select", "Roles/Менеджер.xml")
    expect(page.locator("#roleInspector strong")).to_have_text("Товары")
    page.click("#createObject")
    page.select_option("#metadataKind", "Role")
    page.fill("#metadataName", "ПримерНовойРоли")
    page.click("#metadataDone")
    expect(page.locator("#metadataDialog")).not_to_be_visible()
    expect(page.locator("#crumbs")).to_contain_text("ПримерНовойРоли")
    expect(page.locator("#roleRows")).to_be_visible()
    assert (root / "Roles/ПримерНовойРоли/Ext/Rights.xml").read_bytes() == empty("2.20")
    role("НоваяРоль")
    new = root / "Roles/НоваяРоль/Ext/Rights.xml"
    expect(page.locator("#roleRows tr[data-key]")).to_have_count(0)
    page.click("#roleAdd")
    page.select_option("#roleList", ["Catalog.Товары", "Catalog.Склады"])
    page.click("#roleInsert")
    expect(page.locator("#roleRows tr[data-key]")).to_have_count(2)
    page.click("#undoDraft")
    expect(page.locator("#roleRows tr[data-key]")).to_have_count(0)
    page.click("#redoDraft")
    page.locator('#roleRows [data-key="Catalog.Товары"] .roleName').click()
    page.click("#roleFields")
    page.locator("#roleRows [data-group] .roleName").first.click()
    cell("Catalog.Товары.Attribute.Артикул", "View").check()
    cell("Catalog.Товары", "Update").check()
    expect(cell("Catalog.Товары", "Read")).to_be_checked()
    assert not new.exists()
    save()
    assert "Артикул" in new.read_text("utf8")
    assert "Склады" in new.read_text("utf8")
    page.reload()
    page.wait_for_selector("#tree .projectRow")
    role("НоваяРоль")
    expect(page.locator("#roleRows tr[data-key]")).to_have_count(2)
    expect(cell("Catalog.Склады", "Read")).not_to_be_checked()
    page.locator('#roleRows [data-key="Catalog.Склады"] .roleName').click()
    page.click("#roleRemove")
    save()
    assert "Склады" not in new.read_text("utf8")
    cell("Catalog.Товары", "View").check()
    external = new.read_bytes() + b"\n"
    new.write_bytes(external)
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("изменён на диске")
    assert new.read_bytes() == external and not errors, errors
    print("Role matrix OK")


with tempfile.TemporaryDirectory() as name, sync_playwright() as pw:
    root = Path(name)
    path = sample(root)
    proc = subprocess.Popen(
        [sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", root, "--port", "0"],
        stdout=subprocess.PIPE,
        text=True,
        env=dict(os.environ, ZCODE_DATA_BASE_DIR=name, ONEC_NO_LSP="1"),
    )
    try:
        browser = launch(pw)
        test(
            browser.new_page(viewport={"width": 1536, "height": 910}),
            proc.stdout.readline().strip(),
            root,
            path,
        )
    finally:
        browser.close()
        proc.terminate()
        proc.wait()
