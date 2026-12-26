"""File-only Better Tools scenarios for module tabs, events, and live geometry."""
import os
from pathlib import Path
from check_forms import project, name as generated_name
from clean_dump import launch
import subprocess
import tempfile
from check_metadata_scenarios import reader, MCP, APP, sync_playwright, expect


def capture(page,name):
    if os.getenv("BT_UI_SHOTS"):
        page.screenshot(path=f".tools/bt-{name}.png")


def geometry(page):
    page.locator("#outline [data-ref]").get_by_text("КнопкаПроба", exact=True).first.click()
    if not page.locator("#palette").is_visible():
        page.dispatch_event("#panelToggle", "click")
    button=page.locator('#preview .cmd[data-control][title="КнопкаПроба"]').first
    expect(button).to_be_visible()
    def size(key,num):
        field=page.locator(f'#palette [data-key="{key}"] input')
        field.fill(str(num))
        page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        box=button.bounding_box()
        return round(box["width"]),round(box["height"])
    wide=size("Width",20)
    narrow=size("Width",10)
    cap=size("MaxWidth",5)
    minimum=size("MinWidth",1)
    high=size("Height",2)
    capture(page,"dimensions")
    larger=size("MinWidth",15)
    # MinWidth has no effect, MaxWidth only together with AutoMaxWidth=false.
    assert wide[0]>narrow[0]==cap[0]==minimum[0]==larger[0] and high[1]>cap[1],(wide,narrow,cap,high,larger)
    for _ in range(6): page.evaluate("historyStep(false)")
    assert not page.evaluate("active.dirty")
    print("Geometry",wide,narrow,cap,minimum,high,larger,flush=True)


