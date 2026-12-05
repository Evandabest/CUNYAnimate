import json
from pathlib import Path
import shutil
import sys

import pytest

from services.generation.ca204.storyboard import OutputBudget, PlanningError, validate_and_freeze
from services.generation.ca304.frames import FrameRenderer
from services.generation.ca304.hyperframes import HYPERFRAMES_CLI, HyperFramesRenderer
from services.generation.ca304.tests.test_worker import FakeVoice
from services.generation.ca304.timeline import board_items
from services.generation.ca304.worker import render_storyboard
from services.generation.service_worker import DEFAULT_BROWSER


def sequence_candidate():
    diagram = {
        "type": "sequence_diagram", "narration_cue_id": "request", "title": "Read through the cache",
        "participants": ["Client", "Cache", "Database"],
        "messages": [
            {"narration_cue_id": "request", "sender": "Client", "receiver": "Cache", "label": "Read key"},
            {"narration_cue_id": "miss", "sender": "Cache", "receiver": "Database", "label": "Fetch missing value"},
            {"narration_cue_id": "return", "sender": "Database", "receiver": "Cache", "label": "Return value"},
        ],
    }
    scene = {
        "id": "cache-miss", "type": "worked_example", "citation_ids": ["cache-source"],
        "narration": [{"id": message["narration_cue_id"], "text": message["label"]} for message in diagram["messages"]],
        "visuals": [diagram],
    }
    envelope = {"result": {"status": "ok", "storyboard": {
        "schema_version": "1.0.0", "learning_objective": "Trace a cache miss.",
        "worked_example": {"problem": "Read an uncached key.", "solution": "Fetch its value from the database."},
        "scenes": [scene],
    }}}
    return envelope, diagram


SOURCES = {"cache-source": {"document_id": "synthetic-cache", "source_revision": "fixture-v1", "page": 3}}


def test_sequence_requires_distinct_participants_and_ordered_cues():
    envelope, diagram = sequence_candidate()
    assert not isinstance(validate_and_freeze(envelope, SOURCES, OutputBudget()), PlanningError)
    diagram["messages"][1]["receiver"] = "Unknown"
    assert validate_and_freeze(envelope, SOURCES, OutputBudget()) == PlanningError("invalid_storyboard")
    diagram["messages"][1]["receiver"] = "Database"
    diagram["messages"][1]["narration_cue_id"] = "request"
    assert validate_and_freeze(envelope, SOURCES, OutputBudget()) == PlanningError("invalid_storyboard")


def test_sequence_arrows_follow_narration_direction_and_timing():
    _, diagram = sequence_candidate()
    items = board_items([diagram], {"request": 0, "miss": 30, "return": 60})
    arrows = [item for item in items if item.get("stroke") == "arrow"]
    assert [item["at"] for item in arrows] == [0, 30, 60]
    assert [item["points"][0] < item["points"][2] for item in arrows] == [True, True, False]


@pytest.mark.skipif(
    sys.platform != "darwin" or not HYPERFRAMES_CLI.is_file() or not Path(DEFAULT_BROWSER).is_file()
    or not all(shutil.which(tool) for tool in ("node", "ffmpeg", "ffprobe")),
    reason="requires the optional HyperFrames runtime, Chrome and FFmpeg on macOS",
)
@pytest.mark.parametrize("renderer_kind", ["hyperframes", "frames"])
def test_render_sequence_with_timed_captions_and_sources(tmp_path, renderer_kind):
    envelope, _ = sequence_candidate()
    storyboard = validate_and_freeze(envelope, SOURCES, OutputBudget())
    browser = Path(DEFAULT_BROWSER)
    renderer = (HyperFramesRenderer(browser, Path(shutil.which("node"))) if renderer_kind == "hyperframes"
                else FrameRenderer(browser))
    manifest_path = render_storyboard(storyboard, tmp_path, FakeVoice([(24000, [])] * 4), renderer)
    manifest = json.loads(manifest_path.read_text())
    assert manifest["video_frames"] == 90
    assert manifest["scenes"][0]["citation_ids"] == ["cache-source"]
    assert manifest["sources"] == SOURCES
    assert (manifest_path.parent / "lesson.mp4").stat().st_size > 0
    assert "00:00:01.000 --> 00:00:02.000\nFetch missing value" in (manifest_path.parent / "lesson.vtt").read_text()
