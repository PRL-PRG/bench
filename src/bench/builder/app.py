"""`BenchAppBuilder`: the top builder level, plus the benchmarking pipeline it
drives - plan the suites, build the reporter and runner, run, report."""

from __future__ import annotations

import argparse
import dataclasses
import sys
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any, cast

from rich.text import Text
from rich.tree import Tree

from bench.builder.base import (
    BuilderBase,
    as_build,
    const,
    merge_sequence,
)
from bench.builder.default import default_filter, default_reporter, default_runner
from bench.builder.suite import SuiteBuilder, plan
from bench.console.theme import console, error_console
from bench.core.denoise import (
    DENOISE_DEFAULT_STATE_PATH,
    Denoise,
    is_root,
)
from bench.core.fingerprint import (
    Probe,
)
from bench.core.fingerprint.base import (
    print_diagnostics as do_print_diagnostics,
)
from bench.core.stats import summarize
from bench.core.stats.views.base import ReportStatistic
from bench.error import BenchError, print_exception
from bench.model.benchmark import (
    Benchmark,
    format_benchmark,
    format_variant_pairs,
)
from bench.model.results import Report, report_from_json
from bench.params import (
    SHOW_DESCRIPTION,
    SHOW_HELP,
    Params,
    ParamsGroup,
    SharedBenchParams,
    ShowParams,
    add_params,
    build_params,
)
from bench.report import (
    Reporter,
)
from bench.runner import (
    Runner,
)
from bench.summary import DefaultSummary, Summary, format_failures

# ---------------------------------------------------------------------------
# Base types
# ---------------------------------------------------------------------------

# HACK: The argument should be "Params or its child" but this is the best
# we have for now
type ParamFactory[T] = Callable[[Any], T]
"""Builds a `T` from the resolved params object."""

type SuiteGenerator = ParamFactory[Sequence[SuiteBuilder]]


class NoBenchmarksMatchedError(BenchError):
    """No benchmark was planned, e.g. `--include`/`--exclude` matched nothing."""


# ---------------------------------------------------------------------------
# Builder helpers
# ---------------------------------------------------------------------------


def as_param_build[T](value: T | ParamFactory[T]) -> ParamFactory[T]:
    if callable(value):
        return cast(ParamFactory[T], value)
    return const(value)


