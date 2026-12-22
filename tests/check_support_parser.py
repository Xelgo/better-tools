"""Cross-check every Designer support mapping with an external distribution support parser. Read only."""
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base/'ZCode/packages/desktop/one-c'))
from metadata import Support
from sources import configuration_descriptor

probe = r"""
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import com.e1c.g5.v8.dt.distribution.DistributionSupportFileDeserializer;

class ReadRules {
    public static void main(String[] args) throws Exception {
        var parser = new DistributionSupportFileDeserializer();
        for (String input : args) {
            try (var reader = new InputStreamReader(Files.newInputStream(Path.of(input)), StandardCharsets.UTF_8);
                 var out = Files.newBufferedWriter(Path.of(input+".tsv"), StandardCharsets.UTF_8)) {
                var d = parser.deserialize(reader);
                if (d.getParents().size()!=1) throw new AssertionError("Expected one parent");
                var p = d.getParents().iterator().next();
                out.write(d.getVersion()+"\t"+d.isNormalConfiguration()+"\t"+p.getParentConfigStoreMode()+
                    "\t"+p.getId()+"\t"+p.getConfigVersion()+"\t"+p.getConfigRelease()+"\t"+p.getProviderName()+
                    "\t"+p.getConfigName()+"\t"+p.getNewObjectsWithWarningMode().getValue()+"\t"+d.getUpdateAvailable()+"\n");
                for (var item : p.getItems().values()) {
                    out.write(item.getUserId()+"\t"+item.getParentId()+"\t"+item.getUserMode().getValue()+
                        "\t"+item.getParentMode().getValue()+"\n");
                }
            }
        }
    }
}
"""

def verify(path):
    parsed = Support(path.read_bytes())
    with Path(str(path)+'.tsv').open(encoding='utf-8') as rows:
        summary = next(rows).rstrip('\n').split('\t')
        assert summary == ['6', str(parsed.file_state=='Normal').lower(), parsed.store_mode,
                           parsed.parent_id, parsed.version_id, parsed.version, parsed.vendor,
                           parsed.name, str(parsed.new_warning_mode), str(parsed.update_available).lower()]
        remaining = set(parsed.rules)
        for row in rows:
            user, parent, mode, policy = row.strip().split('\t')
            remaining.remove(user)
            assert parsed.parent_ids.get(user,user) == parent
            assert parsed.rules[user][:2] == (int(mode), int(policy))
        assert not remaining
    print(path.name, parsed.file_state, parsed.store_mode, len(parsed.rules), 'OK')

def check(source, plugins):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        java = root/'ReadRules.java'
        java.write_text(probe,encoding='utf-8')
        original = source.read_bytes()
        inputs = [root/'snapshot.bin']
        inputs[0].write_bytes(original)
        rules = Support(original)
        if rules.locked and (source.parent.parent/'Configuration.xml').is_file():
            cfg,_=configuration_descriptor(source.resolve().parent.parent)
            uid=cfg.get('uuid','').lower()
            converted=rules.enable_editing(uid)
            changed=Support(converted)
            assert changed.file_state=='Normal' and changed.store_mode=='File'
            assert changed.parent_ids==rules.parent_ids
            assert changed.rules=={key:(int(key==uid),policy,pos) for key,(_,policy,pos) in rules.rules.items()}
            inputs.append(root/'editing.bin')
            inputs[-1].write_bytes(converted)
        elif not rules.locked:
            uid = next((k for k,(m,p,_) in rules.rules.items() if p==0 and m in (0,1)),None)
            if uid:
                mode = rules.rules[uid][0]
                changed = rules.rewrite({uid:1-mode})
                assert sum(x!=y for x,y in zip(changed,original,strict=True)) == 1
                assert Support(changed).rewrite({uid:mode}) == original
                inputs.append(root/'single-change.bin')
                inputs[-1].write_bytes(changed)
        # The two UUIDs are intentionally different, as are state and storage.
        a='11111111-1111-1111-1111-111111111111'
        b='22222222-2222-2222-2222-222222222222'
        for state,store in ((0,1),(1,0),(1,1)):
            path=root/f'fixture-{state}-{store}.bin'
            text=(f'{{6,{state},1,{a},{store},{b},"1.0","Фирма ""1С""","Пример",1,'
                  f'1,0,{a},{b},0,1,"ключ,1",1,{b},0,1,1,{a},0,0,0,0,1,0,1,1,1,1,1}}')
            path.write_bytes(text.encode('utf-8-sig'))
            inputs.append(path)
            if state:
                converted=root/f'editing-{store}.bin'
                converted.write_bytes(Support(path.read_bytes()).enable_editing(a))
                inputs.append(converted)
        subprocess.run(['java','-cp',str(plugins/'*'),str(java),*map(str,inputs)], check=True)
        for path in inputs:
            verify(path)

if __name__=='__main__':
    source=Path(sys.argv[1]) if len(sys.argv)>1 else Path(r'E:\ForZCode\cf\Ext\ParentConfigurations.bin')
    plugins=Path(sys.argv[2]) if len(sys.argv)>2 else next(Path('C:/Program Files/1C/1CE/components').glob('*-2026.2.2*/plugins'))
    check(source,plugins)
