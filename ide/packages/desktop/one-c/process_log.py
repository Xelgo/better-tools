"""One writer in the platform queue. Published snapshots never change during an HTTP read."""

import os
import time

from language import tr

from reader_processes import BatchControl


class PlatformFailure(ValueError):
    """Keep the original 1C diagnostic available until session details have been extracted."""

    def __init__(self, message, output, *, reason=None, details=""):
        super().__init__(message)
        self.output = output
        self.reason = reason
        self.details = details


def command_name(flags, standalone):
    # Only operation names from the fixed plan. Never include connection arguments or paths.
    if standalone:
        parts = list(flags[:2])
        if len(flags) > 2 and flags[2] in ("info", "all-extensions", "files"):
            parts.append(flags[2])
        if flags[:3] == ["config", "import", "files"]:
            parts.extend(["--partial", "--archive"])
        return "ibcmd " + " ".join(parts)
    switches = ("/UpdateDBCfg", "-Extension", "-Archive", "-listFile", "-partial", "-AllExtensions", "-ConfigDumpInfoOnly",
                "-ConfigLogicalIntegrity", "-LogIntegrity", "-TestOnly", "-UpdateConfigDumpInfo")
    command = "1cv8 DESIGNER " + " ".join([flags[0], *(f for f in flags[1:] if f in switches)])
    return command + (" -SessionTerminate force" if "-SessionTerminate" in flags else "")


def command_engine(command):
    if command.startswith("ibcmd-rs "):
        return "ibcmd-rs"
    if command.startswith("ibcmd "):
        return "ibcmd"
    if command.startswith("1cv8 "):
        return "designer"
    if command.startswith(tr("Агент Конфигуратора") + " · "):
        return "designerAgent"
    if command.startswith(tr("Агент ibsrv") + " · "):
        return "ibsrv"
    if command.startswith("rac "):
        return "rac"
    return None


def timings(process):
    """One clock reading for a running operation and all its steps. Never mutate published data."""
    now = time.time()

    def elapsed(item):
        return max(0, round(1000 * (item.get("ended", now) - item.get("started", now))))

    steps = [dict(step, durationMs=elapsed(step)) for step in process.get("steps", [])]
    for step in steps:
        if step.get("state") == "running" and step.get("previousFiles", 0) > step.get("files", 0):
            step["estimatedRemainingFiles"] = step["previousFiles"] - step["files"]
    duration = elapsed(process)
    result = dict(durationMs=duration, steps=steps)
    commands = [step for step in steps if step.get("engine")]
    if commands:
        platform = sum(step.get("platformMs", step["durationMs"]) for step in commands)
        result.update(platformMs=min(platform, duration), ideMs=max(0, duration - platform))
    return result


class ProcessLog:
    def __init__(self, publish, title, total, previous=None, *, event=None):
        previous = previous or {}
        self.control = BatchControl(self)
        self.event = event
        self.importing = False
        self.fast_export_failed = False
        self.fast_export_reason = ""
        self.fast_exported = False
        self.publish = publish
        self.title = title
        self.started = previous.get("started", time.time())
        self.total = previous.get("total", 0) + total
        self.completed = previous.get("done", 0) + total
        self.done = previous.get("done", 0)
        self.steps = list(previous.get("steps", []))
        self.merged_projects = previous.get("mergedProjects", [])
        self.current = None
        self.last_report = 0
        self.database_update = {}

    def snapshot(self):
        steps = self.steps + ([self.current.copy()] if self.current else [])
        result = {"title": self.title, "started": self.started, "total": self.total, "done": self.done, "steps": steps}
        if self.database_update:
            result["databaseUpdate"] = self.database_update.copy()
        if not self.control.committed:
            result["stopToken"] = self.control.token
        if self.merged_projects:
            result["mergedProjects"] = self.merged_projects
        return result

    def close_step(self, state):
        if self.current:
            self.steps.append(dict(self.current, state=state, ended=time.time()))
            self.current = None

    def step(self, title, command=None):
        self.control.check()
        self.close_step("done")
        self.current = {"title": title, "state": "running", "started": time.time()}
        if command:
            self.current["command"] = command
            engine = command_engine(command)
            if engine:
                self.current["engine"] = engine
            if engine in ("designer", "designerAgent"):
                self.current["threads"] = 1
            if engine in ("ibcmd", "ibcmd-rs") and "config export" in command:
                self.current["cores"] = getattr(os, "process_cpu_count", os.cpu_count)()
        self.publish(self.snapshot())

    def command(self, name):
        self.control.check()
        self.current["command"] = name
        if engine := command_engine(name):
            self.current["engine"] = engine
        self.publish(self.snapshot())

    def returned(self, code):
        # Exit status and validation of the output are independent.
        self.current["code"] = code
        if self.current.get("engine"):
            self.current["platformMs"] = max(0, round(1000 * (time.time() - self.current["started"])))

    def files(self, done, total, *, reused=None):
        self.control.check()
        self.current.update(files=done, fileCount=total)
        if reused is not None:
            self.current["reused"] = reused
        now = time.monotonic()
        if done == total or now - self.last_report >= 0.2:
            self.publish(self.snapshot())
            self.last_report = now

    def finish(self, state):
        self.close_step(state if state in ("error", "cancelled") else "done")
        if state == "done":
            self.done = self.completed
        result = dict(self.snapshot(), ended=time.time())
        result.update(timings(result))
        result.pop("stopToken", None)
        return result
