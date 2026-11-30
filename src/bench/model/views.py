"""Addressable read-only views into a Report, and patches that bake
annotations back into it."""

from __future__ import annotations

import abc
import dataclasses
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Self, overload

from bench.model.benchmark import BenchmarkId, format_variant_pairs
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
    # TODO: Unused collection for now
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


class View(abc.ABC):
    @abc.abstractmethod
    def __iter__(self) -> Iterator[SampleView]: ...

    @abc.abstractmethod
    def filter(self, pred: Callable[[SampleView], bool]) -> Self: ...

    def get_samples(self) -> SampleVector:
        return SampleVector(list(self.__iter__()))

    def metrics(self, *metrics: str) -> Self:
        return self.filter(lambda s: s.sample.metric in metrics)

    def group_by[K: Hashable](self, key: Callable[[SampleView], K]) -> Mapping[K, Self]:
        # for each sample, get its key
        keys = {s._ref: key(s) for s in self.get_samples()}  # pyright: ignore[reportPrivateUsage]
        keys_refs = list(set(k for k in keys.values()))
        return {
            k: self.filter(lambda sample: keys[sample._ref] == k)  # pyright: ignore[reportPrivateUsage]
            for k in keys_refs
        }


@dataclass(frozen=True, slots=True)
class ReportView(View):
    "A view over the whole report"

    patch: Patch
    report: Report
    executions: Sequence[ExecutionView]
    stats: Annotation

    def add_report_stat(self, key: str, value: Any) -> None:
        self.patch.add_report_stat(key, value)

    def get(self) -> Report:
        return Report(
            [
                _apply_execution(self.patch, idx, ex)
                for idx, ex in enumerate(self.report.executions)
            ],
            self.report.fingerprint,
        )

    def __iter__(self) -> Iterator[SampleView]:
        for ex in self.executions:
            yield from ex

    def filter(self, pred: Callable[[SampleView], bool]) -> Self:
        return dataclasses.replace(
            self, executions=[ex.filter(pred) for ex in self.executions]
        )


@dataclass(frozen=True, slots=True)
class BenchmarkView(View):
    "A view over the executions of a single benchmark"

    patch: Patch
    executions: Sequence[ExecutionView]

    def get(self) -> Sequence[Execution]:
        return [ex.get() for ex in self.executions]

    def __iter__(self) -> Iterator[SampleView]:
        for ex in self.executions:
            yield from ex

    def filter(self, pred: Callable[[SampleView], bool]) -> Self:
        return dataclasses.replace(
            self, executions=[ex.filter(pred) for ex in self.executions]
        )


@dataclass(frozen=True, slots=True)
class ExecutionView(View):
    "A view over a single execution"

    patch: Patch
    _ref: _ExecutionRef
    execution: Execution
    iterations: Sequence[IterationView]
    process_samples: Sequence[SampleView]
    stats: Annotation

    def get(self) -> Execution:
        return _apply_execution(self.patch, self._ref.execution, self.execution)

    def add_execution_stat(self, key: str, value: Any) -> None:
        self.patch.add_execution_stat(self._ref, key, value)

    def __iter__(self) -> Iterator[SampleView]:
        for it in self.iterations:
            yield from it

        yield from self.process_samples

    def filter(self, pred: Callable[[SampleView], bool]) -> Self:
        return dataclasses.replace(
            self,
            iterations=[it.filter(pred) for it in self.iterations],
            process_samples=[s for s in self.process_samples if pred(s)],
        )


@dataclass(frozen=True, slots=True)
class IterationView(View):
    "A view over a whole iteration"

    patch: Patch
    _ref: _IterationRef
    samples: Sequence[SampleView]
    stats: Annotation

    def add_iteration_stat(self, key: str, value: Any) -> None:
        self.patch.add_iteration_stat(self._ref, key, value)

    def __iter__(self) -> Iterator[SampleView]:
        yield from self.samples

    def filter(self, pred: Callable[[SampleView], bool]) -> Self:
        return dataclasses.replace(self, samples=[s for s in self.samples if pred(s)])


@dataclass(frozen=True, slots=True)
class SampleView:
    "A view on a single sample"

    patch: Patch
    _ref: _SampleRef
    sample: Sample
    benchmark_id: BenchmarkId

    def add_sample_extra(self, key: str, value: Any) -> None:
        self.patch.add_sample_extra(self._ref, key, value)


@dataclass(frozen=True, slots=True)
class SampleVector(View, Sequence[SampleView]):
    "A view over multiple samples"

    samples: Sequence[SampleView]

    @overload
    def __getitem__(self, index: int) -> SampleView: ...
    @overload
    def __getitem__(self, index: slice) -> SampleVector: ...
    def __getitem__(self, index: int | slice) -> SampleView | SampleVector:
        res = self.samples.__getitem__(index)
        if isinstance(res, SampleView):
            return res

        return SampleVector(res)

    def __len__(self) -> int:
        return self.samples.__len__()

    def count(self, value: Any) -> int:
        return self.samples.count(value)

    def __contains__(self, value: object) -> bool:
        return self.samples.__contains__(value)

    def __iter__(self) -> Iterator[SampleView]:
        return self.samples.__iter__()

    def __reversed__(self) -> Iterator[SampleView]:
        return self.samples.__reversed__()

    def filter(self, pred: Callable[[SampleView], bool]) -> Self:
        return dataclasses.replace(self, samples=[s for s in self.samples if pred(s)])

    def get_samples(self) -> SampleVector:
        return self

    def group_by[K: Hashable](self, key: Callable[[SampleView], K]) -> Mapping[K, Self]:
        groupes = dict[K, list[SampleView]]()
        for s in self:
            groupes.setdefault(key(s), []).append(s)

        return {
            k: dataclasses.replace(
                self,
                samples=vs,
            )
            for k, vs in groupes.items()
        }

    def values(self) -> Iterable[float]:
        for s in self.samples:
            yield s.sample.value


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
            execution_view(ex, patch, execution_idx=idx)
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
        [
            execution_view(ex, patch, execution_idx=idx)
            for idx, ex in enumerate(executions)
        ],
    )


def execution_view(
    execution: Execution,
    patch: Patch | None = None,
    *,
    execution_idx: int,
) -> ExecutionView:
    patch = Patch() if patch is None else patch
    benchmark_id = BenchmarkId(
        execution.suite,
        execution.benchmark,
        execution.variant,
        execution.variant_label or format_variant_pairs(execution.variant),
    )

    return ExecutionView(
        patch,
        _ExecutionRef(execution_idx),
        execution,
        [
            _iteration_view(
                iter,
                patch,
                execution.stats,
                benchmark_id,
                iteration_idx=idx,
                execution=execution_idx,
            )
            for idx, iter in enumerate(execution.iterations)
        ],
        [
            _sample_view(
                sample,
                patch,
                execution.stats,
                benchmark_id,
                position=idx,
                execution=execution_idx,
            )
            for idx, sample in enumerate(execution.process_samples)
        ],
        execution.stats,
    )


def _iteration_view(
    iteration: Iteration,
    patch: Patch,
    stats: Annotation,
    benchmark_id: BenchmarkId,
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
            _sample_view(
                sample,
                patch,
                stats,
                benchmark_id,
                position=idx,
                execution=execution,
            )
            for idx, sample in enumerate(iteration.samples)
        ],
        stats,
    )


def _sample_view(
    sample: Sample,
    patch: Patch,
    stats: Annotation,
    benchmark_id: BenchmarkId,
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
        benchmark_id,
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
