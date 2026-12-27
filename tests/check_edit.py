"""Exercise editing with Edge on an isolated subset of the given 1C dump or of a synthetic one."""
from pathlib import Path
from check_forms import name, descriptor, write
from metadata import xml as read_xml
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, '.tools')
from playwright.sync_api import sync_playwright, expect
from clean_dump import dump, launch

reader = Path('ZCode/packages/desktop/one-c/app.py')

def exercise(pw, root, url):
    browser = launch(pw, headless=True)
    page = browser.new_page(viewport={'width':1480,'height':920})
    errors = []
    page.on('pageerror',lambda e: errors.append(e.stack or str(e)))
    page.set_default_timeout(9000)
    page.goto(url)
    from clean_dump import open_module
    open_module(page)
    page.wait_for_selector('.view-line')
    tree=page.locator('#tree')
    doc='СчетНаОплатуПокупателю'
    page.fill('#filter',doc)
    tree.locator('.row:has(.Document)').get_by_text(doc,exact=True).first.click()
    center=page.locator('#objectPage')
    def section(name):
        page.locator('#objectTabs').get_by_text(name,exact=True).click()
    expect(center.get_by_text('Нумерация',exact=True)).to_be_visible()
    page.screenshot(path='.tools/document-main.png')
    comment=center.locator('[data-key="Comment"] textarea')
    previous=comment.input_value()
    comment.fill('Из центра')
    side=page.locator('#palette [data-key="Comment"] textarea')
    expect(side).to_have_value('Из центра')
    side.fill('Из инспектора')
    expect(comment).to_have_value('Из инспектора')
    page.click('#undoDraft')
    expect(comment).to_have_value('Из центра')
    page.click('#undoDraft')
    expect(comment).to_have_value(previous)
    center.locator('[data-key="NumberAllowedLength"] select').select_option('Variable')
    center.locator('[data-key="Autonumbering"] input').uncheck()
    expect(page.locator('#palette [data-key="Autonumbering"] input')).not_to_be_checked()
    page.keyboard.press('ControlOrMeta+s')
    expect(page.locator('.tab.active.dirty')).to_have_count(0)
    raw_doc=(root/'Documents'/f'{doc}.xml').read_text(encoding='utf-8-sig')
    assert '<NumberAllowedLength>Variable</NumberAllowedLength>' in raw_doc
    assert '<Autonumbering>false</Autonumbering>' in raw_doc
    section('Данные')
    fields = page.locator('#outline')
    standard = page.locator('#standardTree')
    common = page.locator('#commonList')
    expect(fields.get_by_text('Товары',exact=True)).to_be_visible()
    expect(fields).not_to_contain_text('Модуль объекта')
    expect(standard.get_by_text('ПометкаУдаления',exact=True)).to_be_visible()
    expect(common).to_contain_text('КомментарийЯзык1')
    expect(common).to_contain_text('Авто')
    expect(common.locator('tr').filter(has_text='КомментарийЯзык1')).to_contain_text('Использовать')
    expect(common).to_contain_text('ТестРазделения')
    page.screenshot(path='.tools/data-compact.png')
    fields.get_by_text('Товары',exact=True).click()
    fields.get_by_text('Номенклатура',exact=True).first.click()
    expect(page.locator('#subject')).to_contain_text('Реквизит · Номенклатура')
    page.click('#moveDown')
    expect(page.locator('#save')).to_be_enabled()
    page.click('#undoDraft')
    expect(page.locator('#save')).to_be_disabled()
    standard.get_by_text('Товары',exact=True).click()
    standard.get_by_text('НомерСтроки',exact=True).first.click()
    expect(page.locator('#subject')).to_contain_text('Стандартный реквизит')
    standard.get_by_text('Номер',exact=True).click()
    expect(page.locator('#subject')).to_contain_text('Стандартный реквизит · Номер')
    page.fill('#filterOutline','Номенклатура')
    expect(fields.get_by_text('Номенклатура',exact=True).first).to_be_visible()
    page.fill('#filterOutline','')
    page.click('#sortFields')
    expect(page.locator('#moveDown')).to_be_disabled()
    page.click('#sortFields')
    page.set_viewport_size({'width':1100,'height':720})
    expect(common).to_be_visible()
    assert page.locator('#structure').evaluate('el=>el.scrollWidth<=el.clientWidth')
    page.set_viewport_size({'width':1480,'height':920})
    section('Движения')
    expect(standard).to_be_hidden()
    expect(center.locator('[data-key="Posting"]')).to_be_visible()
    section('Ввод на основании')
    expect(center).to_contain_text('РеализацияТоваровУслуг')
    section('Подсистемы')
    section('Формы')
    defaults = read_xml(root/"Documents"/(doc+".xml")).findtext("Document/Properties/DefaultObjectForm")
    expect(center).to_contain_text(defaults.split(".")[-1])
    section('Основные')
    page.set_viewport_size({'width':1100,'height':720})
    assert center.evaluate('el=>el.scrollWidth<=el.clientWidth')
    page.set_viewport_size({'width':1480,'height':920})
    section('Модуль объекта')
    expect(page.locator('#editor')).to_be_visible()
    expect(page.locator('#objectTabs [aria-selected=true]')).to_have_text('Модуль объекта')
    page.select_option('#objectSections',label='Основные')
    expect(center.locator('[data-key="NumberAllowedLength"] select')).to_have_value('Variable')
    page.locator('#palette [data-key="Module"] button').first.click()
    expect(page.locator('#objectTabs [aria-selected=true]')).to_have_text('Модуль объекта')
    section('Основные')
    expect(center.locator('[data-key="UpdateDataHistoryImmediatelyAfterWrite"] input')).to_be_disabled()
    page.emulate_media(color_scheme='dark')
    page.set_viewport_size({'width':1920,'height':1080})
    page.screenshot(path='.tools/document-dark.png')
    page.emulate_media(color_scheme='light')
    page.set_viewport_size({'width':1480,'height':920})
    page.fill('#filter','Валюты')
    tree=page.locator('#tree')
    page.evaluate("p=>window.openReference(p)", (catalog_forms.parent.with_suffix(".xml")).as_posix())
    page.wait_for_selector('#palette [data-key="Comment"]')
    expect(center.get_by_text('Код и наименование',exact=True)).to_be_visible()
    page.screenshot(path='.tools/edit-object.png')
    def change(key, value):
        field=page.locator('#palette [data-key="'+key+'"] input:not([type=checkbox]), #palette [data-key="'+key+'"] textarea').first
        field.fill(value)
        return field
    obj=root/'Catalogs/Валюты.xml'
    before=obj.read_bytes()
    field=change('Comment','Проверка <A> & Б')
    assert obj.read_bytes()==before
    page.click('#undoDraft')
    assert field.input_value()!='Проверка <A> & Б'
    change('Comment','Проверка <A> & Б')
    def save():
        page.keyboard.press('ControlOrMeta+s')
        expect(page.locator('#save')).to_be_disabled()
        expect(page.locator('.tab.active.dirty')).to_have_count(0)
    save()
    assert 'Проверка &lt;A&gt; &amp; Б' in obj.read_text(encoding='utf-8-sig')
    tree.get_by_text('Реквизиты',exact=True).first.click()
    tree.get_by_text('ЗагружаетсяИзИнтернета',exact=True).first.click()
    expect(page.locator('#subject')).to_contain_text('Реквизит · ЗагружаетсяИзИнтернета')
    change('Comment','Вложенный реквизит')
    page.click('#moveDown')
    with page.expect_response(lambda r:r.url.endswith('/api/save')) as response:
        save()
    refreshed=response.value.json()['children']
    attrs=next(group['children'] for group in refreshed if group.get('type')=='Attribute')
    assert attrs[0]['label']=='НаименованиеПолное'
    contents=obj.read_text(encoding='utf-8-sig')
    assert 'Вложенный реквизит' in contents
    assert contents.index('<Name>НаименованиеПолное</Name>') < contents.index('<Name>ЗагружаетсяИзИнтернета</Name>')
    tree.get_by_text('НаименованиеПолное',exact=True).first.click()
    expect(page.locator('#subject')).to_contain_text('Реквизит · НаименованиеПолное')
    page.click('#palette [data-key="Type"] .typeChoice')
    page.fill("#metadataLength", "57")
    page.click("#metadataDone")
    expect(page.locator("#metadataDialog")).not_to_be_visible()
    save()
    assert '<v8:Length>57</v8:Length>' in obj.read_text(encoding='utf-8-sig')
    section('Модуль объекта')
    expect(page.locator('.tab.active')).to_have_text('Валюты')
    expect(page.locator('#objectTabs [aria-selected=true]')).to_have_text('Модуль объекта')
    page.wait_for_selector('#editor .view-line')
    page.screenshot(path='.tools/edit-module.png')
    bsl=root/'Catalogs/Валюты/Ext/ObjectModule.bsl'
    raw=bsl.read_bytes()
    page.locator('#editor .view-lines').click(position={'x':24,'y':20})
    page.keyboard.press('Meta+ArrowUp' if sys.platform == 'darwin' else 'Control+Home')
    page.keyboard.insert_text('// проверка')
    page.keyboard.press('Enter')
    save()
    assert bsl.read_text(encoding='utf-8-sig').startswith('// проверка\n')
    assert bsl.read_bytes().startswith(b'\xef\xbb\xbf')==raw.startswith(b'\xef\xbb\xbf')
    page.evaluate("p=>window.openReference(p)", (catalog_forms/(form_name+".xml")).as_posix())
    page.wait_for_selector('#preview .field')
    page.locator('#preview .field').first.click()
    page.locator('#palette [data-key="DataPath"]').get_by_role("button", name="Перейти к реквизиту").click()
    expect(page.locator('#subject')).to_contain_text('Реквизит · НаименованиеПолное')
    expect(page.locator('#palette [data-key="Length"] button')).to_contain_text("57")
    page.locator('.tab').filter(has_text=form_name).first.click()
    expect(page.locator('#palette')).to_be_visible()
    page.screenshot(path='.tools/edit-form.png')
    form=root/catalog_forms/form_name/'Ext/Form.xml'
    initial=form.read_bytes()
    palette=page.locator('#palette')
    visible=palette.locator('[data-key="Visible"] input')
    width=palette.locator('[data-key="Width"] input')
    multi=palette.locator('[data-key="MultiLine"] select')
    expect(visible).to_be_checked()
    expect(width).to_have_value('0')
    expect(multi).to_have_value('auto')
    expect(palette.locator('[data-key="DefaultButton"]')).to_have_count(0)
    visible.uncheck()
    page.click('#undoDraft')
    expect(visible).to_be_checked()
    expect(page.locator('#save')).to_be_disabled()
    assert form.read_bytes()==initial
    first_input = page.locator('#preview .field .input').first
    original_height = first_input.bounding_box()['height']
    multi.select_option('true')
    page.wait_for_function("height => document.querySelector('#preview .field .input')?.getBoundingClientRect().height > height", arg=original_height)
    width.fill('28')
    visible.uncheck()
    save()
    expect(visible).not_to_be_checked()
    expect(multi).to_have_value('true')
    expect(width).to_have_value('28')
    fragment=form.read_bytes().split(b'<InputField ',1)[1].split(b'</InputField>',1)[0]
    assert fragment.index(b'<Visible>false') < fragment.index(b'<Width>28') < fragment.index(b'<MultiLine>true')
    assert b'<Enabled>' not in fragment and b'<AutoMaxWidth>' not in fragment
    palette.locator('[data-key="Visible"] .resetProperty').click()
    expect(visible).to_be_checked()
    palette.locator('[data-key="Width"] .resetProperty').click()
    expect(width).to_have_value('0')
    multi.select_option('auto')
    page.wait_for_function("height => document.querySelector('#preview .field .input')?.getBoundingClientRect().height === height", arg=original_height)
    save()
    expect(visible).to_be_checked()
    assert form.read_bytes()==initial
    control=page.locator('#palette [data-key="Title"] input, #palette [data-key="Title"] textarea')
    if not control.count():
        page.locator('#outline [data-ref="0"]').first.click()
    change('Title','Тестовое поле')
    expect(page.locator('#preview')).to_contain_text('Тестовое поле')
    page.click('#moveDown')
    save()
    assert 'Тестовое поле' in form.read_text(encoding='utf-8-sig')
    expect(page.locator('#preview .controlSelected').first).to_contain_text('Тестовое поле')
    page.locator('#outline [data-ref="0"]').first.click()
    page.locator(f'#palette [data-key="OnCreateAtServer"] button.openEvent[title*="{handler}"]').click()
    page.wait_for_function("h=>editor.getModel()?.getLineContent(editor.getPosition().lineNumber).includes(h)", arg=handler)
    expect(page.locator('.tab.active')).to_contain_text(form_name)
    expect(page.locator('#formModule')).to_have_attribute('aria-selected','true')
    page.keyboard.press('Meta+ArrowUp' if sys.platform == 'darwin' else 'Control+Home')
    page.keyboard.insert_text('// тест модуля формы\n')
    page.click('#formDesign')
    expect(page.locator('.tab.active.dirty')).to_have_count(1)
    expect(page.locator('#save')).to_be_disabled()
    page.click('#formModule')
    expect(page.locator('#save')).to_be_enabled()
    save()
    assert (form.parent/'Form/Module.bsl').read_text(encoding='utf-8-sig').startswith('// тест модуля формы')
    page.reload()
    page.wait_for_selector('.view-line')
    page.fill('#filter','Валюты')
    page.evaluate("p=>window.openReference(p)", (catalog_forms.parent.with_suffix(".xml")).as_posix())
    expect(page.locator('#palette [data-key="Comment"] :is(input,textarea)').first).to_have_value('Проверка <A> & Б')
    page.click('#subsystems')
    page.wait_for_selector('#subList input')
    page.fill('#subSearch','Валюты')
    page.locator('#subList .subRow[title="СтандартныеПодсистемы › Валюты"] input').check()
    page.click('#applySub')
    expect(tree.locator('.row:has(.Catalog)').get_by_text('Валюты',exact=True)).to_be_visible()
    page.click('#clearSub')
    page.fill('#filterProps','Комментарий')
    change('Comment','Проверка конфликта')
    external=obj.read_bytes()+b'\n'
    obj.write_bytes(external)
    page.click('#save')
    expect(page.locator('#status')).to_contain_text('изменён на диске')
    expect(page.locator('.tab.active.dirty')).to_have_count(1)
    assert obj.read_bytes()==external
    page.click('#undoDraft')
    expect(page.locator('.tab.active.dirty')).to_have_count(0)
    path='Catalogs/Валюты/Ext/ObjectModule.bsl'
    data=page.request.get(url+'/api/document',params={'path':path}).json()
    body=dict(path=path,text='abc',revision=data['revision'])
    bsl.write_bytes(raw)
    assert page.request.post(url+'/api/save',data=body).status==403
    headers={'Origin':url,'X-1C-Editor':'1'}
    assert page.request.post(url+'/api/save',headers=headers,data=body).status==409
    assert bsl.read_bytes()==raw
    assert page.request.post(url+'/api/save',headers=headers,data={**body,'path':'../bad.bsl'}).status==400
    assert not errors, errors
    browser.close()
    print('Editing OK')

