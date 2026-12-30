"""Build once for the current checkout, or install in a staged IDE package."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

BASE = Path(__file__).resolve().parents[1]
os.environ["BT_DISABLE_RUST"] = "1"  # Do not lock the installed library during a rebuild.
sys.path[:0] = [str(BASE / "packaging"), str(BASE / "starter"), str(BASE / "ide/packages/desktop/one-c")]
from native import set_flags, toolchain
from reader_core import GIT_WORKER, SOURCE_WATCH, development_install
from storage import runtime, checked, atomic_write


def build(workspace, install):
    env = toolchain()
    work = checked(runtime(workspace.resolve()) / "rust-core")
    temp = checked(work / "tmp")
    temp.mkdir(parents=True, exist_ok=True)
    target = checked(work / "target")
    env.update(CARGO_TARGET_DIR=str(target), TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    set_flags(env, target)

    def run(tool, *args):
        exe = shutil.which(tool, path=env["PATH"])
        if not exe:
            raise RuntimeError(f"Для сборки нужны Rust и Cargo ({tool})")
        subprocess.run([exe, *args], env=env, cwd=BASE / "ide-core", check=True)

    env["BT_FILE"] = "bt_reader.pyd"  # The names are for the file information in Windows.
    run("cargo", "build", "--release", "--locked", "--lib")
    programs = [GIT_WORKER, SOURCE_WATCH] if os.name == "nt" else [GIT_WORKER]
    # Python brings VCRUNTIME140.dll for the library. The separate programs must include it.
    static = ["--", "-Ctarget-feature=+crt-static"] if os.name == "nt" else []
    for program in programs:
        env["BT_FILE"] = program.name
        run("cargo", "rustc", "--release", "--locked", "--bin", program.stem, *static)
    wasm = work / "tree_search.wasm"
    sysroot = env.get("BT_WASM_SYSROOT")
    run("rustc", *(["--sysroot", sysroot] if sysroot else []),
        "--edition=2021", "--target=wasm32-unknown-unknown", "--crate-type=cdylib",
        "-Copt-level=3", "-Cstrip=symbols", "search.rs", "-o", wasm)
    source = {"win32": "bt_reader.dll", "darwin": "libbt_reader.dylib"}.get(sys.platform, "libbt_reader.so")
    install = install.resolve()
    module = install / ("bt_reader.pyd" if os.name == "nt" else "bt_reader.so")
    atomic_write(module, (target / "release" / source).read_bytes())
    atomic_write(install / wasm.name, wasm.read_bytes())
    for program in programs:
        binary = install / program.name
        atomic_write(binary, (target / "release" / program.name).read_bytes())
        if os.name != "nt":
            binary.chmod(0o755)
    print(install)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--install", type=Path, default=development_install(BASE))
    args = parser.parse_args()
    build(args.workspace, args.install)
