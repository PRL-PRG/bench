# IMPORTANT: Do not add `from __future__ import annotations` as it breaks SystemEnvironment

import contextlib
import os
import platform
from collections.abc import Mapping
from datetime import datetime
from typing import Any, NotRequired, TypedDict

from bench.core.fingerprint.base import Diagnostic, Fingerprint


class SystemEnvironment(TypedDict):
    """Machine facts at run time. A missing key means unknown or not applicable."""

    timestamp: str
    hostname: str
    system: str
    release: str
    machine: str
    python_version: str

    logical_cpus: NotRequired[int]
    load_avg: NotRequired[list[float]]

    niceness: NotRequired[int]


class UnixSystemEnvironment(TypedDict, total=False):
    cpu_model: str
    physical_cpus: int
    smt_enabled: bool
    swap_in_use: bool
    on_battery: bool


def is_system_environment(inst: Mapping[str, Any]) -> bool:
    for name in SystemEnvironment.__required_keys__:
        if name not in inst:
            return False

    return True


# Warn when the 1-minute load exceeds this fraction of the logical CPUs.
LOAD_FRACTION = 0.5


def check_unix(env: UnixSystemEnvironment) -> list[Diagnostic]:
    diagnostics = list[Diagnostic]()

    if env.get("smt_enabled", False):
        diagnostics.append(
            Diagnostic(
                "warn",
                "SMT/hyper-threading enabled; sibling threads contend for a core.",
                "echo off | sudo tee /sys/devices/system/cpu/smt/control",
            )
        )

    if env.get("swap_in_use", False):
        diagnostics.append(
            Diagnostic(
                "warn",
                "Swap is in use; paging adds latency spikes.",
                "sudo swapoff -a (or sudo sysctl -w vm.swappiness=0)",
            )
        )

    if env.get("on_battery", False):
        diagnostics.append(
            Diagnostic(
                "high",
                "Running on battery; the CPU is likely frequency-capped.",
                "connect AC power",
            )
        )

    return diagnostics


def base() -> Fingerprint:
    """The platform-independent facts, probed on every machine."""

    diagnostics = list[Diagnostic]()
    env = SystemEnvironment(
        timestamp=datetime.now().astimezone().isoformat(timespec="seconds"),
        hostname=platform.node(),
        system=platform.system(),
        release=platform.release(),
        machine=platform.machine(),
        python_version=platform.python_version(),
    )

    load_avg = None
    with contextlib.suppress(OSError, AttributeError):
        load_avg = os.getloadavg()
        env["load_avg"] = list(load_avg)

    if hasattr(os, "getpriority"):
        env["niceness"] = os.getpriority(os.PRIO_PROCESS, 0)

    logical_cpus = os.cpu_count()
    if logical_cpus is not None:
        env["logical_cpus"] = logical_cpus

    if (
        load_avg is not None
        and logical_cpus is not None
        and logical_cpus > 0
        and load_avg[0] > LOAD_FRACTION * logical_cpus
    ):
        diagnostics.append(
            Diagnostic(
                "warn",
                f"System under load (1-min load {load_avg[0]:.1f} over {logical_cpus} CPUs).",
                "close background processes before benchmarking",
            )
        )

    return Fingerprint(env, diagnostics)
