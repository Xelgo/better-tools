"""Disposable form extension checks with generated identities."""
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import project, write, descriptor, name
from app import Dump, document
from extension_forms import borrowed_form_xml, refresh
from metadata import xml


def check(root):
    source, dest = root / "base", root / "extension"
    data = project(source)
    rel = data["path"] + "/Ext/Form.xml"
    desc = data["path"] + ".xml"
    form = source / rel
    command = data["command"]
    label = name()
    button = name()
    first, second, group, other = (name() for _ in range(4))
    original = f'''<Form xmlns:v8="v8" version="2.20"><AutoCommandBar id="-1" name="{name()}"/>
    <ChildItems>
      <InputField name="{first}" id="1"><DataPath>{data["main"]}.{data["attr"]}</DataPath><Width>8</Width></InputField>
      <InputField name="{second}" id="2"><DataPath>{data["main"]}.Number</DataPath></InputField>
      <Button name="{button}" id="3"><CommandName>Form.Command.{command}</CommandName></Button>
      <UsualGroup name="{group}" id="4"><ChildItems/></UsualGroup>
    </ChildItems>
    <Attributes><Attribute id="1" name="{data["main"]}"><Type><Type>cfg:DocumentObject.{data["doc"]}</Type></Type>
      <MainAttribute>true</MainAttribute></Attribute></Attributes>
    <Commands><Command name="{command}" id="1"><Title>{label}</Title><Picture><Ref>StdPicture.Refresh</Ref></Picture></Command></Commands>
    </Form>'''
    write(source, rel, original)
    write(dest, "Configuration.xml", descriptor("Configuration", name()))
    key = xml(source / desc)[0].get("uuid")
    write(dest, desc, descriptor("Form", data["form"], properties=(
        f"<ObjectBelonging>Adopted</ObjectBelonging><ExtendedConfigurationObject>{key}</ExtendedConfigurationObject>")))
    dump = Dump(dest)
    dump.base_configuration = str(source)
    write(dest, rel, borrowed_form_xml(form).decode("utf-8-sig"))
    raw = (dest / rel).read_bytes()
    doc = document(dump, rel, raw)
    assert doc["extensionForm"]["available"] and not doc["extensionForm"]["outdated"]
    assert doc["extensionForm"]["changedCount"] == 0
    # ibcmd emits an indented empty container instead of the compact empty tag.
    expanded = raw.replace(b"<Attributes/>", b"<Attributes>\r\n\t\t</Attributes>")
    assert expanded != raw
    assert not document(dump, rel, expanded)["extensionForm"]["outdated"]
    assert refresh(form, expanded) == expanded
    assert doc["layout"]["previewAttributes"][0]["main"]
    assert doc["layout"]["standard"] == Dump(source).form(rel)["standard"]
    mapping = {n["id"]: n["name"] for n in doc["nodes"]}
    for el in doc["layout"]["children"]:
        assert mapping[el["ref"]] == el["name"]
    assert doc["layout"]["children"][0]["data"] == data["main"] + "." + data["attr"]
    btn = doc["layout"]["children"][2]
    assert btn["title"] == label and btn["cmd"] == command and btn["picture"] == "StdPicture.Refresh"
    assert (dest / rel).read_bytes() == raw
    live, base = raw.decode("utf-8-sig").split("<BaseForm")
    live = live.replace("<Width>8</Width>", "<Width>10</Width>")
    live = live.replace("<ChildItems/>", f'<ChildItems><InputField name="{other}" id="5"/></ChildItems>')
    from xml.dom import minidom
    tree = minidom.parseString(live + "<BaseForm" + base)
    items = tree.getElementsByTagName("ChildItems")[0]
    fields = items.getElementsByTagName("InputField")
    items.removeChild(fields[1])
    items.getElementsByTagName("ChildItems")[0].appendChild(fields[0])
    local = tree.toxml(encoding="utf-8")
    state = document(dump, rel, local)
    assert state["extensionForm"]["removed"] and not state["extensionForm"]["outdated"]
    assert {first, other} <= {n["name"] for n in state["nodes"] if n["extensionChanged"]}
    new_name = name()
    newer = original.replace("<Width>8", "<Visible>false</Visible><Width>8").replace(
        "</ChildItems>", f'<InputField name="{new_name}" id="5"/></ChildItems>', 1)
    write(source, rel, newer)
    assert document(dump, rel, local)["extensionForm"]["outdated"]
    result = refresh(form, local)
    updated = xml(result)
    assert updated.find("ChildItems/InputField").get("name") == new_name
    own = updated.find("ChildItems/UsualGroup/ChildItems/InputField")
    assert own.get("id") != "5"
    moved = updated.find("ChildItems/UsualGroup/ChildItems/InputField[@id='1']")
    assert moved.findtext("Width") == "10" and moved.findtext("Visible") == "false"
    assert updated.find("ChildItems/InputField[@id='2']") is None
    assert refresh(form, result) == result
    assert not document(dump, rel, result)["extensionForm"]["outdated"]
    write(source, rel, newer.replace("<Width>8", "<Width>15"))
    try:
        refresh(form, local)
    except ValueError as conflict:
        assert "Width" in str(conflict)
    else:
        raise AssertionError("Missing property conflict")
    # A removed attribute must not silently break an extension-owned field.
    write(source, rel, original)
    bound = borrowed_form_xml(form, "Form")
    extra = (f'<InputField name="{other}" id="6"><DataPath>{data["main"]}.Date</DataPath></InputField>').encode()
    bound = bound.replace(b"</ChildItems>", extra + b"</ChildItems>", 1)
    from re import DOTALL, sub
    write(source, rel, sub(r"<Attributes>.*?</Attributes>", "<Attributes/>", original, flags=DOTALL))
    try:
        refresh(form, bound)
    except ValueError as conflict:
        assert data["main"] in str(conflict)
    else:
        raise AssertionError("Dangling path to removed attribute")
    write(source, rel, original.replace('version="2.20"', 'version="2.21"'))
    try:
        refresh(form, raw)
    except ValueError as conflict:
        assert "Версии XML" in str(conflict)
    else:
        raise AssertionError("Accepted mismatched XML versions")
    write(source, rel, original)
    write(source, desc, descriptor("Form", data["form"]))
    assert not document(dump, rel, raw)["extensionForm"]["available"]
    assert not dump.form(rel, raw)["children"][0]["data"]
    dump.base_configuration = None
    assert "extensionForm" not in document(dump, rel, raw)


