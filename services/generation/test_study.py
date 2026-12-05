import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from services.generation.ca204.fixtures import evidence_fixture  # noqa: E402
from services.generation.ca204.planner import prepare_evidence  # noqa: E402
from services.generation.runtime import ProviderFailure  # noqa: E402
from services.generation.study import NOTES_SCHEMA, QUIZ_SCHEMA, StudyFailure, StudyWriter  # noqa: E402

EVIDENCE = evidence_fixture()
SOURCE_ID = next(iter(prepare_evidence(EVIDENCE, EVIDENCE["question"])[1]))


def reply(body):
    return {"status": "completed", "output": [{"type": "message", "role": "assistant", "status": "completed",
                                               "content": [{"type": "output_text", "text": json.dumps(body)}]}]}


def notes(source_id=SOURCE_ID):
    return {"title": "Stacks", "summary": "A stack  is LIFO.",
            "key_points": [{"text": "Last in, first out.", "source_id": source_id}],
            "worked_example": {"problem": "Push 1, 2; pop.", "steps": ["Push 1", "Push 2", "Pop gives 2"],
                               "answer": "2", "source_id": source_id}}


def quiz(**change):
    question = {"prompt": "Which leaves first?", "choices": ["1", "2", "3", "4"], "answer_index": 1,
                "explanation": "The last pushed leaves first.", "source_id": SOURCE_ID, **change}
    return {"questions": [question] * 5}


def writer(response):
    payloads = []

    def responses(payload):
        payloads.append(payload)
        if isinstance(response, BaseException):
            raise response
        return response
    return StudyWriter("model", responses), payloads


def test_notes_cite_pages_and_send_only_question_and_excerpts():
    study, payloads = writer(reply(notes()))
    result = study.write("notes", EVIDENCE)
    page = EVIDENCE["excerpts"][0]["page"]
    assert result["summary"] == "A stack is LIFO."
    assert result["key_points"] == [{"text": "Last in, first out.", "document_id": EVIDENCE["excerpts"][0]["document_id"], "page": page}]
    sent = json.loads(payloads[0]["input"])
    assert set(sent) == {"question", "excerpts"} and payloads[0]["store"] is False
    assert payloads[0]["text"]["format"]["strict"] is True and payloads[0]["text"]["format"]["schema"] == NOTES_SCHEMA


def test_quiz_has_five_questions_with_one_valid_answer():
    study, payloads = writer(reply(quiz()))
    assert len(study.write("quiz", EVIDENCE)["questions"]) == 5
    assert payloads[0]["text"]["format"]["schema"] == QUIZ_SCHEMA
    for bad in (quiz(answer_index=4), quiz(choices=["1", "1", "2", "3"]), quiz(choices=["1", "2"]),
                {"questions": quiz()["questions"][:4]}, quiz(source_id="src_unknown")):
        with pytest.raises(StudyFailure, match="study_invalid"):
            writer(reply(bad))[0].write("quiz", EVIDENCE)


def test_uncited_notes_and_provider_errors_are_rejected():
    with pytest.raises(StudyFailure, match="study_invalid"):
        writer(reply(notes("src_made_up")))[0].write("notes", EVIDENCE)
    with pytest.raises(StudyFailure, match="study_throttled"):
        writer(ProviderFailure("throttled"))[0].write("notes", EVIDENCE)
    with pytest.raises(StudyFailure, match="study_timeout"):
        writer(TimeoutError())[0].write("notes", EVIDENCE)
    refusal = {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]}
    with pytest.raises(StudyFailure, match="study_refused"):
        writer(refusal)[0].write("notes", EVIDENCE)


def test_from_env_needs_key_and_model():
    assert StudyWriter.from_env({}) is None
    made = StudyWriter.from_env({"OPENAI_API_KEY": "secret-key", "OPENAI_MODEL": "m"})
    assert made.model == "m" and "secret-key" not in repr(made)
