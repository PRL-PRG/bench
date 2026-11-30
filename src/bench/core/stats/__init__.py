"""Report -> view models: the numeric half of the analysis layer."""

from __future__ import annotations

from bench.core.stats.base import (
    Counts,
    Ratio,
    Scale,
    merge_reports,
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
    "Scale",
    "Counts",
    "Ratio",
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
