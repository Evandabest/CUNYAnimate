"""Check physical source provenance and caption timing before human playback review."""

from pathlib import Path

from ..ca104.render import timecode
from ..ca304.validation import validate_captions


def reference_checks(evidence, manifest, vtt: Path):
    approved = {
        (excerpt["document_id"], excerpt["source_revision"], excerpt["page"])
        for excerpt in evidence["excerpts"]
    }
    problems = []
    expected = ["WEBVTT"]
    sample_rate = manifest["sample_rate"]
    for scene in manifest["scenes"]:
        if not scene["citation_ids"]:
            problems.append(f"{scene['id']}: no source citations.")
        for citation in scene["citation_ids"]:
            source = manifest["sources"].get(citation)
            if source is None:
                problems.append(f"{scene['id']}: citation {citation} has no source reference.")
                continue
            if (source["document_id"], source["source_revision"], source["page"]) not in approved:
                problems.append(f"{scene['id']}: citation {citation} resolves to unapproved page {source['page']}.")
        for cue in scene["cues"]:
            start = round(cue["start_sample"] * 1000 / sample_rate)
            end = cue["end_sample"] * 1000 // sample_rate
            expected.append((cue["id"], f"{timecode(start / 1000)} --> {timecode(end / 1000)}"))
    try:
        captions = vtt.read_text(encoding="utf-8")
        validate_captions(vtt, captions, manifest["total_samples"] / sample_rate)
        blocks = captions.rstrip("\n").split("\n\n")
        actual = [blocks[0], *(tuple(block.splitlines()[:2]) for block in blocks[1:])]
        if actual != expected:
            problems.append("WebVTT cue IDs or timestamps differ from the measured narration cues.")
    except (OSError, RuntimeError, ValueError):
        problems.append("WebVTT is unreadable, overlaps, or runs outside the narration.")
    return problems
