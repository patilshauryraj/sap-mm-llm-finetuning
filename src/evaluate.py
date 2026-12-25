"""Score base vs fine-tuned outputs offline using one shared rubric.

    python src/evaluate.py                 # score outputs/base_vs_finetuned_results.json (CPU only)
    python src/evaluate.py --generate      # generate both models' outputs locally first (needs GPU)

Reads raw generated text so scores are reproducible without reloading a model.
Writes evaluation_metrics.json, per_ticket_results.csv, evaluation_report.md,
and sample_outputs.md into outputs/.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml
from pydantic import ValidationError
from sklearn.metrics import accuracy_score, precision_recall_fscore_support

from schema import CLASSIFICATION_FIELDS, TCODE_PATTERN, TicketAnalysis, summarise_validation_error

ROOT = Path(__file__).resolve().parents[1]
INVALID = "<invalid>"
MODELS = ("base", "finetuned")
TEXT_SECTIONS = ("root_cause", "resolution", "verification", "escalation", "category", "status")

STOPWORDS = frozenset(
    "a an and are as at be been by for from has have if in into is it its of on or that the "
    "their then there these this to was were will with when which who not no can may must also "
    "than so such any all each both only same other more most".split()
)


def extract_json(raw: str) -> tuple[dict | None, bool]:
    """Return (object, strict_ok).

    strict_ok: the whole reply is a JSON object, nothing else.
    Otherwise we try to rescue the first {...} block (markdown fences, a polite
    preamble...). No repair of broken JSON is attempted: truncated or malformed
    JSON counts as a parse failure.
    """
    text = (raw or "").strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj, True
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    if start == -1:
        return None, False
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return None, False
    return (obj, False) if isinstance(obj, dict) else (None, False)


def validate_schema(obj: dict | None) -> tuple[bool, list[dict]]:
    if obj is None:
        return False, [{"field": "<root>", "kind": "invalid", "message": "no JSON object"}]
    try:
        TicketAnalysis.model_validate(obj)
        return True, []
    except ValidationError as exc:
        return False, summarise_validation_error(exc)


# Lenient helpers used only for content scoring (schema validity is checked strictly above).
def as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, dict):
        return [s for v in value.values() for s in as_str_list(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in as_str_list(v)]
    return [str(value)]


_SYNTHETIC_TITLE = re.compile(r"^resolution path \d+$", re.IGNORECASE)


def flatten_resolution(value) -> list[str]:
    """resolution_steps -> flat list of titles + steps (synthetic 'Resolution path N' titles skipped)."""
    procedures = [value] if isinstance(value, dict) else (value if isinstance(value, list) else [value])
    items: list[str] = []
    for proc in procedures:
        if isinstance(proc, dict):
            title = proc.get("title")
            if isinstance(title, str) and title.strip() and not _SYNTHETIC_TITLE.match(title.strip()):
                items.append(title.strip())
            items.extend(as_str_list(proc.get("steps")))
        else:
            items.extend(as_str_list(proc))
    return items


def normalise_tcodes(value) -> list[str]:
    codes: list[str] = []
    for text in as_str_list(value):
        for token in re.split(r"[,;\s]+", text.upper()):
            if re.match(TCODE_PATTERN, token) and token not in codes:
                codes.append(token)
    return codes


def normalise_label(field: str, value) -> str:
    if not isinstance(value, str) or not value.strip():
        return INVALID
    text = value.strip()
    return text.upper() if field in ("sap_module", "issue_level") else text.title()


def comparable_view(obj: dict | None) -> dict:
    """Best-effort, type-tolerant view of a model reply (all fields present, maybe empty)."""
    obj = obj or {}
    primary = normalise_tcodes(obj.get("primary_tcode"))
    escalation = obj.get("escalation_trigger")
    return {
        **{f: normalise_label(f, obj.get(f)) for f in CLASSIFICATION_FIELDS},
        "root_cause": as_str_list(obj.get("probable_root_causes")),
        "primary_tcode": primary[0] if primary else INVALID,
        "related_tcodes": normalise_tcodes(obj.get("related_tcodes")),
        "category": as_str_list(obj.get("resolution_category")),
        "resolution": flatten_resolution(obj.get("resolution_steps")),
        "verification": as_str_list(obj.get("verification_steps")),
        "escalation": as_str_list(escalation.get("conditions")) if isinstance(escalation, dict) else as_str_list(escalation),
        "status": as_str_list(obj.get("resolution_status")),
    }


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def lcs_length(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, start=1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def rouge_l(pred: list[str], gold: list[str]) -> float:
    """ROUGE-L F1 over word tokens (own implementation, longest common subsequence)."""
    lcs = lcs_length(pred, gold)
    if lcs == 0:
        return 0.0
    precision, recall = lcs / len(pred), lcs / len(gold)
    return 2 * precision * recall / (precision + recall)


def keyword_recall(pred_tokens: list[str], gold_tokens: list[str]) -> float:
    """Share of the gold answer's distinct content words that the prediction mentions."""
    gold_keys = {t for t in gold_tokens if t not in STOPWORDS}
    if not gold_keys:
        return 0.0
    return len(gold_keys & set(pred_tokens)) / len(gold_keys)


