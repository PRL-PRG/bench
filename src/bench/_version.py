from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version


def bench_version() -> str:
    try:
        return version("bench-framework")
    except PackageNotFoundError:
        return "<dev>"

