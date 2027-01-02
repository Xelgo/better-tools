"""Private, versioned platform help for the pinned analyzer. Never edit auto/current."""

from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
from uuid import uuid4

from bsl_help import acquire, archives, digest, matches, package, shared_cache, startup_cache
from language import tr
from platform_paths import build_number
from reader_processes import start_service, stop_service
from storage import _publish_write, checked, exclusive_lock, profile, temporary_directory

MEMBERS_VERSION = "0.4.11"
CORRECTION = "names-2"
DATA = "platform_data.json"
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError)


@dataclass(frozen=True)
class Corpus:
    folder: Path
    version: str
    incomplete: frozenset
    lease: ExitStack = field(default_factory=ExitStack, compare=False, repr=False)


def run(args, stopped):
    # A large json.loads in the reader would hold the GIL even on the startup thread.
    if stopped.is_set():
        raise RuntimeError
    with start_service(args, cwd=Path(__file__).parent, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        deadline = time.monotonic() + 540
        try:
            while not stopped.is_set() and time.monotonic() < deadline:
                try:
                    if child.wait(timeout=0.25):
                        raise ValueError
                    return
                except subprocess.TimeoutExpired:
                    continue
            raise RuntimeError
        finally:
            stop_service(child)


def manifest(folder, version):
    info = json.loads(checked(folder / "manifest.json").read_bytes())
    fields = {"schema_version", "corpus_file", "corpus_id", "extractor_version", "platform_version", "sha256"}
    if (not isinstance(info, dict) or info.keys() - fields or type(info["schema_version"]) is not int
            or info["schema_version"] != 1 or info.get("corpus_file", DATA) != DATA
            or not isinstance(info["corpus_id"], str) or not isinstance(info["extractor_version"], str)
            or info["platform_version"] != version or not re.fullmatch("[0-9a-f]{64}", info["sha256"])):
        raise ValueError
    return info


def owner(folder):
    return ["BetterTools", folder.parent.name, folder.name]


@contextmanager
def lease(folder):
    marker = checked(folder / ("use-" + uuid4().hex))
    with exclusive_lock(marker, ""):
        yield
    with suppress(OSError):
        marker.unlink()


def ready(folder, version):
    # A rejected external package can still return a successful initialize.
    # Verify bytes, even when size and timestamps have not changed.
    with suppress(*ERRORS):
        record = json.loads(checked(folder / "ready").read_bytes())
        if record["owner"] != owner(folder) or record["manifest"] != digest(checked(folder / "manifest.json")):
            return None
        if digest(checked(folder / DATA)) != manifest(folder, version)["sha256"]:
            return None
        current = Corpus(folder, version, frozenset(record["incomplete"]))
        current.lease.enter_context(lease(folder))
        return current


def removable(folder, *, damaged=False):
    # Called only under the cache's initialize.lock. No new readers can join.
    try:
        record = json.loads(checked(folder / "ready").read_bytes())
    except (FileNotFoundError, ValueError):
        # A power failure can leave the package being replaced without a readable record.
        if not damaged:
            raise
    else:
        if record.get("owner") != owner(folder):
            return False
    for path in folder.iterdir():
        info = checked(path).lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        if re.fullmatch("use-[0-9a-f]{32}", path.name) and not info.st_size:
            # A crashed reader leaves an empty marker. Windows cannot remove an open lock.
            with exclusive_lock(path, ""):
                if not os.path.samestat(info, path.stat()):
                    return False
        elif path.name not in ("ready", "manifest.json", DATA, "NOTICE.md"):
            return False
    return True


def prune(current):
    root = checked(profile() / "tools/bsl-analyzer/platform-help")
    for cache in root.iterdir():
        if not re.fullmatch("[0-9a-f]{32}", cache.name):
            continue
        with suppress(*ERRORS):
            lock = checked(cache / "initialize.lock")
            if not lock.is_file() or lock.stat().st_nlink != 1:
                continue
            with exclusive_lock(lock, ""):
                for path in list(cache.iterdir()):
                    with suppress(*ERRORS):
                        # Builders hold this lock too, so a stage found here is left from a crash.
                        if re.fullmatch("stage-[0-9a-f]{32}", path.name):
                            shutil.rmtree(checked(path))
                        elif path != current and re.fullmatch("names-[0-9]+", path.name) and removable(checked(path)):
                            # An interrupted removal must not leave half a package under its name.
                            shutil.rmtree(path.rename(cache / ("stage-" + uuid4().hex)))


@contextmanager
def staging(shared):
    # Windows must inherit the profile ACL even when first run elevated.
    stage = checked(shared / ("stage-" + uuid4().hex))
    stage.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    try:
        yield stage
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def base_package(shared, local, hashes, version):
    for cache in (shared, local):
        with suppress(*ERRORS):
            folder = package(cache)
            if matches(checked(folder / "source.json").read_bytes(), hashes):
                info = manifest(folder, version)
                if digest(checked(folder / DATA)) == info["sha256"]:
                    return folder, info


def build(base, executable, platform, version, work, output, stopped):
    def pack(option, path, target):
        run([executable, "platform-help", "package", option, path, "-o", target, "--corpus-id",
             CORRECTION + "-" + version, "--platform-version", version], stopped)

    if base:
        source, info = base
    else:
        if not executable:
            raise ValueError
        source = work / "base"
        pack("--hbk-dir", platform, source)
        info = manifest(source, version)
    fixed = work / DATA
    worker = Path(__file__).with_name("bsl_members.py")
    run([sys.executable, "-I", "-B", "-S", "-X", "utf8", worker, checked(source / DATA),
         fixed, info["sha256"]], stopped)
    if executable:
        # package --corpus checks the snapshot with the same decoder as the language server.
        pack("--corpus", fixed, output)
    else:
        # The Electron module has no CLI. Only reuse a verified v1 cache of the same release.
        output.mkdir()
        shutil.copyfile(fixed, output / DATA)
        info.update(corpus_id=CORRECTION + "-" + version, sha256=digest(output / DATA))
        (output / "manifest.json").write_text(json.dumps(info), encoding="ascii")
    info = manifest(output, version)
    if digest(output / DATA) != info["sha256"]:
        raise ValueError
    incomplete = json.loads((work / "incomplete.json").read_bytes())
    record = dict(owner=owner(output.parent.parent / CORRECTION),
                  manifest=digest(output / "manifest.json"), incomplete=incomplete)
    (output / "ready").write_text(json.dumps(record), encoding="ascii")
    if os.name != "nt":
        output.chmod(0o700)
        for file in output.iterdir():
            file.chmod(0o600)


def supported(version):
    return (bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+){2,3}", version or ""))
            and tuple(map(int, version.split(".")[:3])) >= (8, 3, 27))


