"""A judgement's provenance entity id is a hash of its ledger row. A row written before 1.0 keeps
the id 0.18 gave it, so an index built then still verifies (final review I-6)."""

import json

from mlverify.provenance.graph import ProvenanceGraph, _scan_measurements

ROW_0_18 = {
    "prereg_id": "p1",
    "ts": "2026-11-01T00:00:00.000Z",
    "baseline_run": "base",
    "candidate_run": "cand",
    "metric": "coco_map",
    "metric_version": "1",
    "params": {},
    "higher_is_better": True,
    "per_subset": {
        "valA": {"baseline": 0.5, "candidate": 0.6, "delta": 0.1, "se": 0.01, "t": 10.0, "n": 20}
    },
    "bases_positive": 1,
    "sigma_p": None,
    "verdict": "PASS",
    "reasons": [],
    "reading_ids": [],
    "bootstrap": {"resamples": 1000, "seed": 0},
    "provenance": None,
}
# Computed by running `_scan_measurements` of the base commit 1c27058 (0.18's judgement shape)
# on ROW_0_18, not derived by hand.
ID_0_18 = "judgement:demo/p1@76496d6940ec141f8e8dce116d9dab44f2e7f6e9dc7c18719e982b0f2333fc6f"


def _judgement_ids(tmp_path, row):
    d = tmp_path / "measure" / "demo"
    d.mkdir(parents=True)
    (d / "judgements.jsonl").write_bytes((json.dumps(row) + "\n").encode("utf-8"))
    graph = ProvenanceGraph()
    _scan_measurements(graph, tmp_path)
    return [i for i, e in graph.entities.items() if e.entity_type == "judgement"]


def test_a_judgement_written_before_1_0_keeps_its_entity_id(tmp_path):
    assert _judgement_ids(tmp_path, ROW_0_18) == [ID_0_18]


def test_the_claim_fields_of_a_1_0_row_are_part_of_its_id(tmp_path):
    row = ROW_0_18 | {"prereg_sha256": "a" * 64, "t_min": 2.0, "min_bases": 1, "plan_id": "f"}
    ids = _judgement_ids(tmp_path, row)
    assert len(ids) == 1 and ids != [ID_0_18]
