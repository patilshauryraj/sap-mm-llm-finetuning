"""Clean the SAP ticket sheet, build instruction/response pairs, check for leakage, and write splits.

Run from the repo root:
    python src/prepare_data.py

Writes train.jsonl, val.jsonl, test.jsonl, and dataset_audit.json to data/processed/.
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import yaml

from prompts import INPUT_FIELDS, SYSTEM_PROMPT, TEMPLATE_KEYS, build_messages
from schema import OUTPUT_FIELDS, TCODE_PATTERN, TicketAnalysis

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("prepare_data")

ALL_NAN_COLUMNS = ["SAP OSS Notes / KB"]  # verified 100% NaN before dropping

TARGET_SOURCE_COLUMNS = [
    "SAP Module", "Issue Level", "Priority", "Root Cause", "Primary T-Code",
    "Related T-Codes", "Resolution Category", "Resolution 1", "Resolution 2",
    "Resolution 3", "Resolution 4", "Resolution 5", "Verification Steps",
    "Escalation Trigger", "Resolution Status",
]

# Dropped from both input and output: post-resolution metadata or notes that restate the fix.
EXCLUDED_COLUMNS = {
    "Verified By": "reviewer metadata, only known after resolution",
    "Frequency": "analytics metadata, not part of an incoming ticket",
    "Resolve Time (mins)": "known only after resolution; also mixed formats ('30 MIN' vs 55)",
    "Additional Notes": "free-text advice that restates the resolution (would leak targets)",
}

FORBIDDEN_PROMPT_LABELS = [
    "SAP Module", "Issue Level", "Priority", "Root Cause", "Primary T-Code",
    "Related T-Codes", "Resolution Category", "Resolution", "Verification Steps",
    "Escalation Trigger", "Resolution Status",
]


class Audit:
    """Collects cleaning decisions so they land in dataset_audit.json."""

    def __init__(self) -> None:
        self.events: list[str] = []
        self.counters: Counter = Counter()

    def note(self, message: str) -> None:
        log.info(message)
        self.events.append(message)

    def warn(self, message: str) -> None:
        log.warning(message)
        self.events.append(f"WARNING: {message}")


def normalise_ws(text: str) -> str:
    """Replace NBSP, collapse every run of whitespace (incl. newlines) to one space."""
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def clean_cell(value) -> str | None:
    """NaN / blank -> None, otherwise the raw string (whitespace untouched)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).replace("\xa0", " ")
    return text if text.strip() else None


def normalise_product(text: str) -> str:
    """'SAP S/4 HANA 2021' and 'SAP S/4HANA 2021' are the same product."""
    return re.sub(r"S/4\s+HANA", "S/4HANA", text, flags=re.IGNORECASE)


def fix_spacing(text: str) -> str:
    """'...in BP.Enter the number' -> '...in BP. Enter the number' (sheet joins sentences without a space)."""
    return re.sub(r"(?<=[A-Za-z0-9\)])\.(?=[A-Z][a-z])", ". ", text)


def strip_item(text: str) -> str:
    """Final tidy of one list item: bullets, whitespace and trailing punctuation."""
    text = normalise_ws(text)
    text = re.sub(r"^[-\u2022*]\s*", "", text)
    return text.rstrip(" .;")


# Numbered list marker such as "1." / "2)" glued to the previous sentence.
_NUM_MARKER = re.compile(r"(?:^|(?<=[\s.;)]))\d{1,2}\s*[.)]\s*(?=[A-Z(])")
_NUM_START = re.compile(r"\s*1\s*[.)]\s*[A-Z(]")
# Sentence boundary: ". " or ".X" after a letter/digit/bracket, but not after "e.g" / "i.e".
_SENTENCE_BOUNDARY = re.compile(r"(?<!e\.g)(?<!i\.e)(?<!vs)(?<=[A-Za-z0-9\)\]'\"])\.\s*(?=[A-Z])")
# Bullets glued onto the previous sentence: "...in BP.- Next item" / "...lock; - Next item".
_INLINE_BULLET = re.compile(r"(?<=[.;])\s*-\s+(?=[A-Z])")


