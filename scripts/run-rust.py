"""Run the Rust IDE against live sources, without building or installing a release."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic

BASE = Path(__file__).resolve().parents[1]
READER = BASE / "ide/packages/desktop/one-c"
sys.path[:0] = [str(READER), str(BASE / "packaging")]
from storage import checked, runtime
from native import copy_webview_loader, toolchain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="existing workspace used for build cache and normal launch")
    parser.add_argument("--no-build", action="store_true", help="reuse the last debug build")
    parser.add_argument("--prepare", action="store_true", help="prepare verified web assets and native reader")
    parser.add_argument("--inspect", action="store_true", help="pause the Playwright test with the Inspector")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--smoke", action="store_true", help="exercise two temporary projects with the native WebView")
    modes.add_argument("--playwright", action="store_true", help="drive an isolated WebView2 window on Windows")
    modes.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    if args.inspect and not args.playwright:
        parser.error("--inspect requires --playwright")
    root = args.workspace.resolve(strict=True)
    if not root.is_dir():
        parser.error("Expected a workspace directory")
    dev = checked(runtime(root) / "releases/dev")
    target, tmp = checked(dev / "rust-ide-target"), checked(dev / "tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(toolchain(), CARGO_TARGET_DIR=str(target), TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    if args.prepare:
        subprocess.run([sys.executable, "-B", "vendor.py", "--download-grammar"], cwd=READER, env=env, check=True)
        subprocess.run([sys.executable, "-B", BASE / "ide-core/build.py", root], env=env, check=True)
    if not args.no_build:
        start = monotonic()
        cargo = shutil.which("cargo", path=env["PATH"])
        if not cargo:
            parser.error("Cargo is required to rebuild bt-ide")
        subprocess.run([cargo, "build", "--locked", "--bin", "bt-ide"],
                       cwd=BASE / "starter/native", env=env, check=True)
        print(f"Rust debug build: {monotonic() - start:.2f}s", flush=True)
    exe = target / "debug" / ("bt-ide.exe" if os.name == "nt" else "bt-ide")
    if not exe.is_file():
        parser.error("Build bt-ide first")
    if os.name == "nt":
        copy_webview_loader(exe, exe.parent, exe.parent)
    if args.build_only:
        print(exe)
        return
    if args.playwright or args.smoke:
        # Source fixture paths must be outside the service directory, like external projects.
        script = "check_rust_playwright.py" if args.playwright else "check_native_ide.py"
        extra = [dev / "rust-window.png"] if args.playwright else ["--source"]
        if args.inspect:
            extra.append("--inspect")
        return subprocess.call([sys.executable, "-B", BASE / "tests" / script, exe, *extra], cwd=BASE)
    env = dict(os.environ, BT_IDE_SOURCE=str(READER), ZCODE_1C_ROOT=str(root))
    env.pop("BT_IDE_PLAYWRIGHT", None)
    return subprocess.call([exe, root], env=env, cwd=BASE)


if __name__ == "__main__":
    sys.exit(main())
