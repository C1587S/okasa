"""The data card: a scene that shows what a file holds, from metadata only."""

from __future__ import annotations

from typing import Any

from okasa.data.meta import human_bytes
from okasa.scene.parts import SIZE, badge, dim_chips, dim_color, dim_ink, paragraph, status_mark
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import ellipsize, text_width
from okasa.semantics.model import Dim
from okasa.themes import Theme, default_role_map, load_theme

PAD = 16.0
OUTER = 12.0
LITERAL_BLOCKS = 24
SMALL = SIZE["small"]
NAME_COL = 78.0


def _dims(items: list[tuple[str, int | None]]) -> list[Dim]:
    roles = default_role_map()
    seen: dict[str, int] = {}
    out = []
    for name, size in items:
        role = roles.get(name.lower(), "other")
        shade = seen.get(role, 0)
        seen[role] = shade + 1
        out.append(Dim(name, size, role=role, shade=shade, origin="bound"))
    return out


def _heading(g: Canvas, x: float, y: float, w: float, text: str, th: Theme) -> float:
    """Draw a rule and a small heading. Return the baseline of the first content line."""
    g.line(x, y, x + w, y, stroke=th.colors.hair, sw=1)
    g.text(
        x,
        y + 19,
        text,
        size=SMALL,
        fill=th.colors.muted,
        weight=700,
        letter_spacing=0.08,
    )
    return y + 36


def _line(
    g: Canvas,
    x: float,
    y: float,
    w: float,
    text: str,
    th: Theme,
    *,
    fill: str | None = None,
    family: str = "mono",
    weight: int = 400,
) -> float:
    """Draw wrapped text. Return the next baseline."""
    return paragraph(
        g,
        x,
        y,
        text,
        w,
        size=SMALL,
        fill=fill or th.colors.ink,
        family=family,
        weight=weight,
        line_height=1.4,
    )


def _check(g: Canvas, x: float, y: float, w: float, text: str, ok: bool | None, th: Theme) -> float:
    status_mark(g, x + 7, y - 4, "unknown" if ok is None else ("ok" if ok else "fail"), th, r=6.5)
    return _line(g, x + 22, y, w - 22, text, th, weight=600)


def _chunk_lanes(
    g: Canvas, x: float, y: float, w: float, lanes: list[dict[str, Any]], th: Theme
) -> float:
    dims = {d.name: d for d in _dims([(ln["dim"], ln["size"]) for ln in lanes])}
    lane_x, lane_w = x + NAME_COL, w - NAME_COL
    for lane in lanes:
        dim = dims[lane["dim"]]
        name = ellipsize(lane["dim"], NAME_COL - 8, SMALL, "mono", 600)
        g.text(x, y + 9, name, size=SMALL, fill=dim_ink(th, dim), family="mono", weight=600)
        n, sizes = lane["n"], lane["sizes"]
        fill = dim_color(th, dim)
        if n <= LITERAL_BLOCKS:
            gap = 2.0 if lane_w / n > 8 else 1.0
            usable = lane_w - gap * (n - 1)
            total = float(sum(sizes))
            bx = lane_x
            for s in sizes:
                bw = max(2.0, s / total * usable)
                g.rect(bx, y, bw, 10, fill=fill, rx=1)
                bx += bw + gap
        else:
            shown, ell = 22, 14.0
            bw = (lane_w - ell - 1.0 * (shown - 1)) / shown
            for k in range(shown):
                g.rect(lane_x + k * (bw + 1.0), y, bw, 10, fill=fill, rx=1)
            g.text(lane_x + lane_w - ell + 2, y + 9, "…", size=SMALL, fill=th.colors.muted)
        label = f"{lane['size']:,} · {n:,} × {lane['chunk']:,}"
        g.text(lane_x, y + 24, label, size=SMALL, fill=th.colors.muted, family="mono")
        y += 38
    return y