def split_items(raw: str, *, sentences: bool) -> list[str]:
    """Turn a messy multi-item cell into a clean list.

    Handles "1.foo2.bar" numbering, newline-separated bullets and (optionally)
    run-together sentences. Numbering is checked on the whole cell first so
    that a list wrapped over several lines is still split on its numbers.
    """
    raw = raw.replace("\xa0", " ")
    chunks = _NUM_MARKER.split(raw) if _NUM_START.match(raw) else raw.split("\n")
    items: list[str] = []
    for chunk in chunks:
        for piece in _INLINE_BULLET.split(chunk.strip()):
            if piece.strip():
                items.extend(_SENTENCE_BOUNDARY.split(piece) if sentences else [piece])
    return [s for s in (strip_item(fix_spacing(i)) for i in items) if s]


def parse_tcodes(raw: str | None, audit: Audit, ticket_id: str, column: str) -> list[str]:
    """'MMBE, MB52,  VL02N,' -> ['MMBE', 'MB52', 'VL02N'] (upper-case, de-duplicated)."""
    if not raw:
        return []
    codes: list[str] = []
    for token in re.split(r"[,;\s]+", raw.upper()):
        if not token:
            continue
        if not re.match(TCODE_PATTERN, token):
            audit.warn(f"{ticket_id}: dropped malformed T-code {token!r} from '{column}'")
            continue
        if token not in codes:
            codes.append(token)
    return codes


def parse_resolution(cell: str, index: int) -> dict:
    """One 'Resolution N' cell -> {"title": ..., "steps": [...]}.

    Cells look like "<Title>.Step 1: ...Step 2: ...". Text before the first
    "Step n:" is the title; cells that start directly with "Step 1:" get a
    neutral "Resolution path N" title rather than an invented one.
    """
    parts = re.split(r"Step\s*\d+\s*:\s*", cell.replace("\xa0", " "), flags=re.IGNORECASE)
    title_raw, step_chunks = parts[0], parts[1:]
    if step_chunks:
        steps = [strip_item(fix_spacing(s)) for s in step_chunks]
    else:  # no "Step n:" markers at all -> fall back to sentence splitting
        steps = split_items(cell, sentences=True)
        title_raw = ""
    title = strip_item(title_raw) or f"Resolution path {index}"
    return {"title": title, "steps": [s for s in steps if s]}


_ESCALATION_HEADER = re.compile(
    r"^\s*Escalat\w*\s+(?:the\s+ticket\s+)?to\s+(?P<to>[^:\n]+?)\s*(?:\bif\b)?\s*:", re.IGNORECASE
)


def parse_escalation(raw: str) -> dict:
    """'Escalate to L2/Basis Team if: ...' -> {"escalate_to": 'L2/Basis Team', "conditions": [...]}."""
    header = _ESCALATION_HEADER.match(raw.replace("\xa0", " "))
    escalate_to = normalise_ws(header.group("to")) if header else None
    body = raw[header.end():] if header else raw
    return {"escalate_to": escalate_to, "conditions": split_items(body, sentences=True)}


def load_and_drop_junk(path: Path, sheet: str, audit: Audit) -> pd.DataFrame:
    df = pd.read_excel(path, sheet_name=sheet)
    audit.note(f"Loaded sheet '{sheet}': {df.shape[0]} rows x {df.shape[1]} columns")

    # pandas de-duplicates repeated headers as '\xa0', '\xa0.1', ... '\xa0.10'
    blank_cols = [c for c in df.columns if re.fullmatch(r"\s*\xa0[\s\xa0]*(\.\d+)?", str(c))]
    # Their cells hold a lone NBSP, i.e. "empty" once whitespace is ignored.
    has_content = df[blank_cols].map(lambda v: clean_cell(v) is not None).any().any()
    if has_content:
        raise ValueError("Junk columns contain real text; refusing to drop them silently.")
    audit.note(
        f"Dropping {len(blank_cols)} trailing non-breaking-space columns "
        f"({', '.join(repr(c) for c in blank_cols[:2])}, ... {blank_cols[-1]!r}): "
        "Excel formatting artefacts whose cells hold only '\\xa0', no content"
    )
    if len(blank_cols) != 11:
        audit.warn(f"expected 11 junk columns, found {len(blank_cols)}")
    df = df.drop(columns=blank_cols)

    for col in ALL_NAN_COLUMNS:
        if not df[col].isna().all():
            raise ValueError(f"'{col}' is expected to be 100% empty but contains data.")
        audit.note(f"Dropping '{col}': 100% NaN, carries no signal (and nothing to learn from)")
    df = df.drop(columns=ALL_NAN_COLUMNS)

    for col, why in EXCLUDED_COLUMNS.items():
        audit.note(f"Excluding '{col}' from both input and output: {why}")

    df.columns = [str(c).strip() for c in df.columns]
    return df.drop(columns=list(EXCLUDED_COLUMNS))


