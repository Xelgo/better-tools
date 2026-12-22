"""Exercise service, operation and parameter in one disposable Designer project."""
from pathlib import Path
from tempfile import TemporaryDirectory
from check_forms import name, descriptor, write, reader, sync_playwright, expect
from metadata import xml
from properties import inspect_xml, patch_xml
from xdto_schema import XS


def check_sparse():
    raw = descriptor("WebService", name(), properties="<Namespace>urn:legacy</Namespace>").encode()
    props = {p["key"]: p for p in inspect_xml(raw)["nodes"][0]["props"]}
    assert patch_xml(raw, {}) == raw
    changes = {"ReuseSessions": "Use", "SessionMaxAge": "7200", "XDTOPackages": "urn:local",
               "DescriptorFileName": "example.1cws"}
    updated = patch_xml(raw, {props[k]["id"]: v for k, v in changes.items()})
    values = {p["key"]: p["value"] for p in inspect_xml(updated)["nodes"][0]["props"]}
    assert changes.items() <= values.items()


def check_unbound(root):
    service, operation = name(), name()
    path = f"WebServices/{service}"
    module = root / path / "Ext/Module.bsl"
    write(root, "Configuration.xml", descriptor("Configuration", name(), f"<WebService>{service}</WebService>"))
    write(root, path + ".xml", descriptor("WebService", service,
          f"<Operation><Properties><Name>{operation}</Name></Properties><ChildObjects/></Operation>"))
    with reader(root) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1400, "height": 800})
        page.set_default_timeout(6000)
        go = page.locator('#palette [data-key="ProcedureName"] button')

        def select():
            page.goto(url)
            page.wait_for_selector("#tree .projectRow")
            page.evaluate("path => openReference(path)", path + ".xml")
            page.locator("#tree").get_by_text(operation, exact=True).click()
            expect(page.locator('#palette [data-key="ProcedureName"] input')).to_have_value("")

        select()
        go.click()
        page.wait_for_function("() => active.mode === 'bsl' && active.dirty")
        assert page.evaluate("editor.getValue()").startswith(f"Процедура {operation}()")
        assert not module.exists()
        page.click("#undoDraft")
        page.wait_for_function("() => !active.dirty")
        page.locator("#tree").get_by_text(operation, exact=True).click()
        page.click("#undoDraft")
        write(root, "Ext/ParentConfigurations.bin", "unsupported")
        select()
        go.click()
        expect(page.locator("#status")).to_contain_text("недоступен")
        assert not module.exists() and not page.evaluate("tabs.some(t => t.dirty)")
        browser.close()


