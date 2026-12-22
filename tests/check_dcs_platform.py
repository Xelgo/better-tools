"""Правка общего макета через редактор и проверка импорта в отдельную файловую базу."""
import os, subprocess, sys, tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path[:0] = ['.tools', 'ZCode/packages/desktop/one-c']
from app import Dump, Conflict
from creation import create, catalog
from playwright.sync_api import sync_playwright

exe = sys.argv[1] if len(sys.argv) > 1 else 'C:/Program Files/1cv8/8.3.27.2214/bin/ibcmd.exe'


def run(base, *args):
    result = subprocess.run([exe, 'infobase', *args, f'--db-path={base / "db"}', f'--data={base / "data"}'],
                            capture_output=True)
    log = result.stdout + result.stderr
    if result.returncode or b'[ERROR]' in log or b'[WARN]' in log:
        raise RuntimeError(log.decode('utf8', 'replace'))


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    root, out = base / 'input', base / 'output'
    run(base, 'create')
    run(base, 'config', 'export', root)
    dump = Dump(root)
    spec = dict(kind='CommonTemplate', name='ПроверкаСКД', synonym='Проверка', revision=catalog(dump)['revision'])
    descriptor = create(dump, spec, Conflict)['item']['path']
    obj = root / descriptor
    data = obj.read_text(encoding='utf-8-sig')
    obj.write_text(data.replace('</Properties>', '<TemplateType>DataCompositionSchema</TemplateType></Properties>'),
                   encoding='utf-8-sig')
    rel = descriptor[:-4] + '/Ext/Template.xml'
    path = root / rel
    path.parent.mkdir(parents=True)
    path.write_text("""<?xml version="1.0" encoding="UTF-8"?>
<DataCompositionSchema xmlns="http://v8.1c.ru/8.1/data-composition-system/schema"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:v8="http://v8.1c.ru/8.1/data/core"
 xmlns:xs="http://www.w3.org/2001/XMLSchema">
    <dataSource><name>Источник</name><dataSourceType>Local</dataSourceType></dataSource>
    <dataSet xsi:type="DataSetQuery">
        <name>Данные</name>
        <dataSource>Источник</dataSource>
        <query>ВЫБРАТЬ 1 КАК Число</query>
    </dataSet>
</DataCompositionSchema>""", encoding='utf-8-sig')
    query = 'ВЫБРАТЬ 2 КАК Результат'
    with sync_playwright() as pw:
        proc = subprocess.Popen([sys.executable, '-I', '-B', 'ZCode/packages/desktop/one-c/app.py', root, '--port', '0'],
            env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / 'profile'), ONEC_NO_LSP='1'),
            stdout=subprocess.PIPE, text=True)
        try:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page()
            page.set_default_timeout(7000)
            page.goto(proc.stdout.readline().strip())
            page.wait_for_function('typeof configuration!=="undefined" && !!configuration')
            page.evaluate('async p=>choose(await resolveFileNode(p))', descriptor)
            area = page.frame_locator('#dcs iframe').locator('.dcs-host-query')
            area.fill(query)
            area.press('Control+s')
            page.wait_for_function('!active.saving && !active.dirty')
            assert ET.parse(path).findtext('.//{*}dataPath') == 'Результат'
            browser.close()
        finally:
            proc.terminate()
            proc.wait()
    run(base, 'config', 'import', root)
    run(base, 'config', 'export', out)
    xml = ET.parse(out / rel)
    assert xml.findtext('.//{*}query') == query
    assert xml.findtext('.//{*}dataPath') == 'Результат'
    print('DCS 1C round trip OK', exe)