def require(cell, ticket_id: str, column: str) -> str:
    text = clean_cell(cell)
    if text is None:
        raise ValueError(f"{ticket_id}: required target column '{column}' is empty")
    return text


def build_record(row: pd.Series, audit: Audit) -> dict:
    """One sheet row -> {ticket_id, input, target}."""
    ticket_id = normalise_ws(str(row["Ticket ID"]))

    # Log where repeated spaces / padding had to be collapsed (e.g. 'Escalation Trigger').
    # The collapsing itself happens in the parsers below.
    for column, value in row.items():
        text = clean_cell(value)
        if text and re.search(r" {2,}", text):
            audit.counters[f"repeated_spaces_collapsed[{column}]"] += 1
        if text and text != text.strip():
            audit.counters[f"leading_trailing_space_stripped[{column}]"] += 1

    model_input: dict[str, str | list[str] | None] = {}
    for column in INPUT_FIELDS:
        raw = clean_cell(row[column])
        if raw is None:
            audit.note(f"{ticket_id}: input '{column}' is empty -> rendered as 'Not provided'")
            model_input[column] = None
            continue
        if column == "Pre-Conditions":
            model_input[column] = split_items(raw, sentences=True)
            continue
        cleaned = normalise_ws(raw)
        if cleaned != raw:
            audit.counters["whitespace_normalised_input_cells"] += 1
        if column == "SAP Product & Version":
            standardised = normalise_product(cleaned)
            if standardised != cleaned:
                audit.counters["product_name_standardised"] += 1
            cleaned = standardised
        model_input[column] = cleaned

    module_raw = require(row["SAP Module"], ticket_id, "SAP Module")
    module = normalise_ws(module_raw).upper()
    if module != module_raw:
        audit.counters["sap_module_whitespace_trimmed"] += 1

    primary_codes = parse_tcodes(require(row["Primary T-Code"], ticket_id, "Primary T-Code"), audit, ticket_id, "Primary T-Code")
    related_codes = parse_tcodes(clean_cell(row["Related T-Codes"]), audit, ticket_id, "Related T-Codes")
    primary, extra_primary = primary_codes[0], primary_codes[1:]
    if extra_primary:
        audit.note(
            f"{ticket_id}: 'Primary T-Code' lists several codes {primary_codes}; "
            f"keeping {primary} as primary and moving {extra_primary} to related_tcodes"
        )
        related_codes = list(dict.fromkeys(related_codes + extra_primary))

    resolution_cells = []
    for n in range(1, 6):
        cell = clean_cell(row[f"Resolution {n}"])
        if cell is None:
            audit.note(f"{ticket_id}: 'Resolution {n}' is NaN -> skipped (ticket has fewer alternative fixes)")
            continue
        resolution_cells.append(cell)
    procedures = [parse_resolution(c, i) for i, c in enumerate(resolution_cells, start=1)]

    target = {
        "sap_module": module,
        "issue_level": normalise_ws(require(row["Issue Level"], ticket_id, "Issue Level")).upper(),
        "priority": normalise_ws(require(row["Priority"], ticket_id, "Priority")).title(),
        "probable_root_causes": split_items(require(row["Root Cause"], ticket_id, "Root Cause"), sentences=False),
        "primary_tcode": primary,
        "related_tcodes": related_codes,
        "resolution_category": normalise_ws(require(row["Resolution Category"], ticket_id, "Resolution Category")),
        "resolution_steps": procedures,
        "verification_steps": split_items(require(row["Verification Steps"], ticket_id, "Verification Steps"), sentences=True),
        "escalation_trigger": parse_escalation(require(row["Escalation Trigger"], ticket_id, "Escalation Trigger")),
        "resolution_status": normalise_ws(require(row["Resolution Status"], ticket_id, "Resolution Status")),
    }
    # Fails loudly if any parsed field breaks the strict output schema.
    TicketAnalysis.model_validate(target)
    return {"ticket_id": ticket_id, "input": model_input, "target": target}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def ngrams(tokens: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def target_text_fields(target: dict) -> dict[str, list[str]]:
    """Free-text target content, grouped by field, for the overlap checks."""
    return {
        "probable_root_causes": target["probable_root_causes"],
        "resolution_category": [target["resolution_category"]],
        "resolution_steps": [p["title"] for p in target["resolution_steps"]]
        + [s for p in target["resolution_steps"] for s in p["steps"]],
        "verification_steps": target["verification_steps"],
        "escalation_trigger": target["escalation_trigger"]["conditions"],
        "resolution_status": [target["resolution_status"]],
    }


def check_leakage(records: list[dict], cfg: dict, audit: Audit) -> dict:
    """Assert that no target information is present in what the model sees.

    HARD checks (raise AssertionError):
      1. Input columns and target columns are disjoint sets.
      2. No "<target label>:" header appears in any prompt.
      3. No target text item (>= 20 chars) appears verbatim in the user prompt.
      4. For each free-text target field, the share of its word n-grams that also
         occur in the user prompt stays below `max_ngram_overlap`.
      5. The system prompt template lists exactly the schema's keys, and holds no ticket data.

    SOFT check (reported, never failing): T-codes that are mentioned in the
    free-text input. Real tickets often say "error in MIGO", so these are an
    honest property of the data rather than a column leak; they are reported so
    evaluate.py can separate "copied from the text" from "knew the answer".
    """
    n = cfg["ngram_size"]
    max_overlap = cfg["max_ngram_overlap"]

    shared = set(INPUT_FIELDS) & set(TARGET_SOURCE_COLUMNS)
    assert not shared, f"Columns used as both input and target: {shared}"

    assert TEMPLATE_KEYS == OUTPUT_FIELDS, "prompt template keys drifted from schema.py"
    for rec in records:
        assert rec["ticket_id"] not in SYSTEM_PROMPT, "ticket data found in system prompt"

    tcode_vocab = {c for rec in records for c in [rec["target"]["primary_tcode"], *rec["target"]["related_tcodes"]]}
    per_ticket = []
    for rec in records:
        tid = rec["ticket_id"]
        user_text = rec["messages"][1]["content"]
        user_norm = " ".join(words(user_text))
        user_grams = ngrams(words(user_text), n)

        for label in FORBIDDEN_PROMPT_LABELS:
            assert not re.search(rf"^\s*{re.escape(label)}\s*:", user_text, re.IGNORECASE | re.MULTILINE), (
                f"{tid}: target label '{label}:' appears in the prompt"
            )

        worst_field, worst_overlap = None, 0.0
        for field, items in target_text_fields(rec["target"]).items():
            for item in items:
                if len(item) >= 20:
                    assert " ".join(words(item)) not in user_norm, f"{tid}: '{field}' text appears verbatim in the prompt: {item[:60]!r}"
            grams = ngrams(words(" ".join(items)), n)
            if grams:
                overlap = len(grams & user_grams) / len(grams)
                if overlap > worst_overlap:
                    worst_field, worst_overlap = field, overlap
                assert overlap <= max_overlap, f"{tid}: {overlap:.0%} of '{field}' {n}-grams occur in the prompt"

        # Soft check only: real tickets naturally mention T-codes like MIGO in the description.
        mentioned = sorted(
            c for c in tcode_vocab
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(c)}(?![A-Za-z0-9])", user_text)
        )
        gold_codes = {rec["target"]["primary_tcode"], *rec["target"]["related_tcodes"]}
        per_ticket.append({
            "ticket_id": tid,
            "max_ngram_overlap": round(worst_overlap, 3),
            "max_ngram_overlap_field": worst_field,
            "tcodes_mentioned_in_input": [c for c in mentioned if c in gold_codes],
            "primary_tcode_mentioned_in_input": rec["target"]["primary_tcode"] in mentioned,
        })

    audit.note(f"Leakage check passed for all {len(records)} tickets (hard assertions 1-5)")
    n_primary = sum(t["primary_tcode_mentioned_in_input"] for t in per_ticket)
    audit.note(
        f"Soft finding: the primary T-code is named in the free-text input for {n_primary}/{len(records)} tickets "
        f"(natural ticket wording, e.g. 'posting in MIGO'). Not masked; evaluate.py reports T-code scores "
        f"with and without these mentions."
    )
    return {
        "status": "passed",
        "hard_checks": [
            "input and target column sets are disjoint",
            "no target label ('Root Cause:', 'Priority:', ...) in any prompt",
            "no target text item >= 20 chars appears verbatim in the user prompt",
            f"<= {max_overlap:.0%} of each target field's {n}-word n-grams occur in the user prompt",
            "prompt template keys == schema keys; no ticket data in system prompt",
        ],
        "soft_findings_tcodes_in_free_text": per_ticket,
    }


