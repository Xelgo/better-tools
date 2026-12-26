"""Run from the checkout root after installing ci/requirements.txt, c8 and Chromium."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys

sys.path.insert(0, "tests")
import run_ide

IDE = Path("ZCode/packages/desktop/one-c")
PYTHON = sys.executable
REPORTS = Path("reports")


def run(*args):
    subprocess.run(args, check=True)


def check_script(path):
    run("node", "--check", path)


def static_checks():
    run(
        PYTHON,
        "-m",
        "ruff",
        "check",
        "--select",
        "E9,F",
        # The oldest Python that users may have. The tests run on a newer one.
        "--target-version",
        "py311",
        IDE,
        "ci",
        "ide-core",
        "packaging",
        "tests",
        "starter/workspace.py",
    )
    scripts = [
        *IDE.glob("*.mjs"),
        *IDE.glob("*.cjs"),
        *(IDE / "web").glob("*.js"),
        *Path("starter").glob("*.js"),
        Path("starter/native/legacy.cjs"),
        *Path("tests").glob("check*.cjs"),
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check_script, scripts))
    print(f"Checked {len(scripts)} JavaScript files", flush=True)
    # The rules, their exceptions and the version are those of "pnpm lint" in ZCode.
    subprocess.run(
        [
            "node",
            "../ci/node_modules/oxlint/bin/oxlint",
            "--quiet",
            IDE.relative_to("ZCode"),
        ],
        cwd="ZCode",
        check=True,
    )


def tests(shard):
    # Use a fresh browser profile and overwrite the one V8 report on every run.
    (REPORTS / "v8/coverage-browser.json").unlink(missing_ok=True)
    run(PYTHON, "-m", "coverage", "erase")
    # Every process writes its own data.
    files = run_ide.test_files(shard)
    if not run_ide.main(("-m", "coverage", "run", "--parallel-mode"), files):
        sys.exit(1)
    if shard in ("all", "native"):
        run(PYTHON, "-m", "coverage", "run", "--parallel-mode", "tests/check_storage.py")
    run(PYTHON, "-m", "coverage", "combine", "--quiet")
    if shard != "all":
        (REPORTS / ".coverage").replace(REPORTS / f"coverage-{shard}")
        names = [file.name for file in files]
        (REPORTS / f"files-{shard}.txt").write_text("\n".join(names), encoding="utf8")


def combine():
    # Require every file exactly once, even if a runner was missing a file or the matrix changed.
    names = []
    for shard in run_ide.SHARDS:
        names.extend((REPORTS / f"files-{shard}.txt").read_text("utf8").splitlines())
    if sorted(names) != [file.name for file in run_ide.test_files("all")]:
        raise RuntimeError("Incomplete or duplicate IDE test files")
    run(PYTHON, "-m", "coverage", "combine", *(REPORTS / f"coverage-{s}" for s in run_ide.SHARDS))


def main():
    os.environ["COVERAGE_RCFILE"] = "ci/.coveragerc"
    REPORTS.mkdir(exist_ok=True)
    shard = os.environ.get("BT_TEST_SHARD", "all")
    if shard != "all":
        tests(shard)
        return
    static_checks()
    if sys.argv[1:] == ["--report"]:
        combine()
    else:
        tests("all")
    run(PYTHON, "-m", "coverage", "xml")
    run(PYTHON, "-m", "coverage", "report", "--fail-under=27")
    run(
        "node",
        "ci/node_modules/c8/bin/c8.js",
        "report",
        "--temp-directory",
        "reports/v8",
        "--reports-dir",
        "reports",
        "--reporter",
        "lcovonly",
        "--reporter",
        "text-summary",
        "--include",
        f"{IDE.as_posix()}/web/*.js",
        "--check-coverage",
        "--lines",
        "30",
    )
    if not (REPORTS / "lcov.info").stat().st_size:
        raise RuntimeError("Browser coverage is missing")


if __name__ == "__main__":
    main()
