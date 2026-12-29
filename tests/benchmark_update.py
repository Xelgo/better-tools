"""Compare batch updates, one agent per update and a kept agent on a disposable file base.

Run from the checkout root with psutil, Node (ssh2), and the chosen 1C installed:
python tests/benchmark_update.py 8.3.27.2214 --workspace PATH --projects-parent PATH
Use --outside to attach independent sources to the disposable test workspace.
Each line of stdout is JSON. RSS covers 1C executables only, sampled every 25 ms.
The supplied workspace is used for scratch, never as the test project.
"""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

import psutil

from check_incremental import Dump, Workspace, catalog, create, installed, standalone
import client_auth
import project_setup
from platform_session import WorkspaceConnection
from storage import is_service_path, runtime, temporary_directory, workspace_scope


MODES = ("designer-once", "designer-kept", "ibsrv-once", "ibsrv-kept", "designer-batch", "ibcmd-batch")
EXTENSION = "Benchmark"
PLATFORM = {"1cv8", "ibsrv", "ibcmd"}


def report(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def edit(addon, count, number):
    for i in range(count):
        path = addon / f"CommonModules/BM_Module{i}/Ext/Module.bsl"
        path.write_text(f"Функция Проба() Экспорт\n    Возврат {number};\nКонецФункции\n", "utf-8-sig")
    config = addon / "Configuration.xml"
    text, changed = re.subn(r"<Version(?:\s*/>|>[^<]*</Version>)", f"<Version>1.0.0.{number}</Version>",
                            config.read_text("utf-8-sig"))
    assert changed == 1
    config.write_text(text, "utf-8-sig")


def verify(folder, base, addon):
    with temporary_directory(prefix="verify-") as tmp:
        target = Path(tmp) / "export"
        standalone.export(folder, base, target, extension=EXTENSION)
        for i in range(10):
            path = Path(f"CommonModules/BM_Module{i}/Ext/Module.bsl")
            assert (target / path).read_text("utf-8-sig").strip() == (addon / path).read_text("utf-8-sig").strip()
        version = re.search(r"<Version>[^<]+</Version>", (addon / "Configuration.xml").read_text("utf-8-sig"))
        assert version and version.group() in (target / "Configuration.xml").read_text("utf-8-sig")


class Meter:
    """Measure the platform executables we actually started, including short-lived batches."""

    def __init__(self):
        self.ensure = WorkspaceConnection.ensure
        self.close = WorkspaceConnection.close
        self.close_time = 0
        self.agent = None
        self.connecting = False
        self.generations = []
        self.designer_run = project_setup.run
        self.standalone_run = standalone.run
        self.spawn = client_auth.spawn
        self.processes = []
        self.stop = threading.Event()
        self.peak = 0

    def connect(self, *args, **kwargs):
        self.connecting = True
        try:
            self.agent = self.ensure(*args, **kwargs)
            return self.agent
        finally:
            self.connecting = False

    def disconnect(self, connection):
        start = monotonic()
        self.close(connection)
        self.close_time += monotonic() - start

    def generation(self, target, run, *args, **kwargs):
        start = monotonic()
        try:
            return run(*args, **kwargs)
        finally:
            self.generations.append(dict(target=target, connecting=self.connecting,
                                         ms=round(1000 * (monotonic() - start), 3)))

    # Measure below the file-base generation cache. Only actual platform requests count.
    def designer(self, args, *values, **kwargs):
        if "/GetConfigGenerationID" in args:
            target = args[args.index("-Extension") + 1] if "-Extension" in args else "main"
            return self.generation(target, self.designer_run, args, *values, **kwargs)
        return self.designer_run(args, *values, **kwargs)

    def ibcmd(self, folder, base, *args, **kwargs):
        if args[:2] == ("config", "generation-id"):
            target = next((arg.split("=", 1)[1] for arg in args if str(arg).startswith("--extension=")), "main")
            return self.generation(target, self.standalone_run, folder, base, *args, **kwargs)
        return self.standalone_run(folder, base, *args, **kwargs)

    def launch(self, args, *values, **options):
        process = self.spawn(args, *values, **options)
        name = Path(args[0]).stem.lower()
        if name in PLATFORM:
            self.processes.append((name, process))
        return process

    def rss(self):
        total = 0
        for _, process in self.processes:
            if process.poll() is None:
                try:
                    total += psutil.Process(process.pid).memory_info().rss
                except psutil.NoSuchProcess:
                    pass
        return round(total / 2**20, 1)

    def sample(self):
        while not self.stop.wait(.025):
            self.peak = max(self.peak, self.rss())


def exercise(ws, folder, base, addon, args):
    def change(**params):
        return ws.change(dict(revision=ws.state["revision"], **params))

    if args.outside:
        change(op="project", path=str(addon.parent / "main"))
    owner = ws.state["projects"][0]["id"]
    key = change(op="bind", owner=owner, base=base)["apps"][0]["id"]
    change(op="project", kind="extension", path=str(addon))
    extension = ws.state["projects"][1]["id"]
    change(op="project", id=extension, owner=owner, path=str(addon))
    change(op="updates", id=key, updates=[owner, extension])

    def update(command, **params):
        if command == "extension":
            params["extension"] = extension
        change(op="run", command=command, id=key, confirm=key, **params)
        deadline = monotonic() + 300
        while ws.platform.busy():
            if monotonic() > deadline:
                raise TimeoutError(ws.platform.progress["message"])
            sleep(.005)
        job = ws.platform.progress
        if job["state"] != "done":
            raise RuntimeError(job["message"])
        return [step.get("command", "") for step in job["process"]["steps"]]

    update("update", engine="ibcmd")
    for i in range(args.modules):
        dump = Dump(addon)
        create(dump, dict(kind="CommonModule", name=f"BM_Module{i}", revision=catalog(dump)["revision"]), ValueError)
    edit(addon, args.modules, 0)
    update("update", engine="ibcmd")

    def bind(props):
        change(op="bind", owner=owner, id=key, base=props)
        assert ws.state["apps"][0]["updates"] == [owner, extension]

    number = 0
    for mode in args.modes:
        try:
            number = measure(ws, folder, base, addon, args.repeats, mode, number, bind, update)
        except RuntimeError as error:
            # The database may have accepted a write before its index failed verification.
            # Inspect the disposable base after shutdown. Never retry the failed update.
            report(mode=mode, error=str(error))
            try:
                verify(folder, base, addon)
            except (AssertionError, ValueError, OSError) as check:
                report(mode=mode, confirmed_after_error=False, reason=str(check))
            else:
                report(mode=mode, confirmed_after_error=True)
            raise
        verify(folder, base, addon)
        report(mode=mode, verified=number)


def measure(ws, folder, base, addon, repeats, mode, number, bind, update):
    engine, lifecycle = mode.split("-")
    autonomous = engine in ("ibcmd", "ibsrv")
    connection = ws.main_connection
    connection.pause()
    meter = Meter()
    monitor = threading.Thread(target=meter.sample, daemon=True)
    monitor.start()
    try:
        with (patch.object(client_auth, "spawn", meter.launch),
              patch.object(WorkspaceConnection, "ensure", autospec=True, side_effect=meter.connect),
              patch.object(WorkspaceConnection, "close", autospec=True, side_effect=meter.disconnect),
              patch.object(project_setup, "run", meter.designer),
              patch.object(standalone, "run", meter.ibcmd)):
            # Start the kept agent explicitly so warm-up has its own timer.
            props = dict(base, useStandalone=autonomous, keepConnection=lifecycle == "kept")
            with patch.object(ws, "start_main_connection", lambda: None):
                bind(props)
            held = None
            if lifecycle == "kept":
                t = monotonic()
                held = connection.ensure(folder, ws.main_base())
                assert held and held.alive() and held.autonomous == autonomous
                startup = monotonic() - t
                sleep(.5)
                report(mode=mode, start_s=round(startup, 4), pid=held.process.pid, idle_mib=meter.rss(),
                       generations=meter.generations)
            for run in range(1, repeats + 1):
                for command in ("update", "extension"):
                    for count in (1, 10, 0):
                        if count:
                            number += 1
                            edit(addon, count, number)
                        trial(mode, meter, connection, held, update, command, run, count)
    finally:
        connection.pause()
        meter.stop.set()
        monitor.join()
    assert all(p.poll() is not None for _, p in meter.processes)
    return number


def trial(mode, meter, connection, held, update, command, run, count):
    engine, lifecycle = mode.split("-")
    batch = lifecycle == "batch"
    once = lifecycle == "once"
    autonomous = engine in ("ibcmd", "ibsrv")
    meter.generations.clear()
    before = len(meter.processes)
    meter.peak = meter.rss()
    meter.close_time = 0
    meter.agent = None
    options = {"engine": engine} if batch else {}
    start = monotonic()
    commands = update(command, **options)
    finish = monotonic()
    if not batch:
        assert meter.agent and meter.agent.autonomous == autonomous
        assert not meter.agent.alive() if once else meter.agent is held and held.alive()
    new = meter.processes[before:]
    actual = [name for name, _ in new]
    if batch:
        assert actual and set(actual) == ({"ibcmd"} if autonomous else {"1cv8"})
    else:
        assert actual == (["ibsrv" if autonomous else "1cv8"] if once else [])
    if held is None:
        assert not connection.session and all(p.poll() is not None for _, p in new)
    writes = [c for c in commands if "/LoadConfigFromFiles" in c or "ibcmd config import" in c]
    assert len(writes) == int(count > 0), commands
    if count:
        assert "-partial" in writes[0] and ("-Extension" in writes[0] or engine == "ibcmd"), commands
    else:
        assert not any("/UpdateDBCfg" in c or "ibcmd config apply" in c for c in commands)
    report(mode=mode, run=run, command=command, modules=count, seconds=round(finish - start, 4),
           close_s=round(meter.close_time, 4), starts=len(new), peak_mib=meter.peak,
           idle_mib=meter.rss(), pid=held.process.pid if held else None, generations=meter.generations)


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to keep benchmark checks enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--projects-parent", type=Path)
    parser.add_argument("--outside", action="store_true")
    parser.add_argument("--modules", type=int, default=256)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--modes", choices=MODES, nargs="+", default=MODES)
    args = parser.parse_args()
    if args.modules < 10 or args.repeats < 1 or not args.workspace.is_dir():
        parser.error("Choose an existing workspace, at least 10 modules and a positive repeat count")
    if args.projects_parent is None:
        args.projects_parent = args.workspace.resolve().parent
    if not args.projects_parent.is_dir() or is_service_path(args.projects_parent.resolve()):
        parser.error("Choose an existing parent for disposable test projects")
    folder = installed()[args.version]
    report(version=args.version, modules=args.modules, repeats=args.repeats, outside=args.outside, modes=args.modes)
    area = SimpleNamespace(runtime=runtime(args.workspace.resolve()))
    with (workspace_scope(area), temporary_directory(prefix="bench-") as tmp,
          tempfile.TemporaryDirectory(prefix="bench-projects-", dir=args.projects_parent) as projects):
        root = Path(tmp)
        src = Path(projects).resolve() / "main"
        addon = src.parent / "addon"
        workspace = src.parent / "workspace" if args.outside else src
        base = dict(kind="file", name="Bench", folder=str(root / "db"), version=args.version)
        standalone.run(folder, base, "infobase", "create")
        standalone.export(folder, base, src)
        standalone.run(folder, base, "config", "extension", "create", "--name=" + EXTENSION, "--name-prefix=BM_")
        standalone.export(folder, base, addon, extension=EXTENSION)
        workspace.mkdir(exist_ok=True)
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile")), closing(Workspace(Dump(workspace))) as ws:
            ws.start_guard()
            with workspace_scope(ws):
                exercise(ws, folder, base, addon, args)
        assert not (addon / ".metadata").exists()
        assert not args.outside or not (src / ".metadata").exists()


if __name__ == "__main__":
    main()
