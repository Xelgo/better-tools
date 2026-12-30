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
import electron
import ibcmd_rs
import macos
import windows
from distribution import VERSION, SYSTEM, TARGET, executable, product, resources
from desktop import desktop_executable
from native import build_native

ZCODE = BASE / "ZCode"
DESKTOP = ZCODE / "packages/desktop"
READER = DESKTOP / "one-c"
RUNTIME = ZCODE / "node_modules/electron/dist"
MONACO = Path("vendor/monaco-editor/min/vs")
# HTML templates can contain scripts and styles. Keep their grammars even without the TS language service.
GRAMMARS = {"xml", "html", "javascript", "typescript", "css", "less", "scss"}


def ignore_web(folder, names):
    relative = Path(folder).relative_to(READER / "web")
    if relative == MONACO:
        return [name for name in names if name.startswith("nls.messages.") and name != "nls.messages.ru.js"]
    if relative == MONACO / "basic-languages":
        return set(names) - GRAMMARS
    if relative == MONACO / "language":
        return set(names) - {"css", "html"}
    return ()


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
        # The program holds everything else. Earlier starters accept only a package with this file and package.json.
        shutil.copyfile(BASE / "starter/native/legacy.cjs", app / main)
    else:
        main = "out/main/ide.js"
        reader = app / "one-c"
        shutil.copytree(READER / "web", reader / "web", ignore=ignore_web)
        shutil.copytree(READER / "locale", reader / "locale")
        for file in READER.iterdir():
            # esbuild includes the other JS modules in the entry points below.
            if file.name == "sourceGuard.mjs" or (file.suffix in (".json", ".py") and file.name != "vendor.py"):
                shutil.copyfile(file, reader / file.name)
        bundle(BASE / "packaging/ide.mjs", app / main)
        bundle(DESKTOP / "src/main/oneC/debugPreload.ts", app / "out/preload/oneCDebug.cjs")
        bundle_git(app / "out/main/oneCGit.js")
        bundle(READER / "mcp.mjs", reader / "mcp.mjs",
               "--banner:js=import {createRequire} from 'node:module';const require=createRequire(import.meta.url);")
        bundle(READER / "designerAgent.cjs", reader / "designerAgent.cjs", "--external:cpu-features")
    package = dict(name=f"better-tools-{kind}", version=version, main=main, type="module", license="Apache-2.0")
    if kind == "ide":
        package["profilePython"] = True
    (app / "package.json").write_text(json.dumps(package), encoding="utf8")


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
        shutil.copytree(BASE / "licenses", root / "licenses")
        (root / "licenses/BetterTools").mkdir()
        shutil.copyfile(BASE / "LICENSE", root / "licenses/BetterTools/LICENSE")
        if kind == "starter":
            build_native(root, version)
        else:
            with tempfile.TemporaryDirectory(dir=output.resolve()) as build_workspace:
                subprocess.run([sys.executable, "-B", BASE / "ide-core/build.py", build_workspace,
                                "--install", (root / resources(kind) / "one-c/native").resolve()],
                               env=dict(os.environ, BT_VERSION=version), check=True)
            ibcmd_rs.install(root, TARGET)
            if SYSTEM == "win":
                exe = root / executable(kind)
                shutil.copyfile(desktop_executable(ZCODE), exe)
                windows.describe(exe, version)
            elif SYSTEM == "mac":
                macos.sign(root / f"{product(kind)}.app")
        notices = root / "licenses/ZCode"
        notices.mkdir()
        for name in ("LICENSE", "NOTICE.md", "THIRD-PARTY-NOTICES.md"):
            shutil.copyfile(ZCODE / name, notices / name)
        archive = root / target.name
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
            for file in sorted(root.rglob("*")):
                if file != archive:
                    pack(package, file, file.relative_to(root))
            for file in (sorted(RUNTIME.rglob("*")) if kind == "ide" and SYSTEM == "win" else []):
                rel = file.relative_to(RUNTIME)
                if not file.is_file() or rel.as_posix() in ("electron.exe", "better tools.exe"):
                    continue
                if len(rel.parts) > 1 and (rel.parts[0] != "locales" or electron.skip_resource(rel.as_posix())):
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
