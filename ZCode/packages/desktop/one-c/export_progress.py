"""Count files in a private 1C export, without polling the entire tree every second."""

from contextlib import contextmanager
import os
import stat
import threading


class FileCounter:
    """Cache the direct file count and child directories of each unchanged folder."""

    def __init__(self, root):
        self.root = root
        self.folders = {}

    def scan(self, pause):
        pending = [self.root]
        total = work = 0
        while pending:
            path = pending.pop()
            info = os.stat(path, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            stamp = info.st_mtime_ns, info.st_ctime_ns
            cached = self.folders.get(path)
            # A nested write need not change the time of the root.
            if cached and cached[0] == stamp:
                _, files, children = cached
            else:
                files, children = 0, []
                with os.scandir(path) as entries:
                    for entry in entries:
                        if entry.is_dir(follow_symlinks=False):
                            children.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            files += 1
                        work += 1
                        if work >= 2048:
                            if pause():
                                return None
                            work = 0
                self.folders[path] = stamp, files, children
            total += files
            pending.extend(children)
            work += 1
            if work >= 2048:
                if pause():
                    return None
                work = 0
        return total


@contextmanager
def count_export(activity, path, baseline=None):
    if activity is None:
        yield
        return
    step = activity.current
    counter = FileCounter(path)
    finished = threading.Event()
    stopped = activity.control.stopped

    def pause():
        return stopped.is_set() or finished.wait(0.1)

    def observe():
        while not finished.wait(0.8) and not stopped.is_set():
            try:
                count = counter.scan(pause)
            except OSError:
                # The platform creates the output directory and can still rename files.
                continue
            if activity.current is not step:
                return
            if count is not None and count > step["files"] and not stopped.is_set():
                step["files"] = count
                activity.publish(activity.snapshot())

    activity.current.update(files=0, exporting=True)
    if baseline and baseline.get("files") and not baseline.get("pendingApply"):
        activity.current["previousFiles"] = len(baseline["files"])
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
    # Reconcile once after 1C exits. Cancellation and failures skip this pass.
    try:
        count = counter.scan(stopped.is_set)
    except OSError:
        return
    if count is not None:
        activity.files(count, count)
