"""W3C PROV records: one per output file, readable by the prov package as ESMValTool reads them."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import PlanDocument, plan
from okasa.provenance.prov import NAMESPACES, prov_records, to_prov
from tests.unit.provenance.conftest import CIL, DSCIM, RUN_TIME

pm = pytest.importorskip("prov.model")


@pytest.fixture(scope="module")
def document(cil_demo: Path) -> PlanDocument:
    return plan(
        cil_demo / "config.synthetic.toml",
        adapter="cil_regionalization",
        inspect=True,
        run_time=RUN_TIME,
    )


def _records(doc: object, kind: type) -> list:
    return list(doc.get_records(kind))  # type: ignore[attr-defined]


def test_steps_are_activities_arrays_and_files_are_entities(document: PlanDocument) -> None:
    record = to_prov(document, "out")
    activities = {str(a.identifier) for a in _records(record, pm.ProvActivity)}
    assert activities == {f"step:{s.id}" for s in document.steps}
    entities = {str(e.identifier) for e in _records(record, pm.ProvEntity)}
    assert "array:out" in entities and "array:leaves" in entities
    assert any(
        e.startswith("file:") and e.endswith("synthetic_extensive_rcp85.parquet") for e in entities
    )
    agents = {str(a.identifier) for a in _records(record, pm.ProvAgent)}
    assert agents == {
        "software:cil_regionalization@70c4ab5",
        f"software:okasa@{document.okasa_version}",
    }


def test_transforms_are_okasa_attributes(document: PlanDocument) -> None:
    record = to_prov(document, "out")
    apply = next(a for a in _records(record, pm.ProvActivity) if str(a.identifier) == "step:apply")
    attrs = {str(k): v for k, v in apply.attributes}
    assert attrs["okasa:contract_into"] == "hierid->target"
    assert attrs["okasa:op"] == "contract" and attrs["okasa:commutes"] == "when"
    stats = next(
        a for a in _records(record, pm.ProvActivity) if str(a.identifier) == "step:quantiles"
    )
    attrs = {str(k): v for k, v in stats.attributes}
    assert attrs["okasa:reduce"] == "batch gcm" and attrs["okasa:introduce"] == "statistic=5"
    assert record.get_registered_namespaces()  # the okasa namespaces are declared
    uris = {ns.prefix: ns.uri for ns in record.get_registered_namespaces()}
    assert uris["okasa"] == NAMESPACES["okasa"]


def test_a_record_holds_only_what_its_output_derives_from(document: PlanDocument) -> None:
    record = to_prov(document, "leaves")
    activities = {str(a.identifier) for a in _records(record, pm.ProvActivity)}
    assert "step:quantiles" not in activities and "step:apply" in activities
    with pytest.raises(KeyError):
        to_prov(document, "nowhere")


def test_one_record_per_output_file_in_both_formats(document: PlanDocument, tmp_path: Path) -> None:
    written = prov_records(document, tmp_path)
    assert sorted(p.name for p in written) == [
        "synthetic_extensive_rcp85_provenance.json",
        "synthetic_extensive_rcp85_provenance.xml",
    ]
    from_xml = pm.ProvDocument.deserialize(source=str(written[0]), format="xml")
    from_json = pm.ProvDocument.deserialize(source=str(written[1]), format="json")
    assert from_xml == from_json == to_prov(document, "out")


def test_dscim_records_name_files_without_folders(tmp_path: Path) -> None:
    document = plan(DSCIM, adapter="dscim", run_time=RUN_TIME)
    written = prov_records(document, tmp_path)
    assert written, "a plan whose outputs name no folder still gets a record"
    assert all(p.parent == tmp_path for p in written)


def test_concept_plan_of_cil() -> None:
    document = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    record = to_prov(document)
    assert len(_records(record, pm.ProvActivity)) == len(document.steps)