# ---------------------------------------------------------------------------
# The builder
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class BenchAppBuilder(BuilderBase):
    """Top-level builder: static suites + deferred suite generators, plus common
    settings applied to every suite.

    Its inheritable `.with_*` settings are the weakest layer - they only fill
    what a suite or benchmark left unset. `name` is the `--help` description.
    """

    name: str = ""
    suites: Sequence[SuiteGenerator] = ()

    params: type[Params] | None = None

    report_statistics: Sequence[ParamFactory[ReportStatistic]] = dataclasses.field(
        default_factory=list[ParamFactory[ReportStatistic]]
    )
    reporter: ParamFactory[Reporter] | None = None
    summary: Summary | None = None
    runner: ParamFactory[Runner] | None = None
    probe: ParamFactory[Probe] | None = None
    denoise: bool = False
    denoise_path: ParamFactory[Path] | None = None

    # ----- producers -------------------------------------------------

    def add(self, *ss: SuiteBuilder) -> BenchAppBuilder:
        """Register suite(s)."""
        return self.replace(
            "suites",
            tuple(const((s,)) for s in ss),
            override=False,
            merge=merge_sequence,
        )

    def generator(self, fn: SuiteGenerator) -> BenchAppBuilder:
        """Register a deferred suite producer."""
        return self.replace(
            "suites",
            (fn,),
            override=False,
            merge=merge_sequence,
        )

    # ----- Run setters -------------------------------------------------
    def with_params(
        self, params: type[Params], override: bool = True
    ) -> BenchAppBuilder:
        """Replace the params class whose fields become the CLI flags, so one
        app can be reused with a different parameter set."""
        return self.replace("params", params, override=override)

    def with_report_statistics(
        self, stat: ReportStatistic | ParamFactory[ReportStatistic]
    ) -> BenchAppBuilder:
        return self.replace(
            "report_statistics",
            [as_param_build(stat)],
            override=False,
            merge=merge_sequence,
        )

    def with_reporter(
        self, reporter: Reporter | ParamFactory[Reporter], override: bool = False
    ) -> BenchAppBuilder:
        """Set the reporter."""
        return self.replace(
            "reporter",
            as_build(reporter),
            override=override,
        )

    def with_summary(self, summary: Summary, override: bool = False) -> BenchAppBuilder:
        """Set the summary."""
        return self.replace(
            "summary",
            summary,
            override=override,
        )

    def with_runner(
        self, runner: Runner | ParamFactory[Runner], override: bool = False
    ) -> BenchAppBuilder:
        """Set the runner."""
        return self.replace(
            "runner",
            as_build(runner),
            override=override,
        )

    def with_probe(
        self, probe: Probe | ParamFactory[Probe], override: bool = False
    ) -> BenchAppBuilder:
        """Set the probe that snapshots the machine (fingerprint + diagnostics)."""
        return self.replace(
            "probe",
            as_build(probe),
            override=override,
        )

    def with_denoise(
        self, state_path: Path | ParamFactory[Path] | None = None, override: bool = True
    ) -> BenchAppBuilder:
        """Minimize system noise knobs around the run (requires root)."""
        res = self.replace("denoise", True, override=True)
        if state_path is not None:
            res = res.replace("denoise_path", as_build(state_path), override=override)
        return res

    # ----- instantiate benchmarks -----------

    def plan_benchmarks(
        self,
        params: Params,
        *,
        use_defaults: bool = False,
    ):
        overlay = self
        if use_defaults:
            overlay = self.with_filter(default_filter(params))

        suites = [
            s.inherit_from(overlay)
            for generator in overlay.suites
            for s in generator(params)
        ]

        return plan(suites, params)

    # ----- instantiate -----------
    def get_statistics(self, params: Params) -> Sequence[ReportStatistic]:
        return [st(params) for st in self.report_statistics]

    def get_reporter(self, params: Params, *, use_defaults: bool) -> Reporter | None:
        if self.reporter is not None:
            return self.reporter(params)
        elif use_defaults:
            return default_reporter(params)

        return None

    def get_summary(self, *, use_defaults: bool) -> Summary | None:
        if self.summary is not None:
            return self.summary
        elif use_defaults:
            return DefaultSummary()

        return None

    # ----- run -----------

    def run(
        self,
        params: Params,
        planned: list[Benchmark] | None = None,
        *,
        use_defaults: bool = False,
        print_diagnostics: bool = True,
    ) -> Report:
        with ExitStack() as stack:
            # Denoise
            if self.denoise:
                if not is_root():
                    raise BenchError(
                        "Denoise requires root "
                        "(try running with `sudo` ONLY IF YOU TRUST THE SUITE)",
                        exit_code=2,
                    )
                denoise_path = (
                    self.denoise_path(params)
                    if self.denoise_path is not None
                    else DENOISE_DEFAULT_STATE_PATH
                )
                applied = stack.enter_context(Denoise(state_path=denoise_path))

                console.print(
                    f"[bench.label]Denoise:[/] minimized {len(applied)} knob(s); "
                    f"state saved to {denoise_path}"
                )

            # Probe system
            fingerprint = (
                self.probe(params).collect() if self.probe is not None else None
            )
            if fingerprint is not None and print_diagnostics:
                do_print_diagnostics(fingerprint.diagnostics, "Machine checks")

            # Setup report
            statistics = self.get_statistics(params)
            reporter = self.get_reporter(params, use_defaults=use_defaults)
            summary = self.get_summary(use_defaults=use_defaults)

            if reporter is None and summary is None:
                raise BenchError("No reporter nor summary is defined")

            # Get runner
            if self.runner is not None:
                runner = self.runner(params)
            elif use_defaults:
                runner = default_runner(params)
                if runner is None:
                    raise BenchError(
                        "Cannot instantiate default runner without SharedRunnerParams parameters"
                    )
            else:
                raise BenchError("No runner is defined")

            # Get benchmarks
            if planned is None:
                planned = self.plan_benchmarks(
                    params,
                    use_defaults=use_defaults,
                )

            if len(planned) == 0:
                raise NoBenchmarksMatchedError("No benchmark planned")

            # Run
            report = runner.run(
                planned,
                reporter or Reporter(),
                fingerprint,
            )

            for st in statistics:
                report = st.report_statistics(report)

            if summary is not None:
                console.print()
                console.print(summary(summarize(report)))

            # Report failed runs
            error_console.print(format_failures(report.failures))
            return report

    # ----- run_cli -----------

    def run_cli(
        self, args: list[str] | Params | None = None, *, allow_show: bool = True
    ) -> Report:
        """Parse `args` (or use the given params) and run every suite with the
        app defaults; also handles the `show` subcommand and `--list`."""

        if isinstance(args, Params):
            params = args
        else:
            # Add Params
            param_type = (
                bench_app_params_type(self.params)
                if self.params is not None
                else SharedBenchAppParams
            )
            parser = argparse.ArgumentParser(description=self.name)
            add_params(parser, param_type)

            # Add show subcommand
            if allow_show:
                subp = parser.add_subparsers(dest="cmd")
                add_params(
                    subp.add_parser(
                        "show",
                        help=SHOW_HELP,
                        description=SHOW_DESCRIPTION,
                    ),
                    ShowParams,
                )

            ns = parser.parse_args(args)
            if "cmd" in ns and ns.cmd == "show":
                summary = self.get_summary(use_defaults=True)
                if summary is None:
                    raise BenchError("Cannot show without any summary")

                return show_report(build_params(ns, ShowParams), summary)

            params = build_params(ns, param_type)

        # --show
        planned = self.plan_benchmarks(params, use_defaults=True)

        # --list
        if params.list:
            console.print(_list_planned_benchmarks(planned))
            return Report()

        return self.run(params, planned, use_defaults=True, print_diagnostics=True)

    def main(
        self, args: list[str] | Params | None = None, exit_on_failure: bool = True
    ) -> Report:
        """`run_cli` for a `__main__`: a user-facing error is printed as a clean
        stderr message and exits with its exit code instead of a traceback."""
        try:
            report = self.run_cli(args)
            if exit_on_failure and len(report.failures) > 0:
                sys.exit(1)
            return report
        except BenchError as e:
            print_exception(e, with_traceback=False)
            sys.exit(e.exit_code)
        except KeyboardInterrupt:
            error_console.print("[bench.failure]Interrupted[/]")
            sys.exit(130)


