"""Support round trips and UI checks on an isolated fragment of a Designer dump."""
import os, sys, subprocess, tempfile
from pathlib import Path
from unittest.mock import Mock, patch
sys.path[:0] = ['.tools', 'ZCode/packages/desktop/one-c']
from playwright.sync_api import sync_playwright, expect
from app import Dump, document, save, save_support, Conflict
from bsl_service import LanguageServer, project_files
from metadata import Support

from clean_dump import launch, open_support
from check_forms import descriptor, name, project, write
from metadata import xml

rules = 'Ext/ParentConfigurations.bin'
mod = '/Ext/ObjectModule.bsl'


def support_fixture(root):
    locked_doc, locked_form, supplier = name(), name(), name()
    data = project(root)
    base = "Documents/" + data["doc"]
    initial = "Documents/" + locked_doc
    form = data["path"]
    locked = base + "/Forms/" + locked_form
    cfg = xml(root/"Configuration.xml")[0]
    write(root, "Configuration.xml", descriptor("Configuration", cfg.findtext("Properties/Name"),
          f'<Document>{locked_doc}</Document><Document>{data["doc"]}</Document>'))
    write(root, initial+".xml", descriptor("Document", locked_doc))
    write(root, initial+mod, "// locked")
    write(root, "Ext/SessionModule.bsl", "// session")
    owner = (root/(base+".xml")).read_text("utf-8-sig")
    write(root, base+".xml", owner.replace("</ChildObjects></Document>",
          f"<Form>{locked_form}</Form></ChildObjects></Document>"))
    write(root, locked+".xml", descriptor("Form", locked_form))
    write(root, locked+"/Ext/Form.xml", f'<Form version="2.20"><ChildItems><InputField name="{name()}" id="1"/></ChildItems></Form>')
    write(root, locked+"/Ext/Form/Module.bsl", "// locked")
    (root/(base+"/Ext/ManagerModule.bsl")).unlink()
    rows = []
    for file, mode in [("Configuration",0), (initial,0), (base,1), (form,1), (locked,0)]:
        obj = xml(root/(file+".xml"))[0]
        prefix = obj.tag+"."+obj.findtext("Properties/Name")
        if obj.tag == "Form":
            prefix = "Document."+data["doc"]+"."+prefix
        rows.append((obj.get("uuid"),prefix,mode))
        if file == base:
            for child in obj.findall("ChildObjects/*[@uuid]"):
                rows.append((child.get("uuid"),prefix+"."+child.tag+"."+child.findtext("Properties/Name"),0))
    key = rows[0][0]
    entries = "".join(f"{mode},0,{uid},{uid}," for uid,_,mode in rows)
    write(root, rules, f'{{6,0,1,{key},0,{key},"1.0","Vendor","{supplier}",{len(rows)},' +
          entries + '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}')
    index = "<ConfigDumpInfo>" + "".join(f'<Metadata id="{uid}" name="{key}"/>' for uid,key,_ in rows) + "</ConfigDumpInfo>"
    return base, initial, form, locked, supplier, index


