"""End-to-end synchronization in each connection mode on a disposable 1C database."""

import argparse
import os
import shutil
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from check_incremental import Dump, Update, VersionIndex, Workspace, catalog, create, installed, standalone
from metadata import xml
from project_setup import generation_id
from storage import runtime, temporary_directory, workspace_scope
from sync_hashes import file_digest


MODES = {
    "designer": (False, False),
    "ibcmd": (False, True),
    "designer-agent": (True, False),
    "ibsrv": (True, True),
}


def add_template(root, owner, name, kind):
    spec = dict(kind="Template", name=name, path=owner, templateType=kind, revision=file_digest(root / owner))
    descriptor = create(Dump(root), spec, ValueError)["item"]["path"]
    return descriptor[:-4] + "/Ext/Template"


def exercise(root, version, mode, outside):
    keep, autonomous = MODES[mode]
    src = root / "source"
    workspace = root / "workspace" if outside else src
    workspace.mkdir()
    with workspace_scope(SimpleNamespace(runtime=runtime(workspace))), temporary_directory(prefix="sync-") as scratch:
        tmp = Path(scratch)
        folder = installed()[version]
        base = dict(name="Sync", kind="file", folder=str(tmp / "db"), version=version, useStandalone=autonomous,
                    keepConnection=keep)
        standalone.run(folder, base, "infobase", "create")
        seed = tmp / "seed"
        standalone.export(folder, base, seed)
        paths = []
        for name in ("First", "Second"):
            dump = Dump(seed)
            create(dump, dict(kind="CommonModule", name=name, revision=catalog(dump)["revision"]), ValueError)
            rel = f"CommonModules/{name}/Ext/Module.bsl"
            paths.append(rel)
            (seed / rel).write_text("// original\n", "utf-8-sig")
        first, second = paths
        owners = []
        for kind in ("DataProcessor", "Document", "Catalog", "Report"):
            dump = Dump(seed)
            spec = dict(kind=kind, name="Sample" + kind, revision=catalog(dump)["revision"])
            owners.append(create(dump, spec, ValueError)["item"]["path"])
        neighbor = add_template(seed, owners[0], "Neighbor", "TextDocument") + ".txt"
        (seed / neighbor).write_text("Keep me\r\n", "utf-8-sig")
        standalone.run(folder, base, "config", "import", seed)
        standalone.run(folder, base, "config", "apply", "--force")
        initial = tmp / "initial"
        standalone.export(folder, base, initial)
        generation = generation_id(folder, dict(base, useStandalone=True), "", None, "initial")
        assert generation
        shutil.copytree(initial, src, dirs_exist_ok=True)

        with patch.dict(os.environ, {"ZCODE_DATA_BASE_DIR": str(tmp / "profile")}):
            ws = Workspace(Dump(workspace))
            ws.start_guard()

            def change(**args):
                return ws.change(dict(revision=ws.state["revision"], **args))

            def wait(expected):
                deadline = time.monotonic() + 180
                while ws.platform.busy():
                    assert time.monotonic() < deadline, ws.platform.progress
                    time.sleep(.05)
                result = ws.platform.progress
                assert result["state"] == expected, result
                if keep:
                    agent = ws.main_connection.connected(ws.main_base())
                    assert agent and agent.autonomous == autonomous and agent.alive()
                    assert agent.generations.get("")
                else:
                    assert not ws.main_connection.base
                return result

            def update(expected="done"):
                options = {} if keep else {"engine": mode}
                change(op="run", id=app["id"], command="update", confirm=app["id"], **options)
                return wait(expected)

            def writes(result):
                return [s for s in result["process"]["steps"]
                        if any(x in s.get("command", "") for x in ("/LoadConfigFromFiles", "ibcmd config import"))]

            def partial(result, count=1):
                commands = writes(result)
                assert len(commands) == 1 and commands[0]["title"].endswith(f"файлов {count}"), result
                command = commands[0]["command"]
                assert "-partial" in command, command
                assert ("Агент" in command) == keep and ("-UpdateConfigDumpInfo" in command) == keep
                assert ("ibcmd" in command) == (mode == "ibcmd")

            def external(rel, value):
                if keep:
                    ws.main_connection.pause()
                (seed / rel).write_text(value + "\n", "utf-8-sig")
                standalone.run(folder, base, "config", "import", "files", "--partial", "--base-dir=" + str(seed), rel)
                standalone.run(folder, base, "config", "apply", "--force")
                if keep:
                    ws.start_main_connection()

            def receive(rel, origin, *, cancel=False):
                before = snapshot.state_file("").read_bytes()
                job = update("review")
                assert not writes(job)
                review = change(op="review", token=job["review"])
                rows = review["rows"]
                assert [(r["file"], r["origin"]) for r in rows] == [(rel, origin)], rows
                assert snapshot.state_file("").read_bytes() == before
                if cancel:
                    change(op="cancelMerge", token=job["review"])
                    assert snapshot.state_file("").read_bytes() == before
                    return
                change(op="merge", token=job["review"], confirm=True, selected=[rows[0]["id"]],
                       resume=True, application=app["id"])
                return wait("done")

            try:
                if outside:
                    change(op="project", path=str(src))
                owner = ws.state["projects"][0]["id"]
                app = change(op="bind", owner=owner, base=base)["apps"][0]
                snapshot = Update(ws, app, ws.state["projects"], {"command": "update"})
                snapshot.generations[""] = generation
                snapshot.record("", VersionIndex.read(initial))
                change(op="run", command="debugCheck", id=app["id"])
                startup = wait("done")
                assert not startup["debugReason"], startup
                if keep:
                    assert ws.main_connection.connected(ws.main_base()).generations[""] == generation
                else:
                    probe = "ibcmd config generation-id" if autonomous else "/GetConfigGenerationID"
                    assert any(probe in step.get("command", "") for step in startup["process"]["steps"]), startup
                assert not writes(update())
                print(mode, version, "startup OK", flush=True)
                sheets = [add_template(src, owner, "Print", "SpreadsheetDocument") + ".xml" for owner in owners]
                partial(update(), 3 * len(owners))
                for rel in sheets:
                    path = src / rel
                    path.write_bytes(path.read_bytes().replace(b"<size>10</size>", b"<size>14</size>"))
                partial(update(), 2 * len(owners))
                assert not writes(update())
                print(mode, version, "templates OK", flush=True)
                (src / first).write_text("// outgoing\n", "utf-8-sig")
                partial(update())
                assert snapshot.saved("")["generationId"] != generation
                print(mode, "outgoing OK", flush=True)
                external(second, "// incoming")
                assert not writes(receive(second, "База"))
                assert (src / second).read_text("utf-8-sig").strip() == "// incoming"
                print(mode, "incoming OK", flush=True)
                (src / first).write_text("// both local\n", "utf-8-sig")
                external(second, "// both remote")
                partial(receive(second, "База"))
                assert (src / first).read_text("utf-8-sig").strip() == "// both local"
                assert (src / second).read_text("utf-8-sig").strip() == "// both remote"
                print(mode, "two-way OK", flush=True)
                (src / second).write_text("// conflicting local\n", "utf-8-sig")
                external(second, "// conflicting remote")
                receive(second, "Обе стороны", cancel=True)
                assert (src / second).read_text("utf-8-sig").strip() == "// conflicting local"
                assert not writes(receive(second, "Обе стороны"))
                assert not writes(update())
                if keep:
                    ws.main_connection.pause()
                final = tmp / "final"
                standalone.export(folder, base, final)
                saved = snapshot.saved("")
                assert saved["generationId"] == generation_id(folder, dict(base, useStandalone=True), "", None, "final")
                assert not saved["index"].differences(VersionIndex.read(final))
                for rel in sheets:
                    assert xml(final / rel).findtext("columns/size") == "14"
                assert (final / neighbor).read_text("utf-8-sig").strip() == "Keep me"
                for rel, value in [(first, "// both local"), (second, "// conflicting remote")]:
                    assert (src / rel).read_text("utf-8-sig").strip() == value
                    assert (final / rel).read_text("utf-8-sig").strip() == value
                assert not outside or not (src / ".metadata").exists()
                print(mode, version, "conflict, cancel, resume, final index OK", flush=True)
            finally:
                ws.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--version", default="8.5.1.1529")
    parser.add_argument("--outside", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        exercise(Path(root), args.version, args.mode, args.outside)