# ---------------------------------------------------------------------------
# Shorthand constructors
# ---------------------------------------------------------------------------


def run(*suites: SuiteBuilder) -> Report:
    """Run suites with default settings: sugar for
    `bench_app(<script name>).add(*suites).main()`."""
    return bench_app(Path(sys.argv[0]).stem).add(*suites).main()


def bench_app[P: Params](
    name: str = "",
    *,
    params: type[P] | None = None,
    reporter: Reporter | Callable[[P], Reporter] | None = None,
    summary: Summary | None = None,
    probe: Probe | Callable[[P], Probe] | None = None,
    denoise: bool = False,
) -> BenchAppBuilder:
    """Top-level builder combining suites with common settings.

    Pass `summary` to swap the summary while keeping the default progress bar and
    the --json/--csv/--dir sinks. Pass `reporter` to replace the whole reporter
    (progress included).
    """

    reporter = cast(ParamFactory[Reporter], reporter)

    return BenchAppBuilder(
        name=name,
        params=params,
        reporter=as_param_build(reporter) if reporter is not None else None,
        summary=summary if summary is not None else None,
        probe=as_param_build(probe) if probe is not None else None,
        denoise=denoise,
    )


# ---------------------------------------------------------------------------
# Params
# ---------------------------------------------------------------------------


def bench_app_params_type[T: Params](t: type[T]) -> type[T]:
    default_actions_group = ParamsGroup("default actions")

    class BenchAppParams(t):
        list: bool = dataclasses.field(
            default=False,
            metadata={
                "group": default_actions_group,
                "action": "store_true",
                "help": "List the suite/benchmark/variant tree and exit (run nothing).",
            },
        )

    return cast(type[T], BenchAppParams)


SharedBenchAppParams = bench_app_params_type(SharedBenchParams)


# ---------------------------------------------------------------------------
# Show command
# ---------------------------------------------------------------------------


def show_report(
    params: ShowParams,
    summary: Summary,
) -> Report:
    path = Path(params.file)
    if not path.exists():
        raise BenchError(f"File not found: {path}")

    report = report_from_json(path.read_text())

    if params.metric:
        summary = summary.on_metrics(params.metric.split(","))

    stats = summarize(report)
    console.print(summary(stats))
    return report


# ---------------------------------------------------------------------------
# Pretty-printing helpers
# ---------------------------------------------------------------------------


# TODO: This should live somewhere else
def _list_planned_benchmarks(planned: list[Benchmark]) -> Tree:
    """The `--list` tree (suite -> benchmark -> variant) under a count header."""
    n_suites = len({b.suite for b in planned})
    n_benchmarks = len({(b.suite, b.name) for b in planned})
    n_variants = len(planned)

    def plural(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"

    header = ", ".join(
        (
            plural(n_suites, "suite"),
            plural(n_benchmarks, "benchmark"),
            plural(n_variants, "variant"),
        )
    )
    root = Tree(Text(header, style="bench.label"))

    by_suite: dict[str, list[Benchmark]] = {}
    for b in planned:
        by_suite.setdefault(b.suite, []).append(b)

    for s, bs in by_suite.items():
        node = root.add(Text(s, style="bench.label"))
        by_name: dict[str, list[Benchmark]] = {}
        for b in bs:
            by_name.setdefault(b.name, []).append(b)
        for name, variants in by_name.items():
            if len(variants) > 1:
                bench_node = node.add(Text(name, style="bench.label"))
                for b in variants:
                    bench_node.add(
                        Text(b.variant_label or f"({format_variant_pairs(b.variant)})")
                    )
            else:
                b = variants[0]
                node.add(
                    Text(format_benchmark(b.name, b.name, b.variant, b.variant_label))
                )
    return root
