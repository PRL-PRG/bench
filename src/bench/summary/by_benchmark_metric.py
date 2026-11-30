from __future__ import annotations

from rich.console import Group

from bench.console.styling import (
    Cell,
    Span,
    Styling,
    compose_table,
    indented,
    join_blocks,
)
from bench.core.stats import (
    ByBenchmarkMetricBlock,
    ByBenchmarkMetricStats,
    compute_by_benchmark_metric,
)
from bench.model.benchmark import format_variant_pairs
from bench.model.results import Report
from bench.summary.base import (
    MEAN_HEADER_LONG,
    MEAN_HEADER_SHORT,
    MIN_MAX_HEADER,
    Summary,
    counts_cell,
    mean_cells,
    range_runs_cells,
)


class ByBenchmarkMetricSummary(Summary):
    """Absolute `mean ± σ (min … max)` per benchmark variant."""

    def __call__(self, report: Report) -> Group:
        return format_by_benchmark_metric(compute_by_benchmark_metric(report))


def format_by_benchmark_metric(
    model: ByBenchmarkMetricStats, styling: Styling = Styling.RICH
) -> Group:
    return join_blocks([_by_benchmark_metric_block(b, styling) for b in model.blocks])


def _by_benchmark_metric_block(
    block: ByBenchmarkMetricBlock, styling: Styling
) -> Group:
    # Header
    group_header = styling.collapse_cell(
        Cell(
            Span(f"{block.suite}/{block.benchmark}", "label"),
            Span(" ("),
            Span(block.metric, "metric"),
            Span(")"),
        )
    )

    # Table header
    table_headers: list[Cell] = []
    has_labels = any(len(r.variant) > 0 for r in block.rows)
    if has_labels:
        table_headers.append(Cell(Span("matrix")))

    has_range = any(r.stat.n >= 2 for r in block.rows)
    if has_range:
        table_headers.extend(MEAN_HEADER_LONG)
        table_headers.extend(MIN_MAX_HEADER)
    else:
        table_headers.extend(MEAN_HEADER_SHORT)
        table_headers.append(Cell(Span("")))  # Counts

    # Table cells
    scale = block.scale()

    cells: list[list[Cell]] = []
    for row in block.rows:
        row_cells = [
            *([Cell(Span(format_variant_pairs(row.variant)))] if has_labels else []),
            *mean_cells(row.stat, scale, extend=has_range),
            *range_runs_cells(row.stat, scale),
            counts_cell(row.counts),
        ]

        if row.counts.outliers:
            row_cells.append(
                Cell(
                    Span(
                        f"!! {row.counts.outliers} statistical outlier(s)",
                        "warning",
                    )
                )
            )

        cells.append(row_cells)

    # Table
    table = indented(
        compose_table(
            styling,
            cells,
            headers=table_headers,
            gap=1,
        )
    )

    return Group(group_header, table)
