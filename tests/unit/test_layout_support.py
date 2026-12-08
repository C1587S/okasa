"""Layout attributes faces and tracks, the choice rules and the support matrix."""

from __future__ import annotations

import json
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
import okasa.layouts as layouts
from okasa.cli import main
from okasa.layouts import (
    LEVELS,
    Layout,
    available_layouts,
    installed_layout,
    register,
    support,
    support_matrix,
)
from okasa.render import PresentationWarning, choose
from okasa.scene import Scene
from okasa.themes import Prefers, Theme, available_themes, load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
SPEC = example_spec("aggregation")
VARIANTS = example_spec("pipeline_variants")
TOY = "toy-tables"


class ToyTables(Layout):
    """Places the row faces in one column. A test layout, not a figure."""

    supports = {"flow"}
    faces = {"table", "tui"}
    tracks = True
    options = {"ledger": False, "grid": "px", "net_labels": False}

    def build(self, model: Any, *, detail: Any, theme: Theme) -> Scene:
        scene = Scene(theme=theme, title=model.title)
        scene.meta["seen"] = {
            "face": self.face_name(theme),
            "track": self.track_ids,
            "icons": self.icons,
            "options": {k: v for k, v in self.opt.items() if k in self.options},
        }
        for i, node in enumerate(model.nodes):
            group = scene.group(node=node.id, role="node")
            group.text(20, 30 + 20 * i, node.id, size=12, fill=theme.colors.ink)
        return scene.fit()


@pytest.fixture
def toy() -> Iterator[type[Layout]]:
    """Register the toy face layout for one test only."""
    register(TOY)(ToyTables)
    yield ToyTables
    layouts._REGISTRY.pop(TOY, None)


def _prefers(base: str, **prefers: Any) -> Theme:
    """A built-in theme with other preferences (synthetic)."""
    return load_theme(base).model_copy(update={"prefers": Prefers(**prefers)})


def _flow() -> dt.Flow:
    doc = dt.load(SPEC)
    assert isinstance(doc, dt.Flow)
    return doc


# ------------------------------------------------------------------ attributes and options


def test_face_only_on_face_layouts() -> None:
    with pytest.raises(ValueError, match=r"layout 'lanes' has no option 'face'. Options: .*width"):
        _flow().scene(layout="lanes", face="table")
    with pytest.raises(ValueError, match=r"layout 'graph' has no option 'track'"):
        _flow().scene(layout="graph", track=["dim:GID_1"])


def test_unknown_face_lists_faces(toy: type[Layout]) -> None:
    with pytest.raises(
        ValueError, match=r"^unknown face 'grid'. Faces: card, table, notation, tui$"
    ):
        _flow().scene(layout=TOY, face="grid")
    with pytest.raises(ValueError, match="cannot place face 'notation'. Faces: table, tui"):
        _flow().scene(layout=TOY, face="notation")


def test_option_defaults_add_face_and_track(toy: type[Layout]) -> None:
    assert toy.option_defaults() == {
        "width": None,
        "face": None,
        "track": (),
        "ledger": False,
        "grid": "px",
        "net_labels": False,
    }
    assert layouts.get_layout("lanes").option_defaults()["width"] is None
    assert "face" not in layouts.get_layout("lanes").option_defaults()


@pytest.mark.parametrize(
    ("theme", "face", "expected"),
    [
        ("schema", None, "table"),
        ("terminal-tui", None, "tui"),
        ("terminal-scope", None, "table"),
        ("paper", None, "table"),  # card is not placed here: the first face of the layout
        ("math", None, "table"),
        ("schema", "tui", "tui"),
    ],
)
def test_face_follows_the_theme(
    toy: type[Layout], theme: str, face: str | None, expected: str
) -> None:
    scene = _flow().scene(layout=TOY, theme=theme, face=face)
    assert scene.meta["seen"]["face"] == expected


def test_track_option(toy: type[Layout]) -> None:
    flow = _flow()
    assert flow.scene(layout=TOY).meta["seen"]["track"] == ()
    seen = flow.scene(layout=TOY, track="dim:GID_1").meta["seen"]
    assert seen["track"] == ("dim:GID_1",)
    seen = flow.scene(layout=TOY, track=["dim:GID_1", "var:weight", "dim:GID_1"]).meta["seen"]
    assert seen["track"] == ("dim:GID_1", "var:weight")
    with pytest.raises(ValueError, match=r"track 'GID_1' is not '<kind>:<name>'. Kinds: dim, var"):
        flow.scene(layout=TOY, track=["GID_1"])
    with pytest.raises(ValueError, match="at most 2 tracks, not 3"):
        flow.scene(layout=TOY, track=["dim:a", "dim:b", "dim:c"])


