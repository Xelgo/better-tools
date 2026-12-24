"""Platform-specific release storage. Only the main process supplies the source directory."""
import errno
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
import proxy

VERSION = r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}"
SYSTEM = {"win32": "win", "darwin": "mac", "linux": "linux"}[sys.platform]
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64", "arm64": "arm64"}[platform.machine().lower()]
TARGET = f"{SYSTEM}-{ARCH}"
PACKAGE = re.compile(rf"better-tools-(ide|starter)-({VERSION})-{TARGET}\.zip")
RELEASES = "repos/Xelgo/better-tools/releases"
MARKER = ".better-tools-install.json"


def product(kind):
    return "Better Tools IDE" if kind == "ide" else "Better Tools Starter"


def executable(kind):
    if SYSTEM == "mac":
        return f"{product(kind)}.app/Contents/MacOS/{product(kind)}"
    return product(kind) + ".exe" if SYSTEM == "win" else "better-tools-" + kind


def resources(kind):
    return f"{product(kind)}.app/Contents/Resources/app" if SYSTEM == "mac" else "resources/app"


def github(endpoint, output=None):
    download = output is not None
    request = Request(f"https://api.github.com/{endpoint}", headers={
        "User-Agent": "Better-Tools-Starter",
        "Accept": "application/octet-stream" if download else "application/vnd.github+json",
    })
    try:
        with proxy.urlopen(request, timeout=60 if download else 25) as response:
            if download:
                shutil.copyfileobj(response, output, length=1024 * 1024)
                return
            releases = json.load(response)
            if not isinstance(releases, list):
                raise ValueError("GitHub вернул неверный список выпусков.")
            return releases
    except HTTPError as error:
        error.close()
        if error.code == 429 or (error.code == 403 and error.headers.get("X-RateLimit-Remaining") == "0"):
            raise ValueError("Исчерпан лимит запросов GitHub. Повторите позже или выберите «Из папки…».") from None
        raise ValueError(f"Не удалось получить выпуск с GitHub (HTTP {error.code}). Повторите позже.") from None
    except TimeoutError:
        raise ValueError("GitHub не ответил вовремя. Повторите попытку.") from None
    except (URLError, HTTPException, ConnectionError):
        raise ValueError("Не удалось загрузить данные с GitHub. Проверьте сеть или выберите «Из папки…».") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("GitHub вернул неверный список выпусков.") from None


def feed(folder):
    if folder:
        for file in Path(folder).iterdir():
            if PACKAGE.fullmatch(file.name) and file.is_file():
                checksum = file.with_suffix(".zip.sha256")
                if checksum.is_file():
                    yield file.name, checksum.read_text(encoding="ascii").strip().split(" ")[0], file
        return
    page = 1
    while True:
        releases = github(f"{RELEASES}?per_page=100&page={page}")
        for release in releases:
            if release["draft"] or release["prerelease"]:
                continue
            for asset in release["assets"]:
                digest = asset.get("digest") or ""
                if digest.startswith("sha256:"):
                    yield asset["name"], digest[7:], int(asset["id"])
        if len(releases) < 100:
            break
        page += 1


def catalog(folder):
    items = {}
    for name, digest, origin in feed(folder):
        match = PACKAGE.fullmatch(name)
        if match and re.fullmatch("[a-f0-9]{64}", digest):
            items.setdefault(match.groups(), (digest, origin))
    return items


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


def extract(archive, dest, skip=()):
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
            if entry.is_dir() or name in skip:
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


def unpack(archive, dest, kind, version):
    files = extract(archive, dest)
    if os.name != "nt" and executable(kind) in files:
        (dest / executable(kind)).chmod(0o755)
    app = resources(kind)
    metadata = json.loads((dest / app / "package.json").read_bytes())
    entry = "out/main/ide.js" if kind == "ide" else "starter/main.cjs"
    if (metadata.get("name") != f"better-tools-{kind}" or metadata.get("version") != version
            or executable(kind) not in files or metadata.get("main") != entry or app + "/" + entry not in files):
        raise ValueError("Пакет не соответствует выбранной версии.")
    with (dest / MARKER).open("x", encoding="utf8") as marker:
        json.dump(dict(kind=kind, version=version, files=files), marker)


def location(parent, kind, version):
    if kind not in ("starter", "ide") or not re.fullmatch(VERSION, version):
        raise ValueError("Неизвестная версия.")
    return Path(parent) / f"better-tools-{kind}-{version}"


def installed(parent, kind, version):
    root = location(parent, kind, version)
    try:
        entry = "out/main/ide.js" if kind == "ide" else "starter/main.cjs"
        app = root / resources(kind)
        required = [root / executable(kind), app / "package.json", app / entry]
        if root.resolve() != root or not all(p.is_file() and p.resolve() == p for p in required):
            return None
        marker = json.loads((root / MARKER).read_bytes())
        if marker["kind"] == kind and marker["version"] == version:
            return root
    except (OSError, ValueError, KeyError):
        pass


