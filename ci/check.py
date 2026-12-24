"""Run from the checkout root after installing ci/requirements.txt, c8 and Chromium."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys

IDE = Path("ZCode/packages/desktop/one-c")
PYTHON = sys.executable
REPORTS = Path("reports")


def run(*args):
    subprocess.run(args, check=True)


def check_script(path):
    run("node", "--check", path)


def main():
    os.environ["COVERAGE_RCFILE"] = "ci/.coveragerc"
    REPORTS.mkdir(exist_ok=True)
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
        "--extension",
        "pyw:python",
        IDE,
        "ci",
        "ide-core",
        "packaging",
        "tests",
        "starter/launcher.pyw",
        "starter/packages.py",
        "starter/workspace.py",
    )
    scripts = [
        *IDE.glob("*.mjs"),
        *IDE.glob("*.cjs"),
        *(IDE / "web").glob("*.js"),
        *Path("starter").glob("*.js"),
        *Path("starter").glob("*.cjs"),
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
            # Over the limit of lines until #46 takes the form tools out. Then remove this exception.
            "--ignore-pattern",
            "**/one-c/mcp.mjs",
            IDE.relative_to("ZCode"),
        ],
        cwd="ZCode",
        check=True,
    )

    # Use a fresh browser profile and overwrite the one V8 report on every run.
    (REPORTS / "v8/coverage-browser.json").unlink(missing_ok=True)
    run(
        PYTHON,
        "-m",
        "coverage",
        "run",
        "-m",
        "unittest",
        "discover",
        "-v",
        "-s",
        "tests/ide",
    )
    run(PYTHON, "-m", "coverage", "run", "--append", "tests/check_storage.py")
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
