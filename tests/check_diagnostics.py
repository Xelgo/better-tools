"""End-to-end BSL Analyzer + Monaco check on disposable files. Run from the IDE root."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, '.tools')
from playwright.sync_api import expect, sync_playwright
from clean_dump import dump, launch
from check_forms import descriptor, write

reader = Path('ZCode/packages/desktop/one-c/app.py')
broken = 'Процедура Тест()\n   А = ;\nКонецПроцедуры\n'
clean = '// Исправлено\n'
closed = 'Catalogs/Валюты/Ext/ObjectModule.bsl'
initial = 'Documents/СчетНаОплатуПокупателю/Ext/ObjectModule.bsl'
manager = 'Documents/СписаниеНДС/Ext/ManagerModule.bsl'
markers = 'monaco.editor.getModelMarkers({resource:editor.getModel().uri})'


def check(browser, root, disabled, block_script=False):
    env = dict(os.environ, ONEC_NO_LSP='1' if disabled else '')
    proc = subprocess.Popen([sys.executable, '-I', '-B', reader, root, '--port', '0'],
                            env=env, stdout=subprocess.PIPE, text=True)
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    errors = []
    page.on('pageerror', lambda e: errors.append(e.stack or str(e)))
    page.route('**/api/save', lambda r: r.abort())
    page.set_default_timeout(30000)
    try:
        url = proc.stdout.readline().strip()
        if block_script:
            page.route('**/diagnostics.js', lambda route: route.abort())
        page.goto(url)
        from clean_dump import open_module
        open_module(page, initial)
        if block_script:
            page.wait_for_selector('#editor .view-line')
            page.fill('#filter', 'СписаниеНДС')
            tree = page.locator('#tree')
            target = tree.locator('.row:has(.Document)').filter(has=page.get_by_text('СписаниеНДС', exact=True))
            target.locator('mark').first.click()
            expect(target).to_have_attribute('aria-expanded', 'true')
            page.locator("#objectTabs").get_by_text("Модуль менеджера",exact=True).click()
            expect(page.locator('#crumbs')).to_contain_text('СписаниеНДС')
            assert not errors, errors
            page.wait_for_function('p => active?.path === p && active.ready', arg=manager)
            page.wait_for_selector('#editor .view-line')
            original = (root / manager).read_text(encoding='utf-8-sig')
            assert page.evaluate('editor.getValue()').replace('\r\n', '\n') == original
            expect(page.locator('#toggleProblems')).to_be_disabled()
            expect(page.locator('#toggleProblems')).to_contain_text('недоступна')
            expect(page.locator('#bslStatus')).to_have_attribute('data-state', 'ready', timeout=30000)
            page.evaluate('s => editor.setValue(s)', clean)
            assert page.evaluate('active.dirty && editor.getValue()') == clean
            assert (root / manager).read_text(encoding='utf-8-sig') == original
            assert not errors, errors
            return
        page.wait_for_selector('#editor .view-line')
        if disabled:
            expect(page.locator('#bslStatus')).to_have_attribute('data-state', 'missing')
            page.evaluate('s=>editor.setValue(s)', clean)
            assert page.evaluate('editor.getValue()') == clean
            assert not page.evaluate(markers)
            assert not errors, errors
            return
        page.wait_for_function(markers + '.some(m=>m.code==="ParseError")')
        report = page.evaluate(markers)
        error = next(m for m in report if m['code'] == 'ParseError')
        assert error['severity'] == 8 and error['message']
        assert (error['startLineNumber'], error['startColumn']) == (2, 8), error
        assert any(m['severity'] == 4 for m in report)
        page.wait_for_selector('#editor .squiggly-error')
        page.keyboard.press('ControlOrMeta+Shift+m')
        expect(page.locator('#problemList')).to_contain_text('ParseError')
        expect(page.locator('#problemList')).to_contain_text('Критические')
        expect(page.locator('#problemList')).to_contain_text('Документ.СчетНаОплатуПокупателю')
        expect(page.locator('#problemList')).to_contain_text('Модуль объекта')
        page.fill('#problemSearch', 'parseerror')
        expect(page.locator('#problemList')).not_to_contain_text('UnusedLocalMethod')
        page.click('#problemFilter')
        page.uncheck('#problemConfigErrors')
        page.click('#problemApply')
        expect(page.locator('#problemList')).not_to_contain_text('ParseError')
        page.click('#problemFilter')
        page.click('#problemDefaults')
        page.click('#problemCancel')
        expect(page.locator('#problemList')).not_to_contain_text('ParseError')
        page.click('#problemFilter')
        page.click('#problemDefaults')
        page.click('#problemApply')
        expect(page.locator('#problemList')).to_contain_text('ParseError')
        page.fill('#problemSearch', '')
        page.evaluate('s=>editor.setValue(s)', broken.replace('А = ;', 'А=1;'))
        expect(page.locator('#problemList')).to_contain_text('MissingSpace', timeout=15000)
        page.click('#problemFilter')
        page.check('#problemQuick')
        page.click('#problemApply')
        expect(page.locator('#problemList')).to_contain_text('MissingSpace')
        expect(page.locator('#problemList')).not_to_contain_text('UnusedLocalMethod')
        page.click('#problemFilter')
        page.click('#problemDefaults')
        page.click('#problemApply')
        with page.expect_response(lambda r: r.url.endswith('/api/bsl') and
                                  r.request.post_data_json.get('text') == clean) as cleared:
            page.evaluate('s=>editor.setValue(s)', clean)
        assert cleared.value.json()['items'] == []
        expect(page.locator('#problemList')).not_to_contain_text('ParseError')
        # Return an actual out-of-date response after the next edit.
        held = []
        def delay(route):
            if route.request.post_data_json.get('text') == broken and not held:
                held.append((route, route.fetch()))
            else:
                route.continue_()
        page.route('**/api/bsl', delay)
        with page.expect_request(lambda r: r.url.endswith('/api/bsl') and
                                 r.post_data_json.get('text') == broken):
            page.evaluate('s=>editor.setValue(s)', broken)
        deadline = time.monotonic() + 30
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(20)
        assert held and any(d['code'] == 'ParseError' for d in held[0][1].json()['items'])
        with page.expect_response(lambda r: r.url.endswith('/api/bsl') and
                                  r.request.post_data_json.get('text') == clean):
            page.evaluate('s=>editor.setValue(s)', clean)
        with page.expect_response(lambda r: r.url.endswith('/api/bsl') and
                                  r.request.post_data_json.get('text') == broken):
            held[0][0].fulfill(response=held[0][1])
        page.unroute('**/api/bsl', delay)
        page.evaluate('()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))')
        assert not page.evaluate(markers)
        assert page.evaluate("""async()=> {
            const r=await fetch('/api/bsl',{method:'POST',headers:{'Content-Type':'application/json',
              'X-1C-Editor':'1'},body:JSON.stringify({action:'checkFile',path:'../outside.bsl'})});
            return r.status;
        }""") == 400
        page.click('#checkProject')
        expect(page.locator('#projectProgress')).to_contain_text('Проверено', timeout=90000)
        expect(page.locator('#projectProgress')).not_to_contain_text('Сбоев')
        assert not page.evaluate(markers)
        assert page.evaluate('tabs.every(t=>!t.path.includes("Валюты"))')
        expect(page.locator('#problemList')).not_to_contain_text(initial)
        # Form handler findings can push the catalog error outside the virtualized rows.
        page.fill('#problemSearch', 'ParseError')
        page.locator('#problemList button').filter(has_text='ParseError').first.click()
        page.wait_for_function('path=>active.path===path && editor.getPosition()?.lineNumber===3', arg=closed)
        page.wait_for_function(markers + '.some(m=>m.code==="ParseError")')
        page.evaluate('s=>editor.setValue(s)', clean)
        expect(page.locator('#problemList')).not_to_contain_text('ParseError')
        page.keyboard.press('ControlOrMeta+w')
        page.click('dialog.question .yes')
        expect(page.locator('#problemList')).to_contain_text('ParseError', timeout=15000)
        assert page.evaluate('tabs.every(t=>!t.path.includes("Валюты"))')
        page.evaluate('()=>{ $("checkProject").click(); $("checkProject").click(); }')
        expect(page.locator('#projectProgress')).to_contain_text('Остановлено')
        assert (root / initial).read_text(encoding='utf-8-sig') == broken
        assert (root / closed).read_text(encoding='utf-8-sig') == '\n' + broken
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    root = Path(tmp) / "src"
    if len(sys.argv) > 1:
        source = Path(sys.argv[1])
    else:
        source = dump(Path(tmp) / "example")
        config = source / "Configuration.xml"
        write(source, config.name, config.read_text("utf-8-sig").replace(
            "</ChildObjects>", "<Document>СписаниеНДС</Document></ChildObjects>"))
        write(source, "Documents/СписаниеНДС.xml", descriptor("Document", "СписаниеНДС"))
        write(source, manager, "// Модуль менеджера")
    for rel in ['Configuration.xml', 'Catalogs/Валюты.xml', 'Catalogs/Валюты',
                'Documents/СчетНаОплатуПокупателю.xml', 'Documents/СчетНаОплатуПокупателю']:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        if (source / rel).is_dir():
            shutil.copytree(source / rel, root / rel)
        else:
            shutil.copyfile(source / rel, root / rel)
    for file in root.rglob('*.bsl'):
        file.write_text(broken if file == root / initial else '\n' + broken if file == root / closed else clean,
                        encoding='utf-8-sig', newline='\n')
    browser = launch(pw, headless=True)
    check(browser, root, False)
    check(browser, root, True)
    (root / manager).parent.mkdir(parents=True, exist_ok=True)
    for rel in ['Documents/СписаниеНДС.xml', manager]:
        shutil.copyfile(source / rel, root / rel)
    check(browser, root, False, block_script=True)
    browser.close()
    print('BSL diagnostics OK')
