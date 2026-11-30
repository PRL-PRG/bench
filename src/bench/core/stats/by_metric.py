"""One stat per benchmark"""

from __future__ import annotations

from dataclasses import dataclass, field

from bench.core.stats.base import (
    Counts,
    Stat,
    measured,
    per_benchmark_counts,
    to_stat,
)
from bench.model.benchmark import BenchmarkId
from bench.model.results import Report
from bench.model.views import report_view


@dataclass(frozen=True)
class ByMetricRow:
    benchmark_id: BenchmarkId
    stat: Stat
    counts: Counts


@dataclass(frozen=True)
class ByMetricBlock:
    """One metric's benchmarks, sorted by name, plus their geomean when they are
    several and every mean is positive.

    Each row is one benchmark variant, paired with that variant's counters."""

    metric: str
    unit: str
    rows: list[ByMetricRow]


@dataclass(frozen=True, slots=True)
class ByMetricStats:
    blocks: list[ByMetricBlock] = field(default_factory=list[ByMetricBlock])


def compute_by_metric(report: Report) -> ByMetricStats:
    """One row per benchmark variant per metric - the terse CI / commit-message view."""
    view = report_view(report)
    cnt = per_benchmark_counts(view)

    return ByMetricStats(
        [
            ByMetricBlock(
                metric=metric,
                unit=unit,
                rows=[
                    ByMetricRow(id, to_stat(s), cnt[id])
                    for id, s in samples.group_by(lambda s: s.benchmark_id).items()
                ],
            )
            for (metric, unit), samples in measured(view)
            .get_samples()
            .group_by(lambda s: (s.sample.metric, s.sample.unit))
            .items()
        ]
    )
