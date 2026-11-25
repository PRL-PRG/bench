"""The data model over benchmark execution."""

from __future__ import annotations

import dataclasses
import itertools
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, overload

from cattrs import structure, unstructure

from bench.core.fingerprint import Fingerprint
from bench.core.fingerprint.base import Diagnostic
from bench.model.benchmark import Variant, format_identifier
from bench.model.invocation import Command

if TYPE_CHECKING:
    from _typeshed import SupportsWrite

type Direction = Literal["lower better", "higher better", "uncomparable"]

type Annotation = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Sample:
    """One parsed metric value, e.g. a time in seconds."""

    metric: str
    value: float
    unit: str = ""
    direction: Direction = "uncomparable"

    iteration: int | None = None
    "Process sample if `None`, otherwise it belongs to an iteration"

    extra: Annotation = field(default_factory=dict[str, Any])


@dataclass(frozen=True, slots=True)
class Iteration:
    """One measurement within an Execution: the Samples sharing one iteration
    index."""

    samples: Sequence[Sample] = field(default_factory=list[Sample])
    stats: Annotation = field(default_factory=dict[str, Any])

    def add_sample(self, sample: Sample) -> Iteration:
        return dataclasses.replace(self, samples=[*self.samples, sample])


@dataclass(frozen=True, slots=True)
class Execution:
    """One subprocess run: its outcome, the Iterations measured from it and any
    whole-process Samples."""

    suite: str
    benchmark: str
    runtime: float
    variant: Variant = Variant()
    variant_label: str = ""
    run: int = 1
    command: Command = ()
    cwd: str = ""
    env: dict[str, str] = field(default_factory=dict[str, str])
    returncode: int = 0
    failure: str | None = None
    message: str = ""
    stdout: str = ""
    stderr: str = ""
    iterations: list[Iteration] = field(default_factory=list[Iteration])
    process_samples: list[Sample] = field(default_factory=list[Sample])

    stats: Annotation = field(default_factory=dict[str, Any])

    def is_failure(self) -> bool:
        return self.failure is not None

    def identifier(self) -> str:
        return format_identifier(
            self.suite,
            self.benchmark,
            self.variant,
            self.run,
            variant_label=self.variant_label,
        )


@dataclass(slots=True)
class Report:
    """All Executions from a benchmarking session, plus the machine fingerprint
    (which carries its diagnostics)."""

    executions: list[Execution] = field(default_factory=list[Execution])
    fingerprint: Fingerprint | None = None

    @property
    def failures(self) -> list[Execution]:
        """Executions judged as failed."""
        return [ex for ex in self.executions if ex.is_failure()]

    def metrics(self) -> list[str]:
        """Distinct metric names across iterations and whole-process samples,
        first-seen order."""
        return list(
            dict.fromkeys(
                s.metric
                for ex in self.executions
                for s in itertools.chain(
                    (s for it in ex.iterations for s in it.samples),
                    ex.process_samples,
                )
            )
        )

    def variant_keys(self) -> list[str]:
        """Stable list of matrix-dimension names across all executions, first-seen order."""
        res = list[str]()
        for ex in self.executions:
            for k in ex.variant.keys():
                if k not in res:
                    res.append(k)

        return res

    def samples_extra_keys(self) -> list[str]:
        iter_samples = (
            s for e in self.executions for i in e.iterations for s in i.samples
        )
        process_samples = (s for e in self.executions for s in e.process_samples)
        samples = itertools.chain(iter_samples, process_samples)

        return list(set(k for s in samples for k in s.extra.keys()))

    def add(self, execution: Execution) -> None:
        self.executions.append(execution)

    def add_all(self, executions: Iterable[Execution]) -> None:
        self.executions.extend(executions)


# ---------------------------------------------------------------------------
# Format
# ---------------------------------------------------------------------------


def diagnostic_excerpt(stdout: str, stderr: str, *, max_len: int = 80) -> str:
    """Last non-empty line of stderr (then stdout), truncated, for failures."""
    for text in (stderr, stdout):
        if not text:
            continue
        for line in reversed(text.splitlines()):
            stripped = line.strip()
            if stripped:
                return stripped[:max_len] + ("…" if len(stripped) > max_len else "")
    return "(no output)"


# ---------------------------------------------------------------------------
# Serialize
# ---------------------------------------------------------------------------


_OUTPUT_FIELDS = ("stdout", "stderr", "env")


@overload
def report_to_json(
    report: Report,
    /,
    *,
    include_output: bool = False,
    compact: bool = False,
    fp: None = None,
) -> str: ...
@overload
def report_to_json(
    report: Report,
    /,
    *,
    include_output: bool = False,
    compact: bool = False,
    fp: SupportsWrite[str],
) -> None: ...


def report_to_json(
    report: Report,
    /,
    *,
    include_output: bool = False,
    compact: bool = False,
    fp: SupportsWrite[str] | None = None,
) -> str | None:
    """Serialize a Report. `stdout`/`stderr`/`env` are dropped unless
    `include_output`."""
    raw = unstructure(report)
    # cattrs unstructures `Fingerprint` as a plain Mapping, dropping its
    # diagnostics, so they are written as a top-level sibling instead.
    raw["diagnostics"] = (
        unstructure(list(report.fingerprint.diagnostics))
        if report.fingerprint is not None
        else []
    )
    if not include_output:
        for ex in raw.get("executions", []):
            for f in _OUTPUT_FIELDS:
                ex.pop(f, None)

    kwargs: dict[str, Any] = {"indent": 2}
    if compact:
        kwargs = {"indent": 0, "separators": (",", ":")}

    if fp is not None:
        json.dump(raw, fp, **kwargs)
    else:
        return json.dumps(raw, **kwargs)


def report_from_json(text: str) -> Report:
    raw = json.loads(text)
    diagnostics = raw.pop("diagnostics", [])
    report = structure(raw, Report)
    if report.fingerprint is not None:
        report.fingerprint = dataclasses.replace(
            report.fingerprint,
            diagnostics=structure(diagnostics, list[Diagnostic]),
        )
    return report
