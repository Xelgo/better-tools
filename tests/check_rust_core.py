"""Run the same reader operations with and without the installed development extension."""
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from types import SimpleNamespace
import argparse
import os
import random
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
import fast_ibcmd
from process_log import ProcessLog
from reader_processes import BatchControl, OperationStopped
import sync_hashes
from metadata import Dump, Support
from reader_core import core
from storage import runtime, workspace_scope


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


def check_link_fallback(base):
    outside = base / "outside"
    outside.mkdir()
    marker = outside / "other.xml"
    marker.write_bytes(b"foreign")
    target = base / "imported"
    activity = ProcessLog(lambda _: None, "Import", 1)
    source = b"<MetaDataObject><Configuration><Properties><Name>Sample</Name></Properties></Configuration></MetaDataObject>"

    def fast(db, work, out, log):
        out.mkdir()
        (out / "Configuration.xml").write_bytes(source)
        (out / "ConfigDumpInfo.xml").write_bytes(b"index")
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(out / "Catalogs"))
        else:
            (out / "Catalogs").symlink_to(outside, target_is_directory=True)
        return "a" * 40

    def stock(folder, db, *args, **kwargs):
        if "generation-id" in args:
            return "b" * 40
        assert args[:2] == ("config", "export")
        out = args[-1]
        out.mkdir()
        (out / "Configuration.xml").write_bytes(source)
        (out / "ConfigDumpInfo.xml").write_bytes(b"new")

    def run():
        db = dict(kind="file", useStandalone=True, folder=str(base))
        _, generation, inventory, files = project_setup.prepare_export(base, db, base, target, "", activity, 2)
        assert generation == "b" * 40
        assert (target / "ConfigDumpInfo.xml").read_bytes() == b"new"
        assert not (target / "Catalogs").exists()
        assert inventory == project_setup.publication_inventory(target)
        assert set(files) == {"Configuration.xml"}

    with (workspace_scope(SimpleNamespace(runtime=base)),
          patch.object(fast_ibcmd, "check_reader"),
          patch.object(fast_ibcmd, "read_generation", return_value="a" * 40),
          patch.object(fast_ibcmd, "parallel_export", fast),
          patch("standalone.run", stock)):
        activity.control.run(run)
    assert activity.fast_export_failed and marker.read_bytes() == b"foreign"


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

    counts = []
    for i in range(300):
        (root / f"Catalogs/Test{i}.xml").write_bytes(b"<Object/>")
    inventory, files, candidates = core.export_tree(
        root, sources.METADATA_DIRS, 4, True, True, control, progress=counts.append)
    assert sorted(counts) == [1, 128, 256], counts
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


def module_search(base):
    """Compare complete ordered output and progress, ignoring empty clock ticks."""
    rng = random.Random(479)
    root = base / "Поиск"
    scope = "@addon/"
    tokens = ["Ёж", "ёж", "ЁЖ_1", "ёж2", "Ъ", "ᲀ", "ᲆ", "ᲈ", "İ", "ı", "ß", "ẞ", "ss", "Σς",
              "K", "ﬃ", "İ\u0307", "🍏", "𐐀", "ΐ", "a.b", "[x]", r"\w+", "s", ".", "\ufeff"]
    endings = ["\n", "\r\n", "\r", "\u2028", "\u2029", "\x85", "\v", "\f", "\x1c", "\x1d", "\x1e"]

    def text():
        return "".join(rng.choice(tokens) + rng.choice([" ", "_", "", *endings]) for _ in range(100))

    names = [f"Group{i % 3}/Ext/M{i}.bsl" for i in range(18)]
    for i, rel in enumerate([*names, "nested/Hidden.bsl", ".metadata/Hidden.bsl", "Group2/Ext/Module.bin"]):
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text().encode("utf-8-sig" if i % 2 else "utf-8") + (b"\xff" if i in (2, 5) else b""))
    (root / names[0]).write_bytes(("ёж_1\r\n" * 30 + "🍏 Ёж\rЁЖ").encode("utf-8-sig"))
    drafts = {scope + rel: text() for rel in names[2::3]}
    drafts[scope + names[3]] = ""
    dump = Dump(root)
    assert hasattr(core, "ModuleSearch")

    def run(engine, query, case, limit, **options):
        events = []

        def emit(hit=None, **flags):
            if hit or flags:
                events.append((hit, flags))

        with patch.object(bsl_service, "core", engine), patch.object(
                dump, "permission", lambda rel, **kw: (rel not in names[::4], "")):
            if options:
                options.update(panel=emit, scope=scope)
            result = bsl_service.search_code(dump, query, case, limit, {str(root / "nested")}, **options)
        assert not any("Hidden" in hit["modulePath"] for hit in result["results"])
        return result, events

    queries = ["ёж", "в", "ъ", "т", "s", "i", "k", "ffi", "σ", "𐐨", "🍏", "a.b", r"\w+", "[x]", "\u2028",
               *rng.choices(tokens, k=45)]
    for i, query in enumerate(queries):
        args = query, i % 4 == 3, rng.choice([1, 2, 7, 1000])
        options = dict(whole_word=i % 2 == 0, busy=i % 3 == 0, drafts=drafts if i % 3 else {})
        if i % 5 == 1:
            options["folder"] = scope + "Group1/"
        elif i % 5 == 2:
            options["opened"] = {scope + rel for rel in names[::2]}
        for mode in (options, {}):
            assert run(core, *args, **mode) == run(None, *args, **mode), (args, mode.keys())

    # The first hit must arrive before a slow second read completes. Aborting
    # the consumer must not wait for that read or start the entire inventory.
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    visited = []

    def path(rel):
        visited.append(rel)
        if rel == names[1]:
            started.set()
            try:
                assert release.wait(5)
            finally:
                finished.set()
            raise OSError
        assert started.wait(5)
        return root / rel

    def cancel(hit=None, **flags):
        if hit:
            assert hit["modulePath"] == names[0] and not finished.is_set()
            raise ConnectionAbortedError

    try:
        with patch.object(dump, "path", path), patch.object(bsl_service, "_search_files", return_value=names):
            bsl_service.search_code(dump, "ёж", False, 10, panel=cancel)
    except ConnectionAbortedError:
        assert not finished.is_set() and len(visited) < len(names)
    else:
        raise AssertionError("Cancellation ignored")
    finally:
        release.set()
        assert finished.wait(5)
    print("Module search: 120 comparisons and cancellation passed")


def exercise(base):
    check_link_fallback(base)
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
        module_search(Path(folder))
    if args.inventory:
        files = compare("Inventory dump", lambda _: sources.inventory(args.inventory.resolve()))
        print(len(files), "files")
        info = args.inventory / "ConfigDumpInfo.xml"
        if info.is_file():
            text = info.read_text("utf-8-sig")
            compare("VersionIndex", lambda _: vars(incremental.VersionIndex(text)))
