# Local renderer comparison, December 5, 2026

Keep `frames` as the default. HyperFrames 0.10.15 passed the lesson checks and took 1.75× as long to render. Its lettering appeared thinner at player size.

At `f7ab114`, both renderers used the same 68.135-second synthetic lesson on a lesson-cache hit, miss, and fill. The fixture had three scenes, four participant lanes per scene, and 12 message cues. Each scene cited a different page of the synthetic notes. The test prerecorded macOS Samantha narration per cue as 24 kHz mono PCM and replayed it through the worker's fixture voice. All runs shared storyboard revision `d57d08db12404daf74b87b9ba9d3add081f3c763e2b1f84c885903441a449ea8`. The staged WAVs matched across runs, as did the audio decoded from the MP4s.

The runs were sequential on the same Mac with Chrome 158.0.8127.108, Node 24.17.0, and FFmpeg 8.1.1. Render time includes encoding and muxing. The worker measures synthesis, timing, and post-render validation outside that stage.

| Run | Renderer | Render time | MP4 bytes |
| --- | --- | ---: | ---: |
| 1 | Frames | 18.20 s | 1,419,899 |
| 2 | HyperFrames | 31.41 s | 2,090,691 |
| 3 | HyperFrames | 31.06 s | 2,090,691 |
| 4 | Frames | 17.55 s | 1,419,899 |

- **Arrow timing.** Each MP4 contained 2,045 frames at 1280 × 720 and 30 fps. For all 12 messages, the decoded cue-start frame showed the arrow beginning at the sender. The arrow reached the receiver nine frames later. Arrow onset was within 16.3 ms of the measured cue start.
- **Readability.** All message labels, scene titles, and participant names were legible in the 640 × 360 samples. The longest adjacent-lane label shrank in both versions. The default renderer's heavier lettering made the text easier to read.
- **Captions and citations.** All 12 WebVTT cues matched the narration text and sample clock. The manifests mapped scene starts at 0.000, 19.921, and 42.404 seconds to pages 1, 2, and 3 of `synthetic-lesson-cache` at revision `fixture-v1`. In the desktop LessonPlayer component running in a loopback Chrome fixture, the scene buttons reached the expected caption and highlighted the correct page for both videos. The longest caption fit on two lines below the diagram.
- **Cancellation.** Both workers raised `RenderCancelled` after roughly two seconds of active rendering. Cleanup took 0.63 s for Frames and 0.56 s for HyperFrames. Both attempt and scratch directories were empty afterward.
- **Capture and encoding.** The pinned HyperFrames runtime captures the board from Chrome at each 30 fps timeline step and encodes the visuals with FFmpeg. The adapter then muxes the frozen narration into the MP4. Frames captures only board changes and repeats the images for FFmpeg at the same 30 fps.

This was a local worker comparison with a handcrafted storyboard and prerecorded synthetic audio. Playback used the desktop player component with fixture metadata and media served on loopback. The evidence and harness are in the local ignored `lessons/wave-07-renderer-comparison/` directory.
