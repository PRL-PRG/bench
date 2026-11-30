"""Building blocks shared by the view-based compute functions: what was
measured, the per-variant run counters, and samples reduced to `Stat`s."""

from __future__ import annotations

import dataclasses

from bench.core.stats.base import Counts, MetricKey, Stat, StatType
from bench.model.benchmark import BenchmarkId, format_variant_pairs
from bench.model.views import ExecutionView, ReportView, SampleVector, SampleView


def metric_key(s: SampleView) -> MetricKey:
    return MetricKey(s.sample.metric, s.sample.unit, s.sample.direction)


def stat_type(s: SampleView) -> StatType:
    is_process = s.ref.iteration is None
    return "process" if is_process else "iteration"


def is_outlier(s: SampleView) -> bool:
    return s.sample.extra.get("outlier", False)


def is_warmup(ex: ExecutionView) -> bool:
    """Flagged as warmup itself, or every one of its iterations is."""
    if ex.stats.get("warmup", False):
        return True
    return bool(ex.iterations) and all(
        it.stats.get("warmup", False) for it in ex.iterations
    )


def to_stats(samples: SampleVector) -> list[Stat]:
    """One `Stat` per (benchmark variant, metric, source) among `samples`."""
    groups = samples.group_by(lambda s: (s.benchmark_id, metric_key(s), stat_type(s)))

    return [
        Stat(
            id=id,
            metric_key=mk,
            type=typ,
            values=[s.sample.value for s in grp],
            outliers=sum(1 for s in grp if is_outlier(s)),
        )
        for (id, mk, typ), grp in groups.items()
    ]


def measured(view: ReportView) -> ReportView:
    """`view` without failed or warmup executions, and without warmup samples."""
    executions = [
        ex
        for ex in view.executions
        if not ex.execution.is_failure() and not is_warmup(ex)
    ]
    return dataclasses.replace(view, executions=executions).filter(
        lambda s: not s.sample.extra.get("warmup", False)
    )


def per_benchmark_counts(view: ReportView) -> dict[BenchmarkId, Counts]:
    """Run counters per benchmark variant. Every execution is a run; failed and
    warmup ones are additionally counted as such (a failure is never a warmup)."""
    grouped: dict[BenchmarkId, list[ExecutionView]] = {}

    for ex in view.executions:
        e = ex.execution
        id = BenchmarkId(
            e.suite,
            e.benchmark,
            e.variant,
            e.variant_label or format_variant_pairs(e.variant),
        )
        grouped.setdefault(id, []).append(ex)

    return {
        k: Counts(
            runs=len(exs),
            failures=sum(1 for e in exs if e.execution.is_failure()),
            warmups=sum(
                1 for e in exs if not e.execution.is_failure() and is_warmup(e)
            ),
        )
        for k, exs in grouped.items()
    }
