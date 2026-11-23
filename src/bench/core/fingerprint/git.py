"""Probe recording which commit of a working tree a benchmark ran against."""

from __future__ import annotations

import shutil
from pathlib import Path

from bench.core.fingerprint.base import Diagnostic, Fingerprint, Probe
from bench.core.process import execute
from bench.error import BenchError


class GitProbe(Probe):
    """The HEAD commit of `folder`, suffixed `(dirty)` when the tree has
    uncommitted changes. `None` when `folder` is not a git repository and
    `allow_failure=True`."""

    __slots__ = ("folder", "key", "git_binary", "allow_failure", "check_dirty")

    def __init__(
        self,
        folder: Path,
        *,
        key: str = "git commit",
        git_binary: str | Path | None = None,
        allow_failure: bool = False,
        check_dirty: bool = True,
    ) -> None:
        super().__init__()

        self.folder = folder.resolve()
        self.key = key
        self.allow_failure = allow_failure
        self.check_dirty = check_dirty

        if git_binary is None:
            git_binary = shutil.which("git")
            if git_binary is None:
                raise ValueError("No `git` binary is available in PATH")

        self.git_binary = str(git_binary)

    def collect(self) -> Fingerprint | None:
        diagnostics = list[Diagnostic]()

        commit = self.run_git("rev-parse", "HEAD")
        if commit is None:
            if self.allow_failure:
                return None
            else:
                raise BenchError("Git failed to run")

        # --no-optional-locks so probing never writes to someone else's index.
        dirty = self.run_git("--no-optional-locks", "status", "--porcelain")
        if dirty:
            commit += " (dirty)"
            if self.check_dirty:
                diagnostics.append(
                    Diagnostic(
                        "warn",
                        f"Git repository {str(self.folder)} is dirty",
                    )
                )

        return Fingerprint({self.key: commit}, diagnostics)

    def run_git(self, *args: str) -> str | None:
        res = execute(
            command=[self.git_binary, *args],
            cwd=self.folder,
            inherit_env=True,
        )
        return res.stdout.strip() if res.returncode == 0 else None