def item_coverage(pred_items: list[str], gold_items: list[str], threshold: float) -> float:
    """Share of gold items (steps / causes) matched by some predicted item with ROUGE-L F1 >= threshold."""
    if not gold_items:
        return 0.0
    pred_tok = [tokens(p) for p in pred_items]
    covered = sum(1 for g in gold_items if any(rouge_l(p, tokens(g)) >= threshold for p in pred_tok))
    return covered / len(gold_items)


def section_score(pred_items: list[str], gold_items: list[str], threshold: float) -> dict:
    """Mean of three views of "how much of the reference did the model reproduce"."""
    pred_tok, gold_tok = tokens(" ".join(pred_items)), tokens(" ".join(gold_items))
    parts = {
        "rouge_l": rouge_l(pred_tok, gold_tok),
        "keyword_recall": keyword_recall(pred_tok, gold_tok),
        "item_coverage": item_coverage(pred_items, gold_items, threshold),
    }
    parts["score"] = sum(parts.values()) / 3
    return {k: round(v, 4) for k, v in parts.items()}


def prf(pred: set[str], gold: set[str]) -> tuple[float, float, float]:
    hit = len(pred & gold)
    precision = hit / len(pred) if pred else 0.0
    recall = hit / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if hit else 0.0
    return precision, recall, f1


def mentioned_tcodes(text: str, codes: set[str]) -> set[str]:
    return {c for c in codes if re.search(rf"(?<![A-Za-z0-9]){re.escape(c)}(?![A-Za-z0-9])", text)}


def score_ticket(entry: dict, gold_row: dict, cfg: dict) -> dict:
    raw = entry.get("raw_output", "")
    obj, strict_ok = extract_json(raw)
    schema_ok, schema_errors = validate_schema(obj)
    pred, gold_target = comparable_view(obj), gold_row["target"]
    gold = comparable_view(gold_target)
    threshold = cfg["evaluation"]["item_match_threshold"]

    correct = {f: pred[f] == gold[f] for f in CLASSIFICATION_FIELDS}
    correct["primary_tcode"] = pred["primary_tcode"] == gold["primary_tcode"]

    gold_codes = {gold["primary_tcode"], *gold["related_tcodes"]}
    pred_codes = ({pred["primary_tcode"]} - {INVALID}) | set(pred["related_tcodes"])
    precision, recall, f1 = prf(pred_codes, gold_codes)
    unmentioned = gold_codes - mentioned_tcodes(gold_row["messages"][1]["content"], gold_codes)
    recall_unmentioned = len(pred_codes & unmentioned) / len(unmentioned) if unmentioned else None

    sections = {name: section_score(pred[name], gold[name], threshold) for name in TEXT_SECTIONS}
    cls_acc = sum(correct[f] for f in CLASSIFICATION_FIELDS) / len(CLASSIFICATION_FIELDS)
    components = {
        "classification": cls_acc,
        "tcodes": f1,
        "root_cause": sections["root_cause"]["score"],
        "resolution": sections["resolution"]["score"],
        "supporting": sum(sections[s]["score"] for s in ("verification", "escalation", "category", "status")) / 4,
    }
    overall = sum(components.values()) / len(components)

    v = cfg["evaluation"]["verdict"]
    if obj is None or overall < v["incorrect_max_score"]:
        verdict = "Incorrect"
    elif all(correct[f] for f in CLASSIFICATION_FIELDS) and schema_ok and overall >= v["correct_min_score"]:
        verdict = "Correct"
    else:
        verdict = "Partially Correct"

    max_new = cfg["generation"]["max_new_tokens"]
    result = {
        "ticket_id": gold_row["ticket_id"],
        "json_parsed_strict": strict_ok,
        "json_parsed_lenient": obj is not None,
        "schema_valid": schema_ok,
        "schema_errors": schema_errors,
        "truncated_at_max_tokens": entry.get("new_tokens", 0) >= max_new,
        "predicted": {f: pred[f] for f in (*CLASSIFICATION_FIELDS, "primary_tcode")} | {"related_tcodes": pred["related_tcodes"]},
        "gold": {f: gold[f] for f in (*CLASSIFICATION_FIELDS, "primary_tcode")} | {"related_tcodes": gold["related_tcodes"]},
        "correct": correct,
        "tcode": {
            "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
            "recall_on_codes_not_mentioned_in_input": None if recall_unmentioned is None else round(recall_unmentioned, 4),
            "hallucinated": sorted(pred_codes - gold_codes),
            "missed": sorted(gold_codes - pred_codes),
        },
        "sections": sections,
        "components": {k: round(val, 4) for k, val in components.items()},
        "overall": round(overall, 4),
        "verdict": verdict,
    }
    result["notes"] = explain(result, raw)
    return result


