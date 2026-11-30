"""The `<reference> was N× better than <target>` comparisons across the values
of chosen variant axes."""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from bench.core.stats.base import Counts, measured, per_benchmark_counts
from bench.model.benchmark import Variant
from bench.model.results import Direction, Report
from bench.model.views import SampleVector, SampleView, report_view


@dataclass(frozen=True, slots=True)
class ComparisonValue:
    """Always value / reference, unless reciprocal"""

    number: float
    sigma: float

    def __truediv__(self, other: ComparisonValue) -> ComparisonValue:
        if _undefined_value(self) or _undefined_value(other):
            return ComparisonValue(1.0, 0.0)

        q = self.number / other.number
        rel_sq = (self.sigma / self.number) ** 2 + (other.sigma / other.number) ** 2
        return ComparisonValue(q, abs(q) * math.sqrt(rel_sq))

    def reciprocal(self) -> ComparisonValue:
        if _undefined_value(self):
            return ComparisonValue(1.0, 0.0)
        return ComparisonValue(1 / self.number, self.sigma / self.number**2)

    @staticmethod
    def geomean(values: Sequence[ComparisonValue]) -> ComparisonValue:
        if not values:
            return ComparisonValue(1.0, 0.0)

        g = statistics.geometric_mean(v.number for v in values)
        rel = math.sqrt(sum((v.sigma / v.number) ** 2 for v in values)) / len(values)
        return ComparisonValue(g, g * rel)


def _undefined_value(value: ComparisonValue) -> bool:
    return value.number == 0 or math.isnan(value.number)


@dataclass(frozen=True, slots=True)
class ComparisonGroupingKey:
    "The key for both the grouping and the comparison"

    benchmark: str | None
    suite: str | None
    axes: Variant
    metric: str
    metric_direction: Direction


@dataclass(frozen=True, slots=True)
class ComparisonEntry:
    "One ratio, keyed by the compare_axes"

    target: Variant
    value: ComparisonValue
    counts: Counts


@dataclass(frozen=True, slots=True)
class ComparisonGroup:
    "One group of in between each other compared stats"

    grouped_by: ComparisonGroupingKey
    reference: Variant
    entries: list[ComparisonEntry]


@dataclass(frozen=True, slots=True)
class ComparisonIssue:
    grouped_by: ComparisonGroupingKey
    issue: Literal["single sample", "multiple matching refs", "no matching refs"]


@dataclass(frozen=True, slots=True)
class ComparisonStats:
    blocks: Sequence[ComparisonGroup | ComparisonIssue]


def _varaint_extract_axes(
    variant: Variant, is_extracted: Callable[[str], bool]
) -> Variant:
    return Variant.of({k: v for k, v in variant if is_extracted(k)})


@dataclass(frozen=True, slots=True)
class _Cell:
    value: ComparisonValue
    counts: Counts


def _best_performer(
    cells: Mapping[Variant, Mapping[ComparisonGroupingKey, _Cell]],
    direction: Direction,
) -> Variant | None:
    """The comparison key that performs best on the cells it shares with the
    best-covered key, or None when nothing can be ranked."""
    if direction == "uncomparable" or not cells:
        return None

    # Scoring every key against one common pivot keeps the scores comparable;
    # the best-covered pivot pairs with the most cells.
    pivot_key = max(cells, key=lambda k: len(cells[k]))
    pivot = cells[pivot_key]

    scores: dict[Variant, float] = {pivot_key: 1.0}
    for key, folds in cells.items():
        if key == pivot_key:
            continue
        ratios = [
            cell.value / pivot[fold].value
            for fold, cell in folds.items()
            if fold in pivot
        ]
        # A key sharing no cell with the pivot cannot be ranked; geomean([])
        # would read as a neutral 1.0
        if ratios:
            scores[key] = ComparisonValue.geomean(ratios).number

    pick = min if direction == "lower better" else max
    return pick(scores, key=scores.__getitem__)


