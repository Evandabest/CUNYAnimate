"""Approved-evidence boundary for CA-204 storyboard planners."""

from hashlib import sha256
import json
from pathlib import Path
from typing import Protocol

from jsonschema import Draft202012Validator, FormatChecker

from .storyboard import (
    OutputBudget, PlanningError, PlanningResult, canonical_json, validate_and_freeze,
)

MAX_QUESTION_CHARS = 20_000  # matches the service's preview bound (CA-701)
MAX_EXCERPTS = 12
MAX_EXCERPT_CHARS = 2400
MAX_EVIDENCE_CHARS = 12000

_contracts = Path(__file__).resolve().parents[3] / "packages/contracts/schemas/v1"
_evidence_schema = json.loads((_contracts / "approved-evidence.schema.json").read_text(encoding="utf-8"))
# Accept a structurally valid empty preview at this boundary to return a typed outcome.
_evidence_schema["properties"]["excerpts"]["minItems"] = 0
_EVIDENCE_VALIDATOR = Draft202012Validator(_evidence_schema, format_checker=FormatChecker())


class StoryboardPlanner(Protocol):
    def plan(
        self, approved_evidence: dict, question: str, budget: OutputBudget,
        *, processing_permitted: bool = False,
    ) -> PlanningResult: ...


def prepare_evidence(approved_evidence: dict, question: str) -> tuple[list[dict], dict[str, dict]] | PlanningError:
    if (
        not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_CHARS
        or not _EVIDENCE_VALIDATOR.is_valid(approved_evidence)
        or question != approved_evidence["question"]
    ):
        return PlanningError("invalid_evidence")

    excerpts = approved_evidence["excerpts"]
    if (
        len(excerpts) > MAX_EXCERPTS
        or any(len(excerpt["text"]) > MAX_EXCERPT_CHARS for excerpt in excerpts)
        or sum(len(excerpt["text"]) for excerpt in excerpts) > MAX_EVIDENCE_CHARS
    ):
        return PlanningError("invalid_evidence")

    sources = {}
    provider_excerpts = []
    seen = set()
    for excerpt in excerpts:
        if not excerpt["text"].strip():
            continue
        source = {key: excerpt[key] for key in ("document_id", "source_revision", "page")}
        source_id = "src_" + sha256(canonical_json(source)).hexdigest()
        entry = (source_id, excerpt["text"])
        if entry not in seen:
            seen.add(entry)
            sources[source_id] = source
            provider_excerpts.append({"source_id": source_id, "text": excerpt["text"]})
    if not provider_excerpts:
        return PlanningError("insufficient_evidence")
    return provider_excerpts, sources


def validate_storyboard(envelope: object, approved_evidence: dict, question: str, budget: OutputBudget) -> PlanningResult:
    prepared = prepare_evidence(approved_evidence, question)
    if isinstance(prepared, PlanningError):
        return prepared
    _, sources = prepared
    return validate_and_freeze(envelope, sources, budget)
