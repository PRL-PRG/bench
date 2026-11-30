from __future__ import annotations

from bench.core.stats.alt.base import (
    is_outlier,
    per_benchmark_counts,
    measured,
    metric_key,
    to_stats,
)
from bench.core.stats.base import bench_key
from bench.core.stats.by_benchmark_metric import (
    ByBenchmarkMetricBlock,
    ByBenchmarkMetricStats,
    ByBenchmarkMetricVariant,
)
from bench.model.results import Report
from bench.model.views import report_view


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
