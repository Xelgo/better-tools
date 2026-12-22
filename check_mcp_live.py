"""Live desktop projections after stdio writes, on an isolated Designer copy."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from check_metadata_scenarios import APP, MCP, reader, sync_playwright, expect

def form_actions(page, client, form):
    # Exercise the dialogs and forward their binding requests to the stdio tools.
    def via_mcp(route):
        body=route.request.post_data_json
        binding=body["bindCommand"]
        tool="bind_form_event" if "event" in binding else "bind_form_command"
        client.call(tool,formPath=form,revision=body["revision"],**binding)
        result=page.request.get(route.request.url.replace("/save","/document"),params={"path":body["path"]})
        route.fulfill(response=result)
    page.route("**/api/save",via_mcp)
    def apply():
        page.click("#wsApply")
        expect(page.locator("#wsApply")).not_to_be_visible()
    def generated(handler):
        page.wait_for_function("h=>active.mode==='bsl' && active.ready && editor.getModel()?.getLineContent(editor.getPosition().lineNumber).includes(h+'(')", arg=handler)
        page.click("#formDesign")
    try:
        page.click("#formEvents")
        page.select_option("#bindEvent","OnCreateAtServer")
        expect(page.locator("#bindMethod")).to_have_value("ПриСозданииНаСервере")
        apply()
        generated("ПриСозданииНаСервере")
        page.click('#dataTabs [data-pane="Команды"]')
        page.get_by_role("button",name="Создать команду",exact=True).click()
        page.fill("#bindName","Проба")
        expect(page.locator("#bindMethod")).to_have_value("Проба")
        expect(page.locator('input[name="generation"][value="client"]')).to_be_checked()
        apply()
        generated("Проба")
        item=page.locator('#formData [data-field]').filter(has_text="Проба")
        expect(item).to_be_visible()
        item.drag_to(page.locator('#preview [data-control][title^="Код"]').first)
        expect(page.locator("#bindButton")).to_have_value("КнопкаПроба")
        apply()
        expect(page.locator("#preview")).to_contain_text("Проба")
        page.click("#bindCommand")
        expect(page.locator("#bindName")).to_have_value("Проба")
        page.fill("#bindMethod","ДругоеДействие")
        expect(page.locator('#wsDialog input[name="callType"]')).to_have_count(0)
        page.locator('#wsDialog input[name="generation"][value="server"]').check()
        apply()
        generated("ДругоеДействие")
        item.click()
        page.get_by_role("button",name="Разместить на форме",exact=True).click()
        expect(page.locator("#bindButton")).to_have_value("КнопкаПроба2")
        page.click("#wsCancel")
        page.click('#formData [data-handler="ДругоеДействие"]')
        page.wait_for_function("active.mode==='bsl' && editor.getValue().includes('Процедура ДругоеДействие(Команда)')")
        assert page.evaluate("editor.getValue().includes('ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)')")
        assert page.evaluate("editor.getValue().includes('ДругоеДействиеНаСервере();')")
        page.wait_for_function("editor.getModel().getLineContent(editor.getPosition().lineNumber).includes('ДругоеДействие')")
        page.click("#formDesign")
        for selector in ("#outline [data-ref][draggable=true]","#preview [data-control][draggable=true]"):
            nodes=page.locator(selector)
            expect(nodes).to_have_count(3)
            ids=lambda:nodes.evaluate_all("els=>els.map(el=>el.title)")
            before=ids()
            nodes.last.drag_to(nodes.first,target_position={"x":7,"y":3})
            assert ids()==[before[2],before[0],before[1]],(ids(),before)
            page.evaluate("historyStep(false)")
            assert ids()==before
            page.evaluate("historyStep(true)")
            assert ids()==[before[2],before[0],before[1]]
            page.evaluate("historyStep(false)")
        assert not page.evaluate("active.dirty")
        controls=page.locator("#outline [data-ref][draggable=true]")
        controls.first.click()
        controls.last.click(modifiers=["Control"])
        before=controls.evaluate_all("els=>els.map(el=>el.title)")
        controls.last.drag_to(controls.nth(1),target_position={"x":7,"y":3})
        assert controls.evaluate_all("els=>els.map(el=>el.title)")==[before[0],before[2],before[1]]
        expect(page.locator("#preview .controlSelected")).to_have_count(2)
        page.evaluate("historyStep(false)")
        expect(page.locator("#preview .controlSelected")).to_have_count(2)
        controls.first.click()
        controls.last.click(modifiers=["Shift"])
        expect(page.locator("#subject")).to_contain_text("Общие свойства · 3")
        expect(page.locator("#preview .controlSelected")).to_have_count(3)
        enabled=page.locator('#palette [data-key="Enabled"] input')
        expect(enabled).to_be_checked()
        enabled.click()
        assert page.evaluate("Object.keys(active.changes).length===3")
        page.evaluate("historyStep(false)")
        expect(enabled).to_be_checked()
        page.evaluate("historyStep(true)")
        expect(enabled).not_to_be_checked()
        page.evaluate("historyStep(false)")
        controls.first.click()
        enabled.click()
        rendered=page.locator("#preview [data-control][draggable=true]")
        rendered.last.click(modifiers=["Control"])
        expect(page.locator("#subject")).to_contain_text("Общие свойства · 2")
        assert enabled.evaluate("el=>el.indeterminate")
        enabled.click()
        assert not page.evaluate("active.dirty")
        page.evaluate("historyStep(false)")
        assert enabled.evaluate("el=>el.indeterminate")
        page.evaluate("historyStep(false)")
        assert not page.evaluate("active.dirty")
        print("Selection via Shift and Ctrl, mixed properties, group undo/redo OK")
        print("Command creation, drag to preview, handler, events and reorder undo/redo OK")
    finally:
        page.unroute("**/api/save",via_mcp)


def exercise(page, client, root):
    search = page.locator("#filter")
    tree = page.locator("#tree")
    name = "ММ_ПроверкаНавигатора"
    fqn = "Catalog." + name
    search.fill("ПроверкаНавигатора")
    expect(tree).to_contain_text("Объекты не найдены")
    client.call("create_metadata", fqn=fqn)
    row = tree.locator(".row .label").filter(has_text=name)
    expect(row).to_have_count(1,timeout=6500)
    row.click()
    def tab(label):
        page.locator("#objectTabs").get_by_text(label,exact=True).click()

    tab("Данные")
    client.call("create_metadata",fqn=fqn+".Attribute.ПослеОткрытия")
    expect(page.locator("#outline")).to_contain_text("ПослеОткрытия",timeout=6000)
    page.evaluate("() => metadataTools.add(active, 'Form')")
    expect(page.locator("#metadataFields")).to_contain_text("ПослеОткрытия")
    page.locator("#metadataCancel").click()
    form = fqn + ".Form.ПроверкаСостава"
    client.call("create_metadata", fqn=form, formType="OBJECT", formFields=["Код"])
    page.wait_for_function("""() => walkTree(active.n.children, n => n.label === 'ПроверкаСостава') != null""",timeout=6500)
    page.evaluate("""() => choose(walkTree(active.n.children, n => n.label === 'ПроверкаСостава'))""")
    expect(page.locator("#placeFormFields")).to_be_visible()
    page.click("#placeFormFields")
    expect(page.locator("#additionalFields")).to_contain_text("ПослеОткрытия")
    expect(page.locator("#additionalFields")).not_to_contain_text("Код")
    page.click("#wsCancel")
    client.call("add_form_fields",formPath=form,fields=["ПослеОткрытия"])
    expect(page.locator("#outline")).to_contain_text("ПослеОткрытия",timeout=6500)
    expect(page.locator("#preview")).to_contain_text("ПослеОткрытия")
    # The module is a separate file. Its revision must refresh the open form even with unchanged XML.
    module = root / "Catalogs" / name / "Forms/ПроверкаСостава/Ext/Form/Module.bsl"
    module.parent.mkdir(parents=True, exist_ok=True)
    original = module.read_bytes() if module.exists() else b""
    page.evaluate("window.firstBinding = active.doc.bindingInfo.moduleRevision")
    module.write_bytes(original + b"\n// external change\n")
    page.wait_for_function("active.doc.bindingInfo.moduleRevision !== firstBinding", timeout=6500)
    page.click("#formModule")
    page.wait_for_function("active.mode === 'bsl' && active.ready && editor.getValue().includes('external change')")
    module.write_bytes(original + b"\n// updated on disk\n")
    page.wait_for_function("editor.getValue().includes('updated on disk') && !active.dirty", timeout=6500)
    page.click("#formDesign")
    page.wait_for_function("active.doc.bindingInfo.moduleRevision === active.moduleTab.revision")
    form_actions(page,client,form)
    layout = module.parent.with_suffix(".xml")
    raw = layout.read_bytes()
    edited = raw.replace(">Проба<".encode(), ">Изменено на диске<".encode())
    assert edited != raw
    layout.write_bytes(edited)
    expect(page.locator("#preview")).to_contain_text("Изменено на диске", timeout=10000)
    page.click("#formModule")
    page.wait_for_function("active.mode === 'bsl' && active.ready")
    page.evaluate("""() => editor.trigger('test','type',{text:'// draft'})""")
    draft = page.evaluate("editor.getValue()")
    module.write_bytes(module.read_bytes() + b"\n// concurrent write\n")
    page.wait_for_function("active.pendingMetadata && active.dirty")
    assert page.evaluate("editor.getValue()") == draft
    page.evaluate("() => editor.trigger('test','undo',{})")
    page.wait_for_function("!active.dirty && editor.getValue().includes('concurrent write')")
    print("Live external layout and module changes, draft protection OK")
    search.fill("СчетНаОплатуПокупателю")
    tree.locator(".row:has(.Document)").get_by_text("СчетНаОплатуПокупателю",exact=True).first.click()
    expect(page.locator("#objectPage")).to_contain_text("Нумерация")
    tab("Модуль объекта")
    page.wait_for_function("active?.mode==='bsl' && active.ready && editor.getModel()===active.model")
    page.evaluate("""() => {
      editor.focus()
      editor.setPosition({lineNumber:1,column:1})
      editor.trigger('test','type',{text:'ЭтотОбъект.ПолеВРаб\\n'})
      editor.setPosition({lineNumber:1,column:'ЭтотОбъект.ПолеВРаб'.length+1})
      window.originalModel=editor.getModel()
    }""")
    page.keyboard.press("Escape")
    address="Document.СчетНаОплатуПокупателю.Attribute.ПолеВРабочемМодуле"
    client.call("create_metadata",fqn=address)
    page.wait_for_function("""() => active.n.parent.children.some(g =>
       g.children?.some(n=>n.label==='ПолеВРабочемМодуле'))""",timeout=6000)
    page.click("#reload")
    expect(page.locator("#status")).to_contain_text("Навигатор обновлён",timeout=8000)
    assert page.evaluate("""() => active.dirty && editor.getModel()===originalModel &&
        editor.getPosition().column==='ЭтотОбъект.ПолеВРаб'.length+1 && originalModel.getValue().startsWith('ЭтотОбъект.')""")
    page.evaluate("""() => { editor.focus();editor.trigger('test','editor.action.triggerSuggest',{}) }""")
    expect(page.locator(".suggest-widget.visible .monaco-list-row").filter(has_text="ПолеВРабочемМодуле").first).to_be_visible()
    page.keyboard.press("Escape")
    tab("Данные")
    expect(page.locator("#outline")).to_contain_text("ПолеВРабочемМодуле")
    tab("Основные")
    comment = page.locator('#objectPage [data-key="Comment"] textarea')
    comment.fill("Несохранённый текст")
    client.call("create_metadata",fqn="Document.СчетНаОплатуПокупателю.Attribute.НовоеПоле")
    page.wait_for_function("""() => active.n.children.some(g =>
        g.children?.some(n=>n.label==='НовоеПоле'))""",timeout=6000)
    expect(comment).to_have_value("Несохранённый текст")
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("изменён")
    tab("Модуль объекта")
    page.evaluate("() => editor.focus()")
    page.keyboard.press("Control+z")
    assert page.evaluate("() => editor.getModel()===originalModel && !originalModel.getValue().startsWith('ЭтотОбъект.')")


if __name__=="__main__":
    os.environ["ONEC_NO_LSP"]="1"
    with tempfile.TemporaryDirectory(prefix="bt-live-") as tmp:
        src=Path("E:/ForZCode/cf")
        root=Path(tmp)/"src"
        for rel in ("Configuration.xml","Documents/СчетНаОплатуПокупателю.xml","Documents/СчетНаОплатуПокупателю/Ext/ObjectModule.bsl"):
            (root/rel).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(src/rel,root/rel)
        with reader(root) as url, sync_playwright() as pw, subprocess.Popen(
            ["node",APP/"mcp.mjs",url],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding="utf8"
        ) as proc:
            try:
                client=MCP(proc)
                browser=pw.chromium.launch(channel="msedge")
                page=browser.new_page(viewport={"width":1570,"height":940})
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.set_default_timeout(10000)
                exercise(page,client,root)
                assert not errors,errors
                print("Live MCP search, object, BSL completion, drafts and manual refresh OK")
            finally:
                proc.terminate()

