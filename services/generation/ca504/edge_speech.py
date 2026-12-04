"""Microsoft Edge Read Aloud narration for the synthetic CA-504 benchmark."""

import os
import shutil

from ..ca304.audio import SAMPLE_RATE
from ..ca304.toolkit import supervise
from ..runtime import run_provider


def _download(voice, text, destination):
    import edge_tts

    edge_tts.Communicate(text, voice).save_sync(str(destination))


class EdgeSpeech:
    def __init__(self):
        self.name = os.getenv("EDGE_TTS_VOICE", "en-US-JennyNeural")

    def synthesize(self, text, destination, checkpoint):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("Install FFmpeg to decode Edge Read Aloud narration.")
        mp3 = destination.with_suffix(".edge.mp3")
        log = destination.with_suffix(".decode.log")
        try:
            run_provider(_download, (self.name, text, mp3), 30, checkpoint)
            supervise(
                [ffmpeg, "-nostdin", "-y", "-v", "error", "-xerror", "-protocol_whitelist", "file",
                 "-f", "mp3", "-i", mp3, "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", destination],
                destination.parent, log, checkpoint, 15, "Edge narration decode",
            )
        finally:
            mp3.unlink(missing_ok=True)
            log.unlink(missing_ok=True)
        # Use the worker's measured cue clips to align WebVTT to the decoded speech.
        return []
