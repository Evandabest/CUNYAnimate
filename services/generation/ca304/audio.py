"""Voice adapters and sample-based cue measurements."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
from typing import Callable, Protocol
import wave

from ..runtime import ProviderFailure, run_provider

SAMPLE_RATE = 24_000
TICKS_PER_SECOND = 10_000_000


@dataclass(frozen=True)
class WordBoundary:
    text: str
    text_offset: int
    start_tick: int
    end_tick: int


class Voice(Protocol):
    name: str

    def synthesize(
        self, text: str, destination: Path, checkpoint: Callable[[], None],
    ) -> list[WordBoundary]: ...


_SPEECH_ERRORS = {
    "credentials": "Azure Speech rejected the credentials. Check the key, region, and permissions.",
    "throttled": "Azure Speech rate-limited narration. Retry later.",
    "timeout": "Azure Speech synthesis timed out.",
    "dependency": "Install the Microsoft Speech SDK to synthesize narration.",
    "failed": "Azure Speech did not complete narration synthesis.",
}


def _azure_request(key, region, voice, text, destination):
    try:
        import azure.cognitiveservices.speech as sdk
    except ImportError:
        raise ProviderFailure("dependency") from None

    config = sdk.SpeechConfig(subscription=key, region=region)
    config.speech_synthesis_voice_name = voice
    config.set_speech_synthesis_output_format(sdk.SpeechSynthesisOutputFormat.Riff24Khz16BitMonoPcm)
    synthesizer = sdk.SpeechSynthesizer(speech_config=config, audio_config=None)
    words = []

    def on_boundary(event):
        if event.boundary_type == sdk.SpeechSynthesisBoundaryType.Word:
            words.append(WordBoundary(
                event.text, event.text_offset, event.audio_offset,
                event.audio_offset + round(event.duration.total_seconds() * TICKS_PER_SECOND),
            ))

    synthesizer.synthesis_word_boundary.connect(on_boundary)
    result = synthesizer.speak_text_async(text).get()
    if result.reason != sdk.ResultReason.SynthesizingAudioCompleted:
        code = {
            "AuthenticationFailure": "credentials",
            "Forbidden": "credentials",
            "TooManyRequests": "throttled",
            "ServiceTimeout": "timeout",
        }.get(result.cancellation_details.error_code.name, "failed")
        raise ProviderFailure(code)
    audio = result.audio_data
    if len(audio) > 16 * 1024 * 1024:
        raise ProviderFailure("failed")
    destination.write_bytes(audio)
    return words


class AzureVoice:
    def __init__(self, *, processing_permitted: bool = False):
        if processing_permitted is not True:
            raise ValueError("Azure Speech processing requires permission for this narration.")
        key = os.getenv("AZURE_SPEECH_KEY")
        region = os.getenv("AZURE_SPEECH_REGION", "")
        if not key or not re.fullmatch(r"[a-z0-9]{1,32}", region):
            raise ValueError("Set AZURE_SPEECH_KEY and a valid AZURE_SPEECH_REGION.")
        self._key = key
        self._region = region
        self.name = os.getenv("AZURE_SPEECH_VOICE", "en-US-JennyNeural")

    def synthesize(self, text, destination, checkpoint):
        try:
            return run_provider(_azure_request, (self._key, self._region, self.name, text, destination), 90, checkpoint)
        except ProviderFailure as error:
            raise RuntimeError(_SPEECH_ERRORS.get(str(error), _SPEECH_ERRORS["failed"])) from None


class FixtureVoice:
    name = "macOS Samantha fixture"

    def __init__(self, clips: dict[str, Path]):
        self.clips = clips

    def synthesize(self, text, destination, checkpoint):
        checkpoint()
        if text not in self.clips:
            raise ValueError("No prerecorded audio matches the requested narration.")
        shutil.copyfile(self.clips[text], destination)
        return []


def read_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError("Narration must be 24 kHz mono 16-bit PCM WAV.")
        frame_count = audio.getnframes()
        samples = audio.readframes(frame_count)
    if not frame_count or len(samples) != frame_count * 2:
        raise ValueError("Narration WAV is empty or truncated.")
    return samples


def write_pcm(path: Path, samples: bytes):
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        audio.writeframes(samples)


def measured_boundaries(texts, words, sample_count):
    """Resolve Azure word events to cue-local sample ranges, or request the clip fallback."""
    if not words:
        return None

    # Validate the event text against the submitted string. Accept both code-point
    # and UTF-16 offsets, which differ for characters outside the BMP.
    narration = "\n".join(texts)
    utf16_offsets = {}
    offset = 0
    for index, character in enumerate(narration):
        utf16_offsets[offset] = index
        offset += 1 if ord(character) <= 0xFFFF else 2

    for convert in (lambda offset: offset, utf16_offsets.get):
        offsets = [convert(word.text_offset) for word in words]
        if all(
            offset is not None and offset >= 0 and word.text and narration.startswith(word.text, offset)
            for offset, word in zip(offsets, words)
        ):
            break
    else:
        return None

    ranges = [[] for _ in texts]
    ends = []
    end = -1
    for text in texts:
        end += 1 + len(text)
        ends.append(end)
    cue_index = 0
    last_sample = last_text_end = 0
    for offset, word in zip(offsets, words):
        start = round(word.start_tick * SAMPLE_RATE / TICKS_PER_SECOND)
        end = round(word.end_tick * SAMPLE_RATE / TICKS_PER_SECOND)
        while cue_index < len(ends) and offset >= ends[cue_index]:
            cue_index += 1
        text_end = offset + len(word.text)
        if (cue_index == len(ends) or text_end > ends[cue_index]
                or offset < last_text_end or not last_sample <= start < end <= sample_count):
            return None
        ranges[cue_index].append((start, end))
        last_sample, last_text_end = end, text_end
    if not all(ranges):
        return None
    return [(group[0][0], group[-1][1]) for group in ranges]


def synthesize_scene(scene, voice, path, checkpoint):
    texts = [cue["text"] for cue in scene["narration"]]
    words = voice.synthesize("\n".join(texts), path, checkpoint)
    checkpoint()
    samples = read_pcm(path)
    count = len(samples) // 2
    boundaries = measured_boundaries(texts, words, count)
    if boundaries:
        return samples, boundaries, words, "word_boundary"
    if len(texts) == 1:
        return samples, [(0, count)], [], "cue_clip"

    # Without usable events, synthesize each cue as its own measured clip.
    parts, boundaries = [], []
    offset = 0
    cue_path = path.with_suffix(".cue.wav")
    for text in texts:
        voice.synthesize(text, cue_path, checkpoint)
        checkpoint()
        part = read_pcm(cue_path)
        end = offset + len(part) // 2
        boundaries.append((offset, end))
        parts.append(part)
        offset = end
    cue_path.unlink()
    samples = b"".join(parts)
    write_pcm(path, samples)
    return samples, boundaries, [], "cue_clip"