def modules(page,client):
    def tab(label):
        page.locator("#objectTabs").get_by_text(label,exact=True).click()
        expect(page.locator("#objectTabs [aria-selected=true]")).to_have_text(label)
        expect(page.locator("#tabs .tab.active")).to_have_text(name)
        expect(page.locator("#tabs .tab")).to_have_count(count)
        expect(page.locator("#tree .selected .label")).to_have_text(name)
        page.wait_for_function("active?.mode==='bsl' && active.ready && editor.getModel()===active.model")
        page.evaluate("editor.focus()")

    def shortcut(name,args,menu=False):
        if menu:
            page.locator("#editor .view-lines").first.click(button="right",position={"x":25,"y":10})
            # Monaco ignores the mouse-up that opened the context menu.
            page.locator(".monaco-menu").first.wait_for()
            page.wait_for_timeout(300)
            page.locator(".monaco-menu").get_by_text("Добавить обработчик события",exact=True).first.click()
        else:
            page.keyboard.press("ControlOrMeta+Alt+e")
        expect(page.locator("#moduleEventSearch")).to_be_visible()
        page.fill("#moduleEventSearch",name)
        expect(page.locator("#eventSignature")).to_have_text(f"Процедура {name}({args})")
        if menu: capture(page,"manager-event")
        page.click("#wsApply")
        expect(page.locator("#wsApply")).not_to_be_visible()
        assert page.evaluate("name=>active.dirty && editor.getValue().includes('Процедура '+name)",name)
        page.evaluate("editor.focus()")
        page.keyboard.press("ControlOrMeta+Alt+e")
        page.fill("#moduleEventSearch",name)
        expect(page.locator("#wsApply")).to_have_text("Перейти")
        page.click("#wsApply")
        page.wait_for_function("n=>editor.getModel().getLineContent(editor.getPosition().lineNumber).includes(n)",arg=name)
        page.evaluate("historyStep(false)")
        assert not page.evaluate("active.dirty")
    for kind,folder,args in [("Catalog","Catalogs","Отказ"),("Document","Documents","Отказ, РежимЗаписи, РежимПроведения")]:
        name="ММ_Модули"+kind
        client.call("create_metadata",fqn=kind+"."+name)
        files=client.call("list_modules",nameFilter=name)["objects"]
        assert len(files)==2 and all(f"{folder}/{name}/Ext/{part}Module.bsl" in files for part in ("Manager","Object")),files
        page.fill("#filter",name)
        page.locator("#tree .label").filter(has_text=name).first.click()
        expect(page.locator("#objectTabs [aria-selected=true]")).to_have_text("Основные")
        expect(page.locator("#tabs .tab.active")).to_have_text(name)
        count=page.locator("#tabs .tab").count()
        for label in ("Модуль объекта","Модуль менеджера"):
            expect(page.locator("#tree").get_by_text(label,exact=True)).to_have_count(0)
            expect(page.locator("#objectTabs").get_by_text(label,exact=True)).to_be_in_viewport(ratio=1)
        if kind=="Catalog":
            held=[]
            page.route("**/api/document?*ObjectModule.bsl",lambda route:held.append(route),times=1)
            page.locator("#objectTabs").get_by_text("Модуль объекта",exact=True).click()
            expect(page.locator("#objectTabs [aria-selected=true]")).to_have_text("Модуль объекта")
            tab("Модуль менеджера")
            held[0].continue_()
            page.wait_for_function("tabs.some(t=>t.objectTab===active.objectTab && t!==active && t.ready)")
            expect(page.locator("#objectTabs [aria-selected=true]")).to_have_text("Модуль менеджера")
            assert page.evaluate("editor.getModel()===active.model && active.path.endsWith('/ManagerModule.bsl')")
        tab("Модуль объекта")
        shortcut("ПередЗаписью",args)
        tab("Модуль менеджера")
        shortcut("ОбработкаПолученияПредставления","Данные, Представление, СтандартнаяОбработка",True)
        page.keyboard.insert_text("// менеджер")
        tab("Модуль объекта")
        page.keyboard.insert_text("// объект")
        expect(page.locator("#objectTabs .changed")).to_have_count(2)
        page.keyboard.press("ControlOrMeta+s")
        expect(page.locator("#objectTabs .changed")).to_have_text(["Модуль менеджера"])
        expect(page.locator("#tabs .active.dirty")).to_have_text(name)
        page.select_option("#objectSections",label="Основные")
        page.keyboard.press("ControlOrMeta+w")
        page.click("dialog.question button:not(.yes)")
        expect(page.locator("#tabs .active.dirty")).to_have_text(name)
        tab("Модуль менеджера")
        assert page.evaluate("editor.getValue()")=="// менеджер"
        page.keyboard.press("ControlOrMeta+w")
        page.click("dialog.question .yes")
        expect(page.locator("#tabs .tab")).to_have_count(count-1)
        page.keyboard.press("ControlOrMeta+Shift+t")
        expect(page.locator("#objectTabs [aria-selected=true]")).to_have_text("Модуль менеджера")
        expect(page.locator("#tabs .active.dirty")).to_have_count(0)
        assert page.evaluate("editor.getValue()")==""
        tab("Модуль объекта")
        assert page.evaluate("editor.getValue()")=="// объект"
        print(kind,"both tabs, Ctrl+Alt+E, context menu, existing procedure, undo OK",flush=True)


def sync_draft(page,client,fqn):
    page.evaluate("window.testForm=active; window.testOwner=tabs.find(t=>t.n===active.n.parent.parent && t.mode==='object'); activate(testOwner)")
    page.wait_for_function("active===testOwner && active.ready")
    page.evaluate("metadataTools.add(active,'Attribute')")
    page.fill("#metadataName","Реквизит1")
    page.click("#metadataDone")
    expect(page.locator("#metadataDialog")).not_to_be_visible()
    row=page.locator("#tree .label",has_text="Реквизит1")
    expect(row).to_be_visible()
    capture(page,"draft-tree")
    page.evaluate("activate(testForm)")
    page.wait_for_function("active===testForm && active.ready")
    page.click('#formData [data-expand][aria-expanded="false"]')
    attr=page.locator("#formData").get_by_text("Реквизит1",exact=True)
    expect(attr).to_be_visible()
    capture(page,"draft-owner")
    attr.drag_to(page.locator("#outline [data-ref]").get_by_text("Код",exact=True).first,target_position={"x":3,"y":2})
    page.wait_for_function("active.structure?.formSteps?.length===1")
    assert page.evaluate("active.doc.layout.children[0].data")== "Объект.Реквизит1"
    page.keyboard.press("ControlOrMeta+z")
    assert not page.evaluate("active.dirty")
    for redo in [False,True,False]:
        page.evaluate("async redo=>{await activate(testOwner); historyStep(redo); await activate(testForm)}",redo)
        expect(attr).to_have_count(int(redo))
        expect(row).to_have_count(int(redo))
    page.evaluate("async()=>{await activate(testOwner); historyStep(true); await activate(testForm)}")
    expect(attr).to_be_visible()
    page.evaluate("closeOwners([testOwner],testForm)")
    expect(attr).to_have_count(0)
    expect(row).to_have_count(0)
    page.locator('#outline [data-ref]').get_by_text("КнопкаПроба",exact=True).first.click()
    page.locator('#palette [data-key="Width"] input').fill("17")
    page.wait_for_function("active.dirty")
    client.call("create_metadata",fqn=fqn+".Attribute.Реквизит1")
    expect(attr).to_be_visible(timeout=8000)
    expect(page.locator('#palette [data-key="Width"] input')).to_have_value("17")
    page.evaluate("historyStep(false)")
    assert not page.evaluate("active.dirty")
    print("Live tree, form owner, undo, redo, discard, MCP sync with dirty form OK",flush=True)


