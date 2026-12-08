"""The interactive page: one self-contained HTML file.

The page holds the built viewer (one JavaScript module and one stylesheet from
the package), the view payload as JSON and a root element. It loads nothing
from a network. A Content-Security-Policy meta tag makes that a rule of the
browser, not only a habit of the code.

The page carries the payload version that the shipped viewer reads. That
version is :data:`BUNDLE_PAYLOAD_VERSION`, read from the manifest of the
bundle. While the bundle reads 0.2, :func:`page_payload` writes the 0.3
payload down to 0.2. When the frontend ships a bundle that reads 0.3, the
manifest says so and the page carries 0.3 unchanged.

:func:`publish_folder` writes the page with its static figure, the payload and
the third-party notices into one folder for a static host.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from okasa._chrome import favicon_link
from okasa.backends.html import safe_json
from okasa.view.payload import ANY_THEME, PAYLOAD_VERSION, ViewPayload

__all__ = [
    "BUNDLE_PAYLOAD_VERSION",
    "PUBLISH_FILES",
    "ViewerNotBuilt",
    "page_payload",
    "page_policy",
    "payload_02",
    "publish_folder",
    "to_interactive_html",
]


def _bundle_payload_version() -> str:
    """The payload version in ``okasa/_static/viewer/manifest.json``, else ``PAYLOAD_VERSION``."""
    item = resources.files("okasa").joinpath("_static").joinpath("viewer").joinpath("manifest.json")
    try:
        version = json.loads(item.read_text(encoding="utf-8")).get("payload_version")
    except (OSError, ValueError, AttributeError):
        return PAYLOAD_VERSION
    return str(version) if version else PAYLOAD_VERSION


#: Payload version that the shipped viewer bundle reads. The one gate of the switch to 0.3.
BUNDLE_PAYLOAD_VERSION: str = _bundle_payload_version()

#: Rules of the page that do not depend on its script.
_POLICY_REST = "style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'; font-src 'none'"

#: Page style. The viewer fills the window.
_PAGE_STYLE = "html,body{height:100%;margin:0}\ndiv[data-okasa-viewer]{height:100vh;width:100%}\n"

_UNSAFE = (
    (re.compile(r"</script", re.I), r"<\/script"),
    (re.compile(r"</style", re.I), r"<\/style"),
    (re.compile(r"<!--"), r"<\!--"),
)


class ViewerNotBuilt(RuntimeError):
    """The built viewer files are not in the package."""


def _load_bundle() -> tuple[str, str]:
    """Return the text of ``viewer.js`` and ``viewer.css`` from the package."""
    folder = resources.files("okasa").joinpath("_static").joinpath("viewer")
    texts: list[str] = []
    for name in ("viewer.js", "viewer.css"):
        item = folder.joinpath(name)
        if not item.is_file():
            raise ViewerNotBuilt(
                f"the interactive viewer is not built: okasa/_static/viewer/{name} is missing. "
                "Run `make frontend` in a source checkout"
            )
        texts.append(item.read_text(encoding="utf-8"))
    return texts[0], texts[1]


def _inline(code: str) -> str:
    """Make code safe inside ``<script>`` or ``<style>``: no sequence can close the element."""
    for pattern, safe in _UNSAFE:
        code = pattern.sub(safe.replace("\\", "\\\\"), code)
    return code


def page_policy(script: str, *, watch: bool = False) -> str:
    """Return the Content-Security-Policy of the page for one script text.

    Only the module script of the page may run: the policy names the SHA-256
    digest of the exact text between ``<script type="module">`` and
    ``</script>``. Nothing loads from a network. The payload block is JSON data
    and needs no grant.

    Parameters
    ----------
    script
        The text of the script element, as written into the page.
    watch
        A page written by ``--watch`` also loads its sidecar ``<page>.watch.js`` from the
        same folder. The policy then adds ``'self'`` and ``file:`` to ``script-src``. No other
        script source is added, and the page still loads nothing from a network.
    """
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    sources = f"'sha256-{digest}'" + (" 'self' file:" if watch else "")
    return f"default-src 'none'; script-src {sources}; {_POLICY_REST}"


# ------------------------------------------------------------------ payload 0.2 for the old bundle

#: Sections that payload 0.3 adds to nodes and edges. The 0.2 page leaves them out.
_NEW_SECTIONS = frozenset({"config", "flows", "notation"})
#: Faces of the 0.2 viewer. Other faces open as ``card``.
_FACES_02 = ("card", "compact", "block")
_NODE_02 = (
    "id", "kind", "type", "label", "short", "description", "shape", "glyph", "block", "symbol",
    "face", "badges", "dims", "input_dims", "changes", "status", "parent", "groups", "rank",
    "variant", "sections",
)  # fmt: skip
_EDGE_02 = (
    "key", "source", "target", "kind", "port", "label", "dims", "dependency", "line", "tone",
    "variant", "sections",
)  # fmt: skip


def _art_02(art: Mapping[str, Any] | None, used: set[str]) -> dict[str, Any] | None:
    if art is None:
        return None
    assets = art["assets"]
    light = assets.get(ANY_THEME) or assets.get("paper")
    dark = assets.get(ANY_THEME) or assets.get("dark")
    if light is None or dark is None:
        raise ValueError(
            f"art {art['name']!r} is not drawn in the themes paper and dark. The shipped viewer "
            "reads payload 0.2, which needs both. Carry them with themes=[..., 'paper', 'dark']"
        )
    used.update((light, dark))
    size = {"width": art["width"], "height": art["height"]}
    return {"name": art["name"], "light": light, "dark": dark, **size}


def _check_02(check: Mapping[str, Any]) -> dict[str, Any]:
    return {k: check[k] for k in ("label", "status", "node", "detail")}


def _sections_02(sections: list[dict[str, Any]], used: set[str], *, owned: bool) -> list[Any]:
    out = []
    for section in sections:
        if owned and section["id"] in _NEW_SECTIONS:
            continue
        out.append(
            {
                **section,
                "checks": [_check_02(c) for c in section["checks"]],
                "art": _art_02(section["art"], used),
            }
        )
    return out


def _tokens_02(tokens: Mapping[str, Any]) -> dict[str, Any]:
    fonts = tokens["fonts"]
    return {
        "colors": tokens["colors"],
        "status": tokens["status"],
        "fonts": {"sans": fonts["sans"], "serif": fonts["math"], "mono": fonts["mono"]},
        "roles": tokens["roles"],
        "min_size": tokens["min_size"],
    }


def _state_02(state: Mapping[str, Any], selectable: set[str]) -> dict[str, Any]:
    tracks = [t for t in state["tracks"] or [] if t.startswith("dim:")]
    theme = {"paper": "light", "dark": "dark"}.get(state["theme"] or "")
    return {
        "collapsed": state["collapsed"],
        "selected": state["selected"] if state["selected"] in selectable else None,
        "viewport": state["viewport"],
        "direction": state["direction"],
        "face_style": state["face"] if state["face"] in _FACES_02 else None,
        "theme": theme,
        "trace": tracks[0][len("dim:") :] if tracks else None,
    }


def payload_02(payload: ViewPayload) -> dict[str, Any]:
    """Write a payload 0.3 down to 0.2, for a viewer bundle that reads only 0.2.

    Rows, links, tracks, icons, notation, config records and the other parts
    of 0.3 are left out. Art keeps the drawings of ``paper`` (as ``light``) and
    ``dark``. A face that 0.2 does not know opens as ``card``. The result is
    the payload a v0.2 build gave for the same model.

    Raises
    ------
    ValueError
        When the payload does not carry the themes ``paper`` and ``dark``.
    """
    data = payload.model_dump(mode="json")
    for name in ("paper", "dark"):
        if name not in data["themes"]:
            raise ValueError(
                f"the shipped viewer reads payload 0.2, which needs the theme {name!r}. "
                f"Carried: {', '.join(data['themes'])}"
            )
    used: set[str] = set()
    nodes = []
    for node in data["nodes"]:
        item = {k: node[k] for k in _NODE_02}
        item["glyph"] = _art_02(node["glyph"], used)
        item["block"] = _art_02(node["block"], used)
        item["symbol"] = node["symbol"] if node["kind"] == "op" else None
        item["sections"] = _sections_02(node["sections"], used, owned=True)
        nodes.append(item)
    edges = []
    for edge in data["edges"]:
        item = {k: edge[k] for k in _EDGE_02}
        item["sections"] = _sections_02(edge["sections"], used, owned=True)
        edges.append(item)
    groups = [
        {
            **{k: v for k, v in g.items() if k not in ("function", "levels")},
            "summary": {k: v for k, v in g["summary"].items() if k != "steps"},
            "sections": _sections_02(g["sections"], used, owned=False),
        }
        for g in data["groups"]
        if g["kind"] != "function"  # a group made for v0.5 function groups only
    ]
    figure = _art_02(data["figure"], used)
    sections = _sections_02(data["sections"], used, owned=False)
    options = data["options"]
    selectable = {n["id"] for n in nodes} | {g["id"] for g in groups} | {e["key"] for e in edges}
    return _without(
        _LATER_THAN_02,
        {
            "payload_version": "0.2",
            "generator": data["generator"],
            "kind": data["kind"],
            "id": data["id"],
            "title": data["title"],
            "subtitle": data["subtitle"],
            "mode": data["mode"],
            "schematic": data["schematic"],
            "caveats": data["caveats"],
            "badges": data["badges"],
            "figure": figure,
            "figure_layout": data["figure_layout"],
            "dims": data["dims"],
            "nodes": nodes,
            "edges": edges,
            "groups": groups,
            "checks": [_check_02(c) for c in data["checks"]],
            "node_types": data["node_types"],
            "sections": sections,
            "assets": {k: v for k, v in sorted(data["assets"].items()) if k in used},
            "themes": {
                "light": _tokens_02(data["themes"]["paper"]),
                "dark": _tokens_02(data["themes"]["dark"]),
            },
            "options": {
                "direction": options["direction"],
                "face_style": options["face"] if options["face"] in _FACES_02 else "card",
                "theme": "dark" if options["theme"] == "dark" else "light",
                "minimap": options["minimap"],
                "inspector": options["inspector"],
            },
            "state": _state_02(data["state"], selectable),
        },
    )


#: Fields that payload 0.3 added to a dimension, a change or a node after 0.2 was frozen.
_LATER_THAN_02 = frozenset(
    {
        "size_source",
        "ragged_over",
        "overlap",
        "decided_by",
        "couples",
        "commutes",
        "conditions",
        "motion",
    }
)


def _without(keys: frozenset[str], value: dict[str, Any]) -> dict[str, Any]:
    """Return a mapping of plain data without the given keys, at any depth."""

    def clean(item: Any) -> Any:
        if isinstance(item, dict):
            return {k: clean(v) for k, v in item.items() if k not in keys}
        if isinstance(item, list):
            return [clean(v) for v in item]
        return item

    return {k: clean(v) for k, v in value.items() if k not in keys}


def page_payload(
    payload: ViewPayload | Mapping[str, Any], *, version: str | None = None
) -> dict[str, Any]:
    """Return the payload as plain data in the version the viewer bundle reads.

    Parameters
    ----------
    payload
        A view payload, from :func:`okasa.view.build_view`, or plain data. Plain
        data of another version passes unchanged, and the viewer shows its
        message for a version it does not read.
    version
        The version to write. By default :data:`BUNDLE_PAYLOAD_VERSION`.

    Raises
    ------
    ValueError
        When the bundle reads a version this okasa cannot write.
    """
    wanted = version or BUNDLE_PAYLOAD_VERSION
    if wanted not in (PAYLOAD_VERSION, "0.2"):
        raise ValueError(
            f"the viewer bundle reads payload version {wanted!r}. "
            f"This okasa writes {PAYLOAD_VERSION} and 0.2. Rebuild the viewer with `make frontend`"
        )
    if not isinstance(payload, ViewPayload):
        data = dict(payload)
        if wanted != "0.2" or data.get("payload_version") != PAYLOAD_VERSION:
            return data
        payload = ViewPayload.model_validate(data)
    if wanted == "0.2":
        return payload_02(payload)
    return payload.model_dump(mode="json")


def to_interactive_html(
    payload: ViewPayload | Mapping[str, Any], *, title: str | None = None
) -> str:
    """Write one self-contained HTML document with the interactive viewer.

    The page holds the payload in the version the shipped viewer reads
    (:func:`page_payload`).

    Parameters
    ----------
    payload
        A view payload, from :func:`okasa.view.build_view`.
    title
        Title of the page. By default the title of the payload.

    Raises
    ------
    ViewerNotBuilt
        When the built viewer is not in the package.
    """
    script, style = _load_bundle()
    data = page_payload(payload)
    heading = html.escape(title or str(data.get("title") or "Okasa figure"))
    module = f"\n{_inline(script)}\n"
    policy = page_policy(module, watch=data.get("watch") is True)
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
        f"{favicon_link()}\n"
        f"<title>{heading}</title>\n"
        f"<style>{_PAGE_STYLE}{_inline(style)}</style>\n"
        "</head>\n"
        "<body>\n"
        "<div data-okasa-viewer></div>\n"
        "<noscript>The interactive figure needs JavaScript. "
        "Export an SVG with `okasa render` to read it without scripts.</noscript>\n"
        f'<script type="application/json" data-okasa-payload>{safe_json(data)}</script>\n'
        f'<script type="module">{module}</script>\n'
        "</body>\n"
        "</html>\n"
    )


# ------------------------------------------------------------------ publish folder

#: Files of a publish folder, in the order they are written. Files with these names are replaced.
PUBLISH_FILES: tuple[str, ...] = (
    "index.html",
    "figure.svg",
    "figure.png",
    "view.json",
    "THIRD_PARTY_LICENSES.txt",
    ".nojekyll",
)


def _licenses() -> bytes:
    """The notices of the bundled viewer code, from the package."""
    folder = resources.files("okasa").joinpath("_static").joinpath("viewer")
    item = folder.joinpath("THIRD_PARTY_LICENSES.txt")
    if not item.is_file():
        raise ViewerNotBuilt(
            "the interactive viewer is not built: okasa/_static/viewer/THIRD_PARTY_LICENSES.txt "
            "is missing. Run `make frontend` in a source checkout"
        )
    return item.read_bytes()


def publish_folder(
    folder: str | Path,
    payload: ViewPayload | Mapping[str, Any],
    *,
    svg: str,
    png: bytes | None,
) -> list[Path]:
    """Write the publish folder of one figure for a static host.

    ``index.html`` is the page of :func:`to_interactive_html`. It holds its
    payload inline and never reads ``view.json``, so it also works from
    ``file://``. ``view.json`` is the same payload, for other tools.

    Parameters
    ----------
    folder
        The folder. It is made when missing. Files of other names stay as they are.
    payload
        The view payload of the page, with its figure.
    svg
        The static figure.
    png
        The figure as a PNG with caption and link line, or ``None`` when it
        cannot be drawn. Then an older ``figure.png`` is removed, so the
        folder never holds a stale image.

    Returns
    -------
    list of Path
        The files written, in the order of :data:`PUBLISH_FILES`.

    Raises
    ------
    ValueError
        When ``folder`` is a file.
    ViewerNotBuilt
        When the built viewer is not in the package.
    """
    root = Path(folder)
    if root.exists() and not root.is_dir():
        raise ValueError(f"publish folder {root} is a file. Give the path of a folder")
    data = page_payload(payload)
    files: dict[str, bytes | None] = {
        "index.html": to_interactive_html(data).encode("utf-8"),
        "figure.svg": svg.encode("utf-8"),
        "figure.png": png,
        "view.json": (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
            "utf-8"
        ),
        "THIRD_PARTY_LICENSES.txt": _licenses(),
        ".nojekyll": b"",
    }
    root.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name in PUBLISH_FILES:
        target = root / name
        content = files[name]
        if content is None:
            if target.is_file():
                target.unlink()
            continue
        target.write_bytes(content)
        written.append(target)
    return written
