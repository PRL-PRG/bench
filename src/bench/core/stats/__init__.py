"""Report -> view models: the numeric half of the analysis layer."""

from __future__ import annotations

from bench.core.stats.base import (
    BenchKey,
    Counts,
    MetricKey,
    Ratio,
    Scale,
    Stat,
    StatType,
    bench_key,
    geomean_ratio,
    is_outlier,
    is_warmup,
    measured,
    merge_reports,
    metric_key,
    per_benchmark_counts,
    scale_unit,
    stat_type,
    to_stats,
)
from bench.core.stats.by_benchmark_metric import (
    ByBenchmarkMetricBlock,
    ByBenchmarkMetricStats,
    ByBenchmarkMetricVariant,
    compute_by_benchmark_metric,
)
from bench.core.stats.by_metric import (
    ByMetricBlock,
    ByMetricStats,
    compute_by_metric,
)
from bench.core.stats.comparison import (
    ComparisonEntry,
    ComparisonGroup,
    ComparisonGroupingKey,
    ComparisonIssue,
    ComparisonStats,
    ComparisonValue,
    compute_comparison,
)
from bench.core.stats.views.base import (
    BenchmarkStatistic,
    BenchmarkViewStatistic,
    ExecutionStatistic,
    ExecutionViewStatistic,
    ReportStatistic,
    ReportViewStatistic,
    ViewStatistic,
)
from bench.core.stats.views.iteration_warmup import WarmupIterations
from bench.core.stats.views.outlier import OutlierDetection

__all__ = [
    # bench.core.stats.base
    "MetricKey",
    "BenchKey",
    "StatType",
    "Stat",
    "Scale",
    "Counts",
    "Ratio",
    "bench_key",
    "metric_key",
    "stat_type",
    "is_outlier",
    "is_warmup",
    "to_stats",
    "measured",
    "per_benchmark_counts",
    "geomean_ratio",
    "scale_unit",
    "merge_reports",
    # bench.core.stats.by_benchmark_metric
    "compute_by_benchmark_metric",
    "ByBenchmarkMetricStats",
    "ByBenchmarkMetricBlock",
    "ByBenchmarkMetricVariant",
    # bench.core.stats.comparison
    "compute_comparison",
    "ComparisonStats",
    "ComparisonGroup",
    "ComparisonGroupingKey",
    "ComparisonEntry",
    "ComparisonValue",
    "ComparisonIssue",
    # bench.core.stats.by_metric
    "compute_by_metric",
    "ByMetricStats",
    "ByMetricBlock",
    # bench.core.stats.views.*
    "ReportStatistic",
    "BenchmarkStatistic",
    "ExecutionStatistic",
    "ViewStatistic",
    "ReportViewStatistic",
    "BenchmarkViewStatistic",
    "ExecutionViewStatistic",
    "OutlierDetection",
    "WarmupIterations",
]
