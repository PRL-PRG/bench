from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from bench.core.stats.alt.base import (
    measured,
    metric_key,
    per_benchmark_counts,
    to_stats,
)
from bench.core.stats.base import (
    BenchKey,
    Counts,
    Delta,
    MetricKey,
    Stat,
    bench_key,
    geomean_ratio,
    ratio,
)
from bench.core.stats.comparison import (
    AxisIssue,
    ComparisonBlock,
    ComparisonEntry,
    ComparisonStats,
    _axes_of,  # pyright: ignore[reportPrivateUsage]
    _axis_key,  # pyright: ignore[reportPrivateUsage]
    _axis_label,  # pyright: ignore[reportPrivateUsage]
    _ref_key,  # pyright: ignore[reportPrivateUsage]
)
from bench.model.benchmark import BenchmarkId, Variant
from bench.model.results import Direction, Report
from bench.model.views import SampleVector, SampleView, report_view

type ComparisonIssue = Literal[""]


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
class ComparisonEntry2:
    value: ComparisonValue
    target: Variant
    counts: Counts | None = None


@dataclass(frozen=True, slots=True)
class ComparisonGroup:
    grouped_by: ComparisonGroupingKey
    reference: Variant
    entries: list[ComparisonEntry2]


@dataclass(frozen=True, slots=True)
class ComparisonStats2:
    blocks: Sequence[ComparisonGroup | ComparisonIssue] = field(
        default_factory=list[ComparisonGroup | ComparisonIssue]
    )


def _varaint_extract_axes(variant: Variant, axes: Sequence[str]) -> Variant:
    return Variant.of({k: v for k, v in variant if k in axes})