def explain(res: dict, raw: str) -> list[str]:
    """Plain-language reasons behind a ticket's score, for the error analysis."""
    notes: list[str] = []
    if not res["json_parsed_lenient"]:
        notes.append("Reply is not parseable JSON" + (" (hit max_new_tokens: output was cut off)." if res["truncated_at_max_tokens"] else "."))
        return notes
    if not res["json_parsed_strict"]:
        notes.append("JSON only recoverable from surrounding text/markdown fences.")
    if res["truncated_at_max_tokens"]:
        notes.append("Generation hit max_new_tokens.")
    if res["schema_errors"]:
        by_kind: dict[str, list[str]] = {}
        for err in res["schema_errors"]:
            by_kind.setdefault(err["kind"], []).append(err["field"])
        notes.append("Schema: " + "; ".join(f"{kind} {sorted(set(fields))[:6]}" for kind, fields in by_kind.items()))
    for field in (*CLASSIFICATION_FIELDS, "primary_tcode"):
        if not res["correct"][field]:
            notes.append(f"{field}: predicted {res['predicted'][field]!r}, expected {res['gold'][field]!r}")
    if res["tcode"]["hallucinated"]:
        notes.append(f"T-codes not in reference: {res['tcode']['hallucinated'][:8]}")
    if res["tcode"]["missed"]:
        notes.append(f"Reference T-codes missed: {len(res['tcode']['missed'])} ({res['tcode']['missed'][:6]})")
    weak = [f"{name} ({res['sections'][name]['score']:.2f})" for name in ("root_cause", "resolution", "verification", "escalation") if res["sections"][name]["score"] < 0.30]
    if weak:
        notes.append("Weak text match: " + ", ".join(weak))
    return notes


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 4) if values else None


def classification_metrics(gold: list[str], pred: list[str]) -> dict:
    labels = sorted(set(gold))  # macro-average over classes that really exist in the reference
    p, r, f, _ = precision_recall_fscore_support(gold, pred, labels=labels, average="macro", zero_division=0)
    return {
        "accuracy": round(accuracy_score(gold, pred), 4),
        "precision_macro": round(float(p), 4), "recall_macro": round(float(r), 4), "f1_macro": round(float(f), 4),
        "gold_classes": labels,
    }


def summarise(tickets: list[dict], gold_rows: list[dict]) -> dict:
    n = len(tickets)
    issue_counter = Counter(
        f"{e['kind']}:{e['field']}" for t in tickets for e in t["schema_errors"]
    )
    summary = {
        "n_tickets": n,
        "format": {
            "json_parse_rate_strict": round(sum(t["json_parsed_strict"] for t in tickets) / n, 4),
            "json_parse_rate_lenient": round(sum(t["json_parsed_lenient"] for t in tickets) / n, 4),
            "schema_compliance_rate": round(sum(t["schema_valid"] for t in tickets) / n, 4),
            "schema_issue_counts": dict(issue_counter.most_common()),
        },
        "classification": {
            f: classification_metrics([t["gold"][f] for t in tickets], [t["predicted"][f] for t in tickets])
            for f in CLASSIFICATION_FIELDS
        },
        "tcodes": {
            "primary_tcode_accuracy": round(sum(t["correct"]["primary_tcode"] for t in tickets) / n, 4),
            "precision_mean": mean(t["tcode"]["precision"] for t in tickets),
            "recall_mean": mean(t["tcode"]["recall"] for t in tickets),
            "f1_mean": mean(t["tcode"]["f1"] for t in tickets),
            "recall_on_codes_not_mentioned_in_input": mean(t["tcode"]["recall_on_codes_not_mentioned_in_input"] for t in tickets),
        },
        "text": {
            name: {k: mean(t["sections"][name][k] for t in tickets) for k in ("rouge_l", "keyword_recall", "item_coverage", "score")}
            for name in TEXT_SECTIONS
        },
        "overall_score_mean": mean(t["overall"] for t in tickets),
        "verdicts": dict(Counter(t["verdict"] for t in tickets)),
    }
    return summary


