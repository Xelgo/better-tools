"""Refresh the metadata shared by project, editor and saved-file diagnostics."""
from pathlib import Path
import threading
import time

QUIET = 2
LOAD_TIMEOUT = 60


class LspError(RuntimeError):
    def __init__(self, error):
        super().__init__(error.get("message", "LSP error"))
        self.code = error.get("code")


def resolve_reply(future, message):
    if "error" in message:
        future.set_exception(LspError(message["error"]))
    else:
        future.set_result(message.get("result"))


class Metadata:
    def __init__(self, server):
        self.server = server
        self.workspace = None
        # Dirty means XML may be newer than the analyzer's last load. Mark every
        # uncertain change. Only a successful load begun after the last mark clears it.
        # Only an agent requests a reload. The event just restarts the quiet period.
        self.dirty = self.requested = False
        self.since = time.time_ns()
        self.seen = {}
        self.pending = {}
        self.changed = threading.Event()
        self.finished = threading.Event()
        self.waiting = False
        self.began = False
        self.serial = 0

    def progress(self, params):
        if params.get("token") != "bslAnalyzer/Loading":
            return
        kind = params.get("value", {}).get("kind")
        if kind == "begin" and self.waiting:
            self.began = True
        elif kind == "end":
            self.server.loaded.set()
            if self.waiting and self.began:
                self.finished.set()

    def mark(self, stamps):
        # Under the scan lock. An inventory alone never proves what the analyzer read.
        if stamps:
            if all(self.pending.get(p, self.seen.get(p, ())) == s for p, s in stamps.items()):
                return False
            self.pending.update(stamps)
        else:
            self.seen.clear()
            self.pending.clear()
        self.dirty = True
        self.changed.set()
        return True

    def loaded(self, since, current):
        self.since = since
        if current:
            self.seen = dict.fromkeys(self.pending)
            self.seen.update(current.metadata)
        else:
            self.seen.update(self.pending)
        self.pending.clear()
        self.dirty = self.requested = False

    def reload(self):
        server = self.server
        self.serial += 1
        if server.skip_analyzer:
            return
        # Direct roots and private copies need a new launch. Never touch project settings.
        if server.analysis_dir and not server.external_root:
            config = Path(server.analysis_dir.name) / "bsl-analyzer.toml"
            if config.is_file() and not config.is_symlink():
                try:
                    with config.open("r+", encoding="utf8") as stream:
                        stream.seek(0, 2)
                        stream.write(f"\n# reload {self.serial}\n")
                except OSError:
                    self.restart()
                    raise InterruptedError
                self.finished.clear()
                self.began = False
                self.waiting = True
                try:
                    server._send(method="workspace/didChangeWatchedFiles",
                                 params=dict(changes=[dict(uri=config.as_uri(), type=2)]))
                    if self.finished.wait(LOAD_TIMEOUT) and server.state == "ready" and not server.closed:
                        return
                finally:
                    self.waiting = False
        self.restart()
        raise InterruptedError

    def restart(self):
        server = self.server
        workspace = self.workspace
        if not workspace:
            raise RuntimeError
        with workspace.guard:
            if workspace.languages.get(server.dump) is not server or server.closed:
                raise InterruptedError
            replacement = workspace.language(server.dump, refresh=True)
            replacement.problems.metadata.workspace = workspace
            replacement.problems.drafts.update(server.problems.drafts)
            replacement.status()
