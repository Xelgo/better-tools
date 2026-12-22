"""Exercise the CI reporting contract without a second scanner."""

import json
import os
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from ci import sonar


class Gate(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        Path("reports").mkdir()
        self.gate = {
            "status": "OK",
            "conditions": [
                {"metricKey": metric, "status": "OK"} for metric in sonar.LIMITS
            ],
        }
        self.metrics = {
            "bugs": "0",
            "code_smells": "8",
            "coverage": "40",
            "duplicated_lines_density": "0.4",
        }
        self.enterContext(patch.object(sonar, "api", side_effect=self.response))
        self.enterContext(patch("builtins.print"))

    def response(self, route, *args, **params):
        return {
            "measures/component": {
                "component": {
                    "measures": [
                        {"metric": key, "value": value}
                        for key, value in self.metrics.items()
                    ]
                }
            },
            "qualitygates/project_status": {"projectStatus": self.gate},
            "issues/search": {"paging": {"total": 0}, "issues": []},
        }[route]

    def test_failed_gate_keeps_reports_and_returns_failure(self):
        self.gate["status"] = "ERROR"
        self.gate["conditions"][0]["status"] = "ERROR"
        self.metrics["bugs"] = "1"
        with self.assertRaises(SystemExit):
            sonar.report("test")
        self.assertEqual(
            json.loads(Path("reports/sonar.json").read_text("utf-8"))["gate"], self.gate
        )
        svg = ElementTree.parse("reports/dashboard/metrics.svg")
        self.assertIn("ERROR", "".join(svg.getroot().itertext()))

    def test_missing_coverage_never_passes(self):
        self.metrics.pop("coverage")
        with self.assertRaises(SystemExit):
            sonar.report("test")

    def test_incomplete_gate_never_passes(self):
        self.gate["conditions"].pop()
        with self.assertRaises(SystemExit):
            sonar.report("test")
