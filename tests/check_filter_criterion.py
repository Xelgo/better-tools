"""Exercise type-driven criteria against a disposable Designer configuration."""
import os
import tempfile
from pathlib import Path
from uuid import uuid4
from check_metadata_scenarios import expect, object_path, reader, sync_playwright, xml
from clean_dump import launch


def exercise(root, page):
    suffix = uuid4().hex[:6]
    kinds = ["Catalog", "Document", "ExchangePlan", "DefinedType", "ChartOfCharacteristicTypes",
             "InformationRegister", "FilterCriterion"]
    names = {k: "Имя" + k + suffix for k in kinds}
    def write(kind, props="", children=""):
        name = names.get(kind, "Проект" + suffix)
        file = root / object_path(kind, name) if kind != "Configuration" else root / "Configuration.xml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('<MetaDataObject version="2.20" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" '
                        'xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                        'xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config" xmlns:xs="http://www.w3.org/2001/XMLSchema">'
                        f'<{kind} uuid="{uuid4()}"><Properties><Name>{name}</Name><Comment/>{props}</Properties>'
                        f'<ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>', encoding="utf-8-sig")
        return file

    def attr(name, types):
        return f'<Attribute uuid="{uuid4()}"><Properties><Name>{name}</Name><Type>{types}</Type></Properties></Attribute>'

    write("Configuration", children="".join(f"<{k}>{v}</{k}>" for k, v in names.items()))
    cat = "CatalogRef." + names["Catalog"]
    doc = "DocumentRef." + names["Document"]
    direct = f"<v8:Type>cfg:{cat}</v8:Type>"
    defined = f'<v8:TypeSet>cfg:DefinedType.{names["DefinedType"]}</v8:TypeSet>'
    char = f'<v8:TypeSet>cfg:Characteristic.{names["ChartOfCharacteristicTypes"]}</v8:TypeSet>'
    write("DefinedType", f"<Type>{direct}</Type>")
    write("ChartOfCharacteristicTypes", f"<Type>{defined}</Type>")
    write("Catalog", children=attr("Группа", "<v8:TypeSet>cfg:CatalogRef</v8:TypeSet>"))
    write("InformationRegister", children=attr("Лишний", direct))
    write("ExchangePlan", children=attr("Любой", "<v8:TypeSet>cfg:AnyIBRef</v8:TypeSet>"))
    document = write("Document", children=attr("Один", direct) + attr("Другой", f"<v8:Type>cfg:{doc}</v8:Type>") +
          attr("Текст", "<v8:Type>xs:string</v8:Type>") +
          attr("БезЛимита", "<v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>0</v8:Length></v8:StringQualifiers>") +
          attr("Дата", "<v8:Type>xs:dateTime</v8:Type><v8:DateQualifiers><v8:DateFractions>Date</v8:DateFractions></v8:DateQualifiers>") +
          attr("Сумма", "<v8:Type>xs:decimal</v8:Type>") +
          f'<TabularSection uuid="{uuid4()}"><Properties><Name>Строки</Name></Properties><ChildObjects>' +
          attr("Косвенный", char) + attr("Составной", defined + "<v8:Type>xs:boolean</v8:Type>") +
          "</ChildObjects></TabularSection>")
    file = write("FilterCriterion")
    original = file.read_bytes()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    with reader(root) as url:
        def open_criterion():
            page.goto(url)
            page.fill("#filter", names["FilterCriterion"])
            page.locator("#tree .label").get_by_text(names["FilterCriterion"], exact=True).first.click()
        open_criterion()
        page.click("#objectPage .typeChoice")
        page.check("#metadataCompound")
        for key in [cat, doc]:
            page.fill("#metadataSearch", key.split(".")[1])
            page.check(f'#metadataTypes input[value="{key}"]')
        page.click("#metadataDone")
        page.click("#objectPage .criterionChoice")
        tree = page.locator("#criterionTree")
        boxes = tree.locator('input[type="checkbox"]')
        expect(boxes).to_have_count(6)
        expect(tree).not_to_contain_text("Лишний")
        expect(tree).not_to_contain_text("Текст")
        page.fill("#criterionSearch", "косвен")
        expect(boxes).to_have_count(1)
        boxes.check()
        page.click("#criterionCancel")
        page.click("#palette .criterionChoice")
        expect(boxes).to_have_count(6)
        expect(tree.locator("input:checked")).to_have_count(0)
        for name in ("Косвенный", "Любой", "Другой"):
            tree.locator(f'input[value$=".{name}"]').check()
        page.locator("#criterionDialog").screenshot(path=".tools/criterion-tree.png")
        page.set_viewport_size({"width": 540, "height": 620})
        assert tree.evaluate("el=>el.scrollWidth<=el.clientWidth")
        page.locator("#criterionDialog").screenshot(path=".tools/criterion-narrow.png")
        page.set_viewport_size({"width": 1450, "height": 910})
        page.click("#criterionDone")
        expect(page.locator("#objectPage .criterionChoice")).to_contain_text("3")
        page.click("#undoDraft")
        expect(page.locator("#objectPage .criterionChoice")).to_contain_text("0")
        page.click("#redoDraft")
        assert file.read_bytes() == original
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        saved = file.read_bytes()
        def match(**entry):
            response = page.request.post(url + "/api/criterion-fields", headers={"Origin": url, "X-1C-Editor": "1"},
                data=dict(path=file.relative_to(root).as_posix(), revision=page.evaluate("active.revision"), types=[entry]))
            assert response.ok, response.text()
            return {row["ref"].split(".")[-1] for row in response.json()}
        assert match(type="string", length=9) == set()
        assert match(type="string", length=10) == {"Текст"}
        assert match(type="string", length=0) == {"Текст"}
        assert match(type="dateTime", fractions="Time") == set()
        assert match(type="dateTime", fractions="DateTime") == {"Дата"}
        assert match(type="decimal", digits=15, fraction=3) == set()
        assert match(type="decimal", digits=16, fraction=3) == {"Сумма"}
        assert match(type="decimal", sign="Nonnegative") == set()
        assert match(type="DefinedType", reference=names["DefinedType"]) == {
            "Группа", "Любой", "Один", "Составной", "Косвенный"}
        old_document = document.read_bytes()
        document.write_bytes(old_document.replace("Текст".encode(), "Строка".encode()))
        assert match(type="string") == {"Строка"}
        document.write_bytes(old_document)
        refs = [e.text for e in xml(file)[0].findall("Properties/Content/Item")]
        assert len(refs) == 3 and any(".TabularSection.Строки.Attribute.Косвенный" in r for r in refs)
        for invalid in ([refs[0]] * 2, ["Document." + names["Document"] + ".Attribute.Текст"]):
            response = page.request.post(url + "/api/save", headers={"Origin": url, "X-1C-Editor": "1"},
                data=dict(path=file.relative_to(root).as_posix(), revision=page.evaluate("active.revision"),
                          changes={}, structure=dict(criterionContent=invalid)))
            assert response.status == 400 and file.read_bytes() == saved
        open_criterion()
        page.locator("#objectTabs").get_by_text("Состав", exact=True).click()
        expect(page.locator("#objectPage")).to_contain_text("Косвенный")
        page.click("#palette .typeChoice")
        page.uncheck(f'#metadataTypes input[value="{cat}"]')
        page.click("#metadataDone")
        page.click("dialog.question button:not(.yes)")
        expect(page.locator("#metadataDone")).to_be_enabled()
        expect(page.locator("#metadataDialog")).to_be_visible()
        page.click("#metadataDone")
        page.click("dialog.question .yes")
        expect(page.locator("#metadataDialog")).not_to_be_visible()
        expect(page.locator("#objectPage")).not_to_contain_text("Косвенный")
        page.click("#palette .criterionChoice")
        expect(boxes).to_have_count(2)
        expect(tree.locator("input:checked")).to_have_count(2)
        page.click("#criterionCancel")
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        assert len(xml(file)[0].findall("Properties/Content/Item")) == 2
        page.click("#palette .criterionChoice")
        expect(boxes).to_have_count(2)
        page.click("#criterionClear")
        page.click("#criterionDone")
        expect(page.locator("#palette .criterionChoice")).to_contain_text("0")
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        assert not xml(file)[0].findall("Properties/Content/Item")
        page.fill("#filter", "")
        page.click("#createObject")
        page.select_option("#metadataKind", "FilterCriterion")
        new_name = "Отбор" + suffix
        page.fill("#metadataName", new_name)
        page.fill("#metadataSearch", names["Catalog"])
        page.check(f'#metadataTypes input[value="{cat}"]')
        page.click("#metadataDone")
        expect(page.locator("#subject")).to_contain_text(new_name)
        new = xml(root / object_path("FilterCriterion", new_name))[0]
        assert new.findtext("Properties/Type/Type") == "cfg:" + cat
        assert new.find("Properties/Content") is not None
        page.click("#objectPage .criterionChoice")
        expect(boxes).to_have_count(5)
        page.click("#criterionCancel")
        assert not errors, errors
        print("Filter criterion OK", suffix)


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "src"
        root.mkdir()
        browser = launch(pw)
        exercise(root, browser.new_page(viewport={"width": 1450, "height": 910}))
        browser.close()