def remove_control(page,client,form):
    item=page.locator("#outline [data-ref]").get_by_text("ПолеПроба",exact=True)
    code=page.locator("#outline [data-ref]").get_by_text("Код",exact=True)
    code.first.click()
    item.first.click(modifiers=["ControlOrMeta"])
    page.click("#removeFormElement")
    expect(code).to_have_count(0)
    expect(item).to_have_count(0)
    page.keyboard.press("ControlOrMeta+z")
    expect(code.first).to_be_visible()
    expect(item.first).to_be_visible()
    page.keyboard.press("ControlOrMeta+y")
    expect(code).to_have_count(0)
    page.keyboard.press("ControlOrMeta+z")
    item.first.click()
    item.first.click(button="right")
    ref=page.evaluate("active.ref")
    control=page.locator('#preview [data-control="'+ref+'"]')
    expect(control.first).to_be_visible()
    capture(page,"remove-field")
    page.click("#context button:has-text('Удалить с формы')")
    expect(item).to_have_count(0)
    expect(control).to_have_count(0)
    page.keyboard.press("ControlOrMeta+z")
    expect(item.first).to_be_visible()
    item.first.click()
    page.keyboard.press("Delete")
    expect(item).to_have_count(0)
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    snap=client.call("get_form_layout_snapshot",formPath=form)
    assert "ПолеПроба" not in [n["name"] for n in snap["children"]]
    assert "НаименованиеПриИзменении" in snap["handlers"]
    expect(page.locator("#formData").get_by_text("ПолеПроба",exact=True)).to_be_visible()
    client.call("remove_form_elements",error=True,formPath=form,refs=["0"],revision=snap["revision"])
    client.call("remove_form_elements",error=True,formPath=form,refs=[snap["children"][0]["ref"]],revision="stale")
    assert client.call("get_form_layout_snapshot",formPath=form)["revision"]==snap["revision"]
    print("Remove via context menu and keyboard, undo, save via MCP, original attribute intact OK",flush=True)


