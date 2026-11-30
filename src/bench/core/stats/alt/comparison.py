from __future__ import annotations

import statistics
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field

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
from bench.model.results import Report
from bench.model.views import SampleVector, SampleView, report_view


@dataclass(frozen=True, slots=True)
class ComparisonKey:
    "The key for both the grouping and the comparison"

    benchmark: str | None
    suite: str | None
    axes: Variant
    metric: str


@dataclass(frozen=True, slots=True)
class ComparisonEntry2:
    """One `N× better than <target>` line. `counts` is omitted where a folded
    geomean makes per-variant run counts meaningless."""

    delta: Delta
    target: ComparisonKey
    counts: Counts | None = None


@dataclass(frozen=True, slots=True)
class ComparisonBlock2:
    """`subject` compared against every entry, over one metric. `scope` is the
    benchmark the ranking is within, or the suite an axis was folded over;
    `axes` is empty for a plain within-benchmark ranking."""

    key: ComparisonKey
    subject: ComparisonKey
    entries: list[ComparisonEntry2]


@dataclass(frozen=True, slots=True)
class ComparisonStats2:
    blocks: list[ComparisonBlock2] = field(default_factory=list[ComparisonBlock2])
    issues: list[AxisIssue] = field(default_factory=list[AxisIssue])


def _varaint_extract_axes(variant: Variant, axes: Sequence[str]) -> Variant:
    return Variant.of({k: v for k, v in variant if k in axes})


def compute_comparison(
    report: Report,
    *,
    compare_axes: Sequence[str],
    grouping_axes: Sequence[str] = (),
    group_by_suite: bool = True,
    group_by_benchmark: bool = True,
    aggregate_function: Callable[[Iterable[float]], float] = statistics.geometric_mean,
    ref: Sequence[str] | None = None,
) -> ComparisonStats2:
    """Group individual samples, inside of each group select axes across which to compare
    (multiples samples matching the same compare_axes will be aggregated), and then select a
    reference to compare the others to.
    Also implicitly groups by metric - samples from different metrics will never be compared accross
    each other, as well as samples from different benchmarks and/or suites.

    `compare_axes` - Do a comparison across these variant axes (e.g. `version` for comparison of the
    speed of individual versions).

    `grouping_axes` - Samples with different values in these axes will not be compared across each
    other (e.g. `language` to not compare implementations across different languages).

    `group_by_suite` - If false, samples across suites will be aggregated.

    `group_by_benchmark` - If false, samples across benchmarks will be aggregated (implies `group_by_suite`).

    `aggregate_function` - How to multiple samples mathcing the same compare_axes.

    `ref` - How to select a reference, lenght needs to be same with `compare_axes`
    (e.g. `compute_comparison(..., compare_axes=["VM", "JIT"], ref=["cpython", "off"])` makes the cpython
    with JIT turned off as a baseline).
    If `None`, the first item is selected as reference.
    """
    view = report_view(report)

    # TODO: Counts
    samples = measured(view).get_samples()

    def make_grouping_key(sample: SampleView) -> ComparisonKey:
        v = _varaint_extract_axes(sample.benchmark_id.variant, grouping_axes)

        return ComparisonKey(
            benchmark=sample.benchmark_id.benchmark if group_by_benchmark else None,
            suite=sample.benchmark_id.suite
            if group_by_suite or group_by_benchmark
            else None,
            axes=v,
            metric=sample.sample.metric,
        )

    def make_comparison_key(sample: SampleView) -> ComparisonKey:
        v = _varaint_extract_axes(sample.benchmark_id.variant, compare_axes)

        return ComparisonKey(
            # Never compare across benchmark & suite
            benchmark=None,
            suite=None,
            axes=v,
            metric=sample.sample.metric,
        )

    if ref is not None and len(ref) != len(compare_axes):
        raise ValueError(
            "The reference length does not correspond to length of compare axes"
        )

    if ref is not None:
        ref_dict = {k: v for k, v in zip(compare_axes, ref)}
    else:
        ref_dict = None

    blocks = list[ComparisonBlock2]()
    issues = list[AxisIssue]()

    # One group in which comparisons will be done
    for key, group_samples in samples.group_by(make_grouping_key).items():
        # Groups that will be compared against each other
        comparison_groups = {
            comp_key: aggregate_function(values.values())
            for comp_key, values in group_samples.group_by(make_comparison_key).items()
        }

        if len(comparison_groups) <= 1:
            # TODO: Notice about a one-sample group?
            continue

        ref_key = None

        # Try to find ref in comparison_groups
        if ref_dict is not None:
            found_refs = [
                k
                for k in comparison_groups
                if all(
                    ax not in ref_dict or ref_dict[ax] == ax_v for ax, ax_v in k.axes
                )
            ]
            if len(found_refs) > 1:
                ...  # TODO: Raise warning

            if found_refs:
                ref_key = found_refs[0]

        if ref_key is None:
            # A group lacking `ref` falls back to its first item, like with no `ref`.
            ref_key = next(iter(comparison_groups.keys()))

        ref_value = comparison_groups.pop(ref_key)

        comparison_deltas = [
            ComparisonEntry2(Delta.of(v / ref_value, 0), k)
            for k, v in comparison_groups.items()
        ]
        blocks.append(
            ComparisonBlock2(key=key, subject=ref_key, entries=comparison_deltas)
        )

    return ComparisonStats2(blocks, issues)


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
