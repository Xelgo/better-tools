"""Locate host tools and installed 1C platforms."""
import os
from pathlib import Path
import platform
import re
import sys

from language import tr


def program(name):
    return name + ".exe" if os.name == "nt" else name


def available(path):
    return path.is_file() and (os.name == "nt" or os.access(path, os.X_OK))


def executable(name, override=None):
    """Return the full path of a program found in PATH."""
    if override and Path(override).is_absolute():
        return override
    for entry in os.get_exec_path():
        folder = Path(entry.strip('"'))
        if folder.is_absolute():
            path = folder / program(name)
            if available(path):
                return str(path)
    raise ValueError(tr("Не найдена программа {name}. Проверьте PATH.", {"name": name}))


def build_number(folder):
    return folder.parent.name if folder.name.lower() == "bin" else folder.name


def bases_file():
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        return Path.home() / ".1C/1cestart/ibases.v8i"
    return Path(os.environ.get("APPDATA", Path.home())) / "1C/1CEStart/ibases.v8i"


def roots():
    custom = os.environ.get("BETTERTOOLS_1C_ROOT")
    if custom and Path(custom).is_absolute():
        yield Path(custom)
    if os.name == "nt":
        for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            yield Path(os.getenv(key, "C:/Program Files")) / "1cv8"
    elif sys.platform.startswith("linux"):
        root = Path("/opt/1cv8")
        arch = platform.machine().lower()
        yield root / arch
        if arch == "x86_64":
            yield root / "i386"
    elif sys.platform == "darwin":
        yield Path("/opt/1cv8")


def installed(tool="1cv8"):
    found = {}
    for root in dict.fromkeys(roots()):
        # Linux stores binaries in the version directory, Windows in its bin subdirectory.
        for directory in root.glob("*"):
            version = directory.name
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+", version):
                continue
            folder = directory / "bin" if os.name == "nt" else directory
            if available(folder / program(tool)):
                found.setdefault(version, folder)
    return dict(sorted(found.items(), key=lambda pair: tuple(map(int, pair[0].split("."))), reverse=True))
