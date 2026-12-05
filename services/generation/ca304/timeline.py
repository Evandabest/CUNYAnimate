"""Build toolkit inputs and WebVTT from one cumulative PCM sample clock."""

from dataclasses import asdict
from html import escape

from ..ca104.render import timecode
from .audio import SAMPLE_RATE, TICKS_PER_SECOND

FPS = 30


def sample_frame(sample):
    return round(sample * FPS / SAMPLE_RATE)


# Board layout in 1920x1080 units. Each visual gets a row as tall as its content (CA-703);
# the renderer still shrinks any text that would not fit the space it is given.
TOP, GAP, BOX_H, BOX_PITCH, TITLE_H = 120, 34, 66, 78, 66


def board_items(visuals, frames):
    items = []
    y = TOP
    for visual in visuals:
        at = frames[visual["narration_cue_id"]]

        def chalk(text, x, top, width, size, color="white", *, start=at):
            items.append({
                "chalk": text, "x": x, "y": top, "width": width, "size": size,
                "color": color, "at": start, "dur": 1, "quiet": True,
            })

        match visual["type"]:
            case "labeled_diagram":
                chalk(visual["title"], 105, y, 1710, "m")
                labels = visual["labels"]
                columns = min(3, len(labels))
                width = 1710 // columns
                for index, label in enumerate(labels):
                    x = 105 + index % columns * width
                    top = y + TITLE_H + index // columns * BOX_PITCH
                    items.append({"stroke": "box", "points": [x, top, width - 25, BOX_H], "at": at, "dur": 1})
                    chalk(label, x + 14, top + 9, width - 53, "xs", "yellow")
                rows = -(-len(labels) // columns)
                y += TITLE_H + (rows - 1) * BOX_PITCH + BOX_H + GAP
            case "state_transition":
                # The action sits above the arrow; the renderer keeps it on the space above the line.
                chalk(visual["action"], 740, y, 430, "s", "yellow")
                chalk(visual["before"], 105, y + 50, 570, "l")
                items.append({"stroke": "arrow", "points": [745, y + 96, 1150, y + 96], "at": at, "dur": 1})
                chalk(visual["after"], 1235, y + 50, 570, "l")
                y += 50 + 96 + GAP
            case "sequence_diagram":
                chalk(visual["title"], 105, y, 1710, "m")
                pitch = 1710 // len(visual["participants"])
                lanes = {name: 105 + pitch * index + pitch // 2
                         for index, name in enumerate(visual["participants"])}
                top = y + TITLE_H
                first_message = top + BOX_H + 40
                bottom = first_message + 115 * len(visual["messages"]) + 12
                for name, x in lanes.items():
                    w = pitch - 34
                    items.append({"stroke": "box", "points": [x - w // 2, top, w, BOX_H], "at": at, "dur": 1})
                    chalk(name, x - w // 2 + 14, top + 9, w - 28, "xs")
                    items.append({"stroke": "line", "points": [x, top + BOX_H, x, bottom], "at": at, "dur": 1})
                for index, message in enumerate(visual["messages"]):
                    start = frames[message["narration_cue_id"]]
                    first, last = lanes[message["sender"]], lanes[message["receiver"]]
                    label_y = first_message + 115 * index
                    left, right = sorted((first, last))
                    chalk(message["label"], left + 24, label_y, right - left - 48, "xs", "yellow", start=start)
                    items.append({"stroke": "arrow", "points": [first, label_y + 62, last, label_y + 62],
                                  "at": start, "dur": 10, "color": "yellow"})
            case "worked_step":
                chalk(f'{visual["step_number"]}. {visual["title"]}', 105, y, 1710, "m")
                chalk(visual["expression"], 105, y + TITLE_H, 1710, "s", "yellow")
                y += TITLE_H + 110 + GAP
    return items


def make_inputs(storyboard, clips):
    lecture = {
        "title": storyboard["learning_objective"], "fps": FPS, "presenter": {"cast": ""},
        "rules": {"start": 0, "gap": 0, "tail": 0, "lead_frames": 0}, "segments": [],
    }
    timeline = {
        "script_revision": storyboard["script_revision"], "fps": FPS, "sample_rate": SAMPLE_RATE,
        "segments": [], "windows": [], "moves": [],
    }
    captions = ["WEBVTT", ""]
    last_end_ms = offset = 0
    total_samples = sum(len(clip[0]) // 2 for clip in clips)
    total_frames = (total_samples * FPS + SAMPLE_RATE - 1) // SAMPLE_RATE
    for scene, (samples, boundaries, words, method) in zip(storyboard["scenes"], clips, strict=True):
        count = len(samples) // 2
        scene_id = scene["id"]
        start_frame = sample_frame(offset)
        end_sample = offset + count
        end_frame = total_frames if end_sample == total_samples else sample_frame(end_sample)
        if end_frame <= start_frame:
            raise ValueError("Narration scene must span at least one video frame.")

        cue_frames, cues = {}, []
        for cue, (start, end) in zip(scene["narration"], boundaries, strict=True):
            start_ms = round((offset + start) * 1000 / SAMPLE_RATE)
            # Floor the end to keep the serialized cue within the measured audio.
            end_ms = (offset + end) * 1000 // SAMPLE_RATE
            if not last_end_ms <= start_ms < end_ms <= total_samples * 1000 // SAMPLE_RATE:
                raise ValueError("Caption cue is outside the audio timeline or overlaps another cue.")
            last_end_ms = end_ms
            cue_id = cue["id"]
            cue_frames[cue_id] = min(end_frame - 1, sample_frame(offset + start)) - start_frame
            cues.append({
                "id": cue_id, "start_sample": offset + start, "end_sample": offset + end,
                "start_frame": start_frame + cue_frames[cue_id],
            })
            text = escape(" ".join(cue["text"].split()), quote=False)
            captions.extend([cue_id, f"{timecode(start_ms / 1000)} --> {timecode(end_ms / 1000)}", text, ""])

        audio_path = f"audio/{scene_id}.wav"
        timeline["segments"].append({
            "id": scene_id, "start": offset / SAMPLE_RATE, "startFrame": start_frame,
            "dur": count / SAMPLE_RATE, "frames": end_frame - start_frame,
            "start_sample": offset, "end_sample": end_sample,
            "audio": audio_path, "timing_method": method, "cues": cues,
            "word_boundaries": [asdict(word) for word in words],
            "words": [{
                "w": word.text,
                "f": round((offset / SAMPLE_RATE + word.start_tick / TICKS_PER_SECOND) * FPS),
                "e": round((offset / SAMPLE_RATE + word.end_tick / TICKS_PER_SECOND) * FPS),
            } for word in words],
        })
        lecture["segments"].append({
            "id": scene_id, "narration": "\n".join(cue["text"] for cue in scene["narration"]),
            "audio": audio_path, "citation_ids": scene["citation_ids"],
            "board": board_items(scene["visuals"], cue_frames),
        })
        offset = end_sample
    timeline.update(totalFrames=total_frames, total_samples=total_samples)
    return lecture, timeline, "\n".join(captions) + "\n"