def test_register_checks_faces_and_tracks() -> None:
    class CardPlacer(ToyTables):
        """Claims the card face (test)."""

        faces = {"card"}

    class Unsure(ToyTables):
        """Says maybe (test)."""

        faces = frozenset()
        tracks = "yes"  # type: ignore[assignment]

    with pytest.raises(
        ValueError, match=r"faces must be a subset of \['table', 'notation', 'tui'\]"
    ):
        register("test-card-placer")(CardPlacer)
    with pytest.raises(ValueError, match="tracks must be True or False"):
        register("test-unsure")(Unsure)


def test_listed_builtin_that_is_not_installed_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(layouts._BUILTIN, "not-yet", "okasa.layouts.not_yet_written")
    assert "not-yet" not in available_layouts()
    assert installed_layout("not-yet") is None
    with pytest.raises(ValueError, match="unknown layout 'not-yet'. Registered layouts: lanes"):
        layouts.get_layout("not-yet")


# ------------------------------------------------------------------ choice rules


def test_theme_layout_used_without_layout(toy: type[Layout]) -> None:
    theme = _prefers("terminal-tui", layout=TOY, face="tui", icons="math")
    assert _flow().scene(theme=theme).meta["layout"] == TOY
    assert _flow().scene(theme="paper").meta["layout"] == "lanes"
    variants = dt.load(VARIANTS)
    assert variants.scene(theme=theme).meta["layout"] == "plates", "the toy draws flows only"


def test_explicit_layout_wins(toy: type[Layout]) -> None:
    theme = _prefers("terminal-tui", layout=TOY, face="tui", options={"ledger": True})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        scene = _flow().scene(layout="lanes", theme=theme)  # lanes has no option ledger
    assert scene.meta["layout"] == "lanes"


def test_missing_preferred_layout_falls_back_with_one_warning() -> None:
    theme = _prefers("schema", layout="no-such-layout", face="table")
    with pytest.warns(PresentationWarning) as caught:
        scene = _flow().scene(theme=theme)
    assert scene.meta["layout"] == "lanes"
    assert len(caught) == 1
    assert str(caught[0].message) == (
        "theme 'schema' prefers layout 'no-such-layout', which is not installed. Using 'lanes'"
    )
    with pytest.warns(PresentationWarning, match="Using 'plates'"):
        assert dt.load(VARIANTS).scene(theme=theme).meta["layout"] == "plates"


@pytest.mark.parametrize("name", available_themes())
def test_builtin_themes_render_without_a_layout(name: str) -> None:
    """A theme whose layout is not built yet falls back to lanes, with a warning."""
    preferred = load_theme(name).prefers.layout
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene = _flow().scene(theme=name)
    fallbacks = [w for w in caught if issubclass(w.category, PresentationWarning)]
    if preferred is None:
        assert scene.meta["layout"] == "lanes" and not fallbacks
    elif installed_layout(preferred) is None:
        assert scene.meta["layout"] == "lanes"
        assert len(fallbacks) == 1 and repr(preferred) in str(fallbacks[0].message)
    else:
        assert scene.meta["layout"] == preferred and not fallbacks


def test_prefers_options_only_on_preferred_layout(toy: type[Layout]) -> None:
    theme = _prefers(
        "terminal-tui", layout=TOY, face="tui", options={"ledger": True, "grid": "cell"}
    )
    flow = _flow()
    assert flow.scene(theme=theme).meta["seen"]["options"] == {
        "ledger": True,
        "grid": "cell",
        "net_labels": False,
    }
    # the user's option wins
    seen = flow.scene(theme=theme, grid="px").meta["seen"]
    assert seen["options"]["grid"] == "px" and seen["options"]["ledger"] is True
    # named explicitly, the preferred layout still takes the theme's options
    assert flow.scene(layout=TOY, theme=theme).meta["seen"]["options"]["ledger"] is True
    # another theme on the same layout: the layout's own defaults
    assert flow.scene(layout=TOY, theme="schema").meta["seen"]["options"]["ledger"] is False


def test_prefers_options_checked(toy: type[Layout]) -> None:
    theme = _prefers("terminal-tui", layout=TOY, face="tui", options={"colour": "amber"})
    message = (
        "theme 'terminal-tui' prefers option 'colour', and layout 'toy-tables' "
        "has no option 'colour'. Options: face, grid"
    )
    with pytest.raises(ValueError, match=message):
        _flow().scene(theme=theme)


def test_icons_choice(toy: type[Layout]) -> None:
    flow = _flow()
    assert flow.scene(layout=TOY).meta["seen"]["icons"] == "geometric"
    assert flow.scene(layout=TOY, theme="terminal-tui").meta["seen"]["icons"] == "math"
    seen = flow.scene(layout=TOY, theme="terminal-tui", icons="geometric").meta["seen"]
    assert seen["icons"] == "geometric"
    assert flow.scene(layout=TOY, icons="my-pack").meta["seen"]["icons"] == "my-pack"
    flow.to_svg(layout="lanes", icons="math")  # every layout accepts the choice


