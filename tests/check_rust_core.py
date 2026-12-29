"""Run the same reader operations with and without the installed development extension."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from statistics import median
import argparse
import os
import random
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

    names = [f"Documents/Group{i % 3}/Ext/M{i}.bsl" for i in range(18)]
    for i, rel in enumerate([*names, "nested/Hidden.bsl", ".metadata/Hidden.bsl", "Documents/Group2/Ext/Module.bin"]):
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text().encode("utf-8-sig" if i % 2 else "utf-8") + (b"\xff" if i in (2, 5) else b""))
    (root / names[0]).write_bytes(("ёж_1\r\n" * 30 + "🍏 Ёж\rЁЖ").encode("utf-8-sig"))
    drafts = {scope + rel: text() for rel in names[2::3]}
    drafts[scope + names[3]] = ""
    dump = Dump(root)
    # Exercise the populated directory index even on freshly generated data.
    for folder in root.rglob("*"):
        if folder.is_dir():
            os.utime(folder, (1700000000, 1700000000))
    dump.module_index = core.ModuleIndex()
    with ThreadPoolExecutor(max_workers=2) as pool:
        sources.inventory(root, full_copy=True, pool=pool, modules=dump.module_index)

    def run(engine, query, case, limit, **options):
        events = []

        def emit(hit=None, **flags):
            if flags.get("checked"):
                events.extend([(None, dict(checked=True))] * flags["checked"])
            elif hit or flags:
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
            options["folder"] = scope + "Documents/Group1/"
        elif i % 5 == 2:
            options["opened"] = {scope + rel for rel in names[::2]}
        for mode in (options, {}):
            assert run(core, *args, **mode) == run(None, *args, **mode), (args, mode.keys())

    # An isolated surrogate can arrive in a JSON request, or in an unrelated
    # draft line. It must not turn the rest of the module into a read error.
    for query in ("\ud800", "Искомое"):
        options = dict(drafts={scope + names[3]: "\ud800\nИскомое"})
        assert run(core, query, False, 10, **options) == run(None, query, False, 10, **options)

    # The watcher can lag behind the filesystem. Check the same live index
    # across a creation, a rename and an edit without any notification.
    added = (root / names[0]).with_name("Новый.bsl")
    added.write_text("Искомое", encoding="utf-8")
    for change in (lambda: None, lambda: added.rename(added.with_suffix(".xml")),
                   lambda: (root / names[0]).write_text("Искомое", encoding="utf-8")):
        change()
        for options in (dict(whole_word=True), {}):
            assert run(core, "Искомое", False, 10, **options) == run(None, "Искомое", False, 10, **options)

    # A cached miss must not hide a draft, an edit with the original mtime
    # or a malformed disk file underneath a draft.
    path = root / names[1]
    path.write_bytes(b"before")
    opts = dict(opened={scope + names[1]})
    assert not run(core, "target", False, 10, **opts)[0]["results"]
    override = dict(opts, drafts={scope + names[1]: "target"})
    assert len(run(core, "target", False, 10, **override)[0]["results"]) == 1
    old = path.stat()
    path.write_bytes(b"target")
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert len(run(core, "target", False, 10, **opts)[0]["results"]) == 1
    path.write_bytes(b"\xff")
    assert run(core, "target", False, 10, **override) == run(None, "target", False, 10, **override)

    # Stop inside the first hit, then start again on the same worker pool.
    (root / "First.bsl").write_bytes(b"first")
    counts = []

    def cancel(hit=None, **flags):
        if flags.get("checked"):
            counts.append(flags["checked"])
        if hit:
            assert hit["modulePath"] == "First.bsl" and sum(counts) == 1
            raise ConnectionAbortedError

    for _ in range(5):
        counts.clear()
        try:
            with patch.object(bsl_service, "_search_files", side_effect=AssertionError("Python walk")):
                bsl_service.search_code(dump, "first", False, 10, panel=cancel)
        except ConnectionAbortedError:
            pass
        else:
            raise AssertionError("Cancellation ignored")
    assert run(core, "first", False, 10) == run(None, "first", False, 10)
    print("Module search: 120 comparisons and cancellation passed")


def exercise(base):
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
    dump.module_index = core.ModuleIndex()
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
