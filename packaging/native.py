"""Package the Rust starter for the host OS without an Electron distribution."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess

import macos
from distribution import ARCH, SYSTEM, executable, product

BASE = Path(__file__).resolve().parents[1]
CRATE = BASE / "starter/native"


def toolchain():
    env = os.environ.copy()
    if os.name == "nt" and not shutil.which("cargo"):
        tools = Path(os.environ["LOCALAPPDATA"]) / "BetterTools/build-bsl-0410"
        if (tools / "rust/bin/cargo.exe").is_file():
            env.update(PATH=os.pathsep.join([str(tools / "rust/bin"), str(tools / "mingw64/bin"), env["PATH"]]),
                       CARGO_HOME=str(tools / "cargo"))
    return env


def set_flags(env, target, *flags):
    """Rust writes the paths of source files into programs. Replace the folders of this computer with neutral names."""
    given = env.get("CARGO_ENCODED_RUSTFLAGS") or "\x1f".join(env.get("RUSTFLAGS", "").split())
    folders = {env.get("CARGO_HOME") or Path.home() / ".cargo": "cargo", BASE: "better-tools", target: "target"}
    remap = [f"--remap-path-prefix={folder}={name}" for folder, name in folders.items()]
    # The encoded form allows spaces in paths.
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(filter(None, [given, *remap, *flags]))


def copy_webview_loader(exe, build, destination):
    # GNU uses a loader DLL. The MSVC target statically links the same loader.
    if b"webview2loader.dll" in exe.read_bytes().lower():
        loaders = list(build.glob(f"build/webview2-com-sys*/**/{ARCH}/WebView2Loader.dll"))
        if not loaders:
            raise RuntimeError("WebView2Loader.dll not found")
        loader = max(loaders, key=lambda p: p.stat().st_mtime)
        installed = destination / loader.name
        if not installed.is_file() or installed.read_bytes() != loader.read_bytes():
            shutil.copy(loader, installed)


def build_native(root, version, kind="starter"):
    env = toolchain()
    env["BT_VERSION"] = version
    env["BT_BUILD_IDE"] = "1" if kind == "ide" else "0"
    program = f"bt-{kind}"
    target = Path(env.get("CARGO_TARGET_DIR", CRATE / "target")).resolve()
    env["CARGO_TARGET_DIR"] = str(target)
    # The starter must open on Windows without the Visual C++ runtime.
    set_flags(env, target, *(["-Ctarget-feature=+crt-static"] if SYSTEM == "win" else []))
    cargo = shutil.which("cargo", path=env["PATH"])
    if not cargo:
        raise RuntimeError("Установите Rust и Cargo для сборки стартера.")
    subprocess.run([cargo, "build", "--locked", "--release", "--jobs", "4", "--bin", program], cwd=CRATE, env=env, check=True)
    release = target / "release"
    exe = root / executable(kind)
    exe.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(release / (program + ".exe" if SYSTEM == "win" else program), exe)
    if SYSTEM == "win":
        copy_webview_loader(exe, release, root)
    elif SYSTEM == "mac":
        bundle_native(exe, version, kind)
    print(f"{kind} executable: {exe.stat().st_size:,} bytes")


def bundle_native(exe, version, kind):
    name = product(kind)
    ide = kind == "ide"
    info = dict(LSMinimumSystemVersion=macos.minimum_system_version(exe, ide),
                CFBundleName=name, CFBundleDisplayName=name, CFBundleExecutable=name,
                CFBundleIdentifier=f"com.bettertools.{kind}", CFBundleShortVersionString=version,
                CFBundleVersion=version, CFBundlePackageType="APPL", NSHighResolutionCapable=True,
                CFBundleLocalizations=macos.LANGUAGES, CFBundleDevelopmentRegion="en", CFBundleIconFile=macos.ICON)
    if ide:
        # Only the IDE opens .bsl files: the starter launches programs and names no documents.
        info["CFBundleDocumentTypes"] = macos.DOCUMENT_TYPES
    (exe.parents[1] / "Info.plist").write_bytes(plistlib.dumps(info))
    macos.write_resources(exe.parents[2], name)
    macos.sign(exe.parents[2])