def test_choose_returns_the_four_choices() -> None:
    choice = choose("flow")
    assert (choice.layout, choice.theme.name, choice.icons, choice.detail) == (
        "lanes",
        "paper",
        "geometric",
        "full",
    )
    assert choice.options == {} and choice.preferred is False
    assert choose("variants", theme="dark", detail="minimal").layout == "plates"
    with pytest.raises(ValueError, match="unknown detail 'some'"):
        choose("flow", detail="some")
    with pytest.raises(ValueError, match="unknown layout 'nope'"):
        choose("flow", "nope", theme="no-such-theme")


# ------------------------------------------------------------------ support matrix


def test_support_matrix_levels(toy: type[Layout]) -> None:
    rows = support_matrix()
    names, themes = list(available_layouts()), available_themes()
    assert len(rows) == len(names) * len(themes)
    assert [(r.layout, r.theme) for r in rows] == [(n, t) for n in names for t in themes]
    assert {r.level for r in rows} <= set(LEVELS)
    assert all(r.note for r in rows)
    level = {(r.layout, r.theme): r.level for r in rows}
    assert level["lanes", "paper"] == "native"
    assert level["plates", "dark"] == "native"
    assert level["graph", "paper"] == "face"
    assert level["editorial", "print"] == "face"
    assert level["lanes", "schema"] == "tokens"
    assert level["graph", "math"] == "tokens"
    assert level[TOY, "schema"] == "face"
    assert level[TOY, "terminal-tui"] == "face"
    assert level[TOY, "math"] == "tokens"
    assert level[TOY, "paper"] == "tokens"
    assert "places table, tui, not notation" in support(TOY, "math").note
    preferring = _prefers("schema", layout=TOY, face="table")
    assert support(TOY, preferring).level == "native"


def test_support_matrix_subsets() -> None:
    rows = support_matrix(["lanes"], ["schema", "paper"])
    assert [(r.layout, r.theme, r.level) for r in rows] == [
        ("lanes", "schema", "tokens"),
        ("lanes", "paper", "native"),
    ]
    assert rows[0].note == "draws its own nodes. The theme gives colour and type only"


def test_cli_layouts_matrix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["layouts", "--matrix"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0].split() == ["layout", *available_themes()]
    lanes = next(line for line in lines if line.startswith("lanes "))
    assert lanes.split() == ["lanes", "native", "native", "native", *["tokens"] * 5, "face", "face"]
    assert "tokens  the theme gives colour and type only" in out
    assert main(["layouts", "--matrix", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0] == {
        "layout": "lanes",
        "theme": "paper",
        "level": "native",
        "note": "default layout. The theme prefers none",
    }


def test_cli_icons_and_tokens_note(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "schema.svg"
    assert main(["render", str(SPEC), "--theme", "schema", "--icons", "math", "-o", str(out)]) == 0
    err = capsys.readouterr().err
    if installed_layout("tables") is None:
        assert "okasa: warning: theme 'schema' prefers layout 'tables'" in err
        assert "okasa: note: layout 'lanes' with theme 'schema': draws its own nodes" in err
    assert out.read_text(encoding="utf-8").startswith("<svg")


def test_cli_v02_render_prints_no_note(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "lanes.svg"
    assert main(["render", str(SPEC), "-o", str(out)]) == 0
    assert main(["render", str(SPEC), "--theme", "light", "--layout", "graph", "-o", str(out)]) == 0
    err = capsys.readouterr().err
    assert "note" not in err and "warning" not in err


# ------------------------------------------------------------- families


def test_families_default_is_empty() -> None:
    drawn = {"blocks", "plates", "tensor-network", "cube"}  # the blueprint family
    for name, cls in available_layouts().items():
        want = frozenset({"blueprint"}) if name in drawn else frozenset()
        if name == "mission":
            want = frozenset({"patent"})
        assert cls.families == want, name


def test_register_checks_families() -> None:
    with pytest.raises(ValueError, match="families must be a subset"):

        @register("test-bad-family")
        class Bad(Layout):
            """Declares a family that does not exist."""

            families = {"gothic"}

            def build(self, model: Any, *, detail: Any, theme: Theme) -> Scene:
                raise NotImplementedError

    assert installed_layout("test-bad-family") is None


@pytest.fixture
def patent_family() -> Iterator[str]:
    """Name a test layout and unregister it after the test, so no other test sees it."""
    yield "test-patent-family"
    layouts._REGISTRY.pop("test-patent-family", None)


def test_family_is_native_and_other_results_are_unchanged(patent_family: str) -> None:
    @register(patent_family)
    class Drawn(Layout):
        """Draws the patent family. A test layout."""

        families = {"patent"}

        def build(self, model: Any, *, detail: Any, theme: Theme) -> Scene:
            raise NotImplementedError

    assert Drawn.families == frozenset({"patent"})
    base = load_theme("paper")
    patent = base.model_copy(update={"name": "patent-test", "family": "patent"})
    got = support(Drawn, patent)
    assert (got.level, got.note) == ("native", "draws the patent family")
    assert support(Drawn, base).level != "native"
    assert support("graph", patent).level == support("graph", base).level
    assert support("lanes", base).level == "native"
