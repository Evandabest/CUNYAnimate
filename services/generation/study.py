"""CA-712: notes and quizzes grounded in a lesson's approved excerpts.

Notes also use the lesson's rendered narration when available. Every key point, the worked
example and every quiz question must cite an approved excerpt. Errors leave as fixed codes.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Callable

from .ca204.openai_planner import OpenAIResponsesClient
from .ca204.planner import prepare_evidence
from .ca204.storyboard import canonical_json
from .latex import PACKAGES, LatexRejected, Typesetter, document
from .runtime import ProviderFailure

KINDS = ("notes", "quiz")
QUIZ_QUESTIONS = 5
CHOICES = 4
MAX_TEXT = 600


class StudyFailure(Exception):
    """code is one of: study_invalid, study_timeout, study_credentials, study_throttled, study_refused, study_failed."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _strings() -> dict:
    return {"type": "array", "items": {"type": "string"}}


def _object(properties: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}


NOTES_SCHEMA = _object({
    "title": {"type": "string"},
    "summary": {"type": "string"},
    "key_points": {"type": "array", "items": _object({"text": {"type": "string"}, "source_id": {"type": "string"}})},
    "worked_example": _object({
        "problem": {"type": "string"}, "steps": _strings(), "answer": {"type": "string"}, "source_id": {"type": "string"},
    }),
    "latex_body": {"type": "string"},
})

REPAIR_SCHEMA = _object({"latex_body": {"type": "string"}})

QUIZ_SCHEMA = _object({
    "questions": {"type": "array", "items": _object({
        "prompt": {"type": "string"},
        "choices": _strings(),
        "answer_index": {"type": "integer"},
        "explanation": {"type": "string"},
        "source_id": {"type": "string"},
    })},
})

_SHARED = (
    "You write study material for a university student from excerpts of their own course materials. "
    "Use only facts stated in the excerpts; never add outside facts. Every item cites the source_id of "
    "the excerpt that supports it. Use the same names and notation as the excerpts, consistently. "
    "Write plain text (no Markdown); use Unicode for math such as ×, ≤, →, subscripts like q₀.")

INSTRUCTIONS = {
    "notes": _SHARED + (
        " If narration is provided, follow the lesson's sequence and use its terminology and examples "
        "where supported by the excerpts. Write study notes that answer the student's question: "
        "a short title, a two or three sentence "
        "summary, 3 to 8 key points (one idea each, at most two sentences), and one worked example taken "
        "from the excerpts with numbered steps and its answer. Check every step of the example. "
        "Also write latex_body: the same notes as the body of a LaTeX article (no preamble, no "
        "\\begin{document}; the title is added for you). Use \\section*, itemize/enumerate, display math, and "
        "at least one diagram drawn in TikZ when the topic has structure to draw (state machines with the "
        "automata library, trees with forest, graphs, tables with booktabs, plots with pgfplots). Diagrams "
        "must match the excerpts exactly: the same states, labels and transitions. Cite pages as (p.~N). "
        f"Only these packages are loaded: {PACKAGES}. Do not use \\usepackage, \\input, \\include, "
        "\\write, \\csname, \\catcode, images or files. Keep every diagram within the text width."),
    "quiz": _SHARED + (
        f" Write exactly {QUIZ_QUESTIONS} multiple-choice questions that check understanding of the "
        f"student's question. Each has exactly {CHOICES} distinct choices, exactly one correct answer "
        "(answer_index counts from 0), plausible wrong choices, and a one or two sentence explanation of "
        "why the answer is right. Vary which position holds the correct answer. Solve each question "
        "yourself before writing it."),
}


def _output_text(response: object) -> str:
    if not isinstance(response, dict):
        raise StudyFailure("study_invalid")
    if response.get("status") == "incomplete":
        raise StudyFailure("study_invalid")
    if response.get("status") != "completed" or not isinstance(response.get("output"), list):
        raise StudyFailure("study_failed")
    texts = []
    for item in response["output"]:
        if not isinstance(item, dict) or item.get("type") == "reasoning":
            continue
        for part in item.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "refusal":
                raise StudyFailure("study_refused")
            if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
    if len(texts) != 1:
        raise StudyFailure("study_invalid")
    return texts[0]


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise StudyFailure("study_invalid")
    return " ".join(value.split())


def _cite(value: object, sources: dict[str, dict]) -> dict:
    source = sources.get(value) if isinstance(value, str) else None
    if source is None:
        raise StudyFailure("study_invalid")
    return {"document_id": source["document_id"], "page": source["page"]}


REPAIR_INSTRUCTIONS = (
    "You fix the body of a LaTeX article so it compiles. Keep the content and diagrams; change only what "
    "the errors require. Return the whole corrected body (no preamble, no \\begin{document}). "
    f"Only these packages are loaded: {PACKAGES}. Do not use \\usepackage, \\input, \\include, \\write, "
    "\\csname, \\catcode, images or files.")


