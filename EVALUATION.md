# Evaluation Report: Base Model vs. QLoRA Fine-Tuned Model

**Short answer:** On this 9-ticket run, **QLoRA fine-tuning did not beat the untouched base model** on end-to-end scoring (`0.0%` vs `17.2%` overall on the 2 held-out test tickets).

**Why:** Every fine-tuned output dropped the base model's markdown fences and switched to the dataset's `L1` / `High` labels and compact JSON style, **but then got stuck in a greedy-decoding repetition loop inside a JSON array (`probable_root_causes` or `related_tcodes`) and hit `max_new_tokens=1800` before closing `}`.** Because `evaluate.py` does not try to repair truncated JSON, all 5 fine-tuned outputs failed parsing (`0.0%` schema compliance). The exact failure modes and fixes are in Section 6.

All numbers below come straight from running `python src/evaluate.py` on the raw Colab outputs in [`outputs/base_vs_finetuned_results.json`](outputs/base_vs_finetuned_results.json). Side-by-side raw generations are in [`outputs/sample_outputs.md`](outputs/sample_outputs.md) and per-ticket scores are in [`outputs/per_ticket_results.csv`](outputs/per_ticket_results.csv).

## 1. Evaluation Setup

To keep the comparison fair, I ran both models under identical settings on a Google Colab Tesla T4 GPU:

| Parameter | Base Model | Fine-Tuned Model |
|---|---|---|
| Model weights | `Qwen/Qwen2.5-1.5B-Instruct` (4-bit NF4, `float16` compute) | Same 4-bit base + LoRA adapter (`adapter/`) |
| Prompt template | `src/prompts.py` (exact same system + user prompt) | Identical |
| Decoding | Greedy (`do_sample=False`), `max_new_tokens=1800`, `repetition_penalty=1.0` | Identical |
| Random seed | `42` | `42` |
| Held-out test tickets | `MM-004`, `MM-005` (2 tickets) | `MM-004`, `MM-005` (2 tickets) |
| Training memorisation check | `MM-009`, `MM-008`, `MM-003` (3 tickets) | Same 3 training tickets |
| Scoring script | `src/evaluate.py` (offline, CPU-only, deterministic) | Identical |

### Dataset split (seed 42)
- **Train (6 tickets):** `MM-009`, `MM-008`, `MM-003`, `MM-006`, `MM-001`, `MM-002`
- **Validation (1 ticket):** `MM-007` (used only to watch validation loss per epoch)
- **Test (2 tickets):** `MM-004` (*No stock posting possible for this material*), `MM-005` (*Deficit of Stock for Material*)

`MM-009` is the only `Medium`-priority ticket in the 9-row sheet. I forced single-occurrence labels into `train` so the model sees `Medium` at least once, which leaves both test tickets `High` priority (see Section 7).

## 2. Scoring Rubric

Everything is computed automatically by [`src/evaluate.py`](src/evaluate.py) from raw generated text:

1. **JSON & Schema Validity (`src/schema.py`):**
   - **Strict JSON parse rate:** the whole reply is valid JSON with no markdown fences or extra text.
   - **Lenient JSON parse rate:** the first `{...}` block parses as JSON (no broken-JSON repair).
   - **Schema compliance rate:** passes strict Pydantic validation (`TicketAnalysis`, `extra="forbid"`, `strict=True`), logging every missing, unexpected, or invalid field.
2. **Classification (`sap_module`, `issue_level`, `priority`):**
   - Case-insensitive exact match: Accuracy, Macro Precision, Macro Recall, Macro F1 (over classes present in the reference).
   - Shown alongside a **Majority-Class Baseline** (always predicting `MM` / `L1` / `High`).
3. **SAP Transaction Codes (`primary_tcode`, `related_tcodes`):**
   - Exact match accuracy on `primary_tcode`.
   - Set-based Precision, Recall, and F1 over `{primary_tcode} U related_tcodes`.
   - **Unmentioned T-code Recall:** recall on ground-truth T-codes that do *not* appear anywhere in the input text, so copying `MIGO` from the ticket description does not get counted as SAP knowledge.
4. **Free-Text & Multi-Step Content (`probable_root_causes`, `resolution_steps`, `verification_steps`, `escalation_trigger`, `resolution_category`, `resolution_status`):**
   - Each section is the equal-weight mean of three lexical scores:
     - **ROUGE-L F1** over word tokens,
     - **Gold-keyword recall** (share of non-stopword reference tokens present in the prediction),
     - **Item coverage** (share of reference items/steps matched by at least one predicted item with ROUGE-L F1 >= `0.35`).