# TODO: Maybe pick if iterations should be collected or aggregated
def compute_comparison(
    report: Report,
    metrics: Sequence[str] | None = None,
    *,
    compare_axes: Sequence[str] | None = None,
    grouping_axes: Sequence[str] = (),
    group_by_suite: bool = True,
    group_by_benchmark: bool = True,
    aggregate_function: Callable[[SampleVector], float] = lambda sw: statistics.mean(
        sw.values()
    ),
    ref: Sequence[str] | None = None,
) -> ComparisonStats:
    """Group samples, aggregate them over specified axes and compare them to a reference.

    This function works on three sets of axes, where axis is benchmark, suite, or a dimension
    of Variant:
    - grouping axes - A sample in one group (set of values for these axes) will not be compared
    with a sample in another group
    (e.g. `language` to not compare implementations across different languages).
    - compare axes - The axis along which the comparison will be done
    (e.g. `version` for comparison of the speed
    of individual versions).
    - folded axes - The axes that are neither grouping nor compare, that are going to be aggregated into a single
    sample point
    (e.g. `input_size` for aggregating over a single benchmark with different input sizes).

    First samples are grouped by the grouping axes, never interacting between groups. Withing each group, the samples
    are separated by the compare axes (this makes units of compilation), and then by the fold axes - this separates the
    samples into cell. Withing each cell, the values are aggregated via `aggregate_function`, then compared with the
    reference and lastly the comparisons are aggregated vie geometric mean.

    For example, taking only one group looking like:
    | fold axes (input_size) \\ compare_axes (version) | v1      | v2      |
    |--------------------------------------------------|---------|---------|
    | 10                                               | samples | samples |
    | 20                                               | samples | samples |

    In pseudo-Python code, the result with `v2` being the reference is computed as
    (`agg` is shorthand for the `aggregate_function`):
    ```python
    r1 = agg(samples[input_size=10,version=v1]) / agg(samples[input_size=10,version=v2])
    r2 = agg(samples[input_size=20,version=v1]) / agg(samples[input_size=20,version=v2])
    geomean([r1, r2])
    ```

    Within each group by the folded axes, the samples are aggregated with the
    `aggreate_function`, then compared with the same values in the reference, and then

    Implicitly samples are group by metric so that samples of different metrics are never compared across each
    other. Samples across benchmarks and suites can be either be grouped or aggregated, never compared.

    `compare_axes` - Do a comparison across these variant axes. If `None`, every variant axis
    that is not a grouping axis is compared (no folded variant axes).

    `grouping_axes` - Samples with different values in these axes will not be compared across each
    other.

    `group_by_suite` - If true, also group by suite.

    `group_by_benchmark` - If true, also group by benchmark (implies `group_by_suite`).

    `aggregate_function` - How to aggregate multiple samples withing one cell.

    `ref` - How to select a reference, length needs to be same with `compare_axes`
    (e.g. `compute_comparison(..., compare_axes=["VM", "JIT"], ref=["cpython", "off"])` makes cpython with JIT
    turned off the baseline). Requires explicit `compare_axes`. If `None`, the best performet is selected as
    reference.
    """
    view = report_view(report)
    cnt = per_benchmark_counts(view)

    samples = measured(view).get_samples()
    if metrics is not None:
        samples = samples.filter(lambda s: s.sample.metric in metrics)

    if compare_axes is None:
        if ref is not None:
            raise ValueError("ref requires explicit compare_axes")

        def is_compared(ax: str) -> bool:
            return ax not in grouping_axes

    else:
        if any(ax in grouping_axes for ax in compare_axes):
            raise ValueError("grouping_axes and compare_axes need to be disjoint")

        def is_compared(ax: str) -> bool:
            return ax in compare_axes

    def is_grouped(ax: str) -> bool:
        return ax in grouping_axes

    def is_folded(ax: str) -> bool:
        return not is_compared(ax) and not is_grouped(ax)

    def make_grouping_key(sample: SampleView) -> ComparisonGroupingKey:
        v = _varaint_extract_axes(sample.benchmark_id.variant, is_grouped)

        return ComparisonGroupingKey(
            benchmark=sample.benchmark_id.benchmark if group_by_benchmark else None,
            suite=sample.benchmark_id.suite
            if group_by_suite or group_by_benchmark
            else None,
            axes=v,
            metric=sample.sample.metric,
            metric_direction=sample.sample.direction,
        )

    def make_comparison_key(sample: SampleView) -> Variant:
        return _varaint_extract_axes(sample.benchmark_id.variant, is_compared)

    def make_folded_key(sample: SampleView) -> ComparisonGroupingKey:
        v = _varaint_extract_axes(sample.benchmark_id.variant, is_folded)

        return ComparisonGroupingKey(
            benchmark=sample.benchmark_id.benchmark,
            suite=sample.benchmark_id.suite,
            axes=v,
            metric=sample.sample.metric,
            metric_direction=sample.sample.direction,
        )

    def do_fold_values(values: SampleVector) -> _Cell:
        value = ComparisonValue(
            aggregate_function(values),
            statistics.stdev(values.values()) if len(values) >= 2 else 0,
        )

        counts = Counts()
        for key in values.group_by(lambda s: s.benchmark_id):
            counts += cnt[key]

        return _Cell(value, counts)

    if ref is not None and compare_axes is not None and len(ref) != len(compare_axes):
        raise ValueError(
            "The reference length does not correspond to length of compare axes"
        )

    if ref is not None and compare_axes is not None:
        ref_dict = {k: v for k, v in zip(compare_axes, ref)}
    else:
        ref_dict = None

    blocks = list[ComparisonGroup | ComparisonIssue]()

    # One group in which comparisons will be done
    for group_key, group_samples in samples.group_by(make_grouping_key).items():
        # compare_axes -> fold_axes -> aggregated samples
        cells = {
            comp_key: {
                fold_key: do_fold_values(fold_values)
                for fold_key, fold_values in comp_values.group_by(
                    make_folded_key
                ).items()
            }
            for comp_key, comp_values in group_samples.group_by(
                make_comparison_key
            ).items()
        }

        if len(cells) <= 1:
            blocks.append(ComparisonIssue(group_key, "single sample"))
            continue

        ref_key = None

        # Try to find ref in comparison_groups
        if ref_dict is not None:
            found_refs = [
                variant
                for variant in cells
                if all(
                    ax not in ref_dict or ref_dict[ax] == ax_v for ax, ax_v in variant
                )
            ]
            if len(found_refs) > 1:
                blocks.append(ComparisonIssue(group_key, "multiple matching refs"))

            if found_refs:
                ref_key = found_refs[0]
            else:
                blocks.append(ComparisonIssue(group_key, "no matching refs"))

        if ref_key is None:
            # A group lacking `ref` falls back to its best performer, like with no
            # `ref`; to its first item when nothing can be ranked.
            # Not `or`: an empty Variant is falsy but a valid key
            ref_key = _best_performer(cells, group_key.metric_direction)
            if ref_key is None:
                ref_key = next(iter(cells.keys()))

        ref_values = {k: v.value for k, v in cells.pop(ref_key).items()}

        # Fold over the fold values
        entries = list[ComparisonEntry]()
        for comp_key, folds in cells.items():
            compared = list[ComparisonValue]()
            sum_counts = Counts()

            for fold_key, fold_value in folds.items():
                if fold_key in ref_values:
                    compared.append(fold_value.value / ref_values[fold_key])
                    sum_counts += fold_value.counts

            if compared:
                entries.append(
                    ComparisonEntry(
                        comp_key,
                        ComparisonValue.geomean(compared),
                        sum_counts,
                    )
                )

        blocks.append(
            ComparisonGroup(
                grouped_by=group_key,
                reference=ref_key,
                entries=entries,
            )
        )

    return ComparisonStats(blocks)
