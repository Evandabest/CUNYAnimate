from copy import deepcopy
from http.client import HTTPException
import json
from unittest.mock import Mock, patch

import pytest
from jsonschema import Draft202012Validator

from services.generation.ca204.fixtures import (
    FixtureStoryboardPlanner, evidence_fixture, storyboard_fixture,
)
from services.generation.ca204.openai_planner import (
    OpenAIResponsesClient, OpenAIStoryboardPlanner,
)
from services.generation.ca204.planner import prepare_evidence, validate_storyboard
from services.generation.ca204.storyboard import (
    FrozenStoryboard, OutputBudget, PlanningError, structured_output_schema,
)


@pytest.fixture
def inputs():
    evidence = evidence_fixture()
    question = evidence["question"]
    excerpts, _ = prepare_evidence(evidence, question)
    return evidence, question, OutputBudget(), storyboard_fixture(excerpts[0]["source_id"])


def test_fixture_is_deterministic_and_matches_audio_handoff(inputs):
    evidence, question, budget, candidate = inputs
    planner = FixtureStoryboardPlanner()
    first = planner.plan(evidence, question, budget)
    assert isinstance(first, FrozenStoryboard)
    assert first == planner.plan(deepcopy(evidence), question, budget)
    assert first == validate_storyboard(candidate, evidence, question, budget)
    result = first.to_dict()
    assert result["learning_objective"]
    assert set(result["worked_example"]) == {"problem", "solution"}
    assert [scene["id"] for scene in result["scenes"]] == ["push", "pop"]
    assert all(scene["timing"] is None for scene in result["scenes"])
    for scene in result["scenes"]:
        source = result["sources"][scene["citation_ids"][0]]
        assert source == {key: value for key, value in evidence["excerpts"][0].items() if key != "text"}
        assert all(visual["narration_cue_id"] == scene["narration"][0]["id"] for visual in scene["visuals"])

    result["scenes"][0]["narration"][0]["text"] = "Edited copy"
    assert first.to_dict() != result
    candidate["result"]["storyboard"]["scenes"][0]["narration"][0]["text"] = "Edited revision"
    edited = validate_storyboard(candidate, evidence, question, budget)
    assert isinstance(edited, FrozenStoryboard)
    assert edited.script_revision != first.script_revision


@pytest.mark.parametrize("scenario, code", [
    ("empty", "insufficient_evidence"),
    ("irrelevant", "insufficient_evidence"),
    ("conflicting", "conflicting_evidence"),
])
def test_evidence_failure_fixtures(scenario, code):
    evidence = evidence_fixture(scenario)
    result = FixtureStoryboardPlanner().plan(evidence, evidence["question"], OutputBudget())
    assert result == PlanningError(code)
    assert result.to_dict()["error"]["code"] == code


@pytest.mark.parametrize("scenario", ["invalid-scene", "unknown-citation"])
def test_invalid_storyboard_fixtures(inputs, scenario):
    evidence, question, budget, candidate = inputs
    source_id = candidate["result"]["storyboard"]["scenes"][0]["citation_ids"][0]
    result = validate_storyboard(storyboard_fixture(source_id, scenario), evidence, question, budget)
    assert result == PlanningError("invalid_storyboard")


@pytest.mark.parametrize("change", [
    lambda storyboard, scene: scene.pop("narration"),
    lambda storyboard, scene: scene["narration"][0].update(text=" "),
    lambda storyboard, scene: scene["narration"][0].update(text="x" * 361),
    lambda storyboard, scene: scene["narration"][0].update(id="push-a\n"),
    lambda storyboard, scene: scene["visuals"][0].update(narration_cue_id="pop-a"),
    lambda storyboard, scene: scene["visuals"][0].update(type="unsupported"),
    lambda storyboard, scene: scene.update(type="unsupported"),
    lambda storyboard, scene: scene.update(timing={"duration_ms": 5000}),
    lambda storyboard, scene: storyboard.update(scenes=[scene] * 9),
    lambda storyboard, scene: storyboard["scenes"][1].update(id=scene["id"]),
    lambda storyboard, scene: storyboard["scenes"][1]["narration"][0].update(id="push-a"),
    lambda storyboard, scene: storyboard.update(schema_version="2.0.0"),
])
def test_rejects_invalid_scene_values(inputs, change):
    evidence, question, budget, candidate = inputs
    storyboard = candidate["result"]["storyboard"]
    change(storyboard, storyboard["scenes"][0])
    assert validate_storyboard(candidate, evidence, question, budget) == PlanningError("invalid_storyboard")


