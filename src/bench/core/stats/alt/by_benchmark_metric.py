from __future__ import annotations

from bench.core.stats.alt.base import (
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

    blocks: list[ByBenchmarkMetricBlock] = []
    by_bench = (
        measured(view).get_samples().group_by(lambda s: bench_key(s.benchmark_id))
    )
    for bench, bench_samples in by_bench.items():
        for mk, samples in bench_samples.group_by(metric_key).items():
            stats = to_stats(samples)
            blocks.append(
                ByBenchmarkMetricBlock(
                    bench=bench,
                    metric=mk.metric,
                    unit=mk.unit,
                    rows=[
                        ByBenchmarkMetricVariant(s.id.variant_label, s, cnt[s.id])
                        for s in stats
                    ],
                    outliers=sum(s.outliers for s in stats),
                )
            )
    return ByBenchmarkMetricStats(blocks)
