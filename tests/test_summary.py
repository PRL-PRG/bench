"""Summary output: the rendered tables for each view."""

from io import StringIO

import pytest
from rich.console import Console, RenderableType

from bench import (
    ByBenchmarkMetricSummary,
    ByMetricSummary,
    ComparisonSummary,
    DefaultSummary,
    Execution,
    Iteration,
    Report,
    Sample,
)
from bench.console.theme import BENCH_THEME
from bench.model.benchmark import Variant
from bench.model.invocation import SPAWN_FAIL_RC, TIMEOUT_RC
from bench.model.results import Direction
from bench.summary import format_failures


def _smp(
    metric: str = "runtime",
    value: float = 0.5,
    unit: str = "s",
    direction: Direction = "lower better",
) -> Sample:
    return Sample(metric=metric, value=value, unit=unit, direction=direction)


def _ok(
    run: int = 1,
    *,
    bench: str = "b",
    suite: str = "S",
    variant=(),
    variant_label: str = "",
    samples: list[Sample] | None = None,
    warmup: bool = False,
) -> Execution:
    return Execution(
        suite=suite,
        benchmark=bench,
        variant=Variant(tuple(variant)),
        run=run,
        runtime=0.5,
        command=("x",),
        variant_label=variant_label,
        iterations=[
            Iteration(
                samples=list(samples) if samples else [], stats={"warmup": warmup}
            )
        ],
    )


def _vrun(
    value: float,
    *,
    run: int,
    label: str,
    bench: str = "b",
    suite: str = "S",
    metric: str = "elapsed",
    unit: str = "s",
    direction: Direction = "lower better",
) -> Execution:
    return _ok(
        run,
        bench=bench,
        suite=suite,
        variant=(("k", label),),
        variant_label=label,
        samples=[_smp(metric, value, unit=unit, direction=direction)],
    )


def _axis_report(values: dict[str, dict[str, float]]) -> Report:
    """values[axis_value][benchmark] = elapsed, one run each."""
    runs = []
    for value, benches in values.items():
        for b, elapsed in benches.items():
            runs.append(
                _ok(
                    1,
                    bench=b,
                    variant=(("interp", value),),
                    samples=[_smp("elapsed", elapsed)],
                )
            )
    return Report(executions=runs)


def _matrix_report(values: dict[tuple[str, str], dict[str, float]]) -> Report:
    """values[(interp, mode)][benchmark] = elapsed, one run each."""
    return Report(
        executions=[
            _ok(
                1,
                bench=b,
                variant=(("interp", interp), ("mode", mode)),
                samples=[_smp("elapsed", elapsed)],
            )
            for (interp, mode), benches in values.items()
            for b, elapsed in benches.items()
        ]
    )


def _matrix_data() -> Report:
    return _matrix_report(
        {
            ("a", "on"): {"b1": 1.0, "b2": 1.0},
            ("a", "off"): {"b1": 2.0, "b2": 8.0},  # geomean 4x a/on
            ("b", "on"): {"b1": 2.0, "b2": 2.0},  # geomean 2x a/on
            ("b", "off"): {"b1": 6.0, "b2": 6.0},  # geomean 6x a/on
        }
    )


def _by_axis(*axes: str, ref: list[str] | None = None) -> ComparisonSummary:
    """Compare the values of `axes` across every benchmark of a suite."""
    return ComparisonSummary(
        ["elapsed"], compare_axes=list(axes), group_by_benchmark=False, ref=ref
    )


def _render(renderable: RenderableType) -> str:
    """The text a real console would print. The summaries return renderables, so
    the table layout (and any markup the theme swallows) only shows up here."""
    buf = StringIO()
    Console(file=buf, force_terminal=False, width=200, theme=BENCH_THEME).print(
        renderable
    )
    return buf.getvalue()


# ----- ByBenchmarkMetricSummary ----------------------------------------------------


def test_by_benchmark_metric_warns_on_outliers():
    r = Report(
        executions=[
            _ok(1, samples=[_smp("runtime", 1.0)]),
            _ok(2, samples=[_smp("runtime", 1.0)]),
            _ok(
                3,
                samples=[
                    Sample(
                        "runtime",
                        100.0,
                        unit="s",
                        direction="lower better",
                        extra={"outlier": True},
                    )
                ],
            ),
        ]
    )
    # Rendering with the real theme also proves every style name exists.
    out = _render(ByBenchmarkMetricSummary()(r))
    assert "outlier" in out.lower() and "runtime" in out


def test_by_benchmark_metric_names_the_metric_and_its_unit():
    r = Report(executions=[_ok(i, samples=[_smp("runtime", 0.5)]) for i in range(1, 4)])
    out = _render(ByBenchmarkMetricSummary()(r))
    assert "(runtime)" in out  # block header
    assert "ms" in out  # scaled unit column


