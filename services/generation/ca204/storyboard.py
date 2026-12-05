"""The versioned planner result and validation shared by both providers."""

from dataclasses import dataclass, field
from hashlib import sha256
import json
from typing import Literal

from jsonschema import Draft202012Validator

VERSION = "1.0.0"
MAX_SCENES = 8
MAX_NARRATION_CHARS = 2400
MAX_NARRATION_CUE_CHARS = 360
MAX_CUES_PER_SCENE = 4
MAX_CITATIONS_PER_SCENE = 8


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


@dataclass(frozen=True)
class OutputBudget:
    max_scenes: int = 6
    max_narration_chars: int = 1800
    max_output_tokens: int = 4096

    def __post_init__(self) -> None:
        for value, lower, upper in (
            (self.max_scenes, 1, MAX_SCENES),
            (self.max_narration_chars, 1, MAX_NARRATION_CHARS),
            (self.max_output_tokens, 16, 8192),
        ):
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError("Output budget is outside supported limits.")


ErrorCode = Literal[
    "insufficient_evidence", "conflicting_evidence", "invalid_evidence",
    "processing_not_permitted", "generation_failed", "generation_timeout",
    "generation_credentials", "generation_throttled",
    "generation_refused", "generation_incomplete", "invalid_storyboard",
]

ERROR_MESSAGES: dict[ErrorCode, str] = {
    "insufficient_evidence": "The approved passages do not support a worked example for this question.",
    "conflicting_evidence": "The approved passages disagree on a point needed to answer this question.",
    "invalid_evidence": "The evidence is invalid, exceeds planner limits, or does not match the approved question.",
    "processing_not_permitted": "OpenAI processing requires permission for this evidence.",
    "generation_failed": "The storyboard provider could not complete the request.",
    "generation_timeout": "The storyboard provider timed out.",
    "generation_credentials": "OpenAI rejected the planning credentials. Check the API key and its permissions.",
    "generation_throttled": "OpenAI rate-limited planning. Retry later.",
    "generation_refused": "The storyboard provider declined to generate this lesson.",
    "generation_incomplete": "The storyboard provider returned an incomplete response.",
    "invalid_storyboard": "The generated storyboard failed validation.",
}


@dataclass(frozen=True)
class PlanningError:
    code: ErrorCode

    def to_dict(self) -> dict:
        return {"contract_version": VERSION, "error": {"code": self.code, "message": ERROR_MESSAGES[self.code]}}


@dataclass(frozen=True)
class FrozenStoryboard:
    _payload: bytes = field(repr=False)

    @property
    def script_revision(self) -> str:
        return sha256(self._payload).hexdigest()

    def to_dict(self) -> dict:
        return {"script_revision": self.script_revision, **json.loads(self._payload)}


PlanningResult = FrozenStoryboard | PlanningError


def _object(**properties: dict) -> dict:
    return {
        "type": "object", "properties": properties,
        "required": list(properties), "additionalProperties": False,
    }