with tempfile.TemporaryDirectory() as temp:
    source = Path(sys.argv[1]) if len(sys.argv)>1 else dump(Path(temp)/'source')
    root=Path(temp)/'src'
    for rel in ['Configuration.xml','Catalogs/Валюты.xml','Catalogs/Валюты','Subsystems','CommonAttributes',
                'Documents/СчетНаОплатуПокупателю.xml','Documents/СчетНаОплатуПокупателю']:
        f=source/rel
        (root/rel).parent.mkdir(exist_ok=True,parents=True)
        if f.is_dir(): shutil.copytree(f,root/rel)
        else: shutil.copyfile(f,root/rel)
    catalog_forms = Path("Catalogs/Валюты/Forms")
    form_name, main, handler = name(), name(), name()
    catalog = root / catalog_forms.parent.with_suffix(".xml")
    owner = catalog.read_text("utf-8-sig")
    prefix, closing, suffix = owner.rpartition("</ChildObjects>")
    assert closing
    catalog.write_text(prefix+f"<Form>{form_name}</Form>"+closing+suffix, encoding="utf-8-sig")
    write(root, catalog_forms / (form_name + ".xml"), descriptor("Form", form_name))
    write(root, catalog_forms / form_name / "Ext/Form.xml", f"""<Form version="2.20" xmlns:v8="v8">
        <Events><Event name="OnCreateAtServer">{handler}</Event></Events>
        <ChildItems><InputField name="{name()}" id="1"><DataPath>{main}.НаименованиеПолное</DataPath></InputField>
        <InputField name="{name()}" id="2"><DataPath>{main}.Code</DataPath></InputField></ChildItems>
        <Attributes><Attribute name="{main}" id="1"><Type><Type>cfg:CatalogObject.{catalog.stem}</Type></Type>
        <MainAttribute>true</MainAttribute></Attribute></Attributes></Form>""")
    write(root, catalog_forms / form_name / "Ext/Form/Module.bsl",
          f"&НаСервере\nПроцедура {handler}(Отказ, СтандартнаяОбработка)\nКонецПроцедуры\n")
    common=root/'CommonAttributes/КомментарийЯзык1.xml'
    xml=common.read_text(encoding='utf-8-sig')
    common.write_text(xml.replace('</Content>','''<xr:Item>
        <xr:Metadata>Document.СчетНаОплатуПокупателю</xr:Metadata><xr:Use>Use</xr:Use>
        <xr:ConditionalSeparation>Constant.ТестРазделения</xr:ConditionalSeparation>
        </xr:Item></Content>''',1),encoding='utf-8')
    proc=subprocess.Popen([sys.executable,'-I',str(reader),str(root),'--port','0'],stdout=subprocess.PIPE,text=True,env=dict(os.environ,ZCODE_DATA_BASE_DIR=str(Path(temp)/'profile'), ONEC_NO_LSP='1'))
    try:
        with sync_playwright() as pw: exercise(pw,root,proc.stdout.readline().strip().rstrip('/'))
    finally:
        proc.terminate()
        proc.wait()