def reject(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return
    raise AssertionError('expected rejection')

def closed_delivery():
    # A standalone distributive with a single rule suffices to exercise the global edit check.
    key="11111111-1111-1111-1111-111111111111"
    return (f'{{6,1,1,{key},1,{key},"1.0","1С","Пример",1,1,0,{key},{key},'
            '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}').encode()

def check_format():
    a='11111111-1111-1111-1111-111111111111'
    b='22222222-2222-2222-2222-222222222222'
    def sample(state,storage,warning,policy=0):
        return (f'{{6,{state},1,{a},{storage},{b},"1.0","Фирма ""1С""","Пример",1,'
                f'1,{policy},{a},{b},0,1,"ключ,1",1,{b},0,1,1,{a},0,0,{warning},0,1,0,1,1,1,1,1}}').encode()
    for state in [0,1]:
        for storage in [0,1]:
            for warning in [0,1,2]:
                raw=sample(state,storage,warning)
                s=Support(raw)
                assert s.locked == (state==1 and warning==0)
                assert s.store_mode == ('Self' if storage else 'File')
                assert s.parent_ids[a]==b
                if s.locked:
                    reject(lambda: s.rewrite({a:0}))
                else:
                    out=s.rewrite({a:0})
                    assert sum(x!=y for x,y in zip(out,raw,strict=True))==1
                    assert Support(out).mode(a)==0
    reject(lambda: Support(sample(0,0,0)[:-5]))
    reject(lambda: Support(sample(0,0,0,2)).rewrite({a:1}))
    reject(lambda: Support(sample(1,1,0,2)).enable_editing(a))
    reject(lambda: Support(sample(1,1,0)).enable_editing(b))
    for storage in (0,1):
        raw=sample(1,storage,0)
        assert Support(raw).enable_editing(a)==sample(0,0,0)

def check(root):
    dump = Dump(root)
    def read(rel):
        return document(dump, rel, (root/rel).read_bytes())
    def edit(**kw):
        return save_support(dump, dict(revision=dump.support.revision, **kw))
    original = (root/rules).read_bytes()
    assert read('Configuration.xml')['support']==0
    assert read(initial+mod)['support']==0
    assert read(base+mod)['support']==1
    assert read(form+'/Ext/Form/Module.bsl')['support']==1
    assert read(locked+'/Ext/Form.xml')['support']==0
    locked_path = locked+'/Ext/Form.xml'
    locked_doc = read(locked_path)
    omitted = next(p for n in locked_doc['nodes'] for p in n['props']
                   if p.get('implicit') and p['kind']=='bool')
    reject(lambda: save(dump, dict(path=locked_path, revision=locked_doc['revision'],
                                    changes={omitted['id']: 'false' if omitted['value']=='true' else 'true'})))
    assert read(locked+'/Ext/Form/Module.bsl')['support']==0
    assert read('Ext/SessionModule.bsl')['support']==0
    assert any(row[1]==f"Document.{Path(base).name}.Form.{Path(form).name}" for row in dump.support_details()['rows'])
    doc = read(base+'.xml')
    attr = next(n for n in doc['nodes'] if n['kind']=='Attribute')
    assert attr['support']==0
    comment = next(p for p in attr['props'] if p['key']=='Comment')
    reject(lambda: save(dump,dict(path=base+'.xml',revision=doc['revision'],changes={comment['id']:'x'})))
    for rel in (initial+mod, initial+'.xml',locked+'/Ext/Form.xml'):
        reject(lambda: save(dump,dict(path=rel,revision=read(rel)['revision'],changes={},text='x')))
    ls = LanguageServer(dump)
    ls.state, ls.diagnostics = 'ready', True
    ls._sync = Mock(side_effect=AssertionError('vendor BSL reached LSP'))
    for action in ['diagnostic','checkFile']:
        assert ls.assist(dict(action=action,path=initial+mod,text=''))['skipped']
    assert set(ls.assist(dict(action='projectFiles'))['paths']) == {base+mod,form+'/Ext/Form/Module.bsl'}
    uid = read(base+mod)['supportId']
    attr_id=attr['supportId']
    edit(locked=False,changes={uid:0, attr_id:1})
    assert next(n for n in read(base+'.xml')['nodes'] if n['id']==attr['id'])['support']==0
    reject(lambda: save(dump,dict(path=base+'.xml',revision=doc['revision'],changes={comment['id']:'x'})))
    edit(locked=False,changes={uid:1, attr_id:0})
    rev = dump.support.revision
    reject(lambda: edit(locked=False,changes={uid:5}))
    edit(locked=False,changes={uid:2})
    assert read(base+mod)['support']==2
    assert sum(x!=y for x,y in zip(original,(root/rules).read_bytes(),strict=True))==1
    reject(lambda: save_support(dump,dict(revision=rev,locked=False,changes={uid:1})),Conflict)
    reject(lambda: edit(locked=True, changes={}))
    reject(lambda: edit(storeMode='Self',changes={uid:1}))
    reject(lambda: edit(fileState='Distributive',changes={uid:1}))
    edit(changes={uid:1})
    assert (root/rules).read_bytes()==original
    assert any(p.read_bytes()==original for p in (root/'.metadata/BetterTools/projects').glob('**/support/*.bin'))
    file=root/'Ext/ParentConfigurations'/(supplier+'.cf')
    assert not dump.support_details()['sourceFound']
    file.parent.mkdir(exist_ok=True)
    file.write_bytes(b'test fixture')
    assert dump.support_details()['sourceFound']
    file.unlink()
    initial_bin=closed_delivery()
    (root/rules).write_bytes(initial_bin)
    assert dump.support.locked and dump.support.store_mode=='Self'
    assert read(base+mod)['support']==0 and not list(project_files(dump))
    reject(lambda: edit(locked=False,changes={uid:1}))
    request=dict(revision=dump.support.revision,action="enableEditing")
    reject(lambda: save_support(dump,dict(request,changes={uid:1}),root))
    reject(lambda: save_support(dump,request,root))
    assert (root/rules).read_bytes()==initial_bin
    closed = original.replace(b'{6,0,1,', b'{6,1,1,',1)
    parts = closed.split(b',',5)
    parts[4] = b'1'
    closed = b','.join(parts)
    (root/rules).write_bytes(closed)
    reject(lambda: save_support(dump,request,root),Conflict)
    target=root/'Ext/ParentConfigurations'/(supplier+'.cf')
    def build(folder, source, data, cf):
        cf.write_bytes(b'original')
    with patch('standalone.prepare_supplier',side_effect=build):
        def enable():
            return save_support(dump,dict(revision=dump.support.revision,action='enableEditing'),root)
        target.write_bytes(b'existing')
        reject(enable)
        assert target.read_bytes()==b'existing'
        target.unlink()
        with patch('standalone.prepare_supplier',side_effect=ValueError('invalid CF')):
            reject(enable)
        assert not target.exists() and (root/rules).read_bytes()==closed
        with patch('app.os.replace',side_effect=OSError('busy')):
            reject(enable,OSError)
        assert not target.exists() and (root/rules).read_bytes()==closed
        cfg=root/'Configuration.xml'
        original_cfg=cfg.read_bytes()
        def change_root(*args):
            build(*args)
            write(root,'Configuration.xml',descriptor('Configuration',name()))
        with patch('standalone.prepare_supplier',side_effect=change_root):
            reject(enable,Conflict)
        assert not target.exists() and (root/rules).read_bytes()==closed
        cfg.write_bytes(original_cfg)
        result=enable()
        assert target.read_bytes()==b'original' and Path(result['backup']).read_bytes()==closed
        root_id=xml(root/'Configuration.xml')[0].get('uuid')
        assert result['editableModes']=={root_id:1}
        expected=bytearray(original)
        for key,(_,_,pos) in Support(original).rules.items():
            expected[pos]=ord('1') if key==root_id else ord('0')
        assert (root/rules).read_bytes()==expected
        assert read('Configuration.xml')['support']==read('Ext/SessionModule.bsl')['support']==1
        for path in (base+mod,initial+mod,form+'/Ext/Form/Module.bsl',locked+'/Ext/Form.xml'):
            assert read(path)['support']==0
        assert list(project_files(Dump(root)))==['Ext/SessionModule.bsl']
        reject(lambda: save(dump,dict(path=base+mod,revision=read(base+mod)['revision'],text='// draft')))
        reject(enable)
        edit(changes={uid:1})
        assert read(base+mod)['support']==1 and read(form+'/Ext/Form/Module.bsl')['support']==0
        assert read(initial+mod)['support']==0
        target.unlink()
    (root/rules).write_bytes(b'{6,0,1,')
    assert read(base+mod)['support']==0
    (root/rules).write_bytes(original)

def browser_check(root):
    proc=subprocess.Popen([sys.executable,'-I','-B','ZCode/packages/desktop/one-c/app.py',root,'--port','0'],
                          stdout=subprocess.PIPE,text=True)
    try:
        url=proc.stdout.readline().strip()
        with sync_playwright() as pw:
            browser=launch(pw, headless=True)
            page=browser.new_page(viewport={'width':1440,'height':900})
            errors, calls = [], []
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('request',lambda r:calls.append(r.post_data_json) if r.url.endswith('/api/bsl') else None)
            page.goto(url)
            from clean_dump import open_module
            open_module(page, initial + mod)
            page.wait_for_selector("#editor .view-line")
            page.wait_for_function('active?.ready && active.mode==="bsl"')
            assert page.evaluate('editor.getOption(monaco.editor.EditorOption.readOnly)')
            # Startup probes the project even when the first module is locked.
            page.evaluate("() => bslContext.ensureStarted()")
            assert all(r["action"] == "status" and r["path"] == "Configuration.xml" for r in calls), calls
            calls.clear()
            expect(page.locator('#tree .row:has(.Configuration) .supportIcon.rule0 .padlock')).to_be_visible()
            page.locator('#tree').evaluate('tree => tree.scrollTop = 0')
            expect(page.locator('#tree .row:has(.Configuration) .supportIcon.rule0')).to_have_attribute(
                'aria-label', 'Не редактируется')
            def open_node(path,mode):
                page.evaluate('async ([p,m])=>{const n=await resolveFileNode(p);await expand(n);await show(n,m)}',[path,mode])
            open_node(initial+'.xml','object')
            expect(page.locator('#objectPage [data-key="Comment"] textarea')).to_be_disabled()
            open_node(locked+'.xml','form')
            assert page.evaluate('active.support===0 && active.doc.nodes.every(n=>n.support===0)')
            page.evaluate('showInspector(true);paintPalette(active)')
            expect(page.locator('#palette :is(input,textarea,select):enabled')).to_have_count(0)
            expect(page.locator('#moveUp')).to_be_disabled()
            expect(page.locator('#moveDown')).to_be_disabled()
            open_node(base+'.xml','object')
            page.evaluate("""() => {
                const table = active.n.children.find(g => g.type === 'TabularSection').children[0];
                if (table.support !== 0 || !active.support) throw Error("Expected a locked section");
                locate(table);
                tree.focus();
            }""")
            page.keyboard.press("Insert")
            expect(page.locator("#metadataDialog")).to_be_visible()
            expect(page.locator("#metadataKind")).to_have_value("TabularSection")
            expect(page.locator("#metadataDone")).to_be_enabled()
            page.keyboard.press("Escape")
            comment = page.locator('#objectPage [data-key="Comment"] textarea')
            expect(comment).to_be_enabled()
            before = (root/(base+'.xml')).read_bytes()
            comment.fill('Черновик')
            comment.blur()
            page.evaluate('''() => {
                window.card = active;
                window.branchNode = active.n;
                window.originalRevision = active.revision;
                locate(active.n);
                paint();
            }''')
            assert page.evaluate('card.dirty')
            row = page.locator('#tree .row').filter(has=page.locator('.label',has_text=Path(base).name))
            expect(row.locator('.supportIcon.rule1')).to_be_visible()
            open_support(page)
            page.wait_for_selector('#supportRows select')
            expect(page.locator('#supplierSource')).to_contain_text(supplier+'.cf')
            expect(page.locator('#supplierSource')).to_contain_text('не найден')
            expect(page.locator('#supportGate')).to_have_count(0)
            expect(page.locator('#supportEnable')).to_be_hidden()
            page.fill('#supportSearch',Path(base).name)
            page.select_option('#supportFilter','1')
            expect(page.locator('#supportRows select')).to_have_count(2)
            expect(page.locator('#supportRows .supportIcon.rule1')).to_have_count(2)
            expect(page.locator('#supportRows .padlock')).to_have_count(0)
            page.locator('#supportRows select').first.select_option('2')
            page.select_option('#supportFilter','changed')
            expect(page.locator('#supportRows .supportIcon.rule2')).to_have_count(1)
            page.click('#supportUndo')
            page.select_option('#supportFilter','1')
            page.screenshot(path='.tools/support-editor.png')
            page.check('#supportChildren')
            page.locator('#supportRows select').first.select_option('0')
            expect(page.locator('#supportChanges')).to_contain_text('2')
            page.select_option('#supportFilter','changed')
            expect(page.locator('#supportRows .padlock')).to_have_count(2)
            page.click('#supportUndo')
            page.select_option('#supportFilter','1')
            page.uncheck('#supportChildren')
            page.locator('#supportRows select').first.select_option('0')
            page.click('#supportChanges')
            expect(page.locator('#supportRows select')).to_have_count(1)
            def apply_rules():
                page.click('#supportSave')
                page.click('dialog.question .yes')
                expect(page.locator('#supportDialog')).to_be_hidden()
            original_rules = (root/rules).read_bytes()
            (root/rules).write_bytes(closed_delivery())
            page.click('#supportSave')
            page.click('dialog.question .yes')
            expect(page.locator('#supportNote')).to_contain_text('изменились на диске')
            assert page.evaluate('active===card && card.dirty && card.support===1 && supportEditor.dirty()')
            expect(row.locator('.supportIcon.rule1')).to_be_visible()
            (root/rules).write_bytes(original_rules)
            apply_rules()
            assert page.evaluate('''active===card && card.n===branchNode && card.dirty &&
                card.revision===originalRevision && card.doc.support===0 &&
                card.doc.nodes.every(n=>n.support===0) && card.n.children.find(n=>n.kind==="bsl").support===0''')
            expect(row.locator('.supportIcon.rule0')).to_be_visible()
            expect(comment).to_be_disabled()
            expect(comment).to_have_value('Черновик')
            expect(page.locator('#save')).to_be_disabled()
            assert (root/(base+'.xml')).read_bytes()==before
            assert page.evaluate('p=>walkTree(card.n.children,n=>n.path===p).support===1',form+'.xml')
            assert not calls, calls
            open_support(page)
            page.wait_for_selector('#supportRows select')
            expect(page.locator('#supportSave')).to_be_disabled()
            page.click('#supportCancel')
            def set_rule(uid,mode):
                page.evaluate('id=>supportEditor.open(id)',uid)
                page.locator('#supportRows select').select_option(str(mode))
                apply_rules()
            uid=page.evaluate('card.supportId')
            set_rule(uid,1)
            expect(comment).to_be_enabled()
            expect(comment).to_have_value('Черновик')
            expect(page.locator('#save')).to_be_enabled()
            assert page.evaluate('card.doc.nodes.some(n=>n.kind==="Attribute" && n.support===0)')
            page.evaluate('async p=>{await show(await resolveFileNode(p))}',base+mod)
            page.evaluate('''() => {
                window.codeTab=active;
                window.draftModel=active.model;
                editor.executeEdits("test",[{range:new monaco.Range(1,1,1,1),text:"// draft"}]);
            }''')
            set_rule(uid,0)
            assert page.evaluate('active===codeTab && active.dirty && active.model===draftModel && editor.getOption(monaco.editor.EditorOption.readOnly)')
            set_rule(uid,2)
            assert page.evaluate('active.support===2 && !editor.getOption(monaco.editor.EditorOption.readOnly) && draftModel.getValue().startsWith("// draft") && draftModel.canUndo()')
            expect(row.locator('.supportIcon.rule2')).to_be_visible()
            assert page.evaluate('card.dirty && card.doc.support===2 && card.revision===originalRevision')
            set_rule(page.evaluate('configuration.supportId'),1)
            expect(page.locator('#tree .row:has(.Configuration) .supportIcon.rule1')).to_be_visible()
            assert page.evaluate('''configuration.support===1 && active===codeTab && active.dirty &&
                walkTree(configuration.parent.children,n=>n.path==="Ext/SessionModule.bsl").support===1''')
            assert (root/(base+'.xml')).read_bytes()==before
            assert b'// draft' not in (root/(base+mod)).read_bytes()
            page.click('#save')
            page.wait_for_function('!codeTab.dirty && !codeTab.saving')
            assert b'// draft' in (root/(base+mod)).read_bytes()
            page.evaluate('async ()=>{await activate(card)}')
            expect(comment).to_have_value('Черновик')
            page.click('#save')
            page.wait_for_function('!card.dirty && !card.saving')
            assert 'Черновик' in (root/(base+'.xml')).read_text('utf-8-sig')
            (root/rules).write_bytes(closed_delivery())
            page.reload()
            page.wait_for_selector("#tree .row")
            page.wait_for_function('active?.ready && supportEditor.blocked()')
            calls.clear()
            open_support(page)
            page.wait_for_selector('#supportRows select')
            expect(page.locator('#supplierSource')).to_contain_text('Self')
            expect(page.locator('#supportState')).to_contain_text('Только чтение')
            expect(page.locator('#supportRows select').first).to_have_value('1')
            expect(page.locator('#supportRows select:enabled')).to_have_count(0)
            expect(page.locator('#supportSave')).to_be_disabled()
            expect(page.locator('#supportEnable')).to_be_visible()
            page.evaluate('window.ask=async()=>false')
            page.click('#supportEnable')
            assert (root/rules).read_bytes()==closed_delivery()
            page.evaluate('window.ask=async()=>"0"')
            page.click('#supportEnable')
            versions = page.request.get(url.rstrip("/") + "/api/workspace").json()["versions"]
            expected = "поставк" if versions else "Выберите установленную версию"
            expect(page.locator('#supportNote')).to_contain_text(expected, timeout=15000)
            expect(page.locator('#supportEnable')).to_be_enabled()
            assert (root/rules).read_bytes()==closed_delivery()
            page.click('#supportCancel')
            page.click('#toggleProblems')
            expect(page.locator('#checkProject')).to_be_disabled()
            assert not calls, calls
            assert not errors,errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait()

def platform_check(tmp):
    from uuid import uuid4
    import re, standalone
    from platform1c import installed
    folder=next(p for p in installed().values() if (p/'ibcmd.exe').is_file())
    root=tmp/'delivery'
    base=dict(kind='file',folder=str(tmp/'empty'))
    standalone.run(folder,base,'infobase','create')
    standalone.export(folder,base,root)
    cfg=root/'Configuration.xml'
    raw=cfg.read_text('utf-8-sig')
    supplier=name()
    for key,value in dict(Name=supplier,Vendor="Vendor",Version="1.0").items():
        raw=re.sub(fr"<{key}(?:\s*/>|>.*?</{key}>)",f"<{key}>{value}</{key}>",raw,count=1,flags=re.S)
    write(root,'Configuration.xml',raw)
    key=xml(cfg)[0].get('uuid')
    # The closed delivery grants editing to its children, with the root deliberately last.
    children=standalone.identities(root)
    assert children
    entries=''.join(f'1,0,{uid},{uid},' for uid in children.values())
    write(root,rules,f'{{6,1,1,{uuid4()},1,{uuid4()},"1.0","Vendor","{supplier}",{len(children)+1},'
          f'{entries}0,0,{key},{key},'
          '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}')
    original=(root/rules).read_bytes()
    proc=subprocess.Popen([sys.executable,'-I','-B','ZCode/packages/desktop/one-c/app.py',root,'--port','0'],
                          stdout=subprocess.PIPE,text=True)
    try:
        with sync_playwright() as pw:
            browser=launch(pw, headless=True)
            page=browser.new_page(viewport={'width':1090,'height':890})
            page.goto(proc.stdout.readline().strip())
            open_support(page)
            page.wait_for_selector('#supportEnable')
            page.screenshot(path='.tools/support-enable.png')
            with page.expect_response('**/api/support',timeout=120000) as response:
                page.click('#supportEnable')
                page.click('dialog.question .yes')
                expect(page.locator('#supportNote')).to_contain_text('временной базе')
            assert response.value.ok,response.value.text()
            expect(page.locator('#supportDialog')).to_be_hidden()
            page.wait_for_function('configuration && !supportEditor.blocked()')
            expect(page.locator('#tree .row:has(.Configuration) .supportIcon.rule1')).to_be_visible()
            assert page.evaluate('''uids=>uids.every(uid=>
                walkTree(configuration.parent.children,n=>n.supportId===uid)?.support===0)''',list(children.values()))
            page.reload()
            expect(page.locator('#tree .row:has(.Configuration) .supportIcon.rule1')).to_be_visible()
            open_support(page)
            expect(page.locator('#supplierSource')).to_contain_text('Найден файл')
            expect(page.locator('#supportRows select').first).to_be_enabled()
            expect(page.locator('#supportEnable')).to_be_hidden()
            page.select_option('#supportFilter','0')
            expect(page.locator('#supportRows .padlock')).to_have_count(len(children))
            page.select_option('#supportFilter','1')
            expect(page.locator('#supportRows select')).to_have_count(1)
            page.locator('#supportRows select').first.select_option('0')
            expect(page.locator('#supportSave')).to_be_enabled()
            page.click('#supportUndo')
            browser.close()
    finally:
        proc.terminate()
        proc.wait()
    cf=Path('Ext/ParentConfigurations')/(supplier+'.cf')
    updated=(root/rules).read_bytes()
    assert sum(a!=b for a,b in zip(original,updated,strict=True))==3+len(children)
    saved=Support(updated)
    assert saved.mode(key)==1
    assert all(saved.mode(uid)==0 for uid in children.values())
    base['folder']=str(tmp/'verify')
    standalone.run(folder,base,'infobase','create')
    standalone.run(folder,base,'config','import',root)
    standalone.export(folder,base,tmp/'out')
    assert (tmp/'out'/rules).read_bytes()==updated
    assert (tmp/'out'/cf).read_bytes()==(root/cf).read_bytes()
    attached=original.split(b',',5)
    attached[4]=b'0'
    (root/rules).write_bytes(b','.join(attached))
    dump=Dump(root)
    save_support(dump,dict(revision=dump.support.revision,action='enableEditing'),folder)
    assert (root/rules).read_bytes()==updated
    print('Platform support OK',folder.parent.name)

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)/'cf'
    os.environ['ZCODE_DATA_BASE_DIR']=str(Path(tmp)/'profile')
    base, initial, form, locked, supplier, index = support_fixture(root)
    check_format()
    check(root)
    write(root, 'ConfigDumpInfo.xml', index)
    browser_check(root)
    print('Support OK')
    if '--platform' in sys.argv:
        platform_check(Path(tmp))
