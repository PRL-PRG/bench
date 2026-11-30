from __future__ import annotations

from rich.console import Group
from rich.table import Table

from bench.console.styling import (
    Cell,
    Span,
    Styling,
    compose_table,
    join_blocks,
)
from bench.core.stats import (
    ByMetricBlock,
    ByMetricStats,
    compute_by_metric,
)
from bench.core.stats.base import scale_unit
from bench.model.results import Report
from bench.summary.base import (
    MEAN_HEADER_LONG,
    MetricFilterSummary,
    Summary,
    counts_cell,
    mean_cells,
)


class ByMetricSummary(MetricFilterSummary):
    """One-line-per-benchmark plain-text format for commit messages / CI logs."""

    def __init__(
        self,
        metric: str | list[str],
        *,
        precision: int = 2,
    ) -> None:
        super().__init__(_ByMetricSummaryInner(precision=precision), metric)


class _ByMetricSummaryInner(Summary):
    def __init__(self, precision: int = 2) -> None:
        self._precision = precision

    def __call__(self, report: Report) -> Group:
        return format_by_metric(
            compute_by_metric(report),
            Styling.RICH,
            precision=self._precision,
        )


def format_by_metric(
    model: ByMetricStats, styling: Styling = Styling.RICH, precision: int = 2
) -> Group:
    return join_blocks([_by_metric_block(b, styling, precision) for b in model.blocks])


def _by_metric_block(block: ByMetricBlock, styling: Styling, precision: int) -> Table:
    axes = sorted({ax for r in block.rows for ax, _ in r.benchmark_id.variant})

    headers = [
        Cell(Span(block.metric, "metric")),
        *[Cell(Span(ax)) for ax in axes],  # Variants
        *MEAN_HEADER_LONG,
        Cell(Span("")),  # Count
    ]

    cells = [
        [
            Cell(Span(f"{row.benchmark_id.suite}/{row.benchmark_id.benchmark}")),
            *[Cell(Span(row.benchmark_id.variant.get(ax, ""), "name")) for ax in axes],
            *mean_cells(
                row.stat,
                scale_unit(row.stat.mean, block.unit),
                precision,
                extend=True,
            ),
            counts_cell(row.counts),
        ]
        for row in block.rows
    ]
    return compose_table(styling, cells, headers, gap=1)
