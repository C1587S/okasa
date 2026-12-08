"""Private paths and site files. Synthetic configs only."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from okasa.provenance.files import (
    SITE_NAME,
    Sites,
    absolute_paths,
    find_sites,
    found_path,
    is_external,
    parse_sites,
    relative,
    scrub,
    use_sites,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
EXAMPLE_SITES = EXAMPLES / "okasa.sites.example.toml"
REAL_SHAPED = [
    "config.warming_levels.synthetic.toml",
    "config.windows2.synthetic.toml",
]
PRIVATE_GCP = "/project/example-share/home_dirs/example-user/gcp/"
BARRED = ("/Volumes/", "/project/", "home_dirs", "/Users/", "example-user")
LAYOUTS = (None, "reductions", "method-steps", "mission", "datasheet")


@pytest.fixture(autouse=True)
def _no_site_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No site file from the environment or from the home folder."""
    monkeypatch.delenv("OKASA_SITES", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def _copy(name: str, tmp_path: Path, *, swap: tuple[str, str] | None = None) -> Path:
    """A copy of an example config in a folder with no site file above it."""
    folder = tmp_path / "work"
    folder.mkdir(exist_ok=True)
    text = (EXAMPLES / name).read_text(encoding="utf-8")
    if swap is not None:
        text = text.replace(*swap)
    target = folder / name
    target.write_text(text, encoding="utf-8")
    return target


def _sites(tmp_path: Path) -> Path:
    target = tmp_path / "sites" / "okasa.sites.toml"
    target.parent.mkdir(exist_ok=True)
    shutil.copy(EXAMPLE_SITES, target)
    return target


def _plan(config: Path, sites: Path | None = None) -> Any:
    from okasa.provenance import plan

    return plan(
        config,
        adapter="cil_regionalization",
        run_time="2026-11-29T00:00:00Z",
        sites=sites,
    )


def _result(config: Path, sites: Path | None = None) -> Any:
    from okasa.adapters import read

    return read(config, adapter="cil_regionalization", sites=sites)


def _outputs(config: Path, sites: Path | None = None) -> dict[str, str]:
    """Every text a reader can get from one config."""
    from okasa.provenance import build_plan, methods_paragraph
    from okasa.provenance.rocrate import rocrate_metadata

    result = _result(config, sites)
    document = build_plan(result, run_time="2026-11-29T00:00:00Z")
    texts = {
        "plan": document.to_json(),
        "spec": result.flow.to_yaml(),
        "text": document.text(),
        "text-math": document.text("math"),
        "methods": methods_paragraph(document, verbose=True),
        "rocrate": json.dumps(rocrate_metadata(document)),
        "checks": result.report() + result.checks_json(),
    }
    flow = result.flow.bind_plan(document)
    for layout in LAYOUTS:
        texts[f"svg:{layout}"] = flow.to_svg(None, layout) if layout else flow.to_svg()
    return texts


# ------------------------------------------------------------------ the rule


@pytest.mark.parametrize(
    "path",
    [
        "/project/example-share/home_dirs/example-user/repos/x",
        "/Volumes/example-share/home_dirs/example-user/x",
        "/project/example-share/gcp/outputs/x",
        "/Volumes/example-share/gcp/x",
    ],
)
def test_an_undeclared_absolute_path_keeps_its_last_component(path: str, tmp_path: Path) -> None:
    base = tmp_path / "cfg"
    assert relative(path, base, Sites()) == path.rsplit("/", 1)[1]
    assert found_path(path, base) == path.rsplit("/", 1)[1]
    assert is_external(path, base, Sites())
    assert scrub(f"reads {path} now", base, Sites()) == f"reads {path.rsplit('/', 1)[1]} now"
    assert absolute_paths(f"reads {path}", Sites()) == [path]


def test_the_example_site_file_maps_two_roots_to_one_name(tmp_path: Path) -> None:
    sites = parse_sites(EXAMPLE_SITES)
    base = tmp_path / "cfg"
    assert relative("/project/example-share/gcp/outputs/x", base, sites) == "share:gcp/outputs/x"
    assert relative("/Volumes/example-share/gcp/x", base, sites) == "share:gcp/x"
    assert relative("/project/example-share", base, sites) == "share:"
    assert relative("/project/example-share/home_dirs/example-user/repos/x", base, sites) == "x"
    assert relative("/Volumes/example-share/home_dirs/example-user/x", base, sites) == "x"
    assert absolute_paths("/project/example-share/gcp/x", sites) == ["/project/example-share/gcp/x"]
    assert absolute_paths("share:gcp/x", sites) == []


def test_a_root_matches_only_at_a_component_boundary(tmp_path: Path) -> None:
    sites = parse_sites(EXAMPLE_SITES)
    assert relative("/project/example-sharex/gcp/x", tmp_path, sites) == "x"
    assert relative("/project/example-share/../other/x", tmp_path, sites) == "x"


def test_the_longest_root_wins_and_a_name_equal_to_the_root_keeps_the_path(
    tmp_path: Path,
) -> None:
    site = tmp_path / "s.toml"
    site.write_text(
        '[roots]\n"/project" = "p:"\n"/project/surge" = "/project/surge"\n"/data" = "d"\n',
        encoding="utf-8",
    )
    sites = parse_sites(site)
    assert relative("/project/surge/tracks", tmp_path, sites) == "/project/surge/tracks"
    assert relative("/project/other/x", tmp_path, sites) == "p:other/x"
    assert relative("/data/a/b", tmp_path, sites) == "d/a/b"
    assert absolute_paths("/project/surge/tracks", sites) == []


def test_a_home_path_stays_private_under_a_declared_root(tmp_path: Path) -> None:
    site = tmp_path / "s.toml"
    site.write_text('[roots]\n"/Users" = "/Users"\n"/home" = "h:"\n"~" = "~"\n', encoding="utf-8")
    sites = parse_sites(site)
    assert relative("/Users/me/data/x.nc", tmp_path / "cfg", sites) == "x.nc"
    assert relative("/home/me/y.nc", tmp_path / "cfg", sites) == "y.nc"
    assert relative("~/z.nc", tmp_path / "cfg", sites) == "z.nc"
    assert absolute_paths("/Users/me/data/x.nc", sites) == ["/Users/me/data/x.nc"]


def test_other_places_keep_their_form(tmp_path: Path) -> None:
    base = tmp_path / "cfg"
    sites = Sites()
    assert relative("$SCRATCH/results", base, sites) == "$SCRATCH/results"
    assert relative("gs://bucket/a/b.zarr", base, sites) == "gs://bucket/a/b.zarr"
    assert relative("s3://bucket/a", base, sites) == "s3://bucket/a"
    assert relative("https://example.org/a", base, sites) == "https://example.org/a"
    assert relative(str(base / "data" / "x.nc"), base, sites) == "data/x.nc"
    assert relative("data/x.nc", base, sites) == "data/x.nc"
    assert scrub("see $SCRATCH/x and gs://b/c", base, sites) == "see $SCRATCH/x and gs://b/c"


def test_an_optional_part_of_a_path_stays_in_one_path(tmp_path: Path) -> None:
    text = "Written as /project/example-share/gcp/a/unmasked[/fair_<dims>]/risk_aversion.nc4."
    assert scrub(text, tmp_path, Sites()) == "Written as risk_aversion.nc4."


# ------------------------------------------------------------------ the lookup


def test_the_lookup_order_and_no_merging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outer = tmp_path / "a"
    inner = outer / "b" / "c"
    inner.mkdir(parents=True)
    (outer / SITE_NAME).write_text('[roots]\n"/one" = "one:"\n', encoding="utf-8")
    assert find_sites(inner).roots == (("/one", "one:"),)  # nearest file, found in a parent
    (outer / "b" / SITE_NAME).write_text('[roots]\n"/two" = "two:"\n', encoding="utf-8")
    assert find_sites(inner).roots == (("/two", "two:"),)  # the nearer file wins, no merging
    env = tmp_path / "env.toml"
    env.write_text('[roots]\n"/env" = "env:"\n', encoding="utf-8")
    monkeypatch.setenv("OKASA_SITES", str(env))
    assert find_sites(inner).roots == (("/env", "env:"),)
    explicit = tmp_path / "explicit.toml"
    explicit.write_text('[roots]\n"/exp" = "exp:"\n', encoding="utf-8")
    assert find_sites(inner, explicit).roots == (("/exp", "exp:"),)
    monkeypatch.delenv("OKASA_SITES")
    user = tmp_path / "home" / ".config" / "okasa" / "sites.toml"
    user.parent.mkdir(parents=True)
    user.write_text('[roots]\n"/usr" = "usr:"\n', encoding="utf-8")
    assert find_sites(tmp_path / "elsewhere").roots == (("/usr", "usr:"),)
    assert find_sites(inner).roots == (("/two", "two:"),)  # a nearby file beats the user file


def test_no_file_means_no_roots(tmp_path: Path) -> None:
    assert find_sites(tmp_path) == Sites()
    with pytest.raises(FileNotFoundError):
        find_sites(tmp_path, tmp_path / "missing.toml")


def test_a_bad_site_file_is_an_error_that_names_it(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text('[roots]\n"/x" = 3\n', encoding="utf-8")
    with pytest.raises(ValueError, match="bad.toml"):
        parse_sites(bad)
    bad.write_text("[roots\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid TOML"):
        parse_sites(bad)


def test_a_parsed_file_is_cached_per_path(tmp_path: Path) -> None:
    site = tmp_path / "s.toml"
    site.write_text('[roots]\n"/a" = "a:"\n', encoding="utf-8")
    assert parse_sites(site) is parse_sites(site)


def test_use_sites_sets_the_file_for_a_block(tmp_path: Path) -> None:
    site = tmp_path / "s.toml"
    site.write_text('[roots]\n"/a" = "a:"\n', encoding="utf-8")
    assert scrub("/a/b/c", tmp_path / "cfg") == "c"
    with use_sites(site):
        assert scrub("/a/b/c", tmp_path / "cfg") == "a:b/c"
    assert scrub("/a/b/c", tmp_path / "cfg") == "c"


# ------------------------------------------------------------------ the real-shaped configs


@pytest.mark.parametrize("name", REAL_SHAPED)
def test_no_private_text_reaches_a_reader_without_a_site_file(name: str, tmp_path: Path) -> None:
    config = _copy(name, tmp_path)
    for kind, text in _outputs(config).items():
        for bar in BARRED:
            assert bar not in text, f"{kind} holds {bar!r}"


@pytest.mark.parametrize("name", REAL_SHAPED)
def test_a_site_file_shows_the_declared_root_and_never_a_home_folder(
    name: str, tmp_path: Path
) -> None:
    config = _copy(name, tmp_path)
    outputs = _outputs(config, _sites(tmp_path))
    if "/gcp/" in config.read_text(encoding="utf-8"):  # the corn config names a gcp tree
        assert "share:gcp/" in outputs["plan"]
        assert "share:gcp/" in outputs["spec"]
        assert "share:gcp/" in "\n".join(outputs.values())
    for kind, text in outputs.items():
        for bar in ("home_dirs", "example-user", "/Volumes/", "/project/", "/Users/"):
            assert bar not in text, f"{kind} holds {bar!r}"


# ------------------------------------------------------------------ the command line


@pytest.mark.parametrize("view", ["spec", "plan", "checks", "svg"])
def test_okasa_plan_prints_no_private_path(
    view: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from okasa.cli import main

    config = _copy(REAL_SHAPED[0], tmp_path)
    code = main(["plan", str(config), "--adapter", "cil_regionalization", "--view", view])
    shown = capsys.readouterr()
    assert code in (0, 1)
    for bar in BARRED:
        assert bar not in shown.out
        assert bar not in shown.err


@pytest.mark.parametrize("command", ["show", "methods"])
def test_show_and_methods_take_the_sites_option(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from okasa.cli import main

    config = _copy(REAL_SHAPED[1], tmp_path)
    args = [command, str(config), "--adapter", "cil_regionalization"]
    assert main(args) == 0
    plain = capsys.readouterr().out
    assert "/project" not in plain
    assert "home_dirs" not in plain
    assert main([*args, "--sites", str(_sites(tmp_path))]) == 0
    assert "home_dirs" not in capsys.readouterr().out


def test_render_of_a_plan_file_scrubs_an_old_plan(tmp_path: Path) -> None:
    from okasa.cli import main

    document = _plan(_copy(REAL_SHAPED[0], tmp_path), _sites(tmp_path))
    data = json.loads(document.to_json())
    dirty = json.dumps(data).replace("share:gcp/", PRIVATE_GCP)
    target = tmp_path / "old.plan.json"
    target.write_text(dirty, encoding="utf-8")
    out = tmp_path / "old.svg"
    assert main(["render", str(target), "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    for bar in BARRED:
        assert bar not in text


# ------------------------------------------------------------------ the other readers


def test_prov_and_rocrate_hold_no_private_path(tmp_path: Path) -> None:
    from okasa.provenance.rocrate import write_rocrate

    document = _plan(_copy(REAL_SHAPED[0], tmp_path))
    crate = write_rocrate(document, tmp_path / "crate").read_text(encoding="utf-8")
    for bar in BARRED:
        assert bar not in crate
    pytest.importorskip("prov")
    from okasa.provenance.prov import prov_records

    for record in prov_records(document, tmp_path / "prov"):
        text = record.read_text(encoding="utf-8")
        for bar in BARRED:
            assert bar not in text


def test_the_stamp_attributes_hold_no_private_path(tmp_path: Path) -> None:
    xr = pytest.importorskip("xarray")
    from okasa.provenance import stamp

    document = _plan(_copy(REAL_SHAPED[0], tmp_path))
    dataset = xr.Dataset({"x": ("a", [1.0, 2.0])})
    stamped = stamp(dataset, document, slurm=False)
    for key, value in stamped.attrs.items():
        for bar in BARRED:
            assert bar not in str(value), f"{key} holds {bar!r}"


def test_a_slurm_field_a_person_names_is_scrubbed(tmp_path: Path) -> None:
    from okasa.provenance.slurm import record_from_rows

    rows = [
        {
            "JobID": "1234",
            "State": "COMPLETED",
            "WorkDir": "/project/example-share/home_dirs/example-user/run7",
            "SubmitLine": "sbatch /project/example-share/gcp/jobs/run.sh",
        }
    ]
    record = record_from_rows(rows, "1234", include=("WorkDir", "SubmitLine"))
    assert record["slurm.workdir"] == "run7"
    assert record["slurm.submitline"] == "sbatch run.sh"


def test_an_annotation_of_a_slurm_field_is_scrubbed_on_apply(tmp_path: Path) -> None:
    document = _plan(_copy(REAL_SHAPED[0], tmp_path))
    document.annotate(
        None,
        {
            "slurm.included": ["WorkDir"],
            "slurm.workdir": "/project/example-share/home_dirs/example-user/run7",
        },
    )
    assert document.annotations.run["slurm.workdir"] == "run7"


def test_a_user_note_with_an_absolute_path_is_still_refused(tmp_path: Path) -> None:
    document = _plan(_copy(REAL_SHAPED[0], tmp_path))
    with pytest.raises(ValueError, match="absolute path"):
        document.annotate(None, {"user.note": "/project/example-share/gcp/x"})


def test_multiples_name_the_panels_without_a_folder(tmp_path: Path) -> None:
    from okasa.multiples import build_panels

    one = _copy(REAL_SHAPED[0], tmp_path)
    two = _copy(REAL_SHAPED[1], tmp_path)
    panels = build_panels([one, two], adapter="cil_regionalization")
    for panel in panels:
        assert str(tmp_path) not in panel.source
