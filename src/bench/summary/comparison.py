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
    indented,
    join_blocks,
    num,
)
from bench.core.stats import (
    Statistics,
)
from bench.core.stats.alt.comparison import (
    ComparisonEntry2,
    ComparisonGroup,
    ComparisonGroupingKey,
    ComparisonStats2,
    compute_comparison,
)
from bench.model.benchmark import Variant, format_variant_pairs
from bench.model.results import Direction, Report
from bench.model.views import SampleVector
from bench.summary.base import Summary

type Orientation = Literal["better_than_ref", "worse_than_ref", "flip"]
"""How to orient the values
- better_than_ref -> for speedups
- worse_than_ref -> for slowdowns
- flip -> always flips the value in a way that it is bigger than 1"""


class ComparisonSummary2:
    # TODO: Replace both summaries with this
    def __init__(
        self,
        metrics: Sequence[str] | None = None,
        *,
        compare_axes: Sequence[str],
        grouping_axes: Sequence[str] = (),
        group_by_suite: bool = True,
        group_by_benchmark: bool = True,
        aggregate_function: Callable[[SampleVector], float] = lambda sw: (
            statistics.mean(sw.values())
        ),
        ref: Sequence[str] | None = None,
        round: int | None = 2,
        orientation: Orientation = "flip",
    ):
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
        return format_comparison2(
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


class ComparisonSummary(Summary):
    """Rank the variants within each benchmark, best first. With `axis`, fold the
    other (residual) variants within each benchmark and compare the values of that
    axis instead (e.g. `ComparisonSummary(axis="vm")`). Several axis names are one composite
    axis, whose values are their combinations (e.g. `axis=["version", "mode"]`).
    `ref` pins one value as baseline."""

    def __init__(
        self,
        *,
        axis: str | Sequence[str] | None = None,
        ref: str | None = None,
    ) -> None:
        super().__init__()
        self.axis = axis
        self.ref = ref

    def __call__(self, stats: Statistics) -> Group:
        ...
        # return format_comparison(compute_ranking(stats, axis=self.axis, ref=self.ref))


class GeomeanComparisonSummary(Summary):
    """Rank the values of a matrix `axis` by the geometric mean over benchmarks.
    Several axis names are one composite axis, whose values are their
    combinations (e.g. `axis=["version", "mode"]`). `ref` pins one value as the
    baseline instead of the best performer."""

    def __init__(
        self,
        *,
        axis: str | Sequence[str],
        ref: str | None = None,
    ) -> None:
        super().__init__()
        self.axis = axis
        self.ref = ref

    def __call__(self, stats: Statistics) -> Group:
        ...
        # return format_comparison(compute_by_axis(stats, axis=self.axis, ref=self.ref))


# def format_comparison(model: ComparisonStats, styling: Styling = Styling.RICH) -> Group:
#     """Both rankings: the variants within a benchmark, and the values of an axis."""
#     return join_blocks(
#         [
#             *(_issue_line(i, styling) for i in model.issues),
#             *(_comparison_block(b, styling) for b in model.blocks),
#         ]
#     )
#


def format_comparison2(
    model: ComparisonStats2,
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
            for b in model.blocks
            if isinstance(b, ComparisonGroup)
        ],
    )


#
# def _issue_line(issue: AxisIssue, styling: Styling) -> str:
#     name = _axis_name(issue.axes)
#     match issue.reason:
#         case "absent":
#             why = f"axis {name!r} not present in any benchmark"
#         case "incomplete":
#             missing = ", ".join(map(repr, issue.missing))
#             why = f"axis {name!r} incomplete: {missing} not present"
#         case "never_combined":
#             why = f"axis {name!r} never combined in one benchmark"
#         case "bad_ref":
#             why = (
#                 f"reference axis {issue.ref!r} is not a value of axis {name!r}"
#                 " - using the best performer"
#             )
#
#     return styling.collapse_cell(
#         Cell(
#             Span(f"Comparison - {name}", "label"),
#             Span(" "),
#             Span(f"({why})", "warning"),
#         )
#     )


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

    comparison = Group(
        *(
            styling.collapse_cell(
                _comparison_value_cell(
                    entry,
                    group.grouped_by.metric_direction,
                    round=round,
                    orientation=orientation,
                )
            )
            for entry in group.entries
        )
    )

    return Group(header, subject, indented(comparison))


def _comparison_header(
    key: ComparisonGroupingKey, reference: Variant, styling: Styling
) -> str:
    title = [
        Span("Comparison - ", "label"),
    ]

    title.append(Span(", ".join(k for k, _ in reference), "label"))

    if key.suite is not None:
        title.append(Span(" - ", "label"))
        if key.benchmark is not None:
            title.append(Span(f"{key.suite}/{key.benchmark}", "label"))
        else:
            title.append(Span(f"{key.suite}", "label"))

    if key.axes:
        if key.suite is not None or key.benchmark is not None:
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
    entry: ComparisonEntry2,
    direction: Direction,
    *,
    round: int | None,
    orientation: Orientation,
) -> Cell:
    id = _format_axes(entry.target)

    # TODO: Counts, to its own cell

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
