"""Real stdio MCP against a disposable bound configuration and file database."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ide/packages/desktop/one-c"))
from metadata import Dump
from projects import Workspace
from storage import runtime

from check_metadata_scenarios import APP, MCP, reader, standalone


def exercise(root, version):
    src = root / "main"
    root = runtime(root)
    root.mkdir(parents=True)
    folder = Path("C:/Program Files/1cv8") / version / "bin"
    base = {
        "name": "Test",
        "kind": "file",
        "folder": str(root / "db"),
        "version": version,
        "useStandalone": True,
    }
    standalone.run(folder, base, "infobase", "create")
    standalone.export(folder, base, src)
    os.environ["ZCODE_DATA_BASE_DIR"] = str(src.parent / "profile")
    ws = Workspace(Dump(src))
    try:

        def bind(row):
            return ws.change(
                {
                    "op": "bind",
                    "owner": "main",
                    "base": row,
                    "revision": ws.state["revision"],
                }
            )

        (root / "unused").mkdir()
        (root / "unused" / "1Cv8.1CD").touch()
        app = bind(base)["apps"][0]["id"]
        bind(
            dict(base, name="Other", folder=str(root / "unused"), user="private-login")
        )
    finally:
        ws.close()

    with (
        reader(src) as url,
        subprocess.Popen(
            ["node", APP / "mcp.mjs", url],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            encoding="utf8",
        ) as proc,
    ):
        try:
            client = MCP(proc)
            call = client.call
            listing = call("list_projects")
            assert "private-login" not in str(listing) and str(root) not in str(listing)
            assert listing["projects"][0]["applications"][0]["id"] == app
            start = {"applicationId": app, "confirm": True}
            call("update_database", error=True, **start, projectName="unknown")
            call("update_database", error=True, confirm=True)
            call("update_database", error=True, applicationId=app)
            call("update_database", error=True, applicationId="unknown", confirm=True)
            call("update_database", error=True, **start, folder=base["folder"])

            def update_result(name, **args):
                answer = client.request("tools/call", dict(name=name, arguments=dict(projectName=client.project, **args)))
                result = answer["structuredContent"]
                assert bool(answer.get("isError")) == (result["state"] == "error"), answer
                return result

            def finish(result, state="done"):
                deadline = time.monotonic() + 180
                while result["state"] == "running":
                    assert time.monotonic() < deadline
                    result = update_result(
                        "get_database_update", operationId=result["operationId"]
                    )
                print(result["state"], result["message"][:160], flush=True)
                assert result["state"] == state and result["durationMs"] > 0, result
                return result

            name = "Тест" + uuid4().hex[:8]
            rel = f"CommonModules/{name}/Ext/Module.bsl"
            call("create_metadata", fqn="CommonModule." + name)
            rev = call("read_module_source", modulePath=rel)["revision"]
            call(
                "write_module_source", modulePath=rel, source="// initial", revision=rev
            )
            first = call("update_database", **start, waitSeconds=0)
            assert first["state"] == "running"
            done = finish(first)
            assert done["summary"]["databaseConfiguration"] == "applied"
            assert done["summary"]["syncState"] == "verified"
            assert done["summary"]["moduleCheck"] == "notRun"
            assert any("apply" in s.get("command", "") for s in done["steps"])
            repeat = finish(call("update_database", **start))
            assert "Нет изменений" in repeat["message"]
            call("get_database_update", error=True, operationId=first["operationId"])

            remote = root / "export"
            standalone.export(folder, base, remote)
            assert "initial" in (remote / rel).read_text("utf-8-sig")

            def incoming(text):
                (remote / rel).write_text(text, "utf-8-sig")
                standalone.run(
                    folder,
                    base,
                    "config",
                    "import",
                    "files",
                    "--partial",
                    "--base-dir=" + str(remote),
                    rel,
                )
                standalone.run(folder, base, "config", "apply", "--force")

            incoming("// incoming")
            for action in ["cancel", "stale", "update"]:
                review = finish(call("update_database", **start), "review")
                ref = {
                    "operationId": review["operationId"],
                    "reviewToken": review["reviewToken"],
                }
                row = next(r for r in review["diffs"] if r["file"] == rel)
                assert row["origin"] == "База" and "incoming" in row["right"]
                assert "initial" in (src / rel).read_text("utf-8-sig")
                detail = call("get_database_difference", **ref, index=row["id"])
                assert "initial" in detail["left"] and "incoming" in detail["right"]
                call("update_database", error=True, **start)
                call(
                    "resolve_database_update",
                    error=True,
                    **ref,
                    decision="update",
                    selected=[row["id"]],
                )
                call(
                    "resolve_database_update",
                    error=True,
                    **ref,
                    decision="update",
                    selected=[9999],
                    confirm=True,
                )
                if action == "cancel":
                    assert (
                        call("resolve_database_update", **ref, decision="cancel")[
                            "state"
                        ]
                        == "cancelled"
                    )
                else:
                    if action == "stale":
                        incoming("// incoming changed")
                    result = update_result(
                        "resolve_database_update",
                        **ref,
                        decision="update",
                        selected=[row["id"]],
                        confirm=True,
                    )
                    finish(result, "error" if action == "stale" else "done")
                call("resolve_database_update", error=True, **ref, decision="cancel")
            assert "incoming changed" in (src / rel).read_text("utf-8-sig")
            assert (
                "Нет изменений" in finish(call("update_database", **start))["message"]
            )

            # Changes on both sides require an explicit choice. A merged BSL result must reach 1C.
            incoming("// from database")
            rev = call("read_module_source", modulePath=rel)["revision"]
            call(
                "write_module_source",
                modulePath=rel,
                source="// from project",
                revision=rev,
            )
            review = finish(call("update_database", **start), "review")
            ref = {
                "operationId": review["operationId"],
                "reviewToken": review["reviewToken"],
            }
            row = next(r for r in review["diffs"] if r["file"] == rel)
            assert (
                row["origin"] == "Обе стороны"
                and "from project" in row["left"]
                and "from database" in row["right"]
            )
            merged = "// from database + from project"
            choice = dict(ref, decision="update", confirm=True, selected=[row["id"]],
                          moduleResults=[{"index": row["id"], "text": merged}])
            preview = call("resolve_database_update", **choice)
            assert preview["nothingStarted"] and preview["files"][0]["path"] == rel
            assert "from project" in (src / rel).read_text("utf-8-sig")
            result = finish(call("resolve_database_update", **choice, replacementToken=preview["replacementToken"]))
            assert any("apply" in s.get("command", "") for s in result["steps"])
            standalone.export(folder, base, root / "check")
            assert merged in (root / "check" / rel).read_text("utf-8-sig")
            assert merged in (src / rel).read_text("utf-8-sig")

            incoming("// project only")
            review = finish(call("update_database", **start), "review")
            ref = {
                "operationId": review["operationId"],
                "reviewToken": review["reviewToken"],
            }
            row = next(r for r in review["diffs"] if r["file"] == rel)
            result = finish(
                call(
                    "resolve_database_update",
                    **ref,
                    decision="project",
                    confirm=True,
                    selected=[row["id"]],
                )
            )
            assert not any("apply" in s.get("command", "") for s in result["steps"])
            assert "project only" in (src / rel).read_text("utf-8-sig")
        finally:
            proc.stdin.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp), sys.argv[1] if len(sys.argv) > 1 else "8.5.1.1529")
    print("MCP database update OK")
