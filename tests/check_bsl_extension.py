"""End-to-end BSL visibility in an extension and its linked configuration."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from check_extension_borrow import describe, descriptor
from check_forms import expect, reader, sync_playwright
from clean_dump import launch


def setup(b, e, borrow, *, form=False):
    common = "<CommonModule>БазовыйМодуль</CommonModule>"
    catalog = "<Catalog>ТоварыТеста</Catalog>"

    def attr(name):
        return descriptor(
            "Attribute", name, "<Type><v8:Type>xs:string</v8:Type></Type>"
        )

    cm = "<Server>true</Server><Global>false</Global><ClientManagedApplication>true</ClientManagedApplication>"
    describe(
        b,
        "Configuration.xml",
        descriptor("Configuration", "ТестБаза", children=common + catalog),
    )
    describe(
        b,
        "Catalogs/ТоварыТеста.xml",
        descriptor("Catalog", "ТоварыТеста", children=attr("ПолеОсновы")),
    )
    describe(
        b,
        "CommonModules/БазовыйМодуль.xml",
        descriptor("CommonModule", "БазовыйМодуль", cm),
    )
    describe(
        e,
        "Configuration.xml",
        descriptor(
            "Configuration",
            "РасширениеТеста",
            "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>",
            (common + catalog if borrow else "")
            + ("<CommonForm>РедакторТеста</CommonForm>" if form else "")
            + "<CommonModule>Проверка</CommonModule>",
        ),
    )
    describe(
        e, "CommonModules/Проверка.xml", descriptor("CommonModule", "Проверка", cm)
    )

    def module(folder, rel, proc):
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "Процедура " + proc + "() Экспорт\nКонецПроцедуры\n", encoding="utf-8-sig"
        )

    for d in [b, e] if borrow else [b]:
        if d != e or not form:
            module(
                d,
                "Catalogs/ТоварыТеста/Ext/ManagerModule.bsl",
                "СвойМенеджер" if d == e else "МетодМенеджера",
            )
        module(
            d,
            "CommonModules/БазовыйМодуль/Ext/Module.bsl",
            "СвойМетод" if d == e else "МетодОсновы",
        )
    if borrow:
        props = "<ObjectBelonging>Adopted</ObjectBelonging>"
        describe(
            e,
            "Catalogs/ТоварыТеста.xml",
            descriptor("Catalog", "ТоварыТеста", props, attr("СвоёПоле")),
        )
        describe(
            e,
            "CommonModules/БазовыйМодуль.xml",
            descriptor("CommonModule", "БазовыйМодуль", props + cm),
        )
    module(e, "CommonModules/Проверка/Ext/Module.bsl", "Проверить")
    if form:
        path = "CommonForms/РедакторТеста"
        describe(e, path + ".xml", descriptor("CommonForm", "РедакторТеста"))
        module(e, path + "/Ext/Form/Module.bsl", "Тест")
        (e / path / "Ext/Form.xml").write_text(
            '<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" version="2.21"/>', "utf-8-sig"
        )


def update_project(page, url, root, **kwargs):
    revision = page.request.get(url + "/api/workspace").json()["revision"]
    response = page.request.post(
        url + "/api/workspace",
        headers={"Origin": url, "X-1C-Editor": "1"},
        data=dict(op="project", path=str(root), revision=revision, **kwargs),
    )
    assert response.ok, response.text()
    return response.json()["projects"][-1]["id"]


def navigation(browser, folder):
    base, ext = folder / "Основа", folder / "Расширение"
    setup(base, ext, True, form=True)
    manager = "Catalogs/ТоварыТеста/Ext/ManagerModule.bsl"
    common = "CommonModules/БазовыйМодуль/Ext/Module.bsl"
    page = browser.new_page(viewport={"width": 1480, "height": 900})
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(e.stack))
    with reader(base) as url:
        extension = update_project(page, url, ext, kind="extension", owner="main")
        prefix = "@" + extension + "/"
        source = prefix + "CommonForms/РедакторТеста/Ext/Form/Module.bsl"
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("async p=>{await show(await resolveFileNode(p),'bsl')}", source)
        draft = """&НаСервере
Процедура Тест()
    Справочники.ТоварыТеста.МетодМенеджера();
    БазовыйМодуль.МетодОсновы();
    БазовыйМодуль.СвойМетод();
