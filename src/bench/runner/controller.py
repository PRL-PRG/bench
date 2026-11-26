"""Controller: the per-benchmark run loop, from Invocation to Executions."""

from __future__ import annotations

import dataclasses
import threading
import time
from typing import TYPE_CHECKING

from bench.core.process import execute_invocation, interrupted
from bench.model.benchmark import format_benchmark_verbose
from bench.model.invocation import InvocationResult
from bench.model.results import Execution, Iteration, Sample, diagnostic_excerpt
from bench.report import Reporter

if TYPE_CHECKING:
    from bench.model.benchmark import Benchmark

def _make_execution(
    b: Benchmark,
    result: InvocationResult,
    *,
    run: int,
    iterations: list[Iteration],
    process_samples: list[Sample],
) -> Execution:
    """Assemble an Execution from a resolved benchmark and its process result."""
    ex = b.invocation
    return Execution(
        suite=b.suite,
        benchmark=b.name,
        variant=b.variant,
        variant_label=b.variant_label,
        run=run,
        command=ex.command,
        cwd=str(ex.cwd),
        env=dict(ex.env),
        returncode=result.returncode,
        runtime=result.runtime,
        failure=result.failure,
        message=diagnostic_excerpt(result.stdout, result.stderr),
        stdout=result.stdout,
        stderr=result.stderr,
        iterations=iterations,
        process_samples=process_samples,
    )


_VERBOSE_LOCK = threading.Lock()

class Controller:
    """Run one benchmark variant until its warmup and runs policies are both
    satisfied.

    Each pass executes the invocation, judges it, and turns the metrics' samples
    into an `Execution`. Subclass to change what one execution does, e.g. to
    wrap the invocation in a profiler (see `PerfRecord`).
    """

    def evaluate_invocation(
        self, b: Benchmark, result: InvocationResult
    ) -> InvocationResult:
        verdict = b.success(result)
        if verdict is not None and result.failure is None:
            return dataclasses.replace(result, failure=verdict)

        return result

    def extract_execution(
        self, b: Benchmark, result: InvocationResult, run: int
    ) -> Execution:
        iterations = list[Iteration]()
        process_samples = list[Sample]()

        for metric in b.metrics:
            for sample in metric.process(result):
                if sample.iteration is not None:
                    # Iteration sample
                    if sample.iteration >= len(iterations):
                        iterations.extend(
                            [Iteration()] * (sample.iteration + 1 - len(iterations))
                        )
                    iterations[sample.iteration] = iterations[
                        sample.iteration
                    ].add_sample(sample)
                else:
                    # Process sample
                    process_samples.append(sample)

        return _make_execution(
            b,
            result,
            run=run,
            iterations=iterations,
            process_samples=process_samples,
        )

    def execute_benchmark(self, b: Benchmark, run: int, verbose: bool) -> Execution:
        if run != 1 and b.cooldown > 0:
            time.sleep(b.cooldown)

        if verbose:
            with _VERBOSE_LOCK:
                print(format_benchmark_verbose(b, run))

        # Setup
        for h in b.hooks:
            h.setup(b)

        # The execution
        result = self.evaluate_invocation(b, execute_invocation(b.invocation))

        # Tear down
        for h in reversed(b.hooks):
            h.teardown(b)

        return self.extract_execution(b, result, run)

    def run_benchmark(
        self, b: Benchmark, reporter: Reporter, verbose: bool = False
    ) -> list[Execution]:
        if interrupted():
            return []

        reporter.benchmark_start(b)

        run = 0
        executions = list[Execution]()

        warmup_policy_state = b.warmup.start()
        runs_policy_state = b.runs.start()

        while not warmup_policy_state.satisfied() or not runs_policy_state.satisfied():
            if interrupted():
                break

            run += 1
            execution = self.execute_benchmark(b, run, verbose)

            # Observe iterations
            result_iterations = execution.iterations
            for idx, it in enumerate(execution.iterations):
                # TODO: Move warmup to execution (?)
                if not warmup_policy_state.satisfied():
                    result_iterations[idx] = dataclasses.replace(
                        it, stats={**it.stats, "warmup": True}
                    )
            execution = dataclasses.replace(execution, iterations=result_iterations)
            # Execution statistics
            for st in b.execution_statistics:
                execution = st.execution_statistics(execution, run)

            # Observe execution
            if not warmup_policy_state.satisfied():
                warmup_policy_state.observe(execution)

            elif not runs_policy_state.satisfied():
                runs_policy_state.observe(execution)

            reporter.execution_done(execution)
            executions.append(execution)

        # Benchmark statistics
        for st in b.benchmark_statistics:
            executions = list(st.benchmark_statistics(executions))

        reporter.benchmark_done(b, executions)
        return executions
