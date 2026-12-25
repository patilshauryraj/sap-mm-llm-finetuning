# Fine-Tuning an Open-Source LLM on SAP MM Tickets (QLoRA Prototype)

I built this project to test whether QLoRA fine-tuning an open-source LLM (`Qwen/Qwen2.5-1.5B-Instruct`) on the 9 supplied SAP MM incident tickets actually improves structured ticket analysis compared to the untouched base model, measured with one shared scoring script.

**Current status:** Data prep, leakage checks, 17 offline unit tests, Colab T4 QLoRA training (`adapter/`), and comparative evaluation (`outputs/`, [`EVALUATION.md`](EVALUATION.md)) are all done and committed.

**Main takeaway:** On this 9-ticket run, fine-tuning **did not beat the base model** on end-to-end scoring (`0.0%` vs `17.2%` overall on the 2 held-out test tickets). The adapter did learn to drop markdown fences and switch to the dataset's `L1` / `High` labels, but under greedy decoding with `repetition_penalty=1.0` it got stuck in a repetition loop inside JSON arrays and hit `max_new_tokens=1800` before closing `}`. Full numbers and root-cause notes are in [`EVALUATION.md`](EVALUATION.md).

With only 9 tickets total, this repo is meant to demonstrate the pipeline and evaluation setup rather than produce a model ready for real support traffic.

