"""Edge acceptance of the 1C control picker in an isolated borrowed form."""
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml


ROOT_TYPES = ["UsualGroup", "InvisibleGroup", "Pages", "CommandBar", "InputField", "Button", "Table",
              "LabelDecoration", "PictureDecoration", "FormItemAddition"]


def exercise(folder):
    main, ext = folder / "main", folder / "ext"
    data = project(main)
    desc = data["path"] + ".xml"
    body = data["path"] + "/Ext/Form.xml"
    write(main, desc, descriptor("Form", data["form"], properties="<FormType>Managed</FormType>"))
    write(ext, "Configuration.xml", descriptor("Configuration", name(), properties=
          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>ТСТ_</NamePrefix>"))
    original = (main / body).read_bytes()
    with reader(main) as url, sync_playwright() as pw:
        browser = launch(pw)
        p = browser.new_page(viewport={"width": 1560, "height": 940})
        errors = []
        p.on("pageerror", lambda error: errors.append(str(error)))
        p.set_default_timeout(6500)

        def post(**body):
            revision = p.request.get(url + "/api/workspace").json()["revision"]
            response = p.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
                                      data=dict(revision=revision, **body))
            assert response.ok, response.text()
            return response.json()

        wid = post(op="project", kind="extension", path=str(ext), owner="main")["projects"][-1]["id"]
        path = post(op="borrow", id=wid, path=desc, kind="Form", name=data["form"])["path"]
        before = (ext / body).read_bytes()
        p.goto(url)
        p.wait_for_selector("#tree .row")
        p.evaluate("path => window.openReference(path)", path)
        root = p.locator('#outline [data-ref="0"]')
        selector = p.locator("#formElementKinds")
        dialog = p.locator("#wsDialog")
        values = lambda: selector.locator("option").evaluate_all("opts => opts.map(o => o.value)")

        def pick(parent=None):
            if parent is None:
                root.click()
            else:
                p.locator("#outline .part").get_by_text(parent, exact=True).click()
            p.click("#addFormElement")
            expect(selector).to_be_visible()
            expect(selector).to_be_focused()

        pick()
        expect(p.locator("#wsTitle")).to_have_text("Тип элемента")
        assert values() == ROOT_TYPES
        expect(selector).to_have_value("UsualGroup")
        p.click("#formElementHelp")
        expect(p.locator("#formKindInfo")).to_contain_text("заголовок")
        p.keyboard.press("ArrowDown")
        expect(p.locator("#formKindInfo")).to_contain_text("без рамки")
        p.click("#elementByPath")
        expect(p.locator("#newDataPath")).to_be_visible()
        p.click("#wsBack")
        expect(selector).to_have_value("InvisibleGroup")
        p.click("#wsCancel")
        expect(dialog).to_be_hidden()
        root.click()
        p.keyboard.press("Insert")
        expect(selector).to_be_focused()
        p.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        assert not p.evaluate("active.dirty")

        def add(kind, parent=None, use="ok", addition=None, source=None):
            pick(parent)
            assert kind in values(), (kind, values())
            if kind == "Page":
                assert values() == ["Page"]
            if kind == "ColumnGroup":
                assert set(values()) == {"InputField", "ColumnGroup"}
            if use == "double":
                selector.locator(f'option[value="{kind}"]').dblclick()
            else:
                selector.select_option(kind)
                if addition:
                    p.select_option("#formAdditionType", addition)
                    p.select_option("#formAdditionSource", source)
                if use == "enter":
                    selector.press("Enter")
                else:
                    p.click("#wsApply")
            p.wait_for_function("!document.querySelector('#wsDialog').open || document.querySelector('#wsError').textContent")
            assert not dialog.is_visible(), (kind, p.locator("#wsError").inner_text(), errors)
            node = p.evaluate("""() => {
                const node=active.byId.get(active.ref);
                return [node.kind, node.name, active.byId.get(node.parent)?.name, node.id];
            }""")
            actual = {"InvisibleGroup": "UsualGroup", "FormItemAddition":
                      {"ViewStatusRepresentation": "ViewStatusAddition", "SearchControl": "SearchControlAddition"}
                      .get(addition, "SearchStringAddition")}.get(kind, kind)
            assert node[0] == actual and (not parent or node[2] == parent), (kind, node)
            expect(p.locator("#outline .part.picked span").last).to_have_text(node[1])
            if not parent and kind in ["InputField", "Button", "Table", "LabelDecoration", "PictureDecoration", "FormItemAddition"]:
                expect(p.locator(f'#preview [data-control="{node[3]}"]').first).to_be_visible()
            return node[1]

        first = add("UsualGroup", use="double")
        p.keyboard.press("ControlOrMeta+z")
        expect(p.locator("#outline .part").get_by_text(first, exact=True)).to_have_count(0)
        p.keyboard.press("ControlOrMeta+y")
        expect(p.locator("#outline .part").get_by_text(first, exact=True)).to_be_visible()
        created = {"UsualGroup": first}
        for key in ROOT_TYPES[1:]:
            created[key] = add(key, use="enter" if key == "InvisibleGroup" else "ok")
        assert len(set(created.values())) == len(ROOT_TYPES)
        assert created["Pages"].startswith("Группа")
        page = add("Page", created["Pages"])
        add("Button", page)
        add("InputField", first)
        add("InputField", created["InvisibleGroup"])
        buttons = add("ButtonGroup", created["CommandBar"])
        add("Button", buttons)
        popup = add("Popup", created["CommandBar"])
        add("Button", popup)
        columns = add("ColumnGroup", created["Table"])
        add("InputField", columns)
        for key in ("SearchStringRepresentation", "ViewStatusRepresentation", "SearchControl"):
            add("FormItemAddition", addition=key, source=created["Table"])
        for kind in ROOT_TYPES[:4]:
            ref = p.evaluate("name => active.doc.nodes.find(n => n.name === name).id", created[kind])
            expect(p.locator(f'#preview [data-control="{ref}"]').first).to_be_visible()
        p.locator("#outline .part").get_by_text(created["InputField"], exact=True).click(button="right")
        p.locator("#context").get_by_text("Добавить элемент…", exact=True).click()
        assert values() == ROOT_TYPES
        selector.select_option("Button")
        p.click("#wsApply")
        expect(dialog).to_be_hidden()
        sibling = p.evaluate("active.byId.get(active.ref).name")
        p.locator("#outline .part").get_by_text("Командная панель", exact=True).first.click()
        p.click("#addFormElement")
        assert set(values()) == {"ButtonGroup", "Popup", "Button", "FormItemAddition"}
        selector.select_option("Button")
        p.click("#wsApply")
        expect(dialog).to_be_hidden()
        panel_button = p.evaluate("active.byId.get(active.ref).name")
        assert (ext / body).read_bytes() == before
        p.keyboard.press("ControlOrMeta+s")
        p.wait_for_function("!active.dirty && !active.saving")
        result = xml(ext / body)
        assert result.find("BaseForm") is not None and (main / body).read_bytes() == original
        names = [n.get("name") for n in result.findall("ChildItems/*")]
        assert names[names.index(created["InputField"])+1] == sibling
        hidden = result.find(f"ChildItems/UsualGroup[@name='{created['InvisibleGroup']}']")
        assert hidden.findtext("Representation") == "None" and hidden.findtext("ShowTitle") == "false"
        assert result.find(f"AutoCommandBar/ChildItems/Button[@name='{panel_button}']/Type").text == "CommandBarButton"
        for tag, mode in [("SearchStringAddition", "SearchStringRepresentation"),
                          ("ViewStatusAddition", "ViewStatusRepresentation"),
                          ("SearchControlAddition", "SearchControl")]:
            sources = result.findall(f"ChildItems/{tag}/AdditionSource")
            assert [(s.findtext("Item"), s.findtext("Type")) for s in sources] == [(created["Table"], mode)]
        p.reload()
        p.wait_for_selector("#tree .row")
        p.evaluate("path => window.openReference(path)", path)
        for key in created.values():
            expect(p.locator("#outline .part").get_by_text(key, exact=True)).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("Form control picker, containers, additions, binding, history and save OK")
