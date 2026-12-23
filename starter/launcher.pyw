from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile


def desktop_executable(repo):
    """Prepare the Windows image next to Electron's DLLs and resources. Other systems run stock Electron."""
    modules = repo / "node_modules"
    dist = modules / "electron/dist"
    if sys.platform != "win32":
        stock = dist / ("Electron.app/Contents/MacOS/Electron" if sys.platform == "darwin" else "electron")
        if not stock.is_file():
            raise FileNotFoundError(
                f'Electron не установлен. Выполните "pnpm install --frozen-lockfile" в папке ZCode.\n{stock}')
        return stock

    original = dist / "electron.exe"
    icon = repo / "packages/desktop/one-c/web/brand/better-tools.ico"
    name = "better tools"
    target = dist / (name + ".exe")
    resources_modified = max(file.stat().st_mtime_ns for file in (original, icon))
    modified = max(resources_modified, Path(__file__).stat().st_mtime_ns)

    def ready(since=modified):
        return target.is_file() and target.stat().st_mtime_ns >= since

    if ready():
        return target

    # 旧版 rcedit 无法读取含西里尔字母的路径。只给它传临时目录中的 ASCII 文件名。
    editor = modules / "electron-winstaller/vendor/rcedit.exe"
    with tempfile.TemporaryDirectory(dir=dist, prefix="bt-") as folder:
        image = Path(folder) / "app.exe"
        shutil.copyfile(original, image)
        shutil.copyfile(icon, Path(folder) / "app.ico")
        subprocess.run(
            [
                editor, image.name, "--set-icon", "app.ico",
                "--set-version-string", "FileDescription", name,
                "--set-version-string", "ProductName", name,
                "--set-version-string", "InternalName", name,
                "--set-version-string", "OriginalFilename", target.name,
            ],
            cwd=folder, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        # Two shortcuts may have been opened together. Publish only a complete image.
        try:
            image.replace(target)
        except PermissionError:
            # 已打开的工作区会锁定 exe。仅启动脚本变化时，等窗口关闭后再刷新品牌信息。
            if not ready(resources_modified):
                raise
    return target


def main():
    base = Path(__file__).resolve().parents[1]
    repo = base / "ZCode"
    folder = str(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else ""
    env = dict(os.environ, ZCODE_1C_ROOT=folder)
    env.setdefault("ZCODE_DATA_BASE_DIR", str(base / ".profile"))
    subprocess.Popen(
        [desktop_executable(repo), base / "starter/main.cjs"],
        cwd=repo,
        env=env,
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--prepare"]:
        print(desktop_executable(Path(__file__).resolve().parents[1] / "ZCode"))
        sys.exit()
    try:
        main()
    except Exception as exc:
        if sys.stderr is not None:
            sys.exit(str(exc))
        from tkinter.messagebox import showerror
        showerror("better tools", str(exc))
