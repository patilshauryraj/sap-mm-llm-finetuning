"""Shared prompt builder used by data prep, evaluation, and the CLI demo.

Keeping this in one file makes sure training, base inference, and fine-tuned
inference all see the exact same prompt format.
"""
from __future__ import annotations

# The only columns a model is ever allowed to see. Anything else in the sheet
# (T-codes, root cause, resolution text, priority...) is a prediction target.
INPUT_FIELDS: dict[str, str] = {
    # sheet column            -> label shown in the prompt
    "Ticket ID": "Ticket ID",
    "SAP Product & Version": "SAP Product & Version",
    "Problem Title": "Problem Title",
    "Detailed Description": "Detailed Description",
    "Error Message / Code": "Error Message / Code",
    "Pre-Conditions": "Pre-Conditions",
    "User Role": "User Role",
}

NOT_PROVIDED = "Not provided"

# The module list is spelled out (not just "MM") so that the base model is not
# handed the answer, and so both models get the same description of the format.
SYSTEM_PROMPT = """You are an SAP support analyst. You receive one incident ticket and must analyse it.

Reply with ONE JSON object and nothing else: no markdown fences, no commentary.
The JSON must use exactly these keys, in this order:

{
  "sap_module": "<one of: MM, SD, FI, CO, PP, QM, PM, WM, EWM, Other>",
  "issue_level": "<one of: L1, L2, L3>",
  "priority": "<one of: Critical, High, Medium, Low>",
  "probable_root_causes": ["<cause>", "..."],
  "primary_tcode": "<the main SAP transaction code involved>",
  "related_tcodes": ["<transaction code>", "..."],
  "resolution_category": "<short category label>",
  "resolution_steps": [{"title": "<fix approach>", "steps": ["<step>", "..."]}],
  "verification_steps": ["<check to confirm the fix>", "..."],
  "escalation_trigger": {"escalate_to": "<team, or null>", "conditions": ["<when to escalate>", "..."]},
  "resolution_status": "<who can resolve it, e.g. 'Resolvable at L1'>"
}

Transaction codes must be upper-case SAP T-codes. Do not invent extra keys."""

# Used only to make sure the template above and the Pydantic schema never drift.
TEMPLATE_KEYS = [
    "sap_module", "issue_level", "priority", "probable_root_causes",
    "primary_tcode", "related_tcodes", "resolution_category", "resolution_steps",
    "verification_steps", "escalation_trigger", "resolution_status",
]


def build_user_prompt(ticket: dict[str, str | list[str] | None]) -> str:
    """Render the model-visible ticket fields as a plain labelled block.

    `ticket` is keyed by the sheet column names in INPUT_FIELDS. Missing or
    empty values are rendered as "Not provided" so the format never changes.
    List values (pre-conditions) are rendered as bullet lines.
    """
    lines = ["Analyse this SAP ticket.", ""]
    for column, label in INPUT_FIELDS.items():
        value = ticket.get(column)
        if isinstance(value, (list, tuple)):
            value = [str(v).strip() for v in value if str(v).strip()]
            rendered = "\n" + "\n".join(f"- {v}" for v in value) if value else NOT_PROVIDED
        else:
            rendered = str(value).strip() if value and str(value).strip() else NOT_PROVIDED
        lines.append(f"{label}: {rendered}")
    return "\n".join(lines)


def build_messages(ticket: dict) -> list[dict[str, str]]:
    """System + user messages for one ticket (no assistant turn)."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(ticket)},
    ]