def add_control(page,client,form):
    page.click("#addFormElement")
    page.click("#elementByPath")
    page.fill("#newDataPath","Объект.НетТакого")
    page.click("#wsApply")
    expect(page.locator("#wsError")).to_contain_text("Путь к данным")
    page.fill("#newDataPath","Реквизит1")
    page.locator("#newPathOptions option").filter(has_text="Объект.Реквизит1").click()
    expect(page.locator("#newDataPath")).to_have_value("Объект.Реквизит1")
    expect(page.locator("#wsError")).to_be_empty()
    page.fill("#newElementName","МойРеквизит")
    page.fill("#newElementTitle","Новый реквизит")
    page.select_option("#newElementKind","LabelField")
    capture(page,"add-dialog")
    page.click("#wsApply")
    el=page.locator("#outline [data-ref]").get_by_text("МойРеквизит",exact=True)
    expect(el.first).to_be_visible()
    page.keyboard.press("ControlOrMeta+z")
    expect(el).to_have_count(0)
    page.keyboard.press("ControlOrMeta+y")
    expect(el.first).to_be_visible()
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    snap=client.call("get_form_layout_snapshot",formPath=form)
    node=next(n for n in snap["children"] if n["name"]=="МойРеквизит")
    assert node["kind"]=="LabelField" and node["data"]=="Объект.Реквизит1"
    assert node["title"]=="Новый реквизит"
    client.call("add_form_element",error=True,formPath=form,dataPath="Объект.НетТакого",revision=snap["revision"])
    client.call("add_form_element",error=True,formPath=form,name="МойРеквизит",dataPath=node["data"],revision=snap["revision"])
    page.locator("#formData").get_by_text("ПолеПроба",exact=True).drag_to(page.locator("#preview"),target_position={"x":9,"y":9})
    page.wait_for_function("active.structure?.formSteps?.length===1")
    assert page.evaluate("formProp(active,active.byId.get(active.ref),'DataPath')")=="Объект.ПолеПроба"
    capture(page,"drag-preview")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    page.keyboard.press("Insert")
    page.click("#elementByPath")
    expect(page.locator("#newDataPath")).to_be_visible()
    page.click("#chooseDataPath")
    expect(page.locator("#newPathOptions")).to_be_visible()
    capture(page,"data-paths")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    print("Form element dialog, path validation, drag to outline/preview, undo, redo and MCP save OK",flush=True)


