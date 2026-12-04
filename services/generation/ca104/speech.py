"""Optional Azure Speech boundary for synthetic CA-104 narration."""

import os
import wave


def make_synthesizer():
    key = os.getenv("AZURE_SPEECH_KEY")
    region = os.getenv("AZURE_SPEECH_REGION")
    if not key or not region:
        raise SystemExit("Set AZURE_SPEECH_KEY and AZURE_SPEECH_REGION to use --azure.")

    import azure.cognitiveservices.speech as speechsdk

    config = speechsdk.SpeechConfig(subscription=key, region=region)
    config.speech_synthesis_voice_name = os.getenv("AZURE_SPEECH_VOICE", "en-US-JennyNeural")
    config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat.Riff24Khz16BitMonoPcm
    )

    def synthesize(narration, path):
        offsets = []
        synthesizer = speechsdk.SpeechSynthesizer(
            speech_config=config, audio_config=speechsdk.audio.AudioOutputConfig(filename=str(path))
        )

        def on_boundary(event):
            if event.boundary_type == speechsdk.SpeechSynthesisBoundaryType.Word:
                start = event.audio_offset / 10_000
                offsets.append({
                    "text": event.text,
                    "startMs": round(start),
                    "endMs": round(start + event.duration.total_seconds() * 1000),
                })

        synthesizer.synthesis_word_boundary.connect(on_boundary)
        result = synthesizer.speak_text_async(narration).get()
        if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
            raise RuntimeError("Azure Speech did not complete the synthetic narration.")
        if not offsets:
            raise RuntimeError("Azure Speech returned no word boundary events.")
        with wave.open(str(path), "rb") as audio:
            duration_ms = round(audio.getnframes() * 1000 / audio.getframerate())
        return {"durationMs": duration_ms, "words": offsets}

    return synthesize
