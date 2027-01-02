"""Private, versioned platform help for the pinned analyzer. Never edit auto/current."""

from contextlib import ExitStack, suppress
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from bsl_help import acquire, archives, digest, matches, package, shared_cache, startup_cache
from language import tr
from platform_paths import build_number
from reader_processes import start_service, stop_service
from storage import checked, file_version, temporary_directory

MEMBERS_VERSION = "0.4.11"
CORRECTION = "names-1"
DATA = "platform_data.json"
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError)


@dataclass(frozen=True)
class Corpus:
    folder: Path
    version: str
    incomplete: frozenset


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
    if (info["schema_version"] != 1 or info.get("corpus_file", DATA) != DATA
            or not isinstance(info["corpus_id"], str) or not isinstance(info["extractor_version"], str)
            or info["platform_version"] != version or not re.fullmatch("[0-9a-f]{64}", info["sha256"])):
        raise ValueError
    return info


def stamp(folder):
    # The analyzer verifies the full SHA-256 itself. Do not reread a large corpus on startup.
    stat = file_version(checked(folder / DATA))
    if not stat or not stat[2]:
        raise ValueError
    return [digest(checked(folder / "manifest.json")), *stat]


def ready(folder, version):
    with suppress(*ERRORS):
        record = json.loads(checked(folder / "ready").read_bytes())
        if record["stamp"] == stamp(folder):
            manifest(folder, version)
            return Corpus(folder, version, frozenset(record["incomplete"]))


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
        import shutil
        output.mkdir()
        shutil.copyfile(fixed, output / DATA)
        info.update(corpus_id=CORRECTION + "-" + version, sha256=digest(output / DATA))
        (output / "manifest.json").write_text(json.dumps(info), encoding="ascii")
    info = manifest(output, version)
    if digest(output / DATA) != info["sha256"]:
        raise ValueError
    incomplete = json.loads((work / "incomplete.json").read_bytes())
    record = dict(stamp=stamp(output), incomplete=incomplete)
    (output / "ready").write_text(json.dumps(record), encoding="ascii")
    if os.name != "nt":
        output.chmod(0o700)
        for file in output.iterdir():
            file.chmod(0o600)


def prepare(local, release, executable, stopped, waiting, preparing, *, install=None):
    if release != MEMBERS_VERSION or not local or not (pair := archives()):
        return None
    platform = pair[0].parent
    version = build_number(platform)
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2,3}", version):
        return None
    shared, hashes = shared_cache(release, pair)
    if not shared:
        return None
    # shared already keys on both versions, archive paths and content hashes.
    target = checked(shared / CORRECTION)
    if current := ready(target, version):
        return current
    with ExitStack() as stack:
        if not acquire(stack, shared, stopped, waiting):
            return None
        if current := ready(target, version):
            return current
        preparing()
        base = base_package(shared, local, hashes, version)
        if not base and not executable and install and install.asset and install.installed():
            executable = install.path
        with temporary_directory(ignore_cleanup_errors=True) as work, \
                TemporaryDirectory(dir=shared, ignore_cleanup_errors=True) as stage:
            output = Path(stage) / "new"
            build(base, executable, platform, version, Path(work), output, stopped)
            if stopped.is_set():
                return None
            if target.exists():
                checked(target).rename(Path(stage) / "old")
            output.rename(target)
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
