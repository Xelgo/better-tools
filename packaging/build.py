"""Build Rust desktop packages or an Electron reference package for CI."""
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
import macos
import windows
from distribution import VERSION, SYSTEM, TARGET, executable, product, resources
from desktop import desktop_executable
from native import build_native

IDE = BASE / "ide"
DESKTOP = IDE / "packages/desktop"
READER = DESKTOP / "one-c"
RUNTIME = IDE / "node_modules/electron/dist"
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


def bundle(source, target, *extra, modules=IDE / "node_modules"):
    args = ["node", modules / "esbuild/bin/esbuild", source, "--bundle", "--platform=node",
            "--external:electron", "--format=cjs" if target.suffix == ".cjs" else "--format=esm",
            f"--outfile={target}", *extra]
    subprocess.run(args, cwd=IDE, check=True)


def node_runtime(root):
    """MCP, the designer agent and the source guard use the official Node.js runtime."""
    binary = shutil.which("node")
    if not binary:
        raise RuntimeError("Для IDE нужен Node.js 24.14.0.")
    version = subprocess.check_output([binary, "--version"], text=True).strip()
    if version != "v24.14.0":
        raise RuntimeError(f"Для сборки нужен Node.js 24.14.0, найден {version}.")
    target = root / resources("ide") / "one-c/native" / ("node.exe" if SYSTEM == "win" else "node")
    shutil.copy(binary, target)
    shutil.copytree(BASE / "packaging/node", root / "licenses/Node.js")


def build_app(app, kind, version, *, reference=False):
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
        if reference:
            bundle(BASE / "packaging/ide.mjs", app / main)
            bundle(DESKTOP / "src/main/oneC/debugPreload.ts", app / "out/preload/oneCDebug.cjs")
        else:
            # Earlier starters require this marker for every IDE package.
            (app / main).parent.mkdir(parents=True)
            (app / main).write_text("// Better Tools native desktop\n", encoding="utf8")
        bundle(READER / "mcp.mjs", reader / "mcp.mjs",
               "--banner:js=import {createRequire} from 'node:module';const require=createRequire(import.meta.url);")
        bundle(READER / "designerAgent.cjs", reader / "designerAgent.cjs", "--external:cpu-features")
    package = dict(name=f"better-tools-{kind}", version=version, main=main, type="module", license="Apache-2.0")
    if kind == "ide":
        package["profilePython"] = True
        package["desktop"] = "electron" if reference else "rust"
    (app / "package.json").write_text(json.dumps(package), encoding="utf8")


def pack(package, file, name):
    if file.is_symlink():
        link = zipfile.ZipInfo(name.as_posix())
        link.create_system = 3  # Unix: the upper half of external_attr is the file mode.
        link.external_attr = (stat.S_IFLNK | 0o755) << 16
        package.writestr(link, os.readlink(file))
    elif file.is_file():
        package.write(file, name)


def build(kind, version, output, *, reference=False):
    if not re.fullmatch(VERSION, version):
        raise ValueError("Используйте номер версии X.Y.Z")
    output.mkdir(exist_ok=True, parents=True)
    target = output / f"better-tools-{kind}-{version}-{TARGET}.zip"
    with tempfile.TemporaryDirectory(dir=output) as folder:
        root = Path(folder)
        if kind == "ide" and reference and SYSTEM != "win":
            electron.install(root, version)
        build_app(root / resources(kind), kind, version, reference=reference)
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
            if not reference:
                node_runtime(root)
                build_native(root, version, kind)
            elif SYSTEM == "win":
                exe = root / executable(kind)
                shutil.copyfile(desktop_executable(IDE), exe)
                windows.describe(exe, version)
            elif SYSTEM == "mac":
                macos.sign(root / f"{product(kind)}.app")
        archive = root / target.name
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
            for file in sorted(root.rglob("*")):
                if file != archive:
                    pack(package, file, file.relative_to(root))
            for file in (sorted(RUNTIME.rglob("*")) if kind == "ide" and reference and SYSTEM == "win" else []):
                rel = file.relative_to(RUNTIME)
                if not file.is_file() or rel.as_posix() in ("electron.exe", "better tools.exe"):
                    continue
                if len(rel.parts) > 1 and (rel.parts[0] != "locales" or electron.skip_resource(rel.as_posix())):
                    continue
                package.write(file, rel)
        archive.replace(target)
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    # LF on every system: shasum -c and sha256sum -c read the line as it is.
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii", newline="\n")
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["starter", "ide"])
    parser.add_argument("version")
    parser.add_argument("output", type=Path)
    parser.add_argument("--electron-reference", action="store_true", help="Control package for Electron integration tests")
    args = parser.parse_args()
    build(args.kind, args.version, args.output.resolve(), reference=args.electron_reference)
