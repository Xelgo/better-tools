"""Run the same reader operations with and without the installed development extension."""
from contextlib import ExitStack
from pathlib import Path
from statistics import median
import argparse
import os
import stat
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
import bsl_service
import incremental
from attribute_removal import _FOLD
import metadata_merge as merge
import sources
import project_setup
from reader_processes import BatchControl, OperationStopped
import sync_hashes
from metadata import Dump, Support
from reader_core import core
from storage import runtime


def compare(label, call, repeats=3):
    times = {"Python": [], "Rust": []}
    expected = None
    for i in range(repeats):
        for name in (("Rust", "Python") if i % 2 else ("Python", "Rust")):
            with ExitStack() as stack:
                for module in (merge, sources, sync_hashes, bsl_service, incremental):
                    stack.enter_context(patch.object(module, "core", core if name == "Rust" else None))
                start = time.perf_counter()
                value = call(name)
                times[name].append(1000 * (time.perf_counter() - start))
                if expected is None:
                    expected = value
                assert value == expected, (label, name)
    print(label, {k: round(median(v), 2) for k, v in times.items()}, "ms", flush=True)
    return expected


def check_export(base):
    root = base / "staged"
    guid = b'01234567-89ab-cdef-0123-456789ABCDEF'
    event = b'<Event name="' + guid + b'">'
    form = "Catalogs/Example/Forms/Edit/Ext/Form.xml"
    for rel, data in {
        "Configuration.xml": b"config",
        "ConfigDumpInfo.xml": b"index",
        ".BetterTools/.gitignore": b"*",
        "Extra/ignored.txt": b"x",
        "Ext/ParentConfigurations.bin": bytes(275000),
        "Catalogs/.hidden": b"hidden",
        "Catalogs/Example.xml": b"<MetaDataObject>" + bytes(262120) + b"<Shortcut>Ctrl+K",
        "Catalogs/Other/Ext/Form.xml": event.replace(b"89ab", b"89ag"),
        "Catalogs/Other/Ext/Module.bsl": event,
        form: bytes(262140) + event + bytes(300000),
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    control = BatchControl()

    def scan(forms, mac):
        return core.export_tree(root, sources.METADATA_DIRS, 4, forms, mac, control)

    inventory, files, candidates = scan(True, True)
    assert set(candidates) == {form, "Catalogs/Example.xml"}, candidates
    assert scan(True, False)[2] == [form]
    assert not scan(False, True)[2]
    rollback = {os.sep.join(rel.split("/")): stamp[:3] if stat.S_ISDIR(stamp[2]) else stamp
                for rel, stamp in inventory}
    assert rollback == project_setup.publication_inventory(root)
    target = base / "published"
    root.rename(target)
    assert rollback == project_setup.publication_inventory(target)
    assert {rel: data[1] for rel, data in files.items()} == sync_hashes.project_hashes(
        {"path": target, "label": "test"}, base / "after", None, refresh=True)
    stamp = sync_hashes.stamp_reader(target)
    if isinstance(stamp, sync_hashes.SystemStamp):
        for rel, (before, _) in files.items():
            assert before == stamp(str(target / rel)), rel
    control.stop()
    try:
        core.export_tree(target, sources.METADATA_DIRS, 4, True, True, control)
    except OperationStopped:
        pass
    else:
        raise AssertionError("Cancellation ignored")
    print("Export inventory, stamps and SHA-256 match after rename", flush=True)


def exercise(base):
    check_export(base)
    root = base / "Исходники"
    root.mkdir()
    (root / "Configuration.xml").write_bytes(b"config")
    for ignored in [".metadata/BetterTools", ".BetterTools", ".git", "Catalogs/.metadata"]:
        path = root / ignored / "ignored.bsl"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"ignored")
    catalog = root / "Catalogs"
    versions = '<ConfigDumpInfo xmlns="urn:t"><ConfigVersions>' + "".join(
        f'<Metadata id="{i}" name="Catalog.Имя{i}" configVersion="1">'
        f'<Metadata name="Field" id="{i}-1"/></Metadata>' for i in range(1000)
    ) + '</ConfigVersions></ConfigDumpInfo>'
    compare("VersionIndex", lambda _: vars(incremental.VersionIndex(versions)))
    for i in range(1000):
        (catalog / f"Объект{i}.xml").write_bytes(b"<a>text</a>" * 256)
    project = {"path": str(root), "label": "test"}
    compare("Inventory", lambda _: sources.inventory(root))

    def hashes(name, refresh=False):
        return sync_hashes.project_hashes(project, base / name, None, threads=4, refresh=refresh)

    assert len(compare("SHA refresh", lambda name: hashes(name, True))) == 1001
    compare("SHA cached", hashes)
    # Read a Python cache from Rust and vice versa.
    compare("SHA shared format", lambda _: hashes("Python"), 1)
    compare("SHA shared format", lambda _: hashes("Rust"), 1)
    patterns = [token.encode().translate(_FOLD) for token in ("Учёт", "uid-123")]
    usage = core.UsageFilter(_FOLD, patterns)
    for token in ("УЧЁТ", "ДоУчёт", "", "uid-123", "123"):
        data = token.encode()
        assert usage.contains(data) == any(p in data.translate(_FOLD) for p in patterns)
    stop = threading.Event()
    stop.set()
    try:
        sources.inventory(root, stop=stop)
    except InterruptedError:
        pass
    else:
        raise AssertionError("Cancellation ignored")

    module = catalog / "Пример.bsl"
    module.write_bytes(("Строка\r\n" * 50000 + "Ёж\u2028Straße\rЁЖ\n").encode("utf-8-sig"))
    dump = Dump(root)
    for needle, case, limit in [("ёж", False, 1), ("Ёж", True, 2), ("STRASSE", False, 1), ("ignored", False, 1)]:
        hits = compare("BSL " + needle, lambda _: bsl_service.search_code(dump, needle, case, limit))
        assert hits["truncated"] == (needle == "ёж")
        assert bool(hits["results"]) == (needle != "ignored")
    old = base / "Слева"
    new = base / "Справа"
    old.mkdir()
    new.mkdir()
    for name, a, b in [
        ("one.xml", b"\xef\xbb\xbf<a/>\r\n", b"<a/>\n"),
        ("two.BSL", b"a\r\nb", b"a\nb"),
        ("binary.bin", b"a\r\nb", b"a\nb"),
        ("new.xml", None, b""),
        ("removed.xml", b"", None),
    ]:
        if a is not None:
            (old / name).write_bytes(a)
        if b is not None:
            (new / name).write_bytes(b)
    x, y = ({p.name: (p.stat().st_size,) for p in folder.iterdir()} for folder in (old, new))
    pairs = compare("File pairs", lambda _: list(merge.different_files(old, new, sorted(x.keys() | y.keys()), x, y, None)))
    assert [p[0] for p in pairs] == ["binary.bin", "new.xml", "removed.xml"]

    def xml(last):
        children = "".join(f'<P{i}>Значение</P{i}>' for i in range(10000))
        return (f'<MetaDataObject><Catalog uuid="a"><Properties>{children}<Last>{last}</Last>'
                '</Properties></Catalog></MetaDataObject>').encode()

    rules = Support()
    for a, b in [
        (xml(1), xml(2)),
        (b'<a x="1" y="2"><b/></a>', b'<a y="2" x="1">\n<b/>tail</a>'),
        (b'<a xmlns:t="urn:t"><t:b>1</t:b></a>', b'<a xmlns:k="urn:t"><k:b>1</k:b></a>'),
        (b'<a> <!-- test -->a&amp;b</a>', b'<a> a<![CDATA[&b]]></a>'),
        (b'<a> </a>', b'<a/>'),
        (b'<a><b/><c/></a>', b'<a><c/><b/></a>'),
        (b'<a/>', '<a>other</a>'.encode('utf-16')),
    ]:
        compare("XML " + str(len(a)), lambda _: list(merge.fragments(a, b, rules, False)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--inventory", type=Path)
    args = parser.parse_args()
    if core is None:
        parser.error("Build ide-core first")
    tmp = runtime(args.workspace.resolve()) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp) as folder:
        exercise(Path(folder))
    if args.inventory:
        files = compare("Inventory dump", lambda _: sources.inventory(args.inventory.resolve()))
        print(len(files), "files")
        info = args.inventory / "ConfigDumpInfo.xml"
        if info.is_file():
            text = info.read_text("utf-8-sig")
            compare("VersionIndex", lambda _: vars(incremental.VersionIndex(text)))
