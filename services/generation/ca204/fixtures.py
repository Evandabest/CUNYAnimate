"""Deterministic planner and synthetic examples for local validation."""

import json
from pathlib import Path

from .planner import prepare_evidence
from .storyboard import OutputBudget, PlanningError, PlanningResult, validate_and_freeze

_FIXTURES = Path(__file__).with_name("fixtures")
SCENARIOS = ("valid", "empty", "irrelevant", "conflicting", "invalid-scene", "unknown-citation")
_CONFLICT = "Pop removes the bottom item, even when another item is on top."


def _load(name: str) -> dict:
    return json.loads((_FIXTURES / name).read_text(encoding="utf-8"))


def evidence_fixture(scenario: str = "valid") -> dict:
    snapshot = _load("approved_evidence.json")
    if scenario == "empty":
        snapshot["excerpts"] = []
    elif scenario == "irrelevant":
        snapshot["excerpts"][0]["text"] = "A queue processes items in order of arrival."
    elif scenario == "conflicting":
        snapshot["excerpts"].append({**snapshot["excerpts"][0], "page": 2, "text": _CONFLICT})
    return snapshot


def storyboard_fixture(source_id: str, scenario: str = "valid") -> dict:
    candidate = _load("storyboard.json")
    scenes = candidate["result"]["storyboard"]["scenes"]
    for scene in scenes:
        scene["citation_ids"] = [source_id]
    if scenario == "invalid-scene":
        scenes[1]["visuals"][1]["step_number"] = 0
    elif scenario == "unknown-citation":
        scenes[0]["citation_ids"] = ["unknown-source"]
    return candidate


class FixtureStoryboardPlanner:
    def plan(
        self, approved_evidence: dict, question: str, budget: OutputBudget,
        *, processing_permitted: bool = False,
    ) -> PlanningResult:
        prepared = prepare_evidence(approved_evidence, question)
        if isinstance(prepared, PlanningError):
            return prepared

        excerpts, sources = prepared
        lesson = evidence_fixture()
        approved_by_text = {excerpt["text"]: excerpt["source_id"] for excerpt in reversed(excerpts)}
        source_id = approved_by_text.get(lesson["excerpts"][0]["text"])
        if question != lesson["question"] or source_id is None:
            return PlanningError("insufficient_evidence")
        if _CONFLICT in approved_by_text:
            return PlanningError("conflicting_evidence")
        return validate_and_freeze(storyboard_fixture(source_id), sources, budget)