5. **Overall Score & Per-Ticket Verdict:**
   - `overall` = mean of 5 equal-weight components: `classification`, `tcodes (F1)`, `root_cause`, `resolution`, and `supporting` (mean of verification, escalation, category, status).
   - **Verdict rules:**
     - **Correct:** schema valid **and** all 3 classification fields right **and** `overall >= 0.60`
     - **Incorrect:** unparseable JSON **or** `overall < 0.30`
     - **Partially Correct:** everything else

## 3. Headline Results: Held-Out Test Set (`n = 2`)

Note on sample size: with `n = 2` test tickets, **1 ticket swings every percentage by 50 points**. Read these as what happened on these two tickets, not as a statistical accuracy claim.

| Metric | Base Model | Fine-Tuned Model | Delta (FT - Base) | Majority-Class Baseline |
|---|---|---|---|---|
| JSON parse rate (strict) | 0.0% | 0.0% | +0.0 pp | - |
| JSON parse rate (lenient) | 100.0% | 0.0% | -100.0 pp | - |
| Schema compliance rate | 100.0% | 0.0% | -100.0 pp | - |
| `sap_module` Accuracy / Macro F1 | 100.0% / 100.0% | 0.0% / 0.0% | -100.0 pp | 100.0% / 100.0% |
| `issue_level` Accuracy / Macro F1 | 0.0% / 0.0% | 0.0% / 0.0% | +0.0 pp | 100.0% / 100.0% |
| `priority` Accuracy / Macro F1 | 0.0% / 0.0% | 0.0% / 0.0% | +0.0 pp | 100.0% / 100.0% |
| `primary_tcode` Accuracy | 0.0% | 0.0% | +0.0 pp | - |
| T-code Set F1 (mean / ticket) | 13.3% | 0.0% | -13.3 pp | - |
| T-code Recall (codes NOT in input) | 0.0% | 0.0% | +0.0 pp | - |
| Root-cause text score | 9.7% | 0.0% | -9.7 pp | - |
| Resolution text score | 9.4% | 0.0% | -9.4 pp | - |
| Verification text score | 7.3% | 0.0% | -7.3 pp | - |
| Escalation text score | 10.1% | 0.0% | -10.1 pp | - |
| **Overall ticket score (mean)** | **17.2%** | **0.0%** | **-17.2 pp** | - |

## 4. Per-Ticket Breakdown

### 4.1 Held-Out Test Tickets (`n = 2`)

| Ticket | Model | Verdict | Overall | Schema | Module / Level / Priority / Primary T-Code | T-Code F1 | Root Cause | Resolution | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| `MM-004` | Base | **Incorrect** | 0.15 | Pass | Y / N / N / N | 0.00 | 0.08 | 0.11 | 245 |
| `MM-004` | Fine-Tuned | **Incorrect** | 0.00 | Fail | N / N / N / N *(unclosed JSON)* | 0.00 | 0.00 | 0.00 | 1800 *(hit cap)* |
| `MM-005` | Base | **Incorrect** | 0.19 | Pass | Y / N / N / N | 0.27 | 0.12 | 0.08 | 309 |
| `MM-005` | Fine-Tuned | **Incorrect** | 0.00 | Fail | N / N / N / N *(unclosed JSON)* | 0.00 | 0.00 | 0.00 | 1800 *(hit cap)* |

### 4.2 Training-Set Check (`n = 3`, Memorisation Check Only)

I also ran both models on 3 seen training tickets (`MM-009`, `MM-008`, `MM-003`) to check whether the truncation loop only happened on unseen tickets. It happened on every training ticket too—all 3 hit `max_new_tokens=1800`.

| Ticket | Model | Verdict | Overall | Schema | Module / Level / Priority / Primary T-Code | T-Code F1 | Root Cause | Resolution | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| `MM-009` | Base | **Incorrect** | 0.26 | Pass | Y / N / Y / Y | 0.14 | 0.18 | 0.15 | 242 |
| `MM-009` | Fine-Tuned | **Incorrect** | 0.00 | Fail | N / N / N / N *(unclosed JSON)* | 0.00 | 0.00 | 0.00 | 1800 *(hit cap)* |
| `MM-008` | Base | **Incorrect** | 0.12 | Pass | Y / N / N / N | 0.00 | 0.02 | 0.04 | 203 |
| `MM-008` | Fine-Tuned | **Incorrect** | 0.00 | Fail | N / N / N / N *(unclosed JSON)* | 0.00 | 0.00 | 0.00 | 1800 *(hit cap)* |
| `MM-003` | Base | **Incorrect** | 0.21 | Pass | Y / N / N / N | 0.00 | 0.29 | 0.13 | 205 |
| `MM-003` | Fine-Tuned | **Incorrect** | 0.00 | Fail | N / N / N / N *(unclosed JSON)* | 0.00 | 0.00 | 0.00 | 1800 *(hit cap)* |

