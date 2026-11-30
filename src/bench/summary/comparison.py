from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from typing import Literal

from rich.console import Group
from rich.markup import escape as markup_escape

from bench.console.styling import (
    INDENT,
    Cell,
    Span,
    Styling,
    compose_table,
    indented,
    join_blocks,
    num,
)
from bench.core.stats import (
    ComparisonEntry,
    ComparisonGroup,
    ComparisonGroupingKey,
    ComparisonStats,
    compute_comparison,
)
from bench.core.stats.comparison import ComparisonIssue
from bench.model.benchmark import Variant, format_variant_pairs
from bench.model.results import Direction, Report
from bench.model.views import SampleVector
from bench.summary.base import Summary, counts_cell

type Orientation = Literal["better_than_ref", "worse_than_ref", "flip"]
"""How to orient the values
- better_than_ref -> for speedups
- worse_than_ref -> for slowdowns
- flip -> always flips the value in a way that it is bigger than 1"""


class ComparisonSummary(Summary):
    """Compare the values of `compare_axes` against a reference, see
    `compute_comparison`. With no `compare_axes`, every variant axis that is not a
    grouping axis is compared, i.e. the variants of each benchmark are ranked."""

    def __init__(
        self,
        metrics: Sequence[str] | None = None,
        *,
        compare_axes: Sequence[str] | None = None,
        grouping_axes: Sequence[str] = (),
        group_by_suite: bool = True,
        group_by_benchmark: bool = True,
        aggregate_function: Callable[[SampleVector], float] = lambda sw: (
            statistics.mean(sw.values())
        ),
        ref: Sequence[str] | None = None,
        round: int | None = 2,
        orientation: Orientation = "flip",
    ) -> None:
        super().__init__()
        self.metrics = metrics
        self.compare_axes = compare_axes
        self.grouping_axes = grouping_axes
        self.group_by_suite = group_by_suite
        self.group_by_benchmark = group_by_benchmark
        self.aggregate_function = aggregate_function
        self.ref = ref
        self.round = round
        self.orientation: Orientation = orientation

    def __call__(self, report: Report) -> Group:
        return format_comparison(
            compute_comparison(
                report,
                metrics=self.metrics,
                compare_axes=self.compare_axes,
                grouping_axes=self.grouping_axes,
                group_by_suite=self.group_by_suite,
                group_by_benchmark=self.group_by_benchmark,
                aggregate_function=self.aggregate_function,
                ref=self.ref,
            ),
            round=self.round,
            orientation=self.orientation,
        )


def format_comparison(
    model: ComparisonStats,
    round: int | None,
    orientation: Orientation,
    styling: Styling = Styling.RICH,
) -> Group:
    return join_blocks(
        [
            _comparison_group(
                b,
                styling,
                round=round,
                orientation=orientation,
            )
            if isinstance(b, ComparisonGroup)
            else _comparison_issue(b, styling)
            for b in model.blocks
        ],
    )


def _format_axes(v: Variant) -> str:
    return v.pairs[0][1] if len(v) == 1 else format_variant_pairs(v)


def _comparison_group(
    group: ComparisonGroup,
    styling: Styling,
    round: int | None,
    orientation: Orientation,
) -> Group:
    header = _comparison_header(group.grouped_by, group.reference, styling)

    subject = styling.collapse_cell(
        Cell(
            Span(" " * INDENT),
            Span(_format_axes(group.reference), "name"),
            Span(" was"),
        )
    )

    cells = [
        [
            _comparison_value_cell(
                entry,
                group.grouped_by.metric_direction,
                round=round,
                orientation=orientation,
            ),
            counts_cell(entry.counts),
        ]
        for entry in group.entries
    ]

    table = compose_table(styling, cells, gap=1, ncols=2)

    return Group(header, subject, indented(table))


def _comparison_header(
    key: ComparisonGroupingKey, reference: Variant, styling: Styling
) -> str:
    title = [
        Span("Comparison", "label"),
    ]

    if reference:
        title.append(Span(" - "))
        title.append(Span(", ".join(k for k, _ in reference), "label"))

    if key.suite is not None:
        title.append(Span(" - ", "label"))

        title.append(Span(f"{key.suite}", "label"))
        if key.benchmark is not None:
            title.append(Span(f"/{key.benchmark}", "label"))

    if key.axes:
        if key.suite is not None:
            title.append(Span(", ", "label"))
        else:
            title.append(Span(" - ", "label"))

        title.append(
            Span(
                f"{markup_escape(format_variant_pairs(key.axes))}",
                "label",
            )
        )

    return styling.collapse_cell(
        Cell(
            *title,
            Span(" ("),
            Span(key.metric, "metric"),
            Span(")"),
        )
    )


def _comparison_value_cell(
    entry: ComparisonEntry,
    direction: Direction,
    *,
    round: int | None,
    orientation: Orientation,
) -> Cell:
    id = _format_axes(entry.target)

    value = entry.value

    if value.number == 1.0:
        return Cell(Span("same as ", "better"), Span(id, "name"))

    if num(value.number, round) == num(1.0, round):
        return Cell(Span("about the same as ", "better"), Span(id, "name"))

    word: Literal["worse", "better"]
    match orientation:
        case "flip":
            if value.number < 1:
                word = "worse"
                value = value.reciprocal()
            else:
                word = "better"

        case "better_than_ref":
            word = "better"

        case "worse_than_ref":
            word = "worse"

    # Flip for higher is better metrics
    if direction == "higher better":
        if word == "better":
            word = "worse"
        else:
            word = "better"

    return Cell(
        Span(num(value.number, round), "value"),
        *(
            [Span(" ± "), Span(num(value.sigma, round), "adjustment")]
            if value.sigma > 0
            else []
        ),
        Span("× "),
        Span(word, word),
        Span(" than "),
        Span(id, "name"),
    )


def _comparison_issue(i: ComparisonIssue, styling: Styling) -> str:
    match i.issue:
        case "multiple matching refs":
            why = "Multiple references matched; picking the first one"
        case "no matching refs":
            why = "No reference matched"
        case "single sample":
            why = "Only a single sample observed"

    return _comparison_header(i.grouped_by, Variant(), styling) + styling.collapse_cell(
        Cell(
            Span(" "),
            Span(f"({why})", "warning"),
        )
    )
