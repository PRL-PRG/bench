"""Report -> view models, computed over `bench.model.views` instead of a
pre-reduced `Statistics`."""

from __future__ import annotations

from bench.core.stats.alt.by_benchmark_metric import compute_by_benchmark_metric
from bench.core.stats.alt.by_metric import compute_by_metric
from bench.core.stats.alt.comparison import compute_by_axis, compute_ranking

__all__ = [
    "compute_by_benchmark_metric",
    "compute_by_metric",
    "compute_ranking",
    "compute_by_axis",
]
