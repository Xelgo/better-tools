"""python tests/check_package_files.py PACKAGES FOLDER [AGAIN]

Unpacks the built packages into FOLDER and checks the files themselves: checksums, no paths of this computer and,
in Windows, the file information, the manifest and the libraries. AGAIN holds the starter built a second time from
the same commit, its program must be the same.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "packaging"))
from distribution import PACKAGE, SYSTEM, executable, resources

NATIVE = resources("ide") + "/one-c/native/"


def local_folders(*folders):
    """Bytes of the folders in the forms that compilers write."""
    names = {str(folder).lower() for folder in folders}
    names |= {name.replace("\\", "/") for name in names} | {name.replace("\\", "\\\\") for name in names}
    return [name.encode(code) for name in names for code in ("utf8", "utf-16-le")]


def check_information(file, version):
    script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8;"
              "(Get-Item -LiteralPath $env:BT_FILE).VersionInfo | Select-Object * | ConvertTo-Json -Depth 1")
    info = json.loads(subprocess.check_output(["powershell", "-NoProfile", "-Command", script],
                                              env=dict(os.environ, BT_FILE=str(file)), encoding="utf8"))
    print(file.name, {k: info[k] for k in ("CompanyName", "FileDescription", "ProductName", "LegalCopyright")})
    for name in ("File", "Product"):
        parts = [info[f"{name}{part}Part"] for part in ("Major", "Minor", "Build", "Private")]
        assert parts == [*map(int, version.split(".")), 0], (file, name, parts)
        assert info[name + "Version"] == version, (file, info)
    assert info["OriginalFilename"] == file.name, (file, info)
    assert info["CompanyName"] == "Better Tools" and info["FileDescription"] and info["ProductName"], (file, info)


def check_windows(root, kind, version):
    exe = root / executable(kind)
    programs = [exe]
    if kind == "ide":
        programs += [root / NATIVE / name for name in ("bt_reader.pyd", "bt_source_watch.exe", "bt_git.exe")]
    for file in programs:
        check_information(file, version)
        data = file.read_bytes()
        if file.suffix == ".exe":
            for text in (b'level="asInvoker"', b"{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}", b"longPathAware"):
                assert text in data or file == exe and kind == "ide", (file, text)
            # A clean Windows has neither the Visual C++ runtime nor the libraries of MinGW.
            for library in (b"vcruntime140", b"msvcp140", b"api-ms-win-crt-", b"libgcc_s", b"libwinpthread"):
                assert library not in data.lower() or file == exe and kind == "ide", (file, library)
    if kind == "starter":
        assert not list(root.rglob("*.dll")), "The starter must be a single program"


def main(packages, folder, again=None):
    cargo = os.environ.get("CARGO_HOME") or Path.home() / ".cargo"
    local = local_folders(BASE, cargo, os.environ.get("RUNNER_TEMP") or packages)
    archives = sorted(packages.glob("*.zip"))
    assert archives, packages
    for archive in archives:
        kind, version = PACKAGE.fullmatch(archive.name).groups()
        digest = sha256(archive.read_bytes()).hexdigest()
        # The line ends with LF on every system: shasum -c and sha256sum -c read it as it is, a CR hides the file.
        assert archive.with_suffix(".zip.sha256").read_bytes() == f"{digest}  {archive.name}\n".encode(), archive
        root = folder / kind
        root.mkdir(parents=True)
        with ZipFile(archive) as package:
            package.extractall(root)
        assert (root / "licenses/BetterTools/LICENSE").read_bytes() == (BASE / "LICENSE").read_bytes()
        for name in ("LICENSE", "NOTICE.md", "THIRD-PARTY-NOTICES.md"):
            assert (root / "licenses/ZCode" / name).read_bytes() == (BASE / "licenses/ZCode" / name).read_bytes(), name
        app = root / resources(kind)
        metadata = json.loads((app / "package.json").read_bytes())
        assert metadata["license"] == "Apache-2.0", archive
        if kind == "starter":
            assert metadata["main"] == "starter/main.cjs"
            assert (app / "starter/main.cjs").read_bytes() == (BASE / "starter/native/legacy.cjs").read_bytes()
        found = [(str(file.relative_to(root)), text) for file in root.rglob("*") if file.is_file()
                 for data in [file.read_bytes().lower()] for text in local if text in data]
        assert not found, found
        if SYSTEM == "win":
            check_windows(root, kind, version)
        program = root / executable(kind)
        print(archive.name, digest, f"{archive.stat().st_size:,} bytes, program {program.stat().st_size:,} bytes")
        if again and kind == "starter":
            with ZipFile(again / archive.name) as package:
                assert package.read(executable(kind)) == program.read_bytes(), "Two builds gave different programs"
            print("The second build gave the same program", sha256(program.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(*(Path(path).resolve() for path in sys.argv[1:]))
