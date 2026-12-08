"""The DIMS rows of a plan: the statistic with a default mean, and a target of several id fields.

Every file here is synthetic. Arrays are zeros. Only shapes and element types are real.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from okasa.provenance import plan
from okasa.provenance.demo import write_cil
from okasa.provenance.files import read_facts

RUN_TIME = "2026-12-05T00:00:00Z"


def _demo(folder: Path) -> Path:
    """The cil demo with a small weights table. The config leaves include_mean to the default."""
    config = write_cil(folder, regions=40, targets=5, years=80)
    text = config.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.startswith("include_mean")]
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config


def _plan(config: Path, **kw: object) -> object:
    return plan(config, adapter="cil_regionalization", run_time=RUN_TIME, **kw)


def test_the_default_mean_is_listed_first_and_counted_in_concept_mode(tmp_path: Path) -> None:
    config = _demo(tmp_path)
    assert "include_mean" not in config.read_text(encoding="utf-8")
    document = _plan(config)
    statistic = document.dim("statistic")  # type: ignore[attr-defined]
    assert statistic.values == ["mean", "0.05", "0.17", "0.5", "0.83", "0.95"]
    assert statistic.size is None
    assert "mean, 0.05, 0.17" in document.text()  # type: ignore[attr-defined]


def test_the_size_of_an_introduced_dimension_is_its_size_at_the_last_step(tmp_path: Path) -> None:
    """The mean step introduces one value and the quantile step five. The table holds six."""
    document = _plan(_demo(tmp_path), inspect=True)
    statistic = document.dim("statistic")  # type: ignore[attr-defined]
    assert statistic.values is not None and statistic.values[0] == "mean"
    assert statistic.size == 6 == len(statistic.values)
    # a dimension that a load holds keeps the size of the load
    assert document.dim("hierid").size == 40  # type: ignore[attr-defined]
    assert document.dim("target").size == 5  # type: ignore[attr-defined]
    assert document.dim("year").size == 80  # type: ignore[attr-defined]
    text = document.text()  # type: ignore[attr-defined]
    row = next(line for line in text.splitlines() if " statistic  " in line and "mean," in line)
    assert " 6 (mean, 0.05" in row


def test_a_mean_that_the_config_turns_off_is_not_listed(tmp_path: Path) -> None:
    config = _demo(tmp_path)
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "[stats]\n", "[stats]\ninclude_mean = false\n", 1
        ),
        encoding="utf-8",
    )
    document = _plan(config, inspect=True)
    statistic = document.dim("statistic")  # type: ignore[attr-defined]
    assert statistic.values == ["0.05", "0.17", "0.5", "0.83", "0.95"]
    assert statistic.size == 5


def _two_id_fields(folder: Path, config: Path) -> None:
    """A weights table whose targets are the pairs (ISO, ID_1). It has 6 pairs."""
    rows = 40
    iso = [("AAA", "BBB")[(i // 3) % 2] for i in range(rows)]
    unit = [("x", "y", "z")[i % 3] for i in range(rows)]
    frame = pd.DataFrame(
        {"hierid": [f"R{i:05d}" for i in range(rows)], "ISO": iso, "ID_1": unit, "pop": 1.0}
    )
    frame.to_parquet(folder / "weights" / "weights.parquet", index=False)
    path = folder / "weights" / "weights.manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    # row_counts.regions is not a count of distinct targets, and the plan does not read it
    manifest.update(id_fields=["ISO", "ID_1"], row_counts={"regions": 99})
    path.write_text(json.dumps(manifest), encoding="utf-8")


def test_several_id_fields_count_their_distinct_tuples_in_inspect_mode(tmp_path: Path) -> None:
    config = _demo(tmp_path)
    _two_id_fields(tmp_path, config)
    document = _plan(config, inspect=True)
    target = document.dim("target")  # type: ignore[attr-defined]
    # 2 values of ISO, 3 of ID_1, and 6 pairs
    assert target.size == 6


def test_one_id_field_still_counts_its_distinct_values(tmp_path: Path) -> None:
    document = _plan(_demo(tmp_path), inspect=True)
    assert document.dim("target").size == 5  # type: ignore[attr-defined]


def test_a_concept_plan_reads_no_table_and_the_target_stays_unknown(tmp_path: Path) -> None:
    config = _demo(tmp_path)
    _two_id_fields(tmp_path, config)
    assert _plan(config).dim("target").size is None  # type: ignore[attr-defined]


@pytest.mark.parametrize("suffix", [".parquet", ".csv"])
def test_a_table_counts_the_distinct_tuples_of_the_columns_that_name_one_dimension(
    tmp_path: Path, suffix: str
) -> None:
    frame = pd.DataFrame(
        {
            "hierid": list("abcdef"),
            "ISO": ["A", "A", "A", "B", "B", "B"],
            "ID_1": [1, 2, 3, 1, 2, 3],
            "pop": 1.0,
        }
    )
    path = tmp_path / f"w{suffix}"
    if suffix == ".csv":
        frame.to_csv(path, index=False)
    else:
        frame.to_parquet(path, index=False)
    facts = read_facts(path, {"hierid": "hierid", "ISO": "target", "ID_1": "target"}, {"target"})
    assert facts.sizes == {"hierid": 6, "target": 6}
    only = read_facts(path, {"ISO": "target"}, {"target"})
    assert only.sizes == {"target": 2}
