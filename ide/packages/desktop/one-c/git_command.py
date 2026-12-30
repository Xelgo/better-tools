"""Parameters shared by the Git reader, workspace and desktop worker."""

from functools import lru_cache
from hashlib import file_digest, sha1, sha256
import os
from pathlib import Path
import subprocess
from typing import NamedTuple

from language import tr
from platform_paths import executable
from storage import process_env


READ_CONFIG = ("-c", "safe.bareRepository=explicit", "-c", "log.showSignature=false", "-c", "diff.submodule=short")
DIFF = {"diff", "diff-tree", "diff-files", "diff-index", "show", "log"}
CONVERT = DIFF | {"status", "blame", "hash-object", "checkout-index"}
EXPLICIT = {"add", "apply", "checkout", "cherry-pick", "commit", "fetch", "ls-remote", "merge", "pull", "push",
            "rebase", "reset", "restore", "revert", "rm", "switch", "tag", "update-ref", "worktree", "write-tree"}
BOOLEAN = {b"", b"true", b"false", b"yes", b"no", b"on", b"off", b"1", b"0"}


def git_start(protocol=None):
    git = executable("git")
    env = process_env(dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL=protocol or "none",
                           ZCODE_GIT_BINARY=git))
    prefix = [git, "--no-pager", "-c", "core.quotePath=false"]
    if not protocol:
        env["GIT_NO_LAZY_FETCH"] = "1"
        prefix.extend(READ_CONFIG)
    # git config alone honors this legacy override. Read the same files as the following command.
    env.pop("GIT_CONFIG", None)
    return prefix, env


def worktree_root(cwd):
    # Older Git also discovers a repository without a .git entry on the way up.
    for folder in (cwd, *cwd.parents):
        if (folder / ".git").exists():
            return folder
        head = folder / "HEAD"
        if (head.is_file() or head.is_symlink()) and ((folder / "commondir").is_file()
                                                      or (folder / "objects").is_dir() and (folder / "refs").is_dir()):
            break
    raise ValueError(tr("Проверьте рабочее дерево Git."))


def stamps(files):
    for path in files:
        try:
            info = path.stat()
            yield info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size
        except FileNotFoundError:
            yield None


@lru_cache(maxsize=128)
def settings_cache(top, path, home, global_config, system_config, xdg):
    return {}


class ReadSettings(NamedTuple):
    drivers: set[str]
    monitor_command: bool
    supports_config_count: bool


def config_entry(env, key, value):
    count = int(env.get("GIT_CONFIG_COUNT", 0))
    env[f"GIT_CONFIG_KEY_{count}"] = key
    env[f"GIT_CONFIG_VALUE_{count}"] = value
    env["GIT_CONFIG_COUNT"] = str(count + 1)


