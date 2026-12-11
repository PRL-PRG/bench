"""Absolute stats per benchmark and metric, one row per variant"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from bench.core.stats.base import (
    Counts,
    Scale,
    Stat,
    measured,
    per_benchmark_counts,
    scale_unit,
    to_stat,
)
from bench.model.benchmark import Variant
from bench.model.results import Report
from bench.model.views import report_view


@dataclass(frozen=True, slots=True)
class ByBenchmarkMetricVariant:
    """One variant of the block's benchmark, with that variant's counters."""

    variant: Variant
    stat: Stat
    counts: Counts


@dataclass(frozen=True, slots=True)
class ByBenchmarkMetricBlock:
    """One benchmark's variants for one metric."""

    suite: str
    benchmark: str

    metric: str
    unit: str

    rows: list[ByBenchmarkMetricVariant]

    def scale(self) -> Scale:
        return scale_unit(
            statistics.mean(map(lambda r: r.stat.mean, self.rows)) if self.rows else 0,
            self.unit,
        )


@dataclass(frozen=True, slots=True)
class ByBenchmarkMetricStats:
    blocks: list[ByBenchmarkMetricBlock]


def compute_by_benchmark_metric(report: Report) -> ByBenchmarkMetricStats:
    """The absolute numbers, one block per (benchmark, metric)."""
    view = report_view(report)
    cnt = per_benchmark_counts(view)

    all_samples = measured(view).get_samples()

    return ByBenchmarkMetricStats(
        [
            ByBenchmarkMetricBlock(
                suite=suite,
                benchmark=bench,
                metric=metric,
                unit=unit,
                rows=[
                    ByBenchmarkMetricVariant(id.variant, to_stat(s), cnt[id])
                    for id, s in samples.group_by(lambda s: s.benchmark_id).items()
                ],
            )
            for (suite, bench, metric, unit), samples in all_samples.group_by(
                lambda s: (
                    s.benchmark_id.suite,
                    s.benchmark_id.benchmark,
                    s.sample.metric,
                    s.sample.unit,
                )
            ).items()
        ]
    )