def _text(max_length: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": max_length, "pattern": r"\S"}


def _array(items: dict, max_items: int) -> dict:
    return {"type": "array", "items": items, "minItems": 1, "maxItems": max_items}


def _enum(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


ID = {"type": "string", "pattern": r"^[a-z0-9][a-z0-9_-]{0,39}(?![\s\S])"}
LABEL = _text(60)
NARRATION = _object(id=ID, text=_text(MAX_NARRATION_CUE_CHARS))
SEQUENCE_MESSAGE = _object(narration_cue_id=ID, sender=_text(30), receiver=_text(30), label=_text(44))
VISUAL = {
    "anyOf": [
        _object(type=_enum("labeled_diagram"), narration_cue_id=ID,
                title=LABEL, labels=_array(LABEL, 6)),
        _object(type=_enum("state_transition"), narration_cue_id=ID,
                before=LABEL, action=LABEL, after=LABEL),
        _object(type=_enum("sequence_diagram"), narration_cue_id=ID, title=LABEL,
                participants={**_array(_text(30), 4), "minItems": 2},
                messages=_array(SEQUENCE_MESSAGE, MAX_CUES_PER_SCENE)),
        _object(type=_enum("worked_step"), narration_cue_id=ID,
                title=LABEL, expression=_text(140),
                step_number={"type": "integer", "minimum": 1, "maximum": MAX_SCENES}),
    ],
}
SCENE = _object(
    id=ID,
    type=_enum("concept", "worked_example"),
    narration=_array(NARRATION, MAX_CUES_PER_SCENE),
    visuals=_array(VISUAL, MAX_CUES_PER_SCENE),
    citation_ids=_array(_text(80), MAX_CITATIONS_PER_SCENE),
)
STORYBOARD = _object(
    schema_version=_enum(VERSION),
    learning_objective=_text(180),
    worked_example=_object(problem=_text(240), solution=_text(400)),
    scenes=_array(SCENE, MAX_SCENES),
)
RESULT_SCHEMA = _object(result={
    "anyOf": [
        _object(status=_enum("ok"), storyboard=STORYBOARD),
        _object(status=_enum("insufficient_evidence", "conflicting_evidence")),
    ],
})
_RESULT_VALIDATOR = Draft202012Validator(RESULT_SCHEMA)


def _structured_schema(schema: dict) -> dict:
    """Project local validation onto the common Structured Outputs schema subset."""
    supported = ("type", "enum", "required", "additionalProperties")
    projected = {key: schema[key] for key in supported if key in schema}
    for key in ("enum", "required"):
        if key in projected:
            projected[key] = list(projected[key])
    if "properties" in schema:
        projected["properties"] = {key: _structured_schema(value) for key, value in schema["properties"].items()}
    if "items" in schema:
        projected["items"] = _structured_schema(schema["items"])
    if "anyOf" in schema:
        projected["anyOf"] = [_structured_schema(branch) for branch in schema["anyOf"]]
    return projected


def structured_output_schema() -> dict:
    return _structured_schema(RESULT_SCHEMA)


def _valid_sequence(visual, narration):
    participants = set(visual["participants"])
    if len(participants) != len(visual["participants"]):
        return False
    order = {cue["id"]: index for index, cue in enumerate(narration)}
    previous = order[visual["narration_cue_id"]] - 1
    for message in visual["messages"]:
        cue = order.get(message["narration_cue_id"], -1)
        sender, receiver = message["sender"], message["receiver"]
        if cue <= previous or sender == receiver or not {sender, receiver} <= participants:
            return False
        previous = cue
    return True


def validate_and_freeze(
    envelope: object, sources: dict[str, dict], budget: OutputBudget,
) -> PlanningResult:
    if not _RESULT_VALIDATOR.is_valid(envelope):
        return PlanningError("invalid_storyboard")
    result = envelope["result"]
    if result["status"] != "ok":
        return PlanningError(result["status"])

    storyboard = result["storyboard"]
    scenes = storyboard["scenes"]
    if (
        len(scenes) > budget.max_scenes
        or len({scene["id"] for scene in scenes}) != len(scenes)
        or not any(scene["type"] == "worked_example" for scene in scenes)
    ):
        return PlanningError("invalid_storyboard")

    used_citations = set()
    used_cues = set()
    narration_chars = 0
    for scene in scenes:
        citations = set(scene["citation_ids"])
        cues = {cue["id"] for cue in scene["narration"]}
        if (
            len(citations) != len(scene["citation_ids"])
            or not citations <= sources.keys()
            or len(cues) != len(scene["narration"])
            or cues & used_cues
            or any(visual["narration_cue_id"] not in cues for visual in scene["visuals"])
        ):
            return PlanningError("invalid_storyboard")
        for visual in scene["visuals"]:
            if visual["type"] == "sequence_diagram" and (
                len(scene["visuals"]) != 1 or not _valid_sequence(visual, scene["narration"])
            ):
                return PlanningError("invalid_storyboard")
        used_citations.update(citations)
        used_cues.update(cues)
        narration_chars += sum(len(cue["text"]) for cue in scene["narration"])
    if narration_chars > budget.max_narration_chars:
        return PlanningError("invalid_storyboard")

    # The audio stage fills its timing manifest using these scene and cue IDs.
    frozen = {
        **storyboard,
        "scenes": [{**scene, "timing": None} for scene in scenes],
        "sources": {source_id: sources[source_id] for source_id in used_citations},
    }
    return FrozenStoryboard(canonical_json(frozen))
