"""Package names, layout and extraction of the Electron runtime for the IDE build."""
import os
import platform
import re
import shutil
import stat
import sys
import zipfile

VERSION = r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}"
SYSTEM = {"win32": "win", "darwin": "mac", "linux": "linux"}[sys.platform]
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64", "arm64": "arm64"}[platform.machine().lower()]
TARGET = f"{SYSTEM}-{ARCH}"
PACKAGE = re.compile(rf"better-tools-(ide|starter)-({VERSION})-{TARGET}\.zip")


def product(kind):
    return "Better Tools IDE" if kind == "ide" else "Better Tools Starter"


def executable(kind):
    if SYSTEM == "mac":
        return f"{product(kind)}.app/Contents/MacOS/{product(kind)}"
    return product(kind) + ".exe" if SYSTEM == "win" else "better-tools-" + kind


def resources(kind):
    return f"{product(kind)}.app/Contents/Resources/app" if SYSTEM == "mac" else "resources/app"


FORBIDDEN = re.compile(r'[\\:<>"|?*\x00-\x1f]')


def link_target(entry, package):
    """Frameworks in a macOS application need links. Accept only a plain relative path down the tree."""
    target = package.read(entry).decode("utf8") if entry.file_size <= 1024 else ""
    if not all(ordinary(p) for p in target.split("/")) or FORBIDDEN.search(target):
        raise ValueError("Недопустимое содержимое пакета.")
    return target


def ordinary(part):
    return (part and not part.endswith((".", " "))
            and not re.fullmatch(r"(?i)(con|prn|aux|nul|(com|lpt)[1-9¹²³]) *(\..*)?", part))


def extract(archive, dest, *, skip=None):
    files = []
    links = {}
    total = 0
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            name = entry.filename
            parts = name.rstrip("/").split("/")
            total += entry.file_size
            link = stat.S_ISLNK(entry.external_attr >> 16)
            # ZipInfo cuts the name at a zero byte, in Windows it also replaces a backslash.
            if (not all(ordinary(p) for p in parts) or FORBIDDEN.search(name + entry.orig_filename)
                    or link and os.name == "nt" or dest.joinpath(*parts) in links
                    or total > 2 * 1024**3 or len(files) > 20000):
                raise ValueError("Недопустимое содержимое пакета.")
            if entry.is_dir() or (skip is not None and skip(name)):
                continue
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            files.append(name)
            if link:
                links[target] = link_target(entry, package)
                continue
            with package.open(entry) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
            if os.name != "nt" and (entry.external_attr >> 16) & 0o111:
                target.chmod(0o755)
    # Links come last: no file can be written through them.
    try:
        for file, target in links.items():
            file.symlink_to(target)
        for file in links:
            if not file.resolve(strict=True).is_relative_to(dest.resolve()):
                raise ValueError("Недопустимое содержимое пакета.")
    except (OSError, RuntimeError):
        raise ValueError("Недопустимое содержимое пакета.") from None
    return files