@pytest.mark.parametrize("budget", [OutputBudget(max_scenes=1), OutputBudget(max_narration_chars=12)])
def test_rejects_storyboards_over_requested_budget(inputs, budget):
    evidence, question, _, candidate = inputs
    assert validate_storyboard(candidate, evidence, question, budget) == PlanningError("invalid_storyboard")


def _response(*parts, status="completed", message_status="completed"):
    return {
        "status": status,
        "output": [
            {"type": "reasoning"},
            {"type": "message", "role": "assistant", "status": message_status, "content": list(parts)},
        ],
    }


def test_openai_sends_only_approved_data_and_freezes_valid_response(inputs):
    evidence, question, budget, candidate = inputs
    evidence["excerpts"].append(deepcopy(evidence["excerpts"][0]))
    evidence["excerpts"].append({**evidence["excerpts"][0], "page": 2, "text": " "})
    provider = Mock(return_value=_response({"type": "output_text", "text": json.dumps(candidate)}))
    planner = OpenAIStoryboardPlanner("configured-model", provider)
    result = planner.plan(evidence, question, budget, processing_permitted=True)
    assert result == FixtureStoryboardPlanner().plan(evidence, question, budget)
    payload = provider.call_args.args[0]
    assert payload["model"] == "configured-model"
    assert payload["store"] is False
    assert payload["max_output_tokens"] == budget.max_output_tokens
    assert payload["text"]["format"]["strict"] is True
    source_id = candidate["result"]["storyboard"]["scenes"][0]["citation_ids"][0]
    assert json.loads(payload["input"]) == {
        "question": question,
        "excerpts": [{"source_id": source_id, "text": evidence["excerpts"][0]["text"]}],
    }
    for internal_field in ("fixture-preview", "fixture-account", "fixture-course", "synthetic-stack-notes", "fixture-v1"):
        assert internal_field not in json.dumps(payload)
    assert evidence["excerpts"][0]["text"] not in payload["instructions"]
    schema = structured_output_schema()
    assert schema["type"] == "object"
    assert Draft202012Validator(schema).is_valid(candidate)


def test_openai_skips_call_without_matching_valid_evidence_and_permission(inputs):
    evidence, question, budget, _ = inputs
    provider = Mock()
    planner = OpenAIStoryboardPlanner("configured-model", provider)
    assert planner.plan(evidence, question, budget) == PlanningError("processing_not_permitted")
    assert planner.plan(evidence, question, budget, processing_permitted=False) == PlanningError("processing_not_permitted")
    assert planner.plan(evidence, "A different question", budget, processing_permitted=True) == PlanningError("invalid_evidence")
    empty = evidence_fixture("empty")
    assert planner.plan(empty, question, budget, processing_permitted=True) == PlanningError("insufficient_evidence")
    unapproved = {**evidence, "approved_at": "invalid timestamp"}
    assert planner.plan(unapproved, question, budget, processing_permitted=True) == PlanningError("invalid_evidence")
    evidence["excerpts"][0]["text"] = "x" * 2401
    assert planner.plan(evidence, question, budget, processing_permitted=True) == PlanningError("invalid_evidence")
    provider.assert_not_called()


def test_openai_rejects_well_formed_response_with_unknown_citation(inputs):
    evidence, question, budget, candidate = inputs
    source_id = candidate["result"]["storyboard"]["scenes"][0]["citation_ids"][0]
    body = json.dumps(storyboard_fixture(source_id, "unknown-citation"))
    provider = Mock(return_value=_response({"type": "output_text", "text": body}))
    assert OpenAIStoryboardPlanner("model", provider).plan(
        evidence, question, budget, processing_permitted=True
    ) == PlanningError("invalid_storyboard")


