from __future__ import annotations

from pathlib import Path

from bench.model.results import Report, report_to_json
from bench.report.base import Reporter


class JsonReporter(Reporter):
    """Write the whole report as a single JSON file on `finalize()`.

    `include_output` keeps each run's stdout/stderr/env in the JSON (off by
    default, they bloat the file and are rarely needed offline).

    `compact` compacts the resulting JSON by ommiting pretty print spaces."""

    def __init__(
        self,
        path: Path,
        *,
        include_output: bool = False,
        compact: bool = False,
    ) -> None:
        super().__init__()
        self.path = path
        self.include_output = include_output
        self.compact = compact

    def finalize(self, report: Report) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w") as file:
            report_to_json(
                report,
                fp=file,
                include_output=self.include_output,
                compact=self.compact,
            )
