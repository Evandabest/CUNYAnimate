"""Render the fixed CA-204 storyboard through the CA-304 worker."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import wave

from ..ca204.fixtures import FixtureStoryboardPlanner, evidence_fixture
from ..ca204.storyboard import OutputBudget
from .audio import AzureVoice, FixtureVoice
from .toolkit import ToolkitRenderer
from .worker import RenderCancelled, render_storyboard

FIXTURES = Path(__file__).with_name("fixtures")
FIXTURE_NARRATION = {
    "Starting with an empty stack, push A onto the top.": FIXTURES / "push.wav",
    "Pop removes A from the top, leaving the stack empty again.": FIXTURES / "pop.wav",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("toolkit", type=Path)
    parser.add_argument("--browser", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--storyboard", type=Path, help="Frozen JSON from CA-204. Defaults to the stack fixture.")
    parser.add_argument("--azure", action="store_true", help="Send authorized storyboard narration to Azure Speech.")
    options = parser.parse_args()
    try:
        if options.storyboard:
            frozen = json.loads(options.storyboard.read_text(encoding="utf-8"))
        else:
            evidence = evidence_fixture()
            frozen = FixtureStoryboardPlanner().plan(evidence, evidence["question"], OutputBudget())
        voice = AzureVoice(processing_permitted=True) if options.azure else FixtureVoice(FIXTURE_NARRATION)
        options.work_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        manifest = render_storyboard(
            frozen, options.work_dir, voice, ToolkitRenderer(options.toolkit, options.browser),
            progress=lambda stage: print(stage, file=sys.stderr, flush=True),
        )
    except (KeyboardInterrupt, RenderCancelled):
        print("Storyboard render cancelled.", file=sys.stderr)
        return 130
    except (OSError, ImportError, RuntimeError, ValueError, subprocess.SubprocessError, wave.Error) as error:
        print(f"CA-304 failed: {error}", file=sys.stderr)
        return 1
    print(manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
