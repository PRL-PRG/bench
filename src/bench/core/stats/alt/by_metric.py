from __future__ import annotations

from bench.core.stats.alt.base import (
    measured,
    metric_key,
    per_benchmark_counts,
    to_stats,
)
from bench.core.stats.by_metric import ByMetricBlock, ByMetricStats
from bench.model.results import Report
from bench.model.views import report_view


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