def majority_baseline(train_rows: list[dict], gold_rows: list[dict]) -> dict:
    """What a model that always answers with the most common training label would score."""
    out = {}
    for field in CLASSIFICATION_FIELDS:
        majority = Counter(r["target"][field] for r in train_rows).most_common(1)[0][0]
        out[field] = classification_metrics([r["target"][field] for r in gold_rows], [majority] * len(gold_rows))
        out[field]["always_predicts"] = majority
    return out


def score_group(entries: list[dict], gold_by_id: dict, cfg: dict) -> dict:
    group: dict = {}
    for model in MODELS:
        scored = [score_ticket(e[model], gold_by_id[e["ticket_id"]], cfg) for e in entries if model in e]
        if scored:
            gold_rows = [gold_by_id[t["ticket_id"]] for t in scored]
            group[model] = {"tickets": scored, "summary": summarise(scored, gold_rows)}
    return group


def pct(value) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def delta(a, b) -> str:
    if a is None or b is None:
        return "n/a"
    d = 100 * (b - a)
    return f"{d:+.1f} pp"


def metric_rows(summary_by_model: dict, baseline: dict | None) -> list[tuple[str, dict[str, float | None]]]:
    """Flatten the headline metrics into (label, {model: value}) rows."""
    rows: list[tuple[str, dict]] = []

    def add(label, getter, base_getter=None):
        values = {m: getter(s) for m, s in summary_by_model.items()}
        if baseline is not None and base_getter is not None:
            values["majority"] = base_getter(baseline)
        rows.append((label, values))

    add("JSON parse rate (strict)", lambda s: s["format"]["json_parse_rate_strict"])
    add("JSON parse rate (lenient)", lambda s: s["format"]["json_parse_rate_lenient"])
    add("Schema compliance rate", lambda s: s["format"]["schema_compliance_rate"])
    for f in CLASSIFICATION_FIELDS:
        for metric in ("accuracy", "precision_macro", "recall_macro", "f1_macro"):
            add(f"{f} {metric.replace('_macro', ' (macro)')}", lambda s, f=f, m=metric: s["classification"][f][m], lambda b, f=f, m=metric: b[f][m])
    add("primary_tcode accuracy", lambda s: s["tcodes"]["primary_tcode_accuracy"])
    add("T-code F1 (primary + related, mean/ticket)", lambda s: s["tcodes"]["f1_mean"])
    add("T-code recall on codes NOT named in the input", lambda s: s["tcodes"]["recall_on_codes_not_mentioned_in_input"])
    for name, label in (("root_cause", "Root-cause text score"), ("resolution", "Resolution text score"), ("verification", "Verification text score"), ("escalation", "Escalation text score")):
        add(label, lambda s, n=name: s["text"][n]["score"])
    add("Overall ticket score (mean)", lambda s: s["overall_score_mean"])
    return rows