def check_attribute_order(root):
    from extension_form_merge import describe_changes

    main, scalar, hidden = [name() for _ in range(3)]
    rel = "Ext/Form.xml"
    source = root / rel
    initial = f"""<Form version="2.21"><AutoCommandBar id="-1" name="{name()}"/>
      <ChildItems>
        <InputField name="{name()}" id="1"><DataPath>{scalar}</DataPath></InputField>
        <Table name="{name()}" id="2"><DataPath>{main}</DataPath><CommandSet><ExcludedCommand>Find</ExcludedCommand></CommandSet></Table>
        <InputField name="{name()}" id="3"><DataPath>{hidden}</DataPath></InputField>
      </ChildItems>
      <Attributes>
        <Attribute id="1" name="{main}"><Type><Type>cfg:DynamicList</Type></Type><MainAttribute>true</MainAttribute></Attribute>
        <Attribute id="2" name="{scalar}"><Type><Type>xs:string</Type></Type></Attribute>
        <Attribute id="3" name="{hidden}"><Type><Type>xs:boolean</Type></Type></Attribute>
        <ConditionalAppearance><Item>1</Item></ConditionalAppearance>
      </Attributes></Form>"""
    for mode in ("Form", "All"):
        for order in ((main, scalar), (scalar, main)):
            write(root, rel, initial)
            raw = borrowed_form_xml(source)
            assert not xml(raw).findall("Attributes/Attribute")
            for i, field in enumerate(order, 1):
                raw = borrowed_form_xml(source, mode if field == main else "", raw, field)
                for section in ("Attributes", "BaseForm/Attributes"):
                    children = xml(raw).find(section)
                    assert [n.get("name") for n in children.findall("Attribute")] == list(order[:i])
                    assert [n.get("id") for n in children.findall("Attribute")] == [str(1000001+j) for j in range(i)]
                    assert children[-1].tag == "ConditionalAppearance"
                status = describe_changes(raw, source.read_bytes(), [])
                assert status["available"] and not status["outdated"], status
                assert refresh(source, raw) == raw
            for change in (initial.replace("xs:string", "xs:decimal"), initial.replace("<Item>1", "<Item>2")):
                write(root, rel, change)
                assert describe_changes(raw, source.read_bytes(), [])["outdated"]
                updated = refresh(source, raw)
                assert refresh(source, updated) == updated
                for prefix in ("", "BaseForm/"):
                    attrs = xml(updated).find(prefix + "Attributes")
                    assert [n.get("name") for n in attrs.findall("Attribute")] == list(order)
                    assert attrs.findtext(f"Attribute[@name='{scalar}']/Type/Type") == (
                        "xs:decimal" if "xs:decimal" in change else "xs:string")
                    assert attrs.findtext("ConditionalAppearance/Item") == ("2" if "<Item>2" in change else "1")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
        check_attribute_order(Path(folder) / "selective")
    print("OK: preview, source verification, diff, merge, conflict, no-op")
