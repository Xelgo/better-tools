"""XDTO UI, offline schema compilation and package round trip on disposable metadata."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess
from shutil import which
from xml.etree import ElementTree as ET

from check_forms import descriptor, write, reader, sync_playwright, expect
from clean_dump import launch
from app import Dump, save, Conflict, commit
from xdto import Package
from xdto_schema import schema, validate

REL = "XDTOPackages/Заказы/Ext/Package.bin"
XS = "{http://www.w3.org/2001/XMLSchema}"


def fixture(root):
    write(root, "Configuration.xml", descriptor("Configuration", "Тест", "<XDTOPackage>Заказы</XDTOPackage><XDTOPackage>Адреса</XDTOPackage>"))
    for name, ns, content in [("Заказы", "urn:old", "<!--keep-->"),
                              ("Адреса", "urn:address", '<objectType name="Адрес"><property name="Город" type="xs:string"/></objectType>')]:
        write(root, f"XDTOPackages/{name}.xml", descriptor("XDTOPackage", name, properties=f"<Namespace>{ns}</Namespace>"))
        write(root, f"XDTOPackages/{name}/Ext/Package.bin",
              f'<package xmlns="http://v8.1c.ru/8.1/xdto" xmlns:xs="{XS[1:-1]}" targetNamespace="{ns}">{content}</package>')


def compile_schema(*paths):
    subprocess.run([which("pwsh") or "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    "$ErrorActionPreference='Stop'; $s=New-Object System.Xml.Schema.XmlSchemaSet;"
                    "$s.XmlResolver=$null; foreach ($file in $env:TEST_SCHEMA.Split('|')) {"
                    "$null=$s.Add([System.Xml.Schema.XmlSchema]::Read("
                    "[System.Xml.XmlReader]::Create($file),$null)) }; $s.Compile()"],
                   env=dict(os.environ, TEST_SCHEMA="|".join(map(str,paths))), check=True, timeout=20)


def projection(root):
    def node(kind, *children, **values):
        return dict(kind=kind, id=kind, values=values, children=list(children))
    ref = node("property", ref="Номер")
    obj = node("objectType", ref, name="Документ")
    amount = node("objectType", node("property", name="Валюта", form="Attribute", type="xs:string"),
                  name="Сумма", base="Деньги")
    money = node("valueType", name="Деньги", base="xs:decimal", fractionDigits="2")
    tree = node("package", node("property", name="Номер", localName="number", type="xs:int"),
                money, obj, amount, targetNamespace="urn:sample")
    assert not validate(tree, {}, {})
    path = root / "sample.xsd"
    path.write_text(schema(tree), encoding="utf8")
    compile_schema(path)
    ref["values"]["form"] = "Attribute"
    assert validate(tree, {}, {})
    ref["values"].clear()
    ref["values"].update(name="Код", type="xs:int", lowerBound="4", upperBound="2")
    assert validate(tree, {}, {})
    ref["values"].clear()
    ref["values"].update(name="Код", type="xs:int")
    money["values"]["base"] = "Деньги"
    assert any("Цикл" in issue["message"] for issue in validate(tree, {}, {}))


def exercise(root):
    fixture(root)
    file = root / REL
    before = file.read_bytes()
    with reader(root) as url, sync_playwright() as pw:
        browser = launch(pw)
        p = browser.new_page(viewport={"width": 1360, "height": 870})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(6500)

        def opened():
            p.goto(url)
            p.wait_for_selector("#tree .projectRow")
            p.evaluate("path=>openReference(path)", "XDTOPackages/Заказы.xml")
            expect(p.locator("#xdtoCheck")).to_be_visible()

        def add(kind):
            p.click("#xdtoAdd")
            p.click(f'#xdto [data-add="{kind}"]')

        def field(key):
            return p.locator(f'#xdto [data-key="{key}"]')

        def pick(name):
            p.locator("#xdtoTree button").get_by_text(name, exact=True).first.click()

        opened()
        field("targetNamespace").fill("urn:orders")
        add("import")
        field("namespace").fill("urn:missing")
        p.click("#xdtoCheck")
        expect(p.locator("#xdtoIssues")).to_contain_text("urn:missing")
        assert file.read_bytes() == before
        p.click("#xdtoRemove")
        p.click("#undoDraft")
        expect(field("namespace")).to_have_value("urn:missing")
        p.click("#redoDraft")
        add("valueType")
        field("name").fill("Код")
        field("maxLength").fill("12")
        add("objectType")
        field("name").fill("Заказ")
        add("property")
        field("name").fill("Номер")
        field("type").fill("Код")
        pick("Заказ")
        add("property")
        field("name").fill("Номер")
        p.click("#xdtoCheck")
        expect(p.locator("#xdtoIssues")).to_contain_text("повтор")
        field("name").fill("Сумма")
        field("type").fill("xs:decimal")
        p.click("#xdtoUp")
        p.locator("#xdtoTree [data-id='0']").click()
        expect(p.locator("#xdtoTree [data-id='0'] svg.XDTOPackage")).to_have_count(1)
        add("property")
        field("name").fill("Документ")
        field("type").fill("Заказ")
        p.click("#xdtoCheck")
        expect(p.locator("#xdtoIssues")).to_contain_text("Ошибок нет")
        with p.expect_download() as download:
            p.click("#xdtoExport")
        dest = root.parent / "orders.xsd"
        download.value.save_as(dest)
        schema = ET.parse(dest)
        assert schema.getroot().get("targetNamespace") == "urn:orders"
        assert [e.get("name") for e in schema.findall(f"{XS}complexType/{XS}sequence/{XS}element")] == ["Сумма", "Номер"]
        compile_schema(dest)
        assert file.read_bytes() == before
        p.evaluate("show(active.n.parent, 'object')")
        p.locator('#objectPage [data-key="Comment"] textarea').fill("Черновик пакета")
        p.click("#save")
        p.wait_for_function("!active.dirty && !active.saving")
        p.evaluate("activate(tabs.find(t => t.mode === 'xdto'))")
        assert p.evaluate("active.dirty")
        p.click("#save")
        p.wait_for_function("!active.dirty && !active.saving")
        assert "<!--keep-->" in file.read_text("utf-8-sig")
        assert ET.parse(root / "XDTOPackages/Заказы.xml").findtext(".//Namespace") == "urn:orders"
        assert ET.parse(root / "XDTOPackages/Заказы.xml").findtext(".//Comment") == "Черновик пакета"
        expect(p.locator("#xdtoAdd")).to_be_enabled()
        p.reload()
        p.wait_for_selector("#tree .projectRow")
        p.evaluate("path=>openReference(path)", REL)
        pick("Номер")
        expect(field("type")).to_have_value("Код")
        pick("Код")
        field("name").fill("")
        field("name").press_sequentially("КодЗаказа")
        pick("Номер")
        expect(field("type")).to_have_value("КодЗаказа")
        p.click("#undoDraft")
        pick("Номер")
        expect(field("type")).to_have_value("Код")
        add("import")
        field("namespace").fill("urn:address")
        pick("Заказ")
        add("property")
        field("name").fill("Доставка")
        field("type").fill("{urn:address}Ошибка")
        p.click("#xdtoCheck")
        expect(p.locator("#xdtoIssues")).to_contain_text("Не найдена ссылка")
        p.locator("#xdtoIssues button").first.click()
        expect(field("name")).to_have_value("Доставка")
        field("type").fill("{urn:address}Адрес")
        p.click("#save")
        p.wait_for_function("!active.dirty && !active.saving")
        assert not errors, errors
        browser.close()
    dump = Dump(root)
    pkg = Package(dump, REL)
    doc = pkg.document()
    foreign = Package(dump, "XDTOPackages/Адреса/Ext/Package.bin")
    linked = root.parent / "linked.xsd"
    dep = root.parent / "address.xsd"
    linked.write_text(pkg.check({},True)["xsd"],encoding="utf8")
    dep.write_text(foreign.check({},True)["xsd"],encoding="utf8")
    compile_schema(dep,linked)
    assert "urn:address" in file.read_text("utf-8-sig")
    tree = doc["xdto"]
    changes = dict(tree=dict(tree,values=dict(targetNamespace="urn:renamed")))
    def fail_descriptor(*args):
        if args[1] == pkg.descriptor:
            raise Conflict("descriptor")
        commit(*args)
    try:
        pkg.save(changes, fail_descriptor, "conflict")
    except Conflict as exc:
        assert str(exc) == "descriptor"
    else:
        raise AssertionError("Expected failed descriptor publication")
    assert file.read_bytes() == pkg.raw and pkg.owner.read_bytes() == pkg.source
    pkg.owner.write_bytes(pkg.source + b"\n")
    try:
        save(dump, dict(path=REL, revision=doc["revision"], changes=changes))
    except Conflict:
        pass
    else:
        raise AssertionError("Accepted stale descriptor")
    assert file.read_bytes() == pkg.raw
    pkg.owner.write_bytes(pkg.source)
    file.write_bytes(file.read_bytes()+b"\n")
    try:
        save(dump, dict(path=REL, revision=doc["revision"], changes={}))
    except Conflict:
        pass
    else:
        raise AssertionError("Accepted stale package")
    rules = root / "Ext/ParentConfigurations.bin"
    rules.parent.mkdir(exist_ok=True)
    rules.write_bytes(b"unsupported")
    locked = Dump(root)
    package = Package(locked, REL)
    assert not package.mode and package.check({}, True)["xsd"]
    try:
        save(locked, dict(path=REL, revision=package.revision, changes=changes))
    except ValueError:
        pass
    else:
        raise AssertionError("Protected package updated")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        projection(Path(tmp))
        exercise(Path(tmp) / "src")
        print("XDTO tree, draft, diagnostics, imports, XSD compilation, save and reopen OK")
