"""Compare fresh MCP sources with an ibcmd re-export. Only disposable infobases are used."""

import argparse
import difflib
import json
import tempfile
from pathlib import Path

from check_metadata_scenarios import PROPS, exercise, extended_forms, object_path, xml
from properties import inspect_xml, patch_xml


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and not {".build", ".better-tools", ".BetterTools", ".metadata"}.intersection(p.relative_to(root).parts)
    }


def movements(raw):
    # Designer enumerates this set in a different order on successive databases.
    start = raw.index(b"<RegisterRecords>") + len(b"<RegisterRecords>")
    end = raw.index(b"</RegisterRecords>", start)
    return raw[:start], sorted(raw[start:end].splitlines(keepends=True)), raw[end:]


def verify_legacy():
    # Old descriptors can be sparse, with unknown properties and hand-configured input fields.
    raw = (
        '<MetaDataObject version="2.20" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">'
        '<Catalog><Properties><Name>Архив</Name><Comment/><QuickChoice>false</QuickChoice>'
        '<ChoiceMode>FutureMode</ChoiceMode><InputByString>'
        '<xr:Field>Catalog.Архив.Attribute.Артикул</xr:Field></InputByString>'
        '<Extension custom="1"><Additional/></Extension></Properties></Catalog></MetaDataObject>'
    ).encode()
    props = {p["key"]: p for p in inspect_xml(raw)["nodes"][0]["props"]}
    assert props["ChoiceMode"]["kind"] == props["InputByString"]["kind"] == "readonly"
    assert patch_xml(raw, {props["QuickChoice"]["id"]: "true"}) == raw.replace(b"false", b"true")
    for key in ("ChoiceMode", "InputByString"):
        try:
            patch_xml(raw, {props[key]["id"]: ""})
        except ValueError:
            continue
        raise AssertionError(key)


def report(before, after, target):
    files = sorted(before.keys() | after.keys())
    groups = {name: [] for name in ("metadata", "movementOrder", "dumpIndex", "emptyModules", "other")}
    total = 0
    lines = []
    for path in files:
        left, right = before.get(path), after.get(path)
        descriptor = path.endswith(".xml") and "/Ext/" not in path and path != "ConfigDumpInfo.xml"
        total += int(descriptor)
        if left == right:
            continue
        if descriptor:
            group = "metadata"
            if (path.startswith("Documents/") and left and right
                    and all(b"<RegisterRecords>" in raw for raw in (left, right))
                    and movements(left) == movements(right)):
                group = "movementOrder"
        elif path == "ConfigDumpInfo.xml":
            group = "dumpIndex"
        elif path.endswith("/Module.bsl") and right is None and left == b"\xef\xbb\xbf":
            group = "emptyModules"
        else:
            group = "other"
        groups[group].append(path)
        lines.append(f"diff --git a/{path} b/{path}\n")
        try:
            old, new = [(raw or b"").decode("utf8").splitlines(keepends=True) for raw in (left, right)]
        except UnicodeDecodeError:
            lines.append("Binary files differ\n")
            continue
        for line in difflib.unified_diff(old, new, "a/" + path if left is not None else "/dev/null",
                                         "b/" + path if right is not None else "/dev/null"):
            lines.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    summary = dict(files=len(files), descriptors=total, changed=sum(map(len, groups.values())), **groups)
    target.parent.mkdir(parents=True, exist_ok=True)
    Path(str(target) + ".diff").write_bytes("".join(lines).encode())
    Path(str(target) + ".json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf8")
    print(target, total, "descriptors", {k: len(v) for k, v in groups.items()})
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default="8.3.27.2214")
    parser.add_argument("--edited", action="store_true")
    parser.add_argument("--all-forms", action="store_true")
    parser.add_argument("--report", type=Path, help="Output file stem for .diff and .json")
    args = parser.parse_args()
    verify_legacy()
    if args.all_forms:
        extended_forms()
    edits = {
        "Catalog": dict(QuickChoice="true", ChoiceMode="FromForm", PredefinedDataUpdate="DontAutoUpdate",
                        SearchStringModeOnInputByString="AnyPart", ChoiceDataGetModeOnInputByString="Background",
                        ChoiceHistoryOnInput="DontUse", CreateOnInput="DontUse", DataHistory="Use",
                        UpdateDataHistoryImmediatelyAfterWrite="true", ObjectPresentation="Запись & карточка",
                        InputByString=["Catalog.ТестCatalog.StandardAttribute.Code"]),
        "Document": dict(IncludeHelpInContents="true", FullTextSearch="Use"),
        "AccumulationRegister": dict(EnableTotalsSplitting="true"),
    }
    if args.edited:
        for kind, props in edits.items():
            PROPS.setdefault(kind, {}).update(props)
    with tempfile.TemporaryDirectory(prefix="bt-roundtrip-") as folder:
        base = Path(folder)
        before = {}
        exercise(base, "mcp", args.version, platform_only=True, before_import=lambda root: before.update(snapshot(root)))
        suffix = ("-all-forms" if args.all_forms else "") + ("-edited" if args.edited else "")
        target = args.report or Path("reports", f"roundtrip-{args.version}{suffix}-mcp")
        groups = report(before, snapshot(base / "out"), target)
        if args.edited:
            for kind, props in edits.items():
                obj = xml(base / "out" / object_path(kind, "Тест" + kind))[0].find("Properties")
                for key, value in props.items():
                    if key == "InputByString":
                        assert [ref.text for ref in obj.findall("InputByString/Field")] == value
                        continue
                    path = key + "/item/content" if key == "ObjectPresentation" else key
                    assert obj.findtext(path) == value, (kind, key, obj.findtext(path))
        unexpected = [path for name, paths in groups.items() if name != "dumpIndex" for path in paths]
        assert not unexpected, unexpected
