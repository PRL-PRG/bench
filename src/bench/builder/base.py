"""`BuilderBase`: the configuration shared by the app, suite and benchmark
builders, inherited downwards with the more specific level winning."""

from __future__ import annotations

import dataclasses
import sys
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast

from bench.builder.context import Context
from bench.core.hook import Hook, SetupHook, TearDownHook
from bench.core.metric import (
    Metric,
)
from bench.core.outlier import OutlierDetection
from bench.core.policy import FixedRuns, StoppingPolicy
from bench.core.stats.views.base import BenchmarkStatistic, ExecutionStatistic
from bench.model.benchmark import Benchmark, BenchmarkPred, LabelFn
from bench.model.invocation import Env, SuccessFn, Timeout
from bench.runner import Controller

if TYPE_CHECKING:
    from _typeshed import StrOrBytesPath

# ---------------------------------------------------------------------------
# Base types
# ---------------------------------------------------------------------------
type UnresolvedCommand = Sequence[StrOrBytesPath]

# A field builder: a `(ctx) -> value` resolved once per variant at create time.
# `Any` is a hack - it lets callers use more concrete types of "Params".
type Factory[T] = Callable[[Context[Any]], T]

type MatrixAxis = Sequence[Any]

# ---------------------------------------------------------------------------
# Builder helpers
# ---------------------------------------------------------------------------


def const[T](value: T) -> Callable[[Any], T]:
    """Wrap a static value as a constant builder."""
    return lambda _: value


def merge_mapping[K, V](outer: Mapping[K, V], inner: Mapping[K, V]) -> Mapping[K, V]:
    return {**outer, **inner}


def merge_sequence[T](outer: Sequence[T], inner: Sequence[T]) -> Sequence[T]:
    return [*outer, *inner]


def merge_factory[T](
    value_merge: Callable[[T, T], T],
) -> Callable[[Factory[T], Factory[T]], Factory[T]]:
    def merge(outer: Factory[T], inner: Factory[T]) -> Factory[T]:
        return lambda ctx: value_merge(outer(ctx), inner(ctx))

    return merge


def merge_swap[T](fun: Callable[[T, T], T]) -> Callable[[T, T], T]:
    return lambda lhs, rhs: fun(rhs, lhs)


def as_build[T, U](
    value: T | Factory[U], normalize: Callable[[T], U] = lambda v: v
) -> Factory[U]:
    """Coerce a setter argument into a `Factory[U]`: a callable is the builder as
    is, anything else is the static value, normalized once and wrapped."""
    if callable(value):
        return cast("Factory[U]", value)
    return const(normalize(value))


def coerce_policy(p: StoppingPolicy | int) -> StoppingPolicy:
    """Accept the `int` shorthand for a stopping policy: `n` = FixedRuns(n)."""
    return p if isinstance(p, StoppingPolicy) else FixedRuns(p)


# ---------------------------------------------------------------------------
# Matrix helpers
# ---------------------------------------------------------------------------


def normalize_matrix(
    dims: Mapping[str, MatrixAxis | Factory[MatrixAxis]],
) -> Mapping[str, Factory[MatrixAxis]]:
    """Validate dimension names and freeze `{name: values}` into the canonical mapping."""
    # FIXME: Why?
    for name in dims:
        if name.startswith("_"):
            raise ValueError(f"Matrix dimension {name!r} cannot start with '_'")

    return {
        name: values if callable(values) else const(values)
        for name, values in dims.items()
    }


def merge_matrix(
    outer: Mapping[str, Factory[MatrixAxis]], inner: Mapping[str, Factory[MatrixAxis]]
) -> Mapping[str, Factory[MatrixAxis]]:
    """Union of both levels' dims; a dimension declared on both is an error."""
    dup = inner.keys() & outer.keys()
    if dup:
        raise ValueError(f"Duplicate matrix axes: {','.join(dup)}")
    return merge_mapping(outer, inner)


