"""Fingerprint metadata on the Report and in the reporter outputs."""

import json
from pathlib import Path

from bench.core.fingerprint import Fingerprint
from bench.core.fingerprint.base import Diagnostic
from bench.model.results import (
    Execution,
    Iteration,
    Report,
    Sample,
    report_from_json,
    report_to_json,
)
from bench.report import CsvReporter, DirReporter, JsonReporter


def _run() -> Execution:
    return Execution(
        suite="s",
        benchmark="b",
        runtime=1.0,
        iterations=[Iteration(samples=[Sample("elapsed", 1.0, "s", iteration=0)])],
    )


def test_report_fingerprint_roundtrips():
    fp: Fingerprint = Fingerprint(
        {
            "system": "Linux",
            "governors": ["performance"],
            "load_avg": [0.1, 0.2, 0.3],
        },
        [Diagnostic("high", "m", "f")],
    )
    back = report_from_json(report_to_json(Report(executions=[], fingerprint=fp)))
    assert back.fingerprint == fp
    assert back.fingerprint is not None
    assert back.fingerprint.diagnostics[0].severity == "high"


def test_old_json_without_fingerprint_loads():
    back = report_from_json('{"executions": []}')
    assert back.fingerprint is None


def test_json_reporter_embeds_fingerprint(tmp_path: Path):
    fp: Fingerprint = Fingerprint(
        {"system": "Linux", "cpu_model": "X"}, [Diagnostic("warn", "m", "f")]
    )
    r = JsonReporter(tmp_path / "o.json")
    r.finalize(Report(executions=[_run()], fingerprint=fp))
    data = json.loads((tmp_path / "o.json").read_text())
    assert data["fingerprint"]["cpu_model"] == "X"
    assert data["diagnostics"][0]["message"] == "m"


def test_csv_reporter_writes_fingerprint_comments(tmp_path: Path):
    fp: Fingerprint = Fingerprint({"system": "Linux", "cpu_model": "X"})
    r = CsvReporter(tmp_path / "o.csv")
    r.finalize(Report(executions=[_run()], fingerprint=fp))
    text = (tmp_path / "o.csv").read_text()
    assert text.splitlines()[0].startswith("#")
    assert "# cpu_model: X" in text
    assert "suite,benchmark,run" in text  # header still present


def test_dir_reporter_writes_fingerprint_json(tmp_path: Path):
    fp: Fingerprint = Fingerprint({"system": "Linux", "cpu_model": "X"})
    r = DirReporter(tmp_path)
    r.start([])
    r.execution_done(_run())
    r.finalize(Report(executions=[_run()], fingerprint=fp))
    data = json.loads((tmp_path / "fingerprint.json").read_text())
    assert data["fingerprint"]["cpu_model"] == "X"


def test_dir_reporter_without_fingerprint_writes_no_file(tmp_path: Path):
    r = DirReporter(tmp_path)
    r.start([])
    r.finalize(Report())
    assert not (tmp_path / "fingerprint.json").exists()
