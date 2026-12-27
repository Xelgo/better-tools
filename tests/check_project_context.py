"""Workspace → project menu → Monaco, native LSP and query designer on disposable exports."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from check_bsl_extension import setup, update_project
from check_forms import descriptor, expect, name, reader, sync_playwright, write
from project_setup import external_xml


def check_query_processing(page):
    code = "Процедура Пример()\n    \nКонецПроцедуры"
    page.evaluate("text => {editor.setValue(text); editor.setPosition({lineNumber:2,column:3}); editor.focus()}", code)
    page.keyboard.press("ControlOrMeta+Alt+q")
    option = page.get_by_role("checkbox", name="С обработкой результата")
    option.check()
    page.click("#queryExpand")
    text = page.locator("#queryText")
    text.fill("ВЫБРАТЬ &Дата КАК Период ПОМЕСТИТЬ Данные")
    page.click("#queryApply")
    expect(page.locator("#queryMessage")).to_contain_text("Последний запрос пакета должен возвращать выборку")
    assert page.evaluate("editor.getValue()") == code
    text.fill('ВЫБРАТЬ &Дата КАК Период ПОМЕСТИТЬ Данные;\n'
              '// &Комментарий\nВЫБРАТЬ &дата КАК Период, "&Строка" КАК Текст ИТОГИ ПО ОБЩИЕ')
    page.click("#queryApply")
    updated = page.evaluate("editor.getValue()")
    assert updated.count('УстановитьПараметр(') == 1 and 'УстановитьПараметр("Дата",' in updated
    assert '\n    Запрос = Новый Запрос;' in updated and '""&Строка""' in updated
    assert 'Запрос.Выполнить()' in updated and 'Выбрать(ОбходРезультатаЗапроса.ПоГруппировкам)' in updated
    assert '\n    Пока ' in updated and updated.endswith('\nКонецПроцедуры')
    page.evaluate("editor.trigger('test', 'undo', null)")
    assert page.evaluate("editor.getValue()") == code
    page.evaluate("editor.setPosition({lineNumber:2,column:5}); editor.focus()")
    page.keyboard.press("ControlOrMeta+Alt+q")
    expect(option).not_to_be_checked()
    page.click("#queryCancel")
    assert page.evaluate("editor.getValue()") == code
    page.evaluate("""() => {
        editor.setValue('Запрос.Текст = "ВЫБРАТЬ 1";');
        editor.setPosition({lineNumber:1,column:20});
        editor.focus();
    }""")
    page.keyboard.press("ControlOrMeta+Alt+q")
    expect(page.locator("#queryDialog")).to_be_visible()
    expect(page.locator("#queryProcessingOption")).to_be_hidden()
    page.click("#queryCancel")


def fixture(root):
    base, a, b = [root / part for part in ("Основа", "Первое", "Второе")]
    setup(base, a, False)
    table, module, method = name(), name(), name()
    write(b, "Configuration.xml", descriptor("Configuration", name(),
          f"<Catalog>{table}</Catalog><CommonModule>{module}</CommonModule><Catalog>ТоварыТеста</Catalog>",
          "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    for item in [table, "ТоварыТеста"]:
        write(b, f"Catalogs/{item}.xml", descriptor("Catalog", item))
    write(b, f"CommonModules/{module}.xml", descriptor("CommonModule", module,
          properties="<Server>true</Server><Global>false</Global><ClientManagedApplication>true</ClientManagedApplication>"))
    code = f"CommonModules/{module}/Ext/Module.bsl"
    write(b, code, f"Процедура {method}() Экспорт\nКонецПроцедуры\n")
    for kind in ["processor", "report"]:
        write(root, kind + ".xml", external_xml(kind, kind))
        write(root, kind + "/Ext/ObjectModule.bsl", "// " + kind)
    return base, a, b, table, module, method, code


def exercise(browser, root):
    base, a, b, table, module, method, code = fixture(root)
    page = browser.new_page(viewport={"width": 1480, "height": 920})
    errors = []
    page.on("pageerror", lambda error: errors.append(error.stack))
    page.set_default_timeout(15000)

    def project(label):
        # The navigator only mounts visible rows.
        page.evaluate("""label => {
            const node = projects.nodes.find(n => n.label === label);
            if (node) locate(node);
        }""", label)
        return page.locator(".projectRow").filter(has_text=label).first

    def configure(label, selected):
        project(label).click(button="right")
        expect(page.locator("#wsMenu")).not_to_contain_text("Консоль запросов")
        page.locator("#wsMenu").get_by_text("Настроить контекст…").click()
        boxes = page.locator("#wsFields input[type=checkbox]")
        expect(boxes).to_have_count(1 if label == a.name else 2)
        box = page.locator("#wsFields label").filter(has_text=b.name).locator("input")
        assert box.is_checked() != selected
        box.set_checked(selected)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).not_to_be_visible()

    def reload_sources():
        page.click("#reload")
        page.wait_for_function("!document.getElementById('reload').disabled")

    def open_module(path):
        page.evaluate("async path=>show(await resolveFileNode(path),'bsl')", path)
        page.wait_for_function("p=>active.path===p && active.ready", arg=path)

    def diagnostic(selected, current=method):
        draft = (f"Процедура Тест()\n    {module}.{current}();\n"
                 f"    Справочники.{table}.СоздатьЭлемент();\n    {module}.НетМетода();\nКонецПроцедуры")
        page.evaluate("s=>{if(editor.getModel().getValue(1)!==s)editor.setValue(s)}", draft)
        expect(page.locator("#bslStatus")).to_have_attribute("data-state", "ready", timeout=120000)
        reply = page.evaluate("""text=>bslContext.rpc({action:'diagnostic',path:active.path,text})""", draft)
        assert "items" in reply, reply
        lines = {d["range"]["start"]["line"] for d in reply["items"] if d["code"].startswith("Unresolved")}
        assert lines == ({3} if selected else {1, 2, 3}), reply
        page.wait_for_function("""expected=> {
            const markers=monaco.editor.getModelMarkers({resource:editor.getModel().uri});
            const lines=markers.filter(m=>String(m.code).startsWith("Unresolved")).map(m=>m.startLineNumber-1);
            return JSON.stringify([...new Set(lines)].sort())===JSON.stringify(expected)
        }""", arg=sorted(lines))
        assert page.evaluate("editor.getModel().getValue(1)") == draft

    def complete(prefix, choice, visible):
        page.evaluate("text=>{editor.setValue(text);editor.setPosition(editor.getModel().getPositionAt(text.length));editor.focus()}", prefix)
        labels = page.evaluate("""async ()=> (await bslContext.complete(editor.getModel(),editor.getPosition(),
            {},{isCancellationRequested:false})).suggestions.map(s=>s.label)""")
        assert labels.count(choice) == int(visible), (prefix, choice, labels[:20])
        native = page.evaluate("""async text=>{
            const response=await bslContext.rpc({action:'completion',path:active.path,text,line:0,character:text.length});
            return (response.result?.items || response.result || []).map(item=>item.label)
        }""", prefix)
        if not visible:
            assert choice not in native, native
        elif prefix == module + ".":
            assert choice in native, native
        if visible:
            page.keyboard.press("Control+Space")
            expect(page.locator(".suggest-widget.visible .monaco-list-row").filter(has_text=choice).first).to_be_visible()
            page.keyboard.press("Escape")

    def query(visible, label=None):
        if label:
            page.evaluate("label=>queryEditor.openProject(projects.nodes.find(n=>n.label===label))", label)
        else:
            page.evaluate("editor.setValue('');editor.focus()")
            page.keyboard.press("ControlOrMeta+Alt+q")
        expect(page.locator("#queryDialog")).to_be_visible()
        if visible:
            expect(page.locator("#querySourceFile")).to_contain_text("наличие таблиц в ИБ не проверено")
        page.fill("#querySearch", table)
        expect(page.locator("#queryCatalog button").filter(has_text=table)).to_have_count(int(visible))
        page.fill("#querySearch", "ТоварыТеста")
        expect(page.locator("#queryCatalog button").filter(has_text="ТоварыТеста")).to_have_count(1)
        page.click("#queryExpand")
        page.fill("#queryText", "ВЫБРАТЬ * ИЗ Справочник.")
        page.keyboard.press("Control+Space")
        expect(page.locator("#queryHints")).to_contain_text("ТоварыТеста")
        expect(page.locator("#queryHints").get_by_text(table, exact=True)).to_have_count(int(visible))
        page.keyboard.press("Escape")
        # Let the dialog release the previous project's sources before reopening.
        page.evaluate("""() => new Promise(resolve => {
            document.getElementById("queryDialog").addEventListener("close", () => resolve(true), {once:true});
            document.getElementById("queryCancel").click();
        })""")

    def verify(selected):
        diagnostic(selected)
        complete(module + ".", method, selected)
        complete("Справочники.", table, selected)
        query(selected)

    def connect(ws, owner="main"):
        aid = update_project(page, ws, a, kind="extension", owner=owner)
        bid = update_project(page, ws, b, kind="extension", owner=owner)
        eid = update_project(page, ws, root / "processor.xml", kind="external", owner=owner)
        return (f"@{aid}/CommonModules/Проверка/Ext/Module.bsl", f"@{eid}/processor/Ext/ObjectModule.bsl", bid)

    workspace = root / "ОтдельнаяОбласть"
    workspace.mkdir()
    with reader(workspace) as url:
        owner = update_project(page, url, base, kind="configuration")
        path, external, bid = connect(url, owner)
        rid = update_project(page, url, root / "report.xml", kind="external", owner=owner)
        other = root / "Другая"
        write(other, "Configuration.xml", descriptor("Configuration", name()))
        foreign = update_project(page, url, other, kind="configuration")
        addon = root / "Чужое"
        write(addon, "Configuration.xml", descriptor("Configuration", name(),
              properties="<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        fid = update_project(page, url, addon, kind="extension", owner=foreign)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        aid = path.split("/")[0][1:]
        for consumer, provider in [(aid, aid), (aid, fid), (aid, rid), (owner, bid), (rid, aid + "x")]:
            assert page.evaluate("""([id,key])=>projects.post({op:'projectContext',id,visibleExtensions:[key]})
                .then(()=>false,e=>e.message.includes('расширения этой конфигурации'))""", [consumer, provider])
        open_module("CommonModules/БазовыйМодуль/Ext/Module.bsl")
        project(base.name).click(button="right")
        expect(page.locator("#wsMenu")).to_be_visible()
        expect(page.locator("#wsMenu")).not_to_contain_text("Консоль запросов")
        page.keyboard.press("Escape")
        complete("Справочники.", table, False)
        complete("Справочники.", "ТоварыТеста", True)
        open_module(path)
        verify(False)
        diagnostic(False)
        configure(a.name, True)
        verify(True)
        check_query_processing(page)
        assert page.evaluate("""()=>bslContext.group('Catalog').filter(n=>n.label==='ТоварыТеста')
            .map(n=>n.workspaceId)""") == [owner]
        print("Extension OK")
        open_module(external)
        verify(False)
        complete("БазовыйМодуль.", "МетодОсновы", True)
        query(True, a.name)
        query(False, base.name)
        configure("processor", True)
        verify(True)
        query(True, a.name)
        query(True, "processor")
        configure("processor", False)
        verify(False)
        open_module(f"@{rid}/report/Ext/ObjectModule.bsl")
        configure("report", True)
        verify(True)
        query(False, "processor")
        configure("report", False)
        diagnostic(False)
        print("EPF, ERF and separate configuration OK")
        page.goto("about:blank")
    with reader(workspace) as url:
        page.goto(url)
        page.wait_for_selector("#tree .row")
        open_module(path)
        diagnostic(True)
        configure(a.name, False)
        verify(False)
        configure(a.name, True)
        diagnostic(True)
        changed = name()
        write(b, code, f"Процедура {changed}() Экспорт\nКонецПроцедуры\n")
        reload_sources()
        diagnostic(True, changed)
        complete(module + ".", method, False)
        complete(module + ".", changed, True)
        descriptor_file = b / "Configuration.xml"
        unavailable = b / "offline.xml"
        descriptor_file.rename(unavailable)
        reload_sources()
        diagnostic(False, changed)
        query(False)
        unavailable.rename(descriptor_file)
        reload_sources()
        diagnostic(True, changed)
        update_project(page, url, b, kind="extension", owner="", id=bid)
        page.click("#wsRefresh")
        page.wait_for_function("id=>!projects.nodes.find(n=>n.workspaceId===id).project.owner", arg=bid)
        diagnostic(False, changed)
        update_project(page, url, b, kind="extension", owner=owner, id=bid)
        page.click("#wsRefresh")
        page.wait_for_function("id=>!!projects.nodes.find(n=>n.workspaceId===id).project.owner", arg=bid)
        configure(a.name, True)
        diagnostic(True, changed)
        page.evaluate("id=>projects.post({op:'detach',id})", bid)
        page.click("#wsRefresh")
        expect(project(b.name)).to_have_count(0)
        diagnostic(False, changed)
        query(False)
        print("Persistence, refresh, missing dependency, unbind and detach OK")
        page.goto("about:blank")
    with reader(base) as url:
        path, external, _ = connect(url)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        open_module(external)
        configure("processor", True)
        diagnostic(True, changed)
        query(True)
        open_module(path)
        diagnostic(False, changed)
        query(False)
        check_query_processing(page)
        assert not list(root.rglob("*/.build/BetterTools"))
        assert all(p.is_relative_to(workspace / ".metadata") or p.is_relative_to(base / ".metadata")
                   for p in root.rglob("bsl-analyzer.toml"))
        print("Direct open, separate workspace OK")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    os.environ.pop("ONEC_NO_LSP", None)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch()
        exercise(browser, Path(tmp).resolve())
        browser.close()
