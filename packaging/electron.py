"""Official Electron runtime for the Linux and macOS packages. Windows uses its prepared copy from node_modules."""
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import macos
from distribution import SYSTEM, TARGET, executable, extract, product

VERSION = "44.7.0"
# From SHASUMS256.txt of the release. Update together with VERSION and ZCode/packages/desktop/package.json.
RUNTIMES = {
    "linux-x64": ("linux-x64", "3ae7d5bdad61c664486c6ab61361dd084d064c8c08af8d13a687096e18ce555a"),
    "mac-arm64": ("darwin-arm64", "e04e411b58a0a14375dd21b0ab4a378fd38930a702e4e20e322fee4849404c0b"),
}
DEFAULT_APP = {"resources/default_app.asar", "Electron.app/Contents/Resources/default_app.asar",
               "Electron.app/Contents/Resources/electron.icns"}


def skip_resource(name):
    """Filter Chromium resources while staging Electron, before the macOS bundle is signed."""
    if name.startswith("locales/") and name.endswith(".pak"):
        return name not in {"locales/ru.pak", "locales/en-US.pak", "locales/en-GB.pak"}
    if name.endswith(".lproj/locale.pak"):
        # macOS stores en-US as en, and has additional ru_FEMININE, en_GB_NEUTER, etc. packs.
        language = name.split("/")[-2].removesuffix(".lproj").split("_", 1)[0]
        return language not in {"ru", "en"}
    return name in DEFAULT_APP


def download(target, file):
    if target not in RUNTIMES:
        raise RuntimeError(f"Для {target} пакет IDE не собирается.")
    platform, expected = RUNTIMES[target]
    url = f"https://github.com/electron/electron/releases/download/v{VERSION}/electron-v{VERSION}-{platform}.zip"
    with urlopen(url, timeout=60) as response, file.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 1024)
    with file.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Контрольная сумма Electron {VERSION} не совпала.")


def install(root, version):
    with TemporaryDirectory(dir=root.parent) as folder:
        archive = Path(folder) / "electron.zip"
        download(TARGET, archive)
        extract(archive, root, skip=skip_resource)
    if SYSTEM == "mac":
        macos.brand(root / "Electron.app", product("ide"), "com.bettertools.ide", version)
    else:
        (root / "electron").rename(root / executable("ide"))
