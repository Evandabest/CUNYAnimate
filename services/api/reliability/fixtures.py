"""Synthetic lesson fixtures keyed by the stable question IDs in roster.json.

Question text lives here and never in run records. The stack lesson reuses the existing CA-203
fixture. The rectangle lesson mirrors the CA-504 reference lesson (source page 2).
"""

from __future__ import annotations

import json
from pathlib import Path

_STACK = json.loads((Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "stack_lesson.json").read_text())

RECT_PAGE_2 = (
    "A rectangle's area in square units equals its length times its width. "
    "A four-unit by three-unit rectangle has three rows of four unit squares. "
    "Multiplying four by three gives twelve square units."
)

QUESTIONS = {
    "stack-p3": _STACK["question"],
    "rect-p2": "How do you calculate the area of a rectangle four units long and three units wide?",
}

DOCUMENTS = {
    **_STACK["documents"],
    "rectangle-notes": {"revision": "fixture-v1",
                        "pages": ["Rectangles have four sides and four right angles. Opposite sides are equal.", RECT_PAGE_2]},
}
