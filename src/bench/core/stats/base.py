"""Shared models and building blocks of the analysis layer: which samples were
measured, the per-variant run counters, and samples reduced to `Stat`s."""

from __future__ import annotations

import dataclasses
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cached_property

from bench.model.benchmark import BenchmarkId, Variant, format_variant_pairs
from bench.model.results import Report
from bench.model.views import ExecutionView, ReportView, SampleVector, SampleView

# ---------------------------------------------------------------------------
# Stat
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Stat:
    values: list[float]

    @cached_property
    def n(self) -> int:
        return len(self.values)

    @cached_property
    def mean(self) -> float:
        return statistics.mean(self.values)

    @cached_property
    def stdev(self) -> float:
        """0.0 for a single sample, which has no spread."""
        return statistics.stdev(self.values) if self.n >= 2 else 0.0

    @cached_property
    def min(self) -> float:
        return min(self.values)

    @cached_property
    def max(self) -> float:
        return max(self.values)


@dataclass(frozen=True)
class Counts:
    """How many runs a variant contributed."""

    runs: int = 0
    iterations: int = 0
    failures: int = 0
    warmups: int = 0
    outliers: int = 0

    def __add__(self, other: Counts) -> Counts:
        return Counts(
            runs=self.runs + other.runs,
            iterations=self.iterations + other.iterations,
            failures=self.failures + other.failures,
            warmups=self.warmups + other.warmups,
            outliers=self.outliers + other.outliers,
        )


# ---------------------------------------------------------------------------
# Common filters
# ---------------------------------------------------------------------------


def is_outlier(s: SampleView) -> bool:
    return s.sample.extra.get("outlier", False)


def is_warmup(ex: ExecutionView) -> bool:
    """Flagged as warmup itself, or every one of its iterations is."""
    if ex.stats.get("warmup", False):
        return True
    return bool(ex.iterations) and all(
        it.stats.get("warmup", False) for it in ex.iterations
    )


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


# ---------------------------------------------------------------------------
# Views -> Stat
# ---------------------------------------------------------------------------


def to_stat(samples: SampleVector) -> Stat:
    return Stat(list(samples.values()))


def benchmark_counts(exs: Sequence[ExecutionView]) -> Counts:
    return Counts(
        runs=len(exs),
        iterations=sum(len(ex.iterations) for ex in exs),
        failures=sum(1 for e in exs if e.execution.is_failure()),
        warmups=sum(1 for e in exs if not e.execution.is_failure() and is_warmup(e)),
        outliers=sum(
            1
            for ex in exs
            if not ex.execution.is_failure()
            for s in ex
            if is_outlier(s)
        ),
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

    return {k: benchmark_counts(exs) for k, exs in grouped.items()}


# ---------------------------------------------------------------------------
# Scale
# ---------------------------------------------------------------------------


# TODO: Refactor
@dataclass(frozen=True, slots=True)
class Scale:
    """A display multiplier and the unit it converts to."""

    factor: float
    unit: str

    def __call__(self, value: float) -> float:
        return value * self.factor


def scale_unit(value: float, unit: str) -> Scale:
    """A human-friendly multiplier and unit string for `value`."""
    a = abs(value)
    if unit == "s":
        if 0 < a < 0.001:
            return Scale(1e6, "µs")
        if 0 < a < 1:
            return Scale(1e3, "ms")
    elif unit == "kB":
        if a >= 1024 * 1024:
            return Scale(1 / (1024 * 1024), "GB")
        if a >= 1024:
            return Scale(1 / 1024, "MB")
    elif unit == "B":
        if a >= 1024**3:
            return Scale(1 / 1024**3, "GB")
        if a >= 1024**2:
            return Scale(1 / 1024**2, "MB")
        if a >= 1024:
            return Scale(1 / 1024, "kB")
    return Scale(1.0, unit)


# ---------------------------------------------------------------------------
# Merge reports
# ---------------------------------------------------------------------------


def merge_reports(named: list[tuple[str, Report]], axis: str = "compare") -> Report:
    """Fold `(name, Report)` pairs into one Report, tagging every execution with
    an extra `axis` dimension set to the report's name, so comparing files is just
    comparing over that synthetic axis.

    The tag goes first, so the file reads as the outermost dimension."""
    merged = Report()
    for name, report in named:
        for execution in report.executions:
            variant = Variant(((axis, name),) + execution.variant.pairs)
            label = (
                f"{axis}={name}, {execution.variant_label}"
                if execution.variant_label
                else ""
            )
            merged.add(replace(execution, variant=variant, variant_label=label))
    return merged
