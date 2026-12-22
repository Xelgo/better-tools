"""Run against a fresh, loopback-only SonarQube Community Build on this runner."""

import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from html import escape
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HOST = "http://127.0.0.1:19092"
PROJECT = "Xelgo_better-tools"
GATE = "Better Tools IDE"
# Overall limits apply on the first scan too, including a PR on a clean runner.
LIMITS = {
    "bugs": ("GT", 0),
    "coverage": ("LT", 30),
    "duplicated_lines_density": ("GT", 1),
}
METRICS = {
    "bugs": "Bugs",
    "code_smells": "Code smells",
    "coverage": "Coverage (%)",
    "line_coverage": "Line coverage (%)",
    "branch_coverage": "Condition coverage (%)",
    "duplicated_lines_density": "Duplicated lines (%)",
    "duplicated_blocks": "Duplicated blocks",
    "ncloc": "Lines of code",
    "complexity": "Cyclomatic complexity",
    "cognitive_complexity": "Cognitive complexity",
}


def api(route, credential=None, *, post=False, **params):
    url = HOST + "/api/" + route
    data = urlencode(params)
    request = Request(url, data.encode()) if post else Request(url + "?" + data)
    if credential:
        auth = base64.b64encode(f"admin:{credential}".encode()).decode()
        request.add_header("Authorization", "Basic " + auth)
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read() or "{}")


def configure():
    for _ in range(120):
        try:
            if api("system/status")["status"] == "UP":
                break
        except URLError:
            pass
        time.sleep(2)
    else:
        raise TimeoutError("SonarQube did not start")

    password = secrets.token_hex(24) + "Aa1!"
    api(
        "users/change_password",
        "admin",
        post=True,
        login="admin",
        previousPassword="admin",
        password=password,
    )
    api("projects/create", password, post=True, project=PROJECT, name=GATE)
    api("qualitygates/create", password, post=True, name=GATE)
    for metric, (op, limit) in LIMITS.items():
        api(
            "qualitygates/create_condition",
            password,
            post=True,
            gateName=GATE,
            metric=metric,
            op=op,
            error=limit,
        )
    api("qualitygates/select", password, post=True, gateName=GATE, projectKey=PROJECT)
    return password


def dashboard(document, gate, values):
    """Keep only aggregate metrics in the dashboard branch, with a link to the full run."""
    dest = Path("reports/dashboard")
    dest.mkdir(parents=True, exist_ok=True)
    checks = {c["metricKey"]: c["status"] for c in gate["conditions"]}
    badges = [
        ("Quality Gate", gate["status"], gate["status"]),
        ("Bugs", values["bugs"], checks["bugs"]),
        ("Code smells", values["code_smells"], None),
        ("Coverage", values["coverage"] + "%", checks["coverage"]),
        (
            "Duplication",
            values["duplicated_lines_density"] + "%",
            checks["duplicated_lines_density"],
        ),
    ]
    x, parts = 0, []
    for title, value, state in badges:
        left, right = 16 + len(title) * 7, 16 + len(value) * 7
        color = {None: "#1769aa", "OK": "#168254"}.get(state, "#bc303b")
        parts.append(
            f'<g transform="translate({x})">'
            f'<rect width="{left + right}" height="22" rx="4" fill="{color}"/>'
            f'<path d="M4 0H{left}V22H4Q0 22 0 18V4Q0 0 4 0" fill="#384350"/>'
            f'<text x="{left / 2}" y="15">{title}</text>'
            f'<text x="{left + right / 2}" y="15">{escape(value)}</text></g>'
        )
        x += left + right + 6
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{x - 6}" height="22" '
        'font-family="Verdana,sans-serif" font-size="11" fill="white" text-anchor="middle">'
        + "".join(parts)
        + "</svg>"
    )
    (dest / "metrics.svg").write_text(svg, "utf-8")
    if "GITHUB_RUN_ID" in os.environ:
        repo = os.environ["GITHUB_SERVER_URL"] + "/" + os.environ["GITHUB_REPOSITORY"]
        commit = os.environ["GITHUB_SHA"]
        run = os.environ["GITHUB_RUN_ID"]
        document += f"\n[Commit {commit[:8]}]({repo}/commit/{commit}) · [GitHub Actions]({repo}/actions/runs/{run})\n"
    (dest / "README.md").write_text(document, "utf-8")


def report(password):
    result = api(
        "measures/component", password, component=PROJECT, metricKeys=",".join(METRICS)
    )
    values = {item["metric"]: item["value"] for item in result["component"]["measures"]}
    gate = api("qualitygates/project_status", password, projectKey=PROJECT)[
        "projectStatus"
    ]
    findings = []
    page = 1
    while True:
        issues = api(
            "issues/search",
            password,
            components=PROJECT,
            types="BUG,CODE_SMELL",
            resolved="false",
            ps=100,
            p=page,
        )
        findings.extend(
            {
                k: item.get(k)
                for k in ("component", "line", "rule", "message", "severity", "type")
            }
            for item in issues["issues"]
        )
        if len(findings) >= issues["paging"]["total"] or not issues["issues"]:
            break
        page += 1
    summary = [
        f"## SonarQube · Quality Gate {gate['status']}",
        "",
        "| Metric | Value | Limit |",
        "|---|---:|---:|",
    ]
    for key, title in METRICS.items():
        limit = ""
        if key in LIMITS:
            op, threshold = LIMITS[key]
            limit = ("≤ " if op == "GT" else "≥ ") + str(threshold)
        summary.append(f"| {title} | {values.get(key, '—')} | {limit} |")
    summary.append("")
    document = "\n".join(summary)
    print(document, flush=True)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(document, file=out)
    Path("reports/sonar.json").write_text(
        json.dumps(
            {
                "commit": os.getenv("GITHUB_SHA"),
                "gate": gate,
                "metrics": values,
                "issues": findings,
            },
            ensure_ascii=False,
            indent=2,
        ),
        "utf-8",
    )
    Path("reports/sonar.md").write_text(document, "utf-8")
    conditions = {item["metricKey"] for item in gate["conditions"]}
    if not LIMITS.keys() <= values.keys() or not LIMITS.keys() <= conditions:
        raise SystemExit("SonarQube metrics or gate conditions are missing")
    dashboard(document, gate, values)
    if gate["status"] != "OK":
        raise SystemExit("Quality Gate failed")


def main():
    password = configure()
    token = api("user_tokens/generate", password, post=True, name="runner")["token"]
    scan = subprocess.run(
        [sys.argv[1], "-Dproject.settings=ci/sonar-project.properties", "-Dsonar.scanner.skipJreProvisioning=true"],
        env=dict(os.environ, SONAR_TOKEN=token, SONAR_HOST_URL=HOST),
    )
    if Path(".scannerwork/report-task.txt").exists():
        report(password)
    else:
        raise SystemExit("SonarScanner did not submit a report")
    sys.exit(scan.returncode)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except HTTPError as exc:
        raise SystemExit(
            f"SonarQube API failed ({exc.code}): {exc.url.split('?')[0]}"
        ) from exc
