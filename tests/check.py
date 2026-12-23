"""End-to-end check. Takes a dump folder or the address of a running reader, a synthetic dump by default."""
from contextlib import nullcontext
import re, sys
sys.path.insert(0,'.tools')
from playwright.sync_api import sync_playwright
from clean_dump import CATALOG, DOCUMENT, launch, open_module, serve

target=sys.argv[1] if len(sys.argv)>1 else None
with (nullcontext(target) if (target or '').startswith('http') else serve(target)) as origin, sync_playwright() as pw:
    browser=launch(pw,headless=True)
    page=browser.new_page(viewport={'width':1450,'height':915})
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.on('console',lambda m: print(m.type,m.text[:160]) if m.type=='error' else None)
    assert page.request.get(origin+'/api/text?path=../app.py').status==400
    page.goto(origin)
    open_module(page)
    page.wait_for_function("document.querySelectorAll('.view-line span[class]').length>14")
    page.wait_for_function("new Set([...document.querySelectorAll('.view-line span[class]')].map(x=>getComputedStyle(x).color)).size>3")
    page.screenshot(path='.tools/module.png')
    tree=page.locator('#tree')
    page.locator('#objectTabs').get_by_text('Модуль менеджера',exact=True).click()
    page.wait_for_function("active?.ready && active.path.endsWith('/ManagerModule.bsl')")
    form, path = page.evaluate("""name => {
        const doc = projects.objects("Document").find(n => n.label === name);
        const form = walkTree(doc.children, n => n.defaultObjectForm);
        return [form?.label, form?.path];
    }""", DOCUMENT)
    assert form, "This smoke scenario requires a default object form"
    page.evaluate("path => window.openReference(path)", path)
    page.wait_for_function("path => active?.ready && active.mode === 'form' && active.n.path === path", arg=path)
    open_module(page)
    page.locator("#tabs .tab").filter(has_text=form).first.click()
    page.wait_for_selector('#preview .field')
    page.screenshot(path='.tools/form.png')
    page.locator('#formModule').click()
    page.wait_for_selector('.tab.active',state='visible')
    page.wait_for_selector('#formModule[aria-selected="true"]')
    assert form in page.locator('.tab.active').inner_text()
    page.fill('#filter',CATALOG)
    tree.locator('.row:has(.Catalog) .label').filter(has_text=re.compile('^'+re.escape(CATALOG)+'$')).first.click()
    page.locator('#objectTabs').get_by_text('Модуль объекта',exact=True).click()
    page.wait_for_function("name=>document.querySelector('#crumbs').textContent.includes(name)", arg=CATALOG)
    assert not errors,errors
    print('OK')
    browser.close()
