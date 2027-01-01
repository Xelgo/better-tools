"""Browser integration on an editable copy of real modules. Never sends a save request."""
import sys, subprocess, os, re, shutil, tempfile
from pathlib import Path
sys.path.insert(0,'.tools')
from playwright.sync_api import sync_playwright, expect

def check_query_hints(page):
    popup = page.locator('#queryHints')
    text = page.locator('#queryText')
    catalog = page.input_value('#filter')
    table = 'Справочник.' + catalog
    def hints(control, value):
        control.fill(value)
        control.press('Control+Space')
        expect(popup).to_be_visible()
    def option(name):
        return popup.get_by_role('option', name=name, exact=True)
    page.click('#queryPreview')
    hints(text, 'ВЫБРАТЬ * ИЗ Справочник.' + catalog[:3])
    expect(option(catalog).locator("svg.Catalog use")).to_have_count(1)
    option(catalog).click()
    expect(text).to_have_value('ВЫБРАТЬ * ИЗ ' + table)
    query = (f'ВЫБРАТЬ А.Код ИЗ {table} КАК А ЛЕВОЕ СОЕДИНЕНИЕ {table} КАК Б '
             f'ПО А.Код = Б.Код ЛЕВОЕ СОЕДИНЕНИЕ {table} КАК Вторая ПО А.Код = Вторая.Код')
    text.fill(query)
    page.click('#queryParse')
    expect(page.locator('#queryTables .qtable svg.Catalog')).to_have_count(3)
    field = page.locator('#querySelected .expr').first
    hints(field, 'подстр')
    option('ПОДСТРОКА').click()
    expect(field).to_have_value('ПОДСТРОКА()')
    assert field.evaluate('e=>e.selectionStart') == len('ПОДСТРОКА(')
    page.click('#queryEditField')
    area = page.locator('#querySub textarea').first
    hints(area, 'Б.')
    expect(option('Наименование').locator("svg.StandardAttribute")).to_have_count(1)
    option('Наименование').click()
    expect(area).to_have_value('Б.Наименование')
    page.locator('#querySub').get_by_text('ОК', exact=True).click()
    page.click('[data-page="joins"]')
    join = page.locator('#queryJoins [aria-label="Условие соединения"]').first
    hints(join, '')
    expect(option('Б.Код')).to_have_count(1)
    expect(option('Вторая.Код')).to_have_count(0)
    popup.get_by_role('button', name='Функции', exact=True).click()
    for name in ['ДЛИНАСТРОКИ', 'КВАРТАЛ', 'POW', 'КОЛИЧЕСТВО(РАЗЛИЧНЫЕ)', 'ЕСТЬNULL', 'ЗНАЧЕНИЕ']:
        expect(option(name)).to_have_count(1)
    page.keyboard.press('Escape')
    expect(popup).to_be_hidden()
    page.click('#queryWhereTab')
    where = page.locator('#queryWhere')
    hints(where, 'подстр')
    page.keyboard.press('Enter')
    expect(where).to_have_value('ПОДСТРОКА()')
    expect(text).to_have_value(re.compile('ГДЕ\\s+ПОДСТРОКА'))
    where.fill('Вторая')
    where.press('End')
    where.press('.')
    option('Код').click()
    expect(where).to_have_value('Вторая.Код')
    where.press('Control+a')
    page.locator('.qcodebar').get_by_text('Подсказки').click()
    popup.get_by_role('button', name='Функции', exact=True).click()
    option('ДЛИНАСТРОКИ').click()
    expect(where).to_have_value('ДЛИНАСТРОКИ(Вторая.Код)')
    hints(where, 'НАЧАЛОПЕРИОДА(&Дата, МЕС')
    expect(popup.locator('.qhSignature strong')).to_have_text('Период')
    option('МЕСЯЦ').click()
    expect(where).to_have_value('НАЧАЛОПЕРИОДА(&Дата, МЕСЯЦ')
    reference = page.evaluate("""label => bslContext.children(
        bslContext.group('Catalog').find(t=>t.label===label)
    ).find(f=>f.dataType==='СправочникСсылка.' + label)?.label""", catalog)
    assert reference
    hints(where, f'А.{reference}.Наим')
    option('Наименование').click()
    expect(where).to_have_value(f'А.{reference}.Наименование')
    # Defer one metadata expansion until the next expression already has its own results.
    page.evaluate("""() => {
        const read = bslContext.expandMetadata;
        bslContext.expandMetadata = node => {
            bslContext.expandMetadata = read;
            return new Promise(resolve => {window.releaseHint = () => resolve(read(node))});
        };
    }""")
    where.fill(f'А.{reference}.')
    where.press('Control+Space')
    page.wait_for_function("typeof window.releaseHint === 'function'")
    hints(where, 'ПОДСТР')
    page.evaluate("()=>window.releaseHint()")
    expect(option('ПОДСТРОКА')).to_have_count(1)
    expect(option('Наименование')).to_have_count(0)
    where.press('Escape')
    page.click('#queryPreview')
    hints(text, f'ВЫБРАТЬ * ИЗ {table} КАК Новая ГДЕ Новая.Наим')
    page.keyboard.press('Tab')
    expect(text).to_have_value(re.compile('Новая.Наименование$'))
    hints(text, 'ВЫБРАТЬ 1 КАК Столбец ПОМЕСТИТЬ ВТ; ВЫБРАТЬ * ИЗ ВТ КАК Т ГДЕ Т.')
    option('Столбец').click()
    expect(text).to_have_value(re.compile('Т.Столбец$'))
    text.fill(query)
    text.evaluate('(e,pos)=>e.setSelectionRange(pos,pos)', query.index('ПО А.Код') + 3)
    text.press('Control+Space')
    expect(option('Б.Код')).to_have_count(1)
    expect(option('Вторая.Код')).to_have_count(0)
    text.press('Escape')
    branches = f'ВЫБРАТЬ 1 ИЗ {table} КАК Старое ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ 1 ИЗ {table} КАК Новое'
    text.fill(branches)
    text.evaluate('(e,pos)=>e.setSelectionRange(pos,pos+1)', branches.rindex('1 ИЗ'))
    text.press('Control+Space')
    expect(option('Старое.Код')).to_have_count(0)
    option('Новое.Код').click()
    expect(text).to_have_value(branches.replace('1 ИЗ ' + table + ' КАК Новое', 'Новое.Код ИЗ ' + table + ' КАК Новое'))
    hints(text, 'ВЫБРАТЬ * ИЗ (ВЫБРАТЬ 1 КАК Поле) КАК Вложенный ГДЕ Вложенный.')
    option('Поле').click()
    expect(text).to_have_value(re.compile('Вложенный.Поле$'))
    for suffix in [' // Новая.', ' "Новая.']:
        text.fill('ВЫБРАТЬ' + suffix)
        text.press('Control+Space')
        expect(popup).to_be_hidden()
    page.click('#queryCancel')