*(Base model train-check summary: `100%` lenient JSON / schema compliance, `19.8%` mean overall score, `0.0%` unmentioned T-code recall. Fine-tuned model: `0.0%` across all metrics due to unclosed JSON.)*

## 5. Training Dynamics (Colab T4 Run)

From [`outputs/training_log.json`](outputs/training_log.json) and `meta.training` in [`outputs/base_vs_finetuned_results.json`](outputs/base_vs_finetuned_results.json):

| Metric | Value |
|---|---|
| GPU & training wall time | Tesla T4, `1.3 min` (`75.5 s`, 24 optimiser steps) |
| Trainable / total parameters | `18,464,768` / `1,562,179,072` (`1.18%`) |
| `max_length` used (zero truncation) | `2048` tokens |
| Library versions | `transformers 4.56.2`, `trl 0.22.2`, `peft 0.17.1`, `bitsandbytes 0.51.0`, `torch 2.14.1+cu130` |
| Aggregate training loss | `1.3596` |

| Epoch | Step | Last Train Loss | Val Loss (`MM-007`) | Val Mean Token Acc |
|---:|---:|---:|---:|---:|
| 1.0 | 3 | 1.9616 | 1.8074 | 60.7% |
| 2.0 | 6 | 1.6547 | 1.7004 | 61.2% |
| 3.0 | 9 | 1.5308 | 1.6042 | 63.0% |
| 4.0 | 12 | 1.3277 | 1.5803 | 63.3% |
| 5.0 | 15 | 1.0864 | 1.5728 | 63.9% |
| 6.0 | 18 | 1.1018 | 1.5752 | 63.1% |
| 7.0 | 21 | 0.9945 | 1.5716 | 63.5% |
| 8.0 | 24 | 1.0329 | 1.5717 | 63.5% |

**What the curve shows:** training itself was stable—no `NaN`s and `grad_norm` stayed between `0.62` and `1.04`. Validation loss improved through **Epoch 5** (`1.807 -> 1.573`) and then went completely flat (`1.572` through Epoch 8) while train loss kept dropping, which is standard overfitting on 6 examples.

## 6. Error Analysis: Where Fine-Tuning Helped, Where It Failed, and Why

### 6.1 Base model behavior
- **Good at structure:** `Qwen2.5-1.5B-Instruct` returned valid, schema-compliant JSON on **5/5 tickets** once the ```` ```json ```` fences were stripped (`0%` strict, `100%` lenient, `100%` schema compliance), staying short (`203-309` tokens).
- **Weak on SAP specifics and support-tier labels:**
  - Guessed `issue_level: "L2"`, `priority: "Medium"`, and `escalate_to: "Technical Support"` on every single ticket (`0%` accuracy on `issue_level` and `priority` on test).
  - Made up non-T-codes: `primary_tcode: "MM"` on `MM-004` and `MM-008`, `related_tcodes: ["MIGO", "MM", "MMI"]` on `MM-009`, and put error message code `ME053` into `related_tcodes` on `MM-003`.
  - Scored **0.0% recall on unmentioned T-codes** across all 5 tickets: the only valid gold T-codes it returned (`MIGO`, `MB1A`) were already in the input text.

### 6.2 Inside the fine-tuned outputs (reading the prefix before truncation)
Reading the raw text before the 1800-token cutoff shows both what the adapter picked up and where it broke:

1. **What fine-tuning *did* learn before looping:**
   - **No markdown wrapper:** dropped ```` ```json ```` on **5/5** tickets and started straight with compact single-line JSON: `{"sap_module": "MM", "issue_level": "L1", "priority": "High", ...`.
   - **Dataset labels:** moved every ticket from `L2` / `Medium` to `L1` / `High` (right on `MM-004`, `MM-005`, `MM-008`, and `MM-003`, though it also predicted `High` on `MM-009` whose true label is `Medium`—majority-class bias even on a seen training row).
   - **Better opening T-codes and phrasing:** on `MM-003` (train) it switched `primary_tcode` from `MM02` to `ME51N`; on `MM-009` (train) it wrote 6 specific storage-location root causes; on `MM-004` (test) it stopped outputting `"MM"` as a T-code and emitted real MM T-codes (`MB51`, `MRBR`, `ME21N`, `ME22N`), though it still missed the gold `MIGO`/`OMS2`/`MM03`/`OMJJ`.