def table(header: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def build_report(evaluation: dict, meta: dict) -> str:
    lines = ["# Evaluation report (auto-generated by `src/evaluate.py`)", ""]
    lines += [
        f"- Base model: `{meta.get('model_name', '?')}`; fine-tuned = same model + LoRA adapter",
        f"- Generation: greedy, max_new_tokens={meta.get('generation', {}).get('max_new_tokens', '?')}, identical for both models",
        f"- Seed: {meta.get('seed', '?')} · Colab GPU: {meta.get('gpu', '?')}",
        "",
    ]
    for group_name, group in evaluation["groups"].items():
        models = [m for m in MODELS if m in group]
        n = group[models[0]]["summary"]["n_tickets"]
        title = "Held-out test tickets" if group_name == "test" else "Training-ticket check (memorisation, NOT a quality measure)"
        lines += [f"## {title}", "", f"{n} ticket(s). **One ticket moves every percentage here by {100 / n:.0f} points**, so read these as descriptions, not estimates.", ""]
        baseline = evaluation["majority_baseline"] if group_name == "test" else None
        header = ["Metric", *models] + (["Δ (ft − base)"] if len(models) == 2 else []) + (["Majority-class baseline"] if baseline else [])
        body = []
        for label, values in metric_rows({m: group[m]["summary"] for m in models}, baseline):
            row = [label] + [pct(values[m]) for m in models]
            if len(models) == 2:
                row.append(delta(values["base"], values["finetuned"]))
            if baseline:
                row.append(pct(values.get("majority")) if "majority" in values and values["majority"] is not None else "–")
            body.append(row)
        lines += [table(header, body), ""]

        lines += ["### Per-ticket verdicts", ""]
        verdict_rows = []
        ids = [t["ticket_id"] for t in group[models[0]]["tickets"]]
        for tid in ids:
            for m in models:
                t = next(x for x in group[m]["tickets"] if x["ticket_id"] == tid)
                verdict_rows.append([
                    tid, m, f"**{t['verdict']}**", f"{t['overall']:.2f}",
                    "✔" if t["schema_valid"] else "✘",
                    "/".join("✔" if t["correct"][f] else "✘" for f in (*CLASSIFICATION_FIELDS, "primary_tcode")),
                    f"{t['tcode']['f1']:.2f}", f"{t['sections']['root_cause']['score']:.2f}", f"{t['sections']['resolution']['score']:.2f}",
                ])
        lines += [table(["Ticket", "Model", "Verdict", "Overall", "Schema", "module/level/priority/primary T-code", "T-code F1", "Root cause", "Resolution"], verdict_rows), ""]
        lines += ["### Error analysis (auto-generated reasons)", ""]
        for tid in ids:
            for m in models:
                t = next(x for x in group[m]["tickets"] if x["ticket_id"] == tid)
                lines.append(f"- **{tid} · {m} · {t['verdict']}**: " + ("; ".join(t["notes"]) if t["notes"] else "no issues flagged by the rubric."))
        lines.append("")
        issues = {m: group[m]["summary"]["format"]["schema_issue_counts"] for m in models}
        lines += ["### Schema issues (kind:field → count)", ""] + [f"- `{m}`: {issues[m] or 'none'}" for m in models] + [""]
    lines += [
        "## Scoring rubric (short)", "",
        "- Classification: exact match (case-insensitive); macro P/R/F1 over the classes present in the reference.",
        "- T-codes: set F1 over primary + related codes; plus recall restricted to codes that the input text does *not* name.",
        "- Text sections: mean of ROUGE-L F1, gold-keyword recall, and item coverage (gold item matched at ROUGE-L F1 ≥ threshold).",
        "- Overall = mean(classification, T-code F1, root cause, resolution, supporting[verification, escalation, category, status]).",
        "- Verdict: *Correct* = schema valid + module/level/priority right + overall ≥ 0.60; *Incorrect* = unparseable or overall < 0.30; else *Partially Correct*.",
        "- Lexical overlap is a proxy: it cannot tell a correct paraphrase from a plausible-sounding wrong answer.",
    ]
    return "\n".join(lines) + "\n"


def build_samples(evaluation: dict, results: dict, gold_by_id: dict) -> str:
    lines = ["# Sample outputs: reference vs base vs fine-tuned", "",
             "Raw generations from `outputs/base_vs_finetuned_results.json`, unedited.", ""]
    for entry in results.get("test", []):
        tid = entry["ticket_id"]
        lines += [f"## {tid}: {gold_by_id[tid]['input'].get('Problem Title', '')}", "", "<details><summary>Reference (from the sheet)</summary>", "",
                  "```json", json.dumps(gold_by_id[tid]["target"], indent=2, ensure_ascii=False), "```", "</details>", ""]
        for m in MODELS:
            if m not in entry:
                continue
            verdict = next((t["verdict"] for t in evaluation["groups"]["test"].get(m, {}).get("tickets", []) if t["ticket_id"] == tid), "?")
            obj, _ = extract_json(entry[m]["raw_output"])
            body = json.dumps(obj, indent=2, ensure_ascii=False) if obj is not None else entry[m]["raw_output"]
            lines += [f"### {m} (verdict: {verdict})", "", "```json" if obj is not None else "```text", body, "```", ""]
    return "\n".join(lines)


def write_csv(path: Path, evaluation: dict) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["group", "model", "ticket_id", "verdict", "overall", "json_strict", "json_lenient", "schema_valid",
                         "sap_module_ok", "issue_level_ok", "priority_ok", "primary_tcode_ok", "tcode_f1",
                         "root_cause", "resolution", "verification", "escalation", "category", "status", "notes"])
        for group_name, group in evaluation["groups"].items():
            for model, data in group.items():
                for t in data["tickets"]:
                    writer.writerow([
                        group_name, model, t["ticket_id"], t["verdict"], t["overall"], t["json_parsed_strict"], t["json_parsed_lenient"], t["schema_valid"],
                        *(t["correct"][f] for f in (*CLASSIFICATION_FIELDS, "primary_tcode")), t["tcode"]["f1"],
                        *(t["sections"][s]["score"] for s in TEXT_SECTIONS), " | ".join(t["notes"]),
                    ])


