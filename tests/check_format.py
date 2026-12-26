"""Check the wizard in Edge using only a temporary copy of the currencies catalog."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, '.tools')
from playwright.sync_api import sync_playwright, expect
from clean_dump import dump, launch


def exercise(page, url, root):
    errors = []
    page.on("pageerror", lambda e: errors.append(e.stack or str(e)))
    page.set_default_timeout(8000)
    page.goto(url)
    page.fill('#filter', 'Валюты')
    tree = page.locator('#tree')
    tree.locator('.row:has(.Catalog)').get_by_text('Валюты', exact=True).click()
    page.locator('#objectTabs').get_by_text('Модуль объекта', exact=True).click()
    page.wait_for_selector('#editor .view-line')
    page.evaluate('()=>{editor.focus();editor.setPosition({lineNumber:1,column:1})}')
    before = page.evaluate('editor.getValue()')
    page.keyboard.press('ControlOrMeta+Alt+f')
    dialog = page.locator('#formatDialog')
    text = dialog.locator('#formatText')
    result = dialog.locator('#formatResult')
    expect(dialog).to_be_visible()

    # The close event releases the editor target before the next dialog opens.
    dialog.evaluate("d => d.addEventListener('close', () => d.dataset.closed = 'yes')")

    def closed():
        expect(dialog).to_have_attribute('data-closed', 'yes')
        dialog.evaluate("d => delete d.dataset.closed")

    def tab(name):
        dialog.get_by_role("tab", name=name).click()

    def field(key):
        return dialog.locator(f'[data-format="{key}"]')

    for key, value in [('ЧЦ', '4'), ('ЧДЦ', '1'), ('ЧРД', '.'), ('ЧРГ', ','), ('ЧГ', '3,0'),
                       ('ЧН', 'ыв'), ('ЧФ', 'Ч')]:
        field(key).fill(value)
    field('ЧО').select_option('2')
    dialog.get_by_text('Выводить лидирующие нули', exact=True).click()
    expect(text).to_have_value("ЧЦ=4; ЧДЦ=1; ЧРД=.; ЧРГ=,; ЧН=ыв; ЧВН=; ЧГ=3,0; ЧО=2; ЧФ=Ч")
    expect(result).to_have_text('- 999.9')
    dialog.screenshot(path='.tools/format-number.png')
    page.fill('#formatNumber', '0')
    expect(result).to_have_text('ыв')
    page.fill('#formatNumber', '-1,25')
    expect(result).to_have_text('- 001.3')
    tab('Дата')
    assert 'ЧГ=3,0' in text.input_value()
    text.fill('')
    field('Л').fill('az_AZ')
    field('ДФ').fill('dd.MM.yy')
    field('ДЛФ').select_option('DT')
    field('ДП').fill('Пустая дата')
    page.fill('#formatDate', '2026-12-18T14:44:37')
    expect(result).to_have_text('18.12.26')
    dialog.screenshot(path='.tools/format-date.png')
    page.click('#formatEmptyDate')
    expect(result).to_have_text('Пустая дата')
    expect(text).to_have_value("Л=az_AZ; ДФ=dd.MM.yy; ДЛФ=DT; ДП='Пустая дата'")
    tab('Булево')
    text.fill('')
    field('БЛ').fill('Нет')
    field('БИ').fill('Включено')
    expect(result).to_have_text('Включено')
    expect(text).to_have_value('БЛ=Нет; БИ=Включено')
    dialog.screenshot(path='.tools/format-bool.png')
    page.keyboard.press('F1')
    expect(page.locator('#formatHelpDialog')).to_be_visible()
    page.keyboard.press('Escape')
    page.keyboard.press('Escape')
    closed()
    assert page.evaluate('editor.getValue()') == before

    page.evaluate("editor.focus()")
    page.keyboard.press('ControlOrMeta+Alt+f')
    text.fill("ЧДЦ=2; ЧН=ноль")
    page.fill('#formatNumber', '0,004')
    expect(result).to_have_text('0,00')
    page.fill('#formatNumber', '0')
    expect(result).to_have_text('ноль')
    text.fill("ЧС=3; ЧГ=3,2; ЧРГ=' '; ЧДЦ=2; ЧФ='Ч тыс.'")
    page.fill('#formatNumber', '1234567890125')
    expect(result).to_have_text('1 23 45 67 890,13 тыс.')
    text.fill("Л=ru; ЧГ=0; ЧДЦ=0")
    page.fill('#formatNumber', '99999999999999999999999999999999999999')
    expect(result).to_have_text('9' * 38)
    text.fill("ДЛФ=ДДВ")
    tab('Дата')
    page.fill('#formatDate', '2002-08-20T15:33:09')
    expect(result).to_have_text('20 августа 2002 г. 15:33:09')
    field('ДФ').fill("q 'кв.' yyyy HH:mm:ss")
    expect(result).to_have_text('3 кв. 2002 15:33:09')
    page.fill('#formatDate', '2026-12-18T14:00')
    expect(result).to_have_text('4 кв. 2026 14:00:00')
    text.fill("БЛ=Нет; БИ=Включено")
    tab('Булево')
    page.select_option('#formatBool', 'false')
    expect(result).to_have_text('Нет')
    page.set_viewport_size({'width': 510, 'height': 540})
    tab('Число')
    assert dialog.evaluate('(el) => el.scrollWidth <= el.clientWidth')
    page.click('#formatCancel')
    closed()
    page.set_viewport_size({'width': 1550, 'height': 970})
    page.emulate_media(color_scheme='dark')
    page.evaluate("editor.focus()")
    page.keyboard.press('ControlOrMeta+Alt+f')
    text.fill("NFD=2; NG=0; NF='N руб.'; BF='a; b''c'; BT=\"Да\"; X=1")
    expect(field('ЧДЦ')).to_have_value('2')
    expect(result).to_have_text('-987654,32 руб.')
    tab('Булево')
    expect(field('БЛ')).to_have_value("a; b'c")
    field('БЛ').fill('Нет')
    draft = text.input_value()
    assert 'BF=Нет' in draft and 'X=1' in draft
    dialog.screenshot(path='.tools/format-dark.png')
    page.keyboard.press('ControlOrMeta+Enter')
    closed()
    after = page.evaluate('editor.getValue()')
    assert after == '"' + draft.replace('"', '""') + '"' + before
    page.evaluate("()=>{editor.setPosition({lineNumber:1,column:6});editor.getAction('one-c.format').run()}")
    expect(text).to_have_value(draft)
    text.fill("ДФ='dd.MM")
    expect(page.locator('#formatApply')).to_be_disabled()
    text.fill("Л=ru; ДФ='дд ММММ гггг ''г.'' ЧЧ:мм:сс'")
    tab('Дата')
    page.fill('#formatDate', '2002-08-20T15:33:09')
    expect(result).to_have_text('20 августа 2002 г. 15:33:09')
    page.click('#formatApply')
    closed()
    assert page.evaluate('editor.getValue()') == '"' + text.input_value() + '"' + before
    page.keyboard.press('ControlOrMeta+z')
    assert page.evaluate('editor.getValue()') == after
    page.keyboard.press('ControlOrMeta+z')
    assert page.evaluate('editor.getValue()') == before
    page.evaluate("editor.focus()")
    page.keyboard.press('ControlOrMeta+Alt+f')
    text.fill('ЧГ=0')
    page.evaluate("editor.executeEdits('external',[{range:new monaco.Range(1,1,1,1),text:'//'}])")
    page.click('#formatApply')
    expect(dialog).to_be_visible()
    page.click('#formatCancel')
    closed()
    assert page.evaluate('editor.getValue()') == '//' + before
    tree.get_by_text('Реквизиты', exact=True).first.click()
    tree.get_by_text('ЗагружаетсяИзИнтернета', exact=True).first.click()
    obj = root/'Catalogs/Валюты.xml'
    original = obj.read_bytes()
    for key in ['Format', 'EditFormat']:
        row = page.locator(f'#palette [data-key="{key}"]')
        row.locator('button').click()
        text.fill('БЛ=Нет; БИ=Да')
        page.click('#formatApply')
        expect(row.locator('textarea')).to_have_value('БЛ=Нет; БИ=Да')
        page.click('#undoDraft')
        expect(row.locator('textarea')).to_have_value('')
        page.click('#redoDraft')
    assert obj.read_bytes() == original
    page.click('#save')
    page.wait_for_function("!active.saving && !active.dirty")
    expect(page.locator('#save')).to_be_disabled()
    expect(page.locator('.tab.active.dirty')).to_have_count(1)
    expect(page.locator('#objectTabs .changed')).to_have_text('Модуль объекта')
    page.locator('#objectTabs').get_by_text('Модуль объекта',exact=True).click()
    assert page.evaluate('editor.getValue()') == '//' + before
    page.click('#undoDraft')
    expect(page.locator('.tab.active.dirty')).to_have_count(0)
    assert obj.read_text(encoding='utf-8-sig').count('БЛ=Нет; БИ=Да') == 2
    assert not errors, errors
    print('Format wizard OK')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "src"
        root.mkdir()
        source = Path(sys.argv[1]) if len(sys.argv) > 1 else dump(Path(temp) / "example")
        (root/'Catalogs').mkdir()
        for rel in ['Configuration.xml', 'Catalogs/Валюты.xml']:
            shutil.copyfile(source/rel, root/rel)
        shutil.copytree(source/'Catalogs/Валюты', root/'Catalogs/Валюты')
        proc = subprocess.Popen([sys.executable, '-I', 'ZCode/packages/desktop/one-c/app.py',
                                 str(root), '--port', '0'], stdout=subprocess.PIPE, text=True)
        try:
            with sync_playwright() as pw:
                browser = launch(pw, headless=True)
                exercise(browser.new_page(viewport={'width': 1550, 'height': 970}),
                         proc.stdout.readline().strip(), root)
                browser.close()
        finally:
            proc.terminate()
            proc.wait()