# ---------------------------------------------------------------------------
# The builder
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BuilderBase:
    """Shared configuration fields and `with_*` setters for the three builders
    (`BenchmarkBuilder`, `SuiteBuilder`, `BenchAppBuilder`).

    Every inheritable field defaults to unset (`None` or empty), and each setter
    returns a replaced copy typed as the concrete `Self`."""

    command: Factory[UnresolvedCommand] | None = None
    cwd: Factory[Path] | None = None
    env: Factory[Env] | None = None
    inherit_env: bool = False
    stdin: Factory[bytes | None] | None = None  # None = stdin is /dev/null
    timeout: Factory[Timeout] | None = None
    metrics: Sequence[Factory[Metric]] = ()
    success: Factory[SuccessFn] | None = None
    warmup: Factory[StoppingPolicy] | None = None
    runs: Factory[StoppingPolicy] | None = None
    outlier_detection: OutlierDetection | None = None
    benchmark_statistics: Sequence[Factory[BenchmarkStatistic]] = dataclasses.field(
        default_factory=list[Factory[BenchmarkStatistic]]
    )
    execution_statistics: Sequence[Factory[ExecutionStatistic]] = dataclasses.field(
        default_factory=list[Factory[ExecutionStatistic]]
    )
    cooldown: float | None = None
    controller: Factory[Controller] | None = None
    hooks: Sequence[Factory[Hook]] = dataclasses.field(
        default_factory=list[Factory[Hook]]
    )
    label_fn: LabelFn | None = None
    matrix: Mapping[str, Factory[MatrixAxis]] = dataclasses.field(
        default_factory=dict[str, Factory[MatrixAxis]]
    )
    filters: Sequence[BenchmarkPred] = ()

    # ----- helper function -------------------------

    def replace[T](
        self,
        field: str,
        value: T,
        *,
        override: bool,
        merge: Callable[[T, T], T] | None = None,
    ) -> Self:
        """Return a copy with `field` set to `value`.

        Unless `override`, an already-set field is merged with `merge`, or
        replaced with a warning when there is no `merge`."""
        if field not in (f.name for f in dataclasses.fields(self)):
            raise ValueError(f"Field {field} is not field of {type(self)}")

        prev = getattr(self, field)
        if prev is not None:
            if not override:
                if merge is not None:
                    return dataclasses.replace(self, **{field: merge(prev, value)})
                else:
                    traceback.print_stack(file=sys.stdout)
                    print(
                        f"Warning: Overriding field {field}.\nTo avoid this warning, pass in `override=True`",
                        file=sys.stdout,
                    )

        return dataclasses.replace(self, **{field: value})

    # ----- invocation -------------------------

    def with_command(
        self,
        command: UnresolvedCommand | Factory[UnresolvedCommand],
        override: bool = False,
    ) -> Self:
        return self.replace(
            "command",
            as_build(command),
            override=override,
        )

    def with_cwd(
        self,
        cwd: str | Path | Factory[Path],
        override: bool = False,
    ) -> Self:
        return self.replace(
            "cwd",
            as_build(cwd, Path),
            override=override,
        )

    def with_env(self, env: Env | Factory[Env], override: bool = False) -> Self:
        return self.replace(
            "env",
            as_build(env, dict),
            override=override,
            merge=merge_factory(merge_mapping),
        )

    def with_inherit_env(self, inherit: bool = True) -> Self:
        return self.replace(
            "inherit_env",
            inherit,
            override=True,
        )

    def with_stdin(
        self, data: bytes | str | Factory[bytes], override: bool = False
    ) -> Self:
        return self.replace(
            "stdin",
            as_build(data, lambda d: d.encode() if isinstance(d, str) else d),
            override=override,
        )

    def with_timeout(
        self, timeout: Timeout | Factory[Timeout], override: bool = False
    ) -> Self:
        return self.replace(
            "timeout",
            as_build(timeout),
            override=override,
        )

    # ----- execution control -------------------------

    def with_controller(
        self, controller: Controller | Factory[Controller], override: bool = False
    ) -> Self:
        return self.replace(
            "controller",
            as_build(controller),
            override=override,
        )

    def with_success(self, fn: SuccessFn, override: bool = False) -> Self:
        return self.replace(
            "success",
            const(fn),
            override=override,
        )

    def with_success_factory(
        self, fn: Factory[SuccessFn], override: bool = False
    ) -> Self:
        return self.replace(
            "success",
            fn,
            override=override,
        )

    # ----- policies ---------------------------------------------------

    def with_warmup(
        self, p: int | StoppingPolicy | Factory[StoppingPolicy], override: bool = False
    ) -> Self:
        """Set the warmup policy."""
        return self.replace(
            "warmup",
            as_build(p, coerce_policy),
            override=override,
        )

    def with_runs(
        self, p: int | StoppingPolicy | Factory[StoppingPolicy], override: bool = False
    ) -> Self:
        """Set the policy for the measured runs."""
        return self.replace(
            "runs",
            as_build(p, coerce_policy),
            override=override,
        )

    def with_benchmark_statistic(
        self, stat: BenchmarkStatistic | Factory[BenchmarkStatistic]
    ) -> Self:
        return self.replace(
            "benchmark_statistics",
            [as_build(stat)],
            override=False,
            merge=merge_sequence,
        )

    def with_execution_statistic(
        self, stat: ExecutionStatistic | Factory[ExecutionStatistic]
    ) -> Self:
        return self.replace(
            "execution_statistics",
            [as_build(stat)],
            override=False,
            merge=merge_sequence,
        )

    def with_outlier_detection(
        self, d: OutlierDetection, override: bool = False
    ) -> Self:
        """Set the outlier-detection strategy (`NoDetection()` = off)."""
        return self.replace(
            "outlier_detection",
            d,
            override=override,
        )

    def with_cooldown(self, seconds: float, override: bool = False) -> Self:
        """Pause this long between successive process executions."""
        return self.replace(
            "cooldown",
            seconds,
            override=override,
        )

    # ----- matrix --------------------------------------

    def with_matrix(self, **dims: MatrixAxis | Factory[MatrixAxis]) -> Self:
        """Add matrix dimensions, merging with any already declared ones."""
        return self.replace(
            "matrix",
            normalize_matrix(dims),
            override=False,
            merge=merge_matrix,
        )

    def add_matrix_skip(self, /, **kwargs: Any) -> Self:
        """Drop variants: kwargs AND-matched against dims. Multiple calls compose as OR."""
        if len(kwargs) == 0:
            raise ValueError("At least one predicate should be defined")

        def rule(b: Benchmark) -> bool:
            return any(k not in b.data or b.data[k] != v for k, v in kwargs.items())

        return self.replace(
            "filters",
            [rule],
            override=False,
            merge=merge_sequence,
        )

    # ----- filter --------------------------------------

    def with_filter(self, predicate: BenchmarkPred) -> Self:
        return self.replace(
            "filters",
            [predicate],
            override=False,
            merge=merge_sequence,
        )

    # ----- hooks --------------------------------------

    def _add_hook(self, hook: Factory[Hook]) -> Self:
        return self.replace(
            "hooks",
            [hook],
            override=False,
            merge=merge_sequence,
        )

    def with_hook(self, hook: Hook | Factory[Hook]) -> Self:
        return self._add_hook(as_build(hook))

    def with_setup(self, hook: Callable[[Benchmark], None]) -> Self:
        return self._add_hook(const(SetupHook(hook)))

    def with_teardown(self, hook: Callable[[Benchmark], None]) -> Self:
        return self._add_hook(const(TearDownHook(hook)))

    # ----- label -------------------------

    def with_label(self, fn: LabelFn, override: bool = False) -> Self:
        """Override how each variant's label renders in reports."""
        return self.replace(
            "label_fn",
            fn,
            override=override,
        )

    # ----- metrics ----------------------------------------------------

    def with_metric(
        self, *metrics: Metric | Factory[Metric], override: bool = False
    ) -> Self:
        """Add metrics."""
        return self.replace(
            "metrics",
            [as_build(m) for m in metrics],
            override=override,
            merge=merge_sequence,
        )

    # ----- inheritance ------------------------------------------------

    def inherit_from(self, over: BuilderBase) -> Self:
        """Fill the fields unset on `self` from the less specific `over`.
        The mergeable fields combine instead.
        """
        result = self
        for name in _BUILDER_FIELDS:
            if name in _BUILDER_MERGABLE_FIELDS:
                continue

            if getattr(self, name) is not None:
                continue

            val = getattr(over, name)
            if val is None:
                continue

            result = result.replace(
                name,
                val,
                override=True,
            )

        for name, merge in _BUILDER_MERGABLE_FIELDS.items():
            val = getattr(over, name)
            if val is None:
                continue

            result = result.replace(
                name,
                val,
                override=False,
                merge=merge,
            )

        return result


# ---------------------------------------------------------------------------
# Overlay helpers
# ---------------------------------------------------------------------------


def _or(l: bool, r: bool) -> bool:
    return l or r


_BUILDER_FIELDS = tuple(f.name for f in dataclasses.fields(BuilderBase))
_BUILDER_MERGABLE_FIELDS = {
    "env": merge_factory(
        merge_swap(merge_mapping)  # The "self" values should override the "over" ones
    ),
    "metrics": merge_sequence,
    "matrix": merge_matrix,
    "filters": merge_sequence,
    "inherit_env": _or,
    "hooks": merge_swap(
        merge_sequence
    ),  # The higher-level hooks should run before the lower levels
    "benchmark_statistics": merge_sequence,
    "execution_statistics": merge_sequence,
}
