"""Build native starter archives and a separate Electron IDE package."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "starter"))
import electron
import macos
import windows
from packages import VERSION, SYSTEM, TARGET, executable, product, resources
from native import build_native

ZCODE = BASE / "ZCode"
DESKTOP = ZCODE / "packages/desktop"
READER = DESKTOP / "one-c"
RUNTIME = ZCODE / "node_modules/electron/dist"


def bundle(source, target, *extra, modules=ZCODE / "node_modules"):
    args = ["node", modules / "esbuild/bin/esbuild", source, "--bundle", "--platform=node",
            "--external:electron", "--format=cjs" if target.suffix == ".cjs" else "--format=esm",
            f"--outfile={target}", *extra]
    subprocess.run(args, cwd=ZCODE, check=True)


def bundle_git(target, *extra, **options):
    alias = ZCODE / "packages/services/src/git/gitService.ts"
    bundle(DESKTOP / "src/main/oneC/gitWorker.ts", target,
           f"--alias:@zcode/services/node={alias}", "--packages=bundle",
           "--banner:js=import {createRequire} from 'node:module';const require=createRequire(import.meta.url);",
           *extra, **options)


def build_app(app, kind, version):
    app.mkdir(parents=True)
    if kind == "starter":
        main = "starter/main.cjs"
        (app / "starter").mkdir()
        shutil.copyfile(BASE / "starter/native/legacy.cjs", app / main)
        shutil.copyfile(BASE / "starter/packages.py", app / "starter/packages.py")
        shutil.copyfile(BASE / "starter/workspace.py", app / "starter/workspace.py")
        shared = app / READER.relative_to(BASE)
        shared.mkdir(parents=True)
        # The second line is what bsl_install.py imports, directly or through process_log.py.
        for name in ("workspace_mcp.py", "storage.py", "bsl_install.py", "bsl_analyzer.json",
                     "process_log.py", "reader_processes.py", "client_auth.py", "ibcmd_auth.py", "platform_paths.py",
                     "proxy.py", "linux_credentials.py"):
            shutil.copyfile(READER / name, shared / name)

    else:
        main = "out/main/ide.js"
        reader = app / "one-c"
        shutil.copytree(READER / "web", reader / "web")
        for file in READER.iterdir():
            if file.suffix in (".json", ".mjs", ".py"):
                shutil.copyfile(file, reader / file.name)
        bundle(BASE / "packaging/ide.mjs", app / main)
        bundle(DESKTOP / "src/main/oneC/debugPreload.ts", app / "out/preload/oneCDebug.cjs")
        bundle_git(app / "out/main/oneCGit.js")
        bundle(READER / "mcp.mjs", reader / "mcp.mjs",
               "--banner:js=import {createRequire} from 'node:module';const require=createRequire(import.meta.url);")
        bundle(READER / "designerAgent.cjs", reader / "designerAgent.cjs", "--external:cpu-features")
    (app / "package.json").write_text(json.dumps(dict(name=f"better-tools-{kind}", version=version,
                                                      main=main, type="module")), encoding="utf8")


def pack(package, file, name):
    if file.is_symlink():
        link = zipfile.ZipInfo(name.as_posix())
        link.create_system = 3  # Unix: the upper half of external_attr is the file mode.
        link.external_attr = (stat.S_IFLNK | 0o755) << 16
        package.writestr(link, os.readlink(file))
    elif file.is_file():
        package.write(file, name)


def build(kind, version, output):
    if not re.fullmatch(VERSION, version):
        raise ValueError("Используйте номер версии X.Y.Z")
    output.mkdir(exist_ok=True, parents=True)
    target = output / f"better-tools-{kind}-{version}-{TARGET}.zip"
    with tempfile.TemporaryDirectory(dir=output) as folder:
        root = Path(folder)
        if kind == "ide" and SYSTEM != "win":
            electron.install(root, version)
        build_app(root / resources(kind), kind, version)
        if kind == "starter":
            build_native(root, version)
        else:
            with tempfile.TemporaryDirectory(dir=output.resolve()) as build_workspace:
                subprocess.run([sys.executable, "-B", BASE / "ide-core/build.py", build_workspace,
                                "--install", (root / resources(kind) / "one-c/native").resolve()],
                               env=dict(os.environ, BT_VERSION=version), check=True)
            if SYSTEM == "win":
                subprocess.run([sys.executable, "-I", BASE / "starter/launcher.pyw", "--prepare"], check=True)
                exe = root / executable(kind)
                shutil.copyfile(RUNTIME / "better tools.exe", exe)
                windows.describe(exe, version)
            elif SYSTEM == "mac":
                macos.sign(root / f"{product(kind)}.app")
        shutil.copytree(BASE / "licenses", root / "licenses")
        notices = root / "licenses/ZCode"
        notices.mkdir()
        for name in ("LICENSE", "NOTICE.md", "THIRD-PARTY-NOTICES.md"):
            shutil.copyfile(ZCODE / name, notices / name)
        archive = root / target.name
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9 if kind == "starter" else 1) as package:
            for file in sorted(root.rglob("*")):
                if file != archive:
                    pack(package, file, file.relative_to(root))
            for file in (sorted(RUNTIME.rglob("*")) if kind == "ide" and SYSTEM == "win" else []):
                rel = file.relative_to(RUNTIME)
                if not file.is_file() or rel.as_posix() in ("resources/default_app.asar", "electron.exe",
                                                              "better tools.exe"):
                    continue
                if len(rel.parts) > 1 and rel.parts[0] != "locales":
                    continue
                package.write(file, rel)
        archive.replace(target)
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["starter", "ide"])
    parser.add_argument("version")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.kind, args.version, args.output.resolve())
