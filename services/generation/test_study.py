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


def notes(source_id=SOURCE_ID, latex_body="\\section*{Stacks} Last in, first out (p.~1)."):
    return {"title": "Stacks", "summary": "A stack  is LIFO.", "latex_body": latex_body,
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
    result, pdf = study.write("notes", EVIDENCE)
    assert pdf is None and result["latex"].startswith("\\documentclass")  # no typesetter: source only
    page = EVIDENCE["excerpts"][0]["page"]
    assert result["summary"] == "A stack is LIFO."
    assert result["key_points"] == [{"text": "Last in, first out.", "document_id": EVIDENCE["excerpts"][0]["document_id"], "page": page}]
    sent = json.loads(payloads[0]["input"])
    assert set(sent) == {"question", "excerpts"} and payloads[0]["store"] is False
    assert payloads[0]["text"]["format"]["strict"] is True and payloads[0]["text"]["format"]["schema"] == NOTES_SCHEMA


def test_quiz_has_five_questions_with_one_valid_answer():
    study, payloads = writer(reply(quiz()))
    assert len(study.write("quiz", EVIDENCE)[0]["questions"]) == 5
    assert payloads[0]["text"]["format"]["schema"] == QUIZ_SCHEMA
    for bad in (quiz(answer_index=4), quiz(choices=["1", "1", "2", "3"]), quiz(choices=["1", "2"]),
                {"questions": quiz()["questions"][:4]}, quiz(source_id="src_unknown")):
        with pytest.raises(StudyFailure, match="study_invalid"):
            writer(reply(bad))[0].write("quiz", EVIDENCE)


def test_notes_use_narration_with_approved_excerpts():
    study, payloads = writer(reply(notes()))
    narration = "Push 1, then 2, and pop the last value."
    study.write("notes", EVIDENCE, narration=narration)
    sent = json.loads(payloads[0]["input"])
    assert sent["narration"] == narration
    assert sent["excerpts"]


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


class FakeTypesetter:
    def __init__(self, *results):
        self.results, self.sources = list(results), []

    def compile(self, source):
        self.sources.append(source)
        return self.results.pop(0)


def test_notes_are_typeset_and_repaired_once_when_they_do_not_compile():
    from services.generation.study import StudyWriter
    bad, good = notes(latex_body="\\section*{x} \\badcommand"), {"latex_body": "\\section*{x} fixed"}
    calls = []

    def responses(payload):
        calls.append(payload)
        return reply(bad if len(calls) == 1 else good)
    typesetter = FakeTypesetter((None, "! Undefined control sequence."), (b"%PDF-1.7", ""))
    content, pdf = StudyWriter("model", responses, typesetter=typesetter).write("notes", EVIDENCE)
    assert pdf == b"%PDF-1.7" and "fixed" in content["latex"]
    assert json.loads(calls[1]["input"])["errors"] == "! Undefined control sequence."
    assert len(calls) == 2 and len(typesetter.sources) == 2


def test_notes_keep_their_text_when_latex_is_rejected_or_never_compiles():
    from services.generation.study import StudyWriter
    for body in ("\\input{/etc/passwd}", "\\csname input\\endcsname{x}", "^^5cinput{x}", "\\begin{document}"):
        content, pdf = StudyWriter("m", lambda payload, b=body: reply(notes(latex_body=b)), typesetter=FakeTypesetter()).write("notes", EVIDENCE)
        assert content["latex"] is None and pdf is None and content["key_points"]
    failing = FakeTypesetter((None, "! error"), (None, "! still"))
    content, pdf = StudyWriter("m", lambda payload: reply(notes()), typesetter=failing).write("notes", EVIDENCE)
    assert pdf is None and content["latex"] and content["summary"]


def test_title_is_escaped_into_the_fixed_preamble():
    from services.generation.latex import document
    source = document("50% of #1 & $x_1$", "Body")
    assert "\\title{50\\% of \\#1 \\& \\$x\\_1\\$}" in source
    assert source.count("\\begin{document}") == 1 and "\\usepackage{tikz}" in source


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS sandbox required")
def test_real_typesetter_compiles_tikz_offline_and_cannot_read_home(tmp_path):
    from services.generation.latex import Typesetter, document
    typesetter = Typesetter.from_env({})
    if typesetter is None:
        pytest.skip("Tectonic and its package cache are not installed")
    diagram = ("\\begin{tikzpicture}[->,node distance=2cm,auto]\\node[state,initial,accepting] (a) {$q_0$};"
               "\\node[state,right=of a] (b) {$q_1$};\\path (a) edge[bend left] node {1} (b) (b) edge[bend left] node {1} (a);"
               "\\end{tikzpicture}")
    pdf, errors = typesetter.compile(document("DFA", "\\section*{Parity} " + diagram))
    assert pdf and pdf.startswith(b"%PDF") and not errors
    secret = Path.home() / ".cunyanimate-latex-probe"
    secret.write_text("x")
    try:
        # The guard would refuse \\IfFileExists; call the compiler directly to check the sandbox itself.
        source = document("Probe", "x").replace("\\maketitle", "\\makeatletter\\IfFileExists{" + str(secret) + "}{\\gdef\\found{1}\\undefinedfail}{}\\makeatother\\maketitle")
        pdf, errors = typesetter.compile(source)
        assert pdf is not None, errors  # the file was invisible, so the failing branch never ran
    finally:
        secret.unlink()