# TODO: Maybe pick if iterations should be collected or aggregated
def compute_comparison(
    report: Report,
    metrics: Sequence[str] | None = None,
    *,
    compare_axes: Sequence[str],
    grouping_axes: Sequence[str] = (),
    group_by_suite: bool = True,
    group_by_benchmark: bool = True,
    aggregate_function: Callable[[SampleVector], float] = lambda sw: statistics.mean(
        sw.values()
    ),
    ref: Sequence[str] | None = None,
) -> ComparisonStats2:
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

    `compare_axes` - Do a comparison across these variant axes.

    `grouping_axes` - Samples with different values in these axes will not be compared across each
    other.

    `group_by_suite` - If false, samples across suites will be aggregated.

    `group_by_benchmark` - If false, samples across benchmarks will be aggregated (implies `group_by_suite`).

    `aggregate_function` - How to aggregate multiple samples withing one cell.

    `ref` - How to select a reference, length needs to be same with `compare_axes`
    (e.g. `compute_comparison(..., compare_axes=["VM", "JIT"], ref=["cpython", "off"])` makes cpython with JIT
    turned off the baseline). If `None`, the best performet is selected as reference.
    """
    view = report_view(report)

    # TODO: Counts
    samples = measured(view).get_samples()
    if metrics is not None:
        samples = samples.filter(lambda s: s.sample.metric in metrics)

    if any(ax in grouping_axes for ax in compare_axes):
        raise ValueError("grouping_axes and compare_axes need to be disjoint")

    def make_grouping_key(sample: SampleView) -> ComparisonGroupingKey:
        v = _varaint_extract_axes(sample.benchmark_id.variant, grouping_axes)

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
        return _varaint_extract_axes(sample.benchmark_id.variant, compare_axes)

    def make_folded_key(sample: SampleView) -> ComparisonGroupingKey:
        v = Variant.of(
            {
                k: v
                for k, v in sample.benchmark_id.variant
                if k not in compare_axes and k not in grouping_axes
            }
        )

        return ComparisonGroupingKey(
            benchmark=sample.benchmark_id.benchmark,
            suite=sample.benchmark_id.suite,
            axes=v,
            metric=sample.sample.metric,
            metric_direction=sample.sample.direction,
        )

    if ref is not None and len(ref) != len(compare_axes):
        raise ValueError(
            "The reference length does not correspond to length of compare axes"
        )

    if ref is not None:
        ref_dict = {k: v for k, v in zip(compare_axes, ref)}
    else:
        ref_dict = None

    blocks = list[ComparisonGroup]()

    # One group in which comparisons will be done
    for group_key, group_samples in samples.group_by(make_grouping_key).items():
        # compare_axes -> fold_axes -> aggregated samples
        cells = {
            comp_key: {
                fold_key: ComparisonValue(
                    aggregate_function(fold_values),
                    statistics.stdev(fold_values.values())
                    if len(fold_values) < 2
                    else 0,
                )
                for fold_key, fold_values in comp_values.group_by(
                    make_folded_key
                ).items()
            }
            for comp_key, comp_values in group_samples.group_by(
                make_comparison_key
            ).items()
        }

        if len(cells) <= 1:
            # TODO: Notice about a one-sample group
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
                ...  # TODO: Raise warning

            if found_refs:
                ref_key = found_refs[0]
            else:
                ...  # TODO: Raise warning

        if ref_key is None:
            # A group lacking `ref` falls back to its first item, like with no `ref`.
            # TODO: Fall back to the best performer
            ref_key = next(iter(cells.keys()))

        ref_values = cells.pop(ref_key)

        # Fold over the fold values
        entries = list[ComparisonEntry2]()
        for comp_key, folds in cells.items():
            compared = [
                fold_value / ref_values[fold_key]
                for fold_key, fold_value in folds.items()
                if fold_key in ref_values
            ]

            entries.append(
                ComparisonEntry2(ComparisonValue.geomean(compared), comp_key)
            )

        blocks.append(
            ComparisonGroup(
                grouped_by=group_key,
                reference=ref_key,
                entries=entries,
            )
        )

    return ComparisonStats2(blocks)


def compute_ranking(
    report: Report,
    *,
    axis: str | Sequence[str] | None = None,
    ref: str | None = None,
) -> ComparisonStats:
    """Per benchmark: rank the variants best-first. With `axis`, instead fold the
    other (residual) variants by geomean and compare the values of that axis.
    Several axis names make one composite axis, and `ref` names one of its values."""
    view = report_view(report)
    samples = measured(view).get_samples()

    if axis is not None:
        return _axis_comparison(
            samples,
            _axes_of(axis),
            key=lambda s: (s.benchmark_id.suite, s.benchmark_id.benchmark),
            scope=bench_key,
            ref=ref,
        )

    cnt = per_benchmark_counts(view)
    blocks: list[ComparisonBlock] = []
    by_bench = samples.group_by(lambda s: bench_key(s.benchmark_id))
    for bench, bench_samples in by_bench.items():
        for mk, metric_samples in bench_samples.group_by(metric_key).items():
            if mk.direction == "uncomparable":
                continue

            lower_better = mk.direction == "lower better"
            ranked = sorted(
                to_stats(metric_samples),
                key=lambda s: s.median,
                reverse=not lower_better,
            )
            if len(ranked) < 2:
                continue

            best, rest = ranked[0], ranked[1:]
            entries = [
                ComparisonEntry(Delta.of(*r), s.id.variant_label, cnt[s.id])
                for s in rest
                # best relative to s -> reads "better"
                if (r := ratio(s, best)) is not None
            ]
            if entries:
                blocks.append(
                    ComparisonBlock(
                        scope=bench,
                        axes=(),
                        metric=mk.metric,
                        subject=best.id.variant_label,
                        entries=entries,
                    )
                )
    return ComparisonStats(blocks)


def compute_by_axis(
    report: Report,
    *,
    axis: str | Sequence[str],
    ref: str | None = None,
) -> ComparisonStats:
    """Per suite: rank the values of `axis` by the geomean over its benchmarks.
    Several axis names make one composite axis; `ref` names one of its values."""
    return _axis_comparison(
        measured(report_view(report)).get_samples(),
        _axes_of(axis),
        key=lambda s: s.benchmark_id.suite,
        scope=lambda id: id.suite,
        ref=ref,
    )


def _axis_comparison(
    samples: SampleVector,
    axes: tuple[str, ...],
    *,
    key: Callable[[SampleView], Hashable],
    scope: Callable[[BenchmarkId], BenchKey | str],
    ref: str | None,
) -> ComparisonStats:
    """Group the samples that sit on `axes` by `key` and metric, then compare
    the axis values within each group."""
    axial = samples.filter(lambda s: _axis_key(s.benchmark_id, axes) is not None)
    if not axial:
        return ComparisonStats(
            issues=[_axis_missing(axes, (s.benchmark_id for s in samples))]
        )

    issues: list[AxisIssue] = []
    ref_key = _ref_key(ref, axes) if ref is not None else None
    # A `ref` no group can match is a typo; a group merely lacking it falls back to
    # its own best performer.
    if ref is not None and all(
        _axis_key(s.benchmark_id, axes) != ref_key for s in axial
    ):
        issues.append(AxisIssue(axes, "bad_ref", ref=ref))

    blocks: list[ComparisonBlock] = []
    for (_, mk), grp in axial.group_by(lambda s: (key(s), metric_key(s))).items():
        block = _axis_block(
            to_stats(grp), mk, axes, scope=scope(grp[0].benchmark_id), ref=ref_key
        )
        if block is not None:
            blocks.append(block)
    return ComparisonStats(blocks, issues)


def _axis_missing(axes: tuple[str, ...], ids: Iterable[BenchmarkId]) -> AxisIssue:
    present = {dim for id in ids for dim, _ in id.variant}
    absent = tuple(a for a in axes if a not in present)
    if not absent:
        return AxisIssue(axes, "never_combined")
    if len(absent) == len(axes):
        return AxisIssue(axes, "absent", absent)
    return AxisIssue(axes, "incomplete", absent)


def _axis_block(
    stats: list[Stat],
    mk: MetricKey,
    axes: tuple[str, ...],
    *,
    scope: BenchKey | str,
    ref: Variant | None,
) -> ComparisonBlock | None:
    """Compare the axis values of `stats` (one metric) against a reference value:
    pair the cells sharing benchmark and residual variant, fold the pair ratios by
    geomean. None when fewer than two axis values line up."""
    # axis value -> {(benchmark, residual variant): Stat}
    cells: dict[Variant, dict[tuple[str, Variant], Stat]] = {}
    for s in stats:
        value = _axis_key(s.id, axes)
        assert value is not None
        cells.setdefault(value, {})[(s.id.benchmark, s.id.residual(axes))] = s
    if len(cells) < 2:
        return None

    if ref is None or ref not in cells:
        score = {
            v: statistics.geometric_mean(st.median for st in m.values())
            for v, m in cells.items()
        }
        pick = min if mk.direction == "lower better" else max
        ref = pick(score, key=lambda v: score[v])
    ref_cells = cells[ref]

    scored: list[tuple[float, ComparisonEntry]] = []
    for value, m in cells.items():
        if value == ref:
            continue
        pairs = [
            r
            for cell, st in m.items()
            if cell in ref_cells and (r := ratio(st, ref_cells[cell]))
        ]
        if pairs:
            geo, sigma = geomean_ratio(pairs)
            scored.append(
                (geo, ComparisonEntry(Delta.of(geo, sigma), _axis_label(value)))
            )
    if not scored:
        return None

    scored.sort(key=lambda e: e[0])  # closest to the reference first
    return ComparisonBlock(
        scope=scope,
        axes=axes,
        metric=mk.metric,
        subject=_axis_label(ref),
        entries=[e for _, e in scored],
    )