def test_by_benchmark_metric_counts_runs_not_samples():
    # One execution can yield several samples in one go (e.g. a regex matching
    # multiple lines of output). Only the run count is reported, so a
    # multi-sample range sits next to the single run that produced it.
    r = Report(
        executions=[
            _ok(
                1,
                samples=[
                    _smp("runtime", 0.5),
                    _smp("runtime", 0.52),
                    _smp("runtime", 0.48),
                ],
            )
        ]
    )
    out = _render(ByBenchmarkMetricSummary()(r))
    assert "(1 runs, 1 iterations)" in out
    assert "samples" not in out
    assert "480.00 … 520.00" in out  # the range still spans all three


def test_by_benchmark_metric_shows_warmup_count_when_bench_discarded_runs():
    # bench's own warmup policy discards whole runs (not just values within
    # one run, unlike e.g. cpython.py's old pyperformance-level warmup) - the
    # discarded count is shown alongside the runs, with no singular form. The
    # run count includes it: 3 runs of which 1 contributed nothing.
    r = Report(
        executions=[
            _ok(1, samples=[_smp("runtime", 9.9)], warmup=True),
            _ok(2, samples=[_smp("runtime", 0.5), _smp("runtime", 0.52)]),
            _ok(3, samples=[_smp("runtime", 0.48)]),
        ]
    )
    out = _render(ByBenchmarkMetricSummary()(r))
    assert "(1 warmup, 3 runs, 3 iterations)" in out


def test_by_benchmark_metric_shows_variant_in_rows():
    r = Report(
        executions=[
            _ok(
                i,
                variant=(("vm", "python3.14"),),
                variant_label="vm=python3.14",
                samples=[_smp("elapsed", 0.5)],
            )
            for i in range(1, 4)
        ]
    )
    out = _render(ByBenchmarkMetricSummary()(r))
    assert "S/b" in out and "vm=python3.14" in out


# ----- ComparisonSummary (within-benchmark ranking) --------------------------


def test_ranking_uses_better_worse_for_higher_is_better():
    runs = []
    for i in range(1, 4):
        runs.append(
            _vrun(
                200.0,
                run=i,
                label="fast",
                metric="throughput",
                unit="iter/s",
                direction="higher better",
            )
        )
        runs.append(
            _vrun(
                100.0,
                run=i,
                label="slow",
                metric="throughput",
                unit="iter/s",
                direction="higher better",
            )
        )
    out = _render(ComparisonSummary()(Report(executions=runs)))
    assert "fast was" in out and "2.00" in out and "× better than" in out
    assert "higher" not in out and "lower" not in out and "worse" not in out


def test_ranking_single_variant_reports_nothing_to_compare():
    r = Report(
        executions=[_ok(i, samples=[_smp("elapsed", 0.10)]) for i in range(1, 4)]
    )
    out = _render(ComparisonSummary()(r))
    assert "Only a single sample observed" in out
    assert "was" not in out


def test_ranking_never_compares_distinct_benchmarks():
    runs = []
    for i in range(1, 4):
        runs.append(_ok(i, bench="a", samples=[_smp("elapsed", 0.10)]))
        runs.append(_ok(i, bench="b", samples=[_smp("elapsed", 0.20)]))
    out = _render(ComparisonSummary()(Report(executions=runs)))
    assert out.count("Only a single sample observed") == 2
    assert "was" not in out


# ----- ComparisonSummary across the benchmarks of a suite --------------------


def test_by_axis_about_the_same():
    r = _axis_report({"a": {"b1": 1.0}, "b": {"b1": 1.001}})
    out = _render(_by_axis("interp")(r))
    assert "about the same as b" in out
    assert "1.00×" not in out


def test_by_axis_ranks_the_cells_of_a_composite_axis():
    out = _render(_by_axis("interp", "mode")(_matrix_data()))
    assert "Comparison - interp, mode - S" in out
    assert "interp=a, mode=on was" in out
    assert "2.00× better than interp=b, mode=on" in out
    assert "4.00× better than interp=a, mode=off" in out
    assert "6.00× better than interp=b, mode=off" in out


def test_by_axis_single_axis_folds_the_other_into_the_geomean():
    """One axis of the same matrix averages the other one in; both axes don't."""
    out = _render(_by_axis("interp")(_matrix_data()))
    assert "a was" in out
    # geomean of the four pairwise ratios, both modes mixed in: 2, 2, 3, 0.75.
    assert "1.73× better than b" in out


def test_by_axis_composite_ref_pins_one_cell():
    out = _render(_by_axis("interp", "mode", ref=["b", "off"])(_matrix_data()))
    assert "interp=b, mode=off was" in out
    assert "6.00× worse than interp=a, mode=on" in out


def test_by_axis_composite_axis_keeps_empty_values_distinct():
    """`interp=x, mode=` and `interp=, mode=x` are two cells, not one."""
    r = _matrix_report({("x", ""): {"b1": 1.0}, ("", "x"): {"b1": 100.0}})
    out = _render(_by_axis("interp", "mode")(r))
    assert "interp=x, mode= was" in out
    assert "100.00× better than interp=, mode=x" in out


def test_by_axis_unknown_ref_warns_and_falls_back():
    out = _render(_by_axis("interp", "mode", ref=["nope", "on"])(_matrix_data()))
    assert "No reference matched" in out
    assert "interp=a, mode=on was" in out