2. **Where every fine-tuned output got stuck (1800 tokens, unclosed JSON):**
   All 5 fine-tuned replies entered an infinite greedy repetition loop inside an array and never got to `resolution_steps`, `verification_steps`, `escalation_trigger`, or `}`:

   | Ticket | Split | Field where loop started | Repeating pattern |
   |---|---|---|---|
   | `MM-004` | test | `related_tcodes` | `"ME21N", "ME22N", "ME21N", "ME22N", ...` |
   | `MM-005` | test | `probable_root_causes` | Alternating two near-identical sentences about `restricted-use (RU)` / `unrestricted-use (RU)` |
   | `MM-009` | train | `related_tcodes` | `"ME21N", "ME22N", "ME23N", "ME21N", "ME22N", "ME23N", ...` |
   | `MM-008` | train | `probable_root_causes` | Cycling 4 clauses: `"PO amendment"` -> `"PO cancellation"` -> `"PO void"` -> `"PO reversal"` |
   | `MM-003` | train | `related_tcodes` | `"MRBR", "MRBR", "MRBR", ...` |

3. **Why the loop happened:**
   - **No repetition damping (`do_sample=False`, `repetition_penalty=1.0`):** in `config.yaml`, I lowered Qwen2.5's default `repetition_penalty` (`1.05`) down to `1.0` because I worried it might hurt repeated JSON keys. Without any penalty, once greedy decoding enters a 1-3 item cycle inside a list, nothing pushes it to emit `]`.
   - **Over-training dense list-heavy JSON on 6 rows:** the reference targets are 2,200-5,140 chars of compact JSON with long arrays (up to 12 T-codes and 8 root causes). Training for 8 epochs (`lr=2e-4`) past the Epoch 5 validation plateau over-weighted array continuation (`", "`) relative to closing the bracket (`"]"`).
   - **1.5B 4-bit capacity:** smaller models are noticeably more prone to greedy degeneration on long arrays when fine-tuned aggressively on tiny datasets.

4. **What I'd change in the next run:**
   - Keep `repetition_penalty` at `1.05-1.10` (or add `no_repeat_ngram_size: 4` / mild sampling `temperature=0.2, top_p=0.9`) for both models.
   - Use **JSON-schema constrained decoding** (`outlines` / `xgrammar` with `maxItems` limits on arrays) so infinite list loops cannot happen.
   - Stop at **4-5 epochs** (where validation loss flattened out) with a lower learning rate (`1e-4`) and small weight decay (`0.01`).

## 7. Things I Noticed About the 9-Ticket Dataset Itself

These limits come from the Excel sheet itself and apply regardless of the decoding loop:

1. **Tiny sample (`n = 9`, `n_test = 2`):** 1 test ticket moves every percentage by 50 points. High variance and overfitting are unavoidable on 6 training rows.
2. **Almost constant classification labels:** all 9 rows are `SAP Module = MM` and `Issue Level = L1`; `Priority` is 8 `High` and 1 `Medium`. A dumb majority-class baseline scores 100% on the test split, so classification accuracy alone proves very little here.
3. **Topic split:** `MM-001`, `MM-002`, and `MM-003` are all master-data block tickets (all in train), while `MM-004` (material type stock posting) and `MM-005` (deficit of stock) are inventory management errors.
4. **Long multi-path reference answers:** ground truth has 4-5 alternative fix procedures (2,200-5,100 JSON chars) and up to 13 T-codes. ROUGE-L / keyword overlap penalizes shorter valid answers and cannot tell whether a plausible-sounding SAP step is actually safe.
5. **Inconsistent `Primary T-Code` convention:** e.g. `MM-001` (*Vendor is blocked for payment*) lists `ME21N` even though the fix is in `BP`/`FBL1N`, and `MM-003` listed two codes (`ME51N,ME21N`).
6. **Empty `SAP OSS Notes / KB` column:** 100% NaN across all 9 rows, so note citation cannot be trained or tested.
7. **T-codes mentioned in input text:** 5 of 9 tickets mention their primary T-code in the description or pre-conditions (e.g. `MIGO` in `MM-005`). That is why `evaluate.py` reports recall on *unmentioned* T-codes separately.

## 8. How More Data and RAG Would Improve This

- **Scale to 500-5,000 curated tickets** across multiple SAP modules (`MM`, `FI`, `SD`, `PP`, `WM/EWM`), tiers (`L1`-`L3`), and priorities (`Critical`-`Low`). That enables stratified splits, k-fold CV, and meaningful macro-F1.
- **Pair fine-tuning with RAG over SAP OSS Notes and resolved tickets:** retrieve relevant notes, SPRO paths, and past resolutions at inference time so T-codes and steps are grounded in verified docs rather than memorized weights.
- **Move up to a 7B-8B base model** once the dataset is large enough to support it—larger instruct models handle long structured JSON with far less repetition collapse.
- **Add deterministic guardrails:** schema-constrained decoding with bounded array sizes, checking predicted T-codes against SAP's `TSTC` table, and keeping human review before any L1/L2 action or config change is run.
- **Improve evaluation:** pair automated scoring with SAP SME grading on a stratified sample (and an LLM judge calibrated against SME scores), tracking unsafe advice separately.
