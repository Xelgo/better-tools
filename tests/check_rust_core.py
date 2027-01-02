"""Run the same reader operations with and without the installed development extension."""
from concurrent.futures import ThreadPoolExecutor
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ide/packages/desktop/one-c"))
import bsl_service
import mcp_methods
import mcp_search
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

    def fast(family, db, work, out, log):
        assert family == "8.3.27"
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
        db = dict(kind="file", useStandalone=True, fastExport=True, folder=str(base))
        _, generation, inventory, files = project_setup.prepare_export(base, db, base, target, "", activity, 2)
        assert generation == "b" * 40
        assert (target / "ConfigDumpInfo.xml").read_bytes() == b"new"
        assert not (target / "Catalogs").exists()
        assert inventory == project_setup.publication_inventory(target)
        assert set(files) == {"Configuration.xml"}

    with (workspace_scope(SimpleNamespace(runtime=base)),
          patch.object(fast_ibcmd, "check_reader", return_value="8.3.27"),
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


def cached_module_search(root, created):
    dump = Dump(root)
    native = core.ModuleIndex()
    candidates = []

    class Observe:
        def search(self, *args):
            def receive(n, path, revision, lines, state):
                if lines:
                    candidates.append(path)
                return args[-1](n, path, revision, lines, state)

            native.search(*args[:-1], receive)

    dump.module_index = Observe()

    def query(text, case=False, **options):
        candidates.clear()
        hits = bsl_service.search_code(dump, text, case, 100, panel=lambda *a, **kw: None, **options)
        return [item["match"] for item in hits["results"]]

    # The initial write must have left the two-second timestamp margin. A
    # rare character forces a Python callback if the file is actually scanned.
    time.sleep(max(0, 2.05 - (time.monotonic() - created)))
    path = root / "Child" / "Text.bsl"
    rel = "Child/Text.bsl"
    stamp = core.Cache(b"{}").probe(root, [rel])[0][0]
    assert not query("absent") and candidates == [rel]
    assert not query("other") and candidates == [rel]
    for word in ("ABSENT", "pReAbsentLonger"):
        assert not query(word)
        if stamp:
            assert not candidates
    assert query("text", whole_word=True) == []
    assert query("textbook") == ["Textbook"]
    assert query("strasse", case=True) == []
    assert query("strasse") == ["Straße"]
    assert query("absent", drafts={rel: "Absent"}) == ["Absent"]
    assert not query("absent")
    old = path.stat()
    path.write_bytes(path.read_bytes().replace(b"Textbook", b"Absent12"))
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert query("Absent12") == ["Absent12"]

    # A replacement of the same folder must invalidate the list even if
    # the new folder is given the old modification time.
    child = path.parent
    old = child.stat()
    child.rename(root.parent / "Removed")
    child.mkdir()
    (child / "New.bsl").write_bytes(b"Absent123")
    os.utime(child, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert query("Absent123") == ["Absent123"]
    outside = root.parent / "Elsewhere"
    outside.mkdir()
    (outside / "New.bsl").write_bytes(b"Elsewhere")
    child.rename(root.parent / "Moved")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(child))
    else:
        child.symlink_to(outside, target_is_directory=True)
        (root / "Alias.bsl").symlink_to(outside / "New.bsl")
    assert not query("Elsewhere")
    assert not candidates

    locked = dump.support
    locked.file_state = "Distributive"
    locked.new_warning_mode = 0
    locked.rules["item"] = (2, 0, 0)
    (root / "Locked.bsl").write_bytes(b"target")
    with patch.object(dump, "owner_id", side_effect=AssertionError("Redundant owner lookup")):
        hit, = bsl_service.search_code(dump, "target", False, 10)["results"]
        assert hit["readOnly"] and hit["modulePath"] == "Locked.bsl"
        # A call alone is a literal hit. One indexed row must not hide a later declaration.
        candidates.clear()
        (root / "Method.bsl").write_bytes("Straße();\rProcedure Straße()\rEndProcedure".encode())
        hit, = mcp_methods.search(dump, (), dict(query="STRASSE", match="exact"))["results"]
        assert candidates == ["Method.bsl"] and hit["name"] == "Straße" and hit["readOnly"]
        assert (hit["startLine"], hit["endLine"]) == (2, 3)


def paged_code_search(base):
    root = base / "Paged"
    rel = "Documents/Заказ/Ext/ObjectModule.bsl"
    path = root / rel
    path.parent.mkdir(parents=True)
    text = ('Процедура Печать()\r    Ёж();\r\n    // ёж\n    Т = "http://ЁЖ";\r'
            '    _ёж(); Ёж2();\n    Ёж();\rКонецПроцедуры')
    path.write_bytes(text.encode("utf-8-sig"))
    for hidden in (".metadata", "nested"):
        (root / hidden).mkdir()
        (root / hidden / "Hidden.bsl").write_bytes(path.read_bytes())
    dump = Dump(root)
    skip = {str(root / "nested")}
    projects = [("Учёт", dump, skip)]
    index = core.ModuleIndex()

    def run(**params):
        args = dict(query="ёж", contextLines=2, wholeWord=True, skipComments=True)
        args.update(params)
        dump.module_index = None
        python = mcp_search.search(projects, args, lambda: None)
        dump.module_index = index
        rust = mcp_search.search(projects, args, lambda: None)
        assert rust == python, (args, rust, python)
        return rust

    full = run()
    assert full["total"] == 3 and full["nextOffset"] is None
    rows = full["results"][0]["lines"]
    assert [r["line"] for r in rows] == list(range(1, 8))
    assert [(r["line"], r["method"]) for r in rows if r.get("match")] == [(i, "Печать") for i in (2, 4, 6)]
    first = run(limit=1)
    rest = run(offset=first["nextOffset"])
    assert first["results"][0]["lines"] + rest["results"][0]["lines"] == rows
    assert run(offset=3)["results"] == []
    assert run(caseSensitive=True)["total"] == 0
    assert run(wholeWord=False, skipComments=False, output="count") == dict(total=5, files=1)
    empty = run(moduleTypes=["manager"])
    assert empty["total"] == 0 and "moduleTypes" in empty["hint"]
    assert "hint" not in run(query="Ничего", objects=["Документ.Заказ"])
    assert "Document.Заказ" in run(query="Ничего", objects=["Document.Закз"])["hint"]
    assert run(query="Ё[жз]", regex=True, modulePath="заказ", objects=["Document.Заказ"], moduleTypes=["object"],
               output="files", includeExtensions=True)["results"] == [dict(projectName="Учёт", modulePath=rel, count=3)]
    # Rejecting boundaries or comments must not poison the shared literal-miss cache.
    assert not run(query="ёж2", caseSensitive=True)["results"]
    assert run(query="Ёж2")["total"] == 1
    assert run(query="ёж", skipComments=False)["total"] == 4

    # Native SHA-256 permits cache hits without a second Python read. Same-size edits must invalidate them.
    args = dict(query="печать")
    assert mcp_methods.search(dump, skip, args)["total"] == 1
    with patch.object(mcp_methods, "Module", side_effect=AssertionError("Reparsed unchanged text")), \
            patch.object(dump, "path", side_effect=AssertionError("Read a cached module twice")):
        assert mcp_methods.search(dump, skip, dict(query="печ"))["total"] == 1
    old = path.stat()
    path.write_bytes(text.replace("Печать", "Печник").encode("utf-8-sig"))
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    changed, = mcp_methods.search(dump, skip, dict(query="печ"))["results"]
    assert changed["name"] == "Печник"
    assert mcp_methods.search(dump, skip, args)["total"] == 0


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
    for i, rel in enumerate([*names, "nested/Hidden.bsl", ".metadata/Hidden.bsl", "Documents/Group2/Ext/Module.bin",
                             "Documents/.bt-abcd6789-11/Hidden.bsl"]):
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
    if os.name == "posix" and os.geteuid() != 0:
        # Exercise both inline expansion and a folder queued as a separate job.
        tree = base / "Methods"
        denied = tree / "Hidden"
        denied.mkdir(parents=True)
        (denied / "Module.bsl").write_bytes(b"Procedure Target()\nEndProcedure")
        (tree / "Visible.bsl").write_bytes(b"Procedure Target()\nEndProcedure")
        project = Dump(tree)
        mode = denied.stat().st_mode
        denied.chmod(0)
        try:
            for width in (0, 9):
                for i in range(width):
                    (tree / str(i)).mkdir()
                project.module_index = core.ModuleIndex()
                code = mcp_search.search([("Test", project, ())], dict(query="Target", output="count"), lambda: None)
                assert code["incomplete"] and code["unread"] == ["Hidden/"] and code["total"] == 1
                found = mcp_methods.search(project, (), dict(query="Target"))
                assert found["incomplete"] and found["unread"] == ["Hidden/"]
                assert found["total"] == 1 and found["results"][0]["modulePath"] == "Visible.bsl"
        finally:
            denied.chmod(mode)
    print("Module search: 120 comparisons and cancellation passed")


def exercise(base):
    check_link_fallback(base)
    check_export(base)
    root = base / "Исходники"
    root.mkdir()
    (root / "Configuration.xml").write_bytes(b"config")
    for ignored in [".metadata/BetterTools", ".BetterTools", ".git", "Catalogs/.metadata",
                    ".bt-0123abcd-0", "Catalogs/.BT-ABCDef01-12"]:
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
    visible = ".bt-0123abcd-x/test.bsl"
    (root / visible).parent.mkdir()
    (root / visible).write_bytes(b"visible")
    candidates = core.UsageFilter(_FOLD, [b"ignored", b"visible"])
    assert candidates.rename_candidates(root, set(bsl_service.EXCLUDED_DIRS), set(), 2) == [visible]
    assert compare("Modules", lambda _: list(bsl_service.project_files(Dump(root)))) == [visible]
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
        cached = Path(folder) / "Cached"
        (cached / "Child").mkdir(parents=True)
        (cached / "Child/Text.bsl").write_bytes("Textbook Straße".encode())
        created = time.monotonic()
        exercise(Path(folder))
        module_search(Path(folder))
        paged_code_search(Path(folder))
        cached_module_search(cached, created)
    if args.inventory:
        files = compare("Inventory dump", lambda _: sources.inventory(args.inventory.resolve()))
        print(len(files), "files")
        info = args.inventory / "ConfigDumpInfo.xml"
        if info.is_file():
            text = info.read_text("utf-8-sig")
            compare("VersionIndex", lambda _: vars(incremental.VersionIndex(text)))
