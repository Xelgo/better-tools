"""Test a packaged Rust IDE (directory with ZIPs) or a debug executable (--source)."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from form_fixture import project

BASE = Path(__file__).resolve().parents[1]
READER = BASE / "ide/packages/desktop/one-c"
sys.path.insert(0, str(BASE / "packaging"))
from distribution import PACKAGE, TARGET, executable, extract, resources


@contextmanager
def sandbox():
    area = TemporaryDirectory(prefix="bt-smoke-")
    try:
        yield Path(area.name).resolve()
    finally:
        # WebView2 may retain its profile lock briefly after the window closes.
        for _ in range(40 if os.name == "nt" else 1):
            try:
                area.cleanup()
                break
            except OSError:
                if os.name != "nt":
                    raise
                sleep(0.25)
        else:
            area.cleanup()


def environment(base, source):
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1")
    for key in ("ZCODE_1C_ROOT", "ZCODE_DESKTOP_USER_DATA_DIR", "BT_IDE_SOURCE", "ONEC_NODE",
                "BT_IDE_PLAYWRIGHT", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"):
        env.pop(key, None)
    if source:
        env["BT_IDE_SOURCE"] = str(READER)
    return env


def install(packages, base, env):
    def archive(kind):
        file, = packages.glob(f"better-tools-{kind}-*-{TARGET}.zip")
        digest = sha256(file.read_bytes()).hexdigest()
        assert file.with_suffix(".zip.sha256").read_text("ascii").split()[0] == digest
        return file, digest

    starter = base / "starter"
    starter.mkdir()
    extract(archive("starter")[0], starter)
    file, digest = archive("ide")
    version = PACKAGE.fullmatch(file.name)[2]
    command = [starter / executable("starter"), "--cli", "install", packages, "ide", version, digest]
    result = json.loads(subprocess.check_output(command, env=env, timeout=120))
    exe = Path(result["ide"][version])
    root = exe.parents[len(Path(executable("ide")).parts) - 1]
    app = root / resources("ide")
    assert json.loads((app / "package.json").read_bytes())["desktop"] == "rust"
    assert not (root / "resources.pak").exists()
    assert not (root / "Better Tools IDE.app/Contents/Frameworks/Electron Framework.framework").exists()
    assert not (app / "out/main/oneCGit.js").exists()
    suffix = ".exe" if os.name == "nt" else ""
    folder = app / "one-c/native"
    assert os.access(folder / ("bt_git" + suffix), os.X_OK)
    assert subprocess.check_output([folder / ("node" + suffix), "--version"]).strip() == b"v24.14.0"
    if sys.platform == "darwin":
        subprocess.run(["codesign", "--verify", "--deep", "--strict", root / "Better Tools IDE.app"], check=True)
    print(f"Rust IDE {version} ZIP {file.stat().st_size / 2**20:.2f} MiB")
    return exe


def check(exe, base, env):
    root = base / "Test project"
    data = project(root)
    module = root / f"Documents/{data['doc']}/Ext/ObjectModule.bsl"
    original = module.read_bytes()
    env.update(BT_IDE_SMOKE="1", BT_IDE_SMOKE_FORM=data["path"] + ".xml")
    for target in (root, module):
        start = monotonic()
        p = subprocess.run([exe, target], env=env, capture_output=True, timeout=65)
        assert p.returncode == 0, (p.stdout, p.stderr.decode("utf8", "replace"))
        result = json.loads(p.stdout)
        result["stderr"] = p.stderr.decode("utf8", "replace")[-2000:]
        assert result["ready"] and result["tree"] and result["bsl"] and result["preview"], result
        if target == module:
            assert result["document"].endswith(module.relative_to(root).as_posix()), result
        assert module.read_bytes() == original
        panel = ""
        if sys.platform != "win32":
            # The detached panel got a window of its own and gave it back: only the IDE window is left.
            assert result.get("panelDetached") and result.get("panelReturned"), result
            # Three cycles of the navigator, then the navigator and the inspector at once.
            assert result.get("panelOpened", 0) >= 5, result
            assert result.get("panelWindows") == 0, result
            assert result.get("panelTitle", "").endswith(" · Better Tools"), result
            # After every step the shell reported the native windows really on screen.
            steps = result.get("panelSteps") or []
            assert [step["step"] for step in steps] == [
                "detach 1", "return 1", "detach 2", "return 2", "detach 3", "return 3",
                "detach first", "detach two", "return two"], result
            sizes = []
            for step in steps:
                panels = step["panels"]
                assert step["windows"] == len(panels), step
                if step["step"].startswith("detach"):
                    assert len(panels) == (2 if step["step"] == "detach two" else 1), step
                    assert all(item["title"].endswith(" · Better Tools") for item in panels), step
                    assert all(item["width"] >= 320 and item["height"] >= 200 for item in panels), step
                    if len(panels) == 1:
                        sizes.append((panels[0]["width"], panels[0]["height"]))
                else:
                    assert not panels, step
            # The size of the window is remembered for the session and reused by the next detach.
            assert sizes and all(abs(width - sizes[0][0]) <= 8 and abs(height - sizes[0][1]) <= 8
                                 for width, height in sizes[1:]), sizes
            panel = f", panel {result['panelSize']} {result['panelTitle']!r}"
        print(f"{target.name}: BSL, undo, form preview ({result['preview']} elements){panel}, "
              f"exit in {monotonic()-start:.2f}s")


def processes(base):
    """Processes whose command line names the installed copy in the temporary folder."""
    listing = subprocess.check_output(["ps", "-axww", "-o", "pid=,args="], text=True)
    found = []
    for line in listing.splitlines():
        pid, _, args = line.strip().partition(" ")
        if pid.isdigit() and str(base) in args:
            found.append((int(pid), args))
    return found


def stop(base):
    """Ends the processes this test started and checks that none of them is left."""
    def send(number):
        for pid, _ in processes(base):
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                pass

    def gone(limit):
        end = monotonic() + limit
        while processes(base):
            if monotonic() >= end:
                return False
            sleep(0.2)
        return True

    send(signal.SIGTERM)
    if gone(20):
        return
    send(signal.SIGKILL)
    assert gone(10), processes(base)


def finder_open(exe, base, source):
    """A .bsl opened from Finder while the IDE is closed: the window goes on with that file.

    LaunchServices sends the open-documents event after the application has finished
    launching: a window that decides about its folder before the event has come asks for
    the folder instead. The folder of a window is created only for a project that the IDE
    really has, and the server of that project follows it.
    """
    if source or sys.platform != "darwin":
        return
    bundle = next((parent for parent in exe.parents if parent.suffix == ".app"), None)
    assert bundle is not None and bundle.is_dir(), bundle
    profile = base / "Finder profile"
    root = (base / "Finder project").resolve()
    data = project(root)
    module = root / f"Documents/{data['doc']}/Ext/ObjectModule.bsl"
    # Exactly as Finder does: no path in the arguments of the program, environment by --env.
    command = ["open", "-n", "-a", str(bundle)]
    for name, value in (("ZCODE_DATA_BASE_DIR", profile), ("ONEC_NO_LSP", "1")):
        command += ["--env", f"{name}={value}"]
    # The IDE is not running: the smoke run has ended and nothing of the copy is left.
    assert not processes(base), processes(base)
    subprocess.run(command + [str(module)], check=True, timeout=60)
    folder = profile / "one-c/windows" / sha256(str(root).encode()).hexdigest()[:24]
    start = monotonic()
    try:
        while True:
            server = [pid for pid, args in processes(base)
                      if "--stdio-parent" in args and str(root) in args]
            if server and (folder / "window.lock").is_file():
                print(f"{module.name}: opened from Finder by pid {server[0]} "
                      f"in {monotonic()-start:.1f}s, window {folder.name}")
                return
            if monotonic() - start >= 120:
                for pid, args in processes(base):
                    print(f"  pid {pid}: {args}")
                paths = sorted(profile.rglob("*")) if profile.is_dir() else []
                for path in paths[:200]:
                    print(f"  {path.relative_to(profile)}")
                raise AssertionError(f"The IDE did not open {module.name} from Finder: {folder}")
            sleep(0.5)
    finally:
        stop(base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument("--source", action="store_true")
    args = parser.parse_args()
    with sandbox() as base:
        env = environment(base, args.source)
        target = args.target.resolve()
        exe = target if args.source else install(target, base, env)
        check(exe, base, env)
        finder_open(exe, base, args.source)