def generate_results(cfg: dict, test_rows: list[dict], train_rows: list[dict], out_path: Path) -> None:
    """Re-create the Colab results file on a local GPU box. Same prompts, same decoding."""
    from inference import generate, load_model

    n_check = cfg["evaluation"]["train_check_n"]
    groups = {"test": test_rows, "train_check": train_rows[:n_check]}
    results: dict = {"meta": {"model_name": cfg["model"]["name"], "generation": cfg["generation"], "seed": cfg["seed"], "gpu": "local"}}
    for key, rows in groups.items():
        results[key] = [{"ticket_id": r["ticket_id"]} for r in rows]
    prompts = {k: [r["messages"][:2] for r in rows] for k, rows in groups.items()}
    for model_key, adapter in (("base", None), ("finetuned", ROOT / cfg["paths"]["adapter_dir"])):
        model, tokenizer = load_model(cfg, adapter)
        for key in groups:
            for entry, out in zip(results[key], generate(model, tokenizer, prompts[key], cfg["generation"])):
                entry[model_key] = out
        del model
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=ROOT / "src" / "config.yaml")
    parser.add_argument("--results", type=Path, help="results JSON (default: paths.results_json from config)")
    parser.add_argument("--out-dir", type=Path, help="where to write reports (default: paths.outputs_dir)")
    parser.add_argument("--generate", action="store_true", help="generate base + fine-tuned outputs locally first (GPU)")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    processed = ROOT / cfg["paths"]["processed_dir"]
    results_path = args.results or ROOT / cfg["paths"]["results_json"]
    out_dir = args.out_dir or ROOT / cfg["paths"]["outputs_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)

    train_rows, val_rows, test_rows = (load_jsonl(processed / f"{s}.jsonl") for s in ("train", "val", "test"))
    if args.generate:
        generate_results(cfg, test_rows, train_rows + val_rows, results_path)
    if not results_path.exists():
        sys.exit(f"No results file at {results_path}.\nRun the Colab notebook (or `--generate` on a GPU machine) and place the JSON there.")

    results = json.loads(results_path.read_text(encoding="utf-8"))
    gold_by_id = {r["ticket_id"]: r for r in (*train_rows, *val_rows, *test_rows)}
    for key in ("test", "train_check"):
        for entry in results.get(key, []):
            if entry["ticket_id"] not in gold_by_id:
                sys.exit(f"Unknown ticket {entry['ticket_id']!r} in results; was the data re-split after the Colab run?")
    expected_test = [r["ticket_id"] for r in test_rows]
    if [e["ticket_id"] for e in results.get("test", [])] != expected_test:
        sys.exit(f"Results 'test' tickets {[e['ticket_id'] for e in results.get('test', [])]} do not match data/processed/test.jsonl {expected_test}.")

    evaluation = {
        "groups": {key: score_group(results[key], gold_by_id, cfg) for key in ("test", "train_check") if results.get(key)},
        "majority_baseline": majority_baseline(train_rows, test_rows),
        "meta": results.get("meta", {}),
    }
    (out_dir / "evaluation_metrics.json").write_text(json.dumps(evaluation, indent=2, ensure_ascii=False), encoding="utf-8")
    write_csv(out_dir / "per_ticket_results.csv", evaluation)
    (out_dir / "evaluation_report.md").write_text(build_report(evaluation, results.get("meta", {})), encoding="utf-8")
    (out_dir / "sample_outputs.md").write_text(build_samples(evaluation, results, gold_by_id), encoding="utf-8")
    print((out_dir / "evaluation_report.md").read_text(encoding="utf-8"))
    print(f"\nWrote evaluation_metrics.json, per_ticket_results.csv, evaluation_report.md, sample_outputs.md to {out_dir}")


if __name__ == "__main__":
    main()
