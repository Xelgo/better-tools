"""Cross-group drag, draft history and save on a disposable managed form."""
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from check_forms import open_document, expect, name, project, reader, sync_playwright
from clean_dump import launch


def check(browser, root):
    src, dst, empty, a, b, c, last, event = (name() for _ in range(8))
    pages, tab, table, column = (name() for _ in range(4))
    controls = f'''<UsualGroup name="{src}" id="21"><Group>Vertical</Group><ChildItems>
        <InputField name="{a}" id="22"><Events><Event name="OnChange">{event}</Event></Events></InputField>
        <InputField name="{b}" id="23"/>
        <InputField name="{c}" id="24"/>
        </ChildItems></UsualGroup>
        <UsualGroup name="{dst}" id="25"><Group>Vertical</Group><ChildItems>
        <InputField name="{last}" id="26"/></ChildItems></UsualGroup>
        <UsualGroup name="{empty}" id="27"/>
        <Pages name="{pages}" id="28"><ChildItems><Page name="{tab}" id="29">
        <ChildItems/></Page></ChildItems></Pages>
        <Table name="{table}" id="30"><ChildItems><InputField name="{column}" id="31"/></ChildItems></Table>'''
    data = project(root, controls)
    path = root / data["path"] / "Ext/Form.xml"
    original = path.read_bytes()
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1800, "height": 1650})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def tree(key):
            return page.locator(f'#outline [data-ref][title^="{key}"]')

        def preview(key):
            return page.locator(f'#preview [data-control][title^="{key}"]')

        def children(key, expected):
            page.wait_for_function("""([key,expected])=>{
                const id = active.doc.nodes.find(n=>n.name===key)?.id;
                const names = ordered(active,active.doc.nodes,"id")
                    .filter(n=>n.parent===id && n.orderGroup).map(n=>n.name);
                return !active.previewing && JSON.stringify(names)===JSON.stringify(expected);
            }""", arg=[key, expected], timeout=4000)

        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        expect(tree(a)).to_be_visible()
        for invalid in [
            dict(names=[src], parent=src),
            dict(names=[a, last], parent=empty),
            dict(names=[column], parent=src),
            dict(names=[a], parent=table),
            dict(names=[a], parent=dst, before=b),
        ]:
            assert page.evaluate("""async move=>{
                const r = await fetch('/api/preview', {
                    method:'POST', headers:{'Content-Type':'application/json','X-1C-Editor':'1'},
                    body:JSON.stringify({path:active.path, revision:active.revision, structure:{formSteps:[{move}]}})
                });
                return r.status===400 && !!(await r.json()).error;
            }""", invalid), invalid
        tree(c).drag_to(tree(a), target_position={"x": 6, "y": 2})
        children(src, [c, a, b])
        tree(a).click()
        tree(c).click(modifiers=["ControlOrMeta"])
        page.locator('#palette [data-key="Enabled"] input').click()
        tree(a).drag_to(tree(dst))
        children(dst, [last, c, a])
        children(src, [b])
        expect(page.locator("#preview .controlSelected")).to_have_count(2)
        expect(page.locator("#outline .picked")).to_have_count(2)
        page.evaluate("historyStep(false)")
        children(src, [c, a, b])
        expect(page.locator("#outline .picked")).to_have_count(2)
        page.evaluate("historyStep(true)")
        children(dst, [last, c, a])
        preview(b).drag_to(preview(c), target_position={"x": 8, "y": 2})
        children(dst, [last, b, c, a])
        tree(last).drag_to(tree(empty))
        children(empty, [last])
        tree(empty).drag_to(tree(dst))
        children(dst, [b, c, a, empty])
        tree(dst).drag_to(tree(empty))
        children(dst, [b, c, a, empty])
        tree(last).drag_to(tree(tab))
        children(tab, [last])
        tree(last).drag_to(page.locator('#outline [data-ref="0"]'))
        children(tab, [])
        expect(page.locator("#preview .paper").locator(f':scope > [title^="{last}"]')).to_have_count(1)
        tree(last).drag_to(tree(empty))
        children(empty, [last])
        assert path.read_bytes() == original
        tree(b).click()
        tree(a).click(modifiers=["ControlOrMeta"])
        tree(a).drag_to(tree(src))
        children(src, [b, a])
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        expect(page.locator("#outline .picked")).to_have_count(2)
        saved = ET.parse(path)
        assert saved.find(f".//InputField[@name='{a}']/Events/Event").text == event
        for key, ident in [(a, "22"), (c, "24")]:
            field = saved.find(f".//InputField[@name='{key}']")
            assert field.get("id") == ident and field.findtext("Enabled") == "false"
        page.reload()
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        expect(tree(b)).to_be_visible()
        children(src, [b, a])
        children(dst, [c, empty])
        children(empty, [last])
        assert not errors, errors
        page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = launch(pw)
        check(browser, Path(tmp) / "src")
        browser.close()
        print("Cross-group block and single drag, history, selection and XML round trip OK")
