"""One stat per benchmark"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from functools import cached_property

from bench.core.stats.base import (
    Counts,
    Ratio,
    Scale,
    Stat,
    geomean_ratio,
    measured,
    metric_key,
    per_benchmark_counts,
    scale_unit,
    to_stats,
)
from bench.model.results import Report
from bench.model.views import report_view


@dataclass(frozen=True)
class ByMetricBlock:
    """One metric's benchmarks, sorted by name, plus their geomean when they are
    several and every mean is positive.

    Each row is one benchmark variant, paired with that variant's counters."""

    metric: str
    unit: str
    rows: list[tuple[Stat, Counts]]

    @property
    def has_range(self) -> bool:
        return any(s.n >= 2 for s, _ in self.rows)

    @cached_property
    def geomean(self) -> tuple[float, float] | None:
        if len(self.rows) > 1 and all(s.mean > 0 for s, _ in self.rows):
            return geomean_ratio([Ratio(s.mean, s.stdev) for s, _ in self.rows])
        return None

    @cached_property
    def scale(self) -> Scale:
        return scale_unit(
            statistics.mean(map(lambda r: r[0].mean, self.rows)),
            self.unit,
        )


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
                metric=mk.metric,
                unit=mk.unit,
                rows=[
                    (s, cnt[s.id])
                    for s in sorted(to_stats(samples), key=lambda s: s.id.benchmark)
                ],
            )
            for mk, samples in measured(view).get_samples().group_by(metric_key).items()
        ]
    )
