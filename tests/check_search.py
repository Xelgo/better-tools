"""Exercise metadata search in Edge on the reference dump without saving changes."""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, '.tools')
from playwright.sync_api import expect, sync_playwright


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda e: errors.append(e.stack or str(e)))
    page.set_default_timeout(9000)
    # Hold one real worker response until after Escape to reproduce the race deterministically.
    page.add_init_script("""{
      window.Worker = class extends Worker {
        constructor(url, options) {
          super(url, options);
          if (!String(url).includes('treeSearchWorker')) return;
          this.addEventListener('message', event => {
            if (!window.holdSearch) return;
            event.stopImmediatePropagation();
            window.releaseSearch = () => {
              window.holdSearch = false;
              this.dispatchEvent(new MessageEvent('message', {data: event.data}));
            };
          });
        }
      };
    }""")
    # Leave the real session untouched.
    page.route("**/api/session*", lambda route: route.fulfill(json={"pins": []}))
    page.goto(url)
    from clean_dump import open_module
    open_module(page)
    page.wait_for_selector('.monaco-editor .view-line')
    tree = page.locator('#tree')
    field = page.locator('#filter')
    before = tree.inner_text()
    field.fill('а')
    page.wait_for_timeout(120)
    assert tree.inner_text() == before
    field.fill('счёт на оплату покупателю')
    expect(tree.locator('.row:has(.Document) .label mark').first).to_have_text('СчетНаОплатуПокупателю')
    expect(tree.locator('.row.root mark')).to_have_count(0)
    for query in ('модульобъекта','модульменеджера'):
        field.fill(query)
        page.wait_for_function("q=>treeSearch.query===q",arg=query)
        expect(tree.locator('.row:has(.bsl) .label mark')).to_have_count(0)
    field.fill('валюты')
    hint = tree.locator('.row:has(.Attribute) .typeLabel mark').first
    expect(hint).to_have_text('Валюты')
    expect(hint).to_be_in_viewport(ratio=0.95)
    expect(hint.locator('..')).to_have_css('text-overflow', 'clip')
    page.emulate_media(color_scheme='dark')
    expect(tree.locator('mark').first).to_be_visible()

    field.fill('а')
    page.wait_for_function("document.querySelector('#tree').scrollHeight > 200000")
    assert tree.locator('.row').count() < 150
    expect(tree.locator('.label mark + mark').first).to_be_visible()
    tree.focus()
    for _ in range(60):
        page.keyboard.press('ArrowDown')
    expect(tree.locator('.selected')).to_be_in_viewport()
    tree.evaluate('el => el.scrollTop = el.scrollHeight')
    page.wait_for_function("Number([...document.querySelectorAll('#tree .row')].at(-1).dataset.i) > 9000")
    expect(tree.locator('.row').last.locator('mark').first).to_be_in_viewport()
    print('Broad search', tree.evaluate('el => [el.scrollHeight, el.childElementCount]'))

    page.evaluate('window.holdSearch = true')
    field.fill('несуществующий объект')
    page.wait_for_function('!!window.releaseSearch')
    field.press('Escape')
    page.evaluate('window.releaseSearch()')
    expect(tree.locator('mark')).to_have_count(0)
    expect(tree.locator('p')).to_have_count(0)
    page.keyboard.press('Control+Alt+t')
    expect(tree.locator('.selected')).to_be_in_viewport()
    field.fill('несуществующий объект')
    expect(tree).to_have_text('Объекты не найдены')
    field.fill('ВалютаДокумента')
    field.press('Enter')
    expect(tree.locator('.selected mark').first).to_have_text('ВалютаДокумента')
    page.click('#clear')
    expect(tree.locator('mark')).to_have_count(0)
    assert not errors, errors
    print('Search OK')


reader = Path('ZCode/packages/desktop/one-c/app.py')
source = sys.argv[1] if len(sys.argv) > 1 else r'E:\ForZCode\cf'
process = subprocess.Popen([sys.executable, '-I', str(reader), source, '--port', '0'],
                           stdout=subprocess.PIPE, text=True)
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        exercise(browser.new_page(viewport={'width': 1450, 'height': 915}), process.stdout.readline().strip())
        browser.close()
finally:
    process.terminate()
    process.wait()