def validate(kind: str, body: object, sources: dict[str, dict]) -> dict:
    """The stored form: citations resolved to document and page, text trimmed."""
    if not isinstance(body, dict):
        raise StudyFailure("study_invalid")
    try:
        if kind == "notes":
            points = body["key_points"]
            example = body["worked_example"]
            if not isinstance(points, list) or not 1 <= len(points) <= 10 or not isinstance(example["steps"], list) \
                    or not 1 <= len(example["steps"]) <= 12:
                raise StudyFailure("study_invalid")
            return {
                "title": _text(body["title"]),
                "summary": _text(body["summary"]),
                "key_points": [{"text": _text(p["text"]), **_cite(p["source_id"], sources)} for p in points],
                "worked_example": {
                    "problem": _text(example["problem"]),
                    "steps": [_text(step) for step in example["steps"]],
                    "answer": _text(example["answer"]),
                    **_cite(example["source_id"], sources),
                },
            }
        questions = body["questions"]
        if not isinstance(questions, list) or len(questions) != QUIZ_QUESTIONS:
            raise StudyFailure("study_invalid")
        out = []
        for q in questions:
            choices = [_text(choice) for choice in q["choices"]]
            answer = q["answer_index"]
            if len(choices) != CHOICES or len(set(choices)) != CHOICES or not isinstance(answer, int) \
                    or isinstance(answer, bool) or not 0 <= answer < CHOICES:
                raise StudyFailure("study_invalid")
            out.append({"prompt": _text(q["prompt"]), "choices": choices, "answer_index": answer,
                        "explanation": _text(q["explanation"]), **_cite(q["source_id"], sources)})
        return {"questions": out}
    except (KeyError, TypeError):
        raise StudyFailure("study_invalid") from None


@dataclass
class StudyWriter:
    model: str
    responses: Callable[[dict], object]
    max_output_tokens: int = 16000
    typesetter: Typesetter | None = None

    @classmethod
    def from_env(cls, env) -> "StudyWriter | None":
        key, model = env.get("OPENAI_API_KEY", ""), env.get("OPENAI_MODEL", "")
        if not key or not model:
            return None
        return cls(model, OpenAIResponsesClient(key, timeout_seconds=180.0), typesetter=Typesetter.from_env(env))

    def write(self, kind: str, approved_evidence: dict, *, narration: str = "") -> tuple[dict, bytes | None]:
        """(stored content, typeset PDF or None). Notes carry "latex": the .tex source, or None."""
        if kind not in KINDS:
            raise StudyFailure("study_invalid")
        prepared = prepare_evidence(approved_evidence, approved_evidence.get("question", ""))
        if not isinstance(prepared, tuple):
            raise StudyFailure("study_invalid")
        excerpts, sources = prepared
        study_input = {"question": approved_evidence["question"], "excerpts": excerpts}
        if kind == "notes" and narration:
            study_input["narration"] = narration
        payload = {
            "model": self.model,
            "instructions": INSTRUCTIONS[kind],
            "input": canonical_json(study_input).decode("ascii"),
            "store": False,
            "max_output_tokens": self.max_output_tokens,
            "text": {"format": {"type": "json_schema", "name": f"lesson_{kind}_v2", "strict": True,
                                "schema": NOTES_SCHEMA if kind == "notes" else QUIZ_SCHEMA}},
        }
        body = self._ask(payload)
        content = validate(kind, body, sources)
        if kind != "notes":
            return content, None
        latex, pdf = self._typeset(content["title"], body.get("latex_body"))
        return {**content, "latex": latex}, pdf

    def _ask(self, payload: dict) -> object:
        try:
            response = self.responses(payload)
        except TimeoutError:
            raise StudyFailure("study_timeout") from None
        except ProviderFailure as error:
            raise StudyFailure({"timeout": "study_timeout", "credentials": "study_credentials",
                                "throttled": "study_throttled"}.get(str(error), "study_failed")) from None
        try:
            return json.loads(_output_text(response))
        except (ValueError, RecursionError):
            raise StudyFailure("study_invalid") from None

    def _typeset(self, title: str, body: object) -> tuple[str | None, bytes | None]:
        """(.tex source, PDF), with one repair round for a body that does not compile.

        Notes without LaTeX (no typesetter, or a body that never compiles) still keep their text."""
        if not isinstance(body, str) or not body.strip():
            return None, None
        for attempt in range(2):
            try:
                source = document(title, body)
            except LatexRejected:
                return None, None
            if self.typesetter is None:
                return source, None
            pdf, errors = self.typesetter.compile(source)
            if pdf is not None:
                return source, pdf
            if attempt == 1:
                return source, None
            try:
                repaired = self._ask({
                    "model": self.model, "instructions": REPAIR_INSTRUCTIONS, "store": False,
                    "input": canonical_json({"latex_body": body, "errors": errors}).decode("ascii"),
                    "max_output_tokens": self.max_output_tokens,
                    "text": {"format": {"type": "json_schema", "name": "latex_repair_v1", "strict": True, "schema": REPAIR_SCHEMA}},
                })
            except StudyFailure:
                return source, None
            body = repaired.get("latex_body") if isinstance(repaired, dict) else None
            if not isinstance(body, str) or not body.strip():
                return source, None
        return None, None
