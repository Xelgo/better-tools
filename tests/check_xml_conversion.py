"""CLI, MCP and optional two-platform checks of Designer source conversion."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(APP))
CLI = APP / "xml_conversion.py"
MD = "http://v8.1c.ru/8.3/MDClasses"
STYLE = 'xmlns:style="http://v8.1c.ru/8.1/data/ui/style"'
INDEX = "ConfigDumpInfo.xml"


def tree(folder, omit_index=False):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and not (omit_index and p.name == INDEX)}


def equal(left, right):
    a, b = tree(left, True), tree(right, True)
    changed = [key for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)]
    assert not changed, (len(changed), changed[:12])
    print(len(a), "files identical")


def cli(src, target, output=None, *, fail=False):
    cmd = [sys.executable, str(CLI), str(src), "--to", target]
    if output:
        cmd += ["--output", str(output)]
    res = subprocess.run(cmd, capture_output=True, encoding="utf8", env=dict(os.environ, PYTHONUTF8="1"))
    assert res.returncode == (2 if fail else 0), (res.stdout, res.stderr)
    if fail and output:
        assert not output.exists()
    return json.loads(res.stdout)


def sample(src):
    def write(name, xml):
        file = src / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(xml.encode("utf-8-sig"))

    start = f'<!-- version="2.20" --><MetaDataObject xmlns="{MD}" {STYLE} version="2.20">'
    write("Configuration.xml", start + """<Configuration><Properties>
    <Name>Тест</Name>
    <ConfigurationExtensionCompatibilityMode>Version8_3_27</ConfigurationExtensionCompatibilityMode>
    <DefaultCollaborationSystemUsersChoiceForm/>
    <AllowedIncomingShareRequestTypes/>
    <MainClientApplicationWindowMode>Normal</MainClientApplicationWindowMode>
    <DefaultInterface/>
    <InterfaceCompatibilityMode>Taxi</InterfaceCompatibilityMode>
    <CompatibilityMode>Version8_3_27</CompatibilityMode>
    <Unknown>version="2.20"</Unknown>
