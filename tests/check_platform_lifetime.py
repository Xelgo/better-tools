"""Windows process isolation across two IDE readers, without an installed 1C platform."""

from contextlib import ExitStack
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(MODULE))


def reader(root, engine):
    import projects

    # Keep the real launch options and replace only the platform executables.
    popen = subprocess.Popen

    def probe(args, **kwargs):
        if isinstance(args, str) or Path(args[0]).name not in ("1cv8.exe", "ibcmd.exe"):
            return popen(args, **kwargs)
        assert kwargs["stdin"] == subprocess.DEVNULL
        worker = popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        print(Path(args[0]).name, worker.pid, flush=True)
        return worker

    class Workspace(projects.Workspace):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            (root / "1Cv8.1CD").touch()
            (root / "ibcmd.exe").touch()
            self.platform.versions = {"1.0": root}
            app = {"base": dict(kind="file", folder=str(root), name="Test")}
            self.platform.start(app, [], dict(command="designer"))
            self.platform.start(app, [], dict(command="backup", path=str(root / "test.dt"), engine=engine))

    projects.Workspace = Workspace
    subprocess.Popen = probe
    sys.argv = ["app.py", "--electron-bsl", "--port", "0", str(root)]
    runpy.run_path(str(MODULE / "app.py"), run_name="__main__")


def check(normal, crash):
    import _winapi as win

    def alive(handle, timeout=0):
        return win.WaitForSingleObject(handle, timeout) == win.WAIT_TIMEOUT

    def cleanup(handle):
        if alive(handle):
            win.TerminateProcess(handle, 1)
            win.WaitForSingleObject(handle, 5000)
        win.CloseHandle(handle)

    def start(engine):
        root = str(Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve())
        proc = stack.enter_context(
            subprocess.Popen(
                [sys.executable, "-I", __file__, "--reader", root, engine],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                env=dict(os.environ, ZCODE_DATA_BASE_DIR=root, TEMP=root, TMP=root),
            )
        )
        stack.callback(proc.kill)
        deadline = threading.Timer(15, proc.kill)
        deadline.start()
        stack.callback(deadline.cancel)
        handles = []
        names = []
        for _ in range(3):
            line = proc.stdout.readline()
            assert line, f"Reader failed to start {engine}"
            if line.startswith("http://127.0.0.1:"):
                continue
            name, pid = line.split()
            handle = win.OpenProcess(win.SYNCHRONIZE | 0x0001, False, int(pid))  # PROCESS_TERMINATE
            stack.callback(cleanup, handle)
            handles.append(handle)
            names.append(name)
        deadline.cancel()
        assert names == ["1cv8.exe", "ibcmd.exe" if engine == "ibcmd" else "1cv8.exe"], names
        assert all(alive(handle) for handle in handles)
        return proc, *handles

    with ExitStack() as stack:
        first, window, worker = start(normal)
        second, other_window, other_worker = start(crash)
        first.stdin.close()
        assert first.wait(10) == 0
        assert not alive(worker, 3000), f"{normal} survived Electron pipe closure"
        assert alive(window) and alive(other_window) and alive(other_worker)
        second.kill()
        second.wait(10)
        assert not alive(other_worker, 3000), f"{crash} survived reader termination"
        assert alive(window) and alive(other_window)


def check_hard_stop():
    from platform1c import Platform

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "1Cv8.1CD").touch()
        (root / "ibcmd.exe").touch()
        source = root / "backup.dt"
        source.touch()
        platform = Platform()
        platform.versions = {"1.0": root}
        app = {"id": "test", "base": {"kind": "file", "folder": str(root), "name": "Test"}}
        popen = subprocess.Popen
        started = threading.Event()
        children = []

        def probe(args, **kwargs):
            assert "/RestoreIB" in args or args[1:3] == ["infobase", "restore"]
            child = popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
            children.append(child)
            started.set()
            return child

        previous = None
        with patch("subprocess.Popen", side_effect=probe):
            for engine in ("designer", "ibcmd"):
                started.clear()
                finished = threading.Event()
                drain = platform.drain_builds

                def complete(result, drain=drain, finished=finished):
                    drain(result)
                    finished.set()

                with patch.object(platform, "drain_builds", side_effect=complete):
                    try:
                        job = platform.start(app, [], {
                            "command": "restore", "path": str(source), "engine": engine, "confirm": "test",
                        })
                        assert started.wait(5), platform.progress
                        token = job["process"]["stopToken"]
                        try:
                            platform.stop_operation(previous)
                        except ValueError:
                            pass
                        else:
                            raise AssertionError("Stale stop accepted")
                        assert children[-1].poll() is None
                        platform.stop_operation(token)
                        assert children[-1].wait(2) != 0
                        assert finished.wait(2) and platform.progress["state"] == "cancelled", platform.progress
                        assert platform.progress["process"]["steps"][-1]["state"] == "cancelled"
                        previous = token
                    finally:
                        for child in children:
                            child.kill()
                            child.wait(5)


def check_rejected_launches():
    import reader_processes as processes

    def rejected(message):
        with patch("subprocess.Popen") as launch:
            try:
                processes.run_batch(["ibcmd.exe"])
            except OSError as exc:
                assert message in str(exc), exc
            else:
                raise AssertionError("Unexpected launch")
            launch.assert_not_called()

    processes.stop_batches()
    rejected("закрывается")
    with patch.object(processes, "_bind_windows_job", side_effect=OSError("job unavailable")):
        processes.bind_reader_lifetime()
        rejected("job unavailable")


if __name__ == "__main__" and os.name == "nt":
    if sys.argv[1:2] == ["--reader"]:
        reader(Path(sys.argv[2]), sys.argv[3])
    else:
        check("designer", "ibcmd")
        check("ibcmd", "designer")
        check_hard_stop()
        check_rejected_launches()
        print("Platform process isolation OK")
