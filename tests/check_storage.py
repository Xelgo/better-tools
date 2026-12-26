"""Exercise first launch, legacy migration and restart on disposable 1C sources."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import Dump, Workspace, read_layout, read_pins, write_pins
from git_workspace import execute
from metadata_merge import commit
from storage import project_data, workspace_scope, temporary_directory, process_env, replace_file, publish_new


with tempfile.TemporaryDirectory() as temp:
    base = Path(temp).resolve()
    root = base / "Выгрузка"
    root.mkdir()
    xml = root / "Configuration.xml"
    xml.write_text("<MetaDataObject><Configuration><Properties><Name>Test</Name></Properties>"
                   "</Configuration></MetaDataObject>", "utf8")
    original = xml.read_bytes()
    other = root / ".build/other-tool/config"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"unrelated")
    home = base / "profile/one-c"
    os.environ["ZCODE_DATA_BASE_DIR"] = str(home.parent)
    key = sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    backup = b"support data"
    name = sha256(backup).hexdigest() + ".bin"
    legacy = home / "support" / key / name
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(backup)
    state = dict(projects=[dict(id="main", label="Test", path=str(root), owner="", hashThreads=5)],
                 apps=[dict(id="test", owner="main", base=dict(kind="file", folder=str(base / "db")))],
                 defaults={"main": "test"}, revision=5)
    pins = [dict(mode="object", path="Configuration.xml")]
    layout = dict(version=1, docks=dict(left=["navigator"], right=[], bottom=[], top=[]), sizes={}, flipped=[])
    for folder, data in (("workspaces", state), ("tabs", pins), ("layouts", layout)):
        (home / folder).mkdir()
        (home / folder / (key + ".json")).write_text(json.dumps(data), "utf8")

    service = root / ".BetterTools"
    workspace = Workspace(Dump(root))
    try:
        assert workspace.hash_threads == 5
        assert "hashThreads" not in workspace.view()["projects"][0]
        file = workspace.file
        assert file.parent.parent == service and file.name == "workspace.json"
        assert workspace.state["apps"] == state["apps"] and workspace.state["defaults"] == state["defaults"]
        assert read_layout(workspace) == layout and read_pins(workspace) == pins
        assert next((root / ".metadata/BetterTools/projects").rglob(name)).read_bytes() == legacy.read_bytes()
        assert json.loads((home / "legacy/workspaces" / (key + ".json")).read_text("utf8")) == state
        write_pins(workspace, [])
        workspace.change(dict(op="unbind", id="test", revision=5))
    finally:
        workspace.close()
    old_settings = root / ".build/BetterTools"
    # Old .build folders predate both local identity and the language setting.
    (service / "workspace-id.json").unlink()
    language = file.with_name("language.json")
    assert json.loads(language.read_text("utf8")) == {"language": "ru"}
    language.rename(base / "initial-language.json")
    service.rename(old_settings)
    workspace = Workspace(Dump(root))
    try:
        assert not old_settings.exists() and (file.parent / "layout.json").is_file()
        assert json.loads(language.read_text("utf8")) == {"language": "ru"}
        assert workspace.hash_threads == 5
        assert "hashThreads" not in json.loads(file.read_text("utf8"))["projects"][0]
        assert workspace.file == file and not read_pins(workspace)
        assert not workspace.state["apps"] and workspace.state["revision"] == 6
    finally:
        workspace.close()
    file.unlink()
    workspace = Workspace(Dump(root))
    try:
        assert workspace.file.is_file() and workspace.state["revision"] == 6
        assert not workspace.state["apps"]
    finally:
        workspace.close()
    os.environ["ZCODE_DATA_BASE_DIR"] = str(base / "other")
    workspace = Workspace(Dump(root))
    try:
        assert workspace.hash_threads == 16
        assert workspace.file == file and workspace.state["revision"] == 6
        assert read_layout(workspace) == layout
        assert json.loads(workspace.index.read_text("utf8"))["storageId"] == file.parent.name
    finally:
        workspace.close()
    assert other.read_bytes() == b"unrelated" and xml.read_bytes() == original
    print("Migration, restart, shared workspace across profiles and unchanged source files OK")


with tempfile.TemporaryDirectory() as temp:
    base = Path(temp).resolve()
    root = base / "Область"
    root.mkdir()
    folder = root / ".BetterTools"
    folder.mkdir()
    (folder / ".gitignore").write_text("*\n", encoding="ascii")
    marker = folder / "workspace-id.json"
    key = sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    index = base / "new/one-c/workspaces" / (key + ".json")
    index.parent.mkdir(parents=True)
    linked = base / "External"
    linked.mkdir()
    (linked / "Configuration.xml").write_text("<MetaDataObject/>", encoding="utf8")
    rows = [dict(id="main", label="Primary", path=str(linked), kind="configuration", owner=""),
            dict(id=uuid4().hex, label="Offline", path=str(base / "Offline"), kind="extension", owner="main")]
    apps = [dict(id="test", owner="main", base=dict(kind="file", folder=str(base / "db")))]
    saved = dict(workspacePath=str(root), projects=rows, apps=apps, defaults={"main": "test"}, revision=12)
    blank = dict(workspacePath=str(root), projects=[], apps=[], defaults={}, revision=0)

    def registry(data):
        dest = folder / uuid4().hex / "workspace.json"
        dest.parent.mkdir()
        dest.write_text(json.dumps(data), "utf8")
        return dest

    original = registry(saved)
    placeholder = registry(blank)
    unrelated = registry(dict(saved, workspacePath=str(base / "Another")))
    index.write_text(json.dumps(dict(blank, storageId=placeholder.parent.name)), "utf8")
    before = {f: f.read_bytes() for f in (original, placeholder, unrelated)}
    for profile_name in ("new", "fresh", "new"):
        os.environ["ZCODE_DATA_BASE_DIR"] = str(base / profile_name)
        workspace = Workspace(Dump(root))
        try:
            assert workspace.file == original and workspace.state == saved
            assert json.loads(marker.read_text("utf8"))["storageId"] == original.parent.name
            assert json.loads(workspace.index.read_text("utf8")) == dict(saved, storageId=original.parent.name)
        finally:
            workspace.close()
    assert all(f.read_bytes() == content for f, content in before.items())
    backup, = (index.parent.parent / "legacy/workspaces").glob(key + ".*.json")
    assert json.loads(backup.read_text("utf8"))["storageId"] == placeholder.parent.name
    # A deliberately emptied registry must not bring back projects from an older copy.
    original.write_text(json.dumps(dict(blank, revision=13)), "utf8")
    competing = registry(saved)
    workspace = Workspace(Dump(root))
    try:
        assert workspace.file == original and not workspace.state["projects"]
    finally:
        workspace.close()
    marker.unlink()
    os.environ["ZCODE_DATA_BASE_DIR"] = str(base / "ambiguous")
    try:
        Workspace(Dump(root))
        raise AssertionError("Conflicting registries must not be merged automatically")
    except ValueError as error:
        assert "несколько" in str(error)
    assert not marker.exists() and competing.exists()
    print("Empty profile recovery, external and offline links, deliberate removals and conflicts OK")


# Pass a directory on another volume to exercise publication across drives.
with tempfile.TemporaryDirectory(dir=sys.argv[1] if len(sys.argv) > 1 else None) as external, \
        tempfile.TemporaryDirectory() as temp:
    base = Path(temp).resolve()
    area = base / "Workspace"
    area.mkdir()
    external = Path(external).resolve()
    src = external / "РасширениеПроекта"
    src.mkdir()
    cfg = (b"<MetaDataObject><Configuration><Properties><Name>Test</Name>"
           b"<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"
           b"</Properties></Configuration></MetaDataObject>")
    (src / "Configuration.xml").write_bytes(cfg)
    for sub in ["merge/" + uuid4().hex, "Removed/obj", "support", "xml"]:
        folder = src / ".build/BetterTools" / sub
        folder.mkdir(parents=True)
        (folder / "Configuration.xml").write_bytes(cfg)
    ws = Workspace(Dump(area), base / "profile/workspaces/test.json")
    try:
        ws.change(dict(op="project", path=str(src), kind="extension", revision=0))
        data = project_data(src, ws)
        assert data.is_relative_to(area) and len(list(data.rglob("Configuration.xml"))) == 4
        assert not (src / ".build").exists() and (src / ".BetterTools").exists()
        with workspace_scope(ws), temporary_directory() as scratch:
            assert Path(scratch).is_relative_to(area) and Path(process_env()["TEMP"]).is_relative_to(area)
            # The private incoming dump can read its own metadata during comparison.
            (Path(scratch) / "Configuration.xml").write_bytes(cfg)
            assert Dump(Path(scratch)).path("Configuration.xml").read_bytes() == cfg
            tmpfile = Path(scratch) / "out"
            tmpfile.write_bytes(b"first")
            publish_new(tmpfile, src / "test.txt")
            tmpfile.write_bytes(b"changed")
            replace_file(tmpfile, src / "test.txt")
            assert (src / "test.txt").read_bytes() == b"changed"
            token = uuid4().hex
            commit({src / "Configuration.xml": (cfg, cfg + b"\n")}, token)
            backup = data / "merge" / token / "0.copy"
            assert backup.read_bytes() == cfg
        repo = external / "local"
        execute(ws, dict(op="connect", project="main", revision=1, token=str(uuid4()), confirm=True,
                         root=str(repo), mode="new", folder="cfe/Test", source=str(src)))
        assert not src.exists() and (repo / "cfe/Test/Configuration.xml").read_bytes() == cfg + b"\n"
        assert project_data(repo / "cfe/Test", ws) == data and backup.read_bytes() == cfg
        assert not (repo / "cfe/Test/.metadata").exists() and not list(repo.rglob(".build"))
        assert not list((ws.runtime / "tmp").iterdir())
        print("External project migration, merge, publication and verified Git transfer OK", area.drive, src.drive)
    finally:
        ws.close()
