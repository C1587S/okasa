"""Standalone HTML viewer: self-contained, offline and safe (static checks)."""

from __future__ import annotations

import json
import re

import pytest

import okasa as dt
from okasa.backends.html import safe_json, to_html
from okasa.semantics.export import PAYLOAD_VERSION, model_payload


def payload_of(page: str) -> dict:
    match = re.search(
        r'<script type="application/json" id="okasa-payload">(.*?)</script>', page, re.S
    )
    assert match, "no payload block"
    return json.loads(match.group(1))


def test_html_is_one_self_contained_file(aggregation: dt.Flow) -> None:
    page = aggregation.to_html(layout="lanes", interactive=False)
    assert page.startswith("<!doctype html>")
    assert page.count("<svg ") >= 1 and "</html>" in page
    # no network: no remote scripts, styles, images, fonts or links
    assert not re.search(r"""(src|href)\s*=\s*["'](https?:)?//""", page)
    assert "@import" not in page and "url(" not in page
    remote = [u for u in re.findall(r"https?://[^\s\"'<>]+", page) if "www.w3.org" not in u]
    assert not remote, remote
    assert "Content-Security-Policy" in page and "default-src 'none'" in page
    assert "<script src" not in page


def test_payload_matches_the_model(aggregation: dt.Flow) -> None:
    page = aggregation.to_html(layout="lanes", interactive=False)
    payload = payload_of(page)
    assert payload == json.loads(json.dumps(model_payload(aggregation.model())))
    assert payload["payload_version"] == PAYLOAD_VERSION
    assert set(payload["nodes"]) == {n.id for n in aggregation.model().nodes}
    apply = payload["nodes"]["apply"]
    assert apply["symbol"] == "Σ"
    assert {"dim": "hierid", "kind": "contract", "into": "gid_1", "source": []} in apply["changes"]
    assert payload["edges"][0]["key"] == "leaves->apply"
    # every node in the payload can be clicked in the figure
    drawn = set(re.findall(r'data-node="([^"]+)"', page))
    assert set(payload["nodes"]) <= drawn


def test_hostile_text_cannot_break_out() -> None:
    flow = dt.Flow('</script><script>alert("x")</script>', id="hostile")
    flow.data("a", dims=["x"], label="</script><img src=x onerror=alert(1)>", notes=["<b>&</b>"])
    page = flow.to_html(layout="lanes", interactive=False)
    assert page.count("<script") == 2  # the payload block and the viewer, nothing else
    assert "<img" not in page and "onerror=alert(1)>" not in page
    payload = payload_of(page)
    assert payload["nodes"]["a"]["label"] == "</script><img src=x onerror=alert(1)>"
    assert payload["title"] == '</script><script>alert("x")</script>'


def test_safe_json_escapes_markup_characters() -> None:
    text = safe_json({"a": "</script>&<!-- "})
    assert "<" not in text and ">" not in text and "&" not in text and " " not in text
    assert json.loads(text) == {"a": "</script>&<!-- "}


def test_inspect_payload_holds_checks_and_bound_files(aggregation: dt.Flow) -> None:
    from okasa.semantics import BoundData

    aggregation.bind("leaves", BoundData("ZARR", "leaves.zarr", sizes={"hierid": 5}))
    aggregation.check("coverage", "warn", node="weights")
    payload = payload_of(aggregation.to_html(layout="lanes", interactive=False))
    assert payload["mode"] == "inspect"
    assert payload["nodes"]["leaves"]["bound"]["name"] == "leaves.zarr"
    assert any(c["label"] == "coverage" for c in payload["checks"])


def test_variant_payload_uses_variant_keys(variants: dt.VariantSet) -> None:
    payload = model_payload(variants.model())
    assert "standard/input" in payload["nodes"] and "quantreg/fit" in payload["nodes"]
    assert payload["nodes"]["quantreg/fit"]["variant"] == "quantreg"
    assert {e["variant"] for e in payload["edges"]} == {"standard", "quantreg"}


def test_theme_tokens_are_checked(aggregation: dt.Flow) -> None:
    theme = dt.load_theme("light")
    bad = theme.model_copy(
        update={"fonts": theme.fonts.model_copy(update={"sans": "x; } </style><script>"})}
    )
    with pytest.raises(ValueError, match="cannot go into CSS"):
        to_html(aggregation.scene(layout="lanes", theme=bad), {})


def test_viewer_script_parses(tmp_path, aggregation: dt.Flow) -> None:
    """Syntax check of the basic viewer script with Node, when Node is installed."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    page = aggregation.to_html(layout="lanes", interactive=False)
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    assert len(scripts) == 1
    viewer = tmp_path / "viewer.js"
    viewer.write_text(scripts[0], encoding="utf-8")
    done = subprocess.run([node, "--check", str(viewer)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
