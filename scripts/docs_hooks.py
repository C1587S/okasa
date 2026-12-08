"""MkDocs hook: write the interactive pages of the gallery into the built site.

The pages are a few MB each, so they are not committed. After every build the
hook writes ``<site_dir>/interactive/<name>.html`` for each page of
``okasa.gallery.PAGES``: two files of the tutorial, ``towns.yaml`` and
``stations.yaml``. ``mkdocs serve``
builds into a temporary ``site_dir`` and runs the same hook, so the pages exist
while serving. ``on_serve`` also watches the files the pages are made from.

Enable it in ``mkdocs.yml``::

    hooks:
      - scripts/docs_hooks.py
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from okasa.gallery import PAGES, Page, page_html, page_sources

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs" / "tutorial"
FOLDER = "interactive"

log = logging.getLogger("mkdocs.hooks.okasa")

# Pages by name, with the file times they were made from. A rebuild while serving reuses them.
_CACHE: dict[str, tuple[tuple[float, ...], str]] = {}


def page_names() -> list[str]:
    """Return the names of the interactive pages, in the order of the gallery."""
    return [page.name for page in PAGES]


def page(item: Page) -> str:
    """Return one interactive page, made again only when a file it is made from changed."""
    sources = page_sources(item, TUTORIAL)
    stamp = tuple(path.stat().st_mtime if path.exists() else 0.0 for path in sources)
    cached = _CACHE.get(item.name)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    text = page_html(item, TUTORIAL)
    _CACHE[item.name] = (stamp, text)
    return text


def on_serve(server: Any, config: Any, builder: Any, **kwargs: Any) -> Any:
    """Rebuild when a tutorial file of a page changes."""
    watched: set[Path] = set()
    for item in PAGES:
        watched.update(path for path in page_sources(item, TUTORIAL) if path.exists())
    for path in sorted(watched):
        server.watch(str(path))
    return server


def on_post_build(config: Any, **kwargs: Any) -> None:
    """Write the interactive pages into the site folder."""
    target = Path(config["site_dir"]) / FOLDER
    target.mkdir(parents=True, exist_ok=True)
    for item in PAGES:
        text = page(item)
        (target / f"{item.name}.html").write_text(text, encoding="utf-8")
        log.info(
            "interactive page %s/%s.html (%s bytes)", FOLDER, item.name, f"{len(text.encode()):,}"
        )
