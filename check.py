"""End-to-end check against the running local reader and the reference export."""
import re, sys
sys.path.insert(0,'.tools')
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={'width':1450,'height':915})
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.on('console',lambda m: print(m.type,m.text[:160]) if m.type=='error' else None)
    origin=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8741'
    assert page.request.get(origin+'/api/text?path=../app.py').status==400
    page.goto(origin)
    page.wait_for_selector('.monaco-editor .view-line')
    page.wait_for_function("document.querySelectorAll('.view-line span[class]').length>14")
    page.wait_for_function("new Set([...document.querySelectorAll('.view-line span[class]')].map(x=>getComputedStyle(x).color)).size>3")
    page.screenshot(path='.tools/module.png')
    tree=page.locator('#tree')
    page.locator('#objectTabs').get_by_text('Модуль менеджера',exact=True).click()
    page.wait_for_function("active?.ready && active.path.endsWith('/ManagerModule.bsl')")
    form = page.evaluate("tabs.find(t => t.mode === 'form')?.n.label")
    assert form, "This smoke scenario requires a default object form"
    page.locator("#tabs .tab").filter(has_text=form).first.click()
    page.wait_for_selector('#preview .field')
    page.screenshot(path='.tools/form.png')
    page.locator('#formModule').click()
    page.wait_for_selector('.tab.active',state='visible')
    page.wait_for_selector('#formModule[aria-selected="true"]')
    assert form in page.locator('.tab.active').inner_text()
    catalog = page.evaluate('projects.objects("Catalog")[0].label')
    page.fill('#filter',catalog)
    tree.locator('.row:has(.Catalog) .label').filter(has_text=re.compile('^'+re.escape(catalog)+'$')).first.click()
    page.locator('#objectTabs').get_by_text('Модуль объекта',exact=True).click()
    page.wait_for_function("name=>document.querySelector('#crumbs').textContent.includes(name)", arg=catalog)
    assert not errors,errors
    print('OK')
    browser.close()
