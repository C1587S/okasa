"""Run records and the data preview in the view payload (round 5, M6). All data is synthetic."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.provenance import PlanDocument
from okasa.provenance.model import ConfigRef, DimSize, Output, PlanDim, Step, Tool
from okasa.scene.primitives import Text
from okasa.view.html import page_policy, to_interactive_html
from okasa.view.payload import ViewPayload
from okasa.view.preview import MAX_LINE, TABLE_COLS, TABLE_ROWS, preview_views

ROOT = Path(__file__).resolve().parents[3]
CIL = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
RUN_PLAN = CIL / "plan.run.synthetic.json"

#: Field labels of the Run section, in print order.
ORDER = [
    "state",
    "exit code",
    "job",
    "job step",
    "partition",
    "nodes, CPUs",
    "start, end",
    "elapsed",
    "CPU allocated",
    "CPU used",
    "max RSS",
    "requested memory",
    "source",
]


def adapter_flow() -> dt.Flow:
    """The flow of the cil_regionalization adapter, read from its synthetic config."""
    from okasa.adapters import read

    return read(CIL / "config.synthetic.toml", adapter="cil_regionalization").flow


def bound() -> dt.Flow:
    flow = adapter_flow()
    flow.bind_plan(PlanDocument.from_json(RUN_PLAN.read_text(encoding="utf-8")))
    return flow


def nodes(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {n["id"]: n for n in payload["nodes"]}


def test_badge_lines_are_the_text_of_the_static_badge() -> None:
    flow = bound()
    payload = flow.view_payload()
    figure = {
        item.text
        for item, _, _ in flow.scene(layout="mission").walk()
        if isinstance(item, Text) and isinstance(item.text, str)
    }
    seen = 0
    for node in nodes(payload).values():
        for line in (node.get("run") or {}).get("badge", []):
            assert line["text"] in figure
            seen += 1
    assert seen >= 4
    by_id = nodes(payload)
    assert [line["text"] for line in by_id["subtract"]["run"]["badge"]] == ["0:05:12 · 1.2 GiB"]
    apply = by_id["apply"]["run"]["badge"]
    assert apply[0] == {"shape": "fail", "text": "1 of 8 failed", "status": True}
    assert apply[1]["text"] == "span 0:42:18 · 7.9 GiB" and apply[1]["status"] is False
    assert by_id["quantiles"]["run"]["badge"][0]["shape"] is None  # pending: a word, no shape
    assert [line["text"] for line in by_id["quantiles"]["run"]["badge"]] == ["pending"]


def test_run_fields_follow_the_design_order() -> None:
    by_id = nodes(bound().view_payload())
    fields = by_id["subtract"]["run"]["fields"]
    assert [f["label"] for f in fields] == ORDER
    values = {f["label"]: f for f in fields}
    assert values["job"]["value"] == "7301101" and values["job"]["copyable"] is True
    assert values["elapsed"]["value"] == "0:05:12"
    assert values["max RSS"]["value"] == "1.2 GiB"
    assert values["max RSS"]["note"] == "1,288,489,984 B · peak of one task, sampled"
    assert values["source"]["value"] == "sacct, read 2026-11-29 · synthetic"
    assert sum(1 for f in fields if f.get("copyable")) == 1


def test_an_array_adds_task_lines_and_the_longest_task() -> None:
    run = nodes(bound().view_payload())["apply"]["run"]
    assert run["tasks"] == [
        {"count": 7, "state": "COMPLETED", "ids": "0-3,5-7"},
        {"count": 1, "state": "FAILED", "ids": "4"},
    ]
    values = {f["label"]: f for f in run["fields"]}
    assert values["job"]["value"] == "7301102_[0-7]"
    assert values["elapsed"]["value"] == "span 0:42:18"
    assert values["elapsed"]["note"] == "longest task 0:41:08"
    assert values["nodes, CPUs"]["value"] == "8 tasks × 4 CPU"
    assert values["state"]["shape"] == "fail"
    assert run["notes"] == [
        {"key": "user.note", "value": "task 4 hit one node. Resubmitted as 7301177"}
    ]


def test_a_pending_step_prints_the_dot() -> None:
    values = {
        f["label"]: f["value"] for f in nodes(bound().view_payload())["quantiles"]["run"]["fields"]
    }
    assert values["elapsed"] == values["max RSS"] == values["start, end"] == "·"
    assert values["state"] == "pending"


def test_no_record_means_no_run_view() -> None:
    flow = adapter_flow()
    payload = flow.view_payload()
    assert all(n["run"] is None for n in payload["nodes"])
    plan = PlanDocument.from_json(RUN_PLAN.read_text(encoding="utf-8"))
    plan.annotations.steps = {}
    plan.annotations.run = {}
    flow.bind_plan(plan)
    assert all(n["run"] is None for n in flow.view_payload()["nodes"])


def test_the_payload_validates_and_keeps_its_version() -> None:
    payload = bound().view_payload()
    ViewPayload.model_validate(payload)
    assert payload["payload_version"] == "0.3"
    assert payload["watch"] is False


# ------------------------------------------------------------------ preview


def synthetic_plan(root: Path, *, mode: str = "inspect") -> PlanDocument:
    import numpy as np
    import xarray as xr

    t = 2500
    values = np.arange(t, dtype="float64")[:, None, None] + np.zeros((t, 6, 5))
    values[3, :, :] = np.nan
    ds = xr.Dataset(
        {"y": (("t", "a", "b"), values, {"units": "mm"})},
        coords={
            "t": np.arange(1900, 1900 + t),
            "a": [f"A{i:02d}" for i in range(6)],
            "b": list("vwxyz"),
        },
        attrs={"synthetic": "true"},
    )
    ds.to_netcdf(root / "y.nc", engine="h5netcdf")
    dims = [
        PlanDim(name="t", role="time", size=t),
        PlanDim(name="a", role="spatial", size=6),
        PlanDim(name="b", role="ensemble", size=5),
    ]
    step = Step(
        id="y",
        number="1.1",
        group=1,
        op="load",
        title="y",
        outputs=[
            Output(
                name="y",
                symbol="y",
                dims=[DimSize(name=d.name, size=d.size) for d in dims],
                file="y.nc",
            )
        ],
    )
    return PlanDocument(
        tool=Tool(name="t", version="1", follows="r@1", adapter="a"),
        config=ConfigRef(path="config.synthetic.toml", sha256="0" * 64, format="toml"),
        okasa_version="0",
        run_time="2026-11-29T00:00:00Z",
        mode=mode,  # type: ignore[arg-type]
        dims=dims,
        steps=[step],
    )


def test_the_preview_reads_a_bounded_line_and_a_head_table(tmp_path: Path) -> None:
    view = preview_views(synthetic_plan(tmp_path), roots=[tmp_path])["y"]
    assert view.title == "y[a=A00, b=v] over t"
    assert view.synthetic is True and view.units == "mm"
    line = view.line
    assert line is not None
    assert len(line.values) <= MAX_LINE and line.stride == 3 and line.total == 2500
    assert (line.first, line.last) == ("1900", "4399")
    assert line.low == "0" and line.high == "2.5e+03"
    # Index 3 is NaN in the file. Every third value is read from index 0, so index 3 is the second.
    assert line.values[1] is None and line.nan == 1
    assert not any(isinstance(v, float) and math.isnan(v) for v in line.values)
    table = view.table
    assert table is not None
    assert (
        table.head == "t = 1900" and table.corner == "a" and table.columns == ["v", "w", "x", "y"]
    )
    assert len(table.rows) == TABLE_ROWS and all(len(r.cells) == TABLE_COLS for r in table.rows)
    assert [r.label for r in table.rows] == ["A00", "A01", "A02", "A03", "A04"]
    assert table.rows[0].cells == ["0", "0", "0", "0"]


def test_the_preview_never_loads_a_whole_array(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import xarray as xr

    plan = synthetic_plan(tmp_path)
    sizes: list[int] = []
    real = xr.DataArray.values.fget  # type: ignore[attr-defined]

    def spy(self: Any) -> Any:
        out = real(self)
        sizes.append(int(out.size))
        return out

    monkeypatch.setattr(xr.DataArray, "values", property(spy))
    preview_views(plan, roots=[tmp_path])
    assert sizes and max(sizes) <= MAX_LINE
    assert MAX_LINE < 2500 * 6 * 5


def test_messages_when_there_is_nothing_to_read(tmp_path: Path) -> None:
    concept = preview_views(synthetic_plan(tmp_path, mode="concept"), roots=[tmp_path])
    assert concept["y"].message == "No preview: concept mode."
    missing = synthetic_plan(tmp_path)
    (tmp_path / "y.nc").unlink()
    assert "not here" in (preview_views(missing, roots=[tmp_path])["y"].message or "")
    assert preview_views(None) == {}


def test_a_parquet_file_gives_its_first_rows(tmp_path: Path) -> None:
    import pandas as pd

    plan = synthetic_plan(tmp_path)
    frame = pd.DataFrame({"t": range(10), "a": ["A00"] * 10, "y": [float(i) for i in range(10)]})
    frame.to_parquet(tmp_path / "y.parquet")
    out = plan.steps[0].outputs[0].model_copy(update={"file": "y.parquet"})
    step = plan.steps[0].model_copy(update={"outputs": [out]})
    plan = plan.model_copy(update={"steps": [step]})
    view = preview_views(plan, roots=[tmp_path])["y"]
    assert view.table is not None and view.table.columns == ["t", "a", "y"]
    assert len(view.table.rows) == TABLE_ROWS
    assert view.line is not None and view.line.total == 10


def test_the_payload_carries_the_preview_of_the_synthetic_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import okasa.provenance.demo as demo
    from okasa.provenance import plan

    config = demo.write_demo("cil_regionalization", tmp_path / "demo")
    monkeypatch.chdir(config.parent)
    document = plan(config.name, adapter="cil_regionalization", inspect=True)
    flow = adapter_flow()
    flow.bind_plan(document)
    by_id = nodes(flow.view_payload())
    tree = by_id["tree"]["preview"]
    assert tree["synthetic"] is True and tree["line"]["total"] == 80
    assert tree["title"].endswith("over year")
    assert by_id["wts"]["preview"]["table"]["columns"] == ["hierid", "GID_1", "pop"]
    assert by_id["subtract"]["preview"]["message"] == "No preview: no file in the config."
    concept = adapter_flow().view_payload()
    assert all(n["preview"] is None for n in concept["nodes"])


# ------------------------------------------------------------------ the page of --watch


def test_a_watched_page_may_load_its_sidecar_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("okasa.view.html._load_bundle", lambda: ("console.log(1);", "a{}"))
    payload = adapter_flow().view_payload(watch=True)
    assert payload["watch"] is True
    page = to_interactive_html(payload)
    assert "script-src 'sha256-" in page and "'self' file:" in page
    plain = to_interactive_html(adapter_flow().view_payload())
    assert "file:" not in plain.split("</head>")[0].split("Content-Security-Policy")[1][:300]
    assert "'self'" not in plain.split("</head>")[0]
    assert page_policy("x", watch=True).count("file:") == 1
    assert "connect-src 'none'" in page_policy("x", watch=True)


def test_render_with_watch_writes_a_watched_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import okasa.watch as module
    from okasa.cli import main

    monkeypatch.setattr("okasa.view.html._load_bundle", lambda: ("console.log(1);", "a{}"))
    monkeypatch.setattr(module, "watch", lambda args, run, **_: run(args))
    out = tmp_path / "fig.html"
    assert (
        main(["render", str(ROOT / "examples/quickstart/spec.yaml"), "-o", str(out), "--watch"])
        == 0
    )
    assert '"watch":true' in out.read_text(encoding="utf-8").replace(" ", "")
    plain = tmp_path / "plain.html"
    assert main(["render", str(ROOT / "examples/quickstart/spec.yaml"), "-o", str(plain)]) == 0
    assert '"watch":false' in plain.read_text(encoding="utf-8").replace(" ", "")


def _views(edit: Any = None) -> tuple[PlanDocument, dict[str, Any]]:
    from okasa.view.runs import run_views

    plan = PlanDocument.from_json(RUN_PLAN.read_text(encoding="utf-8"))
    if edit is not None:
        edit(plan.annotations.steps)
    return plan, run_views(plan)


def _fields(view: Any) -> dict[str, Any]:
    return {f.label: f for f in view.fields}


def test_memory_ratio_only_for_one_cpu_on_one_node() -> None:
    _, views = _views()
    one = _fields(views["window_mean"])
    rss = one["max RSS"]
    assert rss.note == "256 MiB of 4 GiB requested · peak of one task, sampled"
    assert rss.ratio == 0.0625 and rss.percent == "6 %" and rss.over is False
    assert "requested memory" not in one  # the note holds the request
    many = _fields(views["subtract"])  # 2 CPUs: the two numbers only
    assert many["max RSS"].ratio is None and many["max RSS"].percent is None
    assert many["requested memory"].value == "8.0 GiB"


def test_memory_ratio_above_the_request_is_over() -> None:
    def edit(steps: Any) -> None:
        steps["window_mean"]["slurm.max_rss_bytes"] = int(4.12 * 1024**3)

    _, views = _views(edit)
    rss = _fields(views["window_mean"])["max RSS"]
    assert rss.over is True and rss.percent == "103 %"


def test_cpu_note_only_when_every_task_completed() -> None:
    _, views = _views()
    used = _fields(views["subtract"])["CPU used"]
    assert used.value == "0.14 CPU h (TotalCPU)" and used.note == "80 % of allocated"
    for step in ("apply", "window_mean"):  # failed tasks, a cancelled step
        assert _fields(views[step])["CPU used"].note is None


def test_not_stored_line_and_included_names() -> None:
    from okasa.provenance.slurm import NOT_STORED

    _, views = _views()
    line = f"Not stored: {', '.join(NOT_STORED)}. Add one with --slurm-include FIELD."
    assert views["subtract"].not_stored == line
    assert views["subtract"].stored_on_request is None

    def edit(steps: Any) -> None:
        steps["subtract"]["slurm.included"] = ["User", "JobName"]
        steps["subtract"]["slurm.user"] = "synthetic"

    _, views = _views(edit)
    view = views["subtract"]
    assert view.not_stored is not None and "User" not in view.not_stored
    assert "JobName" not in view.not_stored and "Account" in view.not_stored
    assert view.stored_on_request == "Stored on request: User, JobName."