def _variables(
    g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme, limit: int = 6
) -> float:
    c = th.colors
    shown = meta["variables"][:limit]
    for v in shown:
        right = v["dtype"] + (f" · {human_bytes(v['nbytes'])}" if v["nbytes"] else "")
        room = w - text_width(right, SMALL, "mono") - 10
        g.text(
            x,
            y,
            ellipsize(v["name"], room, SMALL, "mono", 700),
            size=SMALL,
            fill=c.ink,
            family="mono",
            weight=700,
        )
        g.text(x + w, y, right, size=SMALL, fill=c.muted, family="mono", anchor="end")
        y += 16
        if v["dims"] or "units" in v:
            dims = "(" + ", ".join(v["dims"]) + ")" if v["dims"] else ""
            if meta["format"] in ("ZARR", "NETCDF") and not meta["coo"]:
                units = v["units"] or "units unknown"
                text = f"{dims} · {units}" if dims else units
            else:
                text = dims
            if text:
                # wrapped, not cut: the units are part of the meaning
                y = _line(g, x, y, w, text, th, fill=c.muted) + 1
        y += 5
    hidden = meta["n_variables"] - len(shown)
    if hidden > 0:
        g.text(x, y, f"+ {hidden} more", size=SMALL, fill=c.muted)
        y += 18
    return y


COORD_ROWS = 10  # coordinates listed before the rest is folded into a count


