#!/usr/bin/env -S uv run --script --quiet
# /// script
# dependencies = ["bench"]
#
# [tool.uv.sources]
# bench = { path = "../..", editable = true }
# ///
from __future__ import annotations

from bench import (
    ByBenchmarkMetricSummary,
    ComparisonSummary,
    Time,
    bench,
    bench_app,
    max_rss,
    suite,
)

s = (
    suite("simple")
    .add(bench("fib"))
    .add(bench("hanoi"))
    .with_matrix(vm=["python3.9", "python3.14"], experiment=[1, 2])
    .with_command(lambda ctx: [ctx.data.vm, f"benchmarks/{ctx.benchmark}.py"])
    .with_metric(Time(), max_rss())
    .with_runs(5)
)


if __name__ == "__main__":
    bench_app(
        summary=(
            ByBenchmarkMetricSummary()
            & ComparisonSummary()
            & ComparisonSummary(
                compare_axes=["vm"], group_by_benchmark=False
            ).on_metrics("elapsed")
        )
    ).add(s).main()

# vim: ft=python