def split_tickets(records: list[dict], seed: int, n_val: int, n_test: int, keep_rare: bool, audit: Audit) -> dict[str, list[dict]]:
    """Seeded split. Tickets carrying a label seen only once go to train (nothing else could teach it)."""
    forced: list[dict] = []
    if keep_rare:
        for field in ("sap_module", "issue_level", "priority"):
            counts = Counter(r["target"][field] for r in records)
            for rec in records:
                if counts[rec["target"][field]] == 1 and rec not in forced:
                    forced.append(rec)
                    audit.note(f"{rec['ticket_id']}: only ticket with {field}={rec['target'][field]!r} -> forced into train")
    pool = [r for r in records if r not in forced]
    random.Random(seed).shuffle(pool)
    if len(pool) < n_val + n_test:
        raise ValueError("Not enough tickets left for val/test after forcing rare labels into train")
    test, val, rest = pool[:n_test], pool[n_test : n_test + n_val], pool[n_test + n_val :]
    return {"train": forced + rest, "val": val, "test": test}


def attach_messages(record: dict) -> None:
    """Add the chat messages: system + user (from INPUT only) + assistant (target JSON)."""
    messages = build_messages(record["input"])
    messages.append({"role": "assistant", "content": json.dumps(record["target"], ensure_ascii=False)})
    record["messages"] = messages


