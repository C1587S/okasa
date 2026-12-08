"""Adapters never import the tools, run a command or open a connection."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import textwrap
from typing import Any

import pytest

from okasa.adapters import read
from tests.unit.adapters.helpers import CIL, CIL_WL, DSCIM, ROOT

CONFIGS = [(CIL, "cil_regionalization"), (CIL_WL, "cil_regionalization"), (DSCIM, "dscim")]


def test_no_tool_import() -> None:
    """A fresh interpreter that refuses both tools still reads every synthetic config."""
    script = textwrap.dedent(
        f"""
        import sys
        from importlib.abc import MetaPathFinder

        class Refuse(MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in ("cil_regionalization", "dscim"):
                    raise ImportError("blocked: " + name)
                return None

        sys.meta_path.insert(0, Refuse())
        from okasa.adapters import read
        for path, adapter in {[(str(p), a) for p, a in CONFIGS]!r}:
            for inspect in (False, True):
                result = read(path, adapter=adapter, inspect=inspect)
                assert result.checks and result.flow.model().nodes
        tops = {{name.split(".")[0] for name in sys.modules}}
        assert not tops & {{"cil_regionalization", "dscim"}}, tops
        print("ok")
        """
    )
    src = str(ROOT / "src")
    env = {**os.environ, "PYTHONPATH": src + os.pathsep + os.environ.get("PYTHONPATH", "")}
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


def test_no_exec_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Commands and sockets raise. Reading still works, with and without inspect."""

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an adapter tried to run a command or open a connection")

    for name in ("Popen", "run", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, refuse)
    for name in ("system", "popen", "execv", "execvp", "spawnv"):
        monkeypatch.setattr(os, name, refuse)
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for path, adapter in CONFIGS:
        for inspect in (False, True):
            result = read(path, adapter=adapter, inspect=inspect)
            assert result.flow.model().issues == ()