def check(page,url,root):
    def open_query():
        page.evaluate("editor.focus()")
        page.keyboard.press("Control+Alt+q")

    page.set_default_timeout(11000)
    errors=[]
    page.on('pageerror', lambda exc: errors.append(exc.stack))
    page.route('**/api/save',lambda route:route.abort())
    page.goto(url)
    from clean_dump import open_module
    open_module(page)
    page.wait_for_selector('.view-line')
    page.fill('#filter','Валюты')
    tree=page.locator('#tree')
    tree.locator('.row:has(.Catalog)').get_by_text('Валюты',exact=True).click()
    page.wait_for_function("()=>active?.mode==='object' && active.ready && active.path.endsWith(document.querySelector('#filter').value+'.xml')")
    page.locator('#objectTabs').get_by_text('Модуль объекта',exact=True).click()
    expect(page.locator('#crumbs')).to_contain_text('Валюты')
    page.wait_for_selector('.view-line')
    expect(page.locator("#tools #queryBuilder, #tools #formatBuilder")).to_have_count(0)
    expect(page.locator("#tools #find")).to_be_visible()
    def suggest(text, name):
        page.evaluate("""s=>{editor.focus();editor.setPosition({lineNumber:1,column:1});
          editor.executeEdits('test',[{range:new monaco.Range(1,1,1,1),text:s+'\\n'}]);
          const lines=s.split('\\n');editor.setPosition({lineNumber:lines.length,column:lines.at(-1).length+1});
          editor.trigger('test','editor.action.triggerSuggest',{})}""",text)
        expect(page.locator('.suggest-widget.visible .monaco-list-row').filter(has_text=name).first).to_be_visible()
        page.screenshot(path='.tools/context-'+name+'.png')
        page.keyboard.press("Escape")
        page.keyboard.press('Control+z')
    suggest("ЭтотОбъект.Наим","НаименованиеПолное")
    suggest("ОбщегоНазначения.ЗначениеРеквизитаОбъек","ЗначениеРеквизитаОбъекта")
    page.evaluate("()=>{editor.focus();editor.setPosition({lineNumber:1,column:1})}")
    before=page.evaluate("editor.getValue()")
    open_query()
    check_query_hints(page)
    assert page.evaluate('editor.getValue()') == before
    open_query()
    modal=page.locator('#queryDialog')
    expect(modal).to_be_visible()
    page.fill('#querySearch','валюты')
    modal.get_by_text("Справочник.Валюты",exact=True).first.dblclick()
    for field in ['Ссылка','Наименование']:
        page.locator('#queryFields').get_by_text(field,exact=True).dblclick()
    page.click('#queryWhereTab')
    page.fill('#queryWhere','Валюты.Наименование <> "USD"')
    page.screenshot(path='.tools/query-where.png')
    page.click('#querySourcesTab')
    page.screenshot(path='.tools/query-sources.png')
    page.click('#queryApply')
    after=page.evaluate("editor.getValue()")
    assert 'Справочник.Валюты КАК Валюты' in after and '""USD""' in after and 'Валюты.Ссылка' in after
    page.evaluate("()=>editor.setPosition({lineNumber:3,column:4})")
    open_query()
    expect(page.locator('#queryWhere')).to_have_value('Валюты.Наименование <> "USD"')
    expect(page.locator('#querySelected .expr').last).to_have_value('Валюты.Наименование')
    page.click('#queryCancel')
    assert page.evaluate("editor.getValue()")==after
    page.keyboard.press('Control+z')
    assert page.evaluate("editor.getValue()")==before
    page.evaluate("()=>editor.setPosition({lineNumber:19,column:5})")
    page.keyboard.press("Control+Alt+q")
    expect(modal).to_be_visible()
    expect(page.locator('#queryText')).to_have_value(re.compile('ОБЪЕДИНИТЬ ВСЕ'))
    def tab(name):
        page.click(f'#queryTabs [data-page="{name}"]')
    tab("union")
    expect(page.locator('#queryUnion tbody tr')).to_have_count(1)
    page.locator('#queryUnion tbody input').first.fill('Символ')
    expect(page.locator('#queryText')).to_have_value(re.compile('КАК Символ\\s'))
    page.locator('#queryUnion input[type=checkbox]').first.check()
    assert "ОБЪЕДИНИТЬ ВСЕ" not in page.input_value('#queryText')
    page.locator('#queryUnion [title="Скопировать"]').click()
    expect(page.locator('#queryBranches button')).to_have_count(3)
    page.locator('#queryUnion [title="Убрать"]').first.click()
    expect(page.locator('#queryBranches button')).to_have_count(2)
    page.click('#queryNext')
    page.locator('#queryOrder button').first.click()
    ordered=page.input_value('#queryText')
    assert ordered.index("УПОРЯДОЧИТЬ ПО")>ordered.index("ОБЪЕДИНИТЬ")
    assert "Символ" in ordered.split('УПОРЯДОЧИТЬ ПО')[1]
    page.click('#queryBack')
    page.click('#queryCancel')
    assert page.evaluate("editor.getValue()")==before
    page.evaluate("()=>editor.setPosition({lineNumber:1,column:1})")
    open_query()
    page.fill('#querySearch','СчетНаОплатуПокупателю')
    modal.get_by_text('Документ.СчетНаОплатуПокупателю',exact=True).drag_to(page.locator('#queryTables'))
    fields=page.locator('#queryFields')
    fields.get_by_text('Номер',exact=True).drag_to(page.locator('#querySelected'))
    fields.get_by_text('Товары',exact=True).dblclick()
    page.locator('#querySub').get_by_text('Как отдельную таблицу',exact=True).click()
    fields.get_by_text('Количество',exact=True).dblclick()
    page.locator('#queryTables .qtable').last.drag_to(page.locator('#queryTables .qtable').first)
    expect(page.locator('#queryJoins input[aria-label="Условие соединения"]')).to_have_value('СчетНаОплатуПокупателю.Ссылка = Товары.Ссылка')
    page.locator('#queryJoins [title="Копировать условие"]').click()
    expect(page.locator('#queryJoins .predicate')).to_have_count(2)
    page.locator('#queryJoins [title="Удалить условие"]').last.click()
    page.locator('#queryJoins').get_by_text('Все справа',exact=True).click()
    expect(page.locator('#queryText')).to_have_value(re.compile('ПОЛНОЕ СОЕДИНЕНИЕ'))
    page.locator('#queryJoins').get_by_text('Все справа',exact=True).click()
    page.click('[data-page="group"]')
    page.locator('#queryGroups select').last.select_option('СУММА')
    page.click('[data-page="order"]')
    page.locator('#queryOrder button').first.click()
    page.locator('#queryOrder select').first.select_option('По убыванию')
    query=page.locator('#queryText').input_value()
    for part in ('ЛЕВОЕ СОЕДИНЕНИЕ Документ.СчетНаОплатуПокупателю.Товары','СУММА(Товары.Количество)','СГРУППИРОВАТЬ ПО','Номер УБЫВ'):
        assert part in query, query
    page.click('#queryApply')
    page.evaluate("()=>editor.setPosition({lineNumber:3,column:3})")
    open_query()
    expect(page.locator('#querySelected .expr')).to_have_count(2)
    expect(page.locator('#queryText')).to_have_value(query)
    page.click('#queryCancel')
    page.keyboard.press('Control+z')
    assert page.evaluate("editor.getValue()")==before
    manager=(root/'Documents/ПоступлениеНаРасчетныйСчет/Ext/ManagerModule.bsl').read_text(encoding='utf-8-sig')
    at=manager.index('ПОМЕСТИТЬ РасшифровкаПлатежа')
    literal=manager[manager.rindex('"ВЫБРАТЬ',0,at):manager.index('";',at)+1]
    page.evaluate("""s=>{editor.executeEdits('example',[{range:new monaco.Range(1,1,1,1),text:s+';\\n'}]);editor.setPosition({lineNumber:2,column:5})}""",literal)
    open_query()
    expect(page.locator('#querySelected .expr')).to_have_count(12)
    page.screenshot(path='.tools/query-bank.png')
    fields.locator('[title="Раскрыть Ссылка"]').click()
    fields.get_by_text("Ссылка.Организация",exact=True).dblclick()
    expect(page.locator('#querySelected .expr')).to_have_count(12)
    fields.get_by_text("Ссылка.Номер",exact=True).dblclick()
    expect(page.locator('#querySelected .expr')).to_have_count(13)
    page.locator('#querySelected [title="Убрать"]').last.evaluate('b=>b.click()')
    for key in ['joins','group','where','extra','union','index','builder','batch']:
        tab(key)
        page.screenshot(path=f'.tools/query-{key}.png')
    tab('index')
    page.locator('#queryIndex').get_by_text('Дата',exact=True).first.dblclick()
    page.locator('#queryIndex input[type=checkbox]').first.check()
    expect(page.locator('#queryText')).to_have_value(re.compile('Дата УНИКАЛЬНО'))
    page.locator('#queryIndex input[type=checkbox]').first.uncheck()
    page.locator('#queryIndex .qpanel [title="Добавить"]').click()
    page.locator('#queryIndex').get_by_text('Сумма',exact=True).first.dblclick()
    expect(page.locator('#queryText')).to_have_value(re.compile('ИНДЕКСИРОВАТЬ ПО НАБОРАМ'))
    expect(page.locator('#queryText')).to_have_value(re.compile(r'НАБОРАМ\s*\(\s*\(Дата\),\s*\(Сумма\)\s*\)'))
    tab('union')
    page.locator('#queryUnion [title="Скопировать"]').click()
    joined=page.input_value('#queryText')
    assert joined.count('ПОМЕСТИТЬ ')==1 and joined.index('ОБЪЕДИНИТЬ')<joined.index('ИНДЕКСИРОВАТЬ')
    page.click('#queryPreview')
    page.fill('#queryText',joined.replace('ОБЪЕДИНИТЬ ВСЕ','ОБЪЕДИНИТЬ'))
    page.click('#queryParse')
    expect(page.locator('#queryBranches button')).to_have_count(2)
    tab('union')
    page.locator('#queryUnion [title="Убрать"]').first.click()
    tab('batch')
    page.click('#queryBatchAdd')
    tab('sources')
    page.fill('#querySearch','РасшифровкаПлатежа')
    page.locator('#queryCatalog').get_by_text('РасшифровкаПлатежа',exact=True).dblclick()
    fields.get_by_text('Сумма',exact=True).dblclick()
    actual=page.input_value('#queryText')
    for part in ['ПОМЕСТИТЬ РасшифровкаПлатежа','СУММА(ТаблицаДокумента.СуммаПлатежа)','&ДокументОснование','ИНДЕКСИРОВАТЬ ПО','РасшифровкаПлатежа.Сумма',';']:
        assert part in actual,actual
    page.click('#queryApply')
    page.evaluate("()=>editor.setPosition({lineNumber:3,column:3})")
    open_query()
    expect(page.locator('#queryRail button')).to_have_count(2)
    tab('index')
    expect(page.locator('#queryIndex .qpanel .qline')).to_have_count(2)
    tab('group')
    page.get_by_text('Использовать несколько группировок',exact=True).click()
    expect(page.locator('#queryText')).to_have_value(re.compile('ГРУППИРУЮЩИМ НАБОРАМ'))
    page.click('#queryPreview')
    page.fill('#queryText',page.input_value('#queryText').replace('&ДокументОснование','&Основание'))
    page.click('#queryParse')
    expect(page.locator('#queryRail button')).to_have_count(2)
    page.click('#queryCancel')
    page.keyboard.press('Control+z')
    page.keyboard.press('Control+z')
    assert page.evaluate("editor.getValue()")==before
    page.evaluate("()=>editor.setPosition({lineNumber:1,column:1})")
    open_query()
    page.fill('#querySearch','Справочник.Валюты')
    page.locator('#querySourceActions button').first.click()
    fields.get_by_text('Наименование',exact=True).click()
    page.locator('#queryFieldActions button').first.click()
    page.click('#queryRename')
    page.locator('#querySub textarea').last.fill('Вал')
    page.locator('#querySub').get_by_text('ОК',exact=True).click()
    tab('where')
    page.select_option('#queryOperand','Вал.Код')
    page.click('#queryAddFilter')
    page.locator('#queryCriteria [title="Копировать условие"]').click()
    page.locator('#queryCriteria [title="Удалить условие"]').last.click()
    page.locator('#queryCriteria [aria-label="Правое выражение"]').fill('&КодВалюты')
    page.locator('#queryCriteria [title="Произвольное условие"]').check()
    expect(page.locator('#queryCriteria [aria-label="Условие"]')).to_have_value('Вал.Код = &КодВалюты')
    page.locator('#queryCriteria [title="Произвольное условие"]').uncheck()
    expect(page.locator('#queryCriteria [aria-label="Правое выражение"]')).to_have_value('&КодВалюты')
    tab('extra')
    for control in ['#queryLimit','#queryAllowed','#queryDistinct']:
        page.check(control)
    page.fill('#queryTop','15')
    tab('builder')
    page.locator('#queryReport .dual button').first.dblclick()
    page.locator('#queryReport [title="Включить дочерние поля"]').check()
    page.locator('#queryReport [placeholder="Псевдоним"]').fill('Описание')
    for caption in ['Таблицы','Условия','Порядок','Итоги','Поля']:
        page.locator('#queryReport .qbar').first.get_by_text(caption,exact=True).click()
    tab('totals')
    page.locator('#queryTotals').get_by_text('Общие',exact=True).click()
    page.click('#queryPreview')
    generated=page.input_value('#queryText')
    for text in ['РАЗРЕШЕННЫЕ РАЗЛИЧНЫЕ ПЕРВЫЕ 15','Вал.Наименование','&КодВалюты','{ВЫБРАТЬ','Наименование.* КАК Описание','ИТОГИ ПО ОБЩИЕ']:
        assert text in generated,generated
    page.fill('#queryText',generated.replace('15','10'))
    page.click('#queryParse')
    expect(page.locator('#queryTabs')).to_be_visible()
    page.click('#queryHelp')
    page.locator('#querySub').get_by_text('Закрыть',exact=True).click()
    page.click('#queryCancel')
    assert page.evaluate("editor.getValue()")==before
    open_query()
    page.click('#queryExternal')
    page.locator('#querySub textarea').last.fill('Код, Представление')
    page.locator('#querySub').get_by_text('ОК',exact=True).click()
    fields.get_by_text('Код',exact=True).dblclick()
    page.click('#queryNested')
    page.locator('#querySub').get_by_text('ОК',exact=True).click()
    page.click('#queryUnused')
    expect(page.locator('#queryTables .qtable')).to_have_count(1)
    page.click('#queryCancel')
    open_query()
    page.click('#queryNested')
    page.locator('#querySub').get_by_text('ОК',exact=True).click()
    fields.get_by_text('Значение',exact=True).dblclick()
    tab('extra')
    page.locator('#queryModes [value="ПОМЕСТИТЬ"]').check()
    page.locator('#queryModes [placeholder]').fill('ВТ')
    tab('batch')
    page.locator('#queryBatch [title="Скопировать"]').click()
    tab('extra')
    page.locator('#queryModes [value="ДОБАВИТЬ"]').check()
    tab('batch')
    page.click('#queryBatchAdd')
    tab('extra')
    page.locator('#queryModes [value="УНИЧТОЖИТЬ"]').check()
    page.locator('#queryModes [placeholder]').fill('ВТ')
    packet=page.input_value('#queryText')
    assert 'ПОМЕСТИТЬ ВТ' in packet and 'ДОБАВИТЬ ВТ' in packet and packet.endswith('УНИЧТОЖИТЬ ВТ'),packet
    page.click('#queryPreview')
    page.fill('#queryText',packet.replace(';\n\n',';\n/////////////////////////////\n')+';')
    page.click('#queryParse')
    expect(page.locator('#queryRail button')).to_have_count(3)
    fields.get_by_text('Значение',exact=True).dblclick()
    page.click('#queryPreview')
    unsupported="ВЫБРАТЬ Код ИЗ Неизвестная.Таблица // сохранить"
    page.fill('#queryText',unsupported)
    page.click('#queryParse')
    expect(page.locator('#queryText')).to_have_value(unsupported)
    expect(page.locator('#queryTabs')).to_be_hidden()
    page.click('#queryCancel')
    assert page.evaluate('editor.getValue()')==before
    if not os.getenv('ONEC_NO_LSP'):
        page.wait_for_selector('#bslStatus[data-state="ready"]',timeout=120000)
        suggest("Процедура Пример()\n    ТестовыйЗапрос = Новый Запрос;\n    ТестовыйЗапрос.Устан","УстановитьПараметр")
        suggest("ОбщегоНазначения.ЗначениеРеквизитаОбъек","ЗначениеРеквизитаОбъекта")
        suggest("ЭтотОбъект.Наим","НаименованиеПолное")
        suggest("Процедура Пример()\n    Справочники.Валюты.НайтиПоК","НайтиПоКоду")
        hint=page.evaluate("""async()=> {
          const m=editor.getModel(), v=m.getValue();
          const line='    ТестовыйЗапрос.УстановитьПараметр(';
          editor.executeEdits('test',[{range:new monaco.Range(1,1,1,1),
            text:'Процедура Тест()\\n    ТестовыйЗапрос = Новый Запрос;\\n'+line+'"Ключ", 1);\\nКонецПроцедуры\\n'}]);
          const token={isCancellationRequested:false};
          const sig=await bslContext.signature(m,{lineNumber:3,column:line.length+1},token);
          const doc=await bslContext.hover(m,{lineNumber:3,column:25},token);
          return [sig?.value.signatures[0].label,doc?.contents[0].value.slice(0,90)];
        }""")
        print("Hints",hint)
        assert hint[0] and hint[1],hint
    page.fill('#filter','ПоступлениеНаРасчетныйСчет')
    owner=tree.locator('.row:has(.Document) .label:has(mark)').filter(has_text=re.compile('^ПоступлениеНаРасчетныйСчет$')).first
    owner.click()
    page.wait_for_function("()=>active?.mode==='object' && active.ready && active.path.endsWith(document.querySelector('#filter').value+'.xml')")
    page.locator('#objectTabs').get_by_text("Модуль менеджера",exact=True).click()
    expect(page.locator('#crumbs')).to_contain_text('ПоступлениеНаРасчетныйСчет')
    page.wait_for_function("()=>editor.getValue().includes('ПОМЕСТИТЬ РасшифровкаПлатежа')")
    original=page.evaluate("""()=>{const m=editor.getModel();const v=m.getValue();
      editor.focus();editor.setPosition(m.getPositionAt(v.indexOf('ПОМЕСТИТЬ РасшифровкаПлатежа')));
      return v}""")
    page.keyboard.press('Control+Alt+q')
    expect(page.locator('#querySelected .expr')).to_have_count(12)
    page.screenshot(path='.tools/query-manager.png')
    page.click('#queryApply')
    assert page.evaluate('editor.getValue()')==original

    name='СверкаСФНСПоИмущественнымНалогам'
    page.fill('#filter',name)
    owner=tree.locator('.row:has(.Document) .label:has(mark)').filter(has_text=name).first
    owner.click()
    page.wait_for_function("()=>active?.mode==='object' && active.ready && active.path.endsWith(document.querySelector('#filter').value+'.xml')")
    page.locator('#objectTabs').get_by_text("Модуль объекта",exact=True).click()
    page.wait_for_function("()=>editor.getValue().includes('ПОМЕСТИТЬ ДатыПрекращенияРасчета')")
    original=page.evaluate("""()=>{const m=editor.getModel(), v=m.getValue();
      editor.focus();editor.setPosition(m.getPositionAt(v.indexOf('ПОМЕСТИТЬ ДатыПрекращенияРасчета')));
      return v}""")
    page.keyboard.press('Control+Alt+q')
    rail=page.locator('#queryRail button')
    expect(rail).to_have_count(6)
    expect(page.locator('#queryBranches button')).to_have_count(2)
    expect(page.locator('#querySelected .expr')).to_have_count(16)
    rail.nth(2).click()
    expect(page.locator('#queryBranches')).to_be_hidden()
    for field in ['ОсновноеСредство','ДатаСведений','ДатаПрекращенияРасчета']:
        expect(fields.get_by_text(field,exact=True)).to_be_visible()
    rail.last.click()
    expect(page.locator('#querySelected .expr')).to_have_count(19)
    tab('totals')
    totals=page.locator('#queryTotals textarea')
    expect(totals).to_have_value(re.compile(r'СУММА\(СуммаНалога\)[\s\S]+ПО\s+КлючГруппировки'))
    page.click('#queryApply')
    assert page.evaluate('editor.getValue()')==original
    open_query()
    expect(rail).to_have_count(6)
    rail.last.click()
    tab('totals')
    totals.fill(totals.input_value().replace('МИНИМУМ(Порядок)','МАКСИМУМ(Порядок)'))
    edited=page.input_value('#queryText')
    assert edited.count('\n\n////')==5 and 'МАКСИМУМ(Порядок)' in edited
    page.click('#queryPreview')
    page.fill('#queryText',edited+';')
    page.click('#queryParse')
    expect(rail).to_have_count(6)
    expect(page.locator('#queryTabs')).to_be_visible()
    page.click('#queryCancel')
    assert page.evaluate('editor.getValue()')==original
    assert not errors,errors
    print('Editor context and query OK')

