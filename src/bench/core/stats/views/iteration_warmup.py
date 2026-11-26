from __future__ import annotations

from bench.core.stats.views.base import ExecutionViewStatistic
from bench.model.views import ExecutionView


class WarmupIterations(ExecutionViewStatistic):
    "Mark the first n iterations in amn execution as warmup"

    __slots__ = "iterations"

    def __init__(self, iterations: int) -> None:
        self.iterations = iterations

    def apply_view(self, view: ExecutionView) -> None:
        for idx, it in enumerate(view.iterations):
            it.add_iteration_stat("warmup", idx < self.iterations)
