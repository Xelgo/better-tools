"""Name, icon and signature of the macOS applications."""
from pathlib import Path
import plistlib
import re
import struct
import subprocess

BRAND = Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c/web/brand"
ICON = "better-tools.icns"
LANGUAGES = ["ru", "en"]
# Pixel size of an image: its types in the icns container. A retina type stores the doubled size.
TYPES = {32: (b"ic11",), 64: (b"ic12",), 128: (b"ic07",), 256: (b"ic08", b"ic13"), 512: (b"ic09", b"ic14")}


def icns():
    """An icns file is a list of PNG images, all of them are already in the brand folder."""
    ico = (BRAND / "better-tools.ico").read_bytes()
    images = {512: (BRAND / "better-tools.png").read_bytes()}
    for index in range(struct.unpack_from("<H", ico, 4)[0]):
        width, *_, size, offset = struct.unpack_from("<BBBBHHII", ico, 6 + 16 * index)
        images[width or 256] = ico[offset:offset + size]
    body = b"".join(kind + struct.pack(">I", len(images[size]) + 8) + images[size]
                    for size, kinds in TYPES.items() for kind in kinds)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def write_resources(app, name):
    folder = app / "Contents/Resources"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ICON).write_bytes(icns())
    # A real resource keeps each localization in the ZIP and in the installed application.
    for language in LANGUAGES:
        localized = folder / f"{language}.lproj"
        localized.mkdir(exist_ok=True)
        (localized / "InfoPlist.strings").write_text(f'CFBundleDisplayName = "{name}";\n', encoding="utf8")


def minimum_version(exe):
    """Read the deployment target of the arm64 executable, independent of the SDK and build host."""
    build = subprocess.check_output(["xcrun", "vtool", "-show-build", exe], text=True)
    version = re.search(r"(?m)^\s*minos\s+(\d+\.\d+(?:\.\d+)?)\s*$", build)
    if not version:
        raise ValueError("Missing Mach-O deployment target")
    return version[1]


def edit_plist(app, **values):
    file = app / "Contents/Info.plist"
    info = plistlib.loads(file.read_bytes()) | values
    # The hash belongs to default_app.asar, which is not packaged.
    info.pop("ElectronAsarIntegrity", None)
    file.write_bytes(plistlib.dumps(info))


def rename(app, name):
    """An application, its executable and CFBundleName must agree: Electron looks for helpers by this name."""
    old = app.stem
    (app / "Contents/MacOS" / old).rename(app / "Contents/MacOS" / name)
    edit_plist(app, CFBundleName=name, CFBundleDisplayName=name, CFBundleExecutable=name)
    return app.rename(app.with_name(name + ".app"))


def brand(app, name, identifier, version):
    for helper in sorted((app / "Contents/Frameworks").glob("Electron Helper*.app")):
        edit_plist(helper, CFBundleIdentifier=identifier + ".helper",
                   CFBundleVersion=version, CFBundleShortVersionString=version)
        rename(helper, helper.stem.replace("Electron", name, 1))
    edit_plist(app, CFBundleIdentifier=identifier, CFBundleIconFile=ICON,
               CFBundleLocalizations=LANGUAGES, CFBundleDevelopmentRegion="en",
               CFBundleVersion=version, CFBundleShortVersionString=version)
    write_resources(app, name)
    return rename(app, name)


def sign(app):
    """Apple Silicon does not run changed code without at least an ad-hoc signature. This is not a Developer ID."""
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
