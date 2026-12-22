"""Integration check for the current 1C export and its document modules."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ZCode/packages/desktop/one-c'))
from metadata import Dump, plural

dump = Dump(sys.argv[1] if len(sys.argv)>1 else r'E:\ForZCode\cf')
data = dump.tree()
def count_files(group):
    count=0
    files={f.name for f in (dump.root/plural(group['type'])).glob('*.xml')}
    for child in group['children']:
        if child['kind']=='group':
            count+=count_files(child)
            continue
        assert child['label']+'.xml' in files,child['path']
        count+=1
    return count

count=sum(count_files(group) for group in data['children'][0]['children']+data['children'][1:]
          if group['kind']=='group')
assert count==data['count']
print(data['name'],data['version'],count)
entries=next(x for x in data['children'] if x.get('type')=='Document')['children']
assert [x['type'] for x in entries[:2]]==['DocumentNumerator','Sequence']
docs=entries[2:]
assert all(doc['kind']=='Document' for doc in docs)
modules=forms=0
for doc in docs:
    nodes=dump.children(doc['path'])
    paths={dump.path(x['path']) for x in nodes if x['kind']=='bsl'}
    assert paths==set((dump.path(doc['path']).with_suffix('')/'Ext').glob('*.bsl'))
    for path in paths:
        path.read_text('utf-8-sig')
        modules+=1
    for node in nodes:
        if node.get('type')!='Form':continue
        for form in node['children']:
            for source in form.get('children',[]):
                if source['kind']=='xml':
                    dump.form(source['path'])
                    forms+=1
print(len(docs),'documents',modules,'modules',forms,'form layouts')
