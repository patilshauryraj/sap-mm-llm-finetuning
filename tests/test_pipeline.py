"""Offline tests: no GPU, no model downloads. Run with `python -m pytest -q`.

They exercise the parts that decide whether the evaluation can be trusted:
parsing, leakage detection, splitting, and the scoring rubric.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import evaluate as ev  # noqa: E402
import prepare_data as prep  # noqa: E402
from prompts import TEMPLATE_KEYS, build_messages  # noqa: E402
from schema import OUTPUT_FIELDS, TicketAnalysis  # noqa: E402

CFG = yaml.safe_load((ROOT / "src" / "config.yaml").read_text(encoding="utf-8"))
PROCESSED = ROOT / "data" / "processed"


def load(split):
    return ev.load_jsonl(PROCESSED / f"{split}.jsonl")


@pytest.fixture(scope="module")
def rows():
    return {s: load(s) for s in ("train", "val", "test")}


# ---- schema / prompt ------------------------------------------------------
def test_prompt_template_matches_schema():
    assert TEMPLATE_KEYS == OUTPUT_FIELDS


def test_every_gold_target_is_schema_valid(rows):
    for split in rows.values():
        for row in split:
            TicketAnalysis.model_validate(row["target"])
            assert list(row["target"]) == OUTPUT_FIELDS  # key order is part of the contract


def test_schema_is_strict():
    ok, errors = ev.validate_schema({"sap_module": "MM", "extra": 1})
    assert not ok
    kinds = {e["kind"] for e in errors}
    assert {"missing", "unexpected"} <= kinds


# ---- data prep ------------------------------------------------------------
def test_splits_are_disjoint_and_complete(rows):
    ids = [r["ticket_id"] for s in rows.values() for r in s]
    assert len(ids) == len(set(ids)) == 9
    assert (len(rows["train"]), len(rows["val"]), len(rows["test"])) == (6, 1, 2)


def test_rare_priority_is_in_train(rows):
    assert any(r["target"]["priority"] == "Medium" for r in rows["train"])


def test_split_is_deterministic(rows):
    recs = [{"ticket_id": f"T{i}", "target": {"sap_module": "MM", "issue_level": "L1", "priority": "High"}} for i in range(9)]
    a = prep.split_tickets(recs, 42, 1, 2, True, prep.Audit())
    b = prep.split_tickets(recs, 42, 1, 2, True, prep.Audit())
    assert {k: [r["ticket_id"] for r in v] for k, v in a.items()} == {k: [r["ticket_id"] for r in v] for k, v in b.items()}


def test_user_prompt_only_contains_whitelisted_fields(rows):
    user = rows["train"][0]["messages"][1]["content"]
    for label in ("Root Cause", "Primary T-Code", "Priority", "Resolution", "Escalation"):
        assert f"{label}:" not in user


def test_leakage_check_catches_injected_root_cause(rows):
    records = copy.deepcopy(rows["train"][:2])
    leaked = records[0]["target"]["probable_root_causes"][0]
    records[0]["messages"][1]["content"] += f"\nNote: {leaked}"
    with pytest.raises(AssertionError):
        prep.check_leakage(records, CFG["data"]["leakage"], prep.Audit())


def test_leakage_check_catches_injected_label(rows):
    records = copy.deepcopy(rows["train"][:2])
    records[0]["messages"][1]["content"] += "\nPriority: High"
    with pytest.raises(AssertionError):
        prep.check_leakage(records, CFG["data"]["leakage"], prep.Audit())


def test_split_items_handles_glued_numbering_and_bullets():
    assert prep.split_items("1.First cause here.2.Second cause here", sentences=False) == ["First cause here", "Second cause here"]
    items = prep.split_items("A thing happens.- Another thing\n- Third one", sentences=True)
    assert items == ["A thing happens", "Another thing", "Third one"]
    parsed = prep.parse_escalation("Escalate the ticket to L2 Support if:    The block persists in BP.No authorization exists.")
    assert parsed["escalate_to"] == "L2 Support"
    assert parsed["conditions"] == ["The block persists in BP", "No authorization exists"]


def test_parse_resolution_with_and_without_title():
    titled = prep.parse_resolution("Fix it.Step 1: Open BP.Enter number.Step 2: Save.", 3)
    assert titled["title"] == "Fix it" and len(titled["steps"]) == 2
    untitled = prep.parse_resolution("Step 1:Open MM02.Step 2:Save", 2)
    assert untitled["title"] == "Resolution path 2" and untitled["steps"] == ["Open MM02", "Save"]


# ---- output parsing -------------------------------------------------------
def test_extract_json_variants():
    assert ev.extract_json('{"a": 1}') == ({"a": 1}, True)
    assert ev.extract_json('```json\n{"a": 1}\n```') == ({"a": 1}, False)
    assert ev.extract_json('Sure! Here it is: {"a": 1} Hope that helps')[0] == {"a": 1}
    assert ev.extract_json('{"a": 1, "b": [1, 2')[0] is None  # truncated -> failure, no repair
    assert ev.extract_json("no json at all")[0] is None


# ---- metrics --------------------------------------------------------------
def test_rouge_and_prf_sanity():
    assert ev.rouge_l(ev.tokens("a b c d"), ev.tokens("a b c d")) == 1.0
    assert ev.rouge_l(ev.tokens("x y"), ev.tokens("a b")) == 0.0
    assert ev.prf({"A", "B"}, {"B", "C"}) == (0.5, 0.5, 0.5)
    assert ev.prf(set(), {"A"}) == (0.0, 0.0, 0.0)


def make_entry(target=None, raw=None):
    return {"raw_output": raw if raw is not None else json.dumps(target), "new_tokens": 500}


def test_perfect_answer_is_correct_and_garbage_is_incorrect(rows):
    gold_row = rows["test"][0]
    perfect = ev.score_ticket(make_entry(gold_row["target"]), gold_row, CFG)
    assert perfect["verdict"] == "Correct" and perfect["overall"] == pytest.approx(1.0, abs=1e-3) and perfect["schema_valid"]
    garbage = ev.score_ticket(make_entry(raw="I cannot help with that."), gold_row, CFG)
    assert garbage["verdict"] == "Incorrect" and garbage["overall"] == 0 and not garbage["json_parsed_lenient"]


def test_wrong_priority_downgrades_and_is_reported(rows):
    gold_row = rows["test"][0]
    wrong = copy.deepcopy(gold_row["target"])
    wrong["priority"] = "Low"
    scored = ev.score_ticket(make_entry(wrong), gold_row, CFG)
    assert not scored["correct"]["priority"] and scored["verdict"] == "Partially Correct"
    assert any("priority" in n for n in scored["notes"])


def test_lenient_scoring_survives_wrong_types_but_schema_flags_them(rows):
    gold_row = rows["test"][0]
    sloppy = copy.deepcopy(gold_row["target"])
    sloppy["related_tcodes"] = ", ".join(sloppy["related_tcodes"]).lower()  # str instead of list, lower-case
    scored = ev.score_ticket(make_entry(sloppy), gold_row, CFG)
    assert not scored["schema_valid"]
    assert scored["tcode"]["f1"] == pytest.approx(1.0)  # content still credited
    assert any(e["field"] == "related_tcodes" for e in scored["schema_errors"])


def test_end_to_end_evaluate_cli(tmp_path, rows):
    test_rows = rows["test"]
    results = {
        "meta": {"model_name": "fake", "generation": CFG["generation"], "seed": 42, "gpu": "none"},
        "test": [
            {"ticket_id": r["ticket_id"], "base": make_entry(raw="not json"), "finetuned": make_entry(r["target"])}
            for r in test_rows
        ],
    }
    results_path = tmp_path / "results.json"
    results_path.write_text(json.dumps(results), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(ROOT / "src" / "evaluate.py"), "--results", str(results_path), "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    metrics = json.loads((tmp_path / "out" / "evaluation_metrics.json").read_text(encoding="utf-8"))
    test = metrics["groups"]["test"]
    assert test["base"]["summary"]["format"]["schema_compliance_rate"] == 0
    assert test["finetuned"]["summary"]["format"]["schema_compliance_rate"] == 1
    assert test["finetuned"]["summary"]["verdicts"] == {"Correct": len(test_rows)}
    for name in ("evaluation_report.md", "per_ticket_results.csv", "sample_outputs.md"):
        assert (tmp_path / "out" / name).exists()
