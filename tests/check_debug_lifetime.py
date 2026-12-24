"""Run against an installed dbgs without opening an infobase or a real client."""
import argparse
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
import client_auth
import reader_processes
import storage
from debug_http import DebugHTTP
from platform1c import Platform


def exercise(folder, root):
    app = {"owner": "main", "id": "one", "base": {"name": "Probe", "kind": "file", "folder": str(root)}}
    settings = {"types": ["ManagedClient"], "errors": False, "filters": [], "points": [], "users": []}
    servers = []
    clients = []
    popen = subprocess.Popen

    def launch(args, **opts):
        if Path(args[0]).stem == "dbgs":
            assert opts.get("stdin") == subprocess.DEVNULL, "dbgs inherits reader input"
            child = popen(args, **opts)
            servers.append(child)
        else:
            assert args[1] == "ENTERPRISE"
            child = popen([sys.executable, "-c", "import time; time.sleep(45)"], **opts)
            clients.append(child)
        return child

    def start(platform, **options):
        with patch.object(platform, "platform_folder", return_value=folder):
            platform.start(app, [], dict(command="debug", debugSettings=settings, **options))
        return platform.debug_session

    def end(session, op):
        session.command({"op": op, "session": session.http.uid})
        session.close()

    def stopped(child):
        assert child.returncode is not None and child not in reader_processes._active, child.pid

    first, other = Platform(versions={}), Platform(versions={})
    try:
        with patch("subprocess.Popen", side_effect=launch):
            a = start(first)
            server, client = servers[-1], clients[-1]
            b = start(other)
            independent = servers[-1]
            end(a, "disconnect")
            stopped(server)
            assert client.poll() is None and independent.poll() is None
            a = start(first)
            end(a, "terminate")
            stopped(servers[-1])
            assert clients[-1].poll() is not None

            # No state polling from the UI after this client exits.
            a = start(first)
            clients[-1].terminate()
            clients[-1].wait(5)
            assert a.done.wait(6), "client exit did not close debugger"
            a.close()
            stopped(servers[-1])

            original = client_auth.spawn

            def fail_client(args, base, **opts):
                if base is not None:
                    raise OSError("client failed")
                return original(args, base, **opts)

            for failure in (
                patch.object(DebugHTTP, "attach", side_effect=ValueError("attach failed")),
                patch.object(DebugHTTP, "initial", side_effect=ValueError("init failed")),
                patch.object(client_auth, "spawn", side_effect=fail_client),
            ):
                count = len(servers)
                with failure:
                    try:
                        start(first)
                    except (ValueError, OSError) as exc:
                        assert str(exc) in ("client failed", "attach failed", "init failed"), exc
                    else:
                        raise AssertionError("expected a startup failure")
                assert len(servers) == count + 1
                stopped(servers[-1])

            with patch.object(reader_processes, "_job_error", OSError("unmanaged")):
                count = len(servers)
                try:
                    start(first)
                except OSError:
                    assert len(servers) == count
                else:
                    raise AssertionError("unmanaged dbgs started")

            # A local address supplied by another workspace is external too.
            count = len(servers)
            attached = start(first, debugUrl=b.http.address, debugAlias="OtherAlias", attachOnly=True)
            end(attached, "disconnect")
            assert len(servers) == count and independent.poll() is None
            other.close()
            stopped(independent)
            assert b.client.poll() is None
            start(first)
            reader_processes.stop_batches()
            first.close()
            stopped(servers[-1])
            assert clients[-1].poll() is None
    finally:
        with ExitStack() as cleanup:
            for proc in servers + clients:
                cleanup.callback(proc.wait, 5)
                cleanup.callback(proc.kill)
            first.close()
            other.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("platform_bin", type=Path)
    args = parser.parse_args()
    reader_processes.bind_reader_lifetime()
    workspace = SimpleNamespace(runtime=storage.runtime(args.workspace.resolve(strict=True)))
    with storage.workspace_scope(workspace), storage.temporary_directory(prefix="dbgs-") as tmp:
        exercise(args.platform_bin.resolve(strict=True), Path(tmp))
    print("Debugger lifecycle OK")
