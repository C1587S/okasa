"""The methods paragraph: prose, and every clause comes from the plan."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from okasa.cli import main
from okasa.provenance import PlanDocument, methods_paragraph, plan

from .conftest import CIL, ROOT

ADAPTERS = ROOT / "tests" / "fixtures" / "adapters"
CIL_RUN = ADAPTERS / "cil_regionalization" / "plan.run.synthetic.json"
CIL_INSPECT = ADAPTERS / "cil_regionalization" / "plan.inspect.synthetic.json"
DSCIM_INSPECT = ADAPTERS / "dscim" / "plan.inspect.synthetic.json"
HASH = re.compile(r"\b[0-9a-f]{64}\b")
KEY = re.compile(r"[a-z_]+(?:\.[a-z_]+)+ = ")  # a config key with its value


def _plan(path: Path) -> PlanDocument:
    return PlanDocument.from_json(path.read_text(encoding="utf-8"))


def test_the_paragraph_is_prose_with_every_part_the_plan_holds() -> None:
    document = _plan(CIL_INSPECT)
    text = methods_paragraph(document)
    assert "\n" not in text
    assert text.startswith("This paragraph describes a run of cil_regionalization (")
    assert f"({document.tool.version}) as the config file config.synthetic.toml states it." in text
    assert f"okasa {document.okasa_version} wrote it in inspect mode" in text
    assert "The run reads the Monte Carlo tree leaves (synthetic_damages-levels.nc4)" in text
    # similar inputs share a clause, with sizes in words and the size-one dimensions together
    assert "each with 24,378 impact regions, 80 years" in text
    assert "for one emissions scenario and socioeconomic scenario" in text
    assert "which link the 24,378 impact regions to the 222 target regions" in text
    # operations in order, as verbs with their formulas in brackets
    order = [
        text.index(t)
        for t in (
            "subtracts siblings (X = V − V^hist)",
            "sums the values of the impact regions of each of the 222 target regions",
            "averages the years of each of the 3 time windows",
            "takes the mean (",
            "the quantiles 0.05, 0.17, 0.5, 0.83 and 0.95 (",
        )
    ]
    assert order == sorted(order)
    assert "weighted by W under the rule per-source, extensive (Y = Σr X W)" in text
    assert (
        "across the 2 batches of Monte Carlo draws and the 2 climate models, weighted by ω" in text
    )
    # steps that change no value share one closing sentence
    assert "After it stacks the statistic rows" in text and "The run also" not in text
    # the order: quantiles and the share come after the sums and commute with none
    assert "are taken after the weighted sum and the window means and commute with neither" in text
    # a conditional step: one sentence for each unsettled condition, from the vocabulary
    assert "only if the inputs they sum have values in the same cells" in text
    assert "The mean gives the same values before or after a weighted sum" in text
    assert "only if every target pools the same members. The plan does not settle it" in text
    assert "The operation “" not in text  # no frame repeated for each step


def test_no_label_key_or_full_hash_in_the_plain_text() -> None:
    document = _plan(CIL_INSPECT)
    text = methods_paragraph(document)
    assert not re.search(r"\bStep \d", text) and not re.search(r"\d\.\d \(", text)
    assert not KEY.search(text)
    assert not HASH.search(text)
    assert f"first 12 characters of its SHA-256 hash, {document.config.sha256[:12]}." in text
    assert "hierid" not in text  # a dimension is named in words: impact region


def test_formulas_are_copied_whole() -> None:
    text = methods_paragraph(_plan(CIL_INSPECT))
    assert "(M = mean[t ∈ w](Y))" in text
    assert "meant" not in text and "mean[t" in text
    assert "(Y = Σr X W)" in text and "(X = V − V^hist)" in text
    assert text.count("M = mean[t ∈ w](Y)") == 1  # once, after the clause it supports


def test_verbose_adds_the_config_keys_and_the_full_hash() -> None:
    document = _plan(CIL_INSPECT)
    plain, verbose = methods_paragraph(document), methods_paragraph(document, verbose=True)
    assert verbose.startswith(plain.split(" The config file is identified")[0])
    assert "the config settings" not in plain.lower()
    assert f"SHA-256 hash {document.config.sha256}." in verbose
    assert "stats.quantiles = [0.05, 0.17, 0.5, 0.83, 0.95]" in verbose
    assert "stats.quantile_method = inverted_cdf" in verbose
    assert "weights.weight = pop" in verbose and "data.kind = extensive" in verbose
    assert KEY.search(verbose) and not KEY.search(plain)


@pytest.mark.parametrize("path", [CIL_RUN, CIL_INSPECT, DSCIM_INSPECT])
@pytest.mark.parametrize("verbose", [False, True])
def test_every_number_and_file_name_is_in_the_plan(path: Path, verbose: bool) -> None:
    """No claim the plan does not hold: each number, hash and file name comes from its JSON."""
    document = _plan(path)
    plain = document.to_json()
    text = methods_paragraph(document, verbose=verbose)
    for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        digits = number.rstrip(",").replace(",", "")
        assert digits in plain, (number, path.name)
    for name in re.findall(r"[\w.-]+\.(?:nc4?|zarr|csv|tsv|parquet|ya?ml|toml)\b", text):
        assert name in plain, name


@pytest.mark.parametrize("name", ["default.manifest.json", "stage_reduce.manifest.json"])
def test_every_number_of_a_document_paragraph_is_in_the_plan(name: str) -> None:
    """The coverage sentences read the plan: each of their numbers is in its JSON."""
    from okasa.adapters.cil_documents import document_plan

    folder = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
    document = document_plan(folder / name, run_time="2026-01-01T00:00:00Z")
    text = methods_paragraph(document)
    start = text.index("Coverage was measured")
    plain = document.to_json()
    for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text[start:]):
        assert number.rstrip(",").replace(",", "") in plain, number


def test_a_concept_plan_prints_no_size() -> None:
    text = methods_paragraph(plan(CIL, adapter="cil_regionalization"))
    assert "concept mode" in text and "states no sizes" in text
    assert "24,378" not in text and "impact region," in text


def test_without_weights_or_statistics_those_sentences_are_not_written() -> None:
    text = methods_paragraph(_plan(DSCIM_INSPECT))
    assert "weighted by" not in text and "quantiles" not in text
    assert "The call arguments are in the file run.synthetic.call.yaml." in text
    assert "introduces discount type with 1 value" in text  # not "1 values"
    assert "keeps 82 values of year" in text and "keeps 80 values of year" in text
    assert "The plan states every step the run takes." in text


def test_inputs_that_disagree_say_nothing_of_a_resize() -> None:
    text = methods_paragraph(_plan(DSCIM_INSPECT))
    assert "changes the length of year" not in text.split("fit the damage function")[1][:300]


def _document(name: str) -> PlanDocument:
    from okasa.adapters.cil_documents import document_plan

    folder = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
    return document_plan(folder / name, run_time="2026-01-01T00:00:00Z")


def _five() -> dict[str, PlanDocument]:
    return {
        "inspect": _plan(ADAPTERS / "cil_regionalization" / "plan.inspect.synthetic.json"),
        "dscim": _plan(DSCIM_INSPECT),
        "windows2": plan(
            ADAPTERS / "cil_regionalization" / "config.windows2.synthetic.toml",
            adapter="cil_regionalization",
        ),
        "manifest": _document("default.manifest.json"),
        "dryrun": _document("default.dryrun.json"),
    }


@pytest.mark.parametrize("which", ["inspect", "dscim", "windows2", "manifest", "dryrun"])
def test_no_step_is_left_out_in_silence(which: str) -> None:
    """Each step shows by its formula, its quoted title or its title as a verb, or its meaning."""
    from okasa.provenance.methods import _label

    document = _five()[which]
    text = methods_paragraph(document)
    for step in document.steps:
        if step.op == "load" or step.group_title == "Before the tool":
            continue
        title = _label(step)
        words = title.split(" ", 1)
        verbed = len(words) > 1 and words[1] in text
        meant = bool(step.meaning) and step.meaning.rstrip(".")[1:] in text
        assert (step.formula and step.formula in text) or f"“{title}”" in text or verbed or meant, (
            which,
            step.id,
        )


@pytest.mark.parametrize("which", ["inspect", "dscim", "windows2", "dryrun"])
def test_a_config_or_planned_plan_does_not_say_the_run_happened(which: str) -> None:
    text = methods_paragraph(_five()[which])
    forbidden = r"\b(was run|were run|ran|was measured|were measured|were left out|was left out)\b"
    assert not re.search(forbidden, text), re.search(forbidden, text)


@pytest.mark.parametrize("which", ["inspect", "dscim", "windows2", "manifest", "dryrun"])
def test_no_step_number_and_no_config_key_in_the_plain_text(which: str) -> None:
    text = methods_paragraph(_five()[which])
    assert not re.search(r"\b[Ss]tep \d", text) and not KEY.search(text)
    assert not re.search(r"\bwith \d\.\d\b", text)
    assert not HASH.search(text) and "/Users/" not in text


def test_the_verbs_come_from_the_kind_and_the_properties_of_the_steps() -> None:
    text = methods_paragraph(_five()["inspect"])
    assert "sums the values of the impact regions of each of the 222 target regions" in text
    assert "averages the years of each of the 3 time windows" in text
    assert (
        "takes the mean (z[mean] = M̄^ω[b,g]) and the quantiles 0.05, 0.17, 0.5, 0.83 and 0.95"
        in text
    )
    assert "across the 2 batches of Monte Carlo draws and the 2 climate models" in text
    assert "The plan is not complete, so this description may leave out" in text
    assert "give the same values in either order only if the inputs they sum" in text


def test_a_document_paragraph_states_only_the_pairs_the_document_states() -> None:
    text = methods_paragraph(_five()["manifest"])
    assert "as the manifest default.manifest.json states it" in text
    assert "The quantiles keep their order after" in text and "as the document states" in text
    assert "“A quantile is not linear in the pooled draws" in text
    assert "The document states no order for any other pair of steps." in text
    assert "settle" not in text and "only if" not in text
    assert "Coverage was measured per target" in text


def test_the_cli_reads_a_config_a_plan_and_an_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["methods", str(CIL)]) == 0
    from_config = capsys.readouterr().out
    assert from_config.startswith("This paragraph describes a run of cil_regionalization")
    assert from_config.count("\n") == 1
    assert main(["methods", str(CIL_RUN)]) == 0
    assert capsys.readouterr().out == methods_paragraph(_plan(CIL_RUN)) + "\n"
    data = tmp_path / "out.csv"
    data.write_text("a,b\n1,2\n", encoding="utf-8")
    _plan(CIL_RUN).stamp(data)
    assert main(["methods", str(data)]) == 0
    assert capsys.readouterr().out == methods_paragraph(_plan(CIL_RUN)) + "\n"
    assert main(["methods", str(CIL_RUN), "--verbose"]) == 0
    assert capsys.readouterr().out == methods_paragraph(_plan(CIL_RUN), verbose=True) + "\n"
    target = tmp_path / "methods.txt"
    assert main(["methods", str(CIL_RUN), "-o", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == methods_paragraph(_plan(CIL_RUN)) + "\n"


def test_a_file_with_no_plan_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "plain.csv"
    other.write_text("a\n1\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="holds no okasa plan"):
        main(["methods", str(other)])


@pytest.mark.parametrize("which", ["inspect", "dscim", "windows2", "manifest", "dryrun"])
def test_a_step_that_does_not_commute_is_never_said_to_commute(which: str) -> None:
    """A positive verdict is for `yes`, a conditional one for `when`. A `no` keeps its negation."""
    from okasa.provenance.methods import _label

    document = _five()[which]
    text = methods_paragraph(document)
    assert "commutes with it" not in text and "commutes with them" not in text
    negation = re.compile(
        r"(does not commute|do not commute|commute with neither|commute with none)"
    )
    for sentence in re.split(r"(?<=\.) ", text):
        if "taken before" in sentence or "taken after" in sentence:
            assert negation.search(sentence), sentence
    for step in document.steps:
        if step.commutes == "no" and step.op != "load" and document.document is None:
            assert (
                any(
                    negation.search(x) and _label(step).split(" (")[0] in x
                    for x in re.split(r"(?<=\.) ", text)
                )
                or step.order_statistic
                or step.op in ("statistic", "reduce")
            ), step.id


def test_the_folded_steps_come_before_the_step_they_precede() -> None:
    text = methods_paragraph(_five()["manifest"])
    assert text.index("After it reads a leaf") < text.index("it subtracts the sibling")
    assert text.index("It also summarises") > text.index("it sets on each statistics row")
    assert text.count("Finally") == 1
    assert "weight basis, for the manifest, orders" not in text
    assert "whose number the plan does not hold" in methods_paragraph(_five()["dscim"])
    assert "The meaning of economic model (iam) is okasa's reading" in methods_paragraph(
        _five()["inspect"]
    )


def test_a_step_that_takes_a_share_does_not_reduce_the_members() -> None:
    text = methods_paragraph(_five()["inspect"])
    assert "it takes the smallest share over the members behind each statistic" in text
    assert "reduces the 3 climate models" not in text


def test_the_dscim_cases_say_that_the_plan_does_not_name_the_chosen_one() -> None:
    text = methods_paragraph(_five()["dscim"])
    assert "and the plan does not say which case this run takes" in text
