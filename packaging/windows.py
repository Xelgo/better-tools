"""File information of the Windows IDE. Cargo writes the same into the Rust programs, see windows.rs."""
from pathlib import Path
import subprocess

RCEDIT = Path(__file__).resolve().parents[1] / "ZCode/node_modules/electron-winstaller/vendor/rcedit.exe"


def describe(file, version):
    """Replace the data of Electron except its copyright, the program is still Electron."""
    values = dict(CompanyName="Better Tools", ProductName=file.stem, FileDescription=file.stem,
                  InternalName=file.stem, OriginalFilename=file.name)
    strings = [part for name, value in values.items() for part in ("--set-version-string", name, value)]
    # rcedit cannot open a path with Cyrillic letters, so it gets only the name of the file.
    subprocess.run([RCEDIT, file.name, *strings, "--set-file-version", version, "--set-product-version", version],
                   cwd=file.parent, check=True)