def test_by_axis_ref_of_the_wrong_length_is_an_error():
    # A ref names one value per compared axis; anything else is a mistake in
    # the benchmark script, so it raises rather than warns.
    with pytest.raises(ValueError, match="reference length"):
        _by_axis("interp", "mode", ref=["b"])(_matrix_data())


def test_by_axis_ref_absent_from_one_group_falls_back_to_best():
    out = _render(
        _by_axis("interp", ref=["b"])(
            Report(
                executions=[
                    *_axis_report({"a": {"b1": 1.0}, "b": {"b1": 2.0}}).executions,
                    *[
                        _ok(
                            1,
                            suite="T",
                            bench="b2",
                            variant=(("interp", v),),
                            samples=[_smp("elapsed", e)],
                        )
                        for v, e in (("a", 1.0), ("c", 3.0))
                    ],
                ]
            )
        )
    )
    assert "b was" in out  # suite S, pinned
    assert "a was" in out  # suite T, best performer


# ----- DefaultSummary + composition ------------------------------------------


def test_default_summary_composes_by_benchmark_metric_and_ranking():
    runs = []
    for i in range(1, 4):
        runs.append(_vrun(0.10, run=i, label="fast"))
        runs.append(_vrun(0.20, run=i, label="slow"))
    out = _render(DefaultSummary()(Report(executions=runs)))
    assert "S/b" in out  # by-benchmark block
    assert "Comparison - k - S/b" in out  # ranking block


def test_composed_summary_renders_every_part():
    summary = ByBenchmarkMetricSummary() & _by_axis("interp")
    out = _render(summary(_axis_report({"a": {"x": 4.0}, "b": {"x": 1.0}})))
    assert "S/x" in out  # ByBenchmarkMetricSummary
    assert "Comparison - interp" in out  # ComparisonSummary


# ----- on_metrics / on_suite -------------------------------------------------


def _two_metric_report() -> Report:
    return Report(
        executions=[
            _ok(
                i,
                samples=[
                    _smp("elapsed", 0.5),
                    _smp("elapsed_extra", 0.7),
                ],
            )
            for i in range(1, 4)
        ]
    )


def test_on_metrics_list_keeps_only_the_named_metrics():
    out = _render(
        ByBenchmarkMetricSummary().on_metrics(["elapsed_extra"])(_two_metric_report())
    )
    assert "(elapsed_extra)" in out
    assert "(elapsed)" not in out


@pytest.mark.skip
def test_on_metrics_string_matches_the_whole_metric_name():
    out = _render(
        ByBenchmarkMetricSummary().on_metrics("elapsed_extra")(_two_metric_report())
    )
    assert "(elapsed_extra)" in out
    assert "(elapsed)" not in out


def test_on_suite_keeps_only_that_suite():
    r = Report(
        executions=[
            *[_ok(i, suite="A", samples=[_smp("elapsed", 0.5)]) for i in range(1, 4)],
            *[_ok(i, suite="B", samples=[_smp("elapsed", 0.5)]) for i in range(1, 4)],
        ]
    )
    out = _render(ByBenchmarkMetricSummary().on_suite("A")(r))
    assert "A/b" in out
    assert "B/b" not in out


# ----- format_failures -------------------------------------------------------


def _failed(
    benchmark: str, *, returncode: int, failure: str, message: str = ""
) -> Execution:
    return Execution(
        suite="S",
        benchmark=benchmark,
        runtime=0.0,
        returncode=returncode,
        failure=failure,
        message=message,
    )


def test_format_failures_names_every_failed_run_and_its_verdict():
    out = _render(
        format_failures(
            [
                _failed("bad", returncode=7, failure="exit code 7", message="trouble"),
                _failed(
                    "hangs", returncode=TIMEOUT_RC, failure="timeout", message="killed"
                ),
                _failed(
                    "missing",
                    returncode=SPAWN_FAIL_RC,
                    failure="spawn failed: No such file or directory",
                ),
                _failed("wrong", returncode=0, failure="output mismatch"),
            ]
        )
    )
    assert "Failures" in out
    assert "S/bad" in out and "exit code 7" in out and "trouble" in out
    assert "timeout" in out and "killed" in out
    assert "spawn failed: No such file or directory" in out
    assert "(no output)" in out  # the spawn failure carried no message
    # a custom success verdict is shown as is, not as the clean exit code
    assert "output mismatch" in out and "exit 0" not in out
    # one line per failure, not one run-together line
    assert len([ln for ln in out.splitlines() if "✗" in ln]) == 4


def test_format_failures_is_empty_without_failures():
    assert _render(format_failures([])).strip() == ""


# ----- ByMetricSummary -------------------------------------------------------


def test_by_metric_filters_by_metric():
    r = Report(
        executions=[
            _ok(i, samples=[_smp("runtime", 0.5), _smp("max_rss", 1024.0, unit="kB")])
            for i in range(1, 4)
        ]
    )
    out = _render(ByMetricSummary("runtime")(r))
    assert "runtime" in out and "max_rss" not in out