</Properties></Configuration></MetaDataObject>""")
    write("Enums/C.xml", start + '<Enum><ChildObjects><EnumValue><Properties><Comment/>'
          '</Properties></EnumValue></ChildObjects></Enum></MetaDataObject>')
    write("CommonForms/F/Ext/Form.xml", f'<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" {STYLE} version="2.20">'
          '<WindowOpeningMode>LockOwnerWindow</WindowOpeningMode></Form>')
    write("Ext/Module.bsl", 'Сообщить("2.20");\r\n')
    write(INDEX, '<ConfigDumpInfo version="2.20"/>')
    (src / "Ext/blob.bin").write_bytes(bytes(range(256)))


def multiple_steps(raw):
    from unittest.mock import patch
    from xml_conversion import transitions
    from xml_profiles import PROFILES, Profile, route
    from xml_schema import _catalog

    # This version exists only for the test. It adds a property after one from the preceding step.
    extra = Profile("test", "Version8_5_1", additions={"EnumValue": {"Color": {"NewFlag": "false"}}})
    profiles = PROFILES[:2] + (extra,)
    versions = tuple(p.version for p in profiles)

    def run(data, path):
        for step in transitions(path, versions):
            data = step.apply(data)
        return data

    with patch.dict(_catalog(), {"test": _catalog()["2.21"]}):
        path = route("2.20", "test", profiles)
        assert [p.version for p in path] == ["2.20", "2.21", "test"]
        converted = run(raw, path)
        assert b"<Color>auto</Color><NewFlag>false</NewFlag>" in converted
        assert run(converted, route("test", "2.20", profiles)) == raw
    print("Three-profile route and reverse OK")


def check_schema_coverage(plugins):
    import zipfile
    import xml.etree.ElementTree as ET
    from xml_profiles import PROFILES

    def schema(build):
        with zipfile.ZipFile(next(plugins.glob("*dt.platform_v" + build + "_*.jar"))) as jar:
            data = ET.fromstring(jar.read("resources/v" + build + "/xdto/backend.xdto"))
        return {t.get("name"): {c.get("name") for c in t}
                for pkg in data if pkg.get("targetNamespace") == MD for t in pkg if t.get("name")}

    for older, newer in zip(PROFILES, PROFILES[1:]):
        old, new = [schema(p.compatibility.removeprefix("Version").replace("_", ".")) for p in (older, newer)]
        for name, keys in old.items():
            assert name in new and not keys - new[name], (name, "removed fields")
            if name in ("ConfigurationChildObjects", "MetaDataObject"):
                assert new[name] - keys == set(newer.kinds)
            elif name.endswith("Properties") and name != "ExternalReportProperties":
                groups = newer.additions.get(name.removesuffix("Properties"), {})
                assert new[name] - keys == {key for props in groups.values() for key in props}, name
        assert new.keys() - old.keys() == {k + suffix for k in newer.kinds for suffix in ("", "Properties")}
        print(older.version, "to", newer.version, "MDClasses coverage OK")


def offline(base):
    src, modern = base / "src", base / "modern"
    sample(src)
    original = tree(src)
    multiple_steps(original["Enums/C.xml"])
    plan = cli(src, "2.21")
    assert plan["route"] == ["2.20", "2.21"] and len(plan["changed"]) == 3 and not plan["conflicts"]
    assert tree(src) == original and list(base.iterdir()) == [src]
    copy = base / "other"
    shutil.copytree(src, copy)
    assert plan == cli(copy, "2.21")
    (src / "README.md").write_text("outside the dump")
    (src / ".git").mkdir()
    (src / ".git/config").write_text("not a source")
    assert cli(src, "2.21", modern)["revision"] == plan["revision"]
    assert INDEX not in tree(modern) and "README.md" not in tree(modern) and not (modern / ".git").exists()
    assert b'<WindowOpeningMode>LockOwner</WindowOpeningMode>' in (modern / "CommonForms/F/Ext/Form.xml").read_bytes()
    assert b'<Color>auto</Color>' in (modern / "Enums/C.xml").read_bytes()
    assert cli(modern, "2.21", base / "same")["changed"] == []
    assert tree(modern) == tree(base / "same")
    cli(modern, "2.20", base / "back")
    equal(copy, base / "back")
    cli(copy, "2.21", base / "again")
    assert tree(modern) == tree(base / "again")
    before = tree(modern)
    cli(src, "2.21", fail=True, output=src / "unsafe")
    cli(src, "2.99", fail=True)
    cli(copy, "2.20", base / "identity")
    assert tree(base / "identity") == original
    future = copy / "Configuration.xml"
    future.write_bytes(original["Configuration.xml"].replace(b"2.20", b"2.99"))
    cli(copy, "2.21", fail=True)
    future.write_bytes(original["Configuration.xml"])
    assert tree(modern) == before
    for path, old, new in [
        ("Enums/C.xml", b"auto", b"red"),
        ("Enums/C.xml", b' version="2.21"', b''),
        ("Configuration.xml", b">Taxi<", b">Version8_5<"),
        ("Configuration.xml", b">Version8_5_1<", b">Version8_3_25<"),
        ("Enums/C.xml", b"auto", b"auto<!--keep-->"),
        ("Enums/C.xml", b'version="2.21"', b'version="2.20"'),
        ("Configuration.xml", b"<CompatibilityMode>Version8_3_27", b"<CompatibilityMode>Version8_5_1"),
        ("Configuration.xml", b"<AuxiliaryReportForm/>", b"<AuxiliaryReportForm>CommonForm.F</AuxiliaryReportForm>"),
        ("Configuration.xml", b"</Configuration>", b"<ChildObjects><PaletteColor>A</PaletteColor></ChildObjects></Configuration>"),
        ("CommonForms/F/Ext/Form.xml", b"</Form>", b"<Group>AutoScreenTypeSensitive</Group></Form>"),
        ("CommonForms/F/Ext/Form.xml", b"</Form>", b"<RowActionsPanel/></Form>"),
        ("CommonForms/F/Ext/Form.xml", b"</Form>", b"<ShowTitle>auto</ShowTitle></Form>"),
        ("CommonForms/F/Ext/Form.xml", b"</Form>", b"<Color>pal:A</Color></Form>"),
        ("CommonForms/F/Ext/Form.xml", b"</Form>", b""),
    ]:
        assert old in before[path]
        (modern / path).write_bytes(before[path].replace(old, new))
        failure = cli(modern, "2.20", base / "blocked", fail=True)
        assert any(c["path"] == path for c in failure["conflicts"]), failure
        if old == b'version="2.21"':
            cli(modern, "2.21", base / "mixed", fail=True)
        (modern / path).write_bytes(before[path])
    assert tree(modern) == before
    print("CLI, deterministic plans, byte round trip, isolation, conflict checks OK")


def mcp(src):
    from check_metadata_scenarios import reader, MCP
    with reader(src) as url, subprocess.Popen(
        ["node", APP / "mcp.mjs", url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8"
    ) as proc:
        try:
            client = MCP(proc)
            catalog = client.call("get_metadata_catalog")
            assert catalog["xmlVersion"] == "2.20" and "2.21" in catalog["conversionTargets"]
            tool = "convert_xml_sources"
            plan = client.call(tool, targetVersion="2.21")
            assert "output" not in plan and plan == cli(src, "2.21")
            rev = plan["revision"]
            cfg = src / "Configuration.xml"
            raw = cfg.read_bytes()
            cfg.write_bytes(raw + b"\n")
            client.call(tool, targetVersion="2.21", revision=rev, error=True)
            cfg.write_bytes(raw)
            result = client.call(tool, targetVersion="2.21", revision=rev)
            assert result["revision"] == rev
            output = Path(result["output"])
            assert output.is_relative_to(src / ".metadata/BetterTools") and output.is_dir()
            client.call(tool, targetVersion="2.21", revision=rev, error=True)
            print("MCP preview, stale revision, publish, no overwrite OK")
            return output
        finally:
            proc.terminate()


def native(src, out, version):
    exe = Path("C:/Program Files/1cv8") / version / "bin/ibcmd.exe"
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp)
        for args in [("infobase", "create"), ("config", "import", src),
                     ("config", "apply", "--force"), ("config", "export", out)]:
            res = subprocess.run([exe, *args, f"--db-path={db / 'db'}", f"--data={db / 'data'}"],
                                 capture_output=True, timeout=240)
            log = res.stdout + res.stderr
            assert not res.returncode and b"[WARN]" not in log and b"[ERROR]" not in log, log[-1600:]
    print(version, "import, apply, export OK")


def platform(base, old, new):
    import check_metadata_scenarios as scenarios
    scenarios.extended_forms()
    with tempfile.TemporaryDirectory() as tmp:
        generated = Path(tmp)
        scenarios.exercise(generated, "mcp", old, True)
        src = base / "original"
        shutil.copytree(generated / "out", src)
    form = next(src.glob("CommonForms/*/Ext/Form.xml"))
    form.write_bytes(form.read_bytes().replace(b"<AutoCommandBar", b"<WindowOpeningMode>LockOwnerWindow"
                    b"</WindowOpeningMode>\r\n\t<ShowTitle>false</ShowTitle>\r\n\t<AutoCommandBar"))
    native(src, base / "reference", new)
    cli(src, "2.21", base / "converted")
    equal(base / "converted", base / "reference")
    native(base / "converted", base / "new-db", new)
    equal(base / "converted", base / "new-db")
    cli(base / "new-db", "2.20", base / "old")
    equal(src, base / "old")
    native(base / "old", base / "old-db", old)
    equal(src, base / "old-db")
    equal(base / "converted", mcp(src))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", nargs=2, metavar=("OLD_BUILD", "NEW_BUILD"))
    parser.add_argument("--mcp", action="store_true")
    parser.add_argument("--plugins", type=Path, help="directory with platform XDTO plugins")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        if args.plugins:
            check_schema_coverage(args.plugins)
        offline(base)
        if args.platform:
            platform(base, *args.platform)
        elif args.mcp:
            equal(base / "modern", mcp(base / "src"))