def read_settings(top):
    """Git resolves includes and their scopes. Keep only local driver names and flags."""
    env = os.environ
    home = Path(env.get("HOME") or Path.home())
    xdg = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    global_config = Path(env.get("GIT_CONFIG_GLOBAL") or home / ".gitconfig")
    system_config = Path(env.get("GIT_CONFIG_SYSTEM") or "/etc/gitconfig")
    cache = settings_cache(top, env.get("PATH"), home, global_config, system_config, xdg)
    previous = cache.get("snapshot")
    if previous:
        files, old, settings = previous
        if tuple(stamps(files)) == old:
            return settings

    prefix, env = git_start()
    # Test GIT_CONFIG_COUNT in the same process that reads the settings.
    config_entry(env, "bettertools.configcount", "true")
    result = subprocess.run([*prefix, "--no-optional-locks", "config", "--includes", "--null", "--show-origin",
                             "--show-scope", "--list"],
                            cwd=top, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode == 129:
        raise ValueError(tr("Для чтения настроек нужен Git 2.26 или новее."))
    if result.returncode:
        raise ValueError(tr("Не удалось прочитать настройки Git."))
    directory = top / ".git"
    files = {global_config, system_config, xdg / "git/config"}
    if directory.is_file():
        files.add(directory)
        directory = top / directory.read_text(encoding="utf8").removeprefix("gitdir: ").rstrip()
    files.update((directory / "HEAD", directory / "config", directory / "config.worktree", directory / "commondir"))
    drivers = set()
    monitor_command = config_count = False
    fields = iter(result.stdout.split(b"\0")[:-1])
    for scope, origin, pair in zip(fields, fields, fields, strict=True):
        key, _, value = pair.partition(b"\n")
        local = scope in (b"local", b"worktree")
        if key == b"bettertools.configcount" and scope == b"command":
            config_count = True
        if key == b"core.fsmonitor":
            monitor_command = local and value.lower() not in BOOLEAN
        if local and key.lower().startswith(b"lfs.extension."):
            drivers.add("lfs")
        if local and key.startswith(b"filter.") and key.count(b".") >= 2:
            try:
                drivers.add(key[7:key.rindex(b".")].decode("utf8"))
            except UnicodeDecodeError:
                raise ValueError(tr("Сохраните имя фильтра Git в кодировке UTF-8.")) from None
        if origin.startswith(b"file:"):
            source = top / os.fsdecode(origin[5:])
            files.add(source)
            if key == b"include.path" or (key.startswith(b"includeif.") and key.endswith(b".path")):
                files.add(source.parent / Path(os.fsdecode(value)).expanduser())
    settings = ReadSettings(drivers, monitor_command, config_count)
    cache["snapshot"] = files, tuple(stamps(files)), settings
    return settings


def explicit_command(command, options):
    action = options[0] if options else None
    if command == "branch":
        return action in ("--", "-d")
    if command == "remote":
        return action == "add"
    if command == "stash":
        return action != "list"
    if command == "read-tree":
        return "-u" in options
    return command is None or command in EXPLICIT


def git_command(root, args, *, protocol="https:ssh:file"):
    cwd = Path(root)
    pos = 0
    while pos < len(args) and args[pos].startswith("-"):
        if args[pos] == "-C":
            cwd /= args[pos + 1]
        pos += 2 if args[pos] in ("-C", "-c") else 1
    command = args[pos] if pos < len(args) else None
    top = None if command in ("init", "clone") else worktree_root(cwd)
    if top is None or explicit_command(command, args[pos + 1:]):
        prefix, env = git_start(protocol)
        return [*prefix, *args], env
    prefix, env = read_prefix(top, command in CONVERT)
    options = []
    if command in DIFF:
        options.extend(("--no-ext-diff", "--no-textconv"))
    if command in {"diff", "diff-files", "diff-index", "status"}:
        options.append("--ignore-submodules=dirty")
    if command == "blame":
        options.append("--no-textconv")
    return [*prefix, *args[:pos + 1], *options, *args[pos + 1:]], env


def read_prefix(top, convert):
    """Shared by single Git commands and the native panel's read-only subprocesses."""
    prefix, env = git_start()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    settings = read_settings(top)
    if settings.monitor_command:
        prefix.extend(("-c", "core.fsmonitor=false"))
    if convert:
        for driver in settings.drivers:
            if not settings.supports_config_count and "=" in driver:
                raise ValueError(tr("Для имени фильтра с символом = нужен Git 2.31 или новее."))
            for name in ("clean", "process", "smudge", "required"):
                key = f"filter.{driver}.{name}"
                value = "false" if name == "required" else ""
                if settings.supports_config_count:
                    config_entry(env, key, value)
                else:
                    prefix.extend(("-c", f"{key}={value}"))
    return prefix, env


def matches_pointer(path, oid):
    """Compare a standard LFS pointer with the blob in the index or the selected commit."""
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as file:
            size = os.fstat(file.fileno()).st_size
            digest = file_digest(file, "sha256").hexdigest()
    except OSError:
        return False
    pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize {size}\n".encode()
    blob = f"blob {len(pointer)}\0".encode() + pointer
    return (sha256(blob) if len(oid) == 64 else sha1(blob, usedforsecurity=False)).hexdigest() == oid


def status_rows(top, output):
    """Porcelain v2, -z, --no-renames. Keep staged changes even when the working copy matches."""
    lfs = None
    for row in output.split("\0"):
        if row.startswith("? "):
            yield "??", row[2:]
        elif row.startswith("u "):
            yield row[2:4], row.split(" ", 10)[-1]
        elif row.startswith("1 "):
            _, xy, _, _, index, work, _, oid, path = row.split(" ", 8)
            if xy[1] == "M" and index == work and work.startswith("100"):
                if lfs is None:
                    lfs = "lfs" in read_settings(top).drivers
                if lfs and matches_pointer(top / path, oid):
                    xy = xy[0] + "."
            if xy != "..":
                yield xy.replace(".", " "), path