class Store:
    def __init__(self, home):
        self.home = home.resolve()
        self.file = self.home / "applications.json"
        try:
            self.state = json.loads(self.file.read_bytes())
        except FileNotFoundError:
            self.state = {"directory": str(self.home / "IDE"), "ide": {}}

    def save(self):
        self.home.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=self.home, delete=False) as tmp:
            tmp.write(json.dumps(self.state, indent=2).encode())
        try:
            os.replace(tmp.name, self.file)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def snapshot(self):
        ide = {}
        for version, parent in self.state["ide"].items():
            if root := installed(parent, "ide", version):
                ide[version] = str(root / executable("ide"))
        update = self.state.get("starter")
        if update and not installed(self.home, "starter", update):
            update = None
        return dict(directory=self.state["directory"], ide=ide, update=update,
                    starterPath=str(location(self.home, "starter", update) / executable("starter")) if update else None)

    def directory(self, folder):
        directory = Path(folder).resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("Выберите папку для IDE.")
        self.state["directory"] = str(directory)
        self.save()

    def install(self, folder, kind, version, expected):
        parent = Path(self.state["directory"]) if kind == "ide" else self.home
        dest = location(parent, kind, version)
        if dest.exists() or parent.resolve() != parent:
            raise ValueError(f"Выберите другую папку для установки. Путь занят или изменился.\n{dest}")
        package = catalog(folder).get((kind, version))
        if not package or package[0] != expected:
            raise ValueError("Каталог выпусков изменился. Обновите список.")
        digest, origin = package
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent, prefix=".install-") as temp:
            archive = Path(temp) / "download.zip"
            if isinstance(origin, Path):
                shutil.copyfile(origin, archive)
            else:
                with archive.open("wb") as stream:
                    github(f"{RELEASES}/assets/{origin}", stream)
            with archive.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError("Контрольная сумма пакета не совпала.")
            stage = Path(temp) / "app"
            stage.mkdir()
            unpack(archive, stage, kind, version)
            stage.rename(dest)
            try:
                if kind == "ide":
                    self.state["ide"][version] = str(parent)
                else:
                    self.state["starter"] = version
                self.save()
            except OSError:
                dest.rename(stage)
                raise

    def remove(self, version):
        parent = self.state["ide"].get(version)
        root = parent and installed(parent, "ide", version)
        if not root:
            raise ValueError("Эта версия IDE не установлена.")
        # Never erase unrelated content even if a workspace was put in the application folder.
        marker = json.loads((root / MARKER).read_bytes())
        allowed = set(marker["files"]) | {MARKER}
        folders = {str(p) for file in allowed for p in Path(file).parents}
        reader = resources("ide") + "/one-c"
        for item in root.rglob("*"):
            rel = item.relative_to(root)
            cache = rel.parent.as_posix() == reader + "/__pycache__"
            if rel.as_posix() == reader + "/__pycache__" and item.is_dir():
                folders.add(str(rel))
            if cache and item.suffix == ".pyc" and reader + "/" + item.name.split(".")[0] + ".py" in allowed:
                allowed.add(rel.as_posix())
            folder = item.is_dir() and not item.is_symlink()
            # Finder leaves this file in every folder it has shown.
            if SYSTEM == "mac" and item.name == ".DS_Store" and item.is_file() and not item.is_symlink():
                continue
            if (getattr(item.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or (str(rel) not in folders if folder else rel.as_posix() not in allowed)):
                raise ValueError(f"В папке IDE есть посторонние файлы. Перенесите их перед удалением.\n{item}")
        with tempfile.TemporaryDirectory(dir=parent, prefix=".remove-") as temp:
            stage = Path(temp) / "app"
            try:
                # A mapped Windows image cannot be opened for writing, a running Linux one is a busy text file.
                with (root / executable("ide")).open("r+b"):
                    pass
                root.rename(stage)
            except OSError as error:
                if not isinstance(error, PermissionError) and error.errno != errno.ETXTBSY:
                    raise
                raise ValueError("Закройте запущенную версию IDE и повторите удаление.") from None
            try:
                del self.state["ide"][version]
                self.save()
            except OSError:
                stage.rename(root)
                raise


def main(action, *args, form=None):
    if action in ("proxy", "proxySave", "proxyTest"):
        return {"proxy": proxy.show, "proxySave": lambda: proxy.save(form), "proxyTest": lambda: proxy.test(form)}[action]()
    store = Store(Path(os.environ["ZCODE_DATA_BASE_DIR"]) / "one-c")
    if action == "catalog":
        return [dict(kind=k, version=v, digest=d) for (k, v), (d, _) in catalog(*args).items()]
    if action == "install":
        store.install(*args)
    elif action == "remove":
        store.remove(*args)
    elif action == "directory":
        store.directory(*args)
    elif action != "list":
        raise ValueError("Неизвестная команда.")
    return store.snapshot()


if __name__ == "__main__":
    try:
        form = proxy.receive(sys.argv)
        print(json.dumps(main(*sys.argv[1:], form=form)))
    except (ValueError, OSError, EOFError, zipfile.BadZipFile, zlib.error, KeyError, RuntimeError) as error:
        sys.exit(str(error) or "Недопустимое содержимое пакета.")
