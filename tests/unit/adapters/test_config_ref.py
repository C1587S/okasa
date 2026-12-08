"""Config records of a derived flow: round trip, config tracks and check keys."""

from __future__ import annotations

import pytest

from okasa.adapters import read
from okasa.spec.io import loads
from tests.unit.adapters.helpers import CIL, CIL_WL, DSCIM

CONFIGS = [(CIL, "cil_regionalization"), (CIL_WL, "cil_regionalization"), (DSCIM, "dscim")]


@pytest.mark.parametrize(("config", "adapter"), CONFIGS, ids=["cil", "cil_wl", "dscim"])
def test_round_trip(config: object, adapter: str) -> None:
    flow = read(config, adapter=adapter).flow  # type: ignore[arg-type]
    again = loads(flow.to_yaml())
    assert again == flow.spec
    records = [r for n in again.nodes for r in n.config]
    assert records and all(r.value is None or len(r.value) <= 200 for r in records)


def test_config_track_follows_the_key() -> None:
    model = read(CIL, adapter="cil_regionalization").flow.model()
    track = model.track("config:stats.quantiles")
    assert "quantiles#statistic" in track.rows and "out#statistic" in track.rows
    assert track.starts == ("quantiles",)
    alone = model.track("config:weights.dir")
    assert alone.nodes == ("wts",), "a key without a row still names its node"


def test_checks_carry_their_key() -> None:
    result = read(CIL, adapter="cil_regionalization")
    keyed = [c for c in result.checks if c.key is not None]
    # the five refusals of the library are facts of the data and carry no config key
    assert len(keyed) >= len(result.checks) - 8
    model = result.flow.model()
    apply = model.node("apply")
    assert any(c.key == "data.kind" for c in apply.checks)


def test_equal_input_gives_equal_bytes() -> None:
    first = read(DSCIM, adapter="dscim")
    second = read(DSCIM, adapter="dscim")
    assert first.flow.to_yaml() == second.flow.to_yaml()
    assert first.report() == second.report()
    assert first.config.sha256 == second.config.sha256