def prepare(local, release, executable, stopped, waiting, preparing, *, install=None):
    if not local:
        return None
    pair = archives() if release == MEMBERS_VERSION else None
    version = build_number(pair[0].parent) if pair else ""
    if not supported(version):
        with suppress(*ERRORS):
            prune(None)
        return None
    platform = pair[0].parent
    shared, hashes = shared_cache(release, pair)
    if not shared:
        return None
    # shared keys on both versions, archive paths and content hashes.
    target = shared / CORRECTION
    with suppress(*ERRORS):
        prune(target)
    with ExitStack() as stack:
        if not acquire(stack, shared, stopped, waiting):
            return None
        # Windows can resolve the path differently while another IDE publishes it, so check under the lock.
        checked(target)
        if current := ready(target, version):
            return current
        if target.exists() and not removable(target, damaged=True):
            return None
        preparing()
        base = base_package(shared, local, hashes, version)
        if not base and not executable and install and install.asset and install.installed():
            executable = install.path
        with temporary_directory(ignore_cleanup_errors=True) as work, staging(shared) as stage:
            output = stage / "new"
            build(base, executable, platform, version, Path(work), output, stopped)
            if stopped.is_set():
                return None
            if target.exists():
                if not removable(checked(target), damaged=True):
                    return None
                _publish_write(target, stage / "old")
            _publish_write(output, target)
        return ready(target, version)


def default_help(own):
    return not (os.environ.get("BSL_PLATFORM_HELP_CORPUS")
                or own and re.search("platform_?help|extends", own.read_text("utf-8", "replace"), re.I))


def initialize(server, executable, local, release):
    started = time.monotonic()
    stopped = server.callers.stopped

    def waiting():
        server._preparing(tr.mark("Другой проект готовит справку платформы"), started)

    def preparing():
        server._preparing(tr.mark("Готовится справка платформы"), started)

    # Do not infer a custom build's version from its file name.
    pinned = release if server.provider in ("upstream", "module") and default_help(server._own_settings()) else None
    if pinned:
        try:
            cli = executable if server.provider == "upstream" else None
            server.corpus = prepare(local, pinned, cli, stopped, waiting, preparing, install=server.install)
            if server.corpus and stopped.is_set():
                server.corpus.lease.close()
                return None
            if server.corpus:
                server.help_dir = local
                return server._initialize(executable)
        except ERRORS:
            if server.corpus:
                server._discard_corpus()
        if stopped.is_set():
            return None
        if server.events:
            server.events.add("info", "BSL", tr("BSL Analyzer запустится без дополнений к справке 1С."))
    with startup_cache(local, pinned, stopped, waiting) as selected:
        server.help_dir, server.track_publication = selected
        try:
            return server._initialize(executable)
        except ERRORS as exc:
            # Stop the writer before releasing its cache to the next project.
            server._start_failed(exc)
