"""A plan as an RO-Crate: the metadata file of a research object (RO-Crate 1.3).

The crate holds what the plan holds and nothing more. The files the steps read and
write are data entities with their SHA-256. The tool and okasa are software. Each
step is a ``CreateAction`` with its inputs, its results and, when an annotation
records them, its start and end times. Arrays that live in memory are local
entities, whose ``@id`` starts with ``#``, so they are not data entities.

Paths are the ones of the plan: relative to the config folder, never absolute. The
crate root is that folder. Write ``ro-crate-metadata.json`` there, or copy the files
to the same paths below another folder.

The specification is https://www.researchobject.org/ro-crate/specification/1.3/.
"""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from okasa.provenance.files import absolute_paths
from okasa.provenance.model import Output, PlanDocument, Step, producer_text
from okasa.provenance.prov import _times
from okasa.provenance.text import step_condition_note, step_extra_words

__all__ = ["CONTEXT", "SPEC", "rocrate_metadata", "write_rocrate"]

#: The versioned permalink of the specification the document conforms to.
SPEC = "https://w3id.org/ro/crate/1.3"
#: The JSON-LD context, by reference, as the specification requires.
CONTEXT = "https://w3id.org/ro/crate/1.3/context"
#: Media types of file suffixes. Only the ones that IANA registers for the plain format.
_FORMATS = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
}
#: Folder-like stores. They are Dataset data entities, with a trailing slash.
_FOLDERS = (".zarr",)
_STATUS = {
    "COMPLETED": "CompletedActionStatus",
    "RUNNING": "ActiveActionStatus",
    "PENDING": "ActiveActionStatus",
    "FAILED": "FailedActionStatus",
    "TIMEOUT": "FailedActionStatus",
    "OUT_OF_MEMORY": "FailedActionStatus",
    "NODE_FAIL": "FailedActionStatus",
}


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "x"


def _ref(entity_id: str) -> dict[str, str]:
    return {"@id": entity_id}


def _refs(ids: list[str]) -> Any:
    """One reference as an object, more as a list. The context allows both."""
    return _ref(ids[0]) if len(ids) == 1 else [_ref(i) for i in ids]


def _folder(path: str) -> bool:
    return path.lower().endswith(_FOLDERS)


def _file_id(path: str) -> str:
    """The ``@id`` of a data entity: a relative URI reference with ``/`` and escaped characters."""
    text = quote(PurePosixPath(path).as_posix(), safe="/")
    return text + "/" if _folder(path) and not text.endswith("/") else text


def _file_entity(path: str, sha256: str | None, description: str) -> dict[str, Any]:
    folder = _folder(path)
    entity: dict[str, Any] = {
        "@id": _file_id(path),
        "@type": "Dataset" if folder else "File",
        "name": PurePosixPath(path).name,
        "description": description,
    }
    media = _FORMATS.get(PurePosixPath(path).suffix.lower())
    if media and not folder:
        entity["encodingFormat"] = media
    if sha256 and not folder:  # a folder has no single hash
        entity["sha256"] = sha256
    return entity


def _beside(config: str, other: str) -> str | None:
    """The path of a file below the folder of the config, or None when it lies elsewhere."""
    rel = posixpath.relpath(
        PurePosixPath(other).as_posix(), PurePosixPath(config).parent.as_posix()
    )
    return None if rel == ".." or rel.startswith("../") else rel


def _array_text(out: Output) -> str:
    dims = ", ".join(f"{d.name} {d.size}" if d.size is not None else d.name for d in out.dims)
    parts = [f"Array {out.name}."]
    if dims:
        parts.append(f"Dimensions: {dims}.")
    if out.dtype:
        parts.append(f"Type: {out.dtype}.")
    return " ".join(parts)


def _status(record: dict[str, Any]) -> str | None:
    state = record.get("slurm.state")
    if not isinstance(state, str):
        return None
    word = _STATUS.get(state.split()[0].upper()) if state.strip() else None
    return f"http://schema.org/{word}" if word else None


