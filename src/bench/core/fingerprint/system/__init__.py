from __future__ import annotations

import platform

from bench.core.fingerprint.base import Fingerprint, Probe
from bench.core.fingerprint.system.common import base, is_system_environment
from bench.core.fingerprint.system.linux import collect_linux
from bench.core.fingerprint.system.macos import collect_macos


class SystemProbe(Probe):
    """Probe the host, dispatching on the platform."""

    def __init__(self) -> None:
        super().__init__()

    def collect(self) -> Fingerprint | None:
        base_fp = base()

        system = platform.system()
        if system == "Linux":
            return base_fp | collect_linux()
        elif system == "Darwin":
            return base_fp | collect_macos()
        else:
            return base_fp


__all__ = [
    "SystemProbe",
    "is_system_environment",
]