КонецПроцедуры
"""
        page.evaluate("s=>editor.setValue(s)", draft)

        def follow(line, name, target, click=False, row=1):
            column = draft.splitlines()[line-1].index(name) + 2
            page.evaluate("([l,c])=>jumpLine(l,c)", [line, column])
            if click:
                count = page.evaluate("tabs.length")
                x, y = page.evaluate("""() => {
                    const p=editor.getScrolledVisiblePosition(editor.getPosition());
                    const box=editor.getDomNode().getBoundingClientRect();
                    return [box.left+p.left+2,box.top+p.top+p.height/2];
                }""")
                page.keyboard.down("ControlOrMeta")
                page.mouse.move(x, y)
                expect(page.locator("#editor .goto-definition-link")).to_have_text(name)
                assert page.evaluate("tabs.length") == count
                page.mouse.click(x, y)
                page.keyboard.up("ControlOrMeta")
            else:
                page.keyboard.press("F12")
            page.wait_for_function("""([path,name,row]) => active.path===path && active.ready &&
                editor.getPosition().lineNumber===row &&
                editor.getModel().getWordAtPosition(editor.getPosition())?.word===name""",
                arg=[target, name, row])

        def back():
            page.evaluate("p=>activate(tabs.find(t=>t.path===p))", source)
            assert page.evaluate("active.dirty && editor.getModel().getValue(1)") == draft

        def completions(line):
            return page.evaluate("""async lineNumber=>{
                const m=editor.getModel(), column=m.getLineContent(lineNumber).lastIndexOf('.')+2;
                const result=await bslContext.complete(m,{lineNumber,column},{},{isCancellationRequested:false});
                return result.suggestions.map(s=>s.label);
            }""", line)

        follow(3, "МетодМенеджера", manager)
        page.evaluate(r"editor.setValue('// draft\n'+editor.getValue())")
        back()
        follow(3, "МетодМенеджера", manager, click=True, row=2)
        back()
        follow(4, "МетодОсновы", common, click=True)
        back()
        assert {"МетодОсновы", "СвойМетод"} <= set(completions(4))
        follow(5, "СвойМетод", prefix + common)
        page.evaluate(r"editor.setValue('Процедура МетодОсновы() Экспорт\nКонецПроцедуры\n'+editor.getValue())")
        back()
        assert completions(4).count("МетодОсновы") == 1
        follow(4, "МетодОсновы", prefix + common)
        back()
        update_project(page, url, ext, id=extension, kind="extension", owner="")
        page.evaluate("$('wsRefresh').click()")
        page.wait_for_function("!projects.forPath(active.path).project.owner")
        assert "МетодМенеджера" not in completions(3)
        assert page.evaluate("""bslContext.definition(editor.getModel(),
            {lineNumber:3,column:32},{isCancellationRequested:false})""") == []
        assert not errors, errors
        page.close()
    assert not (ext / manager).exists()
    print("BSL extension definition links OK")


def check(browser, folder, borrow):
    base, ext, other = folder / "Основа", folder / "Расширение", folder / "Другая"
    setup(base, ext, borrow)
    describe(
        other,
        "Configuration.xml",
        descriptor("Configuration", "Вторая", children="<Catalog>Чужой</Catalog>"),
    )
    describe(other, "Catalogs/Чужой.xml", descriptor("Catalog", "Чужой"))
    page = browser.new_page(viewport={"width": 1480, "height": 900})
    page.set_default_timeout(30000)
    errors = []
    page.on("pageerror", lambda e: errors.append(e.stack))
    with reader(base) as url:

        second = update_project(page, url, other, kind="configuration")
        extension = update_project(page, url, ext, kind="extension", owner="main")
        prefix = "@" + extension + "/"
        module = prefix + "CommonModules/Проверка/Ext/Module.bsl"
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("async p=>show(await resolveFileNode(p),'bsl')", module)
        expect(page.locator("#bslStatus")).to_have_attribute("data-state", "ready")

        draft = """Процедура Проверить() Экспорт
    Справочники.ТоварыТеста.МетодМенеджера();
    БазовыйМодуль.МетодОсновы();
    Справочники.Чужой.СоздатьЭлемент();
    Справочники.ТоварыТеста.НетМетода();
    БазовыйМодуль.НетМетода();
КонецПроцедуры
"""

        def diagnostics(lines):
            page.wait_for_function(
                """lines => {
              const markers=monaco.editor.getModelMarkers({resource:editor.getModel().uri});
              const bad=markers.filter(m=>String(m.code).startsWith("Unresolved"));
              return JSON.stringify([...new Set(bad.map(m=>m.startLineNumber))].sort()) === JSON.stringify(lines);
            }""",
                arg=lines,
            )

        page.evaluate("s=>editor.setValue(s)", draft)
        diagnostics([4, 5, 6])
        paths = page.evaluate(
            "path=>bslContext.rpc({action:'projectFiles',path}).then(r=>r.paths)",
            module,
        )
        assert module in paths and all(p.startswith(prefix) for p in paths), paths
        if not borrow:
            for owner, lines in [
                (second, [2, 3, 5, 6]),
                ("", [2, 3, 4, 5, 6]),
                ("main", [4, 5, 6]),
            ]:
                update_project(page, url, ext, id=extension, kind="extension", owner=owner)
                page.evaluate("$('wsRefresh').click()")
                diagnostics(lines)
                assert page.evaluate("editor.getModel().getValue(1)") == draft
        assert not errors, errors
        page.close()
    assert not (ext / "bsl-analyzer.toml").exists()
    assert not (base / "bsl-analyzer.toml").exists()
    print("BSL extension context OK", "borrowed" if borrow else "base only")


if __name__ == "__main__":
    os.environ.pop("ONEC_NO_LSP", None)
    with sync_playwright() as pw:
        browser = launch(pw)
        for borrowed in (False, True):
            with TemporaryDirectory() as tmp:
                check(browser, Path(tmp).resolve(), borrowed)
        os.environ["ONEC_NO_LSP"] = "1"
        with TemporaryDirectory() as tmp:
            navigation(browser, Path(tmp).resolve())
        browser.close()
