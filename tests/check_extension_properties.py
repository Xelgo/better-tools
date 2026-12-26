"""Inspect projected links and local changes without writing to the base configuration."""
from pathlib import Path
from tempfile import TemporaryDirectory
from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml


def title(value):
    return f'<Title><v8:item><v8:lang>ru</v8:lang><v8:content>{value}</v8:content></v8:item></Title>'


def exercise(folder):
    base, ext = folder / "base", folder / "extension"
    data = project(base)
    desc = data["path"] + ".xml"
    body = data["path"] + "/Ext/Form.xml"
    write(base, desc, descriptor("Form", data["form"], properties="<FormType>Managed</FormType>"))
    write(ext, "Configuration.xml", descriptor("Configuration", name(), properties=
          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>ТСТ_</NamePrefix>"))
    raw = (base / body).read_text("utf-8-sig")
    raw = raw.replace("<AutoCommandBar ", title("Типовая форма") + "<AutoCommandBar ", 1)
    raw = raw.replace("<DataPath>", title("Типовое поле") + "<Visible>true</Visible><DataPath>", 1)
    raw = raw.replace("</Attributes>", '<Attribute name="Реквизит" id="22"><Type><v8:Type>xs:boolean</v8:Type></Type></Attribute></Attributes>')
    write(base, body, raw)
    field = xml(base / body).find("ChildItems/InputField").get("name")
    with reader(base) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1550, "height": 930})
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def post(**body):
            revision = page.request.get(url + "/api/workspace").json()["revision"]
            response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
                                         data=dict(revision=revision, **body))
            assert response.ok, response.text()
            return response.json()

        extension = post(op="project", kind="extension", path=str(ext), owner="main")["projects"][-1]["id"]
        borrow = dict(op="borrow", id=extension, kind="Form", name=data["form"], path=desc)
        post(**borrow)
        post(**borrow, formAttribute="Реквизит")
        borrowed = "@" + extension + "/" + desc
        current = (ext / body).read_text("utf-8-sig")

        modified = current.replace("Типовая форма", "Форма расширения", 1).replace("Типовое поле", "Поле расширения", 1)
        modified = modified.replace("<Visible>true", "<Visible>false", 1).replace("xs:boolean", "xs:string", 1)
        write(ext, body, modified.replace("<InputField ", '<InputField name="Свой" id="1001001"/><InputField ', 1))

        def open_form():
            expect(page.locator(".projectRow")).to_have_count(2, timeout=12000)
            page.evaluate("path => window.openReference(path)", borrowed)
            page.wait_for_function("active?.ready && active.mode==='form'")
            if page.evaluate("active.panelClosed"):
                page.dispatch_event("#panelToggle", "click")
            page.evaluate("selectItem(active,'0')")

        def select(label):
            page.locator("#outline [data-ref]").get_by_text(label, exact=True).first.click()

        def prop(key, cls=""):
            return page.locator(f'#palette .property{cls}[data-key="{key}"]')

        toggle = page.locator("#changedPropsOnly")
        page.goto(url)
        open_form()
        expect(toggle).to_be_visible()
        expect(prop("Title", ".changedProperty").locator("textarea")).to_have_value("Форма расширения")
        expect(prop("OnOpen", ".inheritedProperty").locator("label")).to_have_text("ПриОткрытии")
        page.fill("#filterProps", "При открытии")
        expect(prop("OnOpen")).to_be_visible()
        page.fill("#filterProps", "")
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "true")
        expect(prop("OnOpen")).to_have_count(0)
        expect(page.locator("#palette .property")).to_have_count(1)
        select("Свой")
        expect(toggle).to_be_hidden()
        expect(page.locator("#palette .inheritedProperty, #palette .changedProperty")).to_have_count(0)
        expect(prop("OnChange")).to_have_count(1)
        select(field)
        expect(toggle).to_have_attribute("aria-pressed", "true")
        expect(prop("Title", ".changedProperty").locator("textarea")).to_have_value("Поле расширения")
        expect(prop("Visible", ".changedProperty").locator("input")).not_to_be_checked()
        expect(page.locator("#palette .property")).to_have_count(2)
        page.click("#sortProps")
        page.fill("#filterProps", "Видимость")
        expect(prop("Title")).to_have_count(0)
        expect(prop("Visible")).to_have_count(1)
        page.fill("#filterProps", "")
        page.click("#sortProps")
        prop("Visible").locator("input").click()
        expect(prop("Visible")).to_have_count(0)
        page.click("#undoDraft")
        expect(prop("Visible", ".changedProperty")).to_have_count(1)
        page.click("#redoDraft")
        expect(prop("Visible")).to_have_count(0)
        prop("Title").locator("textarea").fill("Типовое поле")
        prop("Title").locator("textarea").blur()
        expect(page.locator("#palette")).to_have_text("Нет изменённых свойств")
        toggle.click()
        expect(prop("DataPath", ".inheritedProperty")).to_contain_text(data["main"] + "." + data["attr"])
        expect(prop("Title", ".inheritedProperty")).to_have_count(1)
        expect(prop("Visible", ".inheritedProperty")).to_have_count(1)
        prop("Title").locator("textarea").fill("Ещё одна правка")
        expect(prop("Title", ".changedProperty")).to_have_count(1)
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        page.reload()
        open_form()
        select(field)
        expect(prop("Title", ".changedProperty").locator("textarea")).to_have_value("Ещё одна правка")
        expect(prop("Visible", ".inheritedProperty")).to_have_count(1)
        expect(prop("DataPath", ".inheritedProperty")).to_contain_text(data["main"] + "." + data["attr"])
        page.locator("#formData [data-field]").get_by_text("Реквизит", exact=True).click()
        expect(prop("Type", ".changedProperty")).to_have_count(1)
        toggle.click()
        expect(page.locator("#palette .property")).to_have_count(1)
        assert (base / body).read_text("utf-8-sig") == raw
        assert xml(ext / body).find(f"ChildItems/InputField[@name='{field}']/DataPath") is None
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        exercise(Path(temp))
    print("OK: inherited properties, omitted paths, drafts, filtering, save and reopened form")
