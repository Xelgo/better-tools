"""Check the OS-14 spreadsheet on disposable copies, including vendor locks."""
import os, sys, subprocess, shutil, tempfile
from pathlib import Path
sys.path[:0]=['.tools','ide/packages/desktop/one-c']
from app import Dump, document, save, Conflict
from spreadsheet import patch, project
from playwright.sync_api import sync_playwright, expect

source=Path(r'E:\ForZCode\cf')
owner='Documents/ПоступлениеТоваровУслуг'
template=owner+'/Templates/ПФ_MXL_ОС14'
act=owner+'/Templates/ПФ_MXL_АктОПринятииКУчетуОС'
advance_owner='Documents/АвансовыйОтчет'
advance=advance_owner+'/Templates/ПФ_MXL_АвансовыйОтчет'
rel=template+'/Ext/Template.xml'
common='CommonTemplates/ДополнительныйЛистКнигиПокупок1137'
binary='Ext/ParentConfigurations.bin'
def test(root):
    dump=Dump(root)
    file=root/rel
    original=file.read_bytes()
    data=document(dump,rel,original)
    sheet=data['sheet']
    assert len(sheet['rows'])==99 and len(sheet['grids'])==5
    assert len(sheet['merges'])==150 and len(sheet['areas'])==4
    assert data['support']==0
    body=dict(path=rel,revision=data['revision'],changes={'4:2':{'value':'НовоеИмя'}})
    try: save(dump,body)
    except ValueError as e: assert 'поддержк' in str(e)
    else: raise AssertionError('lock ignored')
    assert file.read_bytes()==original
    with sync_playwright() as pw:
        proc=subprocess.Popen([sys.executable,'-I','-B','ide/packages/desktop/one-c/app.py',root,'--port','0'],
            env=dict(os.environ,ZCODE_DATA_BASE_DIR=str(root.parent/'profile'),ONEC_NO_LSP='1'),stdout=subprocess.PIPE,text=True)
        try:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1660,'height':980})
            errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(proc.stdout.readline().strip())
            def open_sheet(path=template):
                page.wait_for_selector("#tree .row")
                page.evaluate('async p=>{await choose(await resolveFileNode(p))}',path+'.xml')
                page.wait_for_selector('#sheet .mxCell',timeout=4000)
                assert page.evaluate('active.path')==path+'/Ext/Template.xml'
            def fits_width():
                page.select_option("#sheetZoom","fit")
                page.wait_for_function("""() => {
                  const v=document.getElementById('sheetViewport'), g=document.getElementById('sheetGrid');
                  return Math.abs(g.getBoundingClientRect().width-v.clientWidth)<2 &&
                    v.scrollWidth<=v.clientWidth+1;
                }""",timeout=3000)
            open_sheet(act)
            assert page.input_value('#sheetZoom')=='100'
            fits_width()
            page.screenshot(path='.tools/mxl-act-fit.png')
            page.click('#sidebar')
            fits_width()
            page.set_viewport_size({'width':2100,'height':900})
            fits_width()
            page.select_option('#sheetZoom','whole')
            page.wait_for_function("""() => {
                const v=document.getElementById('sheetViewport');
                return v.scrollHeight<=v.clientHeight+1 && v.scrollWidth<=v.clientWidth+1;
            }""")
            page.select_option('#sheetZoom','125')
            page.set_viewport_size({'width':1660,'height':980})
            page.click('#sidebar')
            assert not page.evaluate('active.dirty')
            open_sheet()
            fits_width()
            open_sheet(act)
            assert page.input_value('#sheetZoom')=='125'
            assert page.evaluate('Number(document.getElementById("sheetGrid").style.zoom)')==1.25
            open_sheet()
            expect(page.locator('#sheetValue')).to_be_disabled()
            page.locator('[data-cell="0:15"]').click()
            expect(page.locator('#sheetAddress')).to_have_text('R1C16')
            expect(page.locator('#sheetValue')).to_be_disabled()
            assert not page.evaluate('active.dirty')
            expect(page.locator('#sheet [data-cell="4:2"]')).to_have_text('<ОрганизацияПолучательНаименование>')
            assert page.evaluate('active.path')==rel
            page.click('#sidebar')
            page.select_option('#sheetZoom','100')
            page.screenshot(path='.tools/os14.png')
            page.select_option('#sheetArea',label='СтрокаТаблицы')
            page.screenshot(path='.tools/os14-table.png')
            page.click('#raw')
            page.wait_for_function('active?.mode==="xml" && active.ready')
            expect(page.locator('#sheet')).to_be_hidden()
            assert 'v8.1c.ru/8.2/data/spreadsheet' in page.evaluate('editor.getValue()')
            assert not errors,errors
            (root/binary).unlink()
            page.reload()
            open_sheet(advance)
            advance_file=root/advance/'Ext/Template.xml'
            before=advance_file.read_bytes()
            fits_width()
            page.locator("#sheetViewport").evaluate("v=>v.scrollTop=v.scrollHeight")
            page.locator('[data-cell="74:25"]').click()
            page.keyboard.press('ArrowRight')
            page.keyboard.press('ArrowDown')
            expect(page.locator('#sheetAddress')).to_have_text('R76C27')
            # The centered number 9 in the form must stop before the spare columns.
            def check_label():
                assert page.locator('[data-cell="66:23"] span').evaluate("""label =>
                    label.getBoundingClientRect().right <=
                    document.querySelector('[data-cell="66:25"]').getBoundingClientRect().left""")
            check_label()
            expect(page.locator('.mxCol.sel')).to_have_text('27')
            expect(page.locator('.mxNum.sel')).to_have_text('76')
            page.keyboard.press('Delete')
            assert not page.evaluate('active.dirty')
            page.screenshot(path='.tools/mxl-advance-margin.png')
            page.keyboard.press('Enter')
            page.locator('#sheetValue').fill('Продолжение')
            page.keyboard.press('Enter')
            page.click('#undoDraft')
            assert not page.evaluate('active.dirty') and advance_file.read_bytes()==before
            page.click('#redoDraft')
            page.click('#save')
            page.wait_for_function('active.ready && !active.dirty && !active.saving')
            saved=advance_file.read_bytes()
            assert b'<height>76</height>' in saved and b'<vgRows>76</vgRows>' in saved
            assert b'<size>27</size>' in saved and saved.rindex(b'</rowsItem>')<saved.index(b'<drawing>')
            assert 74 not in project(saved)['rows']
            page.reload()
            open_sheet(advance)
            fits_width()
            page.locator("#sheetViewport").evaluate("v=>v.scrollTop=v.scrollHeight")
            expect(page.locator('[data-cell="75:26"]')).to_have_text('Продолжение')
            expect(page.locator('[data-cell="77:28"]')).to_have_text('')
            check_label()
            open_sheet()
            page.locator('[data-cell="4:2"]').click()
            field=page.locator('#sheetValue')
            expect(field).to_have_value('ОрганизацияПолучательНаименование')
            field.fill('ОрганизацияТест')
            field.press('Enter')
            page.click('#undoDraft')
            expect(page.locator('[data-cell="4:2"]')).to_have_text('<ОрганизацияПолучательНаименование>')
            page.click('#redoDraft')
            page.click('#sheetBold')
            page.click('#save')
            page.wait_for_function('active.ready && !active.dirty && !active.saving')
            assert 'ОрганизацияТест' in file.read_text(encoding='utf-8-sig')
            page.reload()
            open_sheet()
            expect(page.locator('[data-cell="4:2"]')).to_have_text('<ОрганизацияТест>')
            page.evaluate('async p=>{await choose(await resolveFileNode(p))}',common+'.xml')
            assert page.evaluate('active.mode==="sheet" && active.ready')
            assert not errors,errors
            browser.close()
        finally:
            proc.terminate()
            proc.wait()
    try: save(dump,body)
    except Conflict: pass
    else: raise AssertionError('conflict ignored')
    after=document(dump,rel,file.read_bytes())
    result=save(dump,dict(path=rel,revision=after['revision'],changes={
        '2:0':{'value':'Проверка <&>', 'type':'Text','align':'Center'},
        'row:2':{'height':100},'col:2:0':{'width':150},'area:0':{'name':'Итог'},
        'merge:0:0':{'w':0,'h':0}}))
    assert result['sheet']['areas'][0]['name']=='Итог' and len(result['sheet']['merges'])==149
    assert result['sheet']['height']==99
    gid=sheet['rows'][0]['grid']
    wider=project(patch(original,{'0:14':{'value':'Справа'}}))
    assert wider['height']==99 and wider['grids'][gid]['size']==15
    assert wider['grids']['']['size']==sheet['grids']['']['size']
    lower=project(patch(original,{'merge:99:0':{'w':1,'h':1}}))
    assert lower['height']==101 and lower['grids']==sheet['grids']
    resized=project(patch(original,{'col:100:15':{'width':120}}))
    assert resized['height']==99 and resized['grids']['']['size']==16
    assert patch(original,{'100:15':{'value':''}})==original
    for addr in ('101:0','0:16'):
        try: patch(original,{addr:{'value':'X'}})
        except ValueError: pass
        else: raise AssertionError(addr)
    assert 'Проверка &lt;&amp;&gt;' in file.read_text(encoding='utf-8-sig')
    assert original.split(b'<printSettings>')[1].split(b'</printSettings>')[0] == file.read_bytes().split(b'<printSettings>')[1].split(b'</printSettings>')[0]
    print('OS-14 sheet OK')

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)/'cf'
    for name in ['Configuration.xml','ConfigDumpInfo.xml',binary,owner+'.xml',template+'.xml',rel,
                 advance_owner+'.xml',advance+'.xml',advance+'/Ext/Template.xml',
                 act+'.xml',act+'/Ext/Template.xml',
                 common+'.xml',common+'/Ext/Template.xml']:
        (root/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source/name,root/name)
    test(root)
