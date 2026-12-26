"""Check extension form panes, source status and refresh on disposable files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch


def exercise(folder):
    base, target = folder / "base", folder / "ext"
    data = project(base)
    path = data["path"] + ".xml"
    layout = data["path"] + "/Ext/Form.xml"
    obj = f'Documents/{data["doc"]}.xml'
    write(base, path, descriptor("Form", data["form"], properties="<FormType>Managed</FormType>"))
    write(target, "Configuration.xml", descriptor("Configuration", name(), properties=
          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    def modify(folder, rel, old, new):
        before = (folder / rel).read_text(encoding="utf-8-sig")
        assert old in before
        write(folder, rel, before.replace(old, new, 1))
    modify(base, obj, "xs:string", "cfg:DocumentRef." + data["doc"])
    own, group, added, custom = name(), name(), name(), name()
    errors = []
    with reader(base) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1600, "height": 920})
        page.set_default_timeout(8000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def post(**body):
            revision = page.request.get(url + "/api/workspace").json()["revision"]
            response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
                                         data=dict(revision=revision, **body))
            assert response.ok, response.text()
            return response.json()

        ext = post(op="project", kind="extension", path=str(target), owner="main")["projects"][-1]["id"]
        post(op="borrow", id=ext, path=path, kind="Form", name=data["form"])
        post(op="borrow", id=ext, path=obj, kind="Attribute", name=data["attr"], ref="0.0.1.0")
        modify(target, obj, "</ChildObjects>", f'<Attribute uuid="{uuid4()}"><InternalInfo/><Properties>'
               f'<Name>{own}</Name><Type><v8:Type>xs:string</v8:Type></Type></Properties></Attribute></ChildObjects>')
        modify(target, layout, "<InputField ", f'<UsualGroup id="10012" name="{group}"><ChildItems/>'
               '</UsualGroup><InputField ')
        modify(target, layout, "<Attributes/>", f'<Attributes><Attribute id="10011" name="{added}"><Type>'
               '<v8:Type>xs:boolean</v8:Type></Type></Attribute></Attributes>')
        own_path = data["path"].rsplit("/", 1)[0] + "/" + custom
        modify(target, obj, "</ChildObjects>", f"<Form>{custom}</Form></ChildObjects>")
        write(target, own_path + ".xml", descriptor("Form", custom, properties="<FormType>Managed</FormType>"))
        write(target, own_path + "/Ext/Form.xml", (base / layout).read_text(encoding="utf-8-sig"))
        page.goto(url)
        expect(page.locator(".projectRow")).to_have_count(2)
        toggle = page.locator("#changedFormOnly")
        refresh = page.locator("#refreshExtensionForm")
        status = page.locator("#extensionFormStatus")
        preview = page.locator("#preview")
        right = page.locator("#formData")
        left = page.locator("#outline")

        def open_form(prefix, descriptor_path=path):
            page.evaluate("path => window.openReference(path)", prefix + descriptor_path)
            page.wait_for_function("active?.ready && active.mode==='form'")

        def row(key):
            return right.locator(".dataRow").filter(has=page.get_by_text(key, exact=True))

        open_form("")
        expect(toggle).to_be_hidden()
        expect(refresh).to_be_hidden()
        expect(status).to_be_hidden()
        expect(left.locator(".baseFormMark")).to_have_count(0)
        expect(preview.locator(".commandbar").first).to_contain_text("Провести и закрыть")
        expect(preview.locator(".openRef").first).to_be_visible()
        commandbar = preview.locator(".commandbar").first.inner_text()
        # A group can be wider than the available space even when several actions fit.
        result = page.evaluate("""() => {
          const test = document.createElement("div");
          test.className = "paper";
          test.innerHTML = '<div class="commandbar autoFormBar" style="width:440px">' +
            '<div class="cmd primary">Записать</div><div class="buttonGroup" data-control="5">' +
            [1,2,3,4].map(id => '<div class="cmd" style="width:126px;flex:none" data-control="'+id+'">'+id+'</div>').join("") +
            '</div><div class="moreCommands" style="width:60px"><div class="preview-options"></div></div></div>';
          document.body.append(test);
          formSizing.fitCommands(test,"Справка",true);
          const groups = [".buttonGroup",".preview-options"].map(selector => test.querySelector(selector).textContent);
          test.remove();
          return groups;
        }""")
        assert result == ["12", "34"], result
        open_form("@" + ext + "/", own_path + ".xml")
        expect(toggle).to_be_hidden()
        expect(refresh).to_be_hidden()
        expect(status).to_be_hidden()
        expect(page.locator("#work .baseFormMark")).to_have_count(0)
        open_form("@" + ext + "/")
        expect(status).to_contain_text("Основа актуальна")
        expect(toggle).to_be_visible()
        expect(refresh).to_be_disabled()
        expect(left.locator(".elementLine").filter(has_text=group).locator(".baseFormMark")).to_have_count(0)
        expect(left.locator(".elementLine .baseFormMark").first).to_be_visible()
        expect(row(added).locator(".baseFormMark")).to_have_count(0)
        expect(row(data["main"]).locator(".baseFormMark")).to_have_count(1)
        row(data["main"]).locator("[data-expand]").click()
        for key in ("Дата", "Номер", data["attr"], data["table"]):
            expect(row(key)).to_have_count(1)
            expect(row(key).locator(".baseFormMark")).to_have_count(1)
        expect(row(own)).to_be_visible()
        expect(row(own).locator(".baseFormMark")).to_have_count(0)
        row(data["table"]).locator("[data-expand]").click()
        for col in data["columns"]:
            expect(row(col).locator(".baseFormMark")).to_have_count(1)
        row(data["columns"][0]).locator("[data-field]").click()
        expect(page.locator("#subject")).to_contain_text(data["columns"][0])
        expect(preview.locator(".commandbar").first).to_have_text(commandbar, use_inner_text=True)
        expect(preview.locator(".openRef").first).to_be_visible()
        before = preview.inner_text()
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "true")
        expect(left).to_contain_text(group)
        expect(row(own)).to_be_visible()
        expect(row(added)).to_be_visible()
        expect(row("Дата")).to_have_count(0)
        assert before == preview.inner_text()
        toggle.click()
        expect(row("Дата")).to_be_visible()
        fresh = name()
        modify(base, layout, "<ChildItems>", f'<ChildItems><Button name="{fresh}" id="991"/>')
        expect(status).to_contain_text("Основная форма изменилась")
        expect(refresh).to_be_enabled()
        page.locator("#outline .InputField").first.click()
        page.locator('#palette [data-key="Title"] textarea').fill("Мой заголовок")
        expect(refresh).to_be_disabled()
        toggle.click()
        expect(page.locator("#outline .InputField")).to_have_count(1)
        toggle.click()
        page.click("#undoDraft")
        expect(refresh).to_be_enabled()
        snapshot = (target / layout).read_bytes()
        refresh.click()
        page.click("#wsCancel")
        assert (target / layout).read_bytes() == snapshot
        refresh.click()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        expect(status).to_contain_text("Основа актуальна")
        expect(left).to_contain_text(fresh)
        expect(left).to_contain_text(group)
        expect(row(added)).to_be_visible()
        saved = (target / layout).read_bytes()
        write(base, path, descriptor("Form", data["form"], properties="<FormType>Managed</FormType>"))
        expect(status).to_contain_text("недоступна")
        expect(refresh).to_be_disabled()
        assert saved == (target / layout).read_bytes()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        exercise(Path(folder))
    print("Extension form fields, previews, provenance, filtering and refresh OK")
