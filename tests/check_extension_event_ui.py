"""Exercise event generation from the form editor on disposable projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml


def exercise(folder):
    base, ext = folder / "base", folder / "extension"
    data = project(base)
    desc = data["path"] + ".xml"
    body = data["path"] + "/Ext/Form.xml"
    module = data["path"] + "/Ext/Form/Module.bsl"
    write(base, desc, descriptor("Form", data["form"], properties="<FormType>Managed</FormType>"))
    write(ext, "Configuration.xml", descriptor("Configuration", name(), properties=
          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>ТСТ_</NamePrefix>"))
    raw = (base / body).read_text("utf-8-sig")
    raw = raw.replace("</Attributes>", '<Attribute name="Список" id="22"><Type><Type>cfg:DynamicList</Type></Type></Attribute></Attributes>')
    raw = raw.replace("<InputField ", '<Table name="ДанныеСписка" id="120"><DataPath>Список</DataPath></Table><InputField ', 1)
    write(base, body, raw)
    control = xml(base / body).find("ChildItems/InputField").get("name")
    with reader(base) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1550, "height": 930})
        page.set_default_timeout(9000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def post(**body):
            revision = page.request.get(url + "/api/workspace").json()["revision"]
            response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
                                         data=dict(revision=revision, **body))
            assert response.ok, response.text()
            return response.json()

        extension = post(op="project", kind="extension", path=str(ext), owner="main")["projects"][-1]["id"]
        post(op="borrow", id=extension, kind="Form", name=data["form"], path=desc)
        borrowed = "@" + extension + "/" + desc
        current = (ext / body).read_text("utf-8-sig")
        write(ext, body, current.replace("<InputField ", '<InputField name="СвоёПоле" id="1001001"/><InputField ', 1))
        owner = f'Documents/{data["doc"]}.xml'
        own = data["path"].rsplit("/", 1)[0] + "/ТСТ_Собственная"
        registration = (ext / owner).read_text("utf-8-sig")
        write(ext, owner, registration.replace("</ChildObjects>", "<Form>ТСТ_Собственная</Form></ChildObjects>", 1))
        write(ext, own + ".xml", descriptor("Form", "ТСТ_Собственная", properties="<FormType>Managed</FormType>"))
        write(ext, own + "/Ext/Form.xml", raw)

        def open_form(path):
            page.evaluate("path => window.openReference(path)", path)
            page.wait_for_function("active?.ready && active.mode==='form'")
            if page.evaluate("active.panelClosed"):
                page.dispatch_event("#panelToggle", "click")
            page.evaluate("selectItem(active,'0')")

        def select(label):
            page.locator("#outline [data-ref]").get_by_text(label, exact=True).first.click()

        def choice(group, key):
            return page.locator(f'#wsDialog input[name="{group}"][value="{key}"]')

        def created(handler):
            page.wait_for_function("""h=>active?.mode==='bsl' && active.ready &&
                editor.getModel().getLineContent(editor.getPosition().lineNumber).includes(h+'(')""", arg=handler)
            expect(page.locator("#wsDialog")).to_be_hidden()
            text = page.evaluate("editor.getValue()")
            assert text.count("Процедура " + handler + "(") == 1
            page.click("#formDesign")
            return text

        page.goto(url)
        expect(page.locator(".projectRow")).to_have_count(2)
        open_form(desc)
        expect(page.locator("#changedPropsOnly")).to_be_hidden()
        page.click('[data-key="OnCreateAtServer"] .openEvent')
        created("ПриСозданииНаСервере")
        select("ДанныеСписка")
        page.select_option("#event-OnGetDataAtServer", "edit")
        assert "&НаСервереБезКонтекста" in created("ДанныеСпискаПриПолученииДанныхНаСервере")
        page.evaluate("selectItem(active,'0')")
        page.select_option("#event-OnOpen", "edit")
        expect(choice("generation", "client")).to_be_checked()
        expect(page.locator('input[name="callType"]')).to_have_count(0)
        choice("generation", "serverNoContext").check()
        page.click("#wsApply")
        text = created("ПриОткрытии")
        assert "ПриОткрытииНаСервереБезКонтекста();" in text
        page.select_option("#event-OnOpen", "remove")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.select_option("#event-OnOpen", "use:ПриОткрытии")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        assert page.evaluate("active.mode") == "form"
        saved = [(base / path).read_bytes() for path in (body, module)]
        open_form(borrowed)
        page.click('[data-key="OnOpen"] .openEvent')
        expect(choice("generation", "client")).to_be_checked()
        expect(choice("callType", "after")).to_be_checked()
        choice("generation", "server").check()
        choice("callType", "before").check()
        page.click("#wsApply")
        assert "ТСТ_ПриОткрытииПередНаСервере();" in created("ТСТ_ПриОткрытииПеред")
        page.select_option("#event-OnOpen", "new")
        expect(choice("callType", "after")).to_be_checked()
        expect(choice("callType", "instead")).to_be_disabled()
        page.click("#wsApply")
        created("ТСТ_ПриОткрытииПосле")
        bindings = page.locator('[data-key="OnOpen"] .eventBinding')
        expect(bindings).to_have_count(2)
        expect(bindings.locator(".callTypeMark")).to_have_count(2)
        expect(bindings.first).to_have_attribute("data-call-type", "before")
        expect(bindings.last).to_have_attribute("data-call-type", "after")
        bindings.last.locator(".openEvent").click()
        created("ТСТ_ПриОткрытииПосле")
        bindings.last.locator(".clearEvent").click()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        expect(page.locator("#event-OnOpen option:checked")).to_have_text("ТСТ_ПриОткрытииПеред")
        assert "Процедура ТСТ_ПриОткрытииПосле" in (ext / module).read_text("utf-8-sig")
        page.select_option("#event-OnCreateAtServer", "edit")
        expect(page.locator('input[name="generation"]')).to_have_count(0)
        expect(choice("callType", "after")).to_be_checked()
        expect(page.get_by_label("Вызывать вместо (с контролем)")).to_be_disabled()
        choice("callType", "instead").check()
        page.click("#wsApply")
        assert "ПродолжитьВызов" not in created("ТСТ_ПриСозданииНаСервереВместо")
        expect(page.locator('[data-key="OnCreateAtServer"] .eventBinding')).to_have_attribute("data-call-type", "instead")
        panel = page.locator("#palette")
        for width in (428, 260):
            panel.evaluate("(p,w)=>p.style.width=w+'px'", width)
            prop = panel.locator('[data-key="OnCreateAtServer"]')
            expect(prop.locator("label")).to_have_text("ПриСозданииНаСервере")
            assert prop.evaluate("""p=>p.querySelector('.eventBindings').getBoundingClientRect().top >=
                p.querySelector('label').getBoundingClientRect().bottom &&
                p.querySelector('.eventBinding').scrollWidth <= p.querySelector('.eventBinding').clientWidth""")
            assert panel.locator(".eventProperty label").evaluate_all(
                "labels=>labels.every(l=>l.scrollWidth <= l.clientWidth + 1)")
        panel.evaluate("p=>p.style.removeProperty('width')")
        page.click("#changedPropsOnly")
        expect(page.locator('[data-key="OnOpen"].changedProperty')).to_have_count(1)
        expect(page.locator('[data-key="OnClose"]')).to_have_count(0)
        page.click("#changedPropsOnly")
        page.click("#formEvents")
        page.select_option("#bindEvent", "OnCreateAtServer")
        expect(choice("generation", "client")).to_be_hidden()
        page.select_option("#bindEvent", "OnClose")
        expect(choice("generation", "client")).to_be_visible()
        expect(choice("callType", "after")).to_be_checked()
        choice("generation", "serverNoContext").check()
        choice("callType", "instead").check()
        expect(page.locator("#bindMethod")).to_have_value("ТСТ_ПриЗакрытииВместо")
        page.click("#wsApply")
        code = created("ТСТ_ПриЗакрытииВместо")
        fragment = code.split("Процедура ТСТ_ПриЗакрытииВместо(ЗавершениеРаботы)", 1)[1].split("КонецПроцедуры", 1)[0]
        assert not fragment.strip() and "Процедура ТСТ_ПриЗакрытииВместоНаСервереБезКонтекста()" in code
        select("ДанныеСписка")
        page.select_option("#event-OnGetDataAtServer", "edit")
        expect(page.locator('input[name="generation"]')).to_have_count(0)
        expect(choice("callType", "after")).to_be_checked()
        page.click("#wsApply")
        assert "&НаСервереБезКонтекста" in created("ТСТ_ДанныеСпискаПриПолученииДанныхНаСервереПосле")
        select("СвоёПоле")
        page.select_option("#event-OnChange", "edit")
        expect(choice("generation", "client")).to_be_checked()
        expect(page.locator('input[name="callType"]')).to_have_count(0)
        page.click("#wsCancel")
        select(control)
        page.select_option("#event-OnChange", "edit")
        expect(choice("callType", "after")).to_be_checked()
        page.click("#wsApply")
        created("ТСТ_" + control + "ПриИзмененииПосле")
        page.reload()
        expect(page.locator(".projectRow")).to_have_count(2)
        open_form(borrowed)
        expect(page.locator("#event-OnOpen option:checked")).to_contain_text("ТСТ_ПриОткрытииПеред")
        select(control)
        expect(page.locator("#event-OnChange option:checked")).to_contain_text("ТСТ_" + control + "ПриИзмененииПосле")
        open_form("@" + extension + "/" + own + ".xml")
        page.select_option("#event-OnOpen", "edit")
        expect(choice("generation", "client")).to_be_checked()
        expect(page.locator('input[name="callType"]')).to_have_count(0)
        page.click("#wsCancel")
        page.select_option("#event-OnCreateAtServer", "edit")
        created("ПриСозданииНаСервере")
        assert saved == [(base / path).read_bytes() for path in (body, module)]
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        exercise(Path(temp))
    print("OK: event generation, navigation, reused handlers, call types and extension controls")