## Contents
1. [What it does](#what-it-does)
2. [Project layout](#project-layout)
3. [Setup and how to run it](#setup-and-how-to-run-it)
4. [Data preparation and leakage checks](#data-preparation-and-leakage-checks)
5. [Model and training setup](#model-and-training-setup)
6. [How evaluation works](#how-evaluation-works)
7. [CLI demo](#cli-demo)
8. [Results](#results)
9. [Design Decisions, Limitations & How I'd Scale This](#design-decisions-limitations--how-id-scale-this)
10. [Troubleshooting](#troubleshooting)

## What it does

**Input** (only the columns available when a ticket comes in): ticket ID, SAP product/version, problem title, detailed description, error message/code, pre-conditions, user role.

**Output** (strict JSON validated with Pydantic in [`src/schema.py`](src/schema.py)):

| Field | Type | Meaning |
|---|---|---|
| `sap_module`, `issue_level`, `priority` | enum | classification |
| `probable_root_causes` | list[str] | likely causes |
| `primary_tcode`, `related_tcodes` | str, list[str] | SAP transaction codes |
| `resolution_category` | str | short label |
| `resolution_steps` | list[{title, steps[]}] | alternative fix paths with ordered steps |
| `verification_steps` | list[str] | checks to confirm the fix worked |
| `escalation_trigger` | {escalate_to, conditions[]} | who to escalate to and when |
| `resolution_status` | str | e.g. `"Resolvable at L1"` |

## Project layout

```
sap-llm-finetuning/
├── data/
│   ├── raw/SAP tickets sample dataset.xlsx     # original sheet, untouched
│   └── processed/                              # train.jsonl, val.jsonl, test.jsonl, dataset_audit.json
├── src/
│   ├── config.yaml        # model, LoRA/QLoRA params, seed, paths, eval thresholds
│   ├── schema.py          # strict Pydantic output schema
│   ├── prompts.py         # system prompt + ticket formatter shared by prep, eval, and demo
│   ├── prepare_data.py    # cleans Excel, runs leakage assertions, writes JSONL splits + audit
│   ├── evaluate.py        # scores base vs fine-tuned outputs and writes reports
│   ├── inference.py       # model loader + greedy generation helper
│   └── demo.py            # CLI demo with schema validation
├── notebooks/train_and_evaluate_colab.ipynb    # Colab T4 notebook: trains adapter + runs both models
├── tests/test_pipeline.py                      # 17 offline unit tests
├── examples/new_ticket.json                    # sample unseen ticket for the demo
├── adapter/               # saved QLoRA adapter weights + tokenizer from the Colab T4 run
├── outputs/               # raw Colab generations + evaluate.py reports and CSV
├── EVALUATION.md          # scoring rubric, real Colab metrics, and error analysis
├── requirements.txt / requirements-cpu.txt
└── README.md
```

## Setup and how to run it

I split the workflow between my laptop (CPU-only for data prep, tests, and scoring) and Google Colab (free T4 GPU for training and inference).

### 1. Local: prepare data and run tests

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-cpu.txt

python src/prepare_data.py           # writes data/processed/*.jsonl + dataset_audit.json
python -m pytest -q                  # runs 17 offline tests
```

`prepare_data.py` is deterministic (seed 42) and the generated files are already committed.

### 2. Colab: train and generate (needs a GPU)

1. Open `notebooks/train_and_evaluate_colab.ipynb` in Colab and switch to **Runtime -> T4 GPU**.
2. Either set `REPO_URL` in section 3 to clone this repo, or leave it blank and upload `train.jsonl`, `val.jsonl`, `test.jsonl`, and `config.yaml` when prompted.
3. Run all cells. It trains the LoRA adapter, runs both the base model and the fine-tuned model on the same test tickets, and downloads `sap_finetune_artifacts.zip`.
4. Unzip that archive into the repo root so `adapter/` and `outputs/base_vs_finetuned_results.json` sit next to `src/`.

### 3. Local: score the outputs

```bash
python src/evaluate.py
```

This reads `outputs/base_vs_finetuned_results.json` and writes `evaluation_metrics.json`, `per_ticket_results.csv`, `evaluation_report.md`, and `sample_outputs.md` into `outputs/`. The results from my Colab run are already recorded in [`EVALUATION.md`](EVALUATION.md).

If you have a local GPU, `python src/evaluate.py --generate` can run both models locally instead of Colab (requires `requirements.txt` and `adapter/`).

## Data preparation and leakage checks

[`src/prepare_data.py`](src/prepare_data.py) prints every cleaning step and saves the same log to `data/processed/dataset_audit.json`.

| Sheet quirk | What `prepare_data.py` does |
|---|---|
| 11 trailing columns (`\xa0` through `\xa0.10`) | Checks that every cell is just a non-breaking space, then drops them |
| `SAP OSS Notes / KB` | Checks it is 100% NaN and drops it (so the model cannot learn OSS note citations from this sheet) |
| `Verified By`, `Frequency`, `Resolve Time (mins)`, `Additional Notes` | Dropped from both input and output: post-resolution metadata, mixed formats (`'30 MIN'` vs `55`), or notes that repeat the fix |
| `" MM"`, trailing spaces in titles, extra spaces in `Escalation Trigger` | Trimmed and collapsed (per-column counts logged) |
| `SAP S/4 HANA 2021` vs `SAP S/4HANA 2021` | Standardized to `SAP S/4HANA 2021` (3 cells) |
| `Resolution 1` to `Resolution 5` with `Step n:` markers, glued sentences (`BP.Enter`), and 2 rows where `Resolution 5` is NaN | Parsed into `{title, steps[]}`; NaN cells skipped. Cells that start straight at `Step 1:` get `"Resolution path N"` instead of a made-up title |
| Glued numbered root causes (`1....2....`) and inline bullets (`...BP.- Next`) | Split into clean string lists |
| `Primary T-Code` = `ME51N,ME21N` (`MM-003`) | Keeps `ME51N` as primary and moves `ME21N` into `related_tcodes` |
| Escalation text with or without an `"Escalate to X if:"` header | Split into `escalate_to` (or `null`) and `conditions[]` |

Split with seed 42: **6 train / 1 val / 2 test**.

| Split | Tickets |
|---|---|
| train | `MM-009`, `MM-008`, `MM-003`, `MM-006`, `MM-001`, `MM-002` |
| val | `MM-007` |
| test | `MM-004` (No stock posting possible), `MM-005` (Deficit of stock) |

`MM-009` is the only `Medium`-priority ticket in the sheet, so I forced single-occurrence labels into `train` so the model sees `Medium` at least once. That leaves the 2-ticket test split all `High`, which I call out in [`EVALUATION.md`](EVALUATION.md).

### Automated leakage check

Inputs are built strictly from a 7-column whitelist. `check_leakage()` then asserts on every ticket that:
1. input columns and target columns do not overlap;
2. no target label (`Root Cause:`, `Priority:`, `Primary T-Code:`, etc.) appears in the prompt;
3. no target text item (>= 20 chars) appears verbatim in the prompt;
4. at most 50% of any target field's 6-word n-grams appear in the prompt (actual max observed: `1.6%`);
5. the prompt template keys match `schema.py` and the system prompt has no ticket data.

`tests/test_pipeline.py` verifies these assertions actually fail if a root cause or target label is injected into a prompt.

**Why I did not mask T-codes in free text:** real tickets naturally mention the screen the user was on (for example, `"posting in MIGO"`). That happens for 5 of 9 tickets. Instead of redacting them (which would also mangle phrases like `"business partner (BP)"`), I logged them in the audit and added a separate metric in `evaluate.py` for T-code recall on codes **not** mentioned in the input.

## Model and training setup

All settings live in [`src/config.yaml`](src/config.yaml).

| Setting | Value | Why I picked it |
|---|---|---|
| Base model | `Qwen/Qwen2.5-1.5B-Instruct` | Fits easily on a free Colab T4, already instruction-tuned for JSON output, ships a chat template, Apache-2.0 license |
| Quantization | QLoRA: 4-bit NF4 + double quant, `fp16` compute | T4 does not support `bf16`; 4-bit keeps VRAM low while training only the adapter |
| LoRA | `r=16`, `alpha=32`, `dropout=0.05`, all attention + MLP projections | Standard capacity for learning format + domain phrasing without updating all 1.5B weights |
| Epochs / batch | 8 epochs, batch 1 x grad-accum 2 (24 steps) | Needed multiple passes over 6 examples; val loss logged every epoch to watch overfitting |
| LR / optimizer | `2e-4`, cosine schedule, 10% warmup, `paged_adamw_8bit` | Standard QLoRA starting point |
| Loss masking | `completion_only_loss=True` | Compute loss only on the JSON reply, not the system prompt or input ticket |
| Decoding | Greedy, `max_new_tokens=1800`, `repetition_penalty=1.0` | Reproducible across runs; in hindsight `1.0` caused array loops (see `EVALUATION.md`) |
| Seed | `42` | Fixed across split, training, and inference |

Only the LoRA adapter (`adapter/`, ~70.5 MB) is saved. The notebook reloads `adapter/` from disk before running fine-tuned inference, and loads both models in the same 4-bit format so the adapter is the only variable.

## How evaluation works

Full rubric and results are in [`EVALUATION.md`](EVALUATION.md). Both models get identical prompts and decoding and are scored by the same offline script:

- **JSON / schema validity:** strict JSON parse rate, lenient parse rate (strips markdown fences/preamble, no repair), and strict Pydantic compliance (`src/schema.py`) with exact missing/invalid/unexpected fields.
- **Classification (`sap_module`, `issue_level`, `priority`):** accuracy and macro precision/recall/F1 next to a **majority-class baseline**.
- **T-codes:** `primary_tcode` accuracy, set P/R/F1 over primary + related codes, and recall on codes not mentioned in the input text.
- **Text sections (root cause, resolution, verification, escalation):** mean of ROUGE-L F1, gold-keyword recall, and item coverage (a reference item counts as covered if any predicted item hits ROUGE-L F1 >= `0.35`).
- **Per-ticket verdict:** `Correct`, `Partially Correct`, or `Incorrect` using the thresholds in `src/config.yaml`.

## CLI demo

```bash
# fine-tuned model on a dataset ticket (needs adapter/ + GPU; CPU works but is slow)
python src/demo.py --ticket-id MM-004 --show-reference

# same ticket on the untouched base model
python src/demo.py --ticket-id MM-004 --model base

# no GPU: replay the output recorded in Colab
python src/demo.py --ticket-id MM-004 --replay

# test on a new ticket from JSON or interactively
python src/demo.py --ticket-file examples/new_ticket.json
python src/demo.py --interactive

# inspect the exact prompt sent to the model
python src/demo.py --ticket-id MM-004 --dry-run
```

The demo prints the parsed JSON (or raw output if parsing failed) followed by the Pydantic validation result. If you pass a training ticket ID, it prints a warning so training memorization is not mistaken for generalization.

## Results

Summary on the 2 held-out test tickets (`MM-004`, `MM-005`) from `python src/evaluate.py` (full tables and raw outputs in [`EVALUATION.md`](EVALUATION.md) and [`outputs/sample_outputs.md`](outputs/sample_outputs.md)):

| Metric (Held-Out Test, `n = 2`) | Base Model | Fine-Tuned Model | Majority Baseline |
|---|---:|---:|---:|
| Lenient JSON parse / Schema compliance | 100.0% / 100.0% | 0.0% / 0.0% | - |
| `sap_module` / `issue_level` / `priority` accuracy | 100% / 0% / 0% | 0% / 0% / 0% *(unclosed JSON)* | 100% / 100% / 100% |
| T-code Set F1 / Unmentioned T-code recall | 13.3% / 0.0% | 0.0% / 0.0% | - |
| Root-cause / Resolution text score | 9.7% / 9.4% | 0.0% / 0.0% | - |
| **Overall ticket score (mean)** | **17.2%** | **0.0%** | - |

## Design Decisions, Limitations & How I'd Scale This

### Why `Qwen2.5-1.5B-Instruct` + QLoRA
- **Fits a free Colab T4 (16 GB, fp16 only):** training took `1.3 min` for 8 epochs, making it practical to iterate and reproduce.
- **Instruct base model:** starting from an instruct checkpoint gives the base model a fair shot at following the JSON schema, so the comparison measures what fine-tuning actually adds.
- **LoRA over full fine-tuning:** updating all 1.5B parameters on 6 examples would just memorize them. A low-rank adapter (`1.18%` trainable params) keeps the footprint small and easy to swap.
- **Trade-off:** a 1.5B model has weaker SAP domain knowledge and degrades faster on long structured arrays than a 7B/8B model.

### How I prevented data leakage
Whitelisted 7 input columns, excluded 4 post-resolution/advice columns, ran 5 hard assertions on every ticket (column disjointness, forbidden labels, verbatim containment, 6-gram overlap, schema sync), tested those assertions with negative unit tests, and separated unmentioned T-code recall during scoring.

### What the 9-ticket dataset limits before training even starts
- **Almost no label diversity:** all 9 tickets are `MM` and `L1`; priority is 8 `High` and 1 `Medium`. Always guessing `MM / L1 / High` gets 100% on the test split, so I report the majority baseline beside the models.
- **2 test tickets = 50 percentage points per ticket:** none of these percentages are statistically meaningful estimates.
- **Topic skew:** `MM-001`, `MM-002`, and `MM-003` are all master-data block tickets (all landed in train), while `MM-004` and `MM-005` are inventory posting/stock deficit errors.
- **Long multi-path ground truth:** each row has 4-5 alternative fix procedures (2,225-5,140 JSON chars) and up to 13 T-codes, so lexical metrics under-score shorter valid answers.
- **Loose `Primary T-Code` labeling:** e.g. `MM-001` (*Vendor is blocked for payment*) lists `ME21N` rather than `BP`/`FBL1N`.
- **Empty `SAP OSS Notes / KB`:** 100% NaN, so there is nothing to train note citations on.

### What actually failed in the Colab run
- **Base model (`17.2%` overall on test):** valid schema on 5/5 tickets once markdown fences are stripped (203-309 tokens), but always guessed `L2` / `Medium`, invented fake T-codes (`"MM"`, `"MMI"`, `"ME053"`), and scored `0.0%` recall on unmentioned T-codes.
- **Fine-tuned model (`0.0%` overall on test and train-check):** dropped the markdown fences and switched to `L1` / `High` right away, **but** entered a greedy repetition loop inside `related_tcodes` or `probable_root_causes` on all 5 tickets and hit `max_new_tokens=1800` before closing `}`. Validation loss on `MM-007` had already flattened out at Epoch 5 (`1.573`).
- **What I'd fix next:** restore `repetition_penalty=1.05-1.10` (or light sampling), add JSON-schema constrained decoding with `maxItems` caps, and stop at 4-5 epochs with `lr=1e-4`. See [`EVALUATION.md`](EVALUATION.md#6-error-analysis-where-fine-tuning-helped-where-it-failed-and-why) for the per-ticket breakdown.

### How I'd scale this with 500-5,000 tickets + RAG
- **More tickets across modules, levels, and priorities:** with 500-5,000 tickets across `MM`, `FI`, `SD`, `PP`, and `WM/EWM`, classification becomes real, splits can be stratified, and k-fold CV replaces a 2-ticket test set. At that scale I would also test a 7B-8B model with QLoRA and compare a lightweight classifier head for module/level/priority.
- **RAG over SAP OSS Notes and resolved tickets:** retrieve matching OSS Notes, SPRO paths, and past resolutions at query time so T-codes and steps are grounded in actual docs instead of parametric memory, while fine-tuning focuses on structure and triage style.
- **Guardrails on output:** constrained decoding against the Pydantic schema to guarantee valid JSON, checking predicted T-codes against SAP's `TSTC` table to block hallucinated codes, and keeping human review before any L1/L2 action runs.
- **Better evaluation and ops:** SME grading on a sample (plus an LLM judge calibrated to SME scores), tracking unsafe advice as its own metric, and PII scrubbing before training on real tickets.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Notebook `No GPU` error | Runtime -> Change runtime type -> T4 GPU |
| Colab asks to restart after `pip install` | Restart the runtime, then run from section 3 |
| `loss: nan` during training | `fp16` overflow: lower `learning_rate` to `1e-4` in `config.yaml` |
| CUDA OOM | Set `generation.batch_size: 1` in `config.yaml` |
| `evaluate.py`: "No results file" | Unzip the Colab archive into the repo root |
| `evaluate.py`: "do not match test.jsonl" | `prepare_data.py` was re-run with different settings after Colab; re-run the notebook |
| `demo.py`: "No adapter" | Copy `adapter/` from the Colab zip, or use `--model base` / `--replay` |