def write_jsonl(path: Path, rows: list[dict], split: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps({"ticket_id": row["ticket_id"], "split": split, **{k: row[k] for k in ("input", "target", "messages")}}, ensure_ascii=False) + "\n")


def summarise_parsing(records: list[dict]) -> list[dict]:
    return [
        {
            "ticket_id": r["ticket_id"],
            "root_causes": len(r["target"]["probable_root_causes"]),
            "resolution_procedures": len(r["target"]["resolution_steps"]),
            "steps_per_procedure": [len(p["steps"]) for p in r["target"]["resolution_steps"]],
            "verification_steps": len(r["target"]["verification_steps"]),
            "escalation_conditions": len(r["target"]["escalation_trigger"]["conditions"]),
            "escalate_to": r["target"]["escalation_trigger"]["escalate_to"],
            "related_tcodes": len(r["target"]["related_tcodes"]),
            "target_json_chars": len(r["messages"][2]["content"]),
            "prompt_chars": len(r["messages"][0]["content"]) + len(r["messages"][1]["content"]),
        }
        for r in records
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=ROOT / "src" / "config.yaml", type=Path)
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    audit = Audit()

    df = load_and_drop_junk(ROOT / cfg["paths"]["raw_excel"], cfg["data"]["sheet_name"], audit)
    records = [build_record(row, audit) for _, row in df.iterrows()]
    for rec in records:
        attach_messages(rec)
    for label, count in audit.counters.items():
        audit.note(f"Normalisation '{label}': {count} cell(s) changed")

    leakage = check_leakage(records, cfg["data"]["leakage"], audit)

    split_cfg = cfg["data"]["split"]
    splits = split_tickets(records, cfg["seed"], split_cfg["n_val"], split_cfg["n_test"], split_cfg["force_rare_labels_to_train"], audit)
    out_dir = ROOT / cfg["paths"]["processed_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        write_jsonl(out_dir / f"{name}.jsonl", rows, name)
        audit.note(f"Wrote {name}.jsonl: {len(rows)} tickets -> {[r['ticket_id'] for r in rows]}")

    audit_doc = {
        "source": {"file": cfg["paths"]["raw_excel"], "sheet": cfg["data"]["sheet_name"], "rows": len(records)},
        "seed": cfg["seed"],
        "input_fields": list(INPUT_FIELDS),
        "output_fields": OUTPUT_FIELDS,
        "excluded_columns": EXCLUDED_COLUMNS,
        "cleaning_log": audit.events,
        "split": {name: [r["ticket_id"] for r in rows] for name, rows in splits.items()},
        "label_distribution": {
            field: dict(Counter(r["target"][field] for r in records)) for field in ("sap_module", "issue_level", "priority")
        },
        "label_distribution_by_split": {
            name: {field: dict(Counter(r["target"][field] for r in rows)) for field in ("sap_module", "issue_level", "priority")}
            for name, rows in splits.items()
        },
        "parsing_summary": summarise_parsing(records),
        "leakage_check": leakage,
    }
    (out_dir / "dataset_audit.json").write_text(json.dumps(audit_doc, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("Done. Audit written to %s", out_dir / "dataset_audit.json")


if __name__ == "__main__":
    main()