def exercise(root):
    service, op, param, package, typename = (name() for _ in range(5))
    rel = f"WebServices/{service}"
    other = name()
    write(root, "Configuration.xml", descriptor("Configuration", name(),
          f"<WebService>{service}</WebService><XDTOPackage>{package}</XDTOPackage><XDTOPackage>{other}</XDTOPackage>"))
    write(root, f"XDTOPackages/{other}.xml", descriptor("XDTOPackage", other,
          properties="<Namespace>urn:new</Namespace>"))
    write(root, f"XDTOPackages/{other}/Ext/Package.bin",
          f'<package xmlns="http://v8.1c.ru/8.1/xdto" targetNamespace="urn:new"><objectType name="{other}"/></package>')
    write(root, f"XDTOPackages/{package}.xml", descriptor("XDTOPackage", package,
          properties="<Namespace>urn:project</Namespace>"))
    write(root, f"XDTOPackages/{package}/Ext/Package.bin",
          f'<package xmlns="http://v8.1c.ru/8.1/xdto" targetNamespace="urn:project"><objectType name="{typename}"/></package>')
    write(root, rel + "/Ext/Module.bsl", "// test")
    write(root, rel + ".xml", descriptor("WebService", service, f"""
        <Operation xmlns:t="urn:other"><Properties><Name>{op}</Name><Synonym/><Comment/>
        <XDTOReturningValueType xmlns:t="urn:project">t:{typename}</XDTOReturningValueType>
        <Nillable>false</Nillable><Transactioned>false</Transactioned><ProcedureName>{op}</ProcedureName>
        <DataLockControlMode>Managed</DataLockControlMode></Properties>
        <ChildObjects><Parameter><Properties><Name>{param}</Name><Synonym/><Comment/>
        <XDTOValueType>xs:string</XDTOValueType><Nillable>false</Nillable>
        <TransferDirection>In</TransferDirection></Properties></Parameter></ChildObjects></Operation>""",
        f"""<Synonym/><Namespace>urn:test</Namespace><XDTOPackages>
        <xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>
        <xr:Value xsi:type="xr:MDObjectRef">XDTOPackage.{package}</xr:Value></xr:Item>
        <xr:Item><xr:Value xsi:type="xs:string">urn:other</xr:Value></xr:Item></XDTOPackages>
        <DescriptorFileName>{service}.1cws</DescriptorFileName><ReuseSessions>DontUse</ReuseSessions>
        <SessionMaxAge>20</SessionMaxAge>"""))
    file = root / (rel + ".xml")
    original = file.read_bytes()
    with reader(root) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        p = browser.new_page(viewport={"width": 1420, "height": 840})
        errors = []
        p.on("pageerror", lambda error: errors.append(str(error)))
        p.set_default_timeout(7000)

        def pick(label):
            p.locator("#tree").get_by_text(label, exact=True).first.click()

        def field(key, area="palette"):
            return p.locator(f'#{area} [data-key="{key}"] :is(input,select,textarea)')

        def open_service():
            p.goto(url)
            p.wait_for_selector("#tree .projectRow")
            p.evaluate("path => openReference(path)", rel + ".xml")
            expect(field("Namespace", "objectPage")).to_have_value("urn:test")

        open_service()
        expect(field("SessionMaxAge")).to_be_disabled()
        expect(field("XDTOPackages")).to_have_value("urn:project\nurn:other")
        field("ReuseSessions", "objectPage").select_option("AutoUse")
        field("SessionMaxAge").fill("55")
        expect(field("SessionMaxAge", "objectPage")).to_have_value("55")
        field("XDTOPackages").fill("urn:project\nurn:custom")
        p.select_option(".servicePackages", "urn:new")
        expect(field("XDTOPackages")).to_have_value("urn:project\nurn:custom\nurn:new")
        pick(op)
        expect(field("XDTOReturningValueType")).to_have_value(f"{typename} (urn:project)")
        expect(p.locator(f'#palette datalist option[value="{other} (urn:new)"]')).to_have_count(1)
        field("Transactioned").check()
        field("ProcedureName").fill(op + "Handler")
        pick(param)
        expect(field("XDTOValueType")).to_have_value(f"string ({XS})")
        expect(p.locator('#objectTabs [aria-selected="true"]')).to_have_text("Операции")
        field("TransferDirection").select_option("InOut")
        p.click("#undoDraft")
        expect(field("TransferDirection")).to_have_value("In")
        p.click("#redoDraft")
        expect(field("TransferDirection")).to_have_value("InOut")
        field("XDTOValueType").fill(f"{typename} (urn:project)")
        field("Nillable").check()
        pick(op)
        p.click("#addField")
        p.select_option("#metadataKind", "Parameter")
        second = name()
        p.fill("#metadataName", second)
        p.click("#metadataDone")
        expect(p.locator("#metadataDialog")).to_be_hidden()
        p.click("#moveUp")
        p.locator("#outline").get_by_text(service, exact=True).first.click()
        p.click("#addField")
        expect(p.locator("#metadataKind")).to_have_value("Operation")
        new_op = name()
        p.fill("#metadataName", new_op)
        p.click("#metadataDone")
        expect(p.locator("#metadataDialog")).to_be_hidden()
        expect(field("DataLockControlMode")).to_have_value("Managed")
        expect(field("ProcedureName")).to_have_value("")
        go = p.locator('#palette [data-key="ProcedureName"] button')
        go.click()
        p.wait_for_function("() => active.mode === 'bsl' && active.dirty")
        assert f"Функция {new_op}()" in p.evaluate("editor.getValue()")
        p.locator("#objectTabs").get_by_text("Операции", exact=True).click()
        expect(field("ProcedureName")).to_have_value(new_op)
        pick(op)
        go.click()
        p.wait_for_function("() => active.mode === 'bsl' && active.dirty")
        code = p.evaluate("editor.getValue()")
        assert f"Функция {op}Handler({second}, {param})" in code
        pick(op)
        go.click()
        p.wait_for_function("() => active.mode === 'bsl'")
        assert p.evaluate("editor.getValue()") == code
        p.click("#save")
        expect(p.locator("#status")).to_contain_text("Сохранено")
        pick(new_op)
        expect(field("ProcedureName")).to_have_value(new_op)
        assert file.read_bytes() == original
        p.click("#save")
        expect(p.locator("#status")).to_contain_text("Сохранено")
        open_service()
        expect(field("XDTOPackages")).to_have_value("urn:project\nurn:custom\nurn:new")
        pick(new_op)
        expect(field("ProcedureName")).to_have_value(new_op)
        pick(op)
        expect(field("Transactioned")).to_be_checked()
        pick(param)
        expect(field("XDTOValueType")).to_have_value(f"{typename} (urn:project)")
        pick(service)
        p.locator('#palette [data-key="Module"] button').click()
        p.wait_for_function("() => active?.mode === 'bsl' && active.ready")
        assert not errors, errors
        browser.close()
    raw = file.read_bytes()
    obj = xml(raw)[0]
    assert obj.findtext("Properties/SessionMaxAge") == "55"
    assert [e.text for e in obj.findall("Properties/XDTOPackages/Item/Value")] == [
        f"XDTOPackage.{package}", "urn:custom", f"XDTOPackage.{other}"]
    assert len(obj.findall("ChildObjects/Operation")) == 2
    operation = obj.find("ChildObjects/Operation")
    assert operation.findtext("Properties/ProcedureName") == op + "Handler"
    params = operation.findall("ChildObjects/Parameter")
    assert len(params) == 2 and params[1].findtext("Properties/TransferDirection") == "InOut"
    assert params[1].findtext("Properties/Nillable") == "true"
    for key, invalid in [("XDTOValueType", "undeclared:bad"), ("TransferDirection", "Invalid"),
                         ("XDTOPackages", "urn:duplicate\nurn:duplicate")]:
        prop = next(p for node in inspect_xml(raw)["nodes"] for p in node["props"] if p["key"] == key)
        try:
            patch_xml(raw, {prop["id"]: invalid})
        except ValueError:
            continue
        raise AssertionError(key)


if __name__ == "__main__":
    check_sparse()
    with TemporaryDirectory() as temp:
        exercise(Path(temp) / "src")
    with TemporaryDirectory() as temp:
        check_unbound(Path(temp) / "src")
    print("Web service UI and XML OK")
