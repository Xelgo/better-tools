"""Measure CPU as a share of one core, excluding fixture creation and cleanup."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, process_time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
from export_progress import count_export
from process_log import ProcessLog


def measure(root):
    for group in range(100):
        parent = root / str(group)
        parent.mkdir()
        for number in range(250):
            folder = parent / str(number)
            folder.mkdir()
            for i in range(5):
                (folder / f"{i}.xml").touch()
    complete = Event()
    counts = []

    def publish(snapshot):
        count = snapshot["steps"][-1].get("files", 0)
        if count > 0:
            counts.append(count)
        if count == 125000:
            complete.set()

    log = ProcessLog(publish, "Demo", 1)
    log.step("Export")
    start, cpu = monotonic(), process_time()
    with count_export(log, root):
        if not complete.wait(360):
            raise AssertionError(counts[-5:])
        live, used = monotonic() - start, process_time() - cpu
    elapsed, total = monotonic() - start, process_time() - cpu
    print(f"125000 files in 25000 leaf folders, {len(counts)} updates. "
          f"Live: {used:.3f}s CPU / {live:.3f}s = {100 * used / live:.2f}% of a core. "
          f"Including final count: {total:.3f}s CPU / {elapsed:.3f}s = {100 * total / elapsed:.2f}%.")
    assert 0 < counts[0] < counts[-1] == 125000
    assert used < live * 0.02 and total < elapsed * 0.02


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        measure(Path(temp))
