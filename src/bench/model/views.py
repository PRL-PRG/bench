"""Addressable read-only views into a Report, and patches that bake
annotations back into it."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from bench.model.results import (
    Annotation,
    Execution,
    Iteration,
    Report,
    Sample,
)

# ---------------------------------------------------------------------------
# Refs
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _ExecutionRef:
    execution: int


@dataclass(frozen=True, slots=True)
class _IterationRef:
    execution: int
    iteration: int


@dataclass(frozen=True, slots=True)
class _SampleRef:
    execution: int
    iteration: int | None
    "If `None`, it is a process sample"
    position: int
    "Index into `Iteration.samples` or `Execution.process_samples`"


# ---------------------------------------------------------------------------
# Patch
# ---------------------------------------------------------------------------


type _MutableAnnotation = dict[str, Any]


class Patch:
    """Annotations keyed by ref, applied to a Report by `bake`. Later writes
    to the same key win."""

    sample_extra: dict[_SampleRef, _MutableAnnotation]
    iteration_stats: dict[_IterationRef, _MutableAnnotation]
    execution_stats: dict[_ExecutionRef, _MutableAnnotation]
    report_stats: _MutableAnnotation

    def __init__(self) -> None:
        self.sample_extra = dict()
        self.iteration_stats = dict()
        self.execution_stats = dict()
        self.report_stats = dict()

    def add_sample_extra(self, ref: _SampleRef, key: str, value: Any) -> None:
        self.sample_extra.setdefault(ref, {})[key] = value

    def add_iteration_stat(self, ref: _IterationRef, key: str, value: Any) -> None:
        self.iteration_stats.setdefault(ref, {})[key] = value

    def add_execution_stat(self, ref: _ExecutionRef, key: str, value: Any) -> None:
        self.execution_stats.setdefault(ref, {})[key] = value

    def add_report_stat(self, key: str, value: Any) -> None:
        self.report_stats[key] = value


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReportView:
    "A view over the whole report"

    _patch: Patch
    _report: Report
    executions: Sequence[ExecutionView]
    stats: Annotation

    def add_report_stat(self, key: str, value: Any) -> None:
        self._patch.add_report_stat(key, value)

    def get(self) -> Report:
        return Report(
            [
                _apply_execution(self._patch, idx, ex)
                for idx, ex in enumerate(self._report.executions)
            ],
            self._report.fingerprint,
        )

    def get_iterations(self) -> Sequence[IterationView]:
        return [it for ex in self.executions for it in ex.iterations]

    def get_samples(self) -> Sequence[SampleView]:
        return [s for ex in self.executions for s in ex.get_samples()]

    def filter(self, pred: Callable[[SampleView], bool]) -> ReportView:
        return dataclasses.replace(
            self, executions=[ex.filter(pred) for ex in self.executions]
        )

    def group_by[K: Hashable](
        self, key: Callable[[SampleView], K]
    ) -> dict[K, ReportView]:
        keys = _sample_keys(_all_samples(self.executions), key)
        return {k: self.filter(_has_key(keys, k)) for k in _distinct(keys)}


@dataclass(frozen=True, slots=True)
class BenchmarkView:
    "A view over the executions of a single benchmark"

    _patch: Patch
    _executions_source: Sequence[Execution]
    executions: Sequence[ExecutionView]

    def get(self) -> Sequence[Execution]:
        return [
            _apply_execution(self._patch, idx, ex)
            for idx, ex in enumerate(self._executions_source)
        ]

    def get_iterations(self) -> Sequence[IterationView]:
        return [it for ex in self.executions for it in ex.iterations]

    def get_samples(self) -> Sequence[SampleView]:
        return [s for ex in self.executions for s in ex.get_samples()]

    def filter(self, pred: Callable[[SampleView], bool]) -> BenchmarkView:
        return dataclasses.replace(
            self, executions=[ex.filter(pred) for ex in self.executions]
        )

    def group_by[K: Hashable](
        self, key: Callable[[SampleView], K]
    ) -> dict[K, BenchmarkView]:
        keys = _sample_keys(_all_samples(self.executions), key)
        return {k: self.filter(_has_key(keys, k)) for k in _distinct(keys)}


@dataclass(frozen=True, slots=True)
class ExecutionView:
    "A view over a single execution"

    _patch: Patch
    _ref: _ExecutionRef
    iterations: Sequence[IterationView]
    process_samples: Sequence[SampleView]
    stats: Annotation

    def flatten_iterations(self) -> Sequence[SampleView]:
        return [sample for it in self.iterations for sample in it.samples]

    def add_execution_stat(self, key: str, value: Any) -> None:
        self._patch.add_execution_stat(self._ref, key, value)

    def get_samples(self) -> Sequence[SampleView]:
        return [s for it in self.iterations for s in it.samples]

    def filter(self, pred: Callable[[SampleView], bool]) -> ExecutionView:
        return dataclasses.replace(
            self,
            iterations=[it.filter(pred) for it in self.iterations],
            process_samples=[s for s in self.process_samples if pred(s)],
        )


@dataclass(frozen=True, slots=True)
class SingleExecutionView:
    "A standalone view over a single execution"

    _patch: Patch
    _execution: Execution
    _idx: int
    iterations: Sequence[IterationView]

    def get(self) -> Execution:
        return _apply_execution(self._patch, self._idx, self._execution)

    def get_samples(self) -> Sequence[SampleView]:
        return [s for it in self.iterations for s in it.samples]

    def filter(self, pred: Callable[[SampleView], bool]) -> SingleExecutionView:
        return dataclasses.replace(
            self, iterations=[it.filter(pred) for it in self.iterations]
        )

    def group_by[K: Hashable](
        self, key: Callable[[SampleView], K]
    ) -> dict[K, SingleExecutionView]:
        keys = _sample_keys(self.get_samples(), key)
        return {k: self.filter(_has_key(keys, k)) for k in _distinct(keys)}


@dataclass(frozen=True, slots=True)
class IterationView:
    "A view over a whole iteration"

    _patch: Patch
    _ref: _IterationRef
    samples: Sequence[SampleView]
    stats: Annotation

    def add_iteration_stat(self, key: str, value: Any) -> None:
        self._patch.add_iteration_stat(self._ref, key, value)

    def filter(self, pred: Callable[[SampleView], bool]) -> IterationView:
        return dataclasses.replace(self, samples=[s for s in self.samples if pred(s)])


@dataclass(frozen=True, slots=True)
class SampleView:
    "A view on a single sample"

    _patch: Patch
    _ref: _SampleRef
    sample: Sample

    def add_sample_extra(self, key: str, value: Any) -> None:
        self._patch.add_sample_extra(self._ref, key, value)


# ---------------------------------------------------------------------------
# Grouping helpers
# ---------------------------------------------------------------------------


def _all_samples(executions: Iterable[ExecutionView]) -> Iterable[SampleView]:
    for ex in executions:
        yield from ex.get_samples()
        yield from ex.process_samples


# Keyed by ref rather than re-evaluating `key` inside the filter predicate, so
# `key` runs exactly once per sample.
def _sample_keys[K: Hashable](
    samples: Iterable[SampleView], key: Callable[[SampleView], K]
) -> dict[_SampleRef, K]:
    return {s._ref: key(s) for s in samples}  # pyright: ignore[reportPrivateUsage]


def _distinct[K: Hashable](keys: dict[_SampleRef, K]) -> list[K]:
    return list(dict.fromkeys(keys.values()))


def _has_key[K: Hashable](
    keys: dict[_SampleRef, K], k: K
) -> Callable[[SampleView], bool]:
    return lambda s: keys[s._ref] == k  # pyright: ignore[reportPrivateUsage]


# ---------------------------------------------------------------------------
# Constructors
# ---------------------------------------------------------------------------


def report_view(
    report: Report,
    patch: Patch | None = None,
) -> ReportView:
    patch = Patch() if patch is None else patch
    return ReportView(
        patch,
        report,
        [
            _execution_view(ex, patch, {}, execution_idx=idx)
            for idx, ex in enumerate(report.executions)
        ],
        {},
    )


def benchmark_view(
    executions: Sequence[Execution],
    patch: Patch | None = None,
) -> BenchmarkView:
    patch = Patch() if patch is None else patch
    return BenchmarkView(
        patch,
        executions,
        [
            _execution_view(ex, patch, {}, execution_idx=idx)
            for idx, ex in enumerate(executions)
        ],
    )


def _execution_view(
    execution: Execution,
    patch: Patch,
    stats: Annotation,
    *,
    execution_idx: int,
) -> ExecutionView:
    stats = {**stats, **execution.stats}
    return ExecutionView(
        patch,
        _ExecutionRef(execution_idx),
        [
            _iteration_view(
                iter, patch, stats, iteration_idx=idx, execution=execution_idx
            )
            for idx, iter in enumerate(execution.iterations)
        ],
        [
            _sample_view(sample, patch, stats, position=idx, execution=execution_idx)
            for idx, sample in enumerate(execution.process_samples)
        ],
        stats,
    )


def single_execution_view(
    execution: Execution,
    patch: Patch | None = None,
    *,
    execution_idx: int,
) -> SingleExecutionView:
    patch = Patch() if patch is None else patch
    return SingleExecutionView(
        patch,
        execution,
        execution_idx,
        [
            _iteration_view(
                iter, patch, execution.stats, iteration_idx=idx, execution=execution_idx
            )
            for idx, iter in enumerate(execution.iterations)
        ],
    )


def _iteration_view(
    iteration: Iteration,
    patch: Patch,
    stats: Annotation,
    *,
    iteration_idx: int,
    execution: int,
) -> IterationView:
    stats = {**stats, **iteration.stats}
    return IterationView(
        patch,
        _IterationRef(
            execution=execution,
            iteration=iteration_idx,
        ),
        [
            _sample_view(sample, patch, stats, position=idx, execution=execution)
            for idx, sample in enumerate(iteration.samples)
        ],
        stats,
    )


def _sample_view(
    sample: Sample,
    patch: Patch,
    stats: Annotation,
    *,
    position: int,
    execution: int,
) -> SampleView:
    return SampleView(
        patch,
        _SampleRef(
            execution=execution,
            iteration=sample.iteration,
            position=position,
        ),
        dataclasses.replace(
            sample,
            extra={**stats, **sample.extra},
        ),
    )


# ---------------------------------------------------------------------------
# Apply patches
# ---------------------------------------------------------------------------


def _apply_execution(patch: Patch, idx: int, ex: Execution) -> Execution:
    stats = patch.execution_stats.get(_ExecutionRef(idx), {})
    return dataclasses.replace(
        ex,
        iterations=[
            _apply_iteration(patch, _IterationRef(idx, it_idx), it)
            for it_idx, it in enumerate(ex.iterations)
        ],
        process_samples=[
            _apply_sample(patch, _SampleRef(idx, None, pos), s)
            for pos, s in enumerate(ex.process_samples)
        ],
        stats={**ex.stats, **stats},
    )


def _apply_sample(patch: Patch, ref: _SampleRef, sample: Sample) -> Sample:
    extra = patch.sample_extra.get(ref)
    if extra is None:
        return sample
    return dataclasses.replace(sample, extra={**sample.extra, **extra})


def _apply_iteration(patch: Patch, ref: _IterationRef, it: Iteration) -> Iteration:
    stats = patch.iteration_stats.get(ref, {})
    return dataclasses.replace(
        it,
        samples=[
            _apply_sample(patch, _SampleRef(ref.execution, ref.iteration, pos), s)
            for pos, s in enumerate(it.samples)
        ],
        stats={**it.stats, **stats},
    )
