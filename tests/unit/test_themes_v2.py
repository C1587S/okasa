"""Theme model v2: new keys, their defaults and v0.2 files."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from okasa.cli import main
from okasa.faces import FACES
from okasa.themes import MARKS, ROLES, Theme, load_theme, theme_schema

ROOT = Path(__file__).resolve().parents[2]
V02 = ROOT / "tests" / "fixtures" / "themes"
SCHEMA = ROOT / "docs" / "schemas" / "theme.schema.json"


def _v02(name: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((V02 / f"{name}-v0.2.yaml").read_text(encoding="utf-8"))
    return data


# ------------------------------------------------------------------ v0.2 files


@pytest.mark.parametrize("name", ["light", "print", "dark"])
def test_v02_theme_file_loads(name: str) -> None:
    """A copy of a v0.2 theme file loads, and every new key gets its derived default."""
    raw = _v02(name)
    theme = load_theme(V02 / f"{name}-v0.2.yaml")
    assert theme.name == name
    assert theme.family == "paper"
    assert theme.role_hue is True
    assert theme.aliases == ()
    assert theme.prefers.layout is None
    assert theme.prefers.face == "card"
    assert theme.prefers.icons == "geometric"
    assert theme.prefers.options == {}
    # renamed key: fonts.serif is fonts.math, and stays readable under its old name
    assert theme.fonts.math == raw["fonts"]["serif"]
    assert theme.fonts.serif == theme.fonts.math
    # derived colours
    c = theme.colors
    expected_chip = c.canvas if name == "dark" else c.card  # the v0.2 rule
    assert c.chip_ink == expected_chip
    assert c.track == c.ink, "no accent: track with ink, as print does"
    assert theme.marks.model_dump() == dict.fromkeys(MARKS, c.ink)
    # groups with constant defaults
    assert theme.type.model_dump() == {
        "title": "sans",
        "label": "sans",
        "name": "mono",
        "number": "mono",
    }
    assert theme.strokes.select == 2.5 and theme.strokes.track_bar == 3.0
    assert theme.strokes.mark == 2.0
    assert (theme.radius.card, theme.space.row) == (2, 20)
    # v0.2 values are kept as they are
    for key, value in raw["colors"].items():
        assert getattr(c, key) == value
    for role, style in raw["roles"].items():
        assert theme.role(role).color == style["color"]


def test_v02_python_construction_still_works() -> None:
    raw = _v02("light")
    theme = Theme(**raw)
    assert theme.colors.chip_ink == "#FFFFFF"
    assert theme.fonts.serif.startswith("'STIX Two Text'")


# ------------------------------------------------------------------ keys


@pytest.mark.parametrize(
    "path",
    [
        ("colour",),
        ("colors", "accent"),
        ("strokes", "heavy"),
        ("prefers", "theme"),
        ("type", "symbol"),
        ("fonts", "display"),
        ("space", "gap"),
    ],
)
def test_unknown_keys_stay_errors(path: tuple[str, ...]) -> None:
    raw = _v02("light")
    raw.setdefault("strokes", {})
    raw.setdefault("prefers", {})
    raw.setdefault("type", {})
    raw.setdefault("space", {})
    target = raw
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = "#FFFFFF"
    with pytest.raises(ValidationError, match=path[-1]):
        Theme.model_validate(raw)


def test_fonts_math_or_serif_not_both() -> None:
    raw = _v02("light")
    raw["fonts"]["math"] = raw["fonts"]["serif"]
    with pytest.raises(ValidationError, match="not both"):
        Theme.model_validate(raw)
    del raw["fonts"]["serif"]
    assert Theme.model_validate(raw).fonts.math == raw["fonts"]["math"]


def test_fonts_need_math() -> None:
    raw = _v02("light")
    del raw["fonts"]["serif"]
    with pytest.raises(ValidationError, match="math"):
        Theme.model_validate(raw)


def test_family_and_presets_are_closed() -> None:
    raw = _v02("light")
    with pytest.raises(ValidationError, match="'terminal', 'patent' or 'blueprint'"):
        Theme.model_validate({**raw, "family": "neon"})
    with pytest.raises(ValidationError, match="'sans', 'mono' or 'math'"):
        Theme.model_validate({**raw, "type": {"title": "serif"}})


def test_prefers_face_is_one_of_the_closed_list() -> None:
    raw = _v02("light")
    message = "unknown face 'grid'. Faces: card, table, notation, tui"
    with pytest.raises(ValidationError, match=message):
        Theme.model_validate({**raw, "prefers": {"face": "grid"}})
    theme = Theme.model_validate(
        {**raw, "prefers": {"layout": "tables", "face": "tui", "options": {"ledger": True}}}
    )
    assert theme.prefers.options == {"ledger": True}
    assert theme.prefers.icons == "geometric"


def test_role_hue_false_means_every_role_colour_is_ink() -> None:
    raw = _v02("light")
    ink = raw["colors"]["ink"]
    with pytest.raises(ValidationError, match="Roles that differ: spatial, target"):
        Theme.model_validate({**raw, "role_hue": False})
    mono = copy.deepcopy(raw)
    for style in mono["roles"].values():
        style["color"] = ink
        style["shades"] = []  # empty shades are allowed without role hue
    theme = Theme.model_validate({**mono, "role_hue": False})
    assert theme.role("time").shade(2) == ink
    assert set(theme.roles) == set(ROLES)


def test_explicit_v2_keys_win_over_derived_defaults() -> None:
    raw = _v02("dark")
    raw["colors"].update(chip_ink="#000000", track="#B57CFF")
    raw["marks"] = {"m1": "#00F6D8", "m2": "#94FCA4", "m3": "#D2E472", "m4": "#8A8400"}
    theme = Theme.model_validate(raw)
    assert (theme.colors.chip_ink, theme.colors.track) == ("#000000", "#B57CFF")
    assert theme.marks.m2 == "#94FCA4"


def test_bad_colour_names_the_key_not_a_derived_one() -> None:
    raw = _v02("light")
    raw["colors"]["ink"] = "navy"
    with pytest.raises(ValidationError) as info:
        Theme.model_validate(raw)
    where = {".".join(str(p) for p in e["loc"]) for e in info.value.errors()}
    assert "colors.ink" in where


# ------------------------------------------------------------------ built-in themes

SHIPPED = ROOT / "src" / "okasa" / "themes"
THEMES = [
    "paper",
    "print",
    "dark",
    "schema",
    "math",
    "terminal-bricks",
    "terminal-tui",
    "terminal-scope",
    "blueprint",
    "patent",
]


def _yaml(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def test_light_yaml_is_gone() -> None:
    assert not (SHIPPED / "light.yaml").exists()
    assert sorted(p.stem for p in SHIPPED.glob("*.yaml")) == sorted(THEMES)


@pytest.mark.parametrize("name", THEMES)
def test_every_theme_defines_every_token_group(name: str) -> None:
    """Every built-in theme writes every group in full, so no built-in value is a default."""
    raw = _yaml(SHIPPED / f"{name}.yaml")
    theme = load_theme(name)
    groups = [
        "colors",
        "status",
        "marks",
        "prov",
        "minard",
        "ramp",
        "fonts",
        "type",
        "strokes",
        "radius",
        "space",
    ]
    assert {"name", "family", "description", "role_hue", "prefers", "roles", *groups} <= set(raw)
    for group in groups:
        model = getattr(theme, group)
        assert set(raw[group]) == set(type(model).model_fields), (name, group)
    assert set(raw["roles"]) == set(ROLES)


def test_rupestre_group_is_optional() -> None:
    """Only ``paper`` and ``print`` write the group. Any other theme takes the defaults."""
    for name in THEMES:
        theme = load_theme(name)
        raw = _yaml(SHIPPED / f"{name}.yaml")
        assert ("rupestre" in raw) == (name in ("paper", "print")), name
        if "rupestre" not in raw:
            c = theme.colors
            assert theme.rupestre.model_dump() == {
                "stone": c.canvas,
                "pigment": c.ink,
                "faded": c.grid,
                "ink": c.ink,
                "muted": c.muted,
            }


def test_light_is_paper() -> None:
    light, paper = load_theme("light"), load_theme("paper")
    assert light.name == "paper"
    assert light is paper
    assert paper.aliases == ("light",)
    assert load_theme().name == "paper", "paper is the default"


def test_aliases_name_no_theme_and_are_unique() -> None:
    seen: dict[str, str] = {}
    for name in THEMES:
        for alias in load_theme(name).aliases:
            assert alias not in THEMES, alias
            assert alias not in seen, (alias, seen.get(alias), name)
            seen[alias] = name
    assert seen == {"light": "paper"}


#: Family, preferred layout, face, icon pack and options.
PREFERS = {
    "paper": ("paper", None, "card", "geometric", {}),
    "print": ("paper", None, "card", "geometric", {}),
    "dark": ("paper", None, "card", "geometric", {}),
    "schema": ("schema", "tables", "table", "geometric", {}),
    "math": ("math", "notation", "notation", "geometric", {}),
    "terminal-tui": ("terminal", "tables", "tui", "math", {"ledger": True, "grid": "cell"}),
    "terminal-scope": ("terminal", "tables", "table", "math", {}),
    "terminal-bricks": ("terminal", "bricks", "tui", "math", {}),
    "blueprint": ("blueprint", "blocks", "card", "geometric", {"sides": "log10"}),
    "patent": ("patent", "mission", "card", "geometric", {"placement": "spine"}),
}


@pytest.mark.parametrize("name", THEMES)
def test_theme_table_of_adr_0011(name: str) -> None:
    theme = load_theme(name)
    p = theme.prefers
    assert (theme.family, p.layout, p.face, p.icons, p.options) == PREFERS[name]


@pytest.mark.parametrize("name", THEMES)
def test_role_hue_by_family(name: str) -> None:
    theme = load_theme(name)
    assert theme.role_hue is (theme.family in ("paper", "schema"))
    if not theme.role_hue:
        assert all(s.shades == () and s.color == theme.colors.ink for s in theme.roles.values())


@pytest.mark.parametrize("name", THEMES)
def test_fonts_and_type_of_typography_md(name: str) -> None:
    theme = load_theme(name)
    assert theme.fonts.min_size == 11
    assert theme.fonts.serif == theme.fonts.math
    if theme.family == "terminal":
        assert theme.fonts.sans == theme.fonts.mono == theme.fonts.math, "one family"
        assert set(theme.type.model_dump().values()) == {"mono"}
    elif theme.family == "patent":
        assert set(theme.type.model_dump().values()) == {"math"}, "one serif"
    else:
        assert theme.fonts.math.startswith("'STIX Two Text'")
        assert theme.type.name == theme.type.number == "mono"


# ------------------------------------------------------------------ schema


def test_theme_schema_copy_is_fresh() -> None:
    """Regenerate with: okasa schema --kind theme -o docs/schemas/theme.schema.json"""
    assert json.loads(SCHEMA.read_text(encoding="utf-8")) == theme_schema()


def test_schema_cli_kind_theme(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["schema", "--kind", "theme"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == theme_schema()
    assert data["title"] == "Okasa theme"
    assert set(data["required"]) == {"name", "colors", "status", "fonts", "roles"}
    assert {"chip_ink", "track"}.isdisjoint(data["$defs"]["Colors"]["required"])
    assert data["$defs"]["Prefers"]["properties"]["face"]["enum"] == list(FACES)
    assert data["$defs"]["Fonts"]["properties"]["serif"]["deprecated"] is True


@pytest.mark.parametrize(
    "path",
    [*(SHIPPED / f"{name}.yaml" for name in THEMES), *sorted(V02.glob("*.yaml"))],
    ids=lambda p: p.name,
)
def test_theme_files_follow_the_schema(path: Path) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(_yaml(path), theme_schema())


def test_schema_refuses_what_the_loader_refuses() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    raw = _v02("light")
    raw["fonts"]["math"] = raw["fonts"]["serif"]  # both names
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(raw, theme_schema())
    raw = _v02("light")
    raw["prefers"] = {"face": "grid"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(raw, theme_schema())
