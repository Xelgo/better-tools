"""Проверка СКД на временной копии отчёта, без записи в рабочую выгрузку."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
from xml.etree import ElementTree as ET
sys.path[:0] = ['.tools', 'ZCode/packages/desktop/one-c']
from app import Conflict, Dump, document, save
from playwright.sync_api import expect, sync_playwright

source = Path(r'E:\ForZCode\cf')
owner = 'Reports/АнализВерсийОбъектов'
template = owner + '/Templates/ОсновнаяСхемаКомпоновкиДанных'
rel = template + '/Ext/Template.xml'
binary = 'Ext/ParentConfigurations.bin'


def check(root):
    path = root / rel
    raw = path.read_bytes()
    dump = Dump(root)
    doc = document(dump, rel, raw)
    assert doc['support'] == 0 and doc['schema'] == raw.decode('utf-8-sig')
    body = dict(path=rel, revision=doc['revision'], changes={'schema': doc['schema']})
    try:
        save(dump, body)
    except ValueError as exc:
        assert 'поддержк' in str(exc)
    else:
        raise AssertionError('lock ignored')
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        for locked in (True, False):
            if not locked:
                (root / binary).unlink()
            proc = subprocess.Popen([sys.executable, '-I', '-B', 'ZCode/packages/desktop/one-c/app.py', root, '--port', '0'],
                env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(root.parent / 'profile'), ONEC_NO_LSP='1'),
                stdout=subprocess.PIPE, text=True)
            try:
                page = browser.new_page(viewport={'width': 1536, 'height': 920})
                page.set_default_timeout(6500)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.goto(proc.stdout.readline().strip())
                page.wait_for_function('typeof configuration!=="undefined" && !!configuration')
                page.evaluate('async p=>choose(await resolveFileNode(p))', template + '.xml')
                frame = page.frame_locator('#dcs iframe')
                area = frame.locator('textarea.dcs-host-query')
                expect(area).to_be_visible()
                assert page.evaluate('active.mode') == 'dcs'
                assert area.evaluate('e=>e.readOnly') == locked
                page.screenshot(path='.tools/dcs.png')
                assert not errors, errors
                if locked:
                    assert path.read_bytes() == raw
                    continue
                original = area.input_value()
                frame.get_by_text('Конструктор запроса', exact=False).first.click()
                expect(page.locator('#queryDialog')).to_be_visible()
                page.click('#queryCancel')
                assert not page.evaluate('active.dirty')
                for label in ('Связи наборов данных', 'Вычисляемые поля', 'Ресурсы', 'Параметры',
                              'Макеты', 'Вложенные схемы', 'Настройки', 'Наборы данных'):
                    frame.locator('.dcs-tab').filter(has_text=label).first.click()
                frame.locator('.dcs-query-flags .dcs-check').first.click()
                assert '<autoFillFields>false</autoFillFields>' in page.evaluate('active.changes.schema')
                page.click('#undoDraft')
                assert not page.evaluate('active.dirty')
                frame.locator('.dcs-query-builder').click()
                page.fill('#queryText', 'ВЫБРАТЬ 1 КАК ПроверочноеПоле')
                page.click('#queryApply')
                expect(area).to_have_value('ВЫБРАТЬ 1 КАК ПроверочноеПоле')
                assert '<dataPath>ПроверочноеПоле</dataPath>' in page.evaluate('active.changes.schema')
                page.click('#undoDraft')
                expect(area).to_have_value(original)
                assert not page.evaluate('active.dirty')
                area.fill(original + '\n// Тест <&>')
                page.click('#undoDraft')
                expect(area).to_have_value(original)
                page.click('#redoDraft')
                expect(area).to_have_value(original + '\n// Тест <&>')
                page.click('#raw')
                page.wait_for_function('active.mode==="xml" && active.ready')
                page.evaluate('activate(tabs.find(t=>t.mode==="dcs"))')
                assert path.read_bytes() == raw
                area.press('Control+s')
                page.wait_for_function('!active.saving && !active.dirty')
                saved = path.read_bytes()
                assert saved.startswith(raw[:64]) and '// Тест &lt;&amp;&gt;' in saved.decode('utf-8-sig')
                ET.fromstring(saved)
                assert raw.split(b'<query>')[0] == saved.split(b'<query>')[0]
                assert raw.split(b'</query>')[1] == saved.split(b'</query>')[1]
                assert page.evaluate('tabs.find(t=>t.mode==="xml").model.getValue().includes("Тест")')
                area.fill('ВЫБРАТЬ 2 КАК Число')
                path.write_bytes(saved + b' ')
                page.evaluate('saveActive()')
                assert page.evaluate('active.dirty') and path.read_bytes() == saved + b' '
                path.write_bytes(saved)
                assert not errors, errors
            finally:
                proc.terminate()
                proc.wait()
        browser.close()
    dump = Dump(root)
    try:
        save(dump, body)
    except Conflict:
        pass
    else:
        raise AssertionError('stale write')
    result = document(dump, rel, saved)
    body['revision'] = result['revision']
    for bad in ('<wrong/>', '<DataCompositionSchema>', '<!DOCTYPE x>' + result['schema'], '',
                result['schema'].replace('UTF-8', 'cp1251'), result['schema'][:-10],
                result['schema'].replace('DataCompositionSchema', 'WrongRoot')):
        body['changes']['schema'] = bad
        try:
            save(dump, body)
        except (ValueError, ET.ParseError):
            pass
        else:
            raise AssertionError('invalid XML')
    assert path.read_bytes() == saved
    print('DCS OK')


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / 'cf'
    for name in ['Configuration.xml', 'ConfigDumpInfo.xml', binary, owner + '.xml', template + '.xml', rel]:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, root / name)
    check(root)
