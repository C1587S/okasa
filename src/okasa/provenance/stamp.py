"""Write a plan into outputs, and read it back.

- Zarr store, xarray dataset: group attributes ``okasa_plan``, ``history``,
  ``provenance``, and ``cell_methods`` on each data variable.
- NetCDF: global attributes ``okasa_plan``, a CF ``history`` line per step and
  ``provenance`` (PROV-XML), and ``cell_methods`` on each data variable.
- Parquet: the key-value metadata ``okasa_plan`` of the file.
- CSV, TSV and other files: a sidecar ``<file>.plan.json``.
- SVG: a ``<metadata id="okasa-plan">`` block.
- pandas frame: ``frame.attrs["okasa_plan"]``.

Beside every stamped file, a W3C PROV record of that output is written as
``<stem>_provenance.xml`` and ``<stem>_provenance.json``, the way ESMValTool does,
when the ``prov`` extra is installed.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from okasa.provenance.files import EVERYWHERE, absolute_paths, scrub, sites_in_force, use_sites
from okasa.provenance.model import RESTAMP, PlanDocument, Step, _plan_like, _refusal

__all__ = [
    "ATTRIBUTE",
    "CF_METHODS",
    "cell_methods",
    "cf_comment",
    "find_plan",
    "history",
    "load_plan",
    "private_plan",
    "stamp",
]

#: Name of the attribute or metadata key that holds the plan as JSON.
ATTRIBUTE = "okasa_plan"
_SVG_BLOCK = re.compile(
    r'<metadata id="okasa-plan">\s*<!\[CDATA\[(.*?)\]\]>\s*</metadata>\s*', re.S
)
_SVG_OPEN = re.compile(r"<svg\b[^>]*>")
_GRID = (".nc", ".nc4", ".netcdf", ".h5", ".hdf5")


# ------------------------------------------------------------------ attribute texts


def history(plan: PlanDocument) -> str:
    """One CF ``history`` line per step, in step order."""
    config = plan.config.path.rsplit("/", 1)[-1]
    head = f"{plan.run_time} okasa {plan.okasa_version}"
    lines = [f"{head}: plan of {config} ({plan.tool.name} {plan.tool.version}, {plan.mode})"]
    for step in plan.steps:
        key = f" [{step.config_keys[0]}]" if step.config_keys else ""
        lines.append(f"{head}: {step.number} {step.op} {step.formula}{key}")
    return "\n".join(lines)


#: The methods of Appendix E, Table E.1, of CF Conventions 1.13 (17 December 2025).
CF_METHODS = frozenset(
    {
        "point",
        "sum",
        "anomaly_wrt",
        "maximum",
        "maximum_absolute_value",
        "median",
        "mid_range",
        "minimum",
        "minimum_absolute_value",
        "mean",
        "mean_absolute_value",
        "mean_of_upper_decile",
        "mode",
        "range",
        "root_mean_square",
        "standard_deviation",
        "sum_of_squares",
        "variance",
    }
)


def _divides(step: Step) -> bool:
    """True when the weights of a contraction are normalized per destination: a weighted mean.

    The kind is read from the field the plan declares, ``needs_normalization``, which the plan
    writes first in the note of the step (``per-destination, intensive``). The formula is never
    read. A contraction with no declared normalization is not taken as a mean.
    """
    return (step.note or "").startswith("per-destination")


def _method(step: Step) -> str | None:
    """The CF method of a step, or None when the CF list has no word for it.

    The word follows the kind of the step, never a guess from ``linear``.
    A contraction that commutes without condition is a sum. A conditional contraction whose
    weights are normalized per destination is a weighted mean, and one with another declared
    normalization is a sum. A NaN-skipping sum is still the CF ``sum``. A ratio, a step whose
    commutation is unknown and a step that takes quantiles or another nonlinear statistic
    have no word in Table E.1, since section 7.3 selects the method from that list and section
    7.3.2 allows a comment only after a method. They are left out of ``cell_methods`` and stay
    in ``history``, in the plan and in the CF comment.

    A plan of format 1 or 2 has no ``commutes``. It keeps the older rule.
    """
    if step.commutes is None:
        if step.op == "contract":
            return "sum" if step.linear else "mean"
        if step.order_statistic or step.linear is False:
            return None
        return "mean"
    if step.order_statistic or step.commutes in ("no", "unknown"):
        return None
    if step.op == "contract":
        if step.note is None and step.commutes == "when":
            return None  # no declared kind: no word is guessed
        if step.commutes == "yes":
            return "sum"
        return "mean" if _divides(step) else "sum"
    return "mean"


def _introduced(step: Step) -> set[str]:
    return {t.dim for t in step.transform if t.kind == "introduce"}


def _mixed(plan: PlanDocument, dims: Sequence[str] | None) -> dict[str, str]:
    """Steps whose method is false for part of a variable, with the shared dimension.

    A variable that holds the rows of an order statistic and the rows of another statistic on
    one dimension, for example ``statistic``, cannot take the method of the other statistic:
    the word is false for the quantile rows. ``dims`` is None when the variable is unknown.
    """
    if dims is None:
        return {}
    shared = {d for s in plan.steps if s.order_statistic for d in _introduced(s)} & set(dims)
    out: dict[str, str] = {}
    for s in plan.steps:
        both = _introduced(s) & shared
        if both and not s.order_statistic and _method(s) is not None:
            out[s.id] = sorted(both)[0]
    return out


def cell_methods(plan: PlanDocument, dims: Sequence[str] | None = None) -> str:
    """CF ``cell_methods`` of the outputs: every contraction and reduction in step order.

    Every method is a word of CF Table E.1, see :data:`CF_METHODS`. A step that takes
    quantiles has no such word and is not listed. ``history`` names it.

    Parameters
    ----------
    dims
        The dimensions of one data variable. A step whose method is false for part of that
        variable is left out and named by :func:`cf_comment`: one variable that holds the
        mean and the quantile rows on a ``statistic`` dimension takes no mean over the
        sample. None lists every step, for a variable that is not known.
    """
    mixed = _mixed(plan, dims)
    parts = []
    for step in plan.steps:
        method = _method(step)
        if method is None or step.id in mixed:
            continue
        contracted = [t for t in step.transform if t.kind == "contract-into"]
        reduced = [t.dim for t in step.transform if t.kind == "reduce"]
        for t in contracted:
            parts.append(f"{t.dim}: {method} (comment: step {step.number}, into {t.into})")
        if reduced:
            names = ": ".join(reduced)
            parts.append(f"{names}: {method} (comment: step {step.number} {step.op})")
    return " ".join(parts)


def cf_comment(plan: PlanDocument, dims: Sequence[str] | None = None) -> str:
    """The CF ``comment`` of each data variable: what ``cell_methods`` leaves out.

    It names every step that has no CF method and either contracts or reduces or has a
    commutation that is unknown, which covers a step that states no change of dimensions.
    It names every step left out for this variable, given ``dims`` (see :func:`cell_methods`).
    It also holds the gaps of the plan. Empty when ``cell_methods`` states every step and the
    plan is complete.
    """
    from okasa.provenance.gaps import completeness, gap_lines

    left = [
        f"{s.number} {s.title}"
        for s in plan.steps
        if _method(s) is None
        and (
            s.commutes == "unknown"
            or any(t.kind in ("contract-into", "reduce") for t in s.transform)
        )
    ]
    parts = []
    if left:
        parts.append(
            "cell_methods leaves out steps with no CF method: " + ", ".join(left) + ". "
            "history names them."
        )
    mixed = _mixed(plan, dims)
    if mixed:
        named = [
            f"{s.number} {s.title} ({_method(s)} over "
            f"{', '.join(t.dim for t in s.transform if t.kind == 'reduce') or 'its inputs'})"
            for s in plan.steps
            if s.id in mixed
        ]
        parts.append(
            "cell_methods leaves out the sample reduction of this variable: it holds the rows of "
            f"more than one statistic on {', '.join(sorted(set(mixed.values())))}, and the "
            "method is false for the quantile rows. Left out: " + ", ".join(named) + "."
        )
    if plan.complete is False:
        parts.append(completeness(plan) + " " + " ".join(gap_lines(plan)))
    return " ".join(parts)


def _attributes(plan: PlanDocument, xml: str | None) -> dict[str, str]:
    attrs = {ATTRIBUTE: plan.to_json(indent=None), "history": history(plan)}
    if xml is not None:
        attrs["provenance"] = xml
    return attrs


def _joined_history(new: str, old: Any) -> str:
    """The new lines first, then the old ones. Old lines equal to a new line are dropped.

    Stamping an output again with the same plan, as ``okasa annotate`` does,
    then replaces the plan lines and does not repeat them.
    """
    old_text = old.decode() if isinstance(old, bytes) else str(old or "")
    fresh = set(new.splitlines())
    kept = [line for line in old_text.splitlines() if line not in fresh]
    return new + ("\n" + "\n".join(kept) if kept else "")


# ------------------------------------------------------------------ stamp


def stamp(
    target: Any,
    plan: PlanDocument,
    *,
    output: str | None = None,
    prov: bool | None = None,
    slurm: bool = True,
) -> Any:
    """Write the plan into an output and return the output.

    Parameters
    ----------
    target
        An xarray dataset, a pandas frame, or the path of a Zarr store, a NetCDF,
        Parquet, CSV or SVG file. A dataset and a frame are copied and returned.
        A path is changed in place and returned.
    plan
        The plan of the run that made the output.
    output
        Node id of the output in the plan, for the PROV record. By default the
        output whose file name matches, else the last output of the plan.
    prov
        Write the W3C PROV record beside a file. ``None`` writes it when the
        ``prov`` extra is installed, ``True`` requires it, ``False`` skips it.
    slurm
        Inside a Slurm job (``SLURM_JOB_ID`` set), add the run record of the
        environment to the annotations, unless the plan has a run record already. The plan that was
        passed is not changed. ``False`` turns it off.
    """
    plan = private_plan(plan, strict=False)
    if slurm:
        plan = _with_env_record(plan)
    if isinstance(target, (str, Path)):
        return _stamp_path(Path(target), plan, output, prov)
    kind = type(target).__module__.split(".")[0]
    if kind == "xarray":
        ds = target.copy()
        xml = _prov_text(plan, output or _match(plan, None), "xml", prov)
        attrs = _attributes(plan, xml)
        attrs["history"] = _joined_history(attrs["history"], ds.attrs.get("history"))
        ds.attrs.update(attrs)
        for name in ds.data_vars:
            dims = [str(d) for d in ds[name].dims]
            methods, comment = cell_methods(plan, dims), cf_comment(plan, dims)
            if methods:
                ds[name].attrs["cell_methods"] = methods
            if comment:
                ds[name].attrs["comment"] = comment
        return ds
    if kind == "pandas":
        frame = target.copy()
        frame.attrs[ATTRIBUTE] = plan.to_json(indent=None)
        return frame
    raise TypeError(
        f"cannot stamp a {type(target).__name__}. Stamp an xarray dataset, a pandas frame, "
        f"or the path of a Zarr, NetCDF, Parquet, CSV or SVG file"
    )


def _with_env_record(plan: PlanDocument) -> PlanDocument:
    from okasa.provenance.slurm import capture_env

    record = capture_env()
    if record is None or any(k.startswith("slurm.") for k in plan.annotations.run):
        return plan
    copy = plan.model_copy(update={"annotations": plan.annotations.model_copy(deep=True)})
    try:
        copy.annotate(None, record)
    except ValueError:  # the plan has no room left. A stamp must not fail for a note
        return plan
    return copy


def _stamp_path(path: Path, plan: PlanDocument, output: str | None, prov: bool | None) -> Path:
    if not path.exists():
        raise FileNotFoundError(f"cannot stamp {path}: it does not exist")
    output = output or _match(plan, path)
    suffix = path.suffix.lower()
    xml = _prov_text(plan, output, "xml", prov)
    if path.is_dir() and (
        suffix == ".zarr" or (path / "zarr.json").exists() or (path / ".zgroup").exists()
    ):
        _stamp_zarr(path, plan, xml)
    elif suffix in _GRID:
        _stamp_netcdf(path, plan, xml)
    elif suffix == ".parquet":
        _stamp_parquet(path, plan)
    elif suffix == ".svg":
        _stamp_svg(path, plan)
    else:
        sidecar = path.with_name(path.name + ".plan.json")
        sidecar.write_text(plan.to_json(), encoding="utf-8")
    if xml is not None:
        from okasa.provenance.prov import write_prov

        write_prov(plan, path, output)
    return path


def _match(plan: PlanDocument, path: Path | None) -> str | None:
    files = plan.output_files()
    if path is not None:
        for _step, out in files:
            if out.file and Path(out.file).name == path.name:
                return out.name
    if files:
        return files[-1][1].name
    last = [o for s in plan.steps if s.op != "load" for o in s.outputs]
    return last[-1].name if last else None


def _prov_text(plan: PlanDocument, output: str | None, fmt: str, prov: bool | None) -> str | None:
    if prov is False:
        return None
    try:
        record = plan.to_prov(output)
    except ImportError:
        if prov:
            raise
        return None
    return str(record.serialize(format=fmt))


def _data_variables_h5(handle: Any) -> list[str]:
    dims = set(handle.dimensions)
    coords: set[str] = set()
    for var in handle.variables.values():
        coords |= set(str(var.attrs.get("coordinates", "")).split())
    return [n for n in handle.variables if n not in dims and n not in coords]


def _stamp_netcdf(path: Path, plan: PlanDocument, xml: str | None) -> None:
    import h5netcdf

    with h5netcdf.File(path, "a") as handle:
        attrs = _attributes(plan, xml)
        attrs["history"] = _joined_history(attrs["history"], handle.attrs.get("history"))
        for key, value in attrs.items():
            handle.attrs[key] = value
        for name in _data_variables_h5(handle):
            dims = [str(d) for d in handle.variables[name].dimensions]
            methods, comment = cell_methods(plan, dims), cf_comment(plan, dims)
            if methods:
                handle.variables[name].attrs["cell_methods"] = methods
            if comment:
                handle.variables[name].attrs["comment"] = comment


def _stamp_zarr(path: Path, plan: PlanDocument, xml: str | None) -> None:
    import xarray as xr
    import zarr

    with xr.open_zarr(path) as ds:
        names = list(ds.data_vars)
        dims_of = {str(n): [str(d) for d in ds[n].dims] for n in names}
    import warnings

    group = zarr.open_group(str(path), mode="r+")
    attrs = _attributes(plan, xml)
    attrs["history"] = _joined_history(attrs["history"], group.attrs.get("history"))
    group.attrs.update(attrs)
    for name in names:
        methods, comment = (
            cell_methods(plan, dims_of[str(name)]),
            cf_comment(plan, dims_of[str(name)]),
        )
        if methods:
            group[name].attrs["cell_methods"] = methods
        if comment:
            group[name].attrs["comment"] = comment
    with warnings.catch_warnings():  # zarr 3 warns that consolidated metadata is not in its spec
        warnings.simplefilter("ignore")
        zarr.consolidate_metadata(str(path))


def _stamp_parquet(path: Path, plan: PlanDocument) -> None:
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    metadata = dict(table.schema.metadata or {})
    metadata[ATTRIBUTE.encode()] = plan.to_json(indent=None).encode("utf-8")
    table = table.replace_schema_metadata(metadata)
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".parquet")
    os.close(handle)
    try:
        pq.write_table(table, temp)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def _stamp_svg(path: Path, plan: PlanDocument) -> None:
    text = path.read_text(encoding="utf-8")
    text = _SVG_BLOCK.sub("", text)
    body = plan.to_json(indent=None).replace("]]>", "]]]]><![CDATA[>")
    block = f'<metadata id="okasa-plan"><![CDATA[{body}]]></metadata>'
    match = _SVG_OPEN.search(text)
    if match is None:
        raise ValueError(f"{path} has no <svg> element")
    text = text[: match.end()] + "\n" + block + text[match.end() :]
    path.write_text(text, encoding="utf-8")


# ------------------------------------------------------------------ read back


def _parse(text: str | bytes | None) -> PlanDocument | None:
    if not text:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not _plan_like(data):
        return None
    try:
        return PlanDocument.model_validate(data)
    except ValueError as error:
        refused = _refusal(error)
        if refused is None:
            raise
        raise _Refused(refused) from None


class _Refused(ValueError):
    """A plan of another format or version. It is reported, never read as no plan."""


def private_plan(
    plan: PlanDocument, base: str | Path | None = None, *, strict: bool = True
) -> PlanDocument:
    """The plan with every absolute path made private.

    A plan made by this version holds none, so the plan itself comes back. A plan from
    an older version, or one edited by hand, may hold them. A copy is returned then.

    Parameters
    ----------
    base
        The folder whose site file allows a path to show. The current folder by default.
    strict
        True lets a path show only when a site file declares its root. False lets any
        path show except a home path and a ``home_dirs`` path, as a stamp does, since a
        stamp must keep the plan that it was given.
    """
    data = json.loads(plan.to_json())
    sites = sites_in_force(base) if strict else EVERYWHERE
    with use_sites(sites):
        if not absolute_paths(data, sites):
            return plan
        return PlanDocument.model_validate(scrub(data, None if base is None else Path(base), sites))


def find_plan(target: Any) -> PlanDocument | None:
    """The plan embedded in an output, a sidecar or a ``plan.json``, or None.

    Raises ``ValueError`` for a plan of another format or another version of this tool.
    """
    return _find_plan(target)


def _find_plan(target: Any) -> PlanDocument | None:
    if not isinstance(target, (str, Path)):
        attrs = getattr(target, "attrs", None) or {}
        return _parse(attrs.get(ATTRIBUTE))
    path = Path(target)
    if not path.exists():
        return None
    sidecar = path.with_name(path.name + ".plan.json")
    if sidecar.exists():
        return _parse(sidecar.read_bytes())
    suffix = path.suffix.lower()
    try:
        if path.is_dir():
            import zarr

            return _parse(zarr.open_group(str(path), mode="r").attrs.get(ATTRIBUTE))
        if suffix in _GRID:
            import h5netcdf

            with h5netcdf.File(path, "r") as handle:
                return _parse(handle.attrs.get(ATTRIBUTE))
        if suffix == ".parquet":
            import pyarrow.parquet as pq

            meta = pq.read_schema(path).metadata or {}
            return _parse(meta.get(ATTRIBUTE.encode()))
        if suffix == ".svg":
            match = _SVG_BLOCK.search(path.read_text(encoding="utf-8"))
            body = match.group(1).replace("]]]]><![CDATA[>", "]]>") if match else None
            return _parse(body)
        if suffix == ".json":
            return _parse(path.read_bytes())
    except _Refused:
        raise
    except (OSError, ImportError, ValueError):
        return None
    return None


def load_plan(target: Any) -> PlanDocument:
    """The plan embedded in an output.

    Raises ``ValueError`` when there is none, or when the plan is of another format.
    """
    found = find_plan(target)
    if found is None:
        raise ValueError(
            f"{target} holds no okasa plan. Stamp it with okasa.provenance.stamp, or pass "
            f"a plan.json. {RESTAMP}"
        )
    return found