@pytest.mark.parametrize("status", ["insufficient_evidence", "conflicting_evidence"])
def test_openai_accepts_typed_evidence_failures(inputs, status):
    evidence, question, budget, _ = inputs
    body = json.dumps({"result": {"status": status}})
    provider = Mock(return_value=_response({"type": "output_text", "text": body}))
    assert OpenAIStoryboardPlanner("model", provider).plan(
        evidence, question, budget, processing_permitted=True
    ) == PlanningError(status)


@pytest.mark.parametrize("response, code", [
    (_response({"type": "refusal", "refusal": "private text"}), "generation_refused"),
    (_response(status="incomplete"), "generation_incomplete"),
    (_response(message_status="incomplete"), "generation_incomplete"),
    (_response(status="failed"), "generation_failed"),
    (_response(), "invalid_storyboard"),
    (_response({"type": "output_text", "text": "{"}), "invalid_storyboard"),
    (_response({"type": "output_text", "text": "{}"}), "invalid_storyboard"),
    (None, "invalid_storyboard"),
])
def test_openai_rejects_unusable_responses(inputs, response, code):
    evidence, question, budget, _ = inputs
    provider = Mock(return_value=response)
    result = OpenAIStoryboardPlanner("model", provider).plan(evidence, question, budget, processing_permitted=True)
    assert result == PlanningError(code)
    assert "private text" not in str(result.to_dict())


@pytest.fixture
def inline_provider(monkeypatch):
    # Mock the HTTP transport in this process. The supervisor is tested separately.
    monkeypatch.setattr(
        "services.generation.ca204.openai_planner.run_provider",
        lambda request, args, timeout, checkpoint: request(*args),
    )


def test_http_client_posts_and_closes_connection(inputs, inline_provider):
    evidence, question, budget, candidate = inputs
    with patch("services.generation.ca204.openai_planner.HTTPSConnection") as connect:
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(_response({"type": "output_text", "text": json.dumps(candidate)})).encode()
        client = OpenAIResponsesClient("synthetic-key", timeout_seconds=12.0)
        result = OpenAIStoryboardPlanner("model", client).plan(evidence, question, budget, processing_permitted=True)
    assert isinstance(result, FrozenStoryboard)
    connect.assert_called_once_with("api.openai.com", timeout=12.0)
    args, kwargs = connection.request.call_args
    assert args == ("POST", "/v1/responses")
    assert kwargs["headers"]["Authorization"] == "Bearer synthetic-key"
    assert json.loads(kwargs["body"])["model"] == "model"
    assert "synthetic-key" not in repr(client)
    connection.close.assert_called_once()


@pytest.mark.parametrize("failure, code", [
    (TimeoutError("private text"), "generation_timeout"),
    (HTTPException("private text"), "generation_failed"),
])
def test_http_errors_return_safe_typed_result(inputs, failure, code, inline_provider):
    evidence, question, budget, _ = inputs
    with patch("services.generation.ca204.openai_planner.HTTPSConnection") as connect:
        connection = connect.return_value
        connection.getresponse.side_effect = failure
        planner = OpenAIStoryboardPlanner("model", OpenAIResponsesClient("synthetic-key"))
        result = planner.plan(evidence, question, budget, processing_permitted=True)
    connection.close.assert_called_once()
    assert result == PlanningError(code)
    assert "private text" not in str(result.to_dict())


@pytest.mark.parametrize(("status", "code"), [(401, "generation_credentials"), (403, "generation_credentials"),
                                              (429, "generation_throttled")])
def test_openai_http_status_is_actionable_and_redacted(inputs, status, code, inline_provider):
    evidence, question, budget, _ = inputs
    with patch("services.generation.ca204.openai_planner.HTTPSConnection") as connect:
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status = status
        response.reason = "private diagnostics"
        planner = OpenAIStoryboardPlanner("model", OpenAIResponsesClient("synthetic-key"))
        result = planner.plan(evidence, question, budget, processing_permitted=True)
        assert result == PlanningError(code)
        assert "synthetic-key" not in str(result.to_dict())
        assert response.read.call_count == 0
        connection.close.assert_called_once()
