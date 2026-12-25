"""Strict Pydantic schema for model outputs.

Every base and fine-tuned reply is validated against TicketAnalysis with
extra="forbid" and strict=True so type mismatches count as schema failures
instead of being silently coerced.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

IssueLevel = Literal["L1", "L2", "L3"]
Priority = Literal["Critical", "High", "Medium", "Low"]
SapModule = Literal["MM", "SD", "FI", "CO", "PP", "QM", "PM", "WM", "EWM", "Other"]

# SAP transaction codes: upper-case letters/digits, plus '.', '_', '/', '-'
# (e.g. ME21N, F.16, /SAPAPO/RRP3).
TCODE_PATTERN = r"^[A-Z0-9_/.\-]{2,20}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ResolutionProcedure(_Strict):
    """One alternative fix path (a 'Resolution N' column in the source sheet)."""

    title: str = Field(min_length=3)
    steps: list[str] = Field(min_length=1)


class EscalationTrigger(_Strict):
    escalate_to: Optional[str] = None  # None when the source text names no team
    conditions: list[str] = Field(min_length=1)


class TicketAnalysis(_Strict):
    """Target output. Field order matters: it is the order the model learns to emit."""

    sap_module: SapModule
    issue_level: IssueLevel
    priority: Priority
    probable_root_causes: list[str] = Field(min_length=1)
    primary_tcode: str = Field(pattern=TCODE_PATTERN)
    related_tcodes: list[str]
    resolution_category: str = Field(min_length=3)
    resolution_steps: list[ResolutionProcedure] = Field(min_length=1)
    verification_steps: list[str] = Field(min_length=1)
    escalation_trigger: EscalationTrigger
    resolution_status: str = Field(min_length=3)


OUTPUT_FIELDS: list[str] = list(TicketAnalysis.model_fields)
CLASSIFICATION_FIELDS = ("sap_module", "issue_level", "priority")


def summarise_validation_error(exc) -> list[dict]:
    """Flatten a pydantic ValidationError into [{field, kind, message}, ...].

    `kind` is "missing" for absent fields, "unexpected" for extra keys, and
    "invalid" for everything else (wrong type, bad enum value, too short...).
    """
    kinds = {"missing": "missing", "extra_forbidden": "unexpected"}
    return [
        {
            "field": ".".join(str(part) for part in err["loc"]),
            "kind": kinds.get(err["type"], "invalid"),
            "message": err["msg"],
        }
        for err in exc.errors()
    ]
