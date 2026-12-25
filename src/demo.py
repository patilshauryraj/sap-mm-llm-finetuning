"""CLI demo for running an SAP ticket through the base or fine-tuned model and validating its JSON.

Examples (from repo root):
    python src/demo.py --ticket-id MM-004                      # fine-tuned model on a dataset ticket
    python src/demo.py --ticket-id MM-004 --model base         # untouched base model
    python src/demo.py --ticket-id MM-004 --replay             # no GPU: show recorded Colab output
    python src/demo.py --interactive                           # enter a new ticket in the terminal
    python src/demo.py --ticket-file examples/new_ticket.json  # load a new ticket from JSON
    python src/demo.py --ticket-id MM-004 --dry-run            # print the prompt only
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from evaluate import extract_json, load_jsonl, validate_schema
from prompts import INPUT_FIELDS, build_messages

ROOT = Path(__file__).resolve().parents[1]


def find_dataset_ticket(cfg: dict, ticket_id: str) -> tuple[dict, str]:
    for split in ("train", "val", "test"):
        for row in load_jsonl(ROOT / cfg["paths"]["processed_dir"] / f"{split}.jsonl"):
            if row["ticket_id"].lower() == ticket_id.lower():
                return row, split
    sys.exit(f"Ticket {ticket_id!r} not found in data/processed/*.jsonl")


def ticket_from_prompts() -> dict:
    """Ask for the model-visible fields on stdin. Blank answers become 'Not provided'."""
    print("Enter the ticket fields (press Enter to skip a field).")
    ticket: dict = {}
    for column in INPUT_FIELDS:
        if column == "Pre-Conditions":
            print(f"{column} (one per line, blank line to finish):")
            lines = []
            while (line := input("  - ").strip()):
                lines.append(line)
            ticket[column] = lines
        else:
            default = {"Ticket ID": "NEW-001", "SAP Product & Version": "SAP S/4HANA 2021"}.get(column, "")
            ticket[column] = input(f"{column}{f' [{default}]' if default else ''}: ").strip() or default
    return ticket


def replay(cfg: dict, ticket_id: str, model_key: str) -> str:
    path = ROOT / cfg["paths"]["results_json"]
    if not path.exists():
        sys.exit(f"{path} not found. Run the Colab notebook first, or drop --replay.")
    results = json.loads(path.read_text(encoding="utf-8"))
    for group in ("test", "train_check"):
        for entry in results.get(group, []):
            if entry["ticket_id"].lower() == ticket_id.lower() and model_key in entry:
                return entry[model_key]["raw_output"]
    sys.exit(f"No recorded {model_key} output for {ticket_id}. Recorded: " + ", ".join(e["ticket_id"] for g in ("test", "train_check") for e in results.get(g, [])))


def run_model(cfg: dict, messages: list[dict], model_key: str) -> str:
    from inference import generate, load_model  # heavy imports only when needed

    adapter = None
    if model_key == "finetuned":
        adapter = ROOT / cfg["paths"]["adapter_dir"]
        if not (adapter / "adapter_config.json").exists():
            sys.exit(f"No adapter at {adapter}. Train in Colab and copy adapter/ here, or use --model base.")
    print(f"Loading {cfg['model']['name']} ({'with LoRA adapter' if adapter else 'base'}) ...", file=sys.stderr)
    model, tokenizer = load_model(cfg, adapter)
    print("Generating ...", file=sys.stderr)
    return generate(model, tokenizer, [messages], {**cfg["generation"], "batch_size": 1})[0]["raw_output"]


def show(raw: str) -> None:
    obj, strict = extract_json(raw)
    valid, errors = validate_schema(obj)
    print("=" * 72)
    if obj is None:
        print("Model reply could not be parsed as JSON. Raw reply:\n")
        print(raw)
    else:
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    print("=" * 72)
    print(f"JSON parsed : {'yes' if obj is not None else 'NO'}" + ("" if strict or obj is None else " (needed extraction from surrounding text)"))
    print(f"Schema valid: {'yes' if valid else 'NO'}")
    for err in errors[:12]:
        print(f"  - {err['kind']:<10} {err['field']}: {err['message']}")
    if len(errors) > 12:
        print(f"  ... and {len(errors) - 12} more")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--ticket-id", help="a ticket from data/processed (e.g. MM-004)")
    source.add_argument("--ticket-file", type=Path, help="JSON file with the input fields")
    source.add_argument("--interactive", action="store_true", help="enter a new ticket on the terminal")
    parser.add_argument("--model", choices=["finetuned", "base"], default="finetuned")
    parser.add_argument("--replay", action="store_true", help="show the output recorded in outputs/base_vs_finetuned_results.json (no model needed)")
    parser.add_argument("--dry-run", action="store_true", help="print the prompt and exit")
    parser.add_argument("--show-reference", action="store_true", help="also print the sheet's reference answer (dataset tickets only)")
    parser.add_argument("--config", type=Path, default=ROOT / "src" / "config.yaml")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))

    reference = None
    if args.ticket_id:
        row, split = find_dataset_ticket(cfg, args.ticket_id)
        ticket, reference = row["input"], row["target"]
        note = {"train": " (this ticket was in the TRAINING set; the fine-tuned model has seen its answer)", "val": " (validation set)", "test": " (held-out test ticket)"}[split]
        print(f"Ticket {row['ticket_id']}{note}", file=sys.stderr)
    elif args.ticket_file:
        ticket = json.loads(args.ticket_file.read_text(encoding="utf-8"))
    else:
        ticket = ticket_from_prompts()

    messages = build_messages(ticket)
    if args.dry_run:
        for m in messages:
            print(f"--- {m['role']} ---\n{m['content']}\n")
        return

    raw = replay(cfg, ticket["Ticket ID"], args.model) if args.replay else run_model(cfg, messages, args.model)
    print(f"\nModel: {args.model}" + (" (replayed from recorded results)" if args.replay else ""))
    show(raw)
    if args.show_reference and reference:
        print("\nReference answer from the sheet:\n" + json.dumps(reference, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
