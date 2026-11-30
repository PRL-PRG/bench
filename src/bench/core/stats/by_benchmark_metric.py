"""Absolute stats per benchmark and metric, one row per variant"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from bench.core.stats.base import (
    BenchKey,
    Counts,
    Scale,
    Stat,
    bench_key,
    is_outlier,
    measured,
    metric_key,
    per_benchmark_counts,
    scale_unit,
    to_stats,
)
from bench.model.results import Report
from bench.model.views import report_view


@dataclass(frozen=True, slots=True)
class ByBenchmarkMetricVariant:
    """One variant of the block's benchmark, with that variant's counters."""

    label: str
    stat: Stat
    counts: Counts


@dataclass(frozen=True, slots=True)
class ByBenchmarkMetricBlock:
    """One benchmark's variants for one metric."""

    bench: BenchKey
    metric: str
    unit: str
    rows: list[ByBenchmarkMetricVariant]
    outliers: int

    @property
    def scale(self) -> Scale:
        return scale_unit(
            statistics.mean(map(lambda r: r.stat.mean, self.rows)) if self.rows else 0,
            self.unit,
        )

    @property
    def has_labels(self) -> bool:
        return any(r.label for r in self.rows)

    @property
    def has_range(self) -> bool:
        """A single sample has no spread, so with none of the rows holding two the
        `± σ` and `min … max` columns have nothing to show."""
        return any(r.stat.n >= 2 for r in self.rows)


@dataclass(frozen=True, slots=True)
class ByBenchmarkMetricStats:
    blocks: list[ByBenchmarkMetricBlock] = field(
        default_factory=list[ByBenchmarkMetricBlock]
    )


def compute_by_benchmark_metric(report: Report) -> ByBenchmarkMetricStats:
    """The absolute numbers, one block per (benchmark, metric)."""
    view = report_view(report)
    cnt = per_benchmark_counts(view)

    all_samples = measured(view).get_samples()

    return ByBenchmarkMetricStats(
        [
            ByBenchmarkMetricBlock(
                bench=bench,
                metric=mk.metric,
                unit=mk.unit,
                rows=[
                    ByBenchmarkMetricVariant(s.id.variant_label, s, cnt[s.id])
                    for s in to_stats(samples)
                ],
                outliers=sum(1 for s in samples if is_outlier(s)),
            )
            for bench, bench_samples in all_samples.group_by(
                lambda s: bench_key(s.benchmark_id)
            ).items()
            for mk, samples in bench_samples.group_by(metric_key).items()
        ]
    )