def run(root, profile):
    server=subprocess.Popen([sys.executable,'-I','-B','ide/packages/desktop/one-c/app.py',root,'--port','0'],
                            stdout=subprocess.PIPE,text=True,env=dict(os.environ,ZCODE_DATA_BASE_DIR=str(profile)))
    try:
        url=server.stdout.readline().strip()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            check(browser.new_page(viewport={'width':1550,'height':970}),url,root)
            browser.close()
    finally:
        server.terminate()
        server.wait()

if __name__=='__main__':
    source = Path(sys.argv[1] if len(sys.argv)>1 else "E:/ForZCode/cf")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)/"Example"
        # The original delivery may be locked. Keep all edits and local settings in a disposable export.
        for name in ["Configuration.xml","Catalogs/ДоговорыКонтрагентов.xml",
                     "InformationRegisters/РасчетНалогаНаИмущество.xml",
                     "InformationRegisters/РасчетНалогаНаИмуществоПоКадастровойСтоимости.xml",
                     "InformationRegisters/СтавкиНалогаНаИмуществоПоОтдельнымОсновнымСредствам.xml",
                     "Catalogs/Валюты","Documents/СчетНаОплатуПокупателю",
                     "Documents/СверкаСФНСПоИмущественнымНалогам","Documents/ПоступлениеНаРасчетныйСчет",
                     "CommonModules/ОбщегоНазначения"]:
            target = root/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile((source/name).with_suffix(".xml"),target.with_suffix(".xml"))
            if not target.suffix:
                shutil.copytree(source/name,target)
        run(root, Path(folder)/"profile")