def rocrate_metadata(plan: PlanDocument) -> dict[str, Any]:
    """The RO-Crate Metadata Document of a plan, as a flattened and compacted JSON-LD dict."""
    tool_id = f"#tool-{_slug(plan.tool.name)}"
    okasa_id = "#okasa"
    tool: dict[str, Any] = {
        "@id": tool_id,
        "@type": "SoftwareApplication",
        "name": plan.tool.name,
        "description": f"The tool whose run the plan describes. Follows {plan.tool.follows}. "
        f"Read by the okasa adapter {plan.tool.adapter}.",
    }
    if plan.tool.version and plan.tool.version != "?":
        tool["softwareVersion"] = plan.tool.version
    okasa = {
        "@id": okasa_id,
        "@type": "SoftwareApplication",
        "name": "okasa",
        "softwareVersion": plan.okasa_version,
        "description": f"Made the plan, in {plan.mode} mode.",
    }

    # The crate root is the config folder, so the config sits in it by name. The plan writes
    # the config and call paths relative to the working folder, and the other files relative to
    # the config folder.
    files: dict[str, dict[str, Any]] = {}
    config = _file_entity(
        PurePosixPath(plan.config.path).name,
        plan.config.sha256,
        "The config the plan was made from.",
    )
    files[config["@id"]] = config
    local: list[dict[str, Any]] = []
    if plan.call is not None:
        beside = _beside(plan.config.path, plan.call.path)
        if beside is not None:
            call = _file_entity(beside, plan.call.sha256, "The call arguments of the run.")
            files.setdefault(call["@id"], call)
        else:  # outside the config folder: a local entity, so no path is claimed
            call = _file_entity(
                PurePosixPath(plan.call.path).name,
                plan.call.sha256,
                "The call arguments of the run. The file lies outside the config folder.",
            )
            call["@id"] = "#call-file"
            local.append(call)

    arrays: dict[str, dict[str, Any]] = {}
    for step in plan.steps:
        for out in step.outputs:
            arrays.setdefault(
                out.name,
                {
                    "@id": f"#array-{_slug(out.name)}",
                    "@type": "Dataset",
                    "name": out.symbol or out.name,
                    "description": _array_text(out),
                },
            )
            if out.file:
                word = "Read" if step.op == "load" else "Written"
                entity = _file_entity(out.file, out.sha256, f"{word} by step {step.number}.")
                files.setdefault(entity["@id"], entity)

    actions = [_action(plan, step, tool_id, arrays) for step in plan.steps]
    from okasa.provenance.gaps import completeness, gap_lines

    state = "" if plan.complete is None else " " + completeness(plan)
    if plan.gaps:
        state += " Gaps: " + " ".join(line.rstrip(".") + "." for line in gap_lines(plan))

    root: dict[str, Any] = {
        "@id": "./",
        "@type": "Dataset",
        "name": f"Plan of {plan.tool.name}, from {PurePosixPath(plan.config.path).name}",
        "description": f"An okasa plan of one run of {plan.tool.name}, in {plan.mode} mode, "
        f"with {len(plan.steps)} steps. Paths are relative to the config folder.{state}",
        "datePublished": plan.run_time[:10],
        "license": "The plan states no license.",
        "hasPart": [_ref(i) for i in files],
        "mentions": [
            _ref(tool_id),
            _ref(okasa_id),
            *(_ref(e["@id"]) for e in local),
            *(_ref(a["@id"]) for a in actions),
        ],
    }
    descriptor = {
        "@id": "ro-crate-metadata.json",
        "@type": "CreativeWork",
        "about": _ref("./"),
        "conformsTo": _ref(SPEC),
    }
    graph = [descriptor, root, *files.values(), *local, tool, okasa, *actions, *arrays.values()]
    document = {"@context": CONTEXT, "@graph": graph}
    leaked = absolute_paths(document)
    if leaked:
        raise ValueError(f"the crate would hold a private absolute path: {leaked[0]}")
    return document


def _action(
    plan: PlanDocument, step: Step, tool_id: str, arrays: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    objects: list[str] = []
    results: list[str] = []
    for name in step.inputs:
        if name in arrays:
            objects.append(arrays[name]["@id"])
    for out in step.outputs:
        if out.file and step.op == "load":
            objects.append(_file_id(out.file))
        results.append(arrays[out.name]["@id"])
        if out.file and step.op != "load":
            results.append(_file_id(out.file))
    description = step.formula or step.title
    said = [*step_extra_words(plan)(step), *filter(None, [step_condition_note(plan)(step)])]
    if said:
        description += f" Change: {' and '.join(said)}."
    for producer in step.produced_by:
        made = producer_text(producer)
        description += f" {made[0].upper()}{made[1:]}."
    action: dict[str, Any] = {
        "@id": f"#step-{_slug(step.number)}",
        "@type": "CreateAction",
        "name": f"{step.number} {step.title}",
        "description": description,
        "instrument": _ref(tool_id),
    }
    if objects:
        action["object"] = _refs(list(dict.fromkeys(objects)))
    if results:
        action["result"] = _refs(list(dict.fromkeys(results)))
    record = plan.annotations.steps.get(step.id, {})
    started, ended = _times(record)
    if started is not None:
        action["startTime"] = started.isoformat()
    if ended is not None:
        action["endTime"] = ended.isoformat()
    status = _status(record)
    if status is not None:
        action["actionStatus"] = _ref(status)
    return action


def write_rocrate(plan: PlanDocument, folder: str | Path) -> Path:
    """Write ``ro-crate-metadata.json`` into a folder and return its path."""
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    path = target / "ro-crate-metadata.json"
    text = json.dumps(rocrate_metadata(plan), indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return path
