"""Install the pinned file reader and its distribution notices in the IDE package."""

import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from distribution import resources

VERSION = "0.0.15-alpha"
RELEASES = {
    "mac-arm64": ("aarch64-apple-darwin", "4c60bec7940e3dca76b657b958429adb6b6f075721c5e9e3057b363b24827d6c"),
    "linux-x64": ("x86_64-unknown-linux-gnu", "20d2ffcb96de0d4c6564b24b890d9c86ad0c079e5e83bf71231ad3dd08377b76"),
    "win-x64": ("x86_64-pc-windows-msvc", "ea21306073c6009628ec59fb80e1ac957bd660af5beb03675d8040b058a59b12"),
}
# Keep the formatter's accompanying source together with its notices.
NOTICES = (
    "LICENSE", "third-party/zlib/LICENSE", "third-party/morph1c/LICENSE-APACHE", "third-party/morph1c/NOTICE.md",
    "third-party/ibcmd-number-format/LICENSE", "third-party/ibcmd-number-format/NOTICE.md",
    "third-party/ibcmd-number-format/Cargo.toml", "third-party/ibcmd-number-format/src/lib.rs",
    "third-party/ibcmd-number-format/src/parse.rs",
)


def install(root, target):
    if target not in RELEASES:
        return
    system, expected = RELEASES[target]
    name = f"ibcmd-rs-{VERSION}-{system}"
    url = f"https://github.com/Untru/ibcmd-rs/releases/download/v{VERSION}/{name}.zip"
    program = "ibcmd-rs.exe" if target == "win-x64" else "ibcmd-rs"
    binary = root / resources("ide") / "one-c/native" / program
    with TemporaryDirectory(dir=root.parent) as temp:
        archive = Path(temp) / "ibcmd-rs.zip"
        with urlopen(url, timeout=60) as response, archive.open("wb") as out:
            shutil.copyfileobj(response, out, length=1024 * 1024)
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Контрольная сумма ibcmd-rs {VERSION} не совпала.")
        with ZipFile(archive) as source:
            for entry in (program, *NOTICES):
                dest = binary if entry == program else root / "licenses/ibcmd-rs" / entry
                dest.parent.mkdir(parents=True, exist_ok=True)
                with source.open(f"{name}/{entry}") as stream, dest.open("xb") as out:
                    shutil.copyfileobj(stream, out, length=1024 * 1024)
    if target != "win-x64":
        binary.chmod(0o755)
    if target == "mac-arm64":
        subprocess.run(["codesign", "--force", "--sign", "-", binary], check=True)
        subprocess.run(["codesign", "--verify", "--strict", binary], check=True)
