"""Machine diagnostics.

Each collector emits the diagnostics for the facts it reads, alongside them on
the `Fingerprint`, and a fact it could not read raises nothing. Linux collectors
read a sysfs/proc tree (here a fake one under tmp_path).
"""

import os
from pathlib import Path

import pytest

from bench.core.fingerprint import Fingerprint
from bench.core.fingerprint.base import Diagnostic, print_diagnostics
from bench.core.fingerprint.system.common import base
from bench.core.fingerprint.system.linux import collect_linux
from bench.core.fingerprint.system.macos import collect_macos


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _clean_linux_tree(root: Path) -> None:
    cpu = root / "sys/devices/system/cpu"
    _write(cpu / "cpu0/cpufreq/scaling_governor", "performance\n")
    _write(cpu / "intel_pstate/no_turbo", "1\n")
    _write(cpu / "smt/control", "off\n")
    _write(
        root / "sys/kernel/mm/transparent_hugepage/enabled", "always madvise [never]\n"
    )
    _write(root / "proc/sys/kernel/randomize_va_space", "0\n")
    _write(root / "proc/sys/kernel/perf_event_paranoid", "2\n")
    _write(root / "proc/swaps", "Filename\tType\t\tSize\tUsed\tPriority\n")
    _write(root / "sys/class/power_supply/AC/online", "1\n")


def _linux(root: Path, **files: str) -> Fingerprint:
    """A clean Linux tree with `files` (path relative to root -> content) overlaid."""
    _clean_linux_tree(root)
    for rel, text in files.items():
        _write(root / rel, text)
    return collect_linux(root=root)


@pytest.fixture
def quiet_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "getloadavg", lambda: (0.1, 0.1, 0.1))
    monkeypatch.setattr(os, "cpu_count", lambda: 8)


def test_no_diagnostics_on_clean_machine(tmp_path: Path, quiet_load: None):
    assert list((base() | _linux(tmp_path)).diagnostics) == []


def test_unrecorded_facts_are_skipped(tmp_path: Path):
    # An empty tree: nothing observed, nothing diagnosed.
    assert list(collect_linux(root=tmp_path).diagnostics) == []
    assert list(collect_macos(run=lambda _cmd: None).diagnostics) == []


def test_governor_not_performance_is_high(tmp_path: Path):
    diags = _linux(
        tmp_path,
        **{"sys/devices/system/cpu/cpu0/cpufreq/scaling_governor": "powersave\n"},
    ).diagnostics
    assert len(diags) == 1
    assert diags[0].severity == "high"
    assert "cpupower" in (diags[0].fix or "")


def test_turbo_enabled_warns(tmp_path: Path):
    diags = _linux(
        tmp_path, **{"sys/devices/system/cpu/intel_pstate/no_turbo": "0\n"}
    ).diagnostics
    assert [d.severity for d in diags] == ["warn"]


def test_aslr_enabled_warns_with_setarch_fix(tmp_path: Path):
    diags = _linux(
        tmp_path, **{"proc/sys/kernel/randomize_va_space": "2\n"}
    ).diagnostics
    assert len(diags) == 1
    assert "setarch" in (diags[0].fix or "")


def test_smt_enabled_warns(tmp_path: Path):
    # A Unix-wide fact: checked once, not once per platform.
    diags = _linux(
        tmp_path, **{"sys/devices/system/cpu/smt/control": "on\n"}
    ).diagnostics
    assert [d.severity for d in diags] == ["warn"]


def test_thp_enabled_warns(tmp_path: Path):
    diags = _linux(
        tmp_path,
        **{"sys/kernel/mm/transparent_hugepage/enabled": "[always] madvise never\n"},
    ).diagnostics
    assert [d.severity for d in diags] == ["warn"]
    assert "transparent_hugepage" in (diags[0].fix or "")


def test_swap_in_use_warns(tmp_path: Path):
    # A Unix-wide fact: checked once, not once per platform.
    diags = _linux(
        tmp_path,
        **{
            "proc/swaps": "Filename\tType\t\tSize\tUsed\tPriority\n"
            "/dev/sda2\tpartition\t8000000\t1024\t-2\n"
        },
    ).diagnostics
    assert [d.severity for d in diags] == ["warn"]


def test_on_battery_is_high(tmp_path: Path):
    # A Unix-wide fact: checked once, not once per platform.
    diags = _linux(tmp_path, **{"sys/class/power_supply/AC/online": "0\n"}).diagnostics
    assert [d.severity for d in diags] == ["high"]


def test_low_power_mode_is_high_with_pmset_fix():
    canned: dict[tuple[str, ...], str] = {("pmset", "-g"): " lowpowermode         1\n"}
    diags = collect_macos(run=lambda cmd: canned.get(tuple(cmd))).diagnostics
    assert diags[0].severity == "high"
    assert "pmset" in (diags[0].fix or "")


def test_high_load_warns(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(os, "getloadavg", lambda: (7.0, 6.0, 5.0))
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    assert [d.severity for d in base().diagnostics] == ["warn"]


# ----- print_diagnostics -------------------------------------------------------


def test_print_diagnostics_prints_nothing_without_findings(capsys):
    print_diagnostics([], "Checks")
    assert capsys.readouterr().out == ""


def test_print_diagnostics_tags_each_finding_by_severity_with_its_fix(capsys):
    print_diagnostics(
        [
            Diagnostic("high", "On battery.", "connect AC power"),
            Diagnostic("warn", "Turbo on."),
        ],
        "Checks",
    )
    lines = capsys.readouterr().out.splitlines()
    assert "Checks:" in lines
    assert any("✗" in ln and "On battery." in ln for ln in lines)
    assert any("fix:" in ln and "connect AC power" in ln for ln in lines)
    assert any("!!" in ln and "Turbo on." in ln for ln in lines)
    # a finding without a fix gets no fix line
    assert sum("fix:" in ln for ln in lines) == 1


def test_print_diagnostics_does_not_interpret_markup_in_findings(capsys):
    # Messages and fixes carry shell commands and sysfs paths; brackets in them
    # are text, not rich markup.
    print_diagnostics(
        [Diagnostic("warn", "THP is '[madvise]'.", "echo [never] > enabled")],
        "Checks",
    )
    out = capsys.readouterr().out
    assert "'[madvise]'" in out
    assert "echo [never] > enabled" in out
