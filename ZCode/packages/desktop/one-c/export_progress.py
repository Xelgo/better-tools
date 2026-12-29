"""Count a private 1C export in bounded slices while the platform writes it."""

from collections import deque
from contextlib import contextmanager
import os
import stat
import threading
import time


class FileCounter:
    """Prioritize new folders. Recheck old ones in rotation, never all at each tick."""

    def __init__(self, root):
        self.pending = deque([(os.fspath(root), None)])
        self.known = {}
        self.total = 0

    def samples(self, stopped):
        while self.pending:
            work = 0
            # A folder added to the back cannot be visited twice in the same slice.
            for _ in range(min(512, len(self.pending))):
                if stopped():
                    return
                path, discovered = self.pending.popleft()
                self.pending.append((path, None))
                try:
                    # On Windows scandir already returns the directory's metadata.
                    # An older stamp is safe: a subsequent change forces a rescan.
                    info = (discovered.stat(follow_symlinks=False) if discovered is not None
                            else os.stat(path, follow_symlinks=False))
                    if (not stat.S_ISDIR(info.st_mode)
                            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        continue
                    stamp = info.st_mtime_ns, info.st_ctime_ns
                    previous, old = self.known.get(path, (None, 0))
                    if stamp == previous:
                        continue
                    files = 0
                    with os.scandir(path) as entries:
                        for entry in entries:
                            if entry.is_dir(follow_symlinks=False):
                                if entry.path not in self.known:
                                    self.known[entry.path] = None, 0
                                    self.pending.appendleft((entry.path, entry if os.name == "nt" else None))
                            elif entry.is_file(follow_symlinks=False):
                                files += 1
                            work += 1
                            if work >= 2048:
                                yield self.total + max(0, files - old)
                                if stopped():
                                    return
                                work = 0
                    self.known[path] = stamp, files
                    self.total += files - old
                except OSError:
                    # The platform can still create or rename its output.
                    continue
            yield self.total


def final_count(root, stopped):
    """One exact pass after success, including renames and coarse timestamp filesystems."""
    pending = [root]
    count = 0
    while pending:
        if stopped():
            return None
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if entry.is_file(follow_symlinks=False):
                    count += 1
                elif entry.is_dir(follow_symlinks=False) and not (hasattr(entry, "is_junction") and entry.is_junction()):
                    pending.append(entry.path)
                if count % 2048 == 0 and stopped():
                    return None
    return count


@contextmanager
def count_export(activity, path, baseline=None):
    if activity is None:
        yield
        return
    step = activity.current
    finished = threading.Event()
    stopped = activity.control.stopped

    def cancelled():
        return stopped.is_set() or finished.is_set() or activity.current is not step

    def observe():
        samples = FileCounter(path).samples(cancelled)
        delay = 0.8
        while not finished.wait(delay) and not stopped.is_set():
            start = time.monotonic()
            count = next(samples, None)
            if count is None or cancelled():
                return
            if count > step["files"]:
                step["files"] = count
                activity.publish(activity.snapshot())
            # Charge even I/O wait to the slice. Sleep is interruptible on return.
            delay = max(0.2 if count else 0.8, 105 * (time.monotonic() - start))

    step.update(files=0, exporting=True)
    if baseline and baseline.get("files") and not baseline.get("pendingApply"):
        step["previousFiles"] = len(baseline["files"])
    activity.publish(activity.snapshot())
    worker = threading.Thread(target=observe, daemon=True, name="export-progress")
    worker.start()
    try:
        yield
    finally:
        finished.set()
        worker.join()
    if activity.current is not step:
        return
    try:
        count = final_count(path, stopped.is_set)
    except OSError:
        return
    if count is not None:
        activity.files(count, count)
