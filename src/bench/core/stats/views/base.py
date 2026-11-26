from __future__ import annotations

import abc
from collections.abc import Sequence

from bench.model.benchmark import BenchmarkId
from bench.model.results import Execution, Report
from bench.model.views import (
    BenchmarkView,
    ExecutionView,
    ReportView,
    View,
    benchmark_view,
    execution_view,
    report_view,
)


class ReportStatistic(abc.ABC):
    @abc.abstractmethod
    def report_statistics(self, report: Report) -> Report: ...


class BenchmarkStatistic(ReportStatistic):
    @abc.abstractmethod
    def benchmark_statistics(
        self, executions: Sequence[Execution]
    ) -> Sequence[Execution]: ...

    def report_statistics(self, report: Report) -> Report:
        # Group the executions + their indices in report
        groups = dict[BenchmarkId, tuple[list[int], list[Execution]]]()
        for idx, ex in enumerate(report.executions):
            id = BenchmarkId(ex.suite, ex.benchmark, ex.variant, ex.variant_label)
            idxs, exs = groups.setdefault(id, ([], []))
            idxs.append(idx)
            exs.append(ex)

        out = list(report.executions)
        for idxs, exs in groups.values():
            results = self.benchmark_statistics(exs)
            for i, ex in zip(idxs, results):
                out[i] = ex

        return Report(out, report.fingerprint)


class ExecutionStatistic(BenchmarkStatistic):
    @abc.abstractmethod
    def execution_statistics(self, execution: Execution, idx: int) -> Execution: ...

    def benchmark_statistics(
        self, executions: Sequence[Execution]
    ) -> Sequence[Execution]:
        return [self.execution_statistics(ex, idx) for idx, ex in enumerate(executions)]


# ---------------------------------------------------------------------------
# View-based statistics
# ---------------------------------------------------------------------------


class ViewStatistic[T: View](abc.ABC):
    @abc.abstractmethod
    def apply_view(self, view: T) -> None: ...


class MetricFilterMixin[T: View](ViewStatistic[T]):
    def __init__(self, inner: ViewStatistic[T], metrics: list[str] | str) -> None:
        self.inner = inner
        self.metrics = metrics if isinstance(metrics, list) else [metrics]

    def apply_view(self, view: T) -> None:
        self.inner.apply_view(view.metrics(*self.metrics))


class ReportViewStatistic(ReportStatistic, ViewStatistic[ReportView]):
    def report_statistics(self, report: Report) -> Report:
        view = report_view(report)
        self.apply_view(view)
        return view.get()

    @abc.abstractmethod
    def apply_view(self, view: ReportView) -> None: ...

    def on_metrics(self, metrics: list[str] | str) -> ReportViewStatistic:
        class FilteredStatistic(MetricFilterMixin[ReportView], ReportViewStatistic): ...

        return FilteredStatistic(self, metrics)


class BenchmarkViewStatistic(BenchmarkStatistic, ViewStatistic[BenchmarkView]):
    def benchmark_statistics(
        self, executions: Sequence[Execution]
    ) -> Sequence[Execution]:
        view = benchmark_view(executions)
        self.apply_view(view)
        return view.get()

    @abc.abstractmethod
    def apply_view(self, view: BenchmarkView) -> None: ...

    def on_metrics(self, metrics: list[str] | str) -> BenchmarkViewStatistic:
        class FilteredStatistic(
            MetricFilterMixin[BenchmarkView], BenchmarkViewStatistic
        ): ...

        return FilteredStatistic(self, metrics)


class ExecutionViewStatistic(ExecutionStatistic, ViewStatistic[ExecutionView]):
    def execution_statistics(self, execution: Execution, idx: int) -> Execution:
        view = execution_view(execution, execution_idx=idx)
        self.apply_view(view)
        return view.get()

    @abc.abstractmethod
    def apply_view(self, view: ExecutionView) -> None: ...

    def on_metrics(self, metrics: list[str] | str) -> ExecutionViewStatistic:
        class FilteredStatistic(
            MetricFilterMixin[ExecutionView], ExecutionViewStatistic
        ): ...

        return FilteredStatistic(self, metrics)
