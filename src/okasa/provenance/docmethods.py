"""The methods paragraph of a plan read from a document of the library.

It says what the document states and nothing else. An op with no notation is named by its
registry sentence. Every order constraint of the document gets a sentence that quotes its reason.
A pair with no constraint is not stated. okasa adds no order and no verdict of its own.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from okasa.provenance.model import PlanDocument, Step

__all__ = ["document_paragraph"]

#: Characters of the config hash in the plain text.
SHORT_HASH = 12


def _quote(step: Step) -> str:
    from okasa.provenance.methods import _label

    return f"“{_label(step)}”"


def _join(items: list[str]) -> str:
    from okasa.provenance.methods import _join as join

    return join(items)


def guard_sentences(plan: PlanDocument) -> list[str]:
    """One sentence per op of the checks, after the chain that computes the numbers.

    A check refuses data and changes no value, so it is not a step of the chain. The sentence
    names the steps the check reads. Two checks of one op give one sentence.
    """
    made = {o.name: s for s in plan.steps for o in s.outputs}
    found: dict[str, tuple[Step, list[Step]]] = {}
    for step in plan.steps:
        if step.op != "check":
            continue
        reads = [made[i] for i in step.inputs if i in made and made[i].op != "check"]
        known = found.setdefault(step.title, (step, []))[1]
        known += [s for s in reads if s not in known]
    out = []
    for step, reads in found.values():
        meaning = step.meaning or ""
        said = f" {meaning[:1].lower()}{meaning[1:]}".rstrip(".") if meaning else " refuses data"
        after = f"After {_join([_quote(s) for s in reads])}, t" if reads else "T"
        out.append(f"{after}he check {_quote(step)}{said}.")
    return out


def _order(plan: PlanDocument) -> list[str]:
    """One sentence per later step and reason of the order constraints, then one on the rest.

    Constraints with one later step and one reason share a sentence. The reason is the
    document's, quoted as written."""
    from okasa.provenance.methods import _cap, _Ctx, _noun_list, _nouns, _Words

    by_id = {s.id: s for s in plan.steps}
    pairs = [p for p in plan.order_constraints if p.before in by_id and p.after in by_id]
    if not pairs:
        return []
    ctx = _Ctx(plan, _Words(plan))
    earlier: dict[tuple[str, str], list[str]] = {}
    for pair in pairs:
        earlier.setdefault((pair.after, pair.reason), []).append(pair.before)
    grouped: dict[tuple[tuple[str, ...], str], list[Step]] = {}
    for (after, reason), names in earlier.items():
        grouped.setdefault((tuple(names), reason), []).append(by_id[after])
    sentences = []
    for (befores, reason), laters in grouped.items():
        subjects = _nouns(laters, ctx)
        plural = len(subjects) > 1 or subjects[0].plural
        verb = "keep their" if plural else "keeps its"
        quoted = reason.strip().rstrip(".")
        others = _noun_list(_nouns([by_id[b] for b in befores], ctx))
        sentences.append(
            f"{_cap(_noun_list(subjects))} {verb} order after {others}, "
            f"as the document states: “{quoted}.”"
        )
    sentences.append("The document states no order for any other pair of steps.")
    return sentences


def _coverage(plan: PlanDocument) -> str | None:
    from okasa.provenance.coverage import methods_sentences

    return methods_sentences(plan, _quote)


def document_paragraph(plan: PlanDocument, *, verbose: bool = False) -> str:
    """One paragraph for a methods section, from a plan read from a document."""
    from okasa.provenance.methods import (
        _config_values,
        _Ctx,
        _flow,
        _gaps,
        _inputs,
        _opening,
        _producers,
        _results,
        _settings,
        _Words,
    )

    doc = plan.document
    unread = doc is None or not plan.steps
    ctx = _Ctx(plan, _Words(plan))
    parts = [
        _opening(plan) if not unread else None,
        _inputs(plan, ctx),
        _producers(plan, ctx),
        " ".join([*_flow(plan, ctx), *guard_sentences(plan)]),
        _gaps(plan),
        _coverage(plan),
        " ".join(_order(plan)),
        _results(plan),
        _settings(plan, _config_values(plan)) if verbose else None,
    ]
    text = [p for p in parts if p]
    named = PurePosixPath(plan.config.path).name
    if unread:
        text.append(
            f"The document {PurePosixPath(doc.path).name if doc else named} is identified by the "
            f"first {SHORT_HASH} characters of its SHA-256 hash, {plan.config.sha256[:SHORT_HASH]}."
        )
    elif verbose:
        text.append(
            f"The document names the config file {named}, with the SHA-256 hash "
            f"{plan.config.sha256}."
        )
    else:
        text.append(
            f"The document names the config file {named}, identified by the first {SHORT_HASH} "
            f"characters of its SHA-256 hash, {plan.config.sha256[:SHORT_HASH]}."
        )
    return " ".join(text)