def _coords(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    coords = list(meta["coords"].items())
    dims = {d.name: d for d in _dims([(k, v[2]) for k, v in coords])}
    for name, (first, last, count) in coords[:COORD_ROWS]:
        count_text = f"{count:,}"
        g.text(
            x,
            y,
            ellipsize(name, NAME_COL - 8, SMALL, "mono", 700),
            size=SMALL,
            fill=dim_ink(th, dims[name]),
            family="mono",
            weight=700,
        )
        room = w - NAME_COL - text_width(count_text, SMALL, "mono") - 12
        text = (
            str(first) if count == 1 else f"{first}, {last}" if count == 2 else f"{first} … {last}"
        )
        g.text(
            x + NAME_COL,
            y,
            ellipsize(text, room, SMALL, "mono"),
            size=SMALL,
            fill=c.ink,
            family="mono",
        )
        g.text(x + w, y, count_text, size=SMALL, fill=c.muted, family="mono", anchor="end")
        y += 17
    if len(coords) > COORD_ROWS:
        g.text(x, y, f"+ {len(coords) - COORD_ROWS} more", size=SMALL, fill=c.muted)
        y += 17
    return y


def _attrs(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    items = list(meta["attrs"].items())
    for key, value in items[:5]:
        kw = min(text_width(key, SMALL, "mono") + 12, w * 0.4)
        g.text(x, y, ellipsize(key, kw - 8, SMALL, "mono"), size=SMALL, fill=c.muted, family="mono")
        g.text(
            x + kw,
            y,
            ellipsize(value, w - kw, SMALL, "mono"),
            size=SMALL,
            fill=c.ink,
            family="mono",
        )
        y += 17
    if len(items) > 5:
        g.text(x, y, f"+ {len(items) - 5} more", size=SMALL, fill=c.muted)
        y += 17
    return y


def _thumbnail(g: Canvas, x: float, y: float, w: float, coo: dict[str, Any], th: Theme) -> float:
    c = th.colors
    src, tgt = _dims([(coo["source"], coo["n_source"]), (coo["target"], coo["n_target"])])
    grid = coo["thumbnail"]
    rows, cols = len(grid), len(grid[0])
    cell_w = min(8.0, 170.0 / cols)
    cell_h = min(6.0, 150.0 / rows)
    peak = max(max(r) for r in grid) or 1
    left = x + 10
    top = y + 8
    g.rect(left, top, cols * cell_w, rows * cell_h, fill=c.faint, stroke=c.edge, sw=1)
    for i, row in enumerate(grid):
        for j, count in enumerate(row):
            if count:
                g.rect(
                    left + j * cell_w,
                    top + i * cell_h,
                    cell_w,
                    cell_h,
                    fill=c.ink,
                    fill_opacity=0.35 + 0.65 * count / peak,
                )
    g.rect(x, top, 5, rows * cell_h, fill=dim_color(th, src))
    g.rect(left, y, cols * cell_w, 5, fill=dim_color(th, tgt))
    bottom = top + rows * cell_h
    binned = coo["n_source"] > rows or coo["n_target"] > cols
    note = "cells binned from the triples" if binned else "one cell per entry"
    tx = left + cols * cell_w + 16
    if w - (tx - x) < 150:
        ty = bottom + 18
        tx = x
    else:
        ty = top + 11
    tw = x + w - tx
    g.text(tx, ty, "W[", size=SMALL, fill=c.ink, family="mono")
    spans_x = tx + text_width("W[", SMALL, "mono")
    g.text(spans_x, ty, src.name, size=SMALL, fill=dim_ink(th, src), family="mono", weight=700)
    spans_x += text_width(src.name, SMALL, "mono", 700)
    g.text(spans_x, ty, ", ", size=SMALL, fill=c.ink, family="mono")
    spans_x += text_width(", ", SMALL, "mono")
    g.text(spans_x, ty, tgt.name, size=SMALL, fill=dim_ink(th, tgt), family="mono", weight=700)
    spans_x += text_width(tgt.name, SMALL, "mono", 700)
    g.text(spans_x, ty, "]", size=SMALL, fill=c.ink, family="mono")
    ty += 17
    ty = _line(g, tx, ty, tw, f"{coo['n_source']:,} × {coo['n_target']:,}", th)
    ty = _line(g, tx, ty, tw, f"nnz {coo['nnz']:,} ({coo['density']:.1%})", th)
    ty = _line(g, tx, ty, tw, f"rows: {src.name}", th, fill=dim_ink(th, src), weight=600)
    ty = _line(g, tx, ty, tw, f"columns: {tgt.name}", th, fill=dim_ink(th, tgt), weight=600)
    ty = _line(g, tx, ty, tw, note, th, fill=c.muted, family="sans")
    return max(bottom, ty) + 6


def _coo(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    coo = meta["coo"]
    y = _heading(g, x, y, w, "INFERRED SPARSE MATRIX (COO LONG FORM)", th)
    y = _thumbnail(g, x, y - 12, w, coo, th) + 12
    norm = coo["normalization"]
    attr = coo["attribute"]
    if attr is None:
        y = _line(g, x, y, w, "normalization: no attribute in the file", th, fill=c.muted)
    else:
        y = _line(g, x, y, w, f"normalization attribute: {attr}", th)
    per_source = coo["axis"] == "per_source"
    formula = "Σₐ W[r,a] = 1" if per_source else "Σᵣ W[r,a] = 1"
    unit = "sources" if per_source else "destinations"
    if norm is None:
        unit += " (attribute missing, per source assumed)"
    text = f"{formula} for {coo['sums_ok']:,}/{coo['checked']:,} {unit}"
    y = _check(g, x, y + 4, w, text, coo["sums_ok"] == coo["checked"], th)
    note = (
        f"Explicit read of {', '.join(coo['variables'])} for validation only: "
        f"{human_bytes(coo['read_bytes'])}. The dense matrix is never built."
    )
    return _line(g, x, y + 4, w, note, th, fill=c.muted, family="sans")


def _grid(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    y = _heading(g, x, y, w, "INFERRED GRID (CONSERVATIVE)", th)
    grid = meta["grid"]
    n = meta["n_rows"]
    if not grid:
        y = _check(g, x, y, w, "no regular grid found", None, th)
        return _line(
            g,
            x,
            y + 2,
            w,
            "No set of index columns multiplies to the row count and is jointly unique.",
            th,
            fill=c.muted,
            family="sans",
        )
    y = dim_chips(g, x, y, _dims([(a, b) for a, b in grid]), th, w) + 6
    product = " × ".join(f"{size:,}" for _, size in grid)
    names = " × ".join(name for name, _ in grid)
    y = _check(g, x, y, w, f"{product} = {n:,} rows, jointly unique", True, th)
    y = _line(g, x + 22, y, w - 22, names, th, fill=c.muted)
    return y


def _columns(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    y = _heading(g, x, y, w, "COLUMNS", th)
    index = {name for name, _ in meta["grid"] or []}
    dims = {d.name: d for d in _dims([(n, s) for n, s in meta["grid"] or []])}
    for col in meta["columns"][:14]:
        name = col["name"]
        if name in index:
            ink, role = dim_ink(th, dims[name]), "index"
        elif name in meta["constants"]:
            ink, role = c.ink, "constant"
        elif meta["grid"] is not None or meta["scanned"]:
            ink, role = c.ink, "value"
        else:
            ink, role = c.ink, ""
        g.text(
            x,
            y,
            ellipsize(name, 96, SMALL, "mono", 600),
            size=SMALL,
            fill=ink,
            family="mono",
            weight=600,
        )
        g.text(
            x + 104,
            y,
            ellipsize(col["dtype"], 92, SMALL, "mono"),
            size=SMALL,
            fill=c.muted,
            family="mono",
        )
        if col["unique"] is not None:
            g.text(x + 202, y, f"{col['unique']:,} unique", size=SMALL, fill=c.muted, family="mono")
        if role:
            g.text(x + w, y, role, size=SMALL, fill=c.muted, anchor="end")
        y += 17
    if len(meta["columns"]) > 14:
        g.text(x, y, f"+ {len(meta['columns']) - 14} more", size=SMALL, fill=c.muted)
        y += 17
    return y


def _preview(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    y = _heading(g, x, y, w, "PREVIEW · FIRST 4 ROWS", th)
    names = [col["name"] for col in meta["columns"]]
    per = max(1, int(w // 78))
    shown = min(len(names), per)
    cw = w / shown
    for k in range(shown):
        g.text(
            x + k * cw,
            y,
            ellipsize(names[k], cw - 6, SMALL, "mono", 600),
            size=SMALL,
            fill=c.muted,
            family="mono",
            weight=600,
        )
    y += 17
    for row in meta["preview"]:
        for k in range(shown):
            g.text(
                x + k * cw,
                y,
                ellipsize(row[k], cw - 6, SMALL, "mono"),
                size=SMALL,
                fill=c.ink,
                family="mono",
            )
        y += 16
    if shown < len(names):
        g.text(x, y + 2, f"+ {len(names) - shown} more columns", size=SMALL, fill=c.muted)
        y += 18
    return y


def _read_note(meta: dict[str, Any]) -> str:
    size = f"{human_bytes(meta['disk_bytes'])} on disk"
    fmt = meta["format"]
    if meta["coo"]:
        return f"{size} · every weight entry read to check the sums, dense matrix not built"
    if fmt == "CSV":
        return f"{size} · rows scanned (CSV has no lazy schema)"
    if fmt == "PARQUET":
        if meta["scanned"]:
            return f"{size} · columns scanned to infer the grid"
        return f"{size} · metadata only, values not loaded"
    return f"{size} · metadata and labels read, array values not loaded"


def build_card(meta: dict[str, Any], *, theme: Any = "light", width: float = 420) -> Scene:
    """Build the data card for a metadata dictionary from :meth:`DataRef.describe`."""
    th = load_theme(theme)
    c = th.colors
    scene = Scene(
        theme=th,
        title=f"Data card: {meta['name']}",
        desc=f"{meta['format']} file {meta['name']}. Metadata only. No values are shown.",
        meta={"layout": "datacard", "format": meta["format"]},
    )
    g = scene.group(role="card", data={"format": meta["format"]})
    x, w = OUTER + PAD, float(width) - 2 * OUTER - 2 * PAD
    y = OUTER + 30.0
    bw = badge(g, x, y, meta["format"], fill=c.ink, ink=c.canvas)
    g.text(
        x + bw + 10,
        y + 1,
        ellipsize(meta["name"], w - bw - 10, 13.0, "sans", 700),
        size=13.0,
        fill=c.ink,
        weight=700,
    )
    y += 26
    y = _line(g, x, y, w, _read_note(meta), th, fill=c.muted, family="sans")
    if meta["synthetic"]:
        y += 4
        sw = badge(g, x, y, "SYNTHETIC", fill=c.faint, ink=c.ink)
        g.text(x + sw + 8, y, "labelled synthetic", size=SMALL, fill=c.muted)
        y += 18
    y += 6
    fmt = meta["format"]
    if fmt in ("CSV", "PARQUET"):
        y = _tabular(g, x, y, w, meta, th)
    else:
        y = _gridded(g, x, y, w, meta, th)
    frame_h = y - OUTER + 4
    frame = scene.rect(
        OUTER, OUTER, float(width) - 2 * OUTER, frame_h, fill=c.card, stroke=c.hair, sw=1, rx=8
    )
    scene.children.remove(frame)
    scene.children.insert(0, frame)
    scene.fit(margin=OUTER)
    scene.width = max(scene.width, 0.0)
    return scene


def _gridded(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    items = [(k, v) for k, v in meta["sizes"].items()]
    if not meta["coo"]:
        y = _heading(g, x, y, w, "DIMENSIONS", th)
        y = dim_chips(g, x, y, _dims(items), th, w) + 6
        if meta["chunk_lanes"]:
            y = _heading(g, x, y, w, f"CHUNKS · {meta['main']}", th)
            y = _chunk_lanes(g, x, y, w, meta["chunk_lanes"], th)
            # the size on disk in the header covers the whole file or store, with coordinates
            # and metadata. This number covers one variable in memory. Say so.
            facts = (
                f"{meta['n_chunks']:,} chunks · {meta['dtype']} · "
                f"{human_bytes(meta['nbytes'])} uncompressed, this variable only"
            )
            y = _line(g, x, y + 2, w, facts, th) + 6
        elif meta["main"]:
            y = _heading(g, x, y, w, "CHUNKS", th)
            y = _line(g, x, y, w, "not chunked", th, fill=c.muted, family="sans") + 6
    else:
        y = _heading(g, x, y, w, "DIMENSIONS", th)
        y = dim_chips(g, x, y, _dims(items), th, w) + 6
        y = _coo(g, x, y, w, meta, th) + 8
    y = _heading(g, x, y, w, "VARIABLES", th)
    y = _variables(g, x, y, w, meta, th)
    if meta["coords"]:
        y = _heading(g, x, y + 2, w, "COORDINATES", th)
        y = _coords(g, x, y, w, meta, th)
    if meta["attrs"]:
        y = _heading(g, x, y + 4, w, "ATTRIBUTES", th)
        y = _attrs(g, x, y, w, meta, th)
    return y


def _tabular(g: Canvas, x: float, y: float, w: float, meta: dict[str, Any], th: Theme) -> float:
    c = th.colors
    facts = f"{meta['n_rows']:,} rows · {len(meta['columns'])} columns"
    if meta.get("row_groups") is not None:
        facts += f" · {meta['row_groups']:,} row groups"
    y = _line(g, x, y, w, facts, th) + 4
    if meta["scanned"]:
        y = _grid(g, x, y, w, meta, th) + 2
        if meta["constants"]:
            text = "constant: " + ", ".join(f"{k} = {v}" for k, v in meta["constants"].items())
            y = _line(g, x, y, w, text, th, fill=c.muted) + 2
        if meta["value_columns"]:
            y = _line(g, x, y, w, "value: " + ", ".join(meta["value_columns"]), th, fill=c.muted)
    else:
        y = _line(
            g,
            x,
            y,
            w,
            "Grid not inferred. Open with scan=True to infer it.",
            th,
            fill=c.muted,
            family="sans",
        )
    y = _columns(g, x, y + 8, w, meta, th)
    if meta["preview"]:
        y = _preview(g, x, y + 4, w, meta, th)
    return y
