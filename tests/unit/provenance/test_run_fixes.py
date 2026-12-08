"""Fixes after the critic: pending records, badge words, formats, footers and the text view."""

from __future__ import annotations

from pathlib import Path

import okasa as dt
from okasa.adapters import read
from okasa.provenance import load_plan
from okasa.provenance.runtext import run_rows, run_status
from okasa.provenance.slurm import parse_sacct, record_from_rows
from okasa.scene.badges import badge_band
from okasa.scene.execparts import limit_text

ROOT = Path(__file__).resolve().parents[3]
CIL = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "plan.run.synthetic.json"
FOLLOWUP = ROOT / "examples" / "slurm_followup"
CIL_CONFIG = (
    ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml"
)
PENDING = (
    "JobID|State|ExitCode|Partition|NNodes|AllocCPUS|Start|End|ElapsedRaw|TotalCPU|CPUTimeRAW"
    "|MaxRSS|ReqMem\n"
    "9|PENDING|0:0|p|1|0|Unknown|Unknown|0|00:00:00|0||4G\n"
)


def test_a_pending_record_keeps_no_measured_key() -> None:
    record = record_from_rows(parse_sacct(PENDING), "9")
    assert record["slurm.state"] == "PENDING" and record["slurm.partition"] == "p"
    for key in ("elapsed_s", "cpu_hours", "cpu_used_s", "max_rss_bytes", "exit_code", "cpus"):
        assert f"slurm.{key}" not in record
    assert record["slurm.req_mem_bytes"] == 4 * 1024**3


def test_pending_is_a_word_and_a_final_state_without_a_start_did_not_start() -> None:
    rows = {r.node: r for r in run_rows(load_plan(CIL))}
    assert run_status(rows["quantiles"]) == (None, "pending", False)
    row = rows["quantiles"]
    row.state = "FAILED"
    assert run_status(row) == ("warn", "did not start", False)


def test_a_time_limit_prints_as_h_mm_ss() -> None:
    assert limit_text("00:30:00") == "0:30:00" and limit_text("02:00:00") == "2:00:00"
    assert limit_text("30") == "0:30:00" and limit_text("1-12:00:00") == "36:00:00"


def test_total_exit_is_not_applicable_and_the_footer_is_plain() -> None:
    text = load_plan(CIL).text("brief")
    total = next(line for line in text.splitlines() if line.strip().startswith("total"))
    assert " ·  " in total and "?" not in total
    assert "elapsed of an array and of the total: first start to last end, waits included." in text
    assert "CPU h: CPU time allocated" in text


def test_the_badge_band_is_a_line_each_and_three_pixels() -> None:
    rows = {r.node: r for r in run_rows(load_plan(CIL))}
    assert badge_band(rows["subtract"], 300.0) == 17.0
    assert badge_band(rows["apply"], 300.0) == 31.0
    assert badge_band(None, 300.0) == 0.0


def test_a_meaning_with_a_colon_in_brackets_is_not_cut() -> None:
    from okasa.provenance.text import _split

    assert _split("pathway (subset_dict: SSP2, SSP3). More.") == (
        "pathway (subset_dict: SSP2, SSP3)",
        "More.",
    )
    assert _split("scenarios: a, b")[0] == "scenarios"


def test_the_plan_of_a_run_that_ran_does_not_say_nothing_was_run() -> None:
    flow = read(str(CIL_CONFIG), adapter="cil_regionalization").flow
    flow.bind_plan(load_plan(CIL))
    words = [t.plain for t, _ in flow.scene(layout="mission").texts()]
    assert not any("read no record of a run" in w for w in words)
    assert "Badges: recorded elapsed · max RSS. Slurm records of 2026-11-28." in words


def test_the_follow_up_fixture_draws_records_on_the_cards() -> None:
    flow = dt.load(FOLLOWUP / "spec.yaml")
    flow.bind_plan(load_plan(FOLLOWUP / "plan.run.synthetic.json"))
    words = " ".join(t.plain for t, _ in flow.scene(layout="hpc-swimlanes").texts())
    assert "recorded 0:00:35" in words and "of 0:05:00" in words
    assert "longest task 0:39:30" in words
    assert "synthetic run: completed in" not in words  # the card has the time already