def palette(page,client,data):
    fqn="Catalog.ММ_Палитра"
    form=fqn+".Form."+generated_name()
    client.call("create_metadata",fqn=fqn)
    client.call("create_metadata",fqn=fqn+".Attribute.ПолеПроба")
    client.call("create_metadata",fqn=form,formFields=["Код","Наименование","ПолеПроба"])
    state=client.call("get_form_layout_snapshot",formPath=form)
    client.call("bind_form_command",formPath=form,button="КнопкаПроба",command="Проба",handler="Проба",
                revision=state["revision"],moduleRevision=state["moduleRevision"],createHandler=True)
    page.fill("#filter","ММ_Палитра")
    page.locator("#tree .label").filter(has_text="ММ_Палитра").first.click()
    page.wait_for_function("active?.mode==='object' && active.ready && active.n.label==='ММ_Палитра'")
    page.evaluate("choose(walkTree(active.n.children,n=>n.kind==='Form'))")
    page.wait_for_function("active?.mode==='form' && active.ready")
    if not page.locator("#palette").is_visible():page.dispatch_event("#panelToggle", "click")
    def field(key):
        return page.locator('#palette [data-key="'+key+'"]')
    expect(field("UseForFoldersAndItems")).to_have_count(1)
    expect(field("RepostOnWrite")).to_have_count(0)
    expect(field("OnOpen")).to_have_count(1)
    geometry(page)
    sync_draft(page,client,fqn)
    page.locator("#outline [data-ref]").get_by_text("Наименование",exact=True).first.click()
    expect(field("OnChange")).to_have_count(1)
    expect(field("OnOpen")).to_have_count(0)
    def submit(route):
        body=route.request.post_data_json
        if (body.get("structure") or {}).get("formSteps"):
            step,=body["structure"]["formSteps"]
            client.call("add_form_element",formPath=form,revision=body["revision"],**step["element"])
        elif body.get("removeFormItems"):
            client.call("remove_form_elements",formPath=form,refs=body["removeFormItems"],revision=body["revision"])
        else:
            client.call("bind_form_event",formPath=form,revision=body["revision"],**body["bindCommand"])
        doc=page.request.get(route.request.url.replace("/save","/document"),params={"path":body["path"]})
        route.fulfill(response=doc)
    page.route("**/api/save",submit)
    try:
        field("OnChange").locator("select").select_option("edit")
        expect(page.locator('input[name="generation"][value="client"]')).to_be_checked()
        expect(page.locator('input[name="callType"]')).to_have_count(0)
        page.click("#wsApply")
        page.wait_for_function("active.mode==='bsl' && active.ready && editor.getModel()?.getLineContent(editor.getPosition().lineNumber).includes('НаименованиеПриИзменении')")
        page.click("#formDesign")
        expect(field("OnChange").locator(".openEvent")).to_be_visible()
        field("OnChange").locator(".openEvent").click()
        page.wait_for_function("active.mode==='bsl' && editor.getValue().includes('НаименованиеПриИзменении(Элемент)')")
        page.click("#formDesign")
        field("OnChange").locator("select").select_option("remove")
        page.click("#wsApply")
        expect(field("OnChange").locator(".clearEvent")).to_be_disabled()
        expect(field("OnChange").locator(".openEvent")).to_have_attribute("title","Создать обработчик…")
        snap=client.call("get_form_layout_snapshot",formPath=form)
        assert "НаименованиеПриИзменении" in snap["handlers"]
        remove_control(page,client,form)
        add_control(page,client,form)
    finally:page.unroute("**/api/save",submit)
    print("Input event assigned, opened and unbound without deleting code OK",flush=True)
    page.evaluate("p=>window.openReference(p)", data["path"] + ".xml")
    page.wait_for_function("p=>active?.mode==='form' && active.ready && active.n.path===p", arg=data["path"]+".xml")
    page.evaluate("selectItem(active,'0')")
    expect(field("AutoTime")).to_have_count(1)
    expect(field("RepostOnWrite")).to_have_count(1)
    expect(field("UseForFoldersAndItems")).to_have_count(0)
    page.evaluate("selectItem(active,active.doc.nodes.find(n=>n.kind==='Table').id)")
    expect(field("BeforeDeleteRow")).to_have_count(1)
    field("OnActivateRow").scroll_into_view_if_needed()
    capture(page,"table-events")
    expect(field("OnActivateRow")).to_have_count(1)
    print("Document and table event palette OK",flush=True)
    page.fill("#dataFilter", data["table"])
    table_path = data["main"] + "." + data["table"]
    goods=page.locator(f'#formData [data-form-path="{table_path}"] [data-field]').first
    expect(goods).to_be_visible()
    page.evaluate("selectItem(active,'0')")
    field("Width").locator("input").fill("87")
    page.wait_for_function("active.dirty")
    goods.drag_to(page.locator('#outline [data-ref="0"]').first)
    page.wait_for_function("active.structure?.formSteps?.length===1")
    table = page.evaluate("active.doc.layout.children.at(-1)")
    assert table["kind"] == "Table" and table["data"] == table_path
    assert [n["data"] for n in table["children"]] == [table_path+"."+c for c in data["columns"]]
    assert page.evaluate('formProp(active,active.byId.get("0"),"Width")') == "87"
    attr_path = data["main"] + "." + data["attr"]
    org=page.locator(f'#formData [data-form-path="{attr_path}"] [data-field]').first
    page.fill("#dataFilter",data["attr"])
    org.drag_to(page.locator('#outline [data-ref="0"]').first)
    page.wait_for_function("active.structure?.formSteps?.length===2")
    assert page.evaluate("active.doc.layout.children.at(-1).data")== attr_path
    page.keyboard.press("ControlOrMeta+z")
    page.keyboard.press("ControlOrMeta+z")
    expect(field("Width").locator("input")).to_have_value("87")
    page.keyboard.press("ControlOrMeta+z")
    assert not page.evaluate("active.dirty")
    print("Document table drag with generated columns and existing changes survives undo OK",flush=True)


if __name__=="__main__":
    os.environ["ONEC_NO_LSP"]="1"
    with tempfile.TemporaryDirectory(prefix="bt-events-") as tmp:
        root=Path(tmp)/"src"
        data = project(root)
        with reader(root) as url,sync_playwright() as pw,subprocess.Popen(
            ["node",APP/"mcp.mjs",url],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding="utf8"
        ) as proc:
            try:
                client=MCP(proc)
                browser=launch(pw)
                page=browser.new_page(viewport={"width":1710,"height":1020})
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.set_default_timeout(8500)
                page.goto(url)
                page.wait_for_selector("#tree .row")
                modules(page,client)
                palette(page,client,data)
                assert not errors,errors
                print("Editor file-only scenarios passed")
            finally:proc.terminate()
