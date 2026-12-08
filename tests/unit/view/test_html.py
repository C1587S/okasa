"""The interactive page: structure, self-containment, inline safety and hostile text."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from importlib import resources
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.testing import count_elements, element_attributes
from okasa.view import ViewPayload, build_view
from okasa.view.html import (
    BUNDLE_PAYLOAD_VERSION,
    ViewerNotBuilt,
    page_payload,
    page_policy,
    payload_02,
    to_interactive_html,
)

from .conftest import STAND_IN_CSS, STAND_IN_JS

#: Every http(s) string that may appear in a page outside its payload. None is ever
#: fetched. The page has no ``src``, no ``href`` and a policy with ``connect-src 'none'``.
#: A new string in the bundle fails the test, so each one is looked at before it ships.
ALLOWED_URLS = {
    # XML namespaces, used as names by React, React Flow and d3
    "http://www.w3.org/2000/svg",
    "http://www.w3.org/1999/xlink",
    "http://www.w3.org/1999/xhtml",
    "http://www.w3.org/1998/Math/MathML",
    "http://www.w3.org/XML/1998/namespace",
    "http://www.w3.org/2000/xmlns/",
    # type names inside ELK (it is compiled from Java with the EMF model)
    *(
        f"http://www.w3.org/2001/XMLSchema#{name}"
        for name in (
            "boolean",
            "byte",
            "decimal",
            "double",
            "float",
            "hexBinary",
            "int",
            "integer",
            "long",
            "short",
            "string",
        )
    ),
    "http://www.eclipse.org/elk/ElkGraph",
    "http://www.eclipse.org/emf/2002/Ecore",
    "http://www.eclipse.org/emf/2003/XMLType",
    "http:///org/eclipse/emf/ecore/util/ExtendedMetaData",
    # text of error messages. Printed to the console, never requested
    "https://react.dev/errors/",
    "https://${e}flow.dev/error#001",
    "https://rolldown.rs/in-depth/bundling-cjs#require-external-modules",
    # the React Flow attribution: a link the reader may click. Nothing loads by itself
    "https://reactflow.dev/",
    "https://reactflow.dev?utm_source=attribution",
    # the elkjs licence notices at the top of the bundle (EPL-2.0 section 3.3). Comment text only
    "https://www.eclipse.org/legal/epl-2.0.",
    "https://www.gnu.org/licenses/gpl-3.0-standalone.html.",
}

PAYLOAD = re.compile(r'<script type="application/json" data-okasa-payload>(.*?)</script>', re.S)
ICON = re.compile(r'<link rel="icon" type="image/svg\+xml" href="data:image/svg\+xml,[^"]*">\n')
URL = re.compile(r"https?://[^\s\"'`<>\\),;]+")


def urls_outside_payload(page: str) -> set[str]:
    """Every http(s) string of a page that is not inside the payload block.

    The payload is data. A spec may cite its sources there. The viewer prints
    them as text and never as links.
    """
    return set(URL.findall(PAYLOAD.sub("", page)))


HOSTILE = (
    "</script><script>alert(1)</script> <!-- ]]> \"double\" 'single' & \u2028 <\\/ " + "W" * 300
)


def payload_of(page: str) -> dict[str, Any]:
    match = PAYLOAD.search(page)
    assert match, "no payload block"
    data: dict[str, Any] = json.loads(match.group(1))
    return data


def small_flow() -> dt.Flow:
    flow = dt.Flow("Small (synthetic)", id="small")
    a = flow.data("a", dims=["x", "y"])
    flow.op("f", [a], reduce="y", symbol="Σ")
    return flow


@pytest.fixture
def stub(stand_in_bundle: None) -> None:
    return None


def test_page_structure(stub: None) -> None:
    page = small_flow().to_html()
    assert page.startswith("<!doctype html>\n")
    assert '<meta charset="utf-8">' in page
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    policy = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', page)
    assert policy and policy.group(1) == page_policy(module_text(page))
    assert "<title>Small (synthetic)</title>" in page
    assert page.count("<div data-okasa-viewer") == 1 and "<noscript>" in page
    assert "<style>html,body{height:100%;margin:0}\ndiv[data-okasa-viewer]{height:100vh" in page
    assert STAND_IN_CSS in page
    assert page.count('<script type="module">') == 1 and STAND_IN_JS in page
    assert len(re.findall(r"<script\b", page)) == 2 == len(re.findall(r"</script>", page))
    order = [page.index(m) for m in ("<style>", "data-okasa-viewer", "data-okasa-payload")]
    assert order == sorted(order) and page.index("data-okasa-payload") < page.index('type="module"')
    assert page.endswith("</html>\n")


def module_text(page: str) -> str:
    match = re.search(r'<script type="module">(.*?)</script>', page, re.S)
    assert match
    return match.group(1)


def test_policy_names_the_digest_of_the_script(stub: None) -> None:
    page = small_flow().to_html()
    policy = page_policy(module_text(page))
    digest = base64.b64encode(hashlib.sha256(module_text(page).encode("utf-8")).digest())
    assert f"script-src 'sha256-{digest.decode()}';" in policy
    assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    assert policy.startswith("default-src 'none'; ")
    for rest in ("style-src 'unsafe-inline'", "img-src data: blob:", "connect-src 'none'"):
        assert rest in policy
    assert policy.endswith("font-src 'none'")
    assert module_text(page).startswith("\n") and module_text(page).endswith("\n")


def test_payload_cannot_change_the_digest(stub: None) -> None:
    plain = small_flow().to_html()
    hostile = dt.Flow(HOSTILE, id="small")
    hostile.data("a", dims=["x"], label=HOSTILE)
    other = hostile.to_html()
    assert module_text(plain) == module_text(other)
    assert page_policy(module_text(plain)) == page_policy(module_text(other))


def test_payload_round_trips_through_the_page(stub: None) -> None:
    flow = small_flow()
    page = flow.to_html()
    assert payload_of(page) == page_payload(flow.view_payload(figure=True))
    assert to_interactive_html(flow.view_payload(figure=True)) == page
    # the page carries the static figure of the layout. The plain payload does not
    assert payload_of(page)["figure_layout"] == "lanes"
    assert build_view(flow.model()).figure is None
    plain = payload_of(to_interactive_html(build_view(flow.model())))
    assert plain["figure"] is None and plain["nodes"] == payload_of(page)["nodes"]


# ------------------------------------------------------------------ the gate of the payload version


def test_the_gate_reads_the_manifest_of_the_bundle() -> None:
    manifest = json.loads(BUNDLE.joinpath("manifest.json").read_text(encoding="utf-8"))
    assert manifest["payload_version"] == BUNDLE_PAYLOAD_VERSION
    assert BUNDLE_PAYLOAD_VERSION in ("0.2", "0.3")


def test_a_02_bundle_gets_payload_02(stub: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("okasa.view.html.BUNDLE_PAYLOAD_VERSION", "0.2")
    flow = small_flow()
    data = payload_of(flow.to_html(layout="lanes", theme="schema"))
    full = ViewPayload.model_validate(flow.view_payload("lanes", figure=True, theme="schema"))
    assert data == payload_02(full)
    assert data["payload_version"] == "0.2" and set(data["themes"]) == {"light", "dark"}
    assert "tracks" not in data and "rows" not in data["nodes"][0]
    assert set(data["figure"]) == {"name", "light", "dark", "width", "height"}
    assert data["options"]["face_style"] == "card" and data["options"]["theme"] == "light"
    assert set(data["assets"]) == referenced_02(data)  # notation and other themes stay out


def referenced_02(data: dict[str, Any]) -> set[str]:
    """Asset keys that the art of a 0.2 payload names."""
    arts = [data["figure"], *(n[k] for n in data["nodes"] for k in ("glyph", "block"))]
    owners = [*data["nodes"], *data["edges"], *data["groups"], data]
    arts += [s["art"] for owner in owners for s in owner["sections"]]
    return {art[side] for art in arts if art for side in ("light", "dark")}


def test_a_03_bundle_gets_payload_03(stub: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("okasa.view.html.BUNDLE_PAYLOAD_VERSION", "0.3")
    flow = small_flow()
    data = payload_of(flow.to_html())
    assert data == flow.view_payload(figure=True)
    assert data["payload_version"] == "0.3" and "tracks" in data


def test_an_unknown_bundle_version_is_a_clear_error(
    stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("okasa.view.html.BUNDLE_PAYLOAD_VERSION", "0.4")
    with pytest.raises(ValueError, match=r"reads payload version '0\.4'.*writes 0\.3 and 0\.2"):
        small_flow().to_html()


def test_payload_02_needs_paper_and_dark(stub: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("okasa.view.html.BUNDLE_PAYLOAD_VERSION", "0.2")
    with pytest.raises(ValueError, match="needs the theme 'paper'"):
        small_flow().to_html(theme="schema", themes=["schema"])
    with pytest.raises(ValueError, match="needs the theme 'dark'. Carried: paper, schema"):
        small_flow().to_html(themes=["schema"])
    page = small_flow().to_html(themes=["schema", "dark"])
    assert payload_of(page)["payload_version"] == "0.2"


def test_plain_data_of_another_version_passes_unchanged() -> None:
    old = {"payload_version": "0.2", "id": "x", "title": "x"}
    assert page_payload(old, version="0.2") == old
    assert page_payload(old, version="0.3") == old  # the viewer shows its message


def test_to_html_takes_the_options_of_icons_and_themes(stub: None) -> None:
    page = small_flow().to_html(icons="open", detail="minimal", themes=["paper", "dark"])
    assert "data-okasa-viewer" in page


def test_title_is_escaped_and_can_be_set(stub: None) -> None:
    flow = small_flow()
    page = to_interactive_html(flow.view_payload(), title='A <b>"x"</b> & y')
    assert "<title>A &lt;b&gt;&quot;x&quot;&lt;/b&gt; &amp; y</title>" in page


def test_options_reach_the_payload(stub: None) -> None:
    page = small_flow().to_html(layout="compute", theme="dark")
    # The shipped bundle reads payload 0.3, so the page carries 0.3 options.
    options = payload_of(page)["options"]
    assert (options["face"], options["direction"], options["theme"]) == ("compact", "LR", "dark")
    options = payload_of(small_flow().to_html(layout="blocks", direction="LR"))["options"]
    assert (options["face"], options["direction"]) == ("block", "LR")
    options = payload_of(small_flow().to_html(layout="lanes", theme="print", width=700))["options"]
    assert (options["face"], options["direction"], options["theme"]) == ("card", "LR", "print")


def test_writes_a_file(stub: None, tmp_path: Path) -> None:
    target = tmp_path / "flow.html"
    text = small_flow().to_html(target)
    assert target.read_text(encoding="utf-8") == text


def test_the_old_viewer_stays_available(tmp_path: Path) -> None:
    page = small_flow().to_html(layout="lanes", interactive=False)  # needs no bundle
    assert 'id="okasa-payload"' in page and "data-okasa-viewer" not in page


def test_missing_bundle_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Empty:
        def joinpath(self, *names: str) -> Any:
            return self

        def is_file(self) -> bool:
            return False

    monkeypatch.setattr("okasa.view.html.resources.files", lambda _: Empty())
    assert issubclass(ViewerNotBuilt, RuntimeError)
    with pytest.raises(ViewerNotBuilt, match="make frontend"):
        small_flow().to_html()


def test_inline_code_cannot_close_its_element(monkeypatch: pytest.MonkeyPatch) -> None:
    js = "const a = '</script>'; const b = '</SCRIPT >'; const c = '<!-- x';"
    css = "/* </style> </STYLE> <!-- */ a{color:red}"
    monkeypatch.setattr("okasa.view.html._load_bundle", lambda: (js, css))
    page = small_flow().to_html()
    assert len(re.findall(r"<script\b", page, re.I)) == 2
    assert len(re.findall(r"</script", page, re.I)) == 2
    assert len(re.findall(r"<style\b", page, re.I)) == 1
    assert len(re.findall(r"</style", page, re.I)) == 1
    assert "<!--" not in page
    assert r"'<\/script>'" in page and r"'<\/script >'" in page  # also for other letter cases
    assert r"/* <\/style> <\/style> <\!-- */" in page
    assert r"'<\!-- x'" in page


def test_no_external_reference(stub: None, example: dt.Flow | dt.VariantSet) -> None:
    page = example.to_html()
    # the one href of the page is the favicon, inlined as a data URI
    assert len(ICON.findall(page)) == 1
    page = ICON.sub("", page)
    assert not re.search(r"""\b(src|href)\s*=""", PAYLOAD.sub("", page))
    # The payload holds one kind of reference: a <use> that places an outline of its own
    # asset. Its href is a local "#id", never a URL.
    data = payload_of(page)
    texts = json.dumps(data, ensure_ascii=False)
    hrefs = re.findall(r"""\b(?:src|href)\s*=\s*\\?["']?([^"'\\\s>]*)""", texts)
    assert len(hrefs) == len(re.findall(r'<use href="#', "".join(data["assets"].values())))
    assert all(re.fullmatch(r"#[A-Za-z][A-Za-z0-9_-]*", h) for h in hrefs), hrefs[:3]
    assert "@import" not in page and "url(" not in page
    assert urls_outside_payload(page) <= ALLOWED_URLS


def test_hostile_text_cannot_break_out(stub: None) -> None:
    flow = dt.Flow(
        HOSTILE,
        id="hostile",
        subtitle=HOSTILE,
        description=HOSTILE,
        dimensions={"year": {"size": 3, "label": HOSTILE, "symbol": "y"}},
        provenance={"repository": HOSTILE, "commit": HOSTILE, "paths": [HOSTILE], "note": HOSTILE},
    )
    a = flow.data(
        "a",
        dims=["year", "gcm"],
        id="a",
        label=HOSTILE,
        short=HOSTILE,
        notes=[HOSTILE],
        units=HOSTILE,
        format=HOSTILE,
        meta={HOSTILE: HOSTILE, "nested": {"k": [HOSTILE]}},
        code={"path": HOSTILE, "call": HOSTILE},
    )
    op = flow.op(
        "reduce",
        [a],
        id="op",
        label=HOSTILE,
        symbol="</script>",
        formula=HOSTILE,
        op=HOSTILE,
        reduce="gcm",
        meta={"note": HOSTILE},
    )
    out = flow.data("out", id="out", label=HOSTILE, inputs=[op])
    flow.external("service", [out], id="ext", label=HOSTILE, system=HOSTILE, dims=["year"])
    flow.stage(HOSTILE, ["a", "op"], id="s1", sublabel=HOSTILE, tag=HOSTILE[:8])
    flow.connect("a", "ext", kind="reference", label=HOSTILE)
    flow.note(HOSTILE)
    flow.caveat(HOSTILE)
    flow.notation(HOSTILE)
    page = flow.to_html()
    assert len(re.findall(r"<script\b", page, re.I)) == 2
    assert len(re.findall(r"</script", page, re.I)) == 2
    assert "<!--" not in page and "]]>" not in page
    block = PAYLOAD.search(page)
    assert block and "\u2028" not in block.group(1) and "<" not in block.group(1)
    assert payload_of(page) == page_payload(flow.view_payload(figure=True))
    assert payload_of(page)["title"] == HOSTILE
    assert {n["label"] for n in payload_of(page)["nodes"] if n["id"] != "ext"} == {HOSTILE}
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    assert title and "<" not in title.group(1) and "W" * 300 in title.group(1)


# ------------------------------------------------------------------ the real bundle

BUNDLE = resources.files("okasa").joinpath("_static", "viewer")
STYLE = re.compile(r"<style>(.*?)</style>", re.S)

#: Calls that could reach a network or run text as code. None may be in the bundle.
FORBIDDEN_CALLS = (
    r"\bfetch\s*\(",
    r"\bXMLHttpRequest\b",
    r"\bWebSocket\b",
    r"\bEventSource\b",
    r"\bsendBeacon\b",
    r"\bimportScripts\b",
    r"\beval\s*\(",
    r"\bnew Function\b",
    r"(?<![.\w])import\s*\(",
)


def test_the_built_viewer_is_in_the_package() -> None:
    """The built files are committed. A missing file is a failure, not a skip."""
    for name in ("viewer.js", "viewer.css", "manifest.json", "THIRD_PARTY_LICENSES.txt"):
        assert BUNDLE.joinpath(name).is_file(), f"okasa/_static/viewer/{name} is missing"


def test_manifest_matches_the_built_files() -> None:
    import hashlib

    from okasa.view import PAYLOAD_VERSION

    manifest = json.loads(BUNDLE.joinpath("manifest.json").read_text(encoding="utf-8"))
    # the bundle reads the payload of Python, or 0.2 until the viewer ships 0.3. Then the gate
    # in okasa.view.html writes the payload down. Any other version is a stale bundle
    assert manifest["payload_version"] in (PAYLOAD_VERSION, "0.2")
    for name, facts in manifest["files"].items():
        data = BUNDLE.joinpath(name).read_bytes()
        assert len(data) == facts["bytes"], f"{name}: the manifest is stale. Run `make frontend`"
        assert hashlib.sha256(data).hexdigest() == facts["sha256"], f"{name}: stale manifest"


def test_bundle_size_stays_under_the_budget() -> None:
    """ELK is about three quarters of the script."""
    assert len(BUNDLE.joinpath("viewer.js").read_bytes()) < 2_500_000
    assert len(BUNDLE.joinpath("viewer.css").read_bytes()) < 100_000


def test_bundle_has_no_network_or_eval_calls() -> None:
    script = BUNDLE.joinpath("viewer.js").read_text(encoding="utf-8")
    for pattern in FORBIDDEN_CALLS:
        assert not re.search(pattern, script), f"the bundle matches {pattern}"
    style = BUNDLE.joinpath("viewer.css").read_text(encoding="utf-8")
    assert "@import" not in style and "url(" not in style and "http" not in style


def test_third_party_licenses_name_every_bundled_family() -> None:
    text = BUNDLE.joinpath("THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    for name in ("react", "react-dom", "@xyflow/react", "elkjs", "zustand", "d3-zoom"):
        assert name in text, f"{name} is not in THIRD_PARTY_LICENSES.txt"
    assert "EPL-2.0" in text and "MIT" in text


def test_bundle_keeps_the_elkjs_notices() -> None:
    """EPL-2.0 sections 3.1 a and 3.3: the copyright headers and the source statement ship."""
    script = BUNDLE.joinpath("viewer.js").read_text(encoding="utf-8")
    head = script[:4000]
    for year in ("2017", "2021"):
        assert f" * Copyright (c) {year} Kiel University and others." in head
    assert head.count("SPDX-License-Identifier: EPL-2.0 OR GPL-3.0-or-later") == 2
    text = BUNDLE.joinpath("THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    elk = text.split("\nelkjs@", 1)[1].split("=" * 78 + "\n\n", 1)[1]
    assert elk.startswith("Copyright (c) 2017 Kiel University and others.\n")
    assert "https://github.com/kieler/elkjs (tag " in elk
    assert "rolldown (runtime helpers)@" in text


def test_real_bundle_page_is_self_contained(example: dt.Flow | dt.VariantSet) -> None:
    page = example.to_html()
    assert len(ICON.findall(page)) == 1
    page = ICON.sub("", page)
    # the bundle holds the text "<script>" inside React. Count real elements instead
    assert count_elements(page).get("script") == 2
    assert len(re.findall(r"</script", page, re.I)) == 2
    # the bundle code holds the text "href=". Look at the attributes of real elements
    used = set().union(*element_attributes(page).values())
    assert not used & {"src", "href", "srcset", "action", "data", "background", "poster"}
    styles = STYLE.findall(page)
    assert len(styles) == 1
    assert "@import" not in styles[0] and "url(" not in styles[0]
    assert urls_outside_payload(page) <= ALLOWED_URLS
    assert payload_of(page) == page_payload(example.view_payload(figure=True))
    assert payload_of(page)["payload_version"] == BUNDLE_PAYLOAD_VERSION
    assert "data-okasa-viewer" in page
    assert "connect-src 'none'" in page and "default-src 'none'" in page


def test_real_bundle_loads_from_the_package() -> None:
    from okasa.view.html import _load_bundle

    script, style = _load_bundle()
    assert script.strip() and style.strip()
