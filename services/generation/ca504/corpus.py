"""Synthetic approved lessons and the reference pages used by CA-504."""

from ..ca204.fixtures import evidence_fixture, storyboard_fixture
from ..ca204.planner import prepare_evidence
from ..ca204.storyboard import validate_and_freeze


REFERENCES = {
    "stack": {
        "claims": [
            "A stack is last in, first out. Push and pop operate at the top.",
            "Push A onto an empty stack, then pop A to leave it empty again.",
        ],
        "visuals": ["Top label", "Empty → A → Empty", "[A] → []"],
    },
    "rectangle": {
        "claims": [
            "The area of a rectangle in square units equals length times width.",
            "A rectangle four units long and three units wide has area twelve square units.",
        ],
        "visuals": ["Length 4 and width 3 labels", "Area = length × width", "4 × 3 = 12 square units"],
    },
}


def evidence_for(case):
    evidence = evidence_fixture()
    if case == "stack":
        # Match the physical source page used by the Wave 04 stack lesson.
        evidence["excerpts"][0]["page"] = 3
        return evidence
    evidence["question"] = "How do you calculate the area of a rectangle four units long and three units wide?"
    evidence["excerpts"] = [{
        "document_id": "synthetic-rectangle-notes",
        "source_revision": "fixture-v1",
        "page": 2,
        "text": (
            "A rectangle's area in square units equals its length times its width. "
            "A four-unit by three-unit rectangle has three rows of four unit squares. "
            "Multiplying four by three gives twelve square units."
        ),
    }]
    return evidence


def fixture_plan(case, evidence, budget):
    _, sources = prepare_evidence(evidence, evidence["question"])
    source_id = next(iter(sources))
    candidate = storyboard_fixture(source_id)
    if case == "rectangle":
        storyboard = candidate["result"]["storyboard"]
        storyboard.update(
            learning_objective="Calculate the area of a rectangle in square units.",
            worked_example={
                "problem": "Find the area of a rectangle four units long and three units wide.",
                "solution": "Multiply four by three to get twelve square units.",
            },
            scenes=[
                {
                    "id": "formula",
                    "type": "concept",
                    "narration": [{"id": "area-rule", "text": "To find the area of a rectangle, multiply its length by its width."}],
                    "visuals": [
                        {"type": "labeled_diagram", "narration_cue_id": "area-rule",
                         "title": "Rectangle dimensions", "labels": ["Length 4", "Width 3"]},
                        {"type": "worked_step", "narration_cue_id": "area-rule",
                         "title": "Find the area", "expression": "Area = length × width", "step_number": 1},
                    ],
                    "citation_ids": [source_id],
                },
                {
                    "id": "multiply",
                    "type": "worked_example",
                    "narration": [{"id": "substitute", "text": "Multiply four by three to get twelve square units."}],
                    "visuals": [
                        {"type": "worked_step", "narration_cue_id": "substitute", "title": "Substitute the dimensions",
                         "expression": "4 × 3 = 12 square units", "step_number": 2},
                    ],
                    "citation_ids": [source_id],
                },
            ],
        )
    return validate_and_freeze(candidate, sources, budget)
